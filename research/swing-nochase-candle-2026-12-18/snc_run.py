"""Strict trim.so study: Entry-Candle Anti-Chasing (20 rules)."""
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


def always_tsl_nc(cl, reg, vol24, sl_sig=2.0, cd_bars=24, z_arr=None, z_cap=None):
    """Hold daily regime direction with trailing stop; when flat & ready to enter, wait while side * z_arr > z_cap."""
    n = len(cl); out = np.zeros(n, "f8")
    cl_a = cl.tolist(); rg_a = reg.tolist(); va = vol24.tolist()
    za = z_arr.tolist() if z_arr is not None else None
    cur = 0; cd = 0; prev_rg = 0; ref_px = 0.0; dist = 0.0
    for i in range(n):
        c = cl_a[i]; rg = rg_a[i]; v24 = va[i]
        if rg != prev_rg:
            cd = 0
            if cur != rg: cur = 0
        prev_rg = rg
        if cd > 0:
            cd -= 1; cur = 0
        elif cur != 0 and cur == rg and sl_sig is not None:
            if cur == 1 and c > ref_px: ref_px = c
            elif cur == -1 and c < ref_px: ref_px = c
            if cur * (c / ref_px - 1.0) <= -dist:
                cur = 0; cd = cd_bars
        elif cur == 0 and rg != 0:
            blocked = False
            if za is not None and z_cap is not None and np.isfinite(za[i]):
                if rg * za[i] > z_cap:
                    blocked = True
            if not blocked:
                cur = rg; ref_px = c; dist = (sl_sig * v24) if sl_sig is not None else 0.0
        elif rg == 0:
            cur = 0
        out[i] = float(cur)
    return out


def don_nc_sig(hi, lo, cl, reg, vol24, z1=None, cap1=None, z2=None, cap2=None, sl_sig=None):
    """Don(24/12) + hard dboth + optional 1- or 2-filter entry anti-chase + optional initial SL."""
    n = len(cl); out = np.zeros(n, "f8"); st = 24
    hh = sliding_window_view(hi, 24).max(axis=-1)[st - 24 : n - 24].tolist()
    ll = sliding_window_view(lo, 24).min(axis=-1)[st - 24 : n - 24].tolist()
    eh = sliding_window_view(hi, 12).max(axis=-1)[st - 12 : n - 12].tolist()
    el = sliding_window_view(lo, 12).min(axis=-1)[st - 12 : n - 12].tolist()
    cl_a = cl[st:].tolist(); rg_a = reg[st:].tolist(); va = vol24[st:].tolist()
    za1 = z1[st:].tolist() if z1 is not None else None
    za2 = z2[st:].tolist() if z2 is not None else None
    res = [0.0] * (n - st)
    raw_dir = 0; ref_px = 0.0; dist = 0.0
    for k in range(n - st):
        c = cl_a[k]; rg = rg_a[k]; v24 = va[k]
        prev_eff = raw_dir if (raw_dir != 0 and raw_dir == rg) else 0
        if raw_dir == 1 and c < el[k]: raw_dir = 0
        elif raw_dir == -1 and c > eh[k]: raw_dir = 0
        if prev_eff != 0 and raw_dir == prev_eff and sl_sig is not None:
            if prev_eff * (c / ref_px - 1.0) <= -dist:
                raw_dir = 0
        elif raw_dir == 0 and prev_eff == 0:
            cand = 1 if c > hh[k] else (-1 if c < ll[k] else 0)
            if cand != 0:
                ok = True
                if za1 is not None and cap1 is not None and np.isfinite(za1[k]) and cand * za1[k] > cap1:
                    ok = False
                if ok and za2 is not None and cap2 is not None and np.isfinite(za2[k]) and cand * za2[k] > cap2:
                    ok = False
                if ok:
                    raw_dir = cand; ref_px = c; dist = (sl_sig * v24) if sl_sig is not None else 0.0
        res[k] = float(raw_dir) if (raw_dir != 0 and raw_dir == rg) else 0.0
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
    vol_24 = np.where(np.isfinite(vol_h), np.maximum(vol_h * np.sqrt(24.0), 0.005), 0.03)

    z1h = np.full_like(CL, np.nan); z1h[1:] = (CL[1:] / CL[:-1] - 1.0) / np.maximum(vol_h[:-1], 0.0005)
    z4h = np.full_like(CL, np.nan); z4h[4:] = (CL[4:] / CL[:-4] - 1.0) / np.maximum(vol_h[:-4] * 2.0, 0.001)
    z24h = np.full_like(CL, np.nan); z24h[24:] = (CL[24:] / CL[:-24] - 1.0) / vol_24[24:]
    return bt, HI, LO, CL, dboth_h, vol_ann, vol_24, z1h, z4h, z24h


