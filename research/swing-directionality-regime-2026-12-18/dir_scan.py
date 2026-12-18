"""Hyperion Directionality Regime Study — Phase 1: Dev Scan (2023–2026 ONLY, blind 2022 untouched!).

Implements Hyperion's exact directionality regimes from `backend/lighter_strategy.py` plus classic
directionality / chop detectors, tested standalone, market-neutral, and as gates/switches on our
existing +8% burst sniper (`tp_8p_1m`) and `hyb_3way_mn` / `hyb_4way_ribmn`:

  A. Hyperion `classify_trend_series` (`UPTREND / DOWNTREND / SIDEWAYS`):
     `score = 0.45*tanh(2*slope/rstd) + 0.35*tanh((ma7-maW)/pstd) + 0.20*((P[-1]-P[0])/travel)`
     Hysteresis: enter ±0.20, exit ±0.05, 2-bar confirm.
     Tested on 15m (W=24), 1h (W=24, 48, 72, 168), 4h (W=24, 42), 1d (W=14, 24).
  B. Hyperion `macd_histogram_acceleration_regime_series` (`BULL / BEAR / NEUTRAL`, 2-bar confirm):
     `hist < 0 & slope > 0 -> BULL`, `hist > 0 & slope < 0 -> BEAR`, else NEUTRAL (1h, 4h, 1d).
  C. Classic Directionality / Chop Filters:
     - ADX(14) & +DI/-DI (1h, 4h, 1d)
     - Kaufman Efficiency Ratio (ER 24h, 72h, 168h)
     - Choppiness Index (CHOP 14 on 4h / 1d)
     - Cross-coin breadth (how many of 6 coins agree on Hyperion UPTREND/DOWNTREND!)
  D. Market-Neutral Cross-Coin Directionality (`sum(w) == 0`):
     - Buy top-2 highest Hyperion `_trend_score` coins, short bottom-2 (rebal 24h / 72h).
     - Same using signed ER / ADX-signed / 5-MA ribbon + trend score combo.
  E. Directionality Gating & Regime-Switching on `tp_8p_1m` & `ms_1h4h_ema_kel`:
     - Exact Hyperion `_macro_trend_aligned`: block shorts in UPTREND, longs in DOWNTREND (allow SIDEWAYS).
     - Strict gate: only enter when UPTREND (long) or DOWNTREND (short).
     - Size-shrink when SIDEWAYS / choppy (0.33× or 0.50× in chop, 1.0× in trend).
     - Regime switch: trade burst in trend, shift to market-neutral in SIDEWAYS/chop.
"""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "swing-hyperion-ma-align-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-burst-nochase-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-final-suite-2026-12-18"))
import ma_align_scan as ms
import nc_oos as no
import new_ideas as ni
br = no.br; oos = no.oos; soi = no.soi; s = no.s; cs = no.cs
COINS = soi.COINS


def hyperion_trend_score(c, W=24):
    """Exact vectorized `backend/lighter_strategy.py::_trend_score` over rolling window `W`."""
    M, K = c.shape
    out = np.full((M, K), np.nan, dtype="f8")
    if M < W:
        return out
    logs = np.log(np.maximum(c, 1e-12))
    # Rolling log-return std over W-1 diffs (ddof=0 matches lighter_strategy.py)
    lret = np.diff(logs, axis=0)
    rstd = pd.DataFrame(lret).rolling(W - 1, min_periods=W - 1).std(ddof=0).to_numpy()
    rstd_full = np.vstack([np.full((1, K), np.nan), rstd])
    # Rolling OLS slope on logs via reversed convolution kernel
    x = np.arange(W, dtype="f8") - (W - 1) / 2.0
    denom = float((x * x).sum())
    kern = (x[::-1]) / denom
    slope = np.full((M, K), np.nan, dtype="f8")
    for j in range(K):
        slope[W - 1 :, j] = np.convolve(logs[:, j], kern, mode="valid")
    slope_score = np.tanh(2.0 * slope / np.maximum(rstd_full, 1e-9))

    # MA separation
    df = pd.DataFrame(c)
    ma7 = df.rolling(min(7, W), min_periods=min(7, W)).mean().to_numpy()
    maW = df.rolling(W, min_periods=W).mean().to_numpy()
    pstd = df.rolling(W, min_periods=W).std(ddof=0).to_numpy()
    ma_score = np.tanh((ma7 - maW) / np.maximum(pstd, 1e-9))

    # Signed efficiency ratio
    adiff = np.abs(np.diff(c, axis=0))
    travel = pd.DataFrame(adiff).rolling(W - 1, min_periods=W - 1).sum().to_numpy()
    travel_full = np.vstack([np.full((1, K), np.nan), travel])
    net = np.full((M, K), np.nan, dtype="f8")
    net[W - 1 :] = c[W - 1 :] - c[: M - W + 1]
    eff = np.where(travel_full > 1e-12, net / np.maximum(travel_full, 1e-12), 0.0)

    out = np.clip(0.45 * slope_score + 0.35 * ma_score + 0.20 * eff, -1.0, 1.0)
    out[: W - 1] = np.nan
    return out


