"""Track B: Full 6-market shared portfolio validation (trim.so) for top ETH regime combos.

Evaluates:
  - 5 pre-registered baseline controls
  - Top 5 combos selected strictly on `older` (2023-2024) ETH (pseudo-OOS on middle/recent)
  - Top 5 combos by worst_net across all 3 ETH windows (in-sample diagnostic only)
across all 6 perpetuals (BTC, ETH, SOL, XRP, BNB, DOGE) at g1 (1x) and g4 (4x)
gross, 5 cost cases, 25% side participation, 5x entry ceiling, plus minute-level
reconcile_trim.verify audits on all surviving base & joint accounts and block-22
hindsight capacity bounds.
"""
import gc
import os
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
from mr_scan import BASE, STUDY_ROOT, build_coin_features, build_regimes

COINS = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE"]
STEPS = {"1h": 60, "4h": 240, "1d": 1440}
BASELINES = [
    ("4h", "hzero", "reverse", "none"),
    ("4h", "hzero", "dh_flip", "none"),
    ("4h", "hzero", "dh_flip", "d_ma32_64"),
    ("4h", "dh", "reverse", "d_ma32_64"),
    ("4h", "dh_turn", "dh_flip", "d_ma16_32"),
]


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


def stateful_signal_dir(ent, reg_arr, reg_none, exit_mode, h, dh, c, ma8):
    """Compute position-independent desired direction (-1/0/+1) strictly from prior signal state."""
    n = len(ent)
    out = np.zeros(n, "i1")
    cur = 0
    streak = 0
    for i in range(n):
        de = int(ent[i])
        rg = int(reg_arr[i])
        d_qual = de if (de != 0 and (reg_none or rg == de)) else 0
        if cur != 0:
            want_exit = False
            if d_qual * cur < 0:
                want_exit = True
            elif exit_mode == "dh_flip":
                if cur * dh[i] < 0.0:
                    want_exit = True
            elif exit_mode == "dh_2":
                streak = streak + 1 if cur * dh[i] < 0.0 else 0
                if streak >= 2:
                    want_exit = True
            elif exit_mode == "h_zero":
                if cur * h[i] < 0.0:
                    want_exit = True
            elif exit_mode == "ma8":
                mv = ma8[i]
                if mv == mv and cur * (c[i] - mv) < 0.0:
                    want_exit = True
            if want_exit:
                cur = 0
                streak = 0
        if cur == 0 and d_qual != 0:
            cur = d_qual
            streak = 0
        out[i] = cur
    return out


def schedule(v, r, key, size, mode):
    return v[key]


def select_candidates():
    df = pd.read_csv(BASE / "eth_combo_scan.csv.gz")
    s5 = df[df.fee_bp == 5].copy()
    chosen = []
    tags = {}

    def add(combo_tuple, tag):
        cid = "_".join(combo_tuple)
        if cid not in tags:
            chosen.append(combo_tuple)
            tags[cid] = tag
        else:
            tags[cid] += "+" + tag

    for c in BASELINES:
        add(c, "base")
    for r in s5[s5.older_n >= 15].sort_values("older_net", ascending=False).head(5).itertuples():
        add((r.tf, r.entry, r.exit, r.regime), "older_top5")
    for r in s5[s5.total_n >= 30].sort_values("worst_net", ascending=False).head(5).itertuples():
        add((r.tf, r.entry, r.exit, r.regime), "insample_top5")
    return chosen, tags


