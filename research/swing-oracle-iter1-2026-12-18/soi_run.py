"""Oracle Gap Decomposition & Iteration 1 strict trim.so audit (20 rules x 4 cases x 3 windows)."""
import gc
import hashlib
import importlib.util
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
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

_spec = importlib.util.spec_from_file_location("cap_strict", STUDY_ROOT / "swing-signal-capacity" / "strict.py")
cap_strict = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cap_strict)

COINS = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE"]
CASES = ["noCommission", "base", "delay", "joint"]


def zigzag_dir_arr(cl, thr=0.02):
    """Ex-post ZigZag(thr) oracle direction (+1/-1) on each 1h bar & total 5bp log-growth."""
    n = len(cl)
    pL = cl[0]; iL = 0; pH = cl[0]; iH = 0; d = 0; pivI = 0; pivP = cl[0]; extI = 0; extP = cl[0]
    legs = []
    for i in range(1, n):
        c = float(cl[i])
        if d == 0:
            if c < pL: pL = c; iL = i
            if c > pH: pH = c; iH = i
            if c / pL - 1 >= thr: d = 1; pivI = iL; pivP = pL; extI = i; extP = c
            elif c / pH - 1 <= -thr: d = -1; pivI = iH; pivP = pH; extI = i; extP = c
        elif d == 1:
            if c >= extP: extI = i; extP = c
            elif c / extP - 1 <= -thr:
                legs.append((1, pivI, extI, pivP, extP))
                d = -1; pivI = extI; pivP = extP; extI = i; extP = c
        else:
            if c <= extP: extI = i; extP = c
            elif c / extP - 1 >= thr:
                legs.append((-1, pivI, extI, pivP, extP))
                d = 1; pivI = extI; pivP = extP; extI = i; extP = c
    if d != 0 and abs(extP / pivP - 1) >= thr:
        legs.append((d, pivI, extI, pivP, extP))
    odir = np.zeros(n, "i1")
    lg5 = 0.0; fee = 0.0005
    for ld, a, b, p0, p1 in legs:
        odir[a:b] = ld
        if ld > 0: lg5 += math.log((p1 / p0) * (1 - fee) ** 2)
        else: lg5 += math.log(max(1e-9, 2.0 - p1 / p0 - fee * (1.0 + p1 / p0)))
    return odir, lg5, legs


def execute_any(z, t, h, mark, b, share, case, log=False):
    lag, lev, fee, slip = s.cases[case]
    n = len(z) - 1
    tm = np.ascontiguousarray(t, dtype="i")
    assert lev == 5 and (len(tm) <= 1 or (np.diff(tm) > 0).all())
    assert all(m.flags.c_contiguous for m in [tm, z, b, mark, h, s.bounds])
    e = np.zeros(n + 1); a = np.zeros(len(s.names))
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
        elif cur != 0 and cur == rg and sl_sig is not None:
            if cur == 1 and c > ref_px: ref_px = c
            elif cur == -1 and c < ref_px: ref_px = c
            if cur * (c / ref_px - 1.0) <= -dist:
                cur = 0; cd = cd_bars
        elif cur == 0 and rg != 0:
            if not (np.isfinite(za[i]) and rg * za[i] > zcap):
                cur = rg; ref_px = c; dist = (sl_sig * v24) if sl_sig is not None else 0.0
        elif rg == 0:
            cur = 0
        out[i] = float(cur)
    return out


def wave_ema(cl, reg, vol24, ema_f, ema_s, z24, sl_sig=1.5, zcap=1.0):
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
        if need_reset and ed != rg: need_reset = False
        if cur != 0 and cur == rg and sl_sig is not None:
            if cur == 1 and c > ref_px: ref_px = c
            elif cur == -1 and c < ref_px: ref_px = c
            if cur * (c / ref_px - 1.0) <= -dist:
                cur = 0; need_reset = True
        if cur == 0 and rg != 0 and not need_reset and ed == rg:
            if not (np.isfinite(z24a[i]) and rg * z24a[i] > zcap):
                cur = rg; ref_px = c; dist = (sl_sig * v24) if sl_sig is not None else 0.0
        elif rg == 0:
            cur = 0
        out[i] = float(cur)
    return out


def freeze_weights(sig, raw_wt):
    changed = np.empty_like(sig, dtype=bool)
    changed[0] = True
    changed[1:] = sig[1:] != sig[:-1]
    return pd.DataFrame(np.where(changed, raw_wt, np.nan)).ffill().fillna(0.0).to_numpy(dtype="f8")


def cap_gross(wt, cap=3.5):
    gr = np.abs(wt).sum(axis=1, keepdims=True)
    return np.ascontiguousarray(np.where(gr > cap, wt * (cap / np.maximum(gr, 1e-12)), wt), dtype="f8")


