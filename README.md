# rpclat-probe

A small JSON-RPC latency probe for web3 endpoints. It sends repeated `eth_blockNumber` calls, records round-trip time in SQLite, and reports each endpoint's latest block so you can spot stale nodes.

Create `endpoints.txt` with one HTTP(S) URL per line, then run:

```
python -m src.rpclat endpoints.txt --samples 5 --db rpclat.sqlite3
```

Output lists average and p95 latency, block height, and lag behind the freshest endpoint. Tests use a fake transport and make no network calls.

```
python -m unittest discover -s tests
```
