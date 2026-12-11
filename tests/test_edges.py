import tempfile
import unittest
from pathlib import Path

from src import rpclat


class EmptyEndpointFileTest(unittest.TestCase):
    def test_empty_file_exits_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "endpoints.txt"
            path.write_text("# no endpoints here" + chr(10), encoding="utf-8")
            self.assertEqual(rpclat.main([str(path), "--samples", "1"]), 2)

    def test_parse_endpoints_returns_empty_list(self):
        self.assertEqual(rpclat.parse_endpoints(chr(10) + "# comment" + chr(10)), [])


if __name__ == "__main__":
    unittest.main()
