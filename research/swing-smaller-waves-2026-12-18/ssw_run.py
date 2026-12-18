"""Strict trim.so study: Trading Smaller Waves (20 rules x 5 cost cases x 3 windows)."""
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
CASES = {
    "noCommission": (1, 5, 0.0, 0.0),
    "maker2": (1, 5, 0.0002, 0.0),
    "base": (1, 5, 0.0005, 0.0),
    "delay": (5, 5, 0.0005, 0.0),
    "joint": (5, 5, 0.001, 0.0),
}


def execute60(z, t, h, mark, b, share, case, log=False):
    lag, lev, fee, slip = CASES[case]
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


def always_tsl_nc(cl, reg, vol24, sl_sig, cd_bars, z24, zcap=1.0):
    n = len(cl); out = np.zeros(n, "f8")
    cl_a = cl.tolist(); rg_a = reg.tolist(); va = vol24.tolist(); za = z24.tolist()
    cur = 0; cd = 0; prev_rg = 0; ref_px = 0.0; dist = 0.0
    for i in range(n):
        c = cl_a[i]; rg = rg_a[i]; v24 = va[i]
        if rg != prev_rg:
            cd = 0
            if cur != rg: cur = 0
        prev_rg = rg
        if cd > 0:
            cd -= 1; cur = 0
        elif cur != 0 and cur == rg:
            if cur == 1 and c > ref_px: ref_px = c
            elif cur == -1 and c < ref_px: ref_px = c
            if cur * (c / ref_px - 1.0) <= -dist:
                cur = 0; cd = cd_bars
        elif cur == 0 and rg != 0:
            if not (np.isfinite(za[i]) and rg * za[i] > zcap):
                cur = rg; ref_px = c; dist = sl_sig * v24
        else:
            cur = 0
        out[i] = float(cur)
    return out


def wave_roll_pb(cl, reg, vol24, z1h, z24, sl_sig, zcap=1.0):
    """After stop-out, wait for a 1h pullback bar (rg*z1h < 0), then enter on first turn-back bar (rg*z1h > 0) with rg*z24 <= zcap."""
    n = len(cl); out = np.zeros(n, "f8")
    cl_a = cl.tolist(); rg_a = reg.tolist(); va = vol24.tolist(); z1a = z1h.tolist(); z24a = z24.tolist()
    cur = 0; seen_pb = True; prev_rg = 0; ref_px = 0.0; dist = 0.0
    for i in range(n):
        c = cl_a[i]; rg = rg_a[i]; v24 = va[i]; z1 = z1a[i]; z2 = z24a[i]
        if rg != prev_rg:
            seen_pb = True
            if cur != rg: cur = 0
        prev_rg = rg
        if cur != 0 and cur == rg:
            if cur == 1 and c > ref_px: ref_px = c
            elif cur == -1 and c < ref_px: ref_px = c
            if cur * (c / ref_px - 1.0) <= -dist:
                cur = 0; seen_pb = False
        elif cur == 0 and rg != 0:
            if not seen_pb:
                if np.isfinite(z1) and rg * z1 < 0:
                    seen_pb = True
            elif np.isfinite(z1) and rg * z1 > 0 and (not np.isfinite(z2) or rg * z2 <= zcap):
                cur = rg; ref_px = c; dist = sl_sig * v24
        else:
            cur = 0
        out[i] = float(cur)
    return out


def wave_ema(cl, reg, vol24, ema_f, ema_s, z24, sl_sig=None, zcap=1.0):
    """Enter when EMA_f is aligned with EMA_s and daily regime (after a fresh cross or stop) with rg*z24 <= zcap."""
    n = len(cl); out = np.zeros(n, "f8")
    cl_a = cl.tolist(); rg_a = reg.tolist(); va = vol24.tolist()
    ef = ema_f.tolist(); es = ema_s.tolist(); z24a = z24.tolist()
    cur = 0; prev_rg = 0; need_reset = False; ref_px = 0.0; dist = 0.0
    for i in range(n):
        c = cl_a[i]; rg = rg_a[i]; v24 = va[i]
        ed = 1 if ef[i] > es[i] else (-1 if ef[i] < es[i] else 0)
        if rg != prev_rg:
            need_reset = False
            if cur != rg: cur = 0
        prev_rg = rg
        if need_reset and ed != rg:
            need_reset = False
        if cur != 0 and cur == rg:
            if sl_sig is not None:
                if cur == 1 and c > ref_px: ref_px = c
                elif cur == -1 and c < ref_px: ref_px = c
                if cur * (c / ref_px - 1.0) <= -dist:
                    cur = 0; need_reset = True
            elif ed != cur:
                cur = 0
        if cur == 0 and rg != 0 and not need_reset and ed == rg:
            if not (np.isfinite(z24a[i]) and rg * z24a[i] > zcap):
                cur = rg; ref_px = c; dist = (sl_sig * v24) if sl_sig is not None else 0.0
        elif rg == 0:
            cur = 0
        out[i] = float(cur)
    return out