def hysteresis_regime(score, enter=0.20, exit_=0.05, confirm=2):
    """Exact Hyperion `classify_trend_series` state machine: +1 UP, -1 DOWN, 0 SIDEWAYS."""
    M, K = score.shape
    out = np.zeros((M, K), dtype="i1")
    for j in range(K):
        sc = score[:, j]
        state = 0; pending = 0; pcnt = 0
        for i in range(M):
            v = sc[i]
            if not np.isfinite(v):
                continue
            if state == 1:
                tgt = -1 if v <= -enter else (0 if v < exit_ else 1)
            elif state == -1:
                tgt = 1 if v >= enter else (0 if v > -exit_ else -1)
            else:
                tgt = 1 if v >= enter else (-1 if v <= -enter else 0)
            if tgt == state:
                pending = state; pcnt = 0
            else:
                if tgt == pending:
                    pcnt += 1
                else:
                    pending = tgt; pcnt = 1
                if pcnt >= confirm:
                    state = tgt; pending = tgt; pcnt = 0
            out[i, j] = state
    return out


def macd_hist_accel_regime(c, fast=12, slow=26, sig=9, confirm=2):
    """Exact Hyperion `macd_histogram_acceleration_regime_series`: +1 BULL, -1 BEAR, 0 NEUTRAL."""
    df = pd.DataFrame(c)
    ef = df.ewm(span=fast, adjust=False, min_periods=fast).mean()
    es = df.ewm(span=slow, adjust=False, min_periods=slow).mean()
    macd = ef - es
    sl = macd.ewm(span=sig, adjust=False, min_periods=sig).mean()
    hist = (macd - sl).to_numpy()
    M, K = hist.shape
    out = np.zeros((M, K), dtype="i1")
    for j in range(K):
        hj = hist[:, j]
        reg = 0; pend = 0; pcnt = 0
        for i in range(1, M):
            h0, h1 = hj[i], hj[i - 1]
            if not (np.isfinite(h0) and np.isfinite(h1)):
                continue
            d = h0 - h1
            des = 1 if (h0 < 0 and d > 0) else (-1 if (h0 > 0 and d < 0) else 0)
            if des == reg:
                pend = reg; pcnt = 0
            else:
                if des == pend: pcnt += 1
                else: pend = des; pcnt = 1
                if pcnt >= confirm:
                    reg = des; pcnt = 0
            out[i, j] = reg if des == reg else 0
    return out


def resample_ohlc(z_all, first, n, warm, step_m, warm_bars):
    t_rel = np.arange((-first) % step_m, n - 6, step_m, dtype="i8")
    t_rel = t_rel[t_rel >= step_m]
    t_all = np.arange(int(t_rel[0]) + warm - warm_bars * step_m, int(t_rel[-1]) + warm + 1, step_m, dtype="i8")
    ok = t_all >= (step_m - 1)
    if not np.all(ok):
        t_all = t_all[ok]
        warm_bars = len(t_all) - len(t_rel)
    st = int(t_all[0]) - (step_m - 1)
    zb = z_all[st : st + len(t_all) * step_m].reshape(len(t_all), step_m, 6, 6)
    H = zb[:, :, :, 1].max(axis=1)
    L = zb[:, :, :, 2].min(axis=1)
    C = zb[:, -1, :, 3]
    QV = zb[:, :, :, 5].sum(axis=1)
    return t_rel, t_all, warm_bars, H, L, C, QV


