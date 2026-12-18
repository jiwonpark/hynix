"""Iteration 3: 4h continuous asymmetry, untested cap_strict signals, and correlation-driven blends (24 rules x 4 cases x 3 windows)."""
import gc
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
ITER1 = BASE.parent / "swing-oracle-iter1-2026-12-18"
ITER2 = BASE.parent / "swing-oracle-iter2-2026-12-18"
sys.path.insert(0, str(ITER2))
sys.path.insert(0, str(ITER1))
import soi_run as soi
import soi2_run as soi2

s = soi.s
baseline = soi.baseline
engine = soi.engine
travel = soi.travel
cap_strict = soi.cap_strict
intervals = soi.intervals
COINS = soi.COINS
CASES = soi.CASES


def wait_schedule_cont(votes, risk, k_roll, allowed=None, clip_mult=1.5, mask_to_votes=False):
    """Rolling(k_roll) continuous normalized asymmetry (r0-r1)/(r0+r1) + 'wait' deadband + optional entry gate."""
    factor = risk * 0.5
    r0, r1 = risk[:, :, 0], risk[:, :, 1]
    asym = (r0 - r1) / np.maximum(r0 + r1, 1e-12)
    side_f = np.where(asym < 0.0, factor[:, :, 1], factor[:, :, 0])
    desired = np.clip((asym / 0.15) * side_f, -side_f * clip_mult, side_f * clip_mult)
    if mask_to_votes:
        sg = np.sign(votes).astype("f8")
        desired = np.where((sg * asym) > 0.0, desired, 0.0)
    sm = pd.DataFrame(desired).rolling(k_roll, min_periods=1).sum().to_numpy(dtype="f8") / float(k_roll)
    base = sm * (5.0 / 3.0)
    base[np.abs(base) < 1e-12] = 0.0
    gr = np.abs(base).sum(axis=1, keepdims=True)
    base = np.where(gr > 5.0, base * (5.0 / np.maximum(gr, 1e-12)), base)

    n = len(base)
    old = np.zeros(6, dtype="f8")
    banded = np.empty_like(base)
    for i in range(n):
        x = base[i]
        d = np.sign(x)
        prev = d * old
        w = np.where(x < 0.0, factor[i, :, 1], factor[i, :, 0])
        old = d * np.clip(prev, np.maximum(np.abs(x) - w * (5.0 / 18.0), 0.0), np.abs(x))
        banded[i] = old

    if allowed is None:
        return np.ascontiguousarray(banded, dtype="f8")
    return soi2.gate_only(banded, allowed)


def apply_tsl_to_weights(h_base, cl, vol24, sl_sig=2.0, cd_bars=6):
    """Per-coin trailing stop on scheduled weights (6 bars = 24h on 4h grid). Uses only causal prices & signal direction."""
    n = len(h_base)
    out = np.zeros_like(h_base)
    for j in range(6):
        cur_d = 0; cd = 0; ref_px = 0.0; dist = 0.0; prev_sd = 0
        for i in range(n):
            wv = float(h_base[i, j])
            sd = 1 if wv > 0 else (-1 if wv < 0 else 0)
            c = float(cl[i, j]); v24 = float(vol24[i, j])
            if sd != prev_sd and sd != 0:
                cd = 0
            prev_sd = sd
            if cd > 0:
                cd -= 1; cur_d = 0; out[i, j] = 0.0; continue
            if cur_d != 0 and cur_d == sd:
                if cur_d == 1 and c > ref_px: ref_px = c
                elif cur_d == -1 and c < ref_px: ref_px = c
                if cur_d * (c / ref_px - 1.0) <= -dist:
                    cur_d = 0; cd = cd_bars; out[i, j] = 0.0; continue
                out[i, j] = wv
            elif cur_d == 0 and sd != 0:
                cur_d = sd; ref_px = c; dist = sl_sig * v24
                out[i, j] = wv
            elif sd == 0:
                cur_d = 0; out[i, j] = 0.0
            else:
                cur_d = sd; ref_px = c; dist = sl_sig * v24
                out[i, j] = wv
    return np.ascontiguousarray(out, dtype="f8")


