"""Hourly six-market portfolio replay and capacity bounds for swing-relative-hours.

Reuses the unmodified swing-trim-floor/trim.so C++ participation engine and
reconcile_trim.py independent minute-level ledger verifier, adapted only for the
60-minute decision grid.
"""
import gc
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

import safety as s
import simulate_flat as baseline
import reconcile_trim as engine
import feasible_joint as capacity
from check import intervals
from srh_signals import BASE, COINS, FIXED, stored, record_csv


def execute60(z, t, h, mark, b, share, case, log=False):
    """Call trim.so on a 60-minute decision grid (identical checks to safety.execute)."""
    lag, lev, fee, slip = s.cases[case]
    n = len(z) - 1
    tm = np.ascontiguousarray(t, dtype="i")
    assert lev == 5 and (len(tm) <= 1 or (np.diff(tm) == 60).all())
    assert all(m.flags.c_contiguous for m in [tm, z, b, mark, h, s.bounds])
    assert z.shape == (n + 1, 6, 6) and b.shape == (n, 6, 4)
    assert h.shape == (len(t), 6) and mark.shape == (n + 1, 6, 2)
    assert h.dtype == z.dtype == b.dtype == np.float64 and mark.dtype == np.uint16
    e = np.zeros(n + 1)
    a = np.zeros(len(s.names))
    trace = np.zeros((n, 12)) if log else None
    addr = lambda v: v.ctypes.data
    rc = s.lib(
        addr(z), n, addr(tm), int(tm.searchsorted(n - lag)), addr(h),
        addr(s.bounds), addr(mark), addr(b), lag, fee, slip, share / 100.0,
        addr(e), addr(a), addr(trace) if log else None,
    )
    assert not rc, f"trim.so returned error {rc}"
    r = dict(zip(s.names, a))
    assert np.isfinite(e).all()
    assert r["fills"] == r["increases"] + r["reductions"] == r["requested"] - r["empty"]
    np.testing.assert_allclose(r["turnover"] * fee, r["commissions"], rtol=1e-8)
    if r["dead"] < 0:
        assert e.min() > 0
        np.testing.assert_allclose(
            e[-1], 1000.0 + r["pnl"] - r["commissions"] - r["slippage"] + r["funding"],
            rtol=1e-9, atol=1e-6,
        )
    else:
        assert (e[int(r["dead"]) + 1 :] == 0.0).all()
    if not r["invalid"]:
        assert r["peakEntry"] < 5.00000001 and r["peakBound"] < 5.00000001
    return e, r, trace


def schedule(v, r, key, size, mode):
    assert size == "targets" and mode == "joint"
    return v[key]


def check_signal_independence(w, z, mark, b, t, v):
    """Verify running different cost/share settings never mutates entry signals."""
    key = "raw_64_128_g4"
    before = v[key].copy()
    execute60(z, t, v[key], mark, b, 25, "base")
    execute60(z, t, v[key], mark, b, 10, "joint")
    _, v2 = stored(w)
    np.testing.assert_array_equal(before, v[key])
    np.testing.assert_array_equal(before, v2[key])
    # Also confirm g4 and g1 share identical signal signs
    np.testing.assert_array_equal(np.sign(v[key]), np.sign(v["raw_64_128_g1"]))