def align_ffill(t_src, h_src, t_dst):
    ix = t_src.searchsorted(t_dst, side="right") - 1
    out = np.zeros((len(t_dst), h_src.shape[1]), dtype="f8")
    ok = ix >= 0; out[ok] = h_src[ix[ok]]
    assert np.all(t_src[ix[ok]] <= t_dst[ok])
    return out


def load_hourly():
    ref = pd.read_csv(STUDY_ROOT / "swing-macd-slices" / "sources.csv")
    bt = None; cl_l = []
    for coin in COINS:
        a, x = raw.perp(coin, True); b, y = raw.perp(coin, False)
        times = np.r_[a, b]; vals = np.r_[x, y]
        daily = times % 1440 == 0
        digest = ref[(ref.source == "perp") & (ref.coin == coin)].digest.item()
        assert hashlib.sha256(times[daily].tobytes() + vals[daily].tobytes()).hexdigest() == digest
        ei = np.flatnonzero(times % 60 == 0); ei = ei[ei >= 11]
        ut = times[ei]
        if bt is None: bt = ut
        else: assert np.array_equal(bt, ut)
        cl_l.append(vals[ei])
    CL = np.column_stack(cl_l)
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
    z24h = np.full_like(CL, np.nan); z24h[24:] = (CL[24:] / CL[:-24] - 1.0) / vol_24[24:]
    ema4 = pd.DataFrame(CL).ewm(span=4, adjust=False).mean().to_numpy()
    ema12 = pd.DataFrame(CL).ewm(span=12, adjust=False).mean().to_numpy()
    return bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12


def schedule(v, r, key, size, mode):
    return v[key]


