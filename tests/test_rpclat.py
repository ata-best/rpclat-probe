import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import rpclat


class EndpointParsingTest(unittest.TestCase):
    def test_skips_comments_and_blank_lines(self):
        text = "# rpc endpoints" + chr(10) + chr(10) + "https://rpc-a.invalid" + chr(10)
        endpoints = rpclat.parse_endpoints(text)
        self.assertEqual(len(endpoints), 1)
        self.assertEqual(endpoints[0].url, "https://rpc-a.invalid")

    def test_accepts_label_and_url(self):
        endpoint = rpclat.parse_endpoints("primary https://rpc-a.invalid")[0]
        self.assertEqual(endpoint.name, "primary")
        self.assertEqual(endpoint.url, "https://rpc-a.invalid")

    def test_rejects_non_http_url(self):
        with self.assertRaises(ValueError):
            rpclat.parse_endpoints("ftp://rpc-a.invalid")


class ReportStatsTest(unittest.TestCase):
    def test_percentile_handles_empty_and_values(self):
        self.assertIsNone(rpclat.percentile([], 0.95))
        self.assertEqual(rpclat.percentile([10.0, 20.0, 30.0], 0.95), 30.0)

    def test_report_summary_uses_successful_samples(self):
        samples = [
            rpclat.Sample("a", 12.0, 100),
            rpclat.Sample("a", 20.0, 102),
            rpclat.Sample("a", 5.0, None, "TimeoutError: slow"),
        ]
        report = rpclat.Report("a", samples)
        self.assertEqual(report.error_count, 1)
        self.assertEqual(report.latest_block, 102)
        self.assertAlmostEqual(report.average_ms or 0.0, 16.0)
        self.assertEqual(rpclat.freshness_lag(report, 105), 3)


class MeasurementTest(unittest.TestCase):
    def test_measure_endpoint_records_latency_and_block(self):
        def fake_rpc(url, method, params, timeout):
            self.assertEqual(method, "eth_blockNumber")
            return "0x10"

        report = rpclat.measure_endpoint(
            rpclat.Endpoint("a", "https://rpc-a.invalid"), samples=2, rpc=fake_rpc
        )
        self.assertEqual(len(report.samples), 2)
        self.assertEqual(report.latest_block, 16)
        self.assertEqual(report.error_count, 0)

    def test_measure_endpoint_keeps_transport_errors(self):
        def broken_rpc(url, method, params, timeout):
            raise RuntimeError("boom")

        report = rpclat.measure_endpoint(
            rpclat.Endpoint("a", "https://rpc-a.invalid"), samples=1, rpc=broken_rpc
        )
        self.assertEqual(report.error_count, 1)
        self.assertIn("RuntimeError: boom", report.samples[0].error or "")


class StoreTest(unittest.TestCase):
    def test_save_reports_writes_raw_rows(self):
        report = rpclat.Report("a", [rpclat.Sample("a", 11.5, 7)])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "samples.sqlite3"
            connection = rpclat.open_store(path)
            try:
                rpclat.save_reports(connection, [report])
                count = connection.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
            finally:
                connection.close()
        self.assertEqual(count, 1)


class CliTest(unittest.TestCase):
    def test_missing_endpoint_file_returns_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing.txt"
            self.assertEqual(rpclat.main([str(missing)]), 2)

    def test_json_output_uses_measurement_patch(self):
        report = rpclat.Report("a", [rpclat.Sample("a", 9.0, 5)])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "endpoints.txt"
            path.write_text("https://rpc-a.invalid" + chr(10), encoding="utf-8")
            with patch.object(rpclat, "measure_endpoint", return_value=report):
                with patch("builtins.print") as fake_print:
                    self.assertEqual(rpclat.main([str(path), "--json"]), 0)
        self.assertTrue(fake_print.called)


if __name__ == "__main__":
    unittest.main()