def simulate(audit_flag=True):
    t0 = time.time()
    rows = []
    parts = []
    checks = []
    legs = []
    verifier = FunctionType(
        engine.verify.__code__,
        dict(engine.verify.__globals__, schedule=schedule, execute=execute60),
    )

    for w, first, z in s.accounts():
        tw = time.time()
        t, v = stored(w)
        n = len(z) - 1
        expected_t = np.arange((-first) % 60, n - 5, 60)
        np.testing.assert_array_equal(t, expected_t)
        mark = s.prices(w, n)
        b = s.tape(w, z)
        calendar = s.cuts(first, n)
        for k in ("month", "block"):
            np.testing.assert_array_equal(calendar[k], intervals(w, n, first)[k])

        if w == "recent":
            check_signal_independence(w, z, mark, b, t, v)

        keys = list(v.keys())
        for key in keys:
            h = v[key]
            assert abs(h).sum(1).max() <= 4.00000001 and abs(h).max() <= 2.00000001 and np.isfinite(h).all()

        def run_rule(key):
            h = v[key]
            r_rows = []
            r_parts = []
            for case in s.costs:
                eq, stats, _ = execute60(z, t, h, mark, b, 25, case)
                p = []
                info = dict(
                    window=w, rule=key, hold=1, mode="targets", case=case,
                    signals=int(np.count_nonzero(h)), **stats,
                )
                row = s.summarize(eq, calendar, info, p)
                r_rows.append(row)
                r_parts.extend(p)
            return key, r_rows, r_parts

        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(run_rule, keys))

        audit_jobs = []
        for key, r_rows, r_parts in results:
            rows.extend(r_rows)
            parts.extend(r_parts)
            # Group parts by case for audit
            for row in r_rows:
                if audit_flag and row["case"] in ("base", "joint") and row["dead"] < 0:
                    cp = [x for x in r_parts if x[6] == row["case"]]
                    audit_jobs.append((row, cp))
                if row["invalid"] or row["dead"] >= 0:
                    print(f"  rejected {w} {key} {row['case']} inv={int(row['invalid'])} dead={int(row['dead'])}", flush=True)

        print(
            f"{w}: simulated {len(keys) * len(s.costs)} runs in {time.time() - tw:.1f}s "
            f"(auditing {len(audit_jobs)} base/joint surviving accounts)",
            flush=True,
        )

        if audit_flag and audit_jobs:
            ta = time.time()
            for idx, (row, cp) in enumerate(audit_jobs, 1):
                item = SimpleNamespace(
                    **row, sizing="targets", action="joint", share=25,
                    id=f"{row['rule']}/{row['case']}",
                )
                cuts_df = pd.DataFrame(
                    cp,
                    columns="step window coins rule hours mode case unit i j initial final net".split(),
                )
                result, contrib = verifier(w, z, mark, b, (t, v, t), item, cuts_df)
                checks.append(result)
                legs.extend(contrib)
                if idx % 20 == 0 or idx == len(audit_jobs):
                    print(f"  {w} audited {idx}/{len(audit_jobs)} ({time.time() - ta:.1f}s)", flush=True)

        del z, mark, b
        gc.collect()

    tables = baseline.summarize(rows, parts)
    p = tables["periods"]
    p["step"] = 60
    p["hours"] = 1
    q = tables["summary"]
    a = tables["accounts"]
    for k, src in [("rejected", "invalid"), ("depleted", "dead")]:
        q[k] = [
            int((a.loc[(a.rule == r.rule) & (a.case == r.case), src] >= (1 if k == "rejected" else 0)).sum())
            for r in q.itertuples()
        ]
    q["pass"] &= (q.rejected == 0) & (q.depleted == 0)

    # Predeclared reporting rank (in-sample diagnostic only)
    q = q.sort_values(
        by=["case", "pass", "depleted", "rejected", "month_loss", "block_loss", "worst_dd", "month_min", "recent"],
        ascending=[True, False, True, True, True, True, False, False, False],
    ).reset_index(drop=True)
    tables["summary"] = q

    for name, table in tables.items():
        record_csv(name, table, gz=True)
    if audit_flag:
        record_csv("audit", pd.DataFrame(checks), gz=True)
        record_csv("legs", pd.DataFrame(legs), gz=True)
    print(f"done simulate in {time.time() - t0:.1f}s: {len(a)} accounts, {len(p)} periods, {len(checks)} audits", flush=True)


def directions():
    dual = capacity.dual
    t, weights = stored("older")
    bars = np.arange(dual.I, dual.J)
    idx = (t + 1).searchsorted(bars, "right") - 1
    assert np.all((t[idx] < bars) & (t[idx] + 61 > bars))
    flags = {}
    for k, h in weights.items():
        if not k.endswith("_g4"):
            continue
        bk = k[:-3]
        flags[bk] = (h[idx] > 0).astype("u1") + 2 * (h[idx] < 0).astype("u1")
    flags["combined_raw"] = np.bitwise_or.reduce([flags[k] for k in flags if k.startswith("raw_")])
    flags["combined_rel"] = np.bitwise_or.reduce([flags[k] for k in flags if k.startswith("rel")])
    flags["combined_all"] = np.bitwise_or.reduce([flags["combined_raw"], flags["combined_rel"]])
    flags["assets"] = 3 * (flags["combined_all"] > 0).astype("u1")
    return flags


def run_bounds():
    dual = capacity.dual
    cases = directions()
    rows = []
    for j, c in enumerate(s.A):
        p, y, tape, ref = dual.tickets(c, j, dual.n.load_tape(c), 5)
        full = capacity.extreme(p, y, tape, ref, False)
        for k, z in cases.items():
            f = z[:, j].tobytes()
            i = capacity.bound(p, y, tape, ref, f)
            rows.append(
                dict(
                    coin=c, rule=k, free=full, value=min(i, full), unclipped=i,
                    long=f.count(1), short=f.count(2), both=f.count(3),
                )
            )
        print(f"bounds {c} done", flush=True)
    df = pd.DataFrame(rows)
    values = df.groupby("rule")[["free", "value"]].sum()
    values["required"] = str(dual.need)
    values["limit"] = values.value.map(lambda x: dual.n.ceiling(100000 * int(x), dual.need) / 100)
    values["excluded"] = values.value.map(int) < dual.need
    print(values[["limit", "excluded"]].to_string(), flush=True)
    for name, x in [("permissions", df), ("bounds", values.reset_index())]:
        for k in ("free", "value", "unclipped"):
            if k in x:
                x[k] = x[k].map(str)
        record_csv(name, x, gz=True)


if __name__ == "__main__":
    if "--bounds" in sys.argv:
        run_bounds()
    else:
        simulate(audit_flag="--no-audit" not in sys.argv)