def main():
    t0 = time.time()
    bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12 = load_hourly()
    print(f"loaded 6-coin 1h data ({len(bt)} bars, digests OK, {time.time()-t0:.1f}s)", flush=True)

    # Compute exact ZigZag(2%) oracle 5bp log-growth per window (6-coin avg)
    oracle_lg = {}
    rec_odir = None; rec_cl = None
    for w in s.fixed:
        first, days = s.windows[w]
        t1 = np.arange((-first) % 60, days * 1440 - 6, 60, dtype="i8")
        ix1 = bt.searchsorted(first + t1, "right") - 1
        cw = CL[ix1]
        lgs = []
        od = np.zeros_like(cw, dtype="i1")
        for j in range(6):
            od[:, j], lg5, _ = zigzag_dir_arr(cw[:, j], 0.02)
            lgs.append(lg5)
        oracle_lg[w] = float(np.mean(lgs))
        if w == "recent":
            rec_odir = od; rec_cl = cw
    tot_oracle_lg = sum(oracle_lg.values())
    print(f"ZigZag(2%) 1x 5bp oracle avg log-growth: older={oracle_lg['older']:.3f}, middle={oracle_lg['middle']:.3f}, recent={oracle_lg['recent']:.3f}, total={tot_oracle_lg:.3f}", flush=True)

    def col(fn): return np.column_stack([fn(j) for j in range(6)])
    s_atsl_full = col(lambda j: always_tsl_nc(CL[:, j], dboth_h[:, j], vol_24[:, j], 2.0, 24, z24h[:, j], 1.0))
    s_wave_full = col(lambda j: wave_ema(CL[:, j], dboth_h[:, j], vol_24[:, j], ema4[:, j], ema12[:, j], z24h[:, j], 1.5, 1.0))

    rows, parts, checks, legs = [], [], [], []
    verifier = FunctionType(engine.verify.__code__, dict(engine.verify.__globals__, schedule=schedule, execute=execute_any))
    gap_rows = []

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z); calendar = s.cuts(first, n)
        for k in ("month", "block"):
            np.testing.assert_array_equal(calendar[k], intervals(w, n, first)[k])

        t4, r4, v4 = cap_strict.sample(w, first, z, b, False)
        h_room4 = cap_strict.schedule(v4, r4, "room", "risk", "wait")
        h_agree4 = cap_strict.schedule(v4, r4, "agree", "risk", "wait")

        t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8")
        ix1 = bt.searchsorted(first + t1, "right") - 1
        assert np.array_equal(bt[ix1], first + t1)

        tr_ts, _, tr_risk = travel.data(w)
        ir = tr_ts.searchsorted(t1, side="right") - 1
        r1 = np.zeros((len(t1), 6, 2), dtype="f8")
        ok_r = ir >= 0; r1[ok_r] = tr_risk[ir[ok_r]]
        room1 = np.sign(np.round(r1[:, :, 0] - r1[:, :, 1], 10)).astype("i1")

        cw = CL[ix1]; dbw = dboth_h[ix1]; v_ann = vol_ann[ix1]; v24w = vol_24[ix1]; z24w = z24h[ix1]
        e4w = ema4[ix1]; e12w = ema12[ix1]
        s_atsl = s_atsl_full[ix1]; s_wave = s_wave_full[ix1]

        s_rm_tsl20 = col(lambda j: always_tsl_nc(cw[:, j], room1[:, j], v24w[:, j], 2.0, 24, z24w[:, j], 1.0))
        s_rm_tsl15 = col(lambda j: always_tsl_nc(cw[:, j], room1[:, j], v24w[:, j], 1.5, 12, z24w[:, j], 1.0))
        s_rm_ema = col(lambda j: wave_ema(cw[:, j], room1[:, j], v24w[:, j], e4w[:, j], e12w[:, j], z24w[:, j], 1.5, 1.0))
        s_rm_raw = room1.astype("f8")
        s_rm_db = np.where(room1 == dbw, room1, 0).astype("f8")

        def make_v10(sg): return cap_gross(freeze_weights(sg, sg * (0.10 / (v_ann * np.sqrt(6.0)))), 3.0)
        def make_rsize(sg, mult=1.0):
            al = np.where(sg > 0, r1[:, :, 0], np.where(sg < 0, r1[:, :, 1], 0.0))
            return cap_gross(freeze_weights(sg, sg * al * (mult / 3.0)), 3.0)

        h_atsl_v10 = make_v10(s_atsl)
        h_atsl_rs = make_rsize(s_atsl, 1.0)
        h_wave_rs = make_rsize(s_wave, 1.0)
        h_rm_tsl20 = make_rsize(s_rm_tsl20, 1.0)
        h_rm_tsl15 = make_rsize(s_rm_tsl15, 1.0)
        h_rm_ema = make_rsize(s_rm_ema, 1.0)
        h_rm_raw = make_rsize(s_rm_raw, 1.0)
        h_rm_db = make_rsize(s_rm_db, 1.0)

        # Part A: Oracle Gap Decomposition on recent 360d
        if w == "recent":
            hr = np.diff(np.log(rec_cl), axis=0)  # (N-1, 6)
            od = rec_odir[:-1]
            ora_ret = od * hr  # positive on every aligned oracle bar
            ora_tot = float(ora_ret.sum())
            u_rm4_s = np.sign(align_ffill(t4, h_room4, t1))[:-1]
            u_ag4_s = np.sign(align_ffill(t4, h_agree4, t1))[:-1]
            for nm, sg_mat in [
                ("1D_dboth", dbw[:-1]),
                ("atsl_nc24_10", np.sign(s_atsl[:-1])),
                ("wave_ema_tsl15", np.sign(s_wave[:-1])),
                ("room_1h", room1[:-1]),
                ("room_4h", u_rm4_s),
                ("agree_4h", u_ag4_s),
                ("room_1h_ema", np.sign(s_rm_ema[:-1])),
            ]:
                right = (sg_mat == od) & (od != 0)
                wrong = (sg_mat == -od) & (od != 0)
                flat = (sg_mat == 0) & (od != 0)
                n_act = max(1, int((od != 0).sum()))
                # Realized 1x signed log-return (pre-fee)
                net_dir = float((sg_mat * hr).sum())
                gap_rows.append(dict(
                    signal=nm,
                    right_hrs_pct=round(100 * right.sum() / n_act, 1),
                    wrong_hrs_pct=round(100 * wrong.sum() / n_act, 1),
                    flat_hrs_pct=round(100 * flat.sum() / n_act, 1),
                    hit_rate_when_active=round(100 * right.sum() / max(1, (right.sum() + wrong.sum())), 1),
                    net_log_pct_of_oracle=round(100 * net_dir / ora_tot, 2),
                ))

        tu = np.unique(np.r_[t1, t4]).astype("i8")
        u_atsl_rs = align_ffill(t1, h_atsl_rs, tu)
        u_wave_rs = align_ffill(t1, h_wave_rs, tu)
        u_room4 = align_ffill(t4, h_room4, tu)
        u_agree4 = align_ffill(t4, h_agree4, tu)

        wpanels = {
            "atsl_nc24_10": (t1, h_atsl_v10),
            "atsl_nc24_10_rsize": (t1, h_atsl_rs),
            "wave_ema_tsl15_rsize": (t1, h_wave_rs),
            "room_alone": (t4, np.ascontiguousarray(h_room4)),
            "agree_risk": (t4, np.ascontiguousarray(h_agree4)),
            "atsl_nc24_10_rsize_2x": (t1, make_rsize(s_atsl, 2.0)),
            "wave_ema_tsl15_rsize_2x": (t1, make_rsize(s_wave, 2.0)),
            "room_1h_tsl20": (t1, h_rm_tsl20),
            "room_1h_tsl15": (t1, h_rm_tsl15),
            "room_1h_ema": (t1, h_rm_ema),
            "room_1h_raw": (t1, h_rm_raw),
            "room_1h_2x": (t4, cap_gross(2.0 * h_room4, 3.5)),
            "room_gate_dboth": (t1, h_rm_db),
            "room_plus_atsl_50_50": (tu, cap_gross(0.5 * u_room4 + 0.5 * u_atsl_rs, 3.5)),
            "room_plus_atsl_add": (tu, cap_gross(u_room4 + u_atsl_rs, 3.5)),
            "room_plus_wave_add": (tu, cap_gross(u_room4 + u_wave_rs, 3.5)),
            "blend_agree_room_50_50": (tu, cap_gross(0.5 * u_agree4 + 0.5 * u_room4, 3.5)),
            "blend_agree_room_add": (tu, cap_gross(u_agree4 + 0.5 * u_room4, 3.5)),
            "blend_agree_atsl_add": (tu, cap_gross(u_agree4 + u_atsl_rs, 3.5)),
            "agree_risk_2x": (t4, cap_gross(2.0 * h_agree4, 3.5)),
        }
        assert len(wpanels) == 20

        def run_one(key):
            ts, h = wpanels[key]; rr, rp = [], []
            for case in CASES:
                eq, stats, _ = execute_any(z, ts, h, mark, b, 25, case)
                p = []
                info = dict(window=w, rule=key, hold=1.0, mode="targets", case=case, signals=int(np.count_nonzero(h)), **stats)
                rr.append(s.summarize(eq, calendar, info, p))
                rp.extend(p)
            return rr, rp

        with ThreadPoolExecutor(max_workers=3) as pool:
            res = list(pool.map(run_one, list(wpanels.keys())))

        for rr, rp in res:
            rows.extend(rr); parts.extend(rp)
            for row in rr:
                if row["case"] == "base" and row["dead"] < 0:
                    ts, h = wpanels[row["rule"]]
                    cp = [x for x in rp if x[6] == "base"]
                    item = SimpleNamespace(**row, sizing="targets", action="joint", share=25, id=f"{row['rule']}/base")
                    cuts_df = pd.DataFrame(cp, columns="step window coins rule hours mode case unit i j initial final net".split())
                    chk, cnt = verifier(w, z, mark, b, (ts, {row["rule"]: h}, ts), item, cuts_df)
                    checks.append(chk); legs.extend(cnt)

        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b, wpanels; gc.collect()

    gdf = pd.DataFrame(gap_rows)
    gdf.to_csv(BASE / "gap_decomp.csv", index=False)
    print("\n=== PART A: ORACLE GAP DECOMPOSITION (RECENT 360D, 6 COINS, ZIGZAG 2% BARS) ===")
    print(gdf.to_string(index=False))

    tables = baseline.summarize(rows, parts)
    a = tables["accounts"]; q = tables["summary"]; p = tables["periods"]
    for k, src in [("rejected", "invalid"), ("depleted", "dead")]:
        q[k] = [int((a.loc[(a.rule == r.rule) & (a.case == r.case), src] >= (1 if k == "rejected" else 0)).sum()) for r in q.itertuples()]
    q["pass"] &= (q.rejected == 0) & (q.depleted == 0)
    q["cagr"] = ((1 + q.older / 100) * (1 + q.middle / 100) * (1 + q.recent / 100)) ** (365 / 1395) * 100 - 100
    q["calmar"] = np.where(q.worst_dd.abs() > 0.1, q.cagr / q.worst_dd.abs(), 0.0)
    q["tot_log"] = np.log(1 + q.older / 100) + np.log(1 + q.middle / 100) + np.log(1 + q.recent / 100)
    q["cap_all_pct"] = 100.0 * q["tot_log"] / tot_oracle_lg
    q["cap_rec_pct"] = 100.0 * np.log(1 + q.recent / 100) / oracle_lg["recent"]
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

    piv = q.pivot(index="rule", columns="case", values="cagr")[CASES]
    binfo = q[q.case == "base"].set_index("rule")[["cap_all_pct", "cap_rec_pct", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "month_loss", "be_bp", "grossMax"]]
    binfo["joint"] = piv["joint"]
    print("\n=== PART B: ALL 20 RULES (SORTED BY 3-WINDOW ORACLE CAPTURE %) ===")
    print(binfo.sort_values("cap_all_pct", ascending=False).round(2).to_string())

    au = pd.DataFrame(checks); qb = q[q.case == "base"]
    print(f"\nPassed: {int(q['pass'].sum())}/{len(q)} | Positive all 3 (base): {len(qb[(qb.older>0)&(qb.middle>0)&(qb.recent>0)])}/{len(qb)}")
    print(f"Audited {len(au)} accounts, {int(au.minutes.sum())} mins, {int(au.fills.sum())} fills, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}", flush=True)


if __name__ == "__main__":
    main()
