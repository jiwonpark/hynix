"""Strict trim.so study: Pullback-with-Regime vs Breakout-with-Regime (20 rules)."""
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


def donchian_dir(hi, lo, cl, n_ent, n_ex, gate=None, zret=None, zcap=None):
    n = len(cl); out = np.zeros(n, "i1"); st = max(n_ent, n_ex)
    hh = sliding_window_view(hi, n_ent).max(axis=-1)[st - n_ent : n - n_ent].tolist()
    ll = sliding_window_view(lo, n_ent).min(axis=-1)[st - n_ent : n - n_ent].tolist()
    eh = sliding_window_view(hi, n_ex).max(axis=-1)[st - n_ex : n - n_ex].tolist()
    el = sliding_window_view(lo, n_ex).min(axis=-1)[st - n_ex : n - n_ex].tolist()
    cl_a = cl[st:].tolist()
    ga = gate[st:].tolist() if gate is not None else None
    za = zret[st:].tolist() if zret is not None else None
    res = [0] * (n - st); cur = 0
    for k in range(n - st):
        c = cl_a[k]
        if cur == 1 and c < el[k]: cur = 0
        elif cur == -1 and c > eh[k]: cur = 0
        if cur == 0:
            if c > hh[k] and (ga is None or ga[k] == 1) and (za is None or za[k] <= zcap):
                cur = 1
            elif c < ll[k] and (ga is None or ga[k] == -1) and (za is None or za[k] >= -zcap):
                cur = -1
        res[k] = cur
    out[st:] = res
    return out


def pb_donchian_dir(hi, lo, cl, n_ent, n_ex, reg, hard=True):
    """Flipped Donchian: in BULL enter long on close < LL(n_ent), exit on close > HH(n_ex); vice versa in BEAR."""
    n = len(cl); out = np.zeros(n, "i1"); st = max(n_ent, n_ex)
    hh = sliding_window_view(hi, n_ent).max(axis=-1)[st - n_ent : n - n_ent].tolist()
    ll = sliding_window_view(lo, n_ent).min(axis=-1)[st - n_ent : n - n_ent].tolist()
    eh = sliding_window_view(hi, n_ex).max(axis=-1)[st - n_ex : n - n_ex].tolist()
    el = sliding_window_view(lo, n_ex).min(axis=-1)[st - n_ex : n - n_ex].tolist()
    cl_a = cl[st:].tolist(); rg_a = reg[st:].tolist()
    res = [0] * (n - st); cur = 0
    for k in range(n - st):
        c = cl_a[k]; rg = rg_a[k]
        if hard and cur != 0 and cur != rg: cur = 0
        if cur == 1 and c > eh[k]: cur = 0
        elif cur == -1 and c < el[k]: cur = 0
        if cur == 0:
            if rg == 1 and c < ll[k]: cur = 1
            elif rg == -1 and c > hh[k]: cur = -1
        res[k] = cur
    out[st:] = res
    return out


def pb_zscore_dir(zarr, reg, z_ent, z_ex, hard=True):
    """In BULL enter long when z < -z_ent, exit when z >= +z_ex; in BEAR enter short when z > +z_ent, exit when z <= -z_ex.
    If reg is None, unfiltered mean-reversion both ways."""
    n = len(zarr); out = np.zeros(n, "i1")
    za = zarr.tolist()
    rg_a = reg.tolist() if reg is not None else None
    cur = 0
    for i in range(n):
        z = za[i]
        if not np.isfinite(z):
            cur = 0; out[i] = 0; continue
        rg = rg_a[i] if rg_a is not None else 0
        if rg_a is not None and hard and cur != 0 and cur != rg:
            cur = 0
        if cur == 1 and z >= z_ex: cur = 0
        elif cur == -1 and z <= -z_ex: cur = 0
        if cur == 0:
            if (rg_a is None or rg == 1) and z <= -z_ent: cur = 1
            elif (rg_a is None or rg == -1) and z >= z_ent: cur = -1
        out[i] = cur
    return out


