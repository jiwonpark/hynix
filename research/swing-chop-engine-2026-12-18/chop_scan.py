"""Test 18 standalone chop-harvesting / market-neutral / carry engines in strict trim.so,
specifically measuring performance inside the 3 worst drawdown periods and correlation with kelly_p20.
"""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "swing-dd-regime-2026-12-18"))
import sdr_run as sdr
soi = sdr.soi; s = soi.s; cap_strict = soi.cap_strict; soi3 = sdr.soi3; COINS = soi.COINS; CASES = soi.CASES


def deadband_smooth(wt, band=0.05):
    """Simple symmetric no-trade band to prevent 5bp micro-rebalance churn."""
    n = len(wt)
    out = np.empty_like(wt)
    old = np.zeros(6, dtype="f8")
    for i in range(n):
        x = wt[i]
        diff = np.abs(x - old)
        old = np.where((x == 0.0) | (diff > band), x, old)
        out[i] = old
    return np.ascontiguousarray(out, dtype="f8")


def cs_weights(score, gross=1.0, band=0.06):
    """Cross-sectional dollar-neutral weights proportional to demeaned score, scaled to `gross`."""
    sc = np.where(np.isfinite(score), score, 0.0)
    dm = sc - sc.mean(axis=1, keepdims=True)
    ab = np.abs(dm).sum(axis=1, keepdims=True)
    w = np.where(ab > 1e-12, dm / np.maximum(ab, 1e-12) * gross, 0.0)
    return deadband_smooth(w, band)