def don_nc1h(hi, lo, cl, reg, ne, nx, z1h, cap1h=1.5):
    n = len(cl); out = np.zeros(n, "f8"); st = max(ne, nx)
    hh = sliding_window_view(hi, ne).max(axis=-1)[st - ne : n - ne].tolist()
    ll = sliding_window_view(lo, ne).min(axis=-1)[st - ne : n - ne].tolist()
    eh = sliding_window_view(hi, nx).max(axis=-1)[st - nx : n - nx].tolist()
    el = sliding_window_view(lo, nx).min(axis=-1)[st - nx : n - nx].tolist()
    cl_a = cl[st:].tolist(); rg_a = reg[st:].tolist(); z1a = z1h[st:].tolist()
    res = [0.0] * (n - st); raw_dir = 0
    for k in range(n - st):
        c = cl_a[k]; rg = rg_a[k]
        prev_eff = raw_dir if (raw_dir != 0 and raw_dir == rg) else 0
        if raw_dir == 1 and c < el[k]: raw_dir = 0
        elif raw_dir == -1 and c > eh[k]: raw_dir = 0
        elif raw_dir == 0 and prev_eff == 0:
            cand = 1 if c > hh[k] else (-1 if c < ll[k] else 0)
            if cand != 0 and not (np.isfinite(z1a[k]) and cand * z1a[k] > cap1h):
                raw_dir = cand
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

    def make_reg(step_min, p_fast, p_slow):
        m = bt % step_min == 0
        rt, rc = bt[m], CL[m]
        sf = pd.DataFrame(rc).rolling(p_fast).mean().to_numpy()
        ss = pd.DataFrame(rc).rolling(p_slow).mean().to_numpy()
        r1 = np.where(rc > ss, 1, np.where(rc < ss, -1, 0)).astype("i1")
        r2 = np.where(sf > ss, 1, np.where(sf < ss, -1, 0)).astype("i1")
        rb = np.where((r1 == 1) & (r2 == 1), 1, np.where((r1 == -1) & (r2 == -1), -1, 0)).astype("i1")
        ix = np.maximum(rt.searchsorted(bt, "right") - 1, 0)
        return rb[ix]

    regs = {
        "d16_32": make_reg(1440, 16, 32),
        "d8_16": make_reg(1440, 8, 16),
        "h12_16_32": make_reg(720, 16, 32),
        "h4_16_32": make_reg(240, 16, 32),
    }

    rets = np.vstack([np.zeros((1, 6)), np.diff(CL, axis=0) / CL[:-1]])
    vol_h = pd.DataFrame(rets).rolling(168).std().to_numpy()
    vol_ann = np.where(np.isfinite(vol_h), np.maximum(vol_h * np.sqrt(8760.0), 0.15), 1.0)
    vol_24 = np.where(np.isfinite(vol_h), np.maximum(vol_h * np.sqrt(24.0), 0.005), 0.03)
    z1h = np.full_like(CL, np.nan); z1h[1:] = (CL[1:] / CL[:-1] - 1.0) / np.maximum(vol_h[:-1], 0.0005)
    z24h = np.full_like(CL, np.nan); z24h[24:] = (CL[24:] / CL[:-24] - 1.0) / vol_24[24:]
    ema4 = pd.DataFrame(CL).ewm(span=4, adjust=False).mean().to_numpy()
    ema12 = pd.DataFrame(CL).ewm(span=12, adjust=False).mean().to_numpy()
    return bt, HI, LO, CL, regs, vol_ann, vol_24, z1h, z24h, ema4, ema12


