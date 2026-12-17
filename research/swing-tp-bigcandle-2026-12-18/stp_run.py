"""Strict trim.so study: Take Profit After Big Candle (20 rules)."""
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
import travel
from check import intervals

COINS = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE"]
CASES = ["noCommission", "base", "delay", "joint"]


def execute60(z, t, h, mark, b, share, case, log=False):
    lag, lev, fee, slip = s.cases[case]
    n = len(z) - 1
    tm = np.ascontiguousarray(t, dtype="i")
    assert lev == 5 and (len(tm) <= 1 or (np.diff(tm) == 60).all())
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


def don_tp_sig(hi, lo, cl, reg, zret24, zcap, zbar=None, tp_thr=None, partial=False, bear_only=False):
    """Causal Don(24/12) + hard dboth + anti-chase + optional big-candle TP (full or partial 0.5)."""
    n = len(cl); out = np.zeros(n, "f8"); st = 24
    hh = sliding_window_view(hi, 24).max(axis=-1)[st - 24 : n - 24].tolist()
    ll = sliding_window_view(lo, 24).min(axis=-1)[st - 24 : n - 24].tolist()
    eh = sliding_window_view(hi, 12).max(axis=-1)[st - 12 : n - 12].tolist()
    el = sliding_window_view(lo, 12).min(axis=-1)[st - 12 : n - 12].tolist()
    cl_a = cl[st:].tolist(); rg_a = reg[st:].tolist()
    za = zret24[st:].tolist()
    zb = zbar[st:].tolist() if zbar is not None else None
    res = [0.0] * (n - st)
    raw_dir = 0   # -1/0/+1 unfiltered Donchian state
    scale = 1.0   # 1.0 or 0.5 (if partial TP triggered)
    tp_flat = False
    for k in range(n - st):
        c = cl_a[k]; rg = rg_a[k]; zr = za[k]
        prev_eff = raw_dir if (raw_dir != 0 and raw_dir == rg and not tp_flat) else 0
        # Normal Donchian exit
        if raw_dir == 1 and c < el[k]:
            raw_dir = 0; scale = 1.0; tp_flat = False
        elif raw_dir == -1 and c > eh[k]:
            raw_dir = 0; scale = 1.0; tp_flat = False
        # Big-candle TP check while in an active aligned signal (not on the exact entry bar)
        if prev_eff != 0 and raw_dir == prev_eff and tp_thr is not None:
            fv = prev_eff * zb[k]
            allow_tp = (not bear_only) or (prev_eff == -1)
            if allow_tp and np.isfinite(fv) and fv >= tp_thr:
                if partial:
                    scale = 0.5
                else:
                    raw_dir = 0; scale = 1.0; tp_flat = False
        # Normal Donchian entry (only when flat and didn't just TP on this bar)
        elif raw_dir == 0 and prev_eff == 0:
            if c > hh[k] and (not np.isfinite(zr) or zr <= zcap):
                raw_dir = 1; scale = 1.0; tp_flat = False
            elif c < ll[k] and (not np.isfinite(zr) or zr >= -zcap):
                raw_dir = -1; scale = 1.0; tp_flat = False
        eff = (raw_dir * scale) if (raw_dir != 0 and raw_dir == rg) else 0.0
        if raw_dir != 0 and raw_dir != rg:
            scale = 1.0
        res[k] = eff
    out[st:] = res
    return out


def always_tp_sig(reg, zbar, tp_thr, cd_bars):
    """Hold daily regime direction; exit flat for cd_bars after a big favorable 1h candle."""
    n = len(reg); out = np.zeros(n, "f8")
    rg_a = reg.tolist(); zb = zbar.tolist()
    cur = 0; cd = 0; prev_rg = 0
    for i in range(n):
        rg = rg_a[i]
        if rg != prev_rg:
            cd = 0  # regime changed; clear cooldown
        prev_rg = rg
        if cd > 0:
            cd -= 1
            cur = 0
        else:
            if cur != 0 and cur == rg and np.isfinite(zb[i]) and cur * zb[i] >= tp_thr:
                cur = 0
                cd = cd_bars
            else:
                cur = rg
        out[i] = float(cur)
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