def build_chop_panels(w, first, z, b, bt, CL, vol_ann, z24h, er168):
    n = len(z) - 1
    t4, r4, v4 = cap_strict.sample(w, first, z, b, False)
    ix4_1 = bt.searchsorted(first + t4, "right") - 1
    c4 = CL[ix4_1]
    va4 = np.maximum(0.15, vol_ann[ix4_1]).mean(axis=1)
    er4 = er168[ix4_1]
    chop_mask = (er4 < 0.10)[:, None].astype("f8")
    chop_soft = np.clip((0.12 - er4) / 0.06, 0.0, 1.0)[:, None]

    # Exact baseline: kelly_p20
    h_end4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "endpoint", "risk", "wait"))
    rm4_s = v4["room"][:, :, 1].astype("i1")
    z24_4 = z24h[ix4_1]
    nc4_rm = np.where(np.isfinite(z24_4) & ((rm4_s * z24_4) > 1.0), 0, rm4_s)
    h_rm4 = soi3.wait_schedule_cont(rm4_s, r4, 6, allowed=nc4_rm, clip_mult=1.5)
    cap = lambda x, c=4.0: soi.cap_gross(x, c)
    h_orth = cap(h_rm4 + h_end4, 4.5)
    h_kel20 = cap(h_orth * np.clip((0.65 / va4) ** 2.0, 0.10, 1.5)[:, None], 4.0)

    # 1. Exact cumulative funding rate (z[1:,:,4] / z[:-1,:,3]) sampled at t4
    fr_min = z[1:, :, 4] / np.maximum(z[:-1, :, 3], 1e-12)
    fr_cum = np.vstack([np.zeros((1, 6)), np.cumsum(fr_min, axis=0)])
    # Funding rate over each 4h interval ending at t4
    t4_prev = np.maximum(0, t4 - 240)
    fr_4h = fr_cum[t4] - fr_cum[t4_prev]  # (T, 6)
    fr_1d = pd.DataFrame(fr_4h).rolling(6, min_periods=1).sum().to_numpy()
    fr_3d = pd.DataFrame(fr_4h).rolling(18, min_periods=1).sum().to_numpy()
    fr_7d = pd.DataFrame(fr_4h).rolling(42, min_periods=1).sum().to_numpy()
    fr_14d = pd.DataFrame(fr_4h).rolling(84, min_periods=1).sum().to_numpy()

    # Cross-sectional & directional carry (short positive funding, long negative funding)
    h_carry_cs_3d = cs_weights(-fr_3d, gross=1.5, band=0.08)
    h_carry_cs_7d = cs_weights(-fr_7d, gross=1.5, band=0.08)
    h_carry_cs_14d = cs_weights(-fr_14d, gross=1.5, band=0.08)
    # Directional carry: only short when fr_7d > threshold, long when < -threshold (smoothed)
    fr_z = fr_7d / np.maximum(0.0005, pd.DataFrame(fr_7d).rolling(180, min_periods=18).std().to_numpy())
    h_carry_dir_7d = deadband_smooth(np.clip(-fr_z * 0.15, -0.30, 0.30), 0.08)
    # Reverse carry (momentum of funding = crowding into trend?)
    h_carry_rev_7d = cs_weights(fr_7d, gross=1.5, band=0.08)

    # 2. Cross-sectional mean reversion & momentum (from CL, strictly causal up to t4)
    def ret_lb(hrs):
        r = np.zeros_like(CL); r[hrs:] = CL[hrs:] / CL[:-hrs] - 1.0
        return r[ix4_1]
    r1d, r3d, r7d, r14d = ret_lb(24), ret_lb(72), ret_lb(168), ret_lb(336)
    h_mr_cs_1d = cs_weights(-r1d, gross=1.5, band=0.10)
    h_mr_cs_3d = cs_weights(-r3d, gross=1.5, band=0.10)
    h_mr_cs_7d = cs_weights(-r7d, gross=1.5, band=0.10)
    h_mr_cs_3d_chop = deadband_smooth(cs_weights(-r3d, gross=1.5, band=0.02) * chop_soft, 0.10)
    h_mom_cs_7d = cs_weights(r7d, gross=1.5, band=0.10)
    h_mom_cs_14d = cs_weights(r14d, gross=1.5, band=0.10)

    # 3. Directional mean reversion strictly in chop (ER168 < 0.10)
    z72 = r3d / np.maximum(0.01, vol_ann[ix4_1] * np.sqrt(72 / 8760.0))
    h_mr_dir_chop = deadband_smooth(np.clip(-z72 * 0.12, -0.25, 0.25) * chop_soft, 0.08)

    # 4. Cross-sectional taker volume imbalance (b[:,:,2] buy, b[:,:,0] sell)
    buy_cum = np.vstack([np.zeros((1, 6)), np.cumsum(b[:, :, 2], axis=0)])
    sell_cum = np.vstack([np.zeros((1, 6)), np.cumsum(b[:, :, 0], axis=0)])
    bu_4h = buy_cum[t4] - buy_cum[t4_prev]
    se_4h = sell_cum[t4] - sell_cum[t4_prev]
    imb_4h = (bu_4h - se_4h) / np.maximum(bu_4h + se_4h, 1e-12)
    imb_1d = pd.DataFrame(imb_4h).rolling(6, min_periods=1).mean().to_numpy()
    imb_3d = pd.DataFrame(imb_4h).rolling(18, min_periods=1).mean().to_numpy()
    h_flow_mr_1d = cs_weights(-imb_1d, gross=1.5, band=0.10)
    h_flow_mr_3d = cs_weights(-imb_3d, gross=1.5, band=0.10)
    h_flow_mom_3d = cs_weights(imb_3d, gross=1.5, band=0.10)

    # 5. Low-vol / defensive cross-sectional (long lowest-vol coins, short highest-vol coins = BAB!)
    vc4 = np.maximum(0.15, vol_ann[ix4_1])
    h_bab = cs_weights(-vc4, gross=1.5, band=0.06)

    # 6. Untested cap_strict signals: relative (pure dollar-neutral!) & common
    _, _, _, _, x_raw, y_raw, _ = (None,)*7
    # Fast access via cap_strict.split_fit
    t_p, r_p, grid, start, x, y, _ = cap_strict.panel(w, first, z, b, False)
    fit, _ = cap_strict.split_fit(grid, x, y, False)
    vt_all = cap_strict.votes(fit)
    v_ext = {k: vt_all[k][start:] for k in ["relative", "common", "day", "three_days"]}
    h_cs_rel = np.ascontiguousarray(cap_strict.schedule(v_ext, r4, "relative", "risk", "wait"))
    h_cs_3d = np.ascontiguousarray(cap_strict.schedule(v_ext, r4, "three_days", "risk", "wait"))

    wpanels = {
        "kelly_p20": (t4, h_kel20),
        "carry_cs_3d": (t4, cap(h_carry_cs_3d, 3.0)),
        "carry_cs_7d": (t4, cap(h_carry_cs_7d, 3.0)),
        "carry_cs_14d": (t4, cap(h_carry_cs_14d, 3.0)),
        "carry_dir_7d": (t4, cap(h_carry_dir_7d, 3.0)),
        "carry_rev_7d": (t4, cap(h_carry_rev_7d, 3.0)),
        "mr_cs_1d": (t4, cap(h_mr_cs_1d, 3.0)),
        "mr_cs_3d": (t4, cap(h_mr_cs_3d, 3.0)),
        "mr_cs_7d": (t4, cap(h_mr_cs_7d, 3.0)),
        "mr_cs_3d_chop": (t4, cap(h_mr_cs_3d_chop, 3.0)),
        "mom_cs_7d": (t4, cap(h_mom_cs_7d, 3.0)),
        "mom_cs_14d": (t4, cap(h_mom_cs_14d, 3.0)),
        "mr_dir_chop": (t4, cap(h_mr_dir_chop, 3.0)),
        "flow_mr_1d": (t4, cap(h_flow_mr_1d, 3.0)),
        "flow_mr_3d": (t4, cap(h_flow_mr_3d, 3.0)),
        "flow_mom_3d": (t4, cap(h_flow_mom_3d, 3.0)),
        "bab_lowvol": (t4, cap(h_bab, 3.0)),
        "ridge_relative": (t4, cap(h_cs_rel, 3.0)),
        "ridge_3day": (t4, cap(h_cs_3d, 3.0)),
    }
    return t4, wpanels