def main():
    t0 = time.time()
    chosen, tags = select_candidates()
    print(f"Validating {len(chosen)} unique combos on 6-market portfolio:", flush=True)
    for c in chosen:
        cid = "_".join(c)
        print(f"  {cid} [{tags[cid]}]", flush=True)

    # Load all 6 coins' features & compute stateful desired directions (strictly before accounts/orders!)
    needed_tfs = sorted({c[0] for c in chosen})
    panels = {}
    for w in s.fixed:
        first, days = s.windows[w]
        for tf in needed_tfs:
            step = STEPS[tf]
            ts = np.arange((-first) % step, days * 1440 - 5, step, dtype="i8")
            panels[(w, tf)] = (ts, {})

    for j, coin in enumerate(COINS):
        feats = build_coin_features(coin)
        reg_maps = {tf: build_regimes(feats, tf) for tf in needed_tfs}
        for c in chosen:
            tf, en, ex, rg = c
            cid = "_".join(c)
            f = feats[tf]
            sig_all = stateful_signal_dir(
                f["ent"][en], reg_maps[tf][rg], rg == "none", ex,
                f["h"], f["dh"], f["c"], f["ma8"],
            )
            for w in s.fixed:
                first, _ = s.windows[w]
                ts, vdict = panels[(w, tf)]
                if cid not in vdict:
                    vdict[cid] = np.zeros((len(ts), 6), "i1")
                ix = f["t"].searchsorted(first + ts, "right") - 1
                assert ix.min() >= 248 and np.array_equal(f["t"][ix], first + ts)
                vdict[cid][:, j] = sig_all[ix]
        print(f"  signals {coin} OK", flush=True)

    rows, parts, checks, legs = [], [], [], []
    verifier = FunctionType(engine.verify.__code__, dict(engine.verify.__globals__, schedule=schedule, execute=execute_step))

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n)
        b = s.tape(w, z)
        calendar = s.cuts(first, n)
        for tf in needed_tfs:
            step = STEPS[tf]
            ts, vdict = panels[(w, tf)]
            weights = {}
            for cid, dmat in vdict.items():
                weights[f"{cid}_g1"] = np.ascontiguousarray(dmat.astype("f8") * (1.0 / 6.0))
                weights[f"{cid}_g4"] = np.ascontiguousarray(dmat.astype("f8") * (4.0 / 6.0))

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
        print(f"  {w} simulated & audited ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b
        gc.collect()

    tables = baseline.summarize(rows, parts)
    a = tables["accounts"]
    q = tables["summary"]
    for k, src in [("rejected", "invalid"), ("depleted", "dead")]:
        q[k] = [int((a.loc[(a.rule == r.rule) & (a.case == r.case), src] >= (1 if k == "rejected" else 0)).sum()) for r in q.itertuples()]
    q["pass"] &= (q.rejected == 0) & (q.depleted == 0)
    q["source"] = q.rule.map(lambda r: tags[r.rsplit("_", 1)[0]])
    tables["summary"] = q
    for name, df in tables.items():
        df.to_csv(BASE / f"port_{name}.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(checks).to_csv(BASE / "port_audit.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(legs).to_csv(BASE / "port_legs.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})

    print("\n=== 6-Market Portfolio Base Summary (g1 = 1x gross) ===")
    qb = q[(q.case == "base") & (q.rule.str.endswith("_g1"))].copy()
    qb["min_win"] = qb[["older", "middle", "recent"]].min(axis=1)
    qb = qb.sort_values("min_win", ascending=False)
    print(qb[["rule", "source", "older", "middle", "recent", "worst_dd", "month_loss", "month_pass", "block_loss"]].round(2).to_string(index=False))

    print("\n=== 6-Market Portfolio Base Summary (g4 = 4x gross) ===")
    qb4 = q[(q.case == "base") & (q.rule.str.endswith("_g4"))].copy()
    qb4["min_win"] = qb4[["older", "middle", "recent"]].min(axis=1)
    qb4 = qb4.sort_values("min_win", ascending=False)
    print(qb4[["rule", "source", "older", "middle", "recent", "worst_dd", "month_loss", "month_pass", "block_loss"]].round(2).to_string(index=False))

    au = pd.DataFrame(checks)
    print(f"\nPassed: {int(q['pass'].sum())}/{len(q)} | Positive all 3 (base): {len(q[(q.case=='base')&(q.older>0)&(q.middle>0)&(q.recent>0)])}/{len(q[q.case=='base'])}")
    print(f"Audited {len(au)} accounts, {int(au.minutes.sum())} mins, {int(au.fills.sum())} fills, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}", flush=True)

    # Block-22 capacity bounds
    dual = capacity.dual
    bars = np.arange(dual.I, dual.J)
    flags = {}
    for c in chosen:
        tf = c[0]; cid = "_".join(c); step = STEPS[tf]
        ts, vdict = panels[("older", tf)]
        idx = (ts + 1).searchsorted(bars, "right") - 1
        assert np.all((ts[idx] < bars) & (ts[idx] + step + 1 > bars))
        v = vdict[cid][idx]
        flags[cid] = (v > 0).astype("u1") + 2 * (v < 0).astype("u1")
    flags["combined_all"] = np.bitwise_or.reduce(list(flags.values()))
    brows = []
    for j, coin in enumerate(COINS):
        p, y, tape, ref = dual.tickets(coin, j, dual.n.load_tape(coin), 5)
        full = capacity.extreme(p, y, tape, ref, False)
        for k, fl in flags.items():
            val = capacity.bound(p, y, tape, ref, fl[:, j].tobytes())
            brows.append(dict(coin=coin, rule=k, free=full, value=min(val, full)))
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
