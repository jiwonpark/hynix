"""Hyperion Directionality Regime Study — Phase 2: Frozen 5-Year Evaluation (2022 BLIND OOS + 2023–2026).

All 18 candidate rules + 3 pre-specified blends are frozen BEFORE touching 2022.
Runs exact 0 / 2 / 5 / 10 bp/side fees, lag=1m, lev=5, true 29-day warmup, exact 1m TP for burst gates,
and records exact forced trims, dead accounts, and daily return correlations vs tp_8p_1m & hyb_3way_mn.
"""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
sys.path.insert(0, str(BASE.parent / "swing-hyperion-ma-align-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-burst-nochase-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-final-suite-2026-12-18"))
import dir_scan as ds
import ma_align_oos as mo
import ma_align_scan as ms
import nc_oos as no
import new_ideas as ni
br = no.br; oos = no.oos; soi = no.soi; s = no.s; cs = no.cs
COINS = soi.COINS


def build_frozen(first, z, b, pz, pb):
    n = len(z) - 1; warm = len(pb)
    t1, wp_all, aux = ds.build_dir_rules(first, z, b, pz, pb)

    # Exact 1m-TP burst gates for the top 5 gate candidates
    z_all = np.concatenate((pz[:-1], z))
    t1, t1a, o1, h1, l1, c1, qv1 = ds.resample_ohlc(z_all, first, n, warm, 60, 672)
    r1_all = oos.calc_risks_exact(z_all, t1a)
    del z_all
    r1_l = r1_all[o1:, :, 0]; r1_s = r1_all[o1:, :, 1]
    room1 = np.sign(np.round(r1_l - r1_s, 10)).astype("i1")
    ret1 = np.vstack([np.zeros((1, 6)), c1[1:] / c1[:-1] - 1.0])
    v1 = np.maximum(pd.DataFrame(ret1).rolling(168, min_periods=24).std().to_numpy(), 0.001)
    va_avg = np.maximum(0.15, v1 * np.sqrt(8760.0)).mean(axis=1)
    kel1 = np.clip((0.65 / va_avg) ** 2.0, 0.10, 2.0)[o1:]
    kel_m_l = r1_l * 2.5 * kel1[:, None]; kel_m_s = r1_s * 2.5 * kel1[:, None]
    ret4 = np.vstack([np.zeros((4, 6)), c1[4:] / c1[:-4] - 1.0])
    z4 = ret4 / (v1 * 2.0)
    qm1 = pd.DataFrame(qv1).rolling(168, min_periods=24).median().to_numpy()
    qr4 = pd.DataFrame(qv1).rolling(4, min_periods=1).sum().to_numpy() / np.maximum(4.0 * qm1, 1e-6)
    burst_raw = np.where((np.abs(z4) > 2.0) & (qr4 > 2.0), np.sign(ret4), 0)[o1:].astype("i1")
    burst_rm = np.where(burst_raw == room1, burst_raw, 0).astype("i1")

    def bf1(trig, scale=None):
        wm = np.where(trig > 0, kel_m_l, kel_m_s)
        if scale is not None: wm = wm * scale
        return mo.hold_fixed_1m_tp(t1, trig, wm, 48, z, tp_pct=0.08, cap=2.5)

    keep = [
        # Failed Hyperion classics (honest 2022 check)
        "ht_1h24_hold", "mh_1h_hold", "mh_4h_kel",
        # Standalone Hyperion directionality & classic winners
        "ht_1h168_kel", "ht_1h168_hkel", "ht_4h42_kel", "ht_1d24_kel",
        "ht_1h168_opp", "ht_4h42_opp", "adx4_25_opp", "er168_015_opp",
        # New Market-Neutral directionality stars
        "dir_mn_1d14_72", "er_mn_168h_72",
    ]
    wp = {k: wp_all[k] for k in keep}

    # Exact 1m-TP burst gates & sanity check
    rg4_24 = aux["rg4_24"]; rg1_168 = aux["rg1_168"]; chop4_mkt = aux["chop4_mkt"]; br_4_cnt = aux["br_4_cnt"]
    wp["b4_sh_brd_1m"] = bf1(burst_rm, scale=np.where(br_4_cnt >= 4, 1.15, np.where(br_4_cnt == 0, 0.40, 0.80)))
    wp["b4_sh_chop_1m"] = bf1(burst_rm, scale=np.where(chop4_mkt < 45, 1.15, np.where(chop4_mkt > 58, 0.40, 0.80)))
    wp["b4_blk_ht4_1m"] = bf1(np.where(burst_rm != -rg4_24, burst_rm, 0).astype("i1"))
    wp["b4_and_ht168_1m"] = bf1(np.where(burst_rm == rg1_168, burst_rm, 0).astype("i1"))
    wp["b4_onlychop_1m"] = bf1(np.where(chop4_mkt > 55.0, burst_rm, 0).astype("i1"))

    # Benchmarks + prior winners + rib_mn_72h
    _, wp_nc, _ = no.build_frozen_nc(first, z, b, pz, pb)
    _, wp_ni = ni.build_new_ideas(first, z, b, pz, pb)
    p_tp8 = wp_nc["tp_8p_1m"]; p_b30 = wp_nc["tp8_b_05_30"]; p_kel = wp_nc["kelly_p20"]; p_mn = wp_ni["mn_mom_7d"]

    # Compute rib_mn_72h directly (5-MA pairwise ribbon rank, rebal 72h)
    e1_12, e1_48 = ms.ema(c1, 12), ms.ema(c1, 48)
    s1_7d, s1_16d, s1_28d = ms.sma(c1, 168), ms.sma(c1, 384), ms.sma(c1, 672)
    mas = [e1_12[o1:], e1_48[o1:], s1_7d[o1:], s1_16d[o1:], s1_28d[o1:]]
    rscore = np.zeros_like(c1[o1:], dtype="f8")
    for i_m in range(len(mas)):
        for j_m in range(i_m + 1, len(mas)):
            rscore += np.where(mas[i_m] > mas[j_m], 1.0, np.where(mas[i_m] < mas[j_m], -1.0, 0.0))
    rscore /= 10.0
    p_rib = ni.to_sparse(t1, ni.cs_top_bot(rscore, 1.5, 2, 72), n, cap=2.5)
    p_dir = wp["dir_mn_1d14_72"]

    wp["tp_8p_1m"] = p_tp8
    wp["kelly_p20"] = p_kel
    wp["mn_mom_7d"] = p_mn
    wp["rib_mn_72h"] = p_rib
    wp["hyb_3way_mn"] = mo.ublend([(*p_b30, 0.45), (*p_kel, 0.35), (*p_mn, 0.20)], n, 3.0)
    wp["hyb_4way_ribmn"] = mo.ublend([(*p_b30, 0.40), (*p_kel, 0.30), (*p_mn, 0.15), (*p_rib, 0.15)], n, 3.0)

    # 3 pre-specified new blends
    wp["mn_trio_eq"] = mo.ublend([(*p_mn, 1.0 / 3), (*p_rib, 1.0 / 3), (*p_dir, 1.0 / 3)], n, 2.5)
    wp["hyb_4way_dirmn"] = mo.ublend([(*p_b30, 0.40), (*p_kel, 0.30), (*p_mn, 0.15), (*p_dir, 0.15)], n, 3.0)
    wp["hyb_5way_trio"] = mo.ublend([(*p_b30, 0.40), (*p_kel, 0.30), (*p_mn, 0.10), (*p_rib, 0.10), (*p_dir, 0.10)], n, 3.0)
    return t1, wp


