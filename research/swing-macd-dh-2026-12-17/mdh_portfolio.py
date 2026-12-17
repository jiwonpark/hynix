"""Track B: Six-market shared portfolio replay & block-22 bounds for MACD dH sign changes."""
import gc
import hashlib
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

import safety as s
import four_state as raw
import simulate_flat as baseline
import reconcile_trim as engine
import feasible_joint as capacity
from check import intervals
from mdh_eth import BASE, STUDY_ROOT, calc_macd, rule_votes, ref_lib

COINS = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE"]
TFS = [("1h", 60), ("4h", 240), ("1d", 1440)]
RULES = ["dh", "hzero", "dh_turn"]
SCALES = [("g1", 1.0), ("g4", 4.0)]


def execute_step(z, t, h, mark, b, share, case, log=False):
    lag, lev, fee, slip = s.cases[case]
    n = len(z) - 1
    tm = np.ascontiguousarray(t, dtype="i")
    assert lev == 5 and (len(tm) <= 1 or (np.diff(tm) > 0).all())
    assert all(m.flags.c_contiguous for m in [tm, z, b, mark, h, s.bounds])
    e = np.zeros(n + 1)
    a = np.zeros(len(s.names))
    trace = np.zeros((n, 12)) if log else None
    addr = lambda v: v.ctypes.data
    rc = s.lib(
        addr(z), n, addr(tm), int(tm.searchsorted(n - lag)), addr(h),
        addr(s.bounds), addr(mark), addr(b), lag, fee, slip, share / 100.0,
        addr(e), addr(a), addr(trace) if log else None,
    )
    assert not rc, f"trim.so rc={rc}"
    r = dict(zip(s.names, a))
    assert np.isfinite(e).all()
    if r["dead"] < 0:
        assert e.min() > 0
        np.testing.assert_allclose(e[-1], 1000.0 + r["pnl"] - r["commissions"] - r["slippage"] + r["funding"], rtol=1e-9, atol=1e-6)
    return e, r, trace


def load_signals():
    ref = pd.read_csv(STUDY_ROOT / "swing-macd-slices" / "sources.csv")
    # Build (tf, window) -> (t_offsets, {rule: (N, 6) int8})
    panels = {}
    for w in s.fixed:
        first, days = s.windows[w]
        for tf_name, step in TFS:
            ts = np.arange((-first) % step, days * 1440 - 5, step, dtype="i8")
            panels[(w, tf_name)] = (ts, {r: np.zeros((len(ts), 6), "i1") for r in RULES})

    for j, coin in enumerate(COINS):
        a, x = raw.perp(coin, True)
        b, y = raw.perp(coin, False)
        assert a[-1] + 5 == b[0]
        times = np.r_[a, b]
        vals = np.r_[x, y]
        assert np.all(np.diff(times) == 5) and times[0] % 5 == 0 and times[-1] == raw.end
        daily = times % 1440 == 0
        digest = ref[(ref.source == "perp") & (ref.coin == coin)].digest.item()
        assert hashlib.sha256(times[daily].tobytes() + vals[daily].tobytes()).hexdigest() == digest

        for tf_name, step in TFS:
            mask = times % step == 0
            ut = times[mask]
            uv = np.ascontiguousarray(vals[mask], dtype="f8")
            st, _, _, oh, odh = calc_macd(uv)
            ref_st = np.zeros(len(uv), "i1")
            ref_cr = np.zeros(len(uv), "i1")
            ref_lib(uv.ctypes.data, len(uv), ref_st.ctypes.data, ref_cr.ctypes.data)
            np.testing.assert_array_equal(st, ref_st)
            votes = rule_votes(oh, odh, 248)
            for w in s.fixed:
                first, _ = s.windows[w]
                ts, vdict = panels[(w, tf_name)]
                ix = ut.searchsorted(first + ts, "right") - 1
                assert ix.min() >= 248 and np.array_equal(ut[ix], first + ts)
                for r in RULES:
                    vdict[r][:, j] = votes[r][ix]
        print(f"portfolio signals {coin} OK", flush=True)
    return panels


def schedule(v, r, key, size, mode):
    return v[key]


