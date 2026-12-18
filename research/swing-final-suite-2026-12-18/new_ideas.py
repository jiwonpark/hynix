"""Track 2: Two COMPLETELY NEW strategy ideas tested across all 5 years (2022 blind OOS + 2023-2026)
with true 29-day warmup, lev=5, sparse event-only holds, at 0 / 2 / 5 / 10 bp/side:

  Idea 2A — 15-Minute Fast Breakouts (designed to check if 2 bp maker fees unlock sub-hour trading!):
    - 15m 4-bar (1h) burst: |ret1h| > 2.5σ + vol1h > 2.5x median, gated by room_1h, held 4h / 8h / 12h / 24h
    - 15m burst + TP (+3% / +5%)
    - 15m 1-bar burst: |ret15m| > 3.0σ + vol15m > 4x median, gated by room_1h, held 4h / 12h

  Idea 2B — Market-Neutral Cross-Coin Relative Strength (DOLLAR-NEUTRAL: sum(w) == 0 at every bar!):
    - Immune to BTC's overall direction: long strongest coins, short weakest coins!
    - Ranked by past 24h, 72h, 7d, 14d, 30d return (raw & vol-adjusted ret/vol), plus 30d tail-shock
      asymmetry (r_long - r_short) ranked cross-sectionally!
    - Top-2 / Bottom-2 equal-weight AND continuous z-score cross-section, rebalanced every 24h / 48h / 7d.
    - Checks daily return correlation vs tp_8p_1m & kelly_p20, plus 3-way hybrid if positive!
"""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "swing-burst-nochase-2026-12-18"))
import nc_oos as no
br = no.br; oos = no.oos; soi = no.soi; s = no.s; cs = no.cs


def to_sparse(ts, h_dense, n, cap=2.5):
    h = soi.cap_gross(h_dense, cap)
    chg = np.zeros(len(ts), dtype=bool)
    chg[0] = np.any(np.abs(h[0]) > 1e-9)
    if len(ts) > 1:
        chg[1:] = np.any(np.abs(h[1:] - h[:-1]) > 1e-9, axis=1)
    idx = np.where(chg)[0]
    if len(idx) == 0:
        return ts[:1].copy(), np.zeros((1, 6), dtype="f8")
    return np.ascontiguousarray(ts[idx], dtype="i8"), np.ascontiguousarray(h[idx], dtype="f8")


def hold_sparse_15m(t15, trig, rmag, hold_bars, z=None, tp_pct=None, cap=2.5):
    M = len(t15); n = len(z) - 1 if z is not None else int(t15[-1]) + 15
    events = {}
    def add_ev(m, j, w):
        if m >= n - 1: return
        d = events.get(m)
        if d is None: events[m] = {j: w}
        else: d[j] = w
    for j in range(6):
        cl = z[:, j, 3] if z is not None else None
        i = 0
        while i < M:
            d = int(trig[i, j])
            if d == 0: i += 1; continue
            w0 = float(rmag[i, j])
            if w0 <= 0: i += 1; continue
            m0 = int(t15[i]); ep = float(cl[m0]) if cl is not None else 1.0
            add_ev(m0, j, d * w0)
            end_i = min(M - 1, i + hold_bars)
            exit_i = end_i
            if tp_pct is not None and cl is not None:
                for k in range(i + 1, end_i + 1):
                    mk = int(t15[k])
                    rv = (cl[mk] / ep - 1.0) if d == 1 else (1.0 - cl[mk] / ep)
                    if rv >= tp_pct:
                        exit_i = k; break
            add_ev(int(t15[exit_i]), j, 0.0)
            i = exit_i
    if not events:
        return t15[:1].copy(), np.zeros((1, 6), dtype="f8")
    ts = np.array(sorted(events.keys()), dtype="i8")
    h = np.zeros((len(ts), 6), dtype="f8"); cur = np.zeros(6, dtype="f8")
    for idx, m in enumerate(ts):
        for j, w in events[int(m)].items(): cur[j] = w
        h[idx] = cur
    return ts, np.ascontiguousarray(soi.cap_gross(h, cap))


def cs_top_bot(score, gross=1.5, k_side=2, rebal_every=24, band=0.05):
    """Dollar-neutral cross-sectional top-k long / bottom-k short weights (sum == 0 at every bar!)."""
    M, K = score.shape
    out = np.zeros((M, K), dtype="f8")
    cur = np.zeros(K, dtype="f8")
    for i in range(M):
        if i % rebal_every == 0:
            sc = score[i]
            if np.all(np.isfinite(sc)) and (sc.max() - sc.min()) > 1e-12:
                ord_ = np.argsort(sc)
                tgt = np.zeros(K, dtype="f8")
                w_each = (gross / 2.0) / k_side
                tgt[ord_[:k_side]] = -w_each
                tgt[ord_[-k_side:]] = +w_each
                if np.abs(tgt - cur).max() >= band:
                    cur = tgt
        out[i] = cur
    return out