def main():
    t0 = time.time()
    _, _, _, slip = s.cases["base"]
    all_res = {}; meta = {}
    keys = None

    def iter_windows():
        f22, z22, b22, m22, pz22, pb22 = oos.load_archive_slice("2022-01-01", 365, 29)
        yield "2022", f22, z22, b22, m22, pz22, pb22
        del z22, b22, m22, pz22, pb22; gc.collect()
        for w, first, z in s.accounts():
            mark = s.prices(w, len(z) - 1); b = s.tape(w, z)
            pz, pb, _ = cs.prefix(w, first, z)
            yield w, first, z, b, mark, pz, pb
            del z, mark, b, pz, pb; gc.collect()

    for w, first, z, b, mark, pz, pb in iter_windows():
        t1, wp = build_frozen(first, z, b, pz, pb)
        if keys is None: keys = list(wp.keys())
        t_day = np.arange(0, len(z), 1440, dtype="i8")

        def run_one(k):
            ts, h = wp[k]
            out = {}
            for fbp in [0, 2, 5, 10]:
                eq, st = br.exec_fee(z, ts, h, mark, b, 25, fbp, lag=1, slip=slip)
                y23 = float((eq[365*1440]/eq[0]-1)*100) if w == "older" else np.nan
                y24 = float((eq[-1]/eq[365*1440]-1)*100) if w == "older" else np.nan
                out[fbp] = (float((eq[-1]/1000-1)*100), float(st["stressDD"]), st, eq[t_day], y23, y24)
            sg = np.sign(h)
            entries = int(((sg[1:] != 0) & (sg[1:] != sg[:-1])).sum()) + int((sg[0] != 0).sum())
            return k, out, entries

        with ThreadPoolExecutor(max_workers=6) as pool:
            for k, out, ent in pool.map(run_one, keys):
                all_res.setdefault(w, {})[k] = out
                meta.setdefault(k, []).append(ent)
        print(f"OOS {w} done ({len(keys)} rules x 4 fees, {time.time()-t0:.1f}s)", flush=True)

    def dret(k):
        return np.concatenate([all_res[w][k][5][3][1:] / all_res[w][k][5][3][:-1] - 1.0 for w in ("2022", "older", "middle", "recent")])
    rt = dret("tp_8p_1m"); rh = dret("hyb_3way_mn")

    rows = []
    for k in keys:
        def cagr5(fbp):
            p = 1.0
            for w in ("2022", "older", "middle", "recent"):
                p *= max(1e-6, 1.0 + all_res[w][k][fbp][0] / 100.0)
            return (p ** (365.0 / 1760.0) - 1.0) * 100.0
        d5 = {w: all_res[w][k][5] for w in ("2022", "older", "middle", "recent")}
        c0, c2, c5, c10 = cagr5(0), cagr5(2), cagr5(5), cagr5(10)
        wdd = min(d5[w][1] for w in d5)
        tot_to = sum(d5[w][2]["turnover"] for w in d5)
        tot_pf = sum(d5[w][2]["pnl"] + d5[w][2]["funding"] for w in d5)
        gm = max(d5[w][2]["grossMax"] for w in d5)
        frc = sum(int(d5[w][2].get("forced", 0)) for w in d5)
        dead = sum(1 for w in d5 if int(d5[w][2].get("dead", -1)) >= 0)
        tr_yr = sum(meta[k]) / (1760.0 / 365.0)
        dr = dret(k)
        ct = float(np.corrcoef(dr, rt)[0, 1]) if dr.std() > 1e-12 else 0.0
        ch = float(np.corrcoef(dr, rh)[0, 1]) if dr.std() > 1e-12 else 0.0
        yrs = [d5["2022"][0], d5["older"][4], d5["older"][5], d5["middle"][0], d5["recent"][0]]
        rows.append(dict(
            rule=k, tr_yr=int(round(tr_yr)), gmax=round(gm, 2),
            c0=round(c0, 1), c2=round(c2, 1), c5=round(c5, 1), c10=round(c10, 1),
            y22=round(yrs[0], 1), dd22=round(d5["2022"][1], 1),
            y23=round(yrs[1], 1), y24=round(yrs[2], 1), y25=round(yrs[3], 1), y26=round(yrs[4], 1),
            pos5=f"{sum(y > 0 for y in yrs)}/5", wdd=round(wdd, 1),
            cal=round(c5 / max(0.1, abs(wdd)), 2),
            be_bp=round(tot_pf / max(1e-12, tot_to) * 1e4, 1),
            c_tp8=round(ct, 2), c_h3=round(ch, 2), frc=frc, dead=dead,
        ))
    df = pd.DataFrame(rows).sort_values("cal", ascending=False)
    df.to_csv(BASE / "oos_5yr_summary.csv", index=False)
    print(f"\n=== DIRECTIONALITY REGIME FROZEN 5-YR OOS ({len(df)} rules, 2022 BLIND + 2023-2026) ===")
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