def sig_stats(bt, sarr):
    """Return avg trades/yr/coin and avg hold hours across all 3 windows."""
    n_tr = 0; hold_h = 0; tot_h = 0
    for w in s.fixed:
        first, days = s.windows[w]
        idx = np.flatnonzero((bt >= first) & (bt < first + days * 1440))
        tot_h += len(idx)
        sub = np.sign(sarr[idx])
        hold_h += int(np.count_nonzero(sub))
        for j in range(6):
            cur = 0
            for v in sub[:, j].tolist():
                if v != 0 and v != cur: n_tr += 1
                cur = v
    yrs = tot_h / 8760.0
    return round(n_tr / (6 * yrs), 1), round(hold_h / max(1, n_tr), 1)


def schedule(v, r, key, size, mode):
    return v[key]


def main():
    t0 = time.time()
    bt, HI, LO, CL, regs, vol_ann, vol_24, z1h, z24h, ema4, ema12 = load_data()
    print(f"loaded 6-coin 1h data ({len(bt)} bars, digests OK, {time.time()-t0:.1f}s)", flush=True)

    def col(fn): return np.column_stack([fn(j) for j in range(6)])
    r_d = regs["d16_32"]
    sigs_v10 = {
        "atsl_20_cd24_nc24": col(lambda j: always_tsl_nc(CL[:, j], r_d[:, j], vol_24[:, j], 2.0, 24, z24h[:, j], 1.0)),
        "don_nc1h15": col(lambda j: don_nc1h(HI[:, j], LO[:, j], CL[:, j], r_d[:, j], 24, 12, z1h[:, j], 1.5)),
        "atsl_15_cd12_nc24": col(lambda j: always_tsl_nc(CL[:, j], r_d[:, j], vol_24[:, j], 1.5, 12, z24h[:, j], 1.0)),
        "atsl_15_cd06_nc24": col(lambda j: always_tsl_nc(CL[:, j], r_d[:, j], vol_24[:, j], 1.5, 6, z24h[:, j], 1.0)),
        "atsl_10_cd12_nc24": col(lambda j: always_tsl_nc(CL[:, j], r_d[:, j], vol_24[:, j], 1.0, 12, z24h[:, j], 1.0)),
        "atsl_10_cd06_nc24": col(lambda j: always_tsl_nc(CL[:, j], r_d[:, j], vol_24[:, j], 1.0, 6, z24h[:, j], 1.0)),
        "atsl_075_cd06_nc24": col(lambda j: always_tsl_nc(CL[:, j], r_d[:, j], vol_24[:, j], 0.75, 6, z24h[:, j], 1.0)),
        "wave_roll_tsl15_pb0": col(lambda j: wave_roll_pb(CL[:, j], r_d[:, j], vol_24[:, j], z1h[:, j], z24h[:, j], 1.5, 1.0)),
        "wave_roll_tsl10_pb0": col(lambda j: wave_roll_pb(CL[:, j], r_d[:, j], vol_24[:, j], z1h[:, j], z24h[:, j], 1.0, 1.0)),
        "wave_roll_ema_tsl15": col(lambda j: wave_ema(CL[:, j], r_d[:, j], vol_24[:, j], ema4[:, j], ema12[:, j], z24h[:, j], 1.5, 1.0)),
        "wave_roll_ema_only": col(lambda j: wave_ema(CL[:, j], r_d[:, j], vol_24[:, j], ema4[:, j], ema12[:, j], z24h[:, j], None, 1.0)),
        "reg_d8_16_tsl15": col(lambda j: always_tsl_nc(CL[:, j], regs["d8_16"][:, j], vol_24[:, j], 1.5, 12, z24h[:, j], 1.0)),
        "reg_12h_16_32_tsl15": col(lambda j: always_tsl_nc(CL[:, j], regs["h12_16_32"][:, j], vol_24[:, j], 1.5, 12, z24h[:, j], 1.0)),
        "reg_12h_16_32_tsl10": col(lambda j: always_tsl_nc(CL[:, j], regs["h12_16_32"][:, j], vol_24[:, j], 1.0, 6, z24h[:, j], 1.0)),
        "reg_4h_16_32_tsl10": col(lambda j: always_tsl_nc(CL[:, j], regs["h4_16_32"][:, j], vol_24[:, j], 1.0, 4, z24h[:, j], 1.0)),
        "don_12_6_nc1h15": col(lambda j: don_nc1h(HI[:, j], LO[:, j], CL[:, j], r_d[:, j], 12, 6, z1h[:, j], 1.5)),
        "don_16_8_nc1h15": col(lambda j: don_nc1h(HI[:, j], LO[:, j], CL[:, j], r_d[:, j], 16, 8, z1h[:, j], 1.5)),
    }

    cut = int(bt.searchsorted(raw.old)) + 5000
    np.testing.assert_array_equal(wave_roll_pb(CL[:cut+1, 0], r_d[:cut+1, 0], vol_24[:cut+1, 0], z1h[:cut+1, 0], z24h[:cut+1, 0], 1.5, 1.0), sigs_v10["wave_roll_tsl15_pb0"][:cut+1, 0])
    np.testing.assert_array_equal(wave_ema(CL[:cut+1, 0], r_d[:cut+1, 0], vol_24[:cut+1, 0], ema4[:cut+1, 0], ema12[:cut+1, 0], z24h[:cut+1, 0], 1.5, 1.0), sigs_v10["wave_roll_ema_tsl15"][:cut+1, 0])
    print(f"truncation causality verified at idx {cut}", flush=True)

    meta_stats = {k: sig_stats(bt, sg) for k, sg in sigs_v10.items()}
    meta_stats["atsl_20_cd24_nc24_rsize"] = meta_stats["atsl_20_cd24_nc24"]
    meta_stats["wave_roll_ema_tsl15_rsize"] = meta_stats["wave_roll_ema_tsl15"]
    meta_stats["reg_12h_16_32_tsl15_rsize"] = meta_stats["reg_12h_16_32_tsl15"]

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
        wdict["atsl_20_cd24_nc24_rsize"] = make_rsize(sigs_v10["atsl_20_cd24_nc24"][ix1])
        wdict["wave_roll_ema_tsl15_rsize"] = make_rsize(sigs_v10["wave_roll_ema_tsl15"][ix1])
        wdict["reg_12h_16_32_tsl15_rsize"] = make_rsize(sigs_v10["reg_12h_16_32_tsl15"][ix1])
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
    q["tr_yr"] = [meta_stats[r][0] for r in q.rule]
    q["hold_h"] = [meta_stats[r][1] for r in q.rule]
    agg = a.groupby(["rule", "case"])[["fills", "turnover", "commissions", "pnl", "funding", "ending", "grossMax"]].agg({
        "fills": "sum", "turnover": "sum", "commissions": "sum", "pnl": "sum", "funding": "sum", "ending": "sum", "grossMax": "max"
    }).reset_index()
    agg["be_bp"] = np.where(agg["turnover"] > 0, (agg["pnl"] + agg["funding"]) / agg["turnover"] * 1e4, 0.0)
    q = q.merge(agg[["rule", "case", "fills", "be_bp", "grossMax"]], on=["rule", "case"], how="left")
    tables["summary"] = q

    for name, df in tables.items():
        df.to_csv(BASE / f"{name}.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(checks).to_csv(BASE / "audit.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(legs).to_csv(BASE / "legs.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})

    piv = q.pivot(index="rule", columns="case", values="cagr")[list(CASES.keys())]
    binfo = q[q.case == "base"].set_index("rule")[["tr_yr", "hold_h", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "month_loss", "be_bp"]]
    binfo["0bp"] = piv["noCommission"]; binfo["2bp"] = piv["maker2"]; binfo["delay"] = piv["delay"]; binfo["joint"] = piv["joint"]
    print("\n=== ALL 20 RULES (SORTED BY BASE CALMAR) ===")
    print(binfo.sort_values("calmar", ascending=False).round(2).to_string())

    au = pd.DataFrame(checks); qb = q[q.case == "base"]
    print(f"\nPassed: {int(q['pass'].sum())}/{len(q)} | Positive all 3 (base): {len(qb[(qb.older>0)&(qb.middle>0)&(qb.recent>0)])}/{len(qb)}")
    print(f"Audited {len(au)} accounts, {int(au.minutes.sum())} mins, {int(au.fills.sum())} fills, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}", flush=True)


if __name__ == "__main__":
    main()
