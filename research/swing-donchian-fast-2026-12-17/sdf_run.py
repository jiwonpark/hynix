"""Strict minute-level trim.so audit for sub-hourly Donchian breakout scaling (18 rules)."""
import gc
import hashlib
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
import pandas as pd

BASE = Path(__file__).resolve().parent
STUDY_ROOT = Path(os.environ.get("STUDY_ROOT", "/Users/jiwon/.codex/visualizations/2026/09/12/01a09336-83b7-71c3-9d86-4ee240caeb60"))
RESEARCH_ROOT = os.environ.get("RESEARCH_ROOT", "/private/tmp/macd-spans-20261214.zRxTUU/transitions/pivots/capture/predictors/research")
os.chdir(RESEARCH_ROOT)
_dirs = "joint-scenarios balanced-execution signal-capacity trim-floor persistence barrier-time side-prints inventory-cost market-curvature step-orders volume-balance alignment-effect spot-leads activity-exit broad-transfer turnover-transfer cash-direction peer-disagreement pressure-return thresholds phases reversal defaults exposure prints exercise bursts decision extremes reserve race ladder roundtrip taker footprint fill-risk eth quick scale approach magnitude recurrent policy rebalance confirmation crossings duration defer cash-cost retrace activity tail capacity days discovery cascades offsets matching ranks order cadence resting attribution denominations clock exits slices events".split()
sys.path[:0] = [f"{STUDY_ROOT}/swing-{d}" for d in _dirs] + [f"{STUDY_ROOT}/swing", "."]

import safety as s
import four_state as raw
import simulate_flat as baseline
import reconcile_trim as engine
from check import intervals

COINS = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE"]
# Include optimistic 2 bp/side proxy (instant fill, no queue/adverse selection)
CASES = {
    "noCommission": (1, 5, 0.0, 0.0),
    "maker2": (1, 5, 0.0002, 0.0),
    "base": (1, 5, 0.0005, 0.0),
    "delay": (5, 5, 0.0005, 0.0),
    "joint": (5, 5, 0.001, 0.0),
}


def make_execute(step_min):
    def execute_step(z, t, h, mark, b, share, case, log=False):
        lag, lev, fee, slip = CASES[case]
        n = len(z) - 1
        tm = np.ascontiguousarray(t, dtype="i")
        assert lev == 5 and (len(tm) <= 1 or (np.diff(tm) == step_min).all())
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
            np.testing.assert_allclose(
                e[-1],
                1000.0 + r["pnl"] - r["commissions"] - r["slippage"] + r["funding"],
                rtol=1e-9, atol=1e-6,
            )
        return e, r, trace
    return execute_step


def donchian_dir(hi, lo, cl, n_ent, n_ex, gate=None):
    """Fast causal Donchian channel state (-1/0/+1) with optional entry-only gate."""
    n = len(cl)
    out = np.zeros(n, "i1")
    st = max(n_ent, n_ex)
    if n <= st:
        return out
    hh = sliding_window_view(hi, n_ent).max(axis=-1)[st - n_ent : n - n_ent].tolist()
    ll = sliding_window_view(lo, n_ent).min(axis=-1)[st - n_ent : n - n_ent].tolist()
    eh = sliding_window_view(hi, n_ex).max(axis=-1)[st - n_ex : n - n_ex].tolist()
    el = sliding_window_view(lo, n_ex).min(axis=-1)[st - n_ex : n - n_ex].tolist()
    cl_a = cl[st:].tolist()
    res = [0] * (n - st)
    cur = 0
    if gate is None:
        for k, (c, h1, l1, h2, l2) in enumerate(zip(cl_a, hh, ll, eh, el)):
            if cur == 1 and c < l2:
                cur = 0
            elif cur == -1 and c > h2:
                cur = 0
            if cur == 0:
                if c > h1:
                    cur = 1
                elif c < l1:
                    cur = -1
            res[k] = cur
    else:
        ga = gate[st:].tolist()
        for k, (c, h1, l1, h2, l2, g) in enumerate(zip(cl_a, hh, ll, eh, el, ga)):
            if cur == 1 and c < l2:
                cur = 0
            elif cur == -1 and c > h2:
                cur = 0
            if cur == 0:
                if c > h1 and g == 1:
                    cur = 1
                elif c < l1 and g == -1:
                    cur = -1
            res[k] = cur
    out[st:] = res
    return out