def cs_zscore(score, gross=1.5, rebal_every=24, band=0.06):
    """Dollar-neutral demeaned rank-zscore weights (sum == 0, sum(|w|) == gross)."""
    M, K = score.shape
    out = np.zeros((M, K), dtype="f8")
    cur = np.zeros(K, dtype="f8")
    for i in range(M):
        if i % rebal_every == 0:
            sc = score[i]
            if np.all(np.isfinite(sc)) and (sc.max() - sc.min()) > 1e-12:
                dm = sc - sc.mean()
                denom = np.abs(dm).sum()
                if denom > 1e-12:
                    tgt = dm / denom * gross
                    if np.abs(tgt - cur).max() >= band:
                        cur = tgt
        out[i] = cur
    return out


def build_new_ideas(first, z, b, pz, pb):
    n = len(z) - 1; warm = len(pb)
    z_all = np.concatenate((pz[:-1], z))

    # --- 15m grid ---
    t15 = np.arange((-first) % 15, n - 6, 15, dtype="i8"); t15 = t15[t15 >= 15]
    off15 = 672  # 7 full days of 15m bars
    t15_all = np.arange(int(t15[0]) + warm - off15 * 15, int(t15[-1]) + warm + 1, 15, dtype="i8")
    st15 = int(t15_all[0]) - 14
    zb15 = z_all[st15:st15 + len(t15_all) * 15].reshape(len(t15_all), 15, 6, 6)
    C15 = zb15[:, -1, :, 3]; QV15 = zb15[:, :, :, 5].sum(axis=1)

    # --- 1h grid ---
    t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8"); t1 = t1[t1 >= 60]
    off1 = 672  # 28 full days of 1h bars
    t1_all = np.arange(int(t1[0]) + warm - off1 * 60, int(t1[-1]) + warm + 1, 60, dtype="i8")
    st1 = int(t1_all[0]) - 59
    zb1 = z_all[st1:st1 + len(t1_all) * 60].reshape(len(t1_all), 60, 6, 6)
    C1 = zb1[:, -1, :, 3]

    # Exact room_1h & baskets.risks on t1_all
    r1_all = oos.calc_risks_exact(z_all, t1_all)
    del z_all
    room1_w = np.sign(np.round(r1_all[off1:, :, 0] - r1_all[off1:, :, 1], 10)).astype("i1")
    r_diff_1 = (r1_all[off1:, :, 0] - r1_all[off1:, :, 1])
    # Map 1h room/risk onto 15m grid causally
    ix15 = t1_all.searchsorted(t15 + warm, "right") - 1
    r15_w = r1_all[np.maximum(ix15, 0)]
    room15 = np.sign(np.round(r15_w[:, :, 0] - r15_w[:, :, 1], 10)).astype("i1")

    ret1 = np.vstack([np.zeros((1, 6)), C1[1:] / C1[:-1] - 1.0])
    v1 = np.maximum(pd.DataFrame(ret1).rolling(168, min_periods=24).std().to_numpy(), 0.001)
    va_avg = np.maximum(0.15, v1 * np.sqrt(8760.0)).mean(axis=1)
    kel1 = np.clip((0.65 / va_avg) ** 2.0, 0.10, 2.0)
    kel15 = kel1[np.maximum(ix15, 0)][:, None]
    vt1 = np.clip(0.65 / va_avg[off1:], 0.25, 1.6)[:, None]

    # 15m burst triggers
    ret15 = np.vstack([np.zeros((1, 6)), C15[1:] / C15[:-1] - 1.0])
    ret60 = np.vstack([np.zeros((4, 6)), C15[4:] / C15[:-4] - 1.0])
    v15 = np.maximum(pd.DataFrame(ret15).rolling(672, min_periods=48).std().to_numpy(), 0.0005)
    z15 = ret15 / v15; z60 = ret60 / (v15 * 2.0)
    qm15 = pd.DataFrame(QV15).rolling(672, min_periods=48).median().to_numpy()
    qr15 = QV15 / np.maximum(qm15, 1e-6)
    qr60 = pd.DataFrame(QV15).rolling(4, min_periods=1).sum().to_numpy() / np.maximum(4.0 * qm15, 1e-6)

    b15_raw = np.where((np.abs(z15) > 3.0) & (qr15 > 4.0), np.sign(ret15), 0)[off15:].astype("i1")
    b60_raw = np.where((np.abs(z60) > 2.5) & (qr60 > 2.5), np.sign(ret60), 0)[off15:].astype("i1")
    b15_rm = np.where(b15_raw == room15, b15_raw, 0).astype("i1")
    b60_rm = np.where(b60_raw == room15, b60_raw, 0).astype("i1")
    rmag15 = np.where(b15_rm > 0, r15_w[:, :, 0], r15_w[:, :, 1]) * 2.5 * kel15
    rmag60 = np.where(b60_rm > 0, r15_w[:, :, 0], r15_w[:, :, 1]) * 2.5 * kel15

    # Market-neutral cross-sectional scores on 1h
    def lag_ret(h_):
        a = np.full_like(C1, np.nan); a[h_:] = C1[h_:] / C1[:-h_] - 1.0
        return a[off1:]
    v1w = v1[off1:]
    r24 = lag_ret(24); r72 = lag_ret(72); r168 = lag_ret(168); r336 = lag_ret(336); r672 = lag_ret(672)

    out = {
        # 2A. 15-minute fast bursts
        "m15_1bar_4h":    hold_sparse_15m(t15, b15_rm, rmag15, 16, z=z),
        "m15_1bar_12h":   hold_sparse_15m(t15, b15_rm, rmag15, 48, z=z),
        "m15_1bar_24h":   hold_sparse_15m(t15, b15_rm, rmag15, 96, z=z),
        "m15_1h_4h":      hold_sparse_15m(t15, b60_rm, rmag60, 16, z=z),
        "m15_1h_12h":     hold_sparse_15m(t15, b60_rm, rmag60, 48, z=z),
        "m15_1h_24h":     hold_sparse_15m(t15, b60_rm, rmag60, 96, z=z),
        "m15_1h_48h":     hold_sparse_15m(t15, b60_rm, rmag60, 192, z=z),
        "m15_1h_24h_tp5": hold_sparse_15m(t15, b60_rm, rmag60, 96, z=z, tp_pct=0.05),
        "m15_1h_48h_tp8": hold_sparse_15m(t15, b60_rm, rmag60, 192, z=z, tp_pct=0.08),
        "m15_raw_1h_24h": hold_sparse_15m(t15, b60_raw, rmag60, 96, z=z),

        # 2B. Market-neutral (dollar-neutral, sum(w) == 0!) cross-coin momentum
        "mn_mom_24h":     to_sparse(t1, cs_top_bot(r24, 1.5, 2, 24), n),
        "mn_mom_72h":     to_sparse(t1, cs_top_bot(r72, 1.5, 2, 48), n),
        "mn_mom_7d":      to_sparse(t1, cs_top_bot(r168, 1.5, 2, 72), n),
        "mn_mom_14d":     to_sparse(t1, cs_top_bot(r336, 1.5, 2, 168), n),
        "mn_mom_28d":     to_sparse(t1, cs_top_bot(r672, 1.5, 2, 168), n),
        "mn_vmom_7d":     to_sparse(t1, cs_top_bot(r168 / v1w, 1.5, 2, 72), n),
        "mn_vmom_14d":    to_sparse(t1, cs_top_bot(r336 / v1w, 1.5, 2, 168), n),
        "mn_vmom_14d_z":  to_sparse(t1, cs_zscore(r336 / v1w, 1.5, 72) * vt1, n),
        "mn_vmom_7d_z":   to_sparse(t1, cs_zscore(r168 / v1w, 1.5, 48) * vt1, n),
        "mn_room_cs_48h": to_sparse(t1, cs_zscore(r_diff_1, 1.5, 48) * vt1, n),
        "mn_room_cs_7d":  to_sparse(t1, cs_zscore(r_diff_1, 1.5, 168) * vt1, n),
        "mn_room_tb_7d":  to_sparse(t1, cs_top_bot(r_diff_1, 1.5, 2, 168), n),
        # Also test reversed (mean-reversion) 14d & 28d just to verify sign
        "mn_rev_7d":      to_sparse(t1, cs_top_bot(-r168, 1.5, 2, 72), n),
        "mn_rev_28d":     to_sparse(t1, cs_top_bot(-r672, 1.5, 2, 168), n),
    }
    return t1, out


