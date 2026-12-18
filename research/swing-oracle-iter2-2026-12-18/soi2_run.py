"""Iteration 2: Harvesting 1h room & EMA4/12 hit rate without churn (24 rules x 4 cases x 3 windows)."""
import gc
import importlib.util
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
ITER1 = BASE.parent / "swing-oracle-iter1-2026-12-18"
sys.path.insert(0, str(ITER1))
import soi_run as soi

s = soi.s
baseline = soi.baseline
engine = soi.engine
travel = soi.travel
cap_strict = soi.cap_strict
intervals = soi.intervals
COINS = soi.COINS
CASES = soi.CASES


def wait_schedule(votes, risk, k_roll, allowed=None, continuous=False):
    """Exact cap_strict / priced rolling(k_roll) + 'wait' deadband + optional (allowed, slow) entry gate."""
    factor = risk * 0.5
    if continuous:
        # Continuous normalized asymmetry scaled to match median |r_side|/2 magnitude
        r0, r1 = risk[:, :, 0], risk[:, :, 1]
        asym = (r0 - r1) / np.maximum(r0 + r1, 1e-12)
        side_f = np.where(asym < 0.0, factor[:, :, 1], factor[:, :, 0])
        desired = (asym / 0.15) * side_f
        desired = np.clip(desired, -side_f * 1.5, side_f * 1.5)
    else:
        sg = np.sign(votes).astype("f8")
        desired = sg * np.where(sg < 0.0, factor[:, :, 1], factor[:, :, 0])
    sm = pd.DataFrame(desired).rolling(k_roll, min_periods=1).sum().to_numpy(dtype="f8") / float(k_roll)
    base = sm * (5.0 / 3.0)
    base[np.abs(base) < 1e-12] = 0.0
    # Cap gross <= 5.0
    gr = np.abs(base).sum(axis=1, keepdims=True)
    base = np.where(gr > 5.0, base * (5.0 / np.maximum(gr, 1e-12)), base)

    # 'wait' deadband (exact copy of priced.schedule mode='wait')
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

    # Entry-only gate (exact copy of cap_strict.schedule lines 220-226)
    last = np.zeros(6, dtype="f8")
    res = np.empty_like(banded)
    for i in range(n):
        x = banded[i]
        prev = last * np.sign(x)
        ready = (allowed[i] * x) > 0.0
        last = np.where(ready, x, np.sign(x) * np.minimum(np.abs(x), np.maximum(prev, 0.0)))
        res[i] = last
    return np.ascontiguousarray(res, dtype="f8")


def gate_only(base, allowed):
    """Apply cap_strict entry-only gate on top of an already-scheduled weight matrix."""
    n = len(base)
    last = np.zeros(6, dtype="f8")
    res = np.empty_like(base)
    for i in range(n):
        x = base[i]
        prev = last * np.sign(x)
        ready = (allowed[i] * x) > 0.0
        last = np.where(ready, x, np.sign(x) * np.minimum(np.abs(x), np.maximum(prev, 0.0)))
        res[i] = last
    return np.ascontiguousarray(res, dtype="f8")


