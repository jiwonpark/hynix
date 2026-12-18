"""Strict trim.so study: Stop-Loss & Trailing Stop on 1h Donchian and Daily Regime (20 rules)."""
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


def don_sl_sig(hi, lo, cl, reg, zret24, vol24, n_ex=12, zcap=1.5, sl_sig=None, sl_pct=None, trailing=False):
    """Causal Don(24/n_ex) + hard dboth + anti-chase + optional initial/trailing stop-loss on 1h close.
    Measured strictly from signal-entry close (or peak favorable close) and entry vol24."""
    n = len(cl); out = np.zeros(n, "f8"); st = max(24, n_ex)
    hh = sliding_window_view(hi, 24).max(axis=-1)[st - 24 : n - 24].tolist()
    ll = sliding_window_view(lo, 24).min(axis=-1)[st - 24 : n - 24].tolist()
    eh = sliding_window_view(hi, n_ex).max(axis=-1)[st - n_ex : n - n_ex].tolist()
    el = sliding_window_view(lo, n_ex).min(axis=-1)[st - n_ex : n - n_ex].tolist()
    cl_a = cl[st:].tolist(); rg_a = reg[st:].tolist()
    za = zret24[st:].tolist(); va = vol24[st:].tolist()
    res = [0.0] * (n - st)
    raw_dir = 0
    ref_px = 0.0   # entry close (fixed SL) or peak favorable close (trailing SL)
    dist = 0.0     # fractional stop distance frozen at entry
    for k in range(n - st):
        c = cl_a[k]; rg = rg_a[k]; zr = za[k]; v24 = va[k]
        prev_eff = raw_dir if (raw_dir != 0 and raw_dir == rg) else 0
        # Normal Donchian exit
        if raw_dir == 1 and c < el[k]:
            raw_dir = 0
        elif raw_dir == -1 and c > eh[k]:
            raw_dir = 0
        # Stop-loss check while active and regime-aligned
        if prev_eff != 0 and raw_dir == prev_eff and (sl_sig is not None or sl_pct is not None):
            if trailing:
                if prev_eff == 1 and c > ref_px: ref_px = c
                elif prev_eff == -1 and c < ref_px: ref_px = c
            dd_from_ref = prev_eff * (c / ref_px - 1.0)
            if dd_from_ref <= -dist:
                raw_dir = 0
        elif raw_dir == 0 and prev_eff == 0:
            if c > hh[k] and (not np.isfinite(zr) or zr <= zcap):
                raw_dir = 1; ref_px = c
                dist = (sl_sig * v24) if sl_sig is not None else (sl_pct if sl_pct is not None else 0.0)
            elif c < ll[k] and (not np.isfinite(zr) or zr >= -zcap):
                raw_dir = -1; ref_px = c
                dist = (sl_sig * v24) if sl_sig is not None else (sl_pct if sl_pct is not None else 0.0)
        eff = float(raw_dir) if (raw_dir != 0 and raw_dir == rg) else 0.0
        res[k] = eff
    out[st:] = res
    return out


def always_tsl_sig(cl, reg, vol24, sl_sig, cd_bars=24, until_reg=False):
    """Hold daily regime direction; trailing stop from peak favorable close with cooldown."""
    n = len(cl); out = np.zeros(n, "f8")
    cl_a = cl.tolist(); rg_a = reg.tolist(); va = vol24.tolist()
    cur = 0; cd = 0; wait_reg = False; prev_rg = 0
    ref_px = 0.0; dist = 0.0
    for i in range(n):
        c = cl_a[i]; rg = rg_a[i]; v24 = va[i]
        if rg != prev_rg:
            cd = 0; wait_reg = False
        prev_rg = rg
        if wait_reg:
            cur = 0
        elif cd > 0:
            cd -= 1; cur = 0
        else:
            if cur != 0 and cur == rg:
                if cur == 1 and c > ref_px: ref_px = c
                elif cur == -1 and c < ref_px: ref_px = c
                if cur * (c / ref_px - 1.0) <= -dist:
                    cur = 0
                    if until_reg: wait_reg = True
                    else: cd = cd_bars
            elif rg != 0:
                cur = rg; ref_px = c; dist = sl_sig * v24
            else:
                cur = 0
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
    vol_24 = np.where(np.isfinite(vol_h), np.maximum(vol_h * np.sqrt(24.0), 0.005), 0.03)
    ret24 = np.full_like(CL, np.nan); ret24[24:] = CL[24:] / CL[:-24] - 1.0
    zret24 = ret24 / vol_24
    return bt, HI, LO, CL, dboth_h, vol_ann, vol_24, zret24