def build_window_panels(w, first, z, b, bt, CL, vol_24, z24h, ema4, ema12):
    n = len(z) - 1
    t4, r4, v4 = cap_strict.sample(w, first, z, b, False)
    h_room4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "room", "risk", "wait"))
    h_agree4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "agree", "risk", "wait"))
    h_mkt4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "market", "risk", "wait"))
    h_tog4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "together", "risk", "wait"))
    h_tac4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "tactical", "risk", "wait"))
    h_end4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "endpoint", "risk", "wait"))

    t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8")
    ix1 = bt.searchsorted(first + t1, "right") - 1
    assert np.array_equal(bt[ix1], first + t1)

    tr_ts, _, tr_risk = travel.data(w)
    ir = tr_ts.searchsorted(t1, side="right") - 1
    r1 = np.zeros((len(t1), 6, 2), dtype="f8")
    ok_r = ir >= 0; r1[ok_r] = tr_risk[ir[ok_r]]
    room1 = np.sign(np.round(r1[:, :, 0] - r1[:, :, 1], 10)).astype("i1")

    ix4_1 = bt.searchsorted(first + t4, "right") - 1
    c4 = CL[ix4_1]; v24_4 = vol_24[ix4_1]; z24_4 = z24h[ix4_1]
    ema_dir4 = np.where(ema4[ix4_1] > ema12[ix4_1], 1, np.where(ema4[ix4_1] < ema12[ix4_1], -1, 0)).astype("i1")
    ema_dir1 = np.where(ema4[ix1] > ema12[ix1], 1, np.where(ema4[ix1] < ema12[ix1], -1, 0)).astype("i1")
    z24_1 = z24h[ix1]

    rm4_s = v4["room"][:, :, 1].astype("i1")
    ag4_s = v4["agree"][:, :, 1].astype("i1")
    tog4_s = v4["together"][:, :, 1].astype("i1")
    asym4 = np.abs(r4[:, :, 0] - r4[:, :, 1]) / np.maximum(r4[:, :, 0] + r4[:, :, 1], 1e-12)

    nc4_rm = np.where(np.isfinite(z24_4) & ((rm4_s * z24_4) > 1.0), 0, rm4_s)
    ema_nc4_rm = np.where(ema_dir4 == nc4_rm, nc4_rm, 0)
    nc4_ag = np.where(np.isfinite(z24_4) & ((ag4_s * z24_4) > 1.0), 0, ag4_s)
    nc1_rm = np.where(np.isfinite(z24_1) & ((room1 * z24_1) > 1.0), 0, room1)
    ema_nc1_rm = np.where(ema_dir1 == nc1_rm, nc1_rm, 0)

    h_rm4_en = soi2.gate_only(h_room4, ema_nc4_rm)
    h_rm1_c24 = wait_schedule_cont(room1, r1, 24, clip_mult=1.5)
    h_rm1_c48 = wait_schedule_cont(room1, r1, 48, clip_mult=1.5)
    h_rm1_c24_en = wait_schedule_cont(room1, r1, 24, allowed=ema_nc1_rm, clip_mult=1.5)

    h_rm4_c = wait_schedule_cont(rm4_s, r4, 6, clip_mult=1.5)
    h_rm4_c10 = wait_schedule_cont(rm4_s, r4, 6, clip_mult=1.0)
    h_rm4_c_nc = wait_schedule_cont(rm4_s, r4, 6, allowed=nc4_rm, clip_mult=1.5)
    h_rm4_c_en = wait_schedule_cont(rm4_s, r4, 6, allowed=ema_nc4_rm, clip_mult=1.5)
    h_rm4_hys10 = soi2.wait_schedule(np.where(asym4 > 0.10, rm4_s, 0), r4, 6)

    h_ag4_nc = soi2.gate_only(h_agree4, nc4_ag)
    h_ag4_c = wait_schedule_cont(ag4_s, r4, 6, clip_mult=1.5, mask_to_votes=True)

    ag_tog_vote = (tog4_s * (tog4_s == rm4_s)).astype("i1")
    h_ag_tog = soi2.wait_schedule(ag_tog_vote, r4, 6)

    h_rm4_tsl20 = apply_tsl_to_weights(h_room4, c4, v24_4, sl_sig=2.0, cd_bars=6)

    wpanels = {
        "agree_risk": (t4, h_agree4),
        "agree_risk_2x": (t4, soi.cap_gross(2.0 * h_agree4, 3.5)),
        "rm4h_ema_nc": (t4, h_rm4_en),
        "rm1h_w24_cont": (t1, h_rm1_c24),
        "rm4h_cont": (t4, h_rm4_c),
        "rm4h_cont_cap10": (t4, h_rm4_c10),
        "rm4h_cont_nc": (t4, h_rm4_c_nc),
        "rm4h_cont_ema_nc": (t4, h_rm4_c_en),
        "rm1h_w48_cont": (t1, h_rm1_c48),
        "rm1h_w24_cont_ema_nc": (t1, h_rm1_c24_en),
        "rm4h_hys10": (t4, h_rm4_hys10),
        "ag4h_nochase": (t4, h_ag4_nc),
        "ag4h_cont": (t4, h_ag4_c),
        "together_risk": (t4, h_tog4),
        "tactical_risk": (t4, h_tac4),
        "endpoint_risk": (t4, h_end4),
        "agree_together": (t4, h_ag_tog),
        "rm4h_tsl20": (t4, h_rm4_tsl20),
        "rm4h_ema_nc_15x": (t4, soi.cap_gross(1.5 * h_rm4_en, 3.5)),
        "rm4h_ema_nc_2x": (t4, soi.cap_gross(2.0 * h_rm4_en, 3.5)),
        "blend_ag4_rm4en_add": (t4, soi.cap_gross(h_agree4 + 0.5 * h_rm4_en, 3.5)),
        "blend_ag4_rm4c_add": (t4, soi.cap_gross(h_agree4 + 0.5 * h_rm4_c, 3.5)),
        "blend_ag4_rm4en_15x": (t4, soi.cap_gross(1.5 * h_agree4 + 0.75 * h_rm4_en, 3.5)),
        "blend_ag4_rm4en_tac": (t4, soi.cap_gross(h_agree4 + 0.5 * h_rm4_en + 0.5 * h_tac4, 3.5)),
    }
    return t1, t4, ix1, wpanels