def pb_hold_dir(zret, reg, z_ent, hold_bars):
    """Enter against trailing 24h move when |zret| >= z_ent and aligned with daily regime; hold fixed hold_bars or until regime flips."""
    n = len(zret); out = np.zeros(n, "i1")
    za = zret.tolist(); rg_a = reg.tolist()
    cur = 0; left = 0
    for i in range(n):
        z = za[i]; rg = rg_a[i]
        if cur != 0:
            left -= 1
            if cur != rg or left <= 0:
                cur = 0; left = 0
        if cur == 0 and np.isfinite(z):
            if rg == 1 and z <= -z_ent:
                cur = 1; left = hold_bars
            elif rg == -1 and z >= z_ent:
                cur = -1; left = hold_bars
        out[i] = cur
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
    d32_h, dboth_h = r32[ix_d], rboth[ix_d]

    rets = np.vstack([np.zeros((1, 6)), np.diff(CL, axis=0) / CL[:-1]])
    vol_h = pd.DataFrame(rets).rolling(168).std().to_numpy()
    vol_ann = np.where(np.isfinite(vol_h), np.maximum(vol_h * np.sqrt(8760.0), 0.15), 1.0)
    vol_24 = np.where(np.isfinite(vol_h), np.maximum(vol_h * np.sqrt(24.0), 0.003), np.nan)

    # Trailing 24h return z-score
    ret24 = np.full_like(CL, np.nan)
    ret24[24:] = CL[24:] / CL[:-24] - 1.0
    zret24 = ret24 / vol_24

    # Rolling price z-scores vs SMA24 and SMA48
    df_c = pd.DataFrame(CL)
    z24 = ((df_c - df_c.rolling(24).mean()) / df_c.rolling(24).std().replace(0, np.nan)).to_numpy()
    z48 = ((df_c - df_c.rolling(48).mean()) / df_c.rolling(48).std().replace(0, np.nan)).to_numpy()
    return bt, HI, LO, CL, d32_h, dboth_h, vol_ann, zret24, z24, z48


def run_diagnostic(bt, CL, dboth_h, zret24):
    """Part A: Empirical forward 12h/24h/48h returns (bp) by (regime, trailing 24h z-score bucket)."""
    rows = []
    buckets = [
        ("1_BigFall(<-1.5)", -1e9, -1.5),
        ("2_Fall(-1.5..-0.5)", -1.5, -0.5),
        ("3_Flat(-0.5..+0.5)", -0.5, 0.5),
        ("4_Rise(+0.5..+1.5)", 0.5, 1.5),
        ("5_BigRise(>+1.5)", 1.5, 1e9),
    ]
    fwd = {}
    for h in (12, 24, 48):
        f = np.full_like(CL, np.nan)
        f[:-h] = (CL[h:] / CL[:-h] - 1.0) * 1e4
        fwd[h] = f

    # Non-overlapping 6h sample step (to keep obs count readable) — actually report all 1h obs (6 coins)
    for wname, (first, days) in [(w, s.windows[w]) for w in s.fixed]:
        m = (bt >= first) & (bt < first + days * 1440 - 48 * 60)
        for reg_val, rlbl in [(1, "BULL"), (-1, "BEAR")]:
            rm = m[:, None] & (dboth_h == reg_val)
            for blbl, lo_b, hi_b in buckets:
                bm = rm & (zret24 >= lo_b) & (zret24 < hi_b)
                n_obs = int(bm.sum())
                if n_obs == 0: continue
                # Aligned = +ret in BULL, -ret in BEAR
                rows.append(dict(
                    window=wname, regime=rlbl, bucket=blbl, n=n_obs,
                    raw12=float(np.nanmean(fwd[12][bm])), raw24=float(np.nanmean(fwd[24][bm])), raw48=float(np.nanmean(fwd[48][bm])),
                    aln12=float(np.nanmean(reg_val * fwd[12][bm])), aln24=float(np.nanmean(reg_val * fwd[24][bm])), aln48=float(np.nanmean(reg_val * fwd[48][bm])),
                ))
    df = pd.DataFrame(rows)
    df.to_csv(BASE / "diagnostic.csv", index=False)
    print("\n=== PART A: FORWARD REGIME-ALIGNED RETURNS (bp, + = WITH REGIME) BY TRAILING 24H MOVE ===")
    piv = df.groupby(["regime", "bucket"]).apply(
        lambda g: pd.Series({
            "n": int(g["n"].sum()),
            "raw12": np.average(g["raw12"], weights=g["n"]),
            "raw24": np.average(g["raw24"], weights=g["n"]),
            "raw48": np.average(g["raw48"], weights=g["n"]),
            "aln24_all": np.average(g["aln24"], weights=g["n"]),
            "aln24_old": g.loc[g.window == "older", "aln24"].mean(),
            "aln24_mid": g.loc[g.window == "middle", "aln24"].mean(),
            "aln24_rec": g.loc[g.window == "recent", "aln24"].mean(),
        }), include_groups=False
    )
    print(piv.round(1).to_string())