def calc_adx_chop(H, L, C, n=14):
    """Wilder ADX, signed DI (+1/-1), and Choppiness Index (0..100; >61.8 choppy, <38.2 trending)."""
    M, K = C.shape
    pc = np.vstack([C[:1], C[:-1]])
    ph = np.vstack([H[:1], H[:-1]])
    pl = np.vstack([L[:1], L[:-1]])
    tr = np.maximum(H - L, np.maximum(np.abs(H - pc), np.abs(L - pc)))
    up = H - ph; dn = pl - L
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    mdm = np.where((dn > up) & (dn > 0), dn, 0.0)
    atr = pd.DataFrame(tr).ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean().to_numpy()
    pdi = 100.0 * pd.DataFrame(pdm).ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean().to_numpy() / np.maximum(atr, 1e-12)
    mdi = 100.0 * pd.DataFrame(mdm).ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean().to_numpy() / np.maximum(atr, 1e-12)
    dx = 100.0 * np.abs(pdi - mdi) / np.maximum(pdi + mdi, 1e-12)
    adx = pd.DataFrame(dx).ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean().to_numpy()
    di_dir = np.where(pdi > mdi, 1, np.where(mdi > pdi, -1, 0)).astype("i1")

    tr_sum = pd.DataFrame(tr).rolling(n, min_periods=n).sum().to_numpy()
    hh = pd.DataFrame(H).rolling(n, min_periods=n).max().to_numpy()
    ll = pd.DataFrame(L).rolling(n, min_periods=n).min().to_numpy()
    chop = 100.0 * np.log10(np.maximum(tr_sum / np.maximum(hh - ll, 1e-12), 1.0)) / np.log10(n)
    return adx, di_dir, chop


def calc_er(C, W=168):
    adiff = np.abs(np.diff(C, axis=0, prepend=C[:1]))
    travel = pd.DataFrame(adiff).rolling(W, min_periods=W).sum().to_numpy()
    net = np.full_like(C, np.nan); net[W:] = C[W:] - C[:-W]
    signed = np.where(travel > 1e-12, net / np.maximum(travel, 1e-12), 0.0)
    return np.abs(signed), signed