def build_window_panels(w, first, z, b, bt, CL, z24h, ema4, ema12):
    """Build all 24 causal target-weight panels for one window (shared by run & replay)."""
    n = len(z) - 1
    t4, r4, v4 = cap_strict.sample(w, first, z, b, False)
    h_room4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "room", "risk", "wait"))
    h_agree4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "agree", "risk", "wait"))
    h_mkt4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "market", "risk", "wait"))

    t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8")
    ix1 = bt.searchsorted(first + t1, "right") - 1
    assert np.array_equal(bt[ix1], first + t1)

    tr_ts, _, tr_risk = travel.data(w)
    ir = tr_ts.searchsorted(t1, side="right") - 1
    r1 = np.zeros((len(t1), 6, 2), dtype="f8")
    ok_r = ir >= 0
    r1[ok_r] = tr_risk[ir[ok_r]]
    room1 = np.sign(np.round(r1[:, :, 0] - r1[:, :, 1], 10)).astype("i1")
    asym1 = np.abs(r1[:, :, 0] - r1[:, :, 1]) / np.maximum(r1[:, :, 0] + r1[:, :, 1], 1e-12)

    z24w = z24h[ix1]
    e4w, e12w = ema4[ix1], ema12[ix1]
    ema_dir1 = np.where(e4w > e12w, 1, np.where(e4w < e12w, -1, 0)).astype("i1")

    # Align EMA4/12 and z24h to 4h decision timestamps strictly causally (last completed 1h <= t4)
    ix4_from_1 = bt.searchsorted(first + t4, "right") - 1
    ema_dir4 = np.where(ema4[ix4_from_1] > ema12[ix4_from_1], 1, np.where(ema4[ix4_from_1] < ema12[ix4_from_1], -1, 0)).astype("i1")
    z24_4 = z24h[ix4_from_1]

    # Align 4h market sign to 1h strictly causally
    mkt4_s = v4["market"][:, :, 1].astype("i1")
    mkt1_s = np.sign(soi.align_ffill(t4, mkt4_s.astype("f8"), t1)).astype("i1")
    ag1_vote = (mkt1_s * (mkt1_s == room1)).astype("i1")

    # Group B: 1h room + rolling(K) + wait
    h_rm1_12 = wait_schedule(room1, r1, 12)
    h_rm1_24 = wait_schedule(room1, r1, 24)
    h_rm1_36 = wait_schedule(room1, r1, 36)
    h_rm1_48 = wait_schedule(room1, r1, 48)
    h_rm1_24_cont = wait_schedule(room1, r1, 24, continuous=True)

    # Group C: hysteresis deadzone on room1
    h_hys10 = wait_schedule(np.where(asym1 > 0.10, room1, 0), r1, 24)
    h_hys15 = wait_schedule(np.where(asym1 > 0.15, room1, 0), r1, 24)
    h_hys20 = wait_schedule(np.where(asym1 > 0.20, room1, 0), r1, 24)

    # Group D: (allowed, slow) entry gating
    all_rm1_ema = np.where(ema_dir1 == room1, room1, 0)
    h_rm1_24_ema = wait_schedule(room1, r1, 24, allowed=all_rm1_ema)

    rm4_s = v4["room"][:, :, 1].astype("i1")
    ag4_s = v4["agree"][:, :, 1].astype("i1")
    nc4_rm = np.where(np.isfinite(z24_4) & ((rm4_s * z24_4) > 1.0), 0, rm4_s)
    h_rm4_ema = gate_only(h_room4, np.where(ema_dir4 == rm4_s, rm4_s, 0))
    h_rm4_nc = gate_only(h_room4, nc4_rm)
    h_rm4_ema_nc = gate_only(h_room4, np.where(ema_dir4 == nc4_rm, nc4_rm, 0))

    nc4_ag = np.where(np.isfinite(z24_4) & ((ag4_s * z24_4) > 1.0), 0, ag4_s)
    h_ag4_ema = gate_only(h_agree4, np.where(ema_dir4 == ag4_s, ag4_s, 0))
    h_ag4_ema_nc = gate_only(h_agree4, np.where(ema_dir4 == nc4_ag, nc4_ag, 0))

    # Group E: 1h agree + market
    h_ag1_24 = wait_schedule(ag1_vote, r1, 24)
    h_ag1_24_ema = wait_schedule(ag1_vote, r1, 24, allowed=np.where(ema_dir1 == ag1_vote, ag1_vote, 0))
    h_ag1_48 = wait_schedule(ag1_vote, r1, 48)

    # Group F: blends & scaled
    h_blend_1h = soi.cap_gross(h_ag1_24 + 0.5 * h_rm1_24, 3.5)
    h_blend_4h_ema = soi.cap_gross(h_ag4_ema + 0.5 * h_rm4_ema, 3.5)
    h_ag1_24_2x = soi.cap_gross(2.0 * h_ag1_24, 3.5)

    wpanels = {
        "room_alone": (t4, h_room4),
        "agree_risk": (t4, h_agree4),
        "agree_risk_2x": (t4, soi.cap_gross(2.0 * h_agree4, 3.5)),
        "rm1h_w12": (t1, h_rm1_12),
        "rm1h_w24": (t1, h_rm1_24),
        "rm1h_w36": (t1, h_rm1_36),
        "rm1h_w48": (t1, h_rm1_48),
        "rm1h_w24_cont": (t1, h_rm1_24_cont),
        "rm1h_hys10_w24": (t1, h_hys10),
        "rm1h_hys15_w24": (t1, h_hys15),
        "rm1h_hys20_w24": (t1, h_hys20),
        "rm1h_w24_ema": (t1, h_rm1_24_ema),
        "rm4h_ema": (t4, h_rm4_ema),
        "rm4h_nochase": (t4, h_rm4_nc),
        "rm4h_ema_nc": (t4, h_rm4_ema_nc),
        "ag4h_ema": (t4, h_ag4_ema),
        "ag4h_ema_nc": (t4, h_ag4_ema_nc),
        "market_risk": (t4, h_mkt4),
        "ag1h_w24": (t1, h_ag1_24),
        "ag1h_w24_ema": (t1, h_ag1_24_ema),
        "ag1h_w48": (t1, h_ag1_48),
        "blend_ag1h_rm1h_add": (t1, h_blend_1h),
        "blend_ag4_ema_rm4_ema_add": (t4, h_blend_4h_ema),
        "ag1h_w24_2x": (t1, h_ag1_24_2x),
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
    print(f"ZigZag(2%) oracle log-growth: older={oracle_lg['older']:.3f}, middle={oracle_lg['middle']:.3f}, recent={oracle_lg['recent']:.3f}, total={tot_oracle_lg:.3f}", flush=True)

    rows, parts, checks, legs, gap_rows = [], [], [], [], []
    verifier = FunctionType(engine.verify.__code__, dict(engine.verify.__globals__, schedule=soi.schedule, execute=soi.execute_any))

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z); calendar = s.cuts(first, n)
        for k in ("month", "block"):
            np.testing.assert_array_equal(calendar[k], intervals(w, n, first)[k])

        t1, t4, ix1, wpanels = build_window_panels(w, first, z, b, bt, CL, z24h, ema4, ema12)
        assert len(wpanels) == 24

        if w == "recent":
            hr = np.diff(np.log(rec_cl), axis=0)
            od = rec_odir[:-1]
            ora_tot = float((od * hr).sum())
            for nm in ["room_alone", "rm1h_w24", "rm1h_w48", "rm1h_hys15_w24", "rm1h_w24_ema", "rm4h_ema", "agree_risk", "ag4h_ema", "ag1h_w24", "ag1h_w24_ema", "market_risk"]:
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
    a = tables["accounts"]; q = tables["summary"]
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

    au = pd.DataFrame(checks); qb = q[q.case == "base"]
    print(f"\nPassed: {int(q['pass'].sum())}/{len(q)} | Positive all 3 (base): {len(qb[(qb.older>0)&(qb.middle>0)&(qb.recent>0)])}/{len(qb)}")
    print(f"Audited {len(au)} accounts, {int(au.minutes.sum())} mins, {int(au.fills.sum())} fills, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}", flush=True)


if __name__ == "__main__":
    main()