def main():
    t0 = time.time()
    bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12 = soi.load_hourly()
    print(f"loaded 6-coin 1h data ({len(bt)} bars, digests OK, {time.time()-t0:.1f}s)", flush=True)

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
            od[:, j], lg5, _ = soi.zigzag_dir_arr(cw[:, j], 0.02)
            lgs.append(lg5)
        oracle_lg[w] = float(np.mean(lgs))
        if w == "recent":
            rec_odir = od; rec_cl = cw
    tot_oracle_lg = sum(oracle_lg.values())

    rows, parts, checks, legs, gap_rows = [], [], [], [], []
    verifier = FunctionType(engine.verify.__code__, dict(engine.verify.__globals__, schedule=soi.schedule, execute=soi.execute_any))

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z); calendar = s.cuts(first, n)
        for k in ("month", "block"):
            np.testing.assert_array_equal(calendar[k], intervals(w, n, first)[k])

        t1, t4, ix1, wpanels = build_window_panels(w, first, z, b, bt, CL, vol_24, z24h, ema4, ema12)
        assert len(wpanels) == 24

        if w == "recent":
            hr = np.diff(np.log(rec_cl), axis=0)
            od = rec_odir[:-1]
            ora_tot = float((od * hr).sum())
            for nm in ["rm4h_ema_nc", "rm4h_cont", "rm4h_cont_ema_nc", "rm4h_hys10", "rm4h_tsl20", "agree_risk", "ag4h_nochase", "ag4h_cont", "together_risk", "tactical_risk", "endpoint_risk", "agree_together"]:
                ts_k, h_k = wpanels[nm]
                sg_mat = np.sign(soi.align_ffill(ts_k, h_k, t1))[:-1]
                right = (sg_mat == od) & (od != 0)
                wrong = (sg_mat == -od) & (od != 0)
                flat = (sg_mat == 0) & (od != 0)
                n_act = max(1, int((od != 0).sum()))
                net_dir = float((sg_mat * hr).sum())
                gap_rows.append(dict(
                    signal=nm,
                    right_hrs_pct=round(100 * right.sum() / n_act, 1),
                    wrong_hrs_pct=round(100 * wrong.sum() / n_act, 1),
                    flat_hrs_pct=round(100 * flat.sum() / n_act, 1),
                    hit_rate_when_active=round(100 * right.sum() / max(1, right.sum() + wrong.sum()), 1),
                    net_log_pct_of_oracle=round(100 * net_dir / ora_tot, 2),
                ))

        def run_one(key):
            ts, h = wpanels[key]; rr, rp = [], []
            for case in CASES:
                eq, stats, _ = soi.execute_any(z, ts, h, mark, b, 25, case)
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

    gdf = pd.DataFrame(gap_rows).sort_values("hit_rate_when_active", ascending=False)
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
    binfo = q[q.case == "base"].set_index("rule")[["cap_all_pct", "cap_rec_pct", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "month_loss", "fills", "be_bp", "grossMax"]]
    binfo["joint"] = piv["joint"]
    print("\n=== PART B: ALL 24 RULES (SORTED BY CALMAR) ===")
    print(binfo.sort_values("calmar", ascending=False).round(2).to_string())

    # Monthly correlation matrix (base)
    pm = p[(p.case == "base") & (p.unit == "month")].copy()
    pm["mkey"] = pm["window"] + "_" + pm["i"].astype(str)
    cols = [c for c in ["rm4h_ema_nc", "rm4h_cont", "rm4h_cont_nc", "agree_risk", "ag4h_cont", "together_risk", "tactical_risk", "endpoint_risk", "agree_together"] if c in pm.rule.unique()]
    cm = pm[pm.rule.isin(cols)].pivot(index="mkey", columns="rule", values="net").corr()
    cm.to_csv(BASE / "monthly_corr.csv")
    print("\n=== MONTHLY RETURN CORRELATION (BASE) ===")
    print(cm.round(3).to_string())

    au = pd.DataFrame(checks); qb = q[q.case == "base"]
    print(f"\nPassed: {int(q['pass'].sum())}/{len(q)} | Positive all 3 (base): {len(qb[(qb.older>0)&(qb.middle>0)&(qb.recent>0)])}/{len(qb)}")
    print(f"Audited {len(au)} accounts, {int(au.minutes.sum())} mins, {int(au.fills.sum())} fills, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}", flush=True)


if __name__ == "__main__":
    main()