def run_mae_diagnostic(bt, CL, s_nc15, vol_24):
    """Part A: MAE of winning vs losing don_nc15_dboth signal-trades (1h closes, all 3 windows)."""
    trades = []
    for wname, (first, days) in [(w, s.windows[w]) for w in s.fixed]:
        m = (bt >= first) & (bt < first + days * 1440)
        idx = np.flatnonzero(m)
        for j in range(6):
            cur = 0; ent_px = 0.0; ent_v24 = 0.03; mae = 0.0
            for i in idx:
                sg = int(np.sign(s_nc15[i, j])); c = float(CL[i, j])
                if cur != 0:
                    r = cur * (c / ent_px - 1.0)
                    if r < mae: mae = r
                    if sg != cur:
                        trades.append((wname, COINS[j], cur, mae, mae / ent_v24, r))
                        cur = 0
                if cur == 0 and sg != 0:
                    cur = sg; ent_px = c; ent_v24 = float(vol_24[i, j]); mae = 0.0
    df = pd.DataFrame(trades, columns=["window", "coin", "side", "mae_pct", "mae_sig", "ret"])
    win = df[df.ret > 0]; loss = df[df.ret <= 0]
    rows = []
    for lbl, col, thr in [
        ("0.5σ daily", "mae_sig", 0.5), ("1.0σ daily", "mae_sig", 1.0),
        ("1.5σ daily", "mae_sig", 1.5), ("2.0σ daily", "mae_sig", 2.0),
        ("2.5σ daily", "mae_sig", 2.5), ("1.0% fixed", "mae_pct", 0.01),
        ("2.0% fixed", "mae_pct", 0.02), ("3.0% fixed", "mae_pct", 0.03),
        ("5.0% fixed", "mae_pct", 0.05), ("8.0% fixed", "mae_pct", 0.08),
    ]:
        wh = float((win[col] <= -thr).mean() * 100)
        lh = float((loss[col] <= -thr).mean() * 100)
        rows.append(dict(stop=lbl, win_stopped_pct=round(wh, 1), loss_stopped_pct=round(lh, 1), ratio=round(lh / max(wh, 0.1), 2)))
    out = pd.DataFrame(rows)
    out.to_csv(BASE / "diagnostic.csv", index=False)
    print(f"\n=== PART A: MAE DIAGNOSTIC ({len(df)} don_nc15 signal-trades: {len(win)}W / {len(loss)}L, med vol24={np.median(vol_24)*100:.2f}%) ===")
    print(out.to_string(index=False))


def schedule(v, r, key, size, mode):
    return v[key]


def main():
    t0 = time.time()
    bt, HI, LO, CL, dboth_h, vol_ann, vol_24, zret24 = load_data()
    print(f"loaded 6-coin 1h data ({len(bt)} bars, digests OK, {time.time()-t0:.1f}s)", flush=True)

    def col(fn): return np.column_stack([fn(j) for j in range(6)])
    s_nc15 = col(lambda j: don_sl_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], vol_24[:, j]))
    run_mae_diagnostic(bt, CL, s_nc15, vol_24)

    s_always = dboth_h.astype("f8")
    s_sl05 = col(lambda j: don_sl_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], vol_24[:, j], sl_sig=0.5))
    s_sl10 = col(lambda j: don_sl_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], vol_24[:, j], sl_sig=1.0))
    s_sl15 = col(lambda j: don_sl_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], vol_24[:, j], sl_sig=1.5))
    s_sl20 = col(lambda j: don_sl_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], vol_24[:, j], sl_sig=2.0))
    s_slp2 = col(lambda j: don_sl_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], vol_24[:, j], sl_pct=0.02))
    s_slp5 = col(lambda j: don_sl_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], vol_24[:, j], sl_pct=0.05))
    s_tsl10 = col(lambda j: don_sl_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], vol_24[:, j], sl_sig=1.0, trailing=True))
    s_tsl15 = col(lambda j: don_sl_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], vol_24[:, j], sl_sig=1.5, trailing=True))
    s_tsl20 = col(lambda j: don_sl_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], vol_24[:, j], sl_sig=2.0, trailing=True))
    s_48_tsl15 = col(lambda j: don_sl_sig(HI[:, j], LO[:, j], CL[:, j], dboth_h[:, j], zret24[:, j], vol_24[:, j], n_ex=48, sl_sig=1.5, trailing=True))
    s_a_tsl15 = col(lambda j: always_tsl_sig(CL[:, j], dboth_h[:, j], vol_24[:, j], 1.5, cd_bars=24))
    s_a_tsl20 = col(lambda j: always_tsl_sig(CL[:, j], dboth_h[:, j], vol_24[:, j], 2.0, cd_bars=24))
    s_a_tsl20r = col(lambda j: always_tsl_sig(CL[:, j], dboth_h[:, j], vol_24[:, j], 2.0, until_reg=True))

    cut = int(bt.searchsorted(raw.old)) + 5000
    np.testing.assert_array_equal(don_sl_sig(HI[:cut+1, 0], LO[:cut+1, 0], CL[:cut+1, 0], dboth_h[:cut+1, 0], zret24[:cut+1, 0], vol_24[:cut+1, 0], sl_sig=1.0), s_sl10[:cut+1, 0])
    np.testing.assert_array_equal(don_sl_sig(HI[:cut+1, 0], LO[:cut+1, 0], CL[:cut+1, 0], dboth_h[:cut+1, 0], zret24[:cut+1, 0], vol_24[:cut+1, 0], sl_sig=1.5, trailing=True), s_tsl15[:cut+1, 0])
    print(f"truncation causality verified at idx {cut}", flush=True)

    sigs_v10 = {
        "don_nc15_v10": s_nc15,
        "always_v10": s_always,
        "don_sl_05": s_sl05,
        "don_sl_10": s_sl10,
        "don_sl_15": s_sl15,
        "don_sl_20": s_sl20,
        "don_sl_pct2": s_slp2,
        "don_sl_pct5": s_slp5,
        "don_tsl_10": s_tsl10,
        "don_tsl_15": s_tsl15,
        "don_tsl_20": s_tsl20,
        "don_24_48_tsl_15": s_48_tsl15,
        "always_tsl_15_cd24": s_a_tsl15,
        "always_tsl_20_cd24": s_a_tsl20,
        "always_tsl_20_reg": s_a_tsl20r,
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
        wdict["always_rsize"] = make_rsize(s_always[ix1])
        wdict["don_nc15_rsize_sl10"] = make_rsize(s_sl10[ix1])
        wdict["don_nc15_rsize_sl15"] = make_rsize(s_sl15[ix1])
        wdict["don_nc15_rsize_tsl15"] = make_rsize(s_tsl15[ix1])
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