def load_data():
    ref = pd.read_csv(STUDY_ROOT / "swing-macd-slices" / "sources.csv")
    bt = None; hi_l, lo_l, cl_l = [], [], []
    for coin in COINS:
        a, x = raw.perp(coin, True); b, y = raw.perp(coin, False)
        times = np.r_[a, b]; vals = np.r_[x, y]
        assert np.all(np.diff(times) == 5) and times[-1] == raw.end
        daily = times % 1440 == 0
        digest = ref[(ref.source == "perp") & (ref.coin == coin)].digest.item()
        assert hashlib.sha256(times[daily].tobytes() + vals[daily].tobytes()).hexdigest() == digest
        ei = np.flatnonzero(times % 60 == 0); ei = ei[ei >= 11]
        ut = times[ei]
        if bt is None: bt = ut
        else: assert np.array_equal(bt, ut)
        mat = vals[ei[:, None] - np.arange(11, -1, -1)]
        hi_l.append(mat.max(axis=1)); lo_l.append(mat.min(axis=1)); cl_l.append(vals[ei])
    HI, LO, CL = np.column_stack(hi_l), np.column_stack(lo_l), np.column_stack(cl_l)

    dm = bt % 1440 == 0; dt, dc = bt[dm], CL[dm]
    sma16 = pd.DataFrame(dc).rolling(16).mean().to_numpy()
    sma32 = pd.DataFrame(dc).rolling(32).mean().to_numpy()
    r32 = np.where(dc > sma32, 1, np.where(dc < sma32, -1, 0)).astype("i1")
    r16 = np.where(sma16 > sma32, 1, np.where(sma16 < sma32, -1, 0)).astype("i1")
    rboth = np.where((r32 == 1) & (r16 == 1), 1, np.where((r32 == -1) & (r16 == -1), -1, 0)).astype("i1")
    ix_d = np.maximum(dt.searchsorted(bt, "right") - 1, 0)
    dboth_h = rboth[ix_d]

    rets = np.vstack([np.zeros((1, 6)), np.diff(CL, axis=0) / CL[:-1]])
    vol_h = pd.DataFrame(rets).rolling(168).std().to_numpy()
    vol_ann = np.where(np.isfinite(vol_h), np.maximum(vol_h * np.sqrt(8760.0), 0.15), 1.0)
    vol_24 = np.where(np.isfinite(vol_h), np.maximum(vol_h * np.sqrt(24.0), 0.003), np.nan)

    ret24 = np.full_like(CL, np.nan); ret24[24:] = CL[24:] / CL[:-24] - 1.0
    zret24 = ret24 / vol_24

    # Lagged-vol 1h candle z-score & 4h impulse z-score (strictly causal)
    z1h = np.full_like(CL, np.nan)
    vl1 = np.maximum(vol_h[:-1], 0.0005)
    z1h[1:] = (CL[1:] / CL[:-1] - 1.0) / vl1

    z4h = np.full_like(CL, np.nan)
    vl4 = np.maximum(vol_h[:-4] * np.sqrt(4.0), 0.001)
    z4h[4:] = (CL[4:] / CL[:-4] - 1.0) / vl4
    return bt, HI, LO, CL, dboth_h, vol_ann, zret24, z1h, z4h