def schedule(v, r, key, size, mode):
    return v[key]


def main():
    t0 = time.time()
    bt, HI, LO, CL, d32_h, dboth_h, vol_ann, zret24, z24, z48 = load_data()
    print(f"loaded 6-coin 1h data ({len(bt)} bars, digests OK, {time.time()-t0:.1f}s)", flush=True)
    run_diagnostic(bt, CL, dboth_h, zret24)

    # Build 20 pre-registered signal matrices (T, 6)
    def col(fn): return np.column_stack([fn(j) for j in range(6)])
    hard = lambda sg, rg: np.where(sg == rg, sg, 0).astype("i1")

    d_raw = col(lambda j: donchian_dir(HI[:, j], LO[:, j], CL[:, j], 24, 12))
    s_don = hard(d_raw, dboth_h)
    s_dong = col(lambda j: donchian_dir(HI[:, j], LO[:, j], CL[:, j], 24, 12, d32_h[:, j]))
    s_always = dboth_h.copy()

    s_nc15 = hard(col(lambda j: donchian_dir(HI[:, j], LO[:, j], CL[:, j], 24, 12, None, zret24[:, j], 1.5)), dboth_h)
    s_nc20 = hard(col(lambda j: donchian_dir(HI[:, j], LO[:, j], CL[:, j], 24, 12, None, zret24[:, j], 2.0)), dboth_h)
    s_nc25 = hard(col(lambda j: donchian_dir(HI[:, j], LO[:, j], CL[:, j], 24, 12, None, zret24[:, j], 2.5)), dboth_h)

    s_pbd_24_12 = col(lambda j: pb_donchian_dir(HI[:, j], LO[:, j], CL[:, j], 24, 12, dboth_h[:, j], True))
    s_pbd_24_24 = col(lambda j: pb_donchian_dir(HI[:, j], LO[:, j], CL[:, j], 24, 24, dboth_h[:, j], True))
    s_pbd_12_12 = col(lambda j: pb_donchian_dir(HI[:, j], LO[:, j], CL[:, j], 12, 12, dboth_h[:, j], True))
    s_pbd_24_12g = col(lambda j: pb_donchian_dir(HI[:, j], LO[:, j], CL[:, j], 24, 12, d32_h[:, j], False))

    s_z24_10 = col(lambda j: pb_zscore_dir(z24[:, j], dboth_h[:, j], 1.0, 0.0, True))
    s_z24_15 = col(lambda j: pb_zscore_dir(z24[:, j], dboth_h[:, j], 1.5, 0.0, True))
    s_z24_20 = col(lambda j: pb_zscore_dir(z24[:, j], dboth_h[:, j], 2.0, 0.0, True))
    s_z48_15 = col(lambda j: pb_zscore_dir(z48[:, j], dboth_h[:, j], 1.5, 0.0, True))
    s_z24_15_tp = col(lambda j: pb_zscore_dir(z24[:, j], dboth_h[:, j], 1.5, 1.0, True))
    s_z24_15_none = col(lambda j: pb_zscore_dir(z24[:, j], None, 1.5, 0.0, False))

    s_h24 = col(lambda j: pb_hold_dir(zret24[:, j], dboth_h[:, j], 1.5, 24))
    s_h48 = col(lambda j: pb_hold_dir(zret24[:, j], dboth_h[:, j], 1.5, 48))

    # Truncation causality check on BTC
    cut = int(bt.searchsorted(raw.old)) + 5000
    np.testing.assert_array_equal(pb_zscore_dir(z24[:cut+1, 0], dboth_h[:cut+1, 0], 1.5, 0.0, True), s_z24_15[:cut+1, 0])
    np.testing.assert_array_equal(pb_donchian_dir(HI[:cut+1, 0], LO[:cut+1, 0], CL[:cut+1, 0], 24, 12, dboth_h[:cut+1, 0], True), s_pbd_24_12[:cut+1, 0])
    print(f"truncation causality verified at idx {cut}", flush=True)

    sigs_v10 = {
        "don_dboth_frz": s_don,
        "don_dMA32g_frz": s_dong,
        "always_dboth_frz": s_always,
        "don_nochase_15_dboth": s_nc15,
        "don_nochase_20_dboth": s_nc20,
        "don_nochase_25_dboth": s_nc25,
        "pb_don_24_12_dboth": s_pbd_24_12,
        "pb_don_24_24_dboth": s_pbd_24_24,
        "pb_don_12_12_dboth": s_pbd_12_12,
        "pb_don_24_12_dMA32g": s_pbd_24_12g,
        "pb_z24_10_00_dboth": s_z24_10,
        "pb_z24_15_00_dboth": s_z24_15,
        "pb_z24_20_00_dboth": s_z24_20,
        "pb_z48_15_00_dboth": s_z48_15,
        "pb_z24_15_10_dboth": s_z24_15_tp,
        "pb_z24_15_none": s_z24_15_none,
        "pb_ret24_15_h24_dboth": s_h24,
        "pb_ret24_15_h48_dboth": s_h48,
    }
    wts_full = {
        k: cap_gross(freeze_weights(sg, sg.astype("f8") * (0.10 / (vol_ann * np.sqrt(6.0)))), 2.0)
        for k, sg in sigs_v10.items()
    }
    wts_full["pb_blend_don_50_50"] = cap_gross(0.5 * wts_full["don_dboth_frz"] + 0.5 * wts_full["pb_z24_15_00_dboth"], 2.0)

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
        sg_z15 = s_z24_15[ix1]
        al1 = np.where(sg_z15 > 0, r1[:, :, 0], np.where(sg_z15 < 0, r1[:, :, 1], 0.0))

        wdict = {k: np.ascontiguousarray(wt[ix1]) for k, wt in wts_full.items()}
        wdict["pb_z24_15_00_dboth_rsize"] = cap_gross(freeze_weights(sg_z15, sg_z15.astype("f8") * al1 * (1.0 / 3.0)), 2.0)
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
    binfo = q[q.case == "base"].set_index("rule")[["older", "middle", "recent", "cagr", "worst_dd", "calmar", "month_loss", "month_min", "fills", "be_bp"]]
    binfo["0bp"] = piv["noCommission"]; binfo["delay"] = piv["delay"]; binfo["joint"] = piv["joint"]
    print("\n=== PART B: ALL 20 RULES (SORTED BY BASE CALMAR) ===")
    print(binfo.sort_values("calmar", ascending=False).round(2).to_string())

    core = ["don_dboth_frz", "always_dboth_frz", "pb_don_24_12_dboth", "pb_z24_15_00_dboth", "pb_z24_15_10_dboth", "pb_ret24_15_h24_dboth", "pb_z24_15_none"]
    pm = p[(p.unit == "month") & (p.case == "base") & (p.rule.isin(core))].copy()
    pm["mkey"] = pm["window"] + "_" + pm["i"].astype(str)
    mpiv = pm.pivot(index="mkey", columns="rule", values="net")[core]
    print(f"\n=== 43-MONTH CORRELATION MATRIX (n={len(mpiv)}) ===")
    print(mpiv.corr().round(3).to_string())

    au = pd.DataFrame(checks); qb = q[q.case == "base"]
    print(f"\nPassed: {int(q['pass'].sum())}/{len(q)} | Positive all 3 (base): {len(qb[(qb.older>0)&(qb.middle>0)&(qb.recent>0)])}/{len(qb)}")
    print(f"Audited {len(au)} accounts, {int(au.minutes.sum())} mins, {int(au.fills.sum())} fills, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}", flush=True)


if __name__ == "__main__":
    main()