def freeze_weights(sig, raw_wt):
    changed = np.empty_like(sig, dtype=bool)
    changed[0] = True
    changed[1:] = sig[1:] != sig[:-1]
    masked = np.where(changed, raw_wt, np.nan)
    return pd.DataFrame(masked).ffill().fillna(0.0).to_numpy(dtype="f8")


def cap_gross(wt, cap=2.0):
    gr = np.abs(wt).sum(axis=1, keepdims=True)
    return np.ascontiguousarray(np.where(gr > cap, wt * (cap / np.maximum(gr, 1e-12)), wt), dtype="f8")


def resample_5m(times, vals_mat, step_min):
    """Aggregate 5m close matrix (N, 6) into step_min bars (strictly closed at bar end)."""
    k = step_min // 5
    ei = np.flatnonzero(times % step_min == 0)
    ei = ei[ei >= k - 1]
    ut = times[ei]
    if k == 1:
        cl = vals_mat[ei]
        return ut, cl, cl, cl
    idx = ei[:, None] - np.arange(k - 1, -1, -1)
    blk = vals_mat[idx]  # (T, k, 6)
    return ut, blk.max(axis=1), blk.min(axis=1), vals_mat[ei]


def build_all_signals():
    ref = pd.read_csv(STUDY_ROOT / "swing-macd-slices" / "sources.csv")
    times = None
    cols = []
    for coin in COINS:
        a, x = raw.perp(coin, True)
        b, y = raw.perp(coin, False)
        assert a[-1] + 5 == b[0]
        t_c = np.r_[a, b]
        v_c = np.r_[x, y]
        assert np.all(np.diff(t_c) == 5) and t_c[-1] == raw.end
        daily = t_c % 1440 == 0
        digest = ref[(ref.source == "perp") & (ref.coin == coin)].digest.item()
        assert hashlib.sha256(t_c[daily].tobytes() + v_c[daily].tobytes()).hexdigest() == digest
        if times is None:
            times = t_c
        else:
            assert np.array_equal(times, t_c)
        cols.append(v_c)
        print(f"loaded {coin} ({len(t_c)} 5m bars, digest OK)", flush=True)
    V = np.column_stack(cols)  # (N5, 6)

    # Shared 1h trailing 168h realized volatility (causal)
    t60, _, _, c60 = resample_5m(times, V, 60)
    rets60 = np.vstack([np.zeros((1, 6)), np.diff(c60, axis=0) / c60[:-1]])
    vol60 = pd.DataFrame(rets60).rolling(168).std().to_numpy() * np.sqrt(8760.0)
    vol60 = np.where(np.isfinite(vol60), np.maximum(vol60, 0.15), 1.0)

    def sma_regime(reg_step_min, ut):
        rt, _, _, rc = resample_5m(times, V, reg_step_min)
        sma16 = pd.DataFrame(rc).rolling(16).mean().to_numpy()
        sma32 = pd.DataFrame(rc).rolling(32).mean().to_numpy()
        r32 = np.where(rc > sma32, 1, np.where(rc < sma32, -1, 0)).astype("i1")
        r16 = np.where(sma16 > sma32, 1, np.where(sma16 < sma32, -1, 0)).astype("i1")
        rboth = np.where((r32 == 1) & (r16 == 1), 1, np.where((r32 == -1) & (r16 == -1), -1, 0)).astype("i1")
        ix = rt.searchsorted(ut, "right") - 1
        assert ix[ut >= raw.old].min() >= 64
        ix = np.maximum(ix, 0)
        assert np.all(rt[ix[ut >= raw.old]] <= ut[ut >= raw.old])
        return r32[ix], rboth[ix]

    # Pre-registered 18 rules: (name, step_min, n_ent, n_ex, reg_kind)
    # reg_kind: 'dMA32g' (1D entry-gate), 'sMA32g' (24*TF entry-gate), 'dboth' (1D hard gate), 'none'
    SPECS = [
        ("m5_24_12_dMA32g_v10_frz", 5, 24, 12, "dMA32g"),
        ("m15_24_12_dMA32g_v10_frz", 15, 24, 12, "dMA32g"),
        ("m30_24_12_dMA32g_v10_frz", 30, 24, 12, "dMA32g"),
        ("m60_24_12_dMA32g_v10_frz", 60, 24, 12, "dMA32g"),
        ("m5_24_12_sMA32g_v10_frz", 5, 24, 12, "sMA32g"),
        ("m15_24_12_sMA32g_v10_frz", 15, 24, 12, "sMA32g"),
        ("m30_24_12_sMA32g_v10_frz", 30, 24, 12, "sMA32g"),
        ("m5_24_12_dboth_v10_frz", 5, 24, 12, "dboth"),
        ("m15_24_12_dboth_v10_frz", 15, 24, 12, "dboth"),
        ("m30_24_12_dboth_v10_frz", 30, 24, 12, "dboth"),
        ("m60_24_12_dboth_v10_frz", 60, 24, 12, "dboth"),
        ("m5_24_12_none_v10_frz", 5, 24, 12, "none"),
        ("m15_24_12_none_v10_frz", 15, 24, 12, "none"),
        ("m30_24_12_none_v10_frz", 30, 24, 12, "none"),
        ("m15_96_48_dMA32g_v10_frz", 15, 96, 48, "dMA32g"),
        ("m30_48_24_dMA32g_v10_frz", 30, 48, 24, "dMA32g"),
        ("m15_48_24_dMA32g_v10_frz", 15, 48, 24, "dMA32g"),
        ("m5_48_24_dMA32g_v10_frz", 5, 48, 24, "dMA32g"),
    ]
    assert len(SPECS) == 18

    panels = {w: {} for w in s.fixed}  # w -> rule -> (step_min, ts, wt)
    causality_checked = False
    for step_min in (5, 15, 30, 60):
        tf_specs = [sp for sp in SPECS if sp[1] == step_min]
        ut, HI, LO, CL = resample_5m(times, V, step_min)
        iv = np.maximum(t60.searchsorted(ut, "right") - 1, 0)
        VOL = vol60[iv]
        d32, dboth = sma_regime(1440, ut)
        s32, _ = sma_regime(step_min * 24, ut) if step_min < 60 else (d32, dboth)

        # Precompute window slice indices
        wslices = {}
        for w in s.fixed:
            first, days = s.windows[w]
            ts = np.arange((-first) % step_min, days * 1440 - 6, step_min, dtype="i8")
            ix = ut.searchsorted(first + ts, "right") - 1
            assert ix.min() >= 200 and np.array_equal(ut[ix], first + ts)
            wslices[w] = (ts, ix)

        raw_cache = {}
        for name, _, ne, nx, rkind in tf_specs:
            if rkind == "dMA32g":
                sig = np.column_stack([donchian_dir(HI[:, j], LO[:, j], CL[:, j], ne, nx, d32[:, j]) for j in range(6)])
            elif rkind == "sMA32g":
                sig = np.column_stack([donchian_dir(HI[:, j], LO[:, j], CL[:, j], ne, nx, s32[:, j]) for j in range(6)])
            elif rkind in ("none", "dboth"):
                ck = (ne, nx)
                if ck not in raw_cache:
                    raw_cache[ck] = np.column_stack([donchian_dir(HI[:, j], LO[:, j], CL[:, j], ne, nx) for j in range(6)])
                base_sig = raw_cache[ck]
                if rkind == "none":
                    sig = base_sig
                else:
                    sig = np.where(base_sig == dboth, base_sig, 0).astype("i1")
            else:
                raise ValueError(rkind)

            if not causality_checked and name == "m5_24_12_none_v10_frz":
                cut = int(ut.searchsorted(raw.old)) + 20000
                np.testing.assert_array_equal(
                    donchian_dir(HI[: cut + 1, 0], LO[: cut + 1, 0], CL[: cut + 1, 0], 24, 12),
                    sig[: cut + 1, 0],
                )
                causality_checked = True
                print(f"truncation causality verified on 5m BTC Don(24/12) at idx {cut}", flush=True)

            raw_wt = sig.astype("f8") * (0.10 / (VOL * np.sqrt(6.0)))
            wt = cap_gross(freeze_weights(sig, raw_wt), 2.0)
            for w in s.fixed:
                ts, ix = wslices[w]
                panels[w][name] = (step_min, ts, np.ascontiguousarray(wt[ix]))
            print(f"built {name} ({len(ut)} bars)", flush=True)

    assert causality_checked
    del V, times
    gc.collect()
    return panels