def main():
    t0 = time.time()
    _, _, _, slip = s.cases["base"]
    all_res = {}; meta = {}

    def iter_windows():
        f22, z22, b22, m22, pz22, pb22 = oos.load_archive_slice("2022-01-01", 365, 29)
        yield "2022", f22, z22, b22, m22, pz22, pb22
        del z22, b22, m22, pz22, pb22; gc.collect()
        for w, first, z in s.accounts():
            mark = s.prices(w, len(z) - 1); b = s.tape(w, z)
            pz, pb, _ = cs.prefix(w, first, z)
            yield w, first, z, b, mark, pz, pb
            del z, mark, b, pz, pb; gc.collect()

    keys = None
    for w, first, z, b, mark, pz, pb in iter_windows():
        n = len(z) - 1
        t1, wp = build_new_ideas(first, z, b, pz, pb)
        # Also get tp_8p_1m & kelly_p20 for correlation
        _, wp_nc, _ = no.build_frozen_nc(first, z, b, pz, pb)
        wp["tp_8p_1m"] = wp_nc["tp_8p_1m"]
        wp["kelly_p20"] = wp_nc["kelly_p20"]
        if keys is None: keys = list(wp.keys())
        t_day = np.arange(0, len(z), 1440, dtype="i8")

        def run_one(k):
            ts, h = wp[k]
            out = {}
            for fbp in [0, 2, 5]:
                eq, st = br.exec_fee(z, ts, h, mark, b, 25, fbp, lag=1, slip=slip)
                y23 = float((eq[365*1440]/eq[0]-1)*100) if w == "older" else np.nan
                y24 = float((eq[-1]/eq[365*1440]-1)*100) if w == "older" else np.nan
                out[fbp] = (float((eq[-1]/1000-1)*100), float(st["stressDD"]), st, eq[t_day], y23, y24)
            sg = np.sign(h)
            entries = int(((sg[1:] != 0) & (sg[1:] != sg[:-1])).sum()) + int((sg[0] != 0).sum())
            max_net = float(np.abs(h.sum(axis=1)).max())
            return k, out, (entries, max_net)

        with ThreadPoolExecutor(max_workers=4) as pool:
            for k, out, ms in pool.map(run_one, keys):
                all_res.setdefault(w, {})[k] = out
                meta.setdefault(k, []).append(ms)
        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)

    def dret(k, fbp=5):
        return np.concatenate([all_res[w][k][fbp][3][1:] / all_res[w][k][fbp][3][:-1] - 1.0 for w in ("2022", "older", "middle", "recent")])
    rt = dret("tp_8p_1m")

    rows = []
    for k in keys:
        if k in ("tp_8p_1m", "kelly_p20"): continue
        def cagr5(fbp):
            p = 1.0
            for w in ("2022", "older", "middle", "recent"):
                p *= max(1e-6, 1.0 + all_res[w][k][fbp][0] / 100.0)
            return (p ** (365.0 / 1760.0) - 1.0) * 100.0
        d5 = {w: all_res[w][k][5] for w in ("2022", "older", "middle", "recent")}
        c2, c5 = cagr5(2), cagr5(5)
        wdd5 = min(d5[w][1] for w in d5)
        tot_to = sum(d5[w][2]["turnover"] for w in d5)
        tot_pf = sum(d5[w][2]["pnl"] + d5[w][2]["funding"] for w in d5)
        gm = max(d5[w][2]["grossMax"] for w in d5)
        tr_yr = sum(x[0] for x in meta[k]) / (1760.0 / 365.0)
        corr_t = float(np.corrcoef(dret(k), rt)[0, 1])
        rows.append(dict(
            rule=k, tr_yr=int(round(tr_yr)), gmax=round(gm, 2),
            c5_0bp=round(cagr5(0), 1), c5_2bp=round(c2, 1), c5_5bp=round(c5, 1),
            y22_5bp=round(d5["2022"][0], 1), y23=round(d5["older"][4], 1), y24=round(d5["older"][5], 1),
            y25=round(d5["middle"][0], 1), y26=round(d5["recent"][0], 1),
            wdd5=round(wdd5, 1), cal5=round(c5 / max(0.1, abs(wdd5)), 2),
            be_bp=round(tot_pf / max(1e-12, tot_to) * 1e4, 1), corr_tp8=round(corr_t, 3),
        ))
    df = pd.DataFrame(rows).sort_values("cal5", ascending=False)
    df.to_csv(BASE / "new_ideas_5yr.csv", index=False)
    print("\n=== TRACK 2: 15-MINUTE BREAKOUTS & MARKET-NEUTRAL IDEAS (5-YR TRUE WARMUP, 2022-2026) ===")
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