def run_diagnostic(bt, CL, dboth_h, z1h):
    """Part A: Forward regime-aligned returns (bp) after a big favorable 1h candle."""
    rows = []
    buckets = [
        ("1_Adverse(<-1.5)", -1e9, -1.5),
        ("2_Normal(-1.5..+1.5)", -1.5, 1.5),
        ("3_BigFav(1.5..2.0)", 1.5, 2.0),
        ("4_BigFav(2.0..2.5)", 2.0, 2.5),
        ("5_BigFav(2.5..3.0)", 2.5, 3.0),
        ("6_HugeFav(>=3.0)", 3.0, 1e9),
    ]
    fwd = {}
    for h in (1, 4, 12, 24, 48):
        f = np.full_like(CL, np.nan); f[:-h] = (CL[h:] / CL[:-h] - 1.0) * 1e4
        fwd[h] = f
    for wname, (first, days) in [(w, s.windows[w]) for w in s.fixed]:
        m = (bt >= first) & (bt < first + days * 1440 - 48 * 60)
        for rv, rlbl in [(1, "BULL"), (-1, "BEAR")]:
            rm = m[:, None] & (dboth_h == rv)
            fz = rv * z1h
            for blbl, lo_b, hi_b in buckets:
                bm = rm & (fz >= lo_b) & (fz < hi_b)
                n_obs = int(bm.sum())
                if n_obs == 0: continue
                rows.append(dict(
                    window=wname, regime=rlbl, bucket=blbl, n=n_obs,
                    aln1=float(np.nanmean(rv * fwd[1][bm])),
                    aln4=float(np.nanmean(rv * fwd[4][bm])),
                    aln12=float(np.nanmean(rv * fwd[12][bm])),
                    aln24=float(np.nanmean(rv * fwd[24][bm])),
                    aln48=float(np.nanmean(rv * fwd[48][bm])),
                ))
    df = pd.DataFrame(rows)
    df.to_csv(BASE / "diagnostic.csv", index=False)
    print("\n=== PART A: FORWARD ALIGNED RETURNS (bp, + = CONTINUATION, - = REVERSAL) AFTER 1H CANDLE ===")
    piv = df.groupby(["regime", "bucket"]).apply(
        lambda g: pd.Series({
            "n": int(g["n"].sum()),
            "f1h": np.average(g["aln1"], weights=g["n"]),
            "f4h": np.average(g["aln4"], weights=g["n"]),
            "f12h": np.average(g["aln12"], weights=g["n"]),
            "f24h": np.average(g["aln24"], weights=g["n"]),
            "f48h": np.average(g["aln48"], weights=g["n"]),
            "f24_old": g.loc[g.window == "older", "aln24"].mean(),
            "f24_mid": g.loc[g.window == "middle", "aln24"].mean(),
            "f24_rec": g.loc[g.window == "recent", "aln24"].mean(),
        }), include_groups=False
    )
    print(piv.round(1).to_string())


def schedule(v, r, key, size, mode):
    return v[key]