def run_entry_diagnostic(bt, CL, sigs_dict, z1h, z24h):
    """Part A: Trade outcome by entry-candle favorable z-score."""
    rows = []
    b1 = [("<0σ (pullback)", -1e9, 0.0), ("0..0.5σ", 0.0, 0.5), ("0.5..1.0σ", 0.5, 1.0),
          ("1.0..1.5σ", 1.0, 1.5), ("1.5..2.0σ", 1.5, 2.0), ("≥2.0σ (huge)", 2.0, 1e9)]
    b24 = [("<0σ (pullback)", -1e9, 0.0), ("0..0.5σ", 0.0, 0.5), ("0.5..1.0σ", 0.5, 1.0),
           ("1.0..1.5σ", 1.0, 1.5), ("≥1.5σ (huge)", 1.5, 1e9)]
    for sname, sarr in sigs_dict.items():
        trs = []
        for wname, (first, days) in [(w, s.windows[w]) for w in s.fixed]:
            idx = np.flatnonzero((bt >= first) & (bt < first + days * 1440))
            for j in range(6):
                cur = 0; epx = 0.0; ez1 = np.nan; ez24 = np.nan
                for i in idx:
                    sg = int(np.sign(sarr[i, j])); c = float(CL[i, j])
                    if cur != 0 and sg != cur:
                        trs.append((cur * (c / epx - 1.0) * 1e4, cur * ez1, cur * ez24))
                        cur = 0
                    if cur == 0 and sg != 0:
                        cur = sg; epx = c; ez1 = float(z1h[i, j]); ez24 = float(z24h[i, j])
        df = pd.DataFrame(trs, columns=["ret_bp", "fz1", "fz24"])
        tot_l = max(1, int((df.ret_bp <= 0).sum()))
        for metric, col, buckets in [("fz_1h", "fz1", b1), ("fz_24h", "fz24", b24)]:
            for lbl, lo_b, hi_b in buckets:
                sub = df[(df[col] >= lo_b) & (df[col] < hi_b)]
                if len(sub) == 0: continue
                nl = int((sub.ret_bp <= 0).sum())
                rows.append(dict(
                    rule=sname, metric=metric, bucket=lbl, n=len(sub),
                    win_pct=round(float((sub.ret_bp > 0).mean() * 100), 1),
                    mean_bp=round(float(sub.ret_bp.mean()), 1),
                    sum_pct=round(float(sub.ret_bp.sum() / 100.0), 1),
                    loss_share_pct=round(100.0 * nl / tot_l, 1),
                ))
    out = pd.DataFrame(rows)
    out.to_csv(BASE / "diagnostic.csv", index=False)
    print("\n=== PART A: TRADE OUTCOMES BY ENTRY-CANDLE FAVORABLE Z-SCORE ===")
    print(out.to_string(index=False))


def schedule(v, r, key, size, mode):
    return v[key]