def build_dir_rules(first, z, b, pz, pb):
    n = len(z) - 1; warm = len(pb)
    z_all = np.concatenate((pz[:-1], z))

    t1, t1a, o1, h1, l1, c1, qv1 = resample_ohlc(z_all, first, n, warm, 60, 672)
    t4, t4a, o4, h4, l4, c4, _ = resample_ohlc(z_all, first, n, warm, 240, 168)
    td, tda, od, hd, ld, cd, _ = resample_ohlc(z_all, first, n, warm, 1440, 28)

    r1_all = oos.calc_risks_exact(z_all, t1a)
    del z_all

    r1_l = r1_all[o1:, :, 0]; r1_s = r1_all[o1:, :, 1]
    room1 = np.sign(np.round(r1_l - r1_s, 10)).astype("i1")
    ret1 = np.vstack([np.zeros((1, 6)), c1[1:] / c1[:-1] - 1.0])
    v1 = np.maximum(pd.DataFrame(ret1).rolling(168, min_periods=24).std().to_numpy(), 0.001)
    va_avg = np.maximum(0.15, v1 * np.sqrt(8760.0)).mean(axis=1)
    kel1 = np.clip((0.65 / va_avg) ** 2.0, 0.10, 2.0)[o1:]
    v1w = v1[o1:]
    v4w = ms.causal_map(t1a, v1, t4, warm)
    iv1 = 1.0 / np.maximum(v1w, 1e-4)
    iv1_m = iv1 / np.maximum(iv1.sum(axis=1, keepdims=True), 1e-12) * 1.5
    kel_m_l = r1_l * 2.5 * kel1[:, None]; kel_m_s = r1_s * 2.5 * kel1[:, None]

    # Exact burst trigger (same as tp_8p_1m)
    ret4 = np.vstack([np.zeros((4, 6)), c1[4:] / c1[:-4] - 1.0])
    z4 = ret4 / (v1 * 2.0)
    qm1 = pd.DataFrame(qv1).rolling(168, min_periods=24).median().to_numpy()
    qr4 = pd.DataFrame(qv1).rolling(4, min_periods=1).sum().to_numpy() / np.maximum(4.0 * qm1, 1e-6)
    burst_raw = np.where((np.abs(z4) > 2.0) & (qr4 > 2.0), np.sign(ret4), 0)[o1:].astype("i1")
    burst_rm = np.where(burst_raw == room1, burst_raw, 0).astype("i1")

    def cmap(ts_a, arr):
        return ms.causal_map(ts_a, arr, t1, warm)

    # ---- A. Hyperion `classify_trend_series` ----
    sc1_24 = hyperion_trend_score(c1, 24); rg1_24 = hysteresis_regime(sc1_24)[o1:]
    sc1_72 = hyperion_trend_score(c1, 72); rg1_72 = hysteresis_regime(sc1_72)[o1:]
    sc1_168 = hyperion_trend_score(c1, 168); rg1_168 = hysteresis_regime(sc1_168)[o1:]
    sc4_24 = hyperion_trend_score(c4, 24); rg4_24_raw = hysteresis_regime(sc4_24)
    sc4_42 = hyperion_trend_score(c4, 42); rg4_42_raw = hysteresis_regime(sc4_42)
    scd_14 = hyperion_trend_score(cd, 14); rgd_14_raw = hysteresis_regime(scd_14)
    scd_24 = hyperion_trend_score(cd, 24); rgd_24_raw = hysteresis_regime(scd_24)

    rg4_24 = cmap(t4a, rg4_24_raw); rg4_42 = cmap(t4a, rg4_42_raw)
    rgd_14 = cmap(tda, rgd_14_raw); rgd_24 = cmap(tda, rgd_24_raw)
    sc4_24_1 = cmap(t4a, sc4_24); sc1_168_w = sc1_168[o1:]; scd_14_1 = cmap(tda, scd_14)
    # Also stricter hysteresis (0.35 / 0.10, confirm=3) on 4h_24 & 1h_168
    rg4_24_hi = cmap(t4a, hysteresis_regime(sc4_24, 0.35, 0.10, 3))
    rg1_168_hi = hysteresis_regime(sc1_168, 0.35, 0.10, 3)[o1:]
    # Multi-TF Hyperion regime: 1h + 4h + 1d agree
    rg_mtf = np.where((rg1_24 != 0) & (rg1_24 == rg4_24) & (rg1_24 == rgd_14), rg1_24, 0).astype("i1")
    rg_1h4h = np.where((rg1_72 != 0) & (rg1_72 == rg4_24), rg1_72, 0).astype("i1")
    # Cross-coin breadth: >= 4 of 6 coins agree on direction
    br_4_24 = rg4_24.sum(axis=1)[:, None]
    br_4_dir = np.where(br_4_24 >= 4, 1, np.where(br_4_24 <= -4, -1, 0)).astype("i1") * np.ones((1, 6), dtype="i1")
    br_4_cnt = np.abs(rg4_24.sum(axis=1))[:, None]  # 0..6 net agreement
    br_d_cnt = np.abs(rgd_14.sum(axis=1))[:, None]

    # ---- B. Hyperion MACD Histogram Acceleration Regime ----
    mh_1h = macd_hist_accel_regime(c1)[o1:]
    mh_4h = cmap(t4a, macd_hist_accel_regime(c4))
    # Inverted sign check (classic momentum vs Hyperion zone-turn)
    mh_4h_2060 = cmap(t4a, macd_hist_accel_regime(c4, 20, 60, 9, 2))
    mh_1h4h = np.where((mh_1h != 0) & (mh_1h == mh_4h), mh_1h, 0).astype("i1")

    # ---- C. Classic ADX / ER / Choppiness ----
    adx1, di1, chop1 = calc_adx_chop(h1, l1, c1, 14)
    adx4_r, di4_r, chop4_r = calc_adx_chop(h4, l4, c4, 14)
    adx4 = cmap(t4a, adx4_r); di4 = cmap(t4a, di4_r); chop4 = cmap(t4a, chop4_r)
    adxd_r, did_r, chopd_r = calc_adx_chop(hd, ld, cd, 14)
    adxd = cmap(tda, adxd_r); did = cmap(tda, did_r); chopd = cmap(tda, chopd_r)
    er24, ers24 = calc_er(c1, 24); er72, ers72 = calc_er(c1, 72); er168, ers168 = calc_er(c1, 168)
    er24w, ers24w = er24[o1:], ers24[o1:]; er72w, ers72w = er72[o1:], ers72[o1:]; er168w, ers168w = er168[o1:], ers168[o1:]
    er168_mkt = er168w.mean(axis=1)[:, None]
    chop4_mkt = chop4.mean(axis=1)[:, None]
    adx4_mkt = adx4.mean(axis=1)[:, None]

    # Helpers
    def sp(state, gross=1.5):
        return ni.to_sparse(t1, ms.size_invvol(state, v1w, gross=gross, cap=2.5), n, cap=2.5)
    def sp_k(state, mult=1.2):
        return ni.to_sparse(t1, ms.size_kelly_locked(state, r1_l, r1_s, kel1, mult=mult, cap=2.5), n, cap=2.5)
    def sp_w(w):
        return ni.to_sparse(t1, w, n, cap=2.5)
    def bf(trig, scale=None, tp=0.08, hb=48):
        wm = np.where(trig > 0, kel_m_l, kel_m_s)
        if scale is not None:
            wm = wm * scale
        return ms.hold_fixed(t1, trig, wm, hb, z=z, tp_pct=tp, cap=2.5)

    out = {
        # ---- A. Hyperion `classify_trend_series` standalone ----
        "ht_1h24_hold":    sp(rg1_24),
        "ht_1h24_opp":     sp(ms.state_opp(rg1_24)),
        "ht_1h72_hold":    sp(rg1_72),
        "ht_1h72_opp":     sp(ms.state_opp(rg1_72)),
        "ht_1h168_hold":   sp(rg1_168),
        "ht_1h168_opp":    sp(ms.state_opp(rg1_168)),
        "ht_1h168_kel":    sp_k(ms.state_opp(rg1_168), 1.2),
        "ht_1h168_hkel":   sp_k(rg1_168, 1.5),
        "ht_4h24_hold":    sp(rg4_24),
        "ht_4h24_opp":     sp(ms.state_opp(rg4_24)),
        "ht_4h24_kel":     sp_k(ms.state_opp(rg4_24), 1.2),
        "ht_4h24_hkel":    sp_k(rg4_24, 1.5),
        "ht_4h42_opp":     sp(ms.state_opp(rg4_42)),
        "ht_4h42_kel":     sp_k(ms.state_opp(rg4_42), 1.2),
        "ht_1d14_hold":    sp(rgd_14),
        "ht_1d14_opp":     sp(ms.state_opp(rgd_14)),
        "ht_1d14_kel":     sp_k(ms.state_opp(rgd_14), 1.2),
        "ht_1d24_kel":     sp_k(ms.state_opp(rgd_24), 1.2),
        "ht_4h24hi_kel":   sp_k(ms.state_opp(rg4_24_hi), 1.2),
        "ht_1h4h_opp":     sp(ms.state_opp(rg_1h4h)),
        "ht_1h4h_kel":     sp_k(ms.state_opp(rg_1h4h), 1.2),
        "ht_mtf_kel":      sp_k(ms.state_opp(rg_mtf), 1.2),
        "ht_breadth_kel":  sp_k(br_4_dir, 1.2),

        # ---- B. Hyperion MACD Histogram Acceleration Regime ----
        "mh_1h_hold":      sp(mh_1h),
        "mh_4h_hold":      sp(mh_4h),
        "mh_4h_opp":       sp(ms.state_opp(mh_4h)),
        "mh_4h_kel":       sp_k(ms.state_opp(mh_4h), 1.2),
        "mh_4h_2060_kel":  sp_k(ms.state_opp(mh_4h_2060), 1.2),
        "mh_1h4h_kel":     sp_k(ms.state_opp(mh_1h4h), 1.2),
        # Also test inverted (follow hist momentum: hist>0 & slope>0)
        "mh_4h_inv_kel":   sp_k(-mh_4h, 1.2),

        # ---- C. Classic ADX / ER / Choppiness standalone ----
        "adx4_25_kel":     sp_k(np.where(adx4 >= 25, di4, 0).astype("i1"), 1.5),
        "adx4_25_opp":     sp_k(ms.state_opp(np.where(adx4 >= 25, di4, 0).astype("i1")), 1.2),
        "adxd_20_kel":     sp_k(np.where(adxd >= 20, did, 0).astype("i1"), 1.5),
        "chop4_45_di":     sp_k(np.where(chop4 <= 45, di4, 0).astype("i1"), 1.5),
        "er168_015_kel":   sp_k(np.where(er168w >= 0.15, np.sign(ers168w), 0).astype("i1"), 1.5),
        "er168_015_opp":   sp_k(ms.state_opp(np.where(er168w >= 0.15, np.sign(ers168w), 0).astype("i1")), 1.2),

        # ---- D. Market-Neutral Cross-Coin Directionality (sum(w) == 0!) ----
        "dir_mn_1h24_24":  sp_w(ni.cs_top_bot(sc1_24[o1:], 1.5, 2, 24)),
        "dir_mn_4h24_48":  sp_w(ni.cs_top_bot(sc4_24_1, 1.5, 2, 48)),
        "dir_mn_4h24_72":  sp_w(ni.cs_top_bot(sc4_24_1, 1.5, 2, 72)),
        "dir_mn_1h168_72": sp_w(ni.cs_top_bot(sc1_168_w, 1.5, 2, 72)),
        "dir_mn_1d14_72":  sp_w(ni.cs_top_bot(scd_14_1, 1.5, 2, 72)),
        "er_mn_72h_72":    sp_w(ni.cs_top_bot(ers72w, 1.5, 2, 72)),
        "er_mn_168h_72":   sp_w(ni.cs_top_bot(ers168w, 1.5, 2, 72)),

        # ---- E. Directionality Gates & Size-Shrink on Burst Sniper (`tp_8p_1m`) ----
        # Strict Hyperion regime gate (only enter in UPTREND/DOWNTREND)
        "b4_gt_ht4_24":    bf(np.where(burst_raw == rg4_24, burst_raw, 0).astype("i1")),
        "b4_gt_ht1_168":   bf(np.where(burst_raw == rg1_168, burst_raw, 0).astype("i1")),
        "b4_gt_htd_14":    bf(np.where(burst_raw == rgd_14, burst_raw, 0).astype("i1")),
        # Exact Hyperion `_macro_trend_aligned`: block shorts in UP, longs in DOWN, allow SIDEWAYS
        "b4_rm_blk_ht4":   bf(np.where(burst_rm != -rg4_24, burst_rm, 0).astype("i1")),
        "b4_rm_blk_htd":   bf(np.where(burst_rm != -rgd_14, burst_rm, 0).astype("i1")),
        "b4_rm_blk_mh4":   bf(np.where(burst_rm != -mh_4h, burst_rm, 0).astype("i1")),
        "b4_rm_and_ht4":   bf(np.where(burst_rm == rg4_24, burst_rm, 0).astype("i1")),
        "b4_rm_and_ht168": bf(np.where(burst_rm == rg1_168, burst_rm, 0).astype("i1")),
        "b4_rm_and_htd":   bf(np.where(burst_rm == rgd_14, burst_rm, 0).astype("i1")),
        # Size-shrink in SIDEWAYS / choppy markets (keep full size in strong trend)
        "b4_rm_sh_ht4":    bf(burst_rm, scale=np.where(rg4_24 == burst_rm, 1.0, np.where(rg4_24 == 0, 0.5, 0.25))),
        "b4_rm_sh_er":     bf(burst_rm, scale=np.clip(er168_mkt / 0.12, 0.35, 1.15)),
        "b4_rm_sh_chop":   bf(burst_rm, scale=np.where(chop4_mkt < 45, 1.15, np.where(chop4_mkt > 58, 0.40, 0.80))),
        "b4_rm_sh_adx":    bf(burst_rm, scale=np.where(adx4_mkt >= 28, 1.15, np.where(adx4_mkt < 18, 0.40, 0.85))),
        "b4_rm_sh_brd":    bf(burst_rm, scale=np.where(br_4_cnt >= 4, 1.15, np.where(br_4_cnt == 0, 0.40, 0.80))),
        # Only trade when NOT choppy (hard chop gate)
        "b4_rm_er010":     bf(np.where(er168_mkt >= 0.10, burst_rm, 0).astype("i1")),
        "b4_rm_chop55":    bf(np.where(chop4_mkt <= 55.0, burst_rm, 0).astype("i1")),
        "b4_rm_adx20":     bf(np.where(adx4 >= 20.0, burst_rm, 0).astype("i1")),
        # Wait: what about only trading when market IS choppy (sanity check!)
        "b4_rm_onlychop":  bf(np.where(chop4_mkt > 55.0, burst_rm, 0).astype("i1")),
    }
    return t1, out, dict(rg4_24=rg4_24, rg1_168=rg1_168, er168_mkt=er168_mkt, chop4_mkt=chop4_mkt, br_4_cnt=br_4_cnt)