def main():
    t0 = time.time()
    bt, HI, LO, CL, dboth_h, vol_ann, zret24, z1h, z4h = load_data()
    print(f"loaded 6-coin 1h data ({len(bt)} bars, digests OK, {time.time()-t0:.1f}s)", flush=True)
    run_diagnostic(bt, CL, dboth_h, z1h)

    def col(fn): return np.column_stack([fn(j) for j in range(6)])
    s_don = col(lambda j: don_tp_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], 1e9))
    s_nc15 = col(lambda j: don_tp_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], 1.5))
    s_always = dboth_h.astype("f8")

    s_tp1h_20 = col(lambda j: don_tp_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], 1.5, z1h[:, j], 2.0))
    s_tp1h_25 = col(lambda j: don_tp_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], 1.5, z1h[:, j], 2.5))
    s_tp1h_30 = col(lambda j: don_tp_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], 1.5, z1h[:, j], 3.0))
    s_tp1h_40 = col(lambda j: don_tp_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], 1.5, z1h[:, j], 4.0))

    s_tp4h_20 = col(lambda j: don_tp_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], 1.5, z4h[:, j], 2.0))
    s_tp4h_25 = col(lambda j: don_tp_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], 1.5, z4h[:, j], 2.5))
    s_tp4h_30 = col(lambda j: don_tp_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], 1.5, z4h[:, j], 3.0))

    s_half_25 = col(lambda j: don_tp_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], 1.5, z1h[:, j], 2.5, partial=True))
    s_half_30 = col(lambda j: don_tp_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], 1.5, z1h[:, j], 3.0, partial=True))

    s_bear_25 = col(lambda j: don_tp_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], 1.5, z1h[:, j], 2.5, bear_only=True))
    s_bear_30 = col(lambda j: don_tp_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], 1.5, z1h[:, j], 3.0, bear_only=True))

    s_alw_30_12 = col(lambda j: always_tp_sig(dboth_h[:, j], z1h[:, j], 3.0, 12))
    s_alw_30_24 = col(lambda j: always_tp_sig(dboth_h[:, j], z1h[:, j], 3.0, 24))
    s_alw_25_24 = col(lambda j: always_tp_sig(dboth_h[:, j], z1h[:, j], 2.5, 24))

    cut = int(bt.searchsorted(raw.old)) + 5000
    np.testing.assert_array_equal(don_tp_sig(HI[:cut+1, 0], LO[:cut+1, 0], CL[:cut+1, 0], dboth_h[:cut+1, 0], zret24[:cut+1, 0], 1.5, z1h[:cut+1, 0], 2.5), s_tp1h_25[:cut+1, 0])
    np.testing.assert_array_equal(always_tp_sig(dboth_h[:cut+1, 0], z1h[:cut+1, 0], 3.0, 24), s_alw_30_24[:cut+1, 0])
    print(f"truncation causality verified at idx {cut}", flush=True)

    sigs_v10 = {
        "don_dboth_frz": s_don,
        "don_nc15_dboth": s_nc15,
        "always_dboth_frz": s_always,
        "don_nc15_tp1h_20": s_tp1h_20,
        "don_nc15_tp1h_25": s_tp1h_25,
        "don_nc15_tp1h_30": s_tp1h_30,
        "don_nc15_tp1h_40": s_tp1h_40,
        "don_nc15_tp4h_20": s_tp4h_20,
        "don_nc15_tp4h_25": s_tp4h_25,
        "don_nc15_tp4h_30": s_tp4h_30,
        "don_nc15_half1h_25": s_half_25,
        "don_nc15_half1h_30": s_half_30,
        "don_nc15_tpbear_25": s_bear_25,
        "don_nc15_tpbear_30": s_bear_30,
        "always_tp1h_30_cd12": s_alw_30_12,
        "always_tp1h_30_cd24": s_alw_30_24,
        "always_tp1h_25_cd24": s_alw_25_24,
    }
    wts_full = {
        k: cap_gross(freeze_weights(sg, sg * (0.10 / (vol_ann * np.sqrt(6.0)))), 2.0)
        for k, sg in sigs_v10.items()
    }

    rows, parts, checks, legs = [], [], [], []
    verifier = FunctionType(engine.verify.__code__, dict(engine.verify.__globals__, schedule=schedule, execute=execute60))

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z); calendar = s.cuts(first, n)
        for k in ("month", "block"):
            np.testing.assert_array_equal(calendar[k], intervals(w, n, first)[k])

        t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8")
        ix1 = bt.searchsorted(first + t1, "right") - 1
        assert np.array_equal(bt[ix1], first + t1)

        tr_ts, _, tr_risk = travel.data(w)
        ir = tr_ts.searchsorted(t1, side="right") - 1
        r1 = np.zeros((len(t1), 6, 2), dtype="f8")
        ok_r = ir >= 0; r1[ok_r] = tr_risk[ir[ok_r]]

        def make_rsize(sg_w):
            al = np.where(sg_w > 0, r1[:, :, 0], np.where(sg_w < 0, r1[:, :, 1], 0.0))
            return cap_gross(freeze_weights(sg_w, sg_w * al * (1.0 / 3.0)), 2.0)

        wdict = {k: np.ascontiguousarray(wt[ix1]) for k, wt in wts_full.items()}
        wdict["don_nc15_rsize"] = make_rsize(s_nc15[ix1])
        wdict["don_nc15_tp1h_30_rsize"] = make_rsize(s_tp1h_30[ix1])
        wdict["always_dboth_rsize"] = make_rsize(s_always[ix1])
        assert len(wdict) == 20

        def run_one(key):
            h = wdict[key]; rr, rp = [], []
            for case in CASES:
                eq, stats, _ = execute60(z, t1, h, mark, b, 25, case)
                p = []
                info = dict(window=w, rule=key, hold=1.0, mode="targets", case=case, signals=int(np.count_nonzero(h)), **stats)
                rr.append(s.summarize(eq, calendar, info, p))
                rp.extend(p)
            return rr, rp

        with ThreadPoolExecutor(max_workers=3) as pool:
            res = list(pool.map(run_one, list(wdict.keys())))

        for rr, rp in res:
            rows.extend(rr); parts.extend(rp)
            for row in rr:
                if row["case"] == "base" and row["dead"] < 0:
                    cp = [x for x in rp if x[6] == "base"]
                    item = SimpleNamespace(**row, sizing="targets", action="joint", share=25, id=f"{row['rule']}/base")
                    cuts_df = pd.DataFrame(cp, columns="step window coins rule hours mode case unit i j initial final net".split())
                    chk, cnt = verifier(w, z, mark, b, (t1, {row["rule"]: wdict[row["rule"]]}, t1), item, cuts_df)
                    checks.append(chk); legs.extend(cnt)

        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b, wdict; gc.collect()

    tables = baseline.summarize(rows, parts)
    a = tables["accounts"]; q = tables["summary"]; p = tables["periods"]
    for k, src in [("rejected", "invalid"), ("depleted", "dead")]:
        q[k] = [int((a.loc[(a.rule == r.rule) & (a.case == r.case), src] >= (1 if k == "rejected" else 0)).sum()) for r in q.itertuples()]
    q["pass"] &= (q.rejected == 0) & (q.depleted == 0)
    q["cagr"] = ((1 + q.older / 100) * (1 + q.middle / 100) * (1 + q.recent / 100)) ** (365 / 1395) * 100 - 100
    q["calmar"] = np.where(q.worst_dd.abs() > 0.1, q.cagr / q.worst_dd.abs(), 0.0)
    agg = a.groupby(["rule", "case"])[["fills", "turnover", "commissions", "pnl", "funding", "ending", "grossMax"]].agg({
        "fills": "sum", "turnover": "sum", "commissions": "sum", "pnl": "sum", "funding": "sum", "ending": "sum", "grossMax": "max"
    }).reset_index()
    agg["be_bp"] = np.where(agg["turnover"] > 0, (agg["pnl"] + agg["funding"]) / agg["turnover"] * 1e4, 0.0)
    q = q.merge(agg[["rule", "case", "fills", "commissions", "be_bp", "grossMax"]], on=["rule", "case"], how="left")
    tables["summary"] = q

    for name, df in tables.items():
        df.to_csv(BASE / f"{name}.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(checks).to_csv(BASE / "audit.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(legs).to_csv(BASE / "legs.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})

    piv = q.pivot(index="rule", columns="case", values="cagr")[CASES]
    binfo = q[q.case == "base"].set_index("rule")[["older", "middle", "recent", "cagr", "worst_dd", "calmar", "month_loss", "month_min", "fills", "be_bp", "grossMax"]]
    binfo["0bp"] = piv["noCommission"]; binfo["delay"] = piv["delay"]; binfo["joint"] = piv["joint"]
    print("\n=== PART B: ALL 20 RULES (SORTED BY BASE CALMAR) ===")
    print(binfo.sort_values("calmar", ascending=False).round(2).to_string())

    au = pd.DataFrame(checks); qb = q[q.case == "base"]
    print(f"\nPassed: {int(q['pass'].sum())}/{len(q)} | Positive all 3 (base): {len(qb[(qb.older>0)&(qb.middle>0)&(qb.recent>0)])}/{len(qb)}")
    print(f"Audited {len(au)} accounts, {int(au.minutes.sum())} mins, {int(au.fills.sum())} fills, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}", flush=True)


if __name__ == "__main__":
    main()
