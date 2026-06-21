"""Latency and block freshness probes for JSON-RPC endpoints."""

import argparse
import json
import math
import sqlite3
import statistics
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

DEFAULT_SAMPLES = 5
DEFAULT_TIMEOUT = 5.0
BLOCK_METHOD = "eth_blockNumber"

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    endpoint TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    block_number INTEGER,
    error TEXT,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""

@dataclass(frozen=True)
class Endpoint:
    name: str
    url: str

@dataclass(frozen=True)
class Sample:
    endpoint: str
    latency_ms: float
    block_number: int | None
    error: str | None = None

@dataclass
class Report:
    endpoint: str
    samples: list[Sample]

    @property
    def successful(self) -> list[Sample]:
        return [sample for sample in self.samples if sample.error is None]

    @property
    def average_ms(self) -> float | None:
        values = [sample.latency_ms for sample in self.successful]
        return statistics.fmean(values) if values else None

    @property
    def p95_ms(self) -> float | None:
        return percentile([sample.latency_ms for sample in self.successful], 0.95)

    @property
    def latest_block(self) -> int | None:
        blocks = [sample.block_number for sample in self.successful if sample.block_number is not None]
        return max(blocks) if blocks else None

    @property
    def error_count(self) -> int:
        return len(self.samples) - len(self.successful)

class RpcError(RuntimeError):
    """Raised when an endpoint returns a JSON-RPC error object."""

def percentile(values: Sequence[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1))
    return ordered[index]

def parse_endpoints(text: str) -> list[Endpoint]:
    endpoints: list[Endpoint] = []
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) == 1:
            name, url = parts[0], parts[0]
        elif len(parts) == 2:
            name, url = parts
        else:
            raise ValueError(f"line {line_number}: expected 'url' or 'label url'")
        if not url.startswith(("http://", "https://")):
            raise ValueError(f"line {line_number}: endpoint must use http or https")
        endpoints.append(Endpoint(name=name, url=url))
    return endpoints

def read_endpoints(path: Path) -> list[Endpoint]:
    return parse_endpoints(path.read_text(encoding="utf-8"))

def post_json(url: str, payload: dict, timeout: float) -> dict:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))

def rpc_call(url: str, method: str, params: list, timeout: float) -> object:
    response = post_json(
        url,
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        timeout,
    )
    if "error" in response:
        raise RpcError(str(response["error"]))
    return response.get("result")

def parse_block_number(result: object) -> int | None:
    if isinstance(result, str):
        try:
            return int(result, 16)
        except ValueError:
            return None
    if isinstance(result, int):
        return result
    return None

def measure_endpoint(
    endpoint: Endpoint,
    samples: int = DEFAULT_SAMPLES,
    timeout: float = DEFAULT_TIMEOUT,
    rpc: Callable[[str, str, list, float], object] = rpc_call,
) -> Report:
    collected: list[Sample] = []
    for _ in range(samples):
        started = time.perf_counter()
        try:
            result = rpc(endpoint.url, BLOCK_METHOD, [], timeout)
            latency_ms = (time.perf_counter() - started) * 1000.0
            collected.append(Sample(endpoint.name, latency_ms, parse_block_number(result)))
        except Exception as exc:
            latency_ms = (time.perf_counter() - started) * 1000.0
            collected.append(Sample(endpoint.name, latency_ms, None, f"{type(exc).__name__}: {exc}"))
    return Report(endpoint=endpoint.name, samples=collected)

def open_store(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.execute(SCHEMA)
    return connection

def save_reports(connection: sqlite3.Connection, reports: Iterable[Report]) -> None:
    rows = []
    for report in reports:
        for sample in report.samples:
            rows.append((
                sample.endpoint,
                sample.latency_ms,
                sample.block_number,
                sample.error,
            ))
    with connection:
        connection.executemany(
            "INSERT INTO samples (endpoint, latency_ms, block_number, error) VALUES (?, ?, ?, ?)",
            rows,
        )

def freshness_lag(report: Report, freshest: int | None) -> int | None:
    if freshest is None or report.latest_block is None:
        return None
    return max(0, freshest - report.latest_block)

def format_table(reports: Sequence[Report]) -> str:
    blocks = [report.latest_block for report in reports if report.latest_block is not None]
    freshest = max(blocks) if blocks else None
    header = f"{'endpoint':<24} {'ok':>3} {'avg_ms':>9} {'p95_ms':>9} {'block':>8} {'lag':>5} {'errors':>6}"
    lines = [header, "-" * len(header)]
    for report in reports:
        average = f"{report.average_ms:.1f}" if report.average_ms is not None else "-"
        p95 = f"{report.p95_ms:.1f}" if report.p95_ms is not None else "-"
        block = str(report.latest_block) if report.latest_block is not None else "-"
        lag = freshness_lag(report, freshest)
        lag_text = str(lag) if lag is not None else "-"
        lines.append(
            f"{report.endpoint:<24} {len(report.successful):>3} {average:>9} {p95:>9} "
            f"{block:>8} {lag_text:>5} {report.error_count:>6}"
        )
    return chr(10).join(lines)

def report_to_dict(report: Report) -> dict:
    return {
        "endpoint": report.endpoint,
        "samples": len(report.samples),
        "ok": len(report.successful),
        "average_ms": report.average_ms,
        "p95_ms": report.p95_ms,
        "latest_block": report.latest_block,
        "errors": report.error_count,
    }

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rpclat", description="Measure JSON-RPC latency and block freshness.")
    parser.add_argument("endpoints", type=Path, help="file with one URL or 'label url' per line")
    parser.add_argument("--samples", type=int, default=DEFAULT_SAMPLES)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--db", type=Path, help="optional SQLite database for raw samples")
    parser.add_argument("--json", action="store_true", dest="as_json")
    return parser

def run(args: argparse.Namespace) -> int:
    if args.samples < 1:
        raise ValueError("--samples must be at least 1")
    if args.timeout <= 0:
        raise ValueError("--timeout must be greater than zero")
    endpoints = read_endpoints(args.endpoints)
    if not endpoints:
        raise ValueError("no endpoints found")
    reports = [measure_endpoint(endpoint, args.samples, args.timeout) for endpoint in endpoints]
    if args.db is not None:
        connection = open_store(args.db)
        try:
            save_reports(connection, reports)
        finally:
            connection.close()
    if args.as_json:
        print(json.dumps([report_to_dict(report) for report in reports], indent=2))
    else:
        print(format_table(reports))
    return 0

def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run(args)
    except (OSError, ValueError) as exc:
        print(f"rpclat: {exc}", file=sys.stderr)
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