def main():
    t0 = time.time()
    _, _, _, slip = s.cases["base"]
    all_res = {}; meta = {}
    keys = None

    for w, first, z in s.accounts():
        mark = s.prices(w, len(z) - 1); b = s.tape(w, z)
        pz, pb, _ = cs.prefix(w, first, z)
        tb = time.time()
        t1, wp, _ = build_dir_rules(first, z, b, pz, pb)
        _, wp_nc, _ = no.build_frozen_nc(first, z, b, pz, pb)
        wp["_tp8"] = wp_nc["tp_8p_1m"]
        wp["_kel"] = wp_nc["kelly_p20"]
        print(f"DEV {w} built {len(wp)} rules in {time.time()-tb:.1f}s (max ev={max(len(v[0]) for v in wp.values())})", flush=True)
        if keys is None: keys = list(wp.keys())
        t_day = np.arange(0, len(z), 1440, dtype="i8")

        def run_one(k):
            ts, h = wp[k]
            eq, st = br.exec_fee(z, ts, h, mark, b, 25, 5, lag=1, slip=slip)
            y23 = float((eq[365*1440]/eq[0]-1)*100) if w == "older" else np.nan
            y24 = float((eq[-1]/eq[365*1440]-1)*100) if w == "older" else np.nan
            sg = np.sign(h)
            entries = int(((sg[1:] != 0) & (sg[1:] != sg[:-1])).sum()) + int((sg[0] != 0).sum())
            return k, (float((eq[-1]/1000-1)*100), float(st["stressDD"]), st, eq[t_day], y23, y24), entries

        with ThreadPoolExecutor(max_workers=6) as pool:
            for k, out, ent in pool.map(run_one, keys):
                all_res.setdefault(w, {})[k] = out
                meta.setdefault(k, []).append(ent)
        print(f"  DEV {w} sim done ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b, pz, pb, wp; gc.collect()

    def dret(k):
        return np.concatenate([all_res[w][k][3][1:] / all_res[w][k][3][:-1] - 1.0 for w in ("older", "middle", "recent")])
    rt = dret("_tp8"); rk = dret("_kel")
    dev_days = 1395.0

    rows = []
    for k in keys:
        d5 = {w: all_res[w][k] for w in ("older", "middle", "recent")}
        p = 1.0
        for w in d5: p *= max(1e-6, 1.0 + d5[w][0] / 100.0)
        c5 = (p ** (365.0 / dev_days) - 1.0) * 100.0
        wdd = min(d5[w][1] for w in d5)
        tot_to = sum(d5[w][2]["turnover"] for w in d5)
        tot_pf = sum(d5[w][2]["pnl"] + d5[w][2]["funding"] for w in d5)
        gm = max(d5[w][2]["grossMax"] for w in d5)
        frc = sum(int(d5[w][2].get("forced", 0)) for w in d5)
        dead = sum(1 for w in d5 if int(d5[w][2].get("dead", -1)) >= 0)
        tr_yr = sum(meta[k]) / (dev_days / 365.0)
        dr = dret(k)
        ct = float(np.corrcoef(dr, rt)[0, 1]) if dr.std() > 1e-12 else 0.0
        ck = float(np.corrcoef(dr, rk)[0, 1]) if dr.std() > 1e-12 else 0.0
        yrs = [d5["older"][4], d5["older"][5], d5["middle"][0], d5["recent"][0]]
        rows.append(dict(
            rule=k, tr_yr=int(round(tr_yr)), gmax=round(gm, 2), c5=round(c5, 1),
            y23=round(yrs[0], 1), y24=round(yrs[1], 1), y25=round(yrs[2], 1), y26=round(yrs[3], 1),
            pos4=f"{sum(y > 0 for y in yrs)}/4", wdd=round(wdd, 1),
            cal=round(c5 / max(0.1, abs(wdd)), 2),
            be_bp=round(tot_pf / max(1e-12, tot_to) * 1e4, 1),
            c_tp8=round(ct, 2), c_kel=round(ck, 2), frc=frc, dead=dead,
        ))
    df = pd.DataFrame(rows).sort_values("cal", ascending=False)
    df.to_csv(BASE / "dev_scan.csv", index=False)
    print(f"\n=== DIRECTIONALITY REGIME DEV SCAN ({len(df)} rules, 2023-2026 ONLY, 2022 BLIND!) ===")
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
