"""Build daily paths and risk strips from the frozen hourly base cases."""
from datetime import datetime, timezone, timedelta
import csv
import gzip
import json
from pathlib import Path
from urllib.request import urlopen

from export_turns import ROOT, STRATEGIES, read_chart, write

KST = timezone(timedelta(hours=9))


def minute(stamp):
    return int(datetime.fromisoformat(stamp).replace(tzinfo=KST).timestamp() // 60)


def export():
    with urlopen("http://127.0.0.1:60192/catalog", timeout=90) as response:
        content = response.read()
        catalog = json.loads(gzip.decompress(content) if response.headers.get("Content-Encoding") == "gzip" else content)
    for slug, strategy in STRATEGIES.items():
        export_strategy(catalog, slug, strategy)


def export_strategy(catalog, slug, strategy):
    current, proxy = (catalog["items"][i] for i in (strategy, 0))
    assert current["rule"] == {"hold": "release_hold_pool", "confirmed-turns": "hold_frequency_retrace_one",
                               "histgb": "gb_check_5"}[slug]
    assert proxy["rule"] == "gb_check_5"
    column = "retrace_one" if slug == "confirmed-turns" else "hold"
    with Path(__file__).with_name("all-months.csv").open() as source:
        published = {row["month"]: float(row[column]) for row in csv.DictReader(source)}
    periods = json.loads((ROOT / "burst-years.json").read_text())[slug]
    months, risk = {}, {}
    for w, name in enumerate(catalog["windows"]):
        row = read_chart(strategy, w, 0)
        assert (row["id"], row["scenario"], row["w"]) == (strategy, 0, w)
        # Midnight is an exact hourly close in all three windows. Work on the
        # unsplit simulation so January 2024 includes the nine hours before rollover.
        first = row["start"] + row["first"] * 5
        for i, (start, end, window, kind) in enumerate(catalog["axis"]):
            if name != window or kind != "month":
                continue
            a, b = minute(start), minute(end)
            assert (a-first) % 60 == 0 and (b-a) % 1440 == 0
            begin = (a-first) // 60 + 1
            stop = begin + (b-a) // 60
            assert 0 < begin < stop < len(row["equity"]) - 1
            series = row["equity"][begin:stop+1:24]
            key = start[:7]
            net = current["tests"][0]["ret"][i]
            benchmark = proxy["tests"][0]["ret"][i]
            if slug != "histgb":
                assert abs(net - published[key]) < .000001
            assert abs(net - 100*(series[-1]/series[0]-1)) < .00001
            assert abs(benchmark - 100*(row["reference"][stop]/row["reference"][begin]-1)) < .00001
            # Use Hold for the proxy's own comparison to avoid comparing it to itself.
            months[key] = dict(daily=series, net=net, benchmark=published[key] if slug == "histgb" else benchmark)
        for year, p in periods.items():
            if not row["start"] <= p["start"] < p["end"] <= row["end"]:
                continue
            left, right = ((p[k]-row["start"])//60 for k in ("start", "end"))
            assert abs(row["equity"][left]-p["initial"]) < .00001
            assert abs(row["equity"][right]-p["stop"]) < .00001
            samples = row["rangeDD"][left+1:right+1]
            assert min(samples) == p["drawdown"]
            # Each adverse observation applies to the interval ending at the
            # corresponding equity mark. Do not reset the peak at New Year.
            risk[year] = [round(x*100) for x in samples]
    assert months.keys() == published.keys() and risk.keys() == periods.keys()
    write(f"{slug}-monthly", dict(months=months, riskBps=risk))


if __name__ == "__main__":
    export()