def schedule(v, r, key, size, mode):
    return v[key]


def main():
    t0 = time.time()
    panels = build_all_signals()
    rows, parts, checks, legs = [], [], [], []
    execs = {sm: make_execute(sm) for sm in (5, 15, 30, 60)}
    verifiers = {
        sm: FunctionType(engine.verify.__code__, dict(engine.verify.__globals__, schedule=schedule, execute=execs[sm]))
        for sm in (5, 15, 30, 60)
    }

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n)
        b = s.tape(w, z)
        calendar = s.cuts(first, n)
        for k in ("month", "block"):
            np.testing.assert_array_equal(calendar[k], intervals(w, n, first)[k])

        wpanels = panels[w]
        weights_only = {k: v[2] for k, v in wpanels.items()}

        def run_one(key):
            sm, ts, h = wpanels[key]
            ex = execs[sm]
            rr, rp = [], []
            for case in CASES:
                eq, stats, _ = ex(z, ts, h, mark, b, 25, case)
                p = []
                info = dict(
                    window=w, rule=key, hold=sm / 60.0, mode="targets",
                    case=case, signals=int(np.count_nonzero(h)), **stats,
                )
                rr.append(s.summarize(eq, calendar, info, p))
                rp.extend(p)
            return rr, rp

        with ThreadPoolExecutor(max_workers=3) as pool:
            res = list(pool.map(run_one, list(wpanels.keys())))

        for rr, rp in res:
            rows.extend(rr)
            parts.extend(rp)
            for row in rr:
                if row["case"] == "base" and row["dead"] < 0:
                    sm, ts, _ = wpanels[row["rule"]]
                    cp = [x for x in rp if x[6] == "base"]
                    item = SimpleNamespace(**row, sizing="targets", action="joint", share=25, id=f"{row['rule']}/base")
                    cuts_df = pd.DataFrame(cp, columns="step window coins rule hours mode case unit i j initial final net".split())
                    chk, cnt = verifiers[sm](w, z, mark, b, (ts, {row["rule"]: wpanels[row["rule"]][2]}, ts), item, cuts_df)
                    checks.append(chk)
                    legs.extend(cnt)

        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b, wpanels, weights_only
        panels[w] = None
        gc.collect()

    tables = baseline.summarize(rows, parts)
    a = tables["accounts"]; q = tables["summary"]; p = tables["periods"]
    for k, src in [("rejected", "invalid"), ("depleted", "dead")]:
        q[k] = [int((a.loc[(a.rule == r.rule) & (a.case == r.case), src] >= (1 if k == "rejected" else 0)).sum()) for r in q.itertuples()]
    q["pass"] &= (q.rejected == 0) & (q.depleted == 0)
    q["cagr"] = ((1 + q.older / 100) * (1 + q.middle / 100) * (1 + q.recent / 100)) ** (365 / 1395) * 100 - 100
    q["calmar"] = np.where(q.worst_dd.abs() > 0.1, q.cagr / q.worst_dd.abs(), 0.0)

    # Edge & cost economics aggregated across all 3 windows (3 * 1000 USDT starting)
    agg = a.groupby(["rule", "case"])[["fills", "turnover", "commissions", "pnl", "funding", "ending"]].sum().reset_index()
    agg["net_usdt"] = agg["ending"] - 3000.0
    agg["gross_bp"] = np.where(agg["turnover"] > 0, agg["pnl"] / agg["turnover"] * 1e4, 0.0)
    agg["be_bp"] = np.where(agg["turnover"] > 0, (agg["pnl"] + agg["funding"]) / agg["turnover"] * 1e4, 0.0)
    agg["net_bp"] = np.where(agg["turnover"] > 0, agg["net_usdt"] / agg["turnover"] * 1e4, 0.0)
    q = q.merge(agg[["rule", "case", "fills", "turnover", "gross_bp", "be_bp", "net_bp"]], on=["rule", "case"], how="left")
    tables["summary"] = q

    for name, df in tables.items():
        df.to_csv(BASE / f"{name}.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(checks).to_csv(BASE / "audit.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(legs).to_csv(BASE / "legs.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})

    piv = q.pivot(index="rule", columns="case", values="cagr")[["noCommission", "maker2", "base", "delay", "joint"]]
    binfo = q[q.case == "base"].set_index("rule")[["fills", "gross_bp", "be_bp", "net_bp", "worst_dd", "calmar"]]
    out = binfo.join(piv).sort_values("base", ascending=False)
    print("\n=== ALL 18 RULES: BASE ECONOMICS + CAGR BY COST CASE ===")
    print(out.round(2).to_string())

    au = pd.DataFrame(checks)
    qb = q[q.case == "base"]
    print(f"\nPassed: {int(q['pass'].sum())}/{len(q)} | Positive all 3 (base): {len(qb[(qb.older>0)&(qb.middle>0)&(qb.recent>0)])}/{len(qb)}")
    print(f"Audited {len(au)} accounts, {int(au.minutes.sum())} mins, {int(au.fills.sum())} fills, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}", flush=True)


if __name__ == "__main__":
    main()
