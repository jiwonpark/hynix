"""Publish the six simulated charts for Hold and Confirmed turns · shared.

Run alongside this study's open.sh. No account, model files, or other trials
are needed on the web server. Offsets use the archive's five-minute clock.
"""
import gzip
import json
from pathlib import Path
from urllib.request import urlopen


def export(strategy_id=257):
    name, eth_positions, positions = {
        257: ("confirmed-turns", 77, 452),
        182: ("hold", 64, 350),
    }[strategy_id]
    result = {"coins": {}}
    for index in range(6):
        with urlopen(f"http://127.0.0.1:60192/play/{strategy_id}/0/2/{index}", timeout=90) as r:
            body = r.read()
            row = json.loads(gzip.decompress(body) if r.headers.get("Content-Encoding") == "gzip" else body)
        assert (row["id"], row["scenario"], row["w"]) == (strategy_id, 0, 2)
        fields = ("start", "end", "first", "count", "allvotes", "fees", "fund", "stop")
        if not index:
            result.update({key: row[key] for key in fields})
            result["equity"] = [round(v, 4) for v in row["equity"]]
        assert all(result[key] == row[key] for key in fields)
        assert row["end"] - row["start"] == 360 * 1440
        assert len(row["bars"]) == 8639
        # Preserve both sets of raw calls, even on hours without a fill.
        signals = sorted([t, side, kind] for kind in ("signals", "secondary")
                         for t, side in row[kind])
        result["coins"][row["symbol"]] = dict(
            bars=row["bars"], entry_signals=signals, trades=row["trades"],
            fills=len(row["fills"]), net=row["total"])
    coins = result["coins"]
    assert set(coins) == {"BTC", "ETH", "SOL", "XRP", "BNB", "DOGE"}
    assert len(coins["ETH"]["trades"]) == eth_positions
    assert sum(len(c["trades"]) for c in coins.values()) == positions
    assert sum(len(c["entry_signals"]) for c in coins.values()) == result["allvotes"]
    assert sum(c["fills"] for c in coins.values()) == result["count"]
    assert abs(sum(c["net"] for c in coins.values()) + 1000 - result["stop"]) < 0.01
    path = Path(__file__).resolve().parents[2] / f"{name}-360.json"
    path.write_text(json.dumps(result, separators=(",", ":"), allow_nan=False) + "\n")


if __name__ == "__main__":
    export()
    export(182)