def main():
    t0 = time.time()
    bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12 = soi.load_hourly()
    er168, _ = sdr.compute_regime_features(CL)
    print(f"loaded 6-coin data ({time.time()-t0:.1f}s)", flush=True)

    # Target worst-DD dates (KST) to check inside-DD return of every standalone engine!
    dd_spans = [
        ("older", "2023-01-30", "2023-08-15", "dd23"),
        ("older", "2024-05-02", "2024-10-04", "dd24"),
        ("middle", "2025-02-28", "2025-05-06", "dd25"),
        ("recent", "2026-06-06", "2026-06-16", "dd26"),
    ]
    rows, parts = [], []
    span_ret = {}

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z); calendar = s.cuts(first, n)
        t4, wpanels = build_chop_panels(w, first, z, b, bt, CL, vol_ann, z24h, er168)
        t_day = np.arange(0, n + 1, 1440, dtype="i8")
        dates = [pd.Timestamp((first + int(m) + 540) * 60, unit="s").strftime("%Y-%m-%d") for m in t_day]

        def run_one(key):
            ts, h = wpanels[key]; rr, rp = [], []; sr = {}
            for case in ["noCommission", "base", "joint"]:
                eq, stats, _ = soi.execute_any(z, ts, h, mark, b, 25, case)
                p = []
                info = dict(window=w, rule=key, hold=1.0, mode="targets", case=case, signals=int(np.count_nonzero(h)), **stats)
                rr.append(s.summarize(eq, calendar, info, p)); rp.extend(p)
                if case == "base":
                    eq_d = eq[t_day]
                    for sw, d0, d1, tag in dd_spans:
                        if sw == w:
                            i0 = max(0, min(len(dates) - 1, dates.index(d0) if d0 in dates else 0))
                            i1 = max(i0, min(len(dates) - 1, dates.index(d1) if d1 in dates else len(dates) - 1))
                            sr[tag] = round(float(eq_d[i1] / eq_d[i0] - 1.0) * 100.0, 1)
            return key, rr, rp, sr

        with ThreadPoolExecutor(max_workers=3) as pool:
            res = list(pool.map(run_one, list(wpanels.keys())))
        for key, rr, rp, sr in res:
            rows.extend(rr); parts.extend(rp)
            span_ret.setdefault(key, {}).update(sr)
        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b, wpanels; gc.collect()

    tables = soi.baseline.summarize(rows, parts)
    a = tables["accounts"]; q = tables["summary"]; p = tables["periods"]
    q["cagr"] = ((1 + q.older / 100) * (1 + q.middle / 100) * (1 + q.recent / 100)) ** (365 / 1395) * 100 - 100
    q["calmar"] = np.where(q.worst_dd.abs() > 0.1, q.cagr / q.worst_dd.abs(), 0.0)
    agg = a.groupby(["rule", "case"])[["turnover", "pnl", "funding", "grossMax"]].agg({"turnover": "sum", "pnl": "sum", "funding": "sum", "grossMax": "max"}).reset_index()
    agg["be_bp"] = np.where(agg["turnover"] > 0, (agg["pnl"] + agg["funding"]) / agg["turnover"] * 1e4, 0.0)
    q = q.merge(agg[["rule", "case", "be_bp", "grossMax"]], on=["rule", "case"], how="left")

    # Correlation with kelly_p20 (monthly net)
    pm = p[(p.case == "base") & (p.unit == "month")].copy()
    pm["mkey"] = pm["window"] + "_" + pm["i"].astype(str)
    piv_m = pm.pivot(index="mkey", columns="rule", values="net")
    corrs = piv_m.corr()["kelly_p20"].to_dict()

    piv_c = q.pivot(index="rule", columns="case", values="cagr")
    b = q[q.case == "base"].set_index("rule")[["older", "middle", "recent", "cagr", "worst_dd", "calmar", "be_bp", "grossMax"]].copy()
    b["cagr_0bp"] = piv_c["noCommission"]
    b["joint"] = piv_c["joint"]
    b["corr_kel"] = [round(corrs.get(k, 0.0), 3) for k in b.index]
    for tag in ["dd23", "dd24", "dd25", "dd26"]:
        b[tag] = [span_ret.get(k, {}).get(tag, 0.0) for k in b.index]
    b["dd_sum"] = b["dd23"] + b["dd24"] + b["dd25"] + b["dd26"]
    b.to_csv(BASE / "chop_scan.csv")
    print("\n=== STANDALONE CHOP / CARRY / STAT-ARB SCAN (SORTED BY CAGR) ===")
    print(b.sort_values("cagr", ascending=False).round(2).to_string())


if __name__ == "__main__":
    main()