def main():
    t0 = time.time()
    panels = load_signals()
    rows = []
    parts = []
    checks = []
    legs = []
    verifier = FunctionType(engine.verify.__code__, dict(engine.verify.__globals__, schedule=schedule, execute=execute_step))

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n)
        b = s.tape(w, z)
        calendar = s.cuts(first, n)
        for tf_name, step in TFS:
            ts, vdict = panels[(w, tf_name)]
            weights = {}
            for r in RULES:
                for sname, G in SCALES:
                    weights[f"{r}_{tf_name}_{sname}"] = np.ascontiguousarray(vdict[r].astype("f8") * (G / 6.0))

            def run_one(key):
                h = weights[key]
                rr, rp = [], []
                for case in s.costs:
                    eq, stats, _ = execute_step(z, ts, h, mark, b, 25, case)
                    p = []
                    info = dict(window=w, rule=key, hold=step // 60, mode="targets", case=case, signals=int(np.count_nonzero(h)), **stats)
                    rr.append(s.summarize(eq, calendar, info, p))
                    rp.extend(p)
                return rr, rp

            with ThreadPoolExecutor(max_workers=3) as pool:
                res = list(pool.map(run_one, list(weights.keys())))

            for rr, rp in res:
                rows.extend(rr)
                parts.extend(rp)
                for row in rr:
                    if row["case"] in ("base", "joint") and row["dead"] < 0:
                        cp = [x for x in rp if x[6] == row["case"]]
                        item = SimpleNamespace(**row, sizing="targets", action="joint", share=25, id=f"{row['rule']}/{row['case']}")
                        cuts_df = pd.DataFrame(cp, columns="step window coins rule hours mode case unit i j initial final net".split())
                        chk, cnt = verifier(w, z, mark, b, (ts, weights, ts), item, cuts_df)
                        checks.append(chk)
                        legs.extend(cnt)
        print(f"{w} simulated & audited ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b
        gc.collect()

    tables = baseline.summarize(rows, parts)
    a = tables["accounts"]
    q = tables["summary"]
    for k, src in [("rejected", "invalid"), ("depleted", "dead")]:
        q[k] = [int((a.loc[(a.rule == r.rule) & (a.case == r.case), src] >= (1 if k == "rejected" else 0)).sum()) for r in q.itertuples()]
    q["pass"] &= (q.rejected == 0) & (q.depleted == 0)
    tables["summary"] = q
    for name, df in tables.items():
        df.to_csv(BASE / f"port_{name}.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(checks).to_csv(BASE / "port_audit.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(legs).to_csv(BASE / "port_legs.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})

    print("\n=== 6-Market Portfolio Base Summary ===")
    qb = q[q.case == "base"].sort_values(["pass", "month_loss", "block_loss", "worst_dd"], ascending=[False, True, True, False])
    min_end = a[a.case == "base"].groupby("rule").ending.min()
    qb = qb.copy()
    qb["min_end"] = qb.rule.map(min_end)
    print(qb[["rule", "older", "middle", "recent", "worst_dd", "month_loss", "month_pass", "block_loss", "block_pass", "min_end"]].round(2).to_string(index=False))

    au = pd.DataFrame(checks)
    print(f"Audited {len(au)} accounts, {int(au.minutes.sum())} mins, {int(au.fills.sum())} fills, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}", flush=True)

    # Block-22 capacity bounds
    dual = capacity.dual
    bars = np.arange(dual.I, dual.J)
    flags = {}
    for tf_name, step in TFS:
        ts, vdict = panels[("older", tf_name)]
        idx = (ts + 1).searchsorted(bars, "right") - 1
        assert np.all((ts[idx] < bars) & (ts[idx] + step + 1 > bars))
        for r in RULES:
            v = vdict[r][idx]
            flags[f"{r}_{tf_name}"] = (v > 0).astype("u1") + 2 * (v < 0).astype("u1")
    flags["combined_dh"] = np.bitwise_or.reduce([flags[f"dh_{tf}"] for tf, _ in TFS])
    flags["combined_all"] = np.bitwise_or.reduce(list(flags.values()))
    flags["assets"] = 3 * (flags["combined_all"] > 0).astype("u1")

    brows = []
    for j, c in enumerate(COINS):
        p, y, tape, ref = dual.tickets(c, j, dual.n.load_tape(c), 5)
        full = capacity.extreme(p, y, tape, ref, False)
        for k, fl in flags.items():
            fbytes = fl[:, j].tobytes()
            val = capacity.bound(p, y, tape, ref, fbytes)
            brows.append(dict(coin=c, rule=k, free=full, value=min(val, full)))
    bdf = pd.DataFrame(brows)
    vals = bdf.groupby("rule")[["free", "value"]].sum()
    vals["limit"] = vals.value.map(lambda x: dual.n.ceiling(100000 * int(x), dual.need) / 100)
    vals["excluded"] = vals.value.map(int) < dual.need
    vals = vals.reset_index().sort_values("limit", ascending=False)
    for k in ("free", "value"):
        vals[k] = vals[k].map(str)
    vals.to_csv(BASE / "port_bounds.csv", index=False)
    print("\n=== Block-22 Capacity Bounds ===")
    print(vals[["rule", "limit", "excluded"]].to_string(index=False))


if __name__ == "__main__":
    main()
