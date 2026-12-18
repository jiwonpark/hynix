"""Hyperion MA-Alignment Research — Phase 2: Frozen 5-Year Evaluation (2022 BLIND OOS + 2023–2026).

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
sys.path.insert(0, str(BASE.parent / "swing-burst-nochase-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-final-suite-2026-12-18"))
import ma_align_scan as ms
import nc_oos as no
import new_ideas as ni
br = no.br; oos = no.oos; soi = no.soi; s = no.s; cs = no.cs
COINS = soi.COINS


def hold_fixed_1m_tp(ts, trig, wmag, hold_bars, z, tp_pct=0.08, cap=2.5):
    """Exact 1-minute TP check inside each hourly hold (matches tp_8p_1m exactly)."""
    M = len(ts); n = len(z) - 1
    events = {}
    def add_ev(m, j, w):
        if m >= n - 1: return
        d = events.get(m)
        if d is None: events[m] = {j: w}
        else: d[j] = w
    cl = z[:, :, 3]
    for j in range(6):
        i = 0
        while i < M - 1:
            d = int(trig[i, j])
            if d == 0: i += 1; continue
            w0 = float(wmag[i, j])
            if w0 <= 0: i += 1; continue
            m0 = int(ts[i]); ep = float(cl[m0, j])
            end_i = min(M - 1, i + hold_bars)
            m_end = int(ts[end_i])
            add_ev(m0, j, d * w0)
            # Scan 1-minute closes for TP hit
            seg = cl[m0 + 1 : m_end + 1, j]
            if d == 1:
                hits = np.where(seg >= ep * (1.0 + tp_pct))[0]
            else:
                hits = np.where(seg <= ep * (1.0 - tp_pct))[0]
            if len(hits) > 0:
                m_exit = m0 + 1 + int(hits[0])
                add_ev(m_exit, j, 0.0)
                # Next eligible hourly bar >= m_exit
                i = max(i + 1, int(ts.searchsorted(m_exit, "left")))
            else:
                add_ev(m_end, j, 0.0)
                i = max(i + 1, end_i)
    if not events:
        return ts[:1].copy(), np.zeros((1, 6), dtype="f8")
    t_out = np.array(sorted(events.keys()), dtype="i8")
    h = np.zeros((len(t_out), 6), dtype="f8"); cur = np.zeros(6, dtype="f8")
    for idx, m in enumerate(t_out):
        for j, w in events[int(m)].items(): cur[j] = w
        h[idx] = cur
    return t_out, np.ascontiguousarray(soi.cap_gross(h, cap))


def ublend(pairs, n, cap=3.0):
    tu = np.unique(np.concatenate([p[0] for p in pairs])); tu = tu[tu < n - 2]
    hu = np.zeros((len(tu), 6), dtype="f8")
    for ts_, h_, wt in pairs:
        ix = ts_.searchsorted(tu, "right") - 1
        hu += wt * np.where((ix >= 0)[:, None], h_[np.maximum(ix, 0)], 0.0)
    return np.ascontiguousarray(tu, dtype="i8"), np.ascontiguousarray(soi.cap_gross(hu, cap), dtype="f8")


def build_frozen(first, z, b, pz, pb):
    n = len(z) - 1; warm = len(pb)
    t1, wp_all = ms.build_ma_align_rules(first, z, b, pz, pb)

    # Extra exact 1m-TP burst gates + natural EMA/72h twins
    z_all = np.concatenate((pz[:-1], z))
    t1, t1a, o1, c1 = ms.resample_close(z_all, first, n, warm, 60, 672)
    t4, t4a, o4, c4 = ms.resample_close(z_all, first, n, warm, 240, 168)
    r1_all = oos.calc_risks_exact(z_all, t1a)
    st1 = int(t1a[0]) - 59
    zb1 = z_all[st1:st1 + len(t1a) * 60].reshape(len(t1a), 60, 6, 6)
    qv1 = zb1[:, :, :, 5].sum(axis=1)
    del z_all, zb1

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

    e1_7, e1_12, e1_24, e1_48, e1_60 = ms.ema(c1, 7), ms.ema(c1, 12), ms.ema(c1, 24), ms.ema(c1, 48), ms.ema(c1, 60)
    s1_7d, s1_16d, s1_28d = ms.sma(c1, 168), ms.sma(c1, 384), ms.sma(c1, 672)
    e4_7, e4_24, e4_60 = ms.ema(c4, 7), ms.ema(c4, 24), ms.ema(c4, 60)
    st1_ew = ms.stack_dir(c1, e1_7, e1_24, e1_60)[o1:]
    st4e_on_1 = ms.causal_map(t4a, ms.stack_dir(c4, e4_7, e4_24, e4_60), t1, warm)
    d_1_4e = np.where((st1_ew != 0) & (st1_ew == st4e_on_1), st1_ew, 0).astype("i1")
    rib3 = ms.stack_dir(c1, e1_12, e1_48, s1_7d, require_price=False)[o1:]

    # 5-MA pairwise ribbon score
    mas = [e1_12[o1:], e1_48[o1:], s1_7d[o1:], s1_16d[o1:], s1_28d[o1:]]
    rscore = np.zeros_like(c1[o1:], dtype="f8")
    for i_m in range(len(mas)):
        for j_m in range(i_m + 1, len(mas)):
            rscore += np.where(mas[i_m] > mas[j_m], 1.0, np.where(mas[i_m] < mas[j_m], -1.0, 0.0))
    rscore /= 10.0

    keep = [
        # Exact Hyperion classics (honest baseline audit)
        "mtf_5m1h1d_tab12", "ms_5m1h_hold", "dip_5m1h_opp", "dip_1h_x724", "slope_1h_60",
        # Pure zero-ML MA-alignment winners (inv-vol sizing)
        "ms_1h4h_ema_opp", "ms_1h4h_opp", "ms_1h1d_opp", "ms_4h1d_opp", "rib4_hold",
        # Kelly-sized MA-alignment winners (0 ML)
        "ms_1h4h_kel", "mtf_1h4h1d_kel", "rib4_kel",
        # Market-neutral ribbon
        "rib_mn_24h",
    ]
    wp = {k: wp_all[k] for k in keep}
    # Natural twins + exact 1m-TP burst gates
    wp["ms_1h4h_ema_kel"] = ni.to_sparse(t1, ms.size_kelly_locked(ms.state_opp(d_1_4e), r1_l, r1_s, kel1, mult=1.2), n, cap=2.5)
    wp["rib_mn_72h"] = ni.to_sparse(t1, ni.cs_top_bot(rscore, 1.5, 2, 72), n, cap=2.5)
    wp["b4_gate_rib3_1m"] = hold_fixed_1m_tp(t1, np.where(burst_raw == rib3, burst_raw, 0).astype("i1"),
                                             np.where(burst_raw > 0, kel_m_l, kel_m_s), 48, z, tp_pct=0.08)
    wp["b4_rm_rib3_1m"] = hold_fixed_1m_tp(t1, np.where((burst_raw == room1) & (burst_raw == rib3), burst_raw, 0).astype("i1"),
                                           np.where(burst_raw > 0, kel_m_l, kel_m_s), 48, z, tp_pct=0.08)

    # Benchmarks & 3 pre-specified blends
    _, wp_nc, _ = no.build_frozen_nc(first, z, b, pz, pb)
    _, wp_ni = ni.build_new_ideas(first, z, b, pz, pb)
    p_tp8 = wp_nc["tp_8p_1m"]; p_b30 = wp_nc["tp8_b_05_30"]; p_kel = wp_nc["kelly_p20"]; p_mn = wp_ni["mn_mom_7d"]
    wp["tp_8p_1m"] = p_tp8
    wp["kelly_p20"] = p_kel
    wp["mn_mom_7d"] = p_mn
    wp["hyb_3way_mn"] = ublend([(*p_b30, 0.45), (*p_kel, 0.35), (*p_mn, 0.20)], n, 3.0)
    wp["hyb_4way_ms"] = ublend([(*p_b30, 0.40), (*p_kel, 0.30), (*p_mn, 0.15), (*wp["ms_1h4h_ema_kel"], 0.15)], n, 3.0)
    wp["hyb_4way_ribmn"] = ublend([(*p_b30, 0.40), (*p_kel, 0.30), (*p_mn, 0.15), (*wp["rib_mn_72h"], 0.15)], n, 3.0)
    wp["hyb_tp8_ms_50"] = ublend([(*p_tp8, 0.50), (*wp["ms_1h4h_ema_kel"], 0.50)], n, 3.0)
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

    def dret(k, fbp=5):
        return np.concatenate([all_res[w][k][fbp][3][1:] / all_res[w][k][fbp][3][:-1] - 1.0 for w in ("2022", "older", "middle", "recent")])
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
        npos = sum(1 for y in yrs if y > 0)
        rows.append(dict(
            rule=k, tr_yr=int(round(tr_yr)), gmax=round(gm, 2),
            c0=round(c0, 1), c2=round(c2, 1), c5=round(c5, 1), c10=round(c10, 1),
            y22=round(yrs[0], 1), dd22=round(d5["2022"][1], 1),
            y23=round(yrs[1], 1), y24=round(yrs[2], 1), y25=round(yrs[3], 1), y26=round(yrs[4], 1),
            pos5=f"{npos}/5", wdd=round(wdd, 1), cal=round(c5 / max(0.1, abs(wdd)), 2),
            be_bp=round(tot_pf / max(1e-12, tot_to) * 1e4, 1),
            c_tp8=round(ct, 2), c_h3=round(ch, 2), frc=frc, dead=dead,
        ))
    df = pd.DataFrame(rows).sort_values("cal", ascending=False)
    df.to_csv(BASE / "oos_5yr_summary.csv", index=False)
    print(f"\n=== HYPERION MA-ALIGNMENT FROZEN 5-YR OOS ({len(df)} rules, 2022 BLIND + 2023-2026) ===")
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