def main():
    t0 = time.time()
    bt, HI, LO, CL, dboth_h, vol_ann, vol_24, z1h, z4h, z24h = load_data()
    print(f"loaded 6-coin 1h data ({len(bt)} bars, digests OK, {time.time()-t0:.1f}s)", flush=True)

    def col(fn): return np.column_stack([fn(j) for j in range(6)])
    s_atsl = col(lambda j: always_tsl_nc(CL[:, j], dboth_h[:, j], vol_24[:, j], sl_sig=2.0, cd_bars=24))
    s_alw = dboth_h.astype("f8")
    s_don = col(lambda j: don_nc_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], vol_24[:, j]))
    s_don_24_15 = col(lambda j: don_nc_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], vol_24[:, j], z24h[:, j], 1.5))

    run_entry_diagnostic(bt, CL, {"always_tsl20": s_atsl, "don_dboth": s_don}, z1h, z24h)

    sigs_v10 = {
        "always_tsl20": s_atsl,
        "always_v10": s_alw,
        "don_dboth": s_don,
        "don_nc24_15": s_don_24_15,
        "atsl_nc1h_00": col(lambda j: always_tsl_nc(CL[:, j], dboth_h[:, j], vol_24[:, j], 2.0, 24, z1h[:, j], 0.0)),
        "atsl_nc1h_05": col(lambda j: always_tsl_nc(CL[:, j], dboth_h[:, j], vol_24[:, j], 2.0, 24, z1h[:, j], 0.5)),
        "atsl_nc1h_10": col(lambda j: always_tsl_nc(CL[:, j], dboth_h[:, j], vol_24[:, j], 2.0, 24, z1h[:, j], 1.0)),
        "atsl_nc1h_15": col(lambda j: always_tsl_nc(CL[:, j], dboth_h[:, j], vol_24[:, j], 2.0, 24, z1h[:, j], 1.5)),
        "atsl_nc4h_10": col(lambda j: always_tsl_nc(CL[:, j], dboth_h[:, j], vol_24[:, j], 2.0, 24, z4h[:, j], 1.0)),
        "atsl_nc4h_15": col(lambda j: always_tsl_nc(CL[:, j], dboth_h[:, j], vol_24[:, j], 2.0, 24, z4h[:, j], 1.5)),
        "atsl_nc24_10": col(lambda j: always_tsl_nc(CL[:, j], dboth_h[:, j], vol_24[:, j], 2.0, 24, z24h[:, j], 1.0)),
        "atsl_nc24_15": col(lambda j: always_tsl_nc(CL[:, j], dboth_h[:, j], vol_24[:, j], 2.0, 24, z24h[:, j], 1.5)),
        "don_nc1h_10": col(lambda j: don_nc_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], vol_24[:, j], z1h[:, j], 1.0)),
        "don_nc1h_15": col(lambda j: don_nc_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], vol_24[:, j], z1h[:, j], 1.5)),
        "don_nc1h_20": col(lambda j: don_nc_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], vol_24[:, j], z1h[:, j], 2.0)),
        "don_nc4h_15": col(lambda j: don_nc_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], vol_24[:, j], z4h[:, j], 1.5)),
        "don_nc1h15_nc2415": col(lambda j: don_nc_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], vol_24[:, j], z1h[:, j], 1.5, z24h[:, j], 1.5)),
    }
    s_don_both_sl = col(lambda j: don_nc_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], vol_24[:, j], z1h[:, j], 1.5, z24h[:, j], 1.5, sl_sig=1.5))

    cut = int(bt.searchsorted(raw.old)) + 5000
    np.testing.assert_array_equal(always_tsl_nc(CL[:cut+1, 0], dboth_h[:cut+1, 0], vol_24[:cut+1, 0], 2.0, 24, z1h[:cut+1, 0], 1.0), sigs_v10["atsl_nc1h_10"][:cut+1, 0])
    np.testing.assert_array_equal(don_nc_sig(HI[:cut+1, 0], LO[:cut+1, 0], CL[:cut+1, 0], dboth_h[:cut+1, 0], vol_24[:cut+1, 0], z1h[:cut+1, 0], 1.5), sigs_v10["don_nc1h_15"][:cut+1, 0])
    print(f"truncation causality verified at idx {cut}", flush=True)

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
        wdict["don_nc1h15_nc2415_rsize"] = make_rsize(s_don_both_sl[ix1])
        wdict["atsl_rsize"] = make_rsize(s_atsl[ix1])
        wdict["atsl_nc24_10_rsize"] = make_rsize(sigs_v10["atsl_nc24_10"][ix1])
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
