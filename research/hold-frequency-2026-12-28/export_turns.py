"""Export the hourly base cases from the local research archive.

Start open.sh first. The web server needs only static JSON, never account access,
fitted models, or a second copy of the candles for the comparison strategy.
"""
import gzip
import json
from pathlib import Path
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[2]
SPLIT = 365 * 288  # 5-minute offsets to the archived 2023/24 account mark
STRATEGIES = {"hold": 182, "confirmed-turns": 257, "histgb": 0}
SYMBOLS = ("BTC", "ETH", "SOL", "XRP", "BNB", "DOGE")


def read_chart(strategy, window, index):
    with urlopen(f"http://127.0.0.1:60192/play/{strategy}/0/{window}/{index}", timeout=90) as r:
        body = r.read()
        return json.loads(gzip.decompress(body) if r.headers.get("Content-Encoding") == "gzip" else body)


def write(name, data):
    path = ROOT / f"{name}.json"
    path.write_text(json.dumps(data, separators=(",", ":"), allow_nan=False) + "\n")


def split_position(row, trade, before_net):
    """Mark the single crossing BTC lot. The mark is never a fill or new entry."""
    fills = [f for f in row["fills"] if trade[0] <= f[0] < SPLIT]
    mark = row["bars"][SPLIT // 12 - 1][3]
    side = trade[2]
    carried = fills[-1][3]
    assert carried * side > 0
    added = [f for f in fills if f[2] * side > 0]
    qty = sum(abs(f[2]) for f in added)
    cost = sum(f[1] * abs(f[2]) for f in added)
    fee = sum(f[1] * abs(f[2]) for f in fills) * 0.0005
    # The account mark includes funding. Attribute the residual to the sole
    # carried position after subtracting all completed trades across all coins.
    funding = before_net + fee + sum(f[1] * f[2] for f in fills) - carried * mark
    before = [trade[0], SPLIT, side, cost/qty, mark, qty, fee, funding, before_net,
              100 * before_net/cost, len(fills), 1, trade[12], mark]
    remaining = [f for f in row["fills"] if SPLIT <= f[0] <= trade[1]]
    assert remaining and not trade[11] and remaining[-1][3] == 0
    cost = abs(carried) * mark + sum(f[1] * abs(f[2]) for f in remaining if f[2]*side > 0)
    qty = abs(carried) + sum(abs(f[2]) for f in remaining if f[2]*side > 0)
    avg_out = sum(f[1] * abs(f[2]) for f in remaining if f[2]*side < 0) / qty
    net = trade[8] - before_net
    # Field 14 flags an opening mark carried from the preceding period.
    after = [SPLIT, trade[1], side, cost/qty, avg_out, qty, trade[6]-fee, trade[7]-funding,
             net, 100*net/cost, len(remaining), 0, mark, trade[13], True]
    assert abs((avg_out*qty-cost)*side - after[6] + after[7] - net) < 1e-6
    return before, after


def periods(strategy, window, read):
    rows = [read(strategy, window, j) for j in range(6)]
    ref = rows[0]
    fields = ("start", "end", "first", "count", "allvotes", "fees", "fund", "stop")
    hours = (700, 335, 360)[window] * 24
    assert ref["end"] - ref["start"] == hours * 60
    assert len(ref["equity"]) == len(ref["rangeDD"]) == hours+1
    assert abs(ref["equity"][-1] - ref["stop"]) < 1e-5
    for row, coin in zip(rows, SYMBOLS):
        assert (row["id"], row["scenario"], row["w"], row["symbol"]) == (strategy, 0, window, coin)
        assert all(ref[key] == row[key] for key in fields)
        assert row["equity"] == ref["equity"] and len(row["bars"]) == hours-1
        assert abs(sum(t[8] for t in row["trades"]) - row["total"]) < 1e-6

    slices = [(2025 if window == 1 else 2026, 0, hours)]
    if window == 0:
        assert ref["first"] == 12
        slices = [(2023, 0, SPLIT//12), (2024, SPLIT//12, hours)]
        crossing = [(r,t) for r in rows for t in r["trades"] if t[0] < SPLIT <= t[1]]
        assert len(crossing) == (1 if strategy == 182 else 0)
        if crossing:
            row, trade = crossing[0]
            closed = sum(t[8] for r in rows for t in r["trades"] if t[1] < SPLIT)
            parts = split_position(row, trade, ref["equity"][SPLIT//12] - 1000 - closed)
            i = row["trades"].index(trade)
            row["trades"][i:i+1] = parts

    results = {}
    for year, a, b in slices:
        start, end = a*12, b*12
        data = dict(coins={}, start=ref["start"]+5*start, end=ref["start"]+5*end,
                    first=ref["first"], count=0, allvotes=0, fees=0, fund=0,
                    stop=ref["stop"] if b == hours else ref["equity"][b],
                    equity=ref["equity"][a:b+1] if window == 0 else [round(v, 4) for v in ref["equity"]])
        for row in rows:
            signals = sorted([t-start, side, kind] for kind in ("signals", "secondary")
                             for t, side in row.get(kind, []) if start < t <= end)
            trades = [[t[0]-start, t[1]-start, *t[2:]] for t in row["trades"] if start <= t[0] < end]
            fills = sum(start <= f[0] < end for f in row["fills"])
            bars = row["bars"][a:b]
            assert fills == sum(t[10] for t in trades)
            assert all(t[1] <= end-start for t in trades)
            assert all(t >= ref["first"] and (t-ref["first"]) % 12 == 0 and
                       (t-ref["first"]) // 12 < len(bars) for t, *_ in signals)
            asset = dict(bars=bars, entry_signals=signals, trades=trades, fills=fills,
                         net=sum(t[8] for t in trades) if window == 0 else row["total"])
            if a:
                asset["warmup"] = [bar[3] for bar in row["bars"][a-59:a]]
            data["coins"][row["symbol"]] = asset
            data["allvotes"] += len(signals)
            data["count"] += fills
            data["fees"] += sum(t[6] for t in trades)
            data["fund"] += sum(t[7] for t in trades)
        if window != 0:
            data.update(fees=ref["fees"], fund=ref["fund"])
        assert abs(sum(c["net"] for c in data["coins"].values()) + data["equity"][0] - data["stop"]) < .001
        # Each adverse drawdown observation covers the preceding interval.
        results[year] = data, min(ref["rangeDD"][a+1:b+1])
    for key in ("count", "allvotes", "fees", "fund"):
        assert abs(sum(d[key] for d, _ in results.values()) - ref[key]) < 1e-6
    return results


def export(read=read_chart):
    summary = {}
    for window in (0, 1, 2):
        archives = {}
        for name, strategy in STRATEGIES.items():
            for year, (data, dd) in periods(strategy, window, read).items():
                if name == "histgb":
                    excluded = data["coins"].pop("XRP")
                    assert not any(excluded[k] for k in ("fills", "entry_signals", "trades", "net"))
                trades = [t for asset in data["coins"].values() for t in asset["trades"]]
                closed = [t for t in trades if not t[11]]
                summary.setdefault(name, {})[year] = dict(
                    start=data["start"], end=data["end"], initial=data["equity"][0], stop=data["stop"],
                    drawdown=dd, opened=sum(len(t) == 14 for t in trades), closed=len(closed),
                    wins=sum(t[8] > 0 for t in closed), signals=data["allvotes"], fills=data["count"])
                if name == "histgb":
                    # The historical proxy can reuse the five matching market
                    # histories without bundling a third copy of the latest year.
                    if year == 2026:
                        coins = json.loads((ROOT / "hold-360.json").read_text())["coins"]
                        bars = {coin: asset["bars"] for coin, asset in coins.items()}
                    else:
                        bars = archives[year]["bars"]
                    for coin, asset in data["coins"].items():
                        assert asset.pop("bars") == bars[coin]
                    write(f"histgb-{year}", data)
                elif year == 2026:
                    write(f"{name}-360", data)
                else:
                    chart = archives.setdefault(year, {"bars": {}})
                    for coin, asset in data["coins"].items():
                        bars = asset.pop("bars")
                        assert chart["bars"].setdefault(coin, bars) == bars
                    chart[name] = data
        for year, archive in archives.items():
            write(f"burst-{year}", archive)
    write("burst-years", summary)


if __name__ == "__main__":
    export()
