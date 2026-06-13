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

@dataclass(frozen=True)
class Endpoint:
    name: str
    url: str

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
