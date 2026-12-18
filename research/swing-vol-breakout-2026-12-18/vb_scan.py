"""Step 1: Sweep 6 COMPLETELY DIFFERENT classic Volatility Breakout families (ZERO ML, ZERO room_1h,
ZERO baskets.risks, ZERO b4rm — pure OHLCV + ATR/std + EMA/SMA!).

Families:
  A. Larry Williams Daily Range Breakout (LWB): O_d +/- k * R_{d-1}, fixed k & adaptive Noise-Ratio k,
     UTC & KST open, optional SMA trend filter, 24h / 48h / overnight-trend hold, long+short & long-only.
  B. Bollinger / Keltner Squeeze Breakout (TTM Squeeze): BB(20,2) inside KC(20,1.5) or low BBW quantile,
     breakout on 1h & 4h bars, fixed hold or midline/ATR-trail exit.
  C. Keltner / ATR Channel Breakout (EMA +/- m*ATR) with midline or Chandelier trailing-stop exit.
  D. Opening Range Breakout (ORB): 4h / 6h UTC opening range breakout, exit at daily close or +24h.
  E. Crabel NR7 / NR4 / Inside-Day Breakout: narrowest daily range of last 4/7 days, breakout of prev H/L.
  F. Classic Turtle Dual-Donchian (N/M): enter on N-bar H/L breakout, exit flat on (N/2)-bar opposite H/L.

Tested on 2023-2026 (older, middle, recent) with TRUE 29d warmup, lev=5, sparse event-only schedules,
0 / 2 / 5 / 10 bp/side. 2022 is kept 100% BLIND until Step 2!
"""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "swing-vol-burst-2026-12-18"))
import burst_risk_sized as brs
br = brs.br; oos = brs.oos; soi = brs.soi; s = brs.s; cs = brs.cap_strict


def events_to_sparse(t1, h_dense, n, gross_cap=2.5):
    """Convert dense 1h target weights (M, 6) into sparse event-only schedule (only rows where h changes!)."""
    h = soi.cap_gross(h_dense, gross_cap)
    chg = np.zeros(len(t1), dtype=bool)
    chg[0] = np.any(np.abs(h[0]) > 1e-9)
    if len(t1) > 1:
        chg[1:] = np.any(np.abs(h[1:] - h[:-1]) > 1e-9, axis=1)
    idx = np.where(chg)[0]
    if len(idx) == 0:
        return t1[:1].copy(), np.zeros((1, 6), dtype="f8")
    return np.ascontiguousarray(t1[idx], dtype="i8"), np.ascontiguousarray(h[idx], dtype="f8")


def lock_entry_hold(sig, w_mag, hold_h=None, exit_mask=None, exit_on_opp=False):
    """Turn entry signal (+1/-1/0) into non-overlapping holds with weight magnitude locked at entry."""
    M, K = sig.shape
    out = np.zeros((M, K), dtype="f8")
    for j in range(K):
        d = 0; w = 0.0; rem = 0
        for i in range(M):
            if d != 0:
                do_exit = False
                if hold_h is not None:
                    rem -= 1
                    if rem <= 0: do_exit = True
                if not do_exit and exit_mask is not None and exit_mask[i, j]:
                    do_exit = True
                if not do_exit and exit_on_opp and sig[i, j] == -d:
                    do_exit = True
                if do_exit:
                    d = 0; w = 0.0; rem = 0
            if d == 0 and sig[i, j] != 0:
                d = int(sig[i, j]); w = float(w_mag[i, j])
                if hold_h is not None: rem = hold_h
            out[i, j] = d * w
    return out


def turtle_donchian(C, H, L, n_en, n_ex, w_mag, trend=None):
    """Classic dual-Donchian Turtle: enter on n_en-bar H/L breakout (shifted by 1), exit flat on n_ex-bar."""
    hi_en = pd.DataFrame(H).rolling(n_en, min_periods=n_en).max().shift(1).to_numpy()
    lo_en = pd.DataFrame(L).rolling(n_en, min_periods=n_en).min().shift(1).to_numpy()
    hi_ex = pd.DataFrame(H).rolling(n_ex, min_periods=n_ex).max().shift(1).to_numpy()
    lo_ex = pd.DataFrame(L).rolling(n_ex, min_periods=n_ex).min().shift(1).to_numpy()
    M, K = C.shape
    out = np.zeros((M, K), dtype="f8")
    for j in range(K):
        d = 0; w = 0.0
        for i in range(M):
            c = C[i, j]
            if not np.isfinite(hi_en[i, j]): continue
            if d == 1 and c < lo_ex[i, j]: d = 0; w = 0.0
            elif d == -1 and c > hi_ex[i, j]: d = 0; w = 0.0
            if d == 0:
                if c > hi_en[i, j] and (trend is None or trend[i, j] >= 0):
                    d = 1; w = float(w_mag[i, j])
                elif c < lo_en[i, j] and (trend is None or trend[i, j] <= 0):
                    d = -1; w = float(w_mag[i, j])
            out[i, j] = d * w
    return out


def channel_breakout(C, H, L, mid, atr, mult_en, w_mag, exit_mode="mid", trail_mult=2.0, hold_h=48, trend=None):
    """Keltner / ATR channel breakout: enter when C > mid + mult_en*atr (or < mid - mult_en*atr)."""
    M, K = C.shape
    out = np.zeros((M, K), dtype="f8")
    for j in range(K):
        d = 0; w = 0.0; ref = 0.0; rem = 0
        for i in range(M):
            c = C[i, j]; m = mid[i, j]; a = atr[i, j]
            if not (np.isfinite(m) and np.isfinite(a) and a > 0): continue
            if d != 0:
                rem -= 1
                if d == 1 and H[i, j] > ref: ref = H[i, j]
                elif d == -1 and L[i, j] < ref: ref = L[i, j]
                do_ex = False
                if exit_mode == "mid" and ((d == 1 and c < m) or (d == -1 and c > m)): do_ex = True
                elif exit_mode == "chand" and ((d == 1 and c < ref - trail_mult * a) or (d == -1 and c > ref + trail_mult * a)): do_ex = True
                elif exit_mode == "hold" and rem <= 0: do_ex = True
                if do_ex: d = 0; w = 0.0; rem = 0
            if d == 0:
                if c > m + mult_en * a and (trend is None or trend[i, j] >= 0):
                    d = 1; w = float(w_mag[i, j]); ref = H[i, j]; rem = hold_h
                elif c < m - mult_en * a and (trend is None or trend[i, j] <= 0):
                    d = -1; w = float(w_mag[i, j]); ref = L[i, j]; rem = hold_h
            out[i, j] = d * w
    return out


def larry_williams_vb(t1_abs, O, H, L, C, w_mag, *, k_val=0.5, noise_k=False, tz_off_min=0,
                      ma_days=0, long_only=False, hold_days=1, hold_trend=False):
    """Larry Williams Daily Range Breakout evaluated on 1h closed bars (strictly causal!).
    At each session open (t1_abs + tz_off_min) % 1440 == 0, uses PREVIOUS completed day's range R = H - L.
    """
    M, K = C.shape
    sess_id = ((t1_abs - 60 + tz_off_min) // 1440)  # bar ending at t1_abs belongs to session containing [t1-60, t1)
    # Build daily OHLC for each unique session
    uniq, first_idx = np.unique(sess_id, return_index=True)
    D = len(uniq)
    dO = np.zeros((D, K)); dH = np.zeros((D, K)); dL = np.zeros((D, K)); dC = np.zeros((D, K))
    s_to_d = {int(u): di for di, u in enumerate(uniq)}
    for di in range(D):
        a = first_idx[di]; b = first_idx[di + 1] if di + 1 < D else M
        dO[di] = O[a]; dH[di] = H[a:b].max(axis=0); dL[di] = L[a:b].min(axis=0); dC[di] = C[b - 1]
    dR = np.maximum(dH - dL, 1e-12)
    noise = 1.0 - np.abs(dC - dO) / dR
    noise_ma = pd.DataFrame(noise).rolling(20, min_periods=5).mean().to_numpy()
    sma = pd.DataFrame(dC).rolling(ma_days, min_periods=max(2, ma_days // 2)).mean().to_numpy() if ma_days > 0 else None

    out = np.zeros((M, K), dtype="f8")
    for j in range(K):
        d = 0; w = 0.0; exit_di = -1
        for di in range(1, D):
            a = first_idx[di]; b = first_idx[di + 1] if di + 1 < D else M
            # Previous day's stats (strictly causal at session di open!)
            prev_r = dR[di - 1, j]; prev_c = dC[di - 1, j]
            op = dO[di, j]
            kv = float(np.clip(noise_ma[di - 1, j], 0.25, 0.85)) if noise_k else k_val
            up_lvl = op + kv * prev_r
            dn_lvl = op - kv * prev_r
            tr_ok_l = True; tr_ok_s = True
            if sma is not None and np.isfinite(sma[di - 1, j]):
                tr_ok_l = prev_c > sma[di - 1, j]
                tr_ok_s = prev_c < sma[di - 1, j]
            # Overnight hold check at session open: if hold_trend, keep open while prev_c stays aligned with SMA
            if d != 0 and di >= exit_di:
                if hold_trend and sma is not None and np.isfinite(sma[di - 1, j]):
                    if (d == 1 and prev_c > sma[di - 1, j]) or (d == -1 and prev_c < sma[di - 1, j]):
                        exit_di = di + 1
                    else:
                        d = 0; w = 0.0
                else:
                    d = 0; w = 0.0
            for i in range(a, b):
                is_last = (i == b - 1)
                if d == 0 and not is_last:
                    c = C[i, j]
                    if c > up_lvl and tr_ok_l:
                        d = 1; w = float(w_mag[i, j]); exit_di = di + hold_days
                    elif not long_only and c < dn_lvl and tr_ok_s:
                        d = -1; w = float(w_mag[i, j]); exit_di = di + hold_days
                out[i, j] = d * w
    return out


def orb_vb(t1_abs, O, H, L, C, w_mag, orb_h=4, narrow_filter=False, hold_days=1):
    """Opening Range Breakout (first orb_h hours of UTC day)."""
    M, K = C.shape
    sess_id = (t1_abs - 60) // 1440
    uniq, first_idx = np.unique(sess_id, return_index=True)
    D = len(uniq)
    orb_rng = np.full((D, K), np.nan)
    out = np.zeros((M, K), dtype="f8")
    for di in range(D):
        a = first_idx[di]; b = first_idx[di + 1] if di + 1 < D else M
        if b - a >= orb_h:
            orb_rng[di] = (H[a:a + orb_h].max(axis=0) - L[a:a + orb_h].min(axis=0)) / np.maximum(O[a], 1e-12)
    med_rng = pd.DataFrame(orb_rng).rolling(14, min_periods=5).median().to_numpy()
    for j in range(K):
        d = 0; w = 0.0; exit_di = -1
        for di in range(1, D):
            a = first_idx[di]; b = first_idx[di + 1] if di + 1 < D else M
            if d != 0 and di >= exit_di:
                d = 0; w = 0.0
            if b - a <= orb_h + 1:
                for i in range(a, b): out[i, j] = d * w
                continue
            hi_o = H[a:a + orb_h, j].max(); lo_o = L[a:a + orb_h, j].min()
            ok = True
            if narrow_filter and np.isfinite(med_rng[di - 1, j]):
                ok = orb_rng[di, j] < med_rng[di - 1, j]
            for i in range(a, b):
                is_last = (i == b - 1)
                if d == 0 and ok and i >= a + orb_h and not is_last:
                    if C[i, j] > hi_o:
                        d = 1; w = float(w_mag[i, j]); exit_di = di + hold_days
                    elif C[i, j] < lo_o:
                        d = -1; w = float(w_mag[i, j]); exit_di = di + hold_days
                out[i, j] = d * w
    return out


def nr_inside_vb(t1_abs, O, H, L, C, w_mag, mode="nr7", hold_h=48, trend=None):
    """Crabel NR4 / NR7 or Inside-Day breakout of previous day's H/L."""
    M, K = C.shape
    sess_id = (t1_abs - 60) // 1440
    uniq, first_idx = np.unique(sess_id, return_index=True)
    D = len(uniq)
    dH = np.zeros((D, K)); dL = np.zeros((D, K))
    for di in range(D):
        a = first_idx[di]; b = first_idx[di + 1] if di + 1 < D else M
        dH[di] = H[a:b].max(axis=0); dL[di] = L[a:b].min(axis=0)
    dR = dH - dL
    sig = np.zeros((M, K), dtype="i1")
    lb = 7 if mode == "nr7" else (4 if mode == "nr4" else 2)
    for di in range(lb, D):
        a = first_idx[di]; b = first_idx[di + 1] if di + 1 < D else M
        if mode in ("nr7", "nr4"):
            cond = dR[di - 1] <= dR[di - lb : di].min(axis=0) + 1e-12
        else:
            cond = (dH[di - 1] < dH[di - 2]) & (dL[di - 1] > dL[di - 2])
        hi_p = dH[di - 1]; lo_p = dL[di - 1]
        for j in range(K):
            if not cond[j]: continue
            for i in range(a, b):
                if C[i, j] > hi_p[j] and (trend is None or trend[i, j] >= 0):
                    sig[i, j] = 1; break
                elif C[i, j] < lo_p[j] and (trend is None or trend[i, j] <= 0):
                    sig[i, j] = -1; break
    return lock_entry_hold(sig, w_mag, hold_h=hold_h)


def build_vb_panels(first, z, b, pz, pb):
    """Build all classic Volatility Breakout strategies on [0, n] using TRUE 29d prefix."""
    n = len(z) - 1; warm = len(pb)
    z_all = np.concatenate((pz[:-1], z))
    t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8")
    t1 = t1[t1 >= 60]
    off = 672  # 28 full days of 1h warmup (within 29d = 696h prefix!)
    t1_all = np.arange(int(t1[0]) + warm - off * 60, int(t1[-1]) + warm + 1, 60, dtype="i8")
    assert t1_all[0] >= 60 and len(t1_all) - off == len(t1)
    M_all = len(t1_all)
    st = int(t1_all[0]) - 59
    zb = z_all[st:st + M_all * 60].reshape(M_all, 60, 6, 6)
    O = zb[:, 0, :, 0]; H = zb[:, :, :, 1].max(axis=1); L = zb[:, :, :, 2].min(axis=1); C = zb[:, -1, :, 3]
    del z_all
    t1_abs = first + (t1_all - warm)

    # Pure volatility features (NO room_1h, NO baskets.risks, NO ML!)
    ret1 = np.vstack([np.zeros((1, 6)), C[1:] / C[:-1] - 1.0])
    v1 = np.maximum(pd.DataFrame(ret1).rolling(168, min_periods=24).std().to_numpy(), 0.001)
    v24 = np.maximum(v1 * np.sqrt(24.0), 0.006)
    va_avg = np.maximum(0.15, v1 * np.sqrt(8760.0)).mean(axis=1)
    # Inverse-vol sizing (2% daily vol target per coin at scale=1) + optional 1/sigma and Kelly 1/sigma^2
    iv = np.clip(0.015 / v24, 0.08, 0.60)
    vt1 = np.clip(0.65 / va_avg, 0.25, 1.6)[:, None]
    kel = np.clip((0.65 / va_avg) ** 2.0, 0.15, 2.0)[:, None]
    w_iv = iv
    w_vt = iv * vt1
    w_kel = iv * kel * 1.15

    # True Range & ATR on 1h
    prev_c = np.vstack([O[:1], C[:-1]])
    tr = np.maximum(H - L, np.maximum(np.abs(H - prev_c), np.abs(L - prev_c)))
    atr20 = pd.DataFrame(tr).rolling(20, min_periods=5).mean().to_numpy()
    atr48 = pd.DataFrame(tr).rolling(48, min_periods=12).mean().to_numpy()
    atr120 = pd.DataFrame(tr).rolling(120, min_periods=24).mean().to_numpy()
    ema20 = pd.DataFrame(C).ewm(span=20, adjust=False).mean().to_numpy()
    ema48 = pd.DataFrame(C).ewm(span=48, adjust=False).mean().to_numpy()
    ema120 = pd.DataFrame(C).ewm(span=120, adjust=False).mean().to_numpy()
    sma168 = pd.DataFrame(C).rolling(168, min_periods=48).mean().to_numpy()
    sma336 = pd.DataFrame(C).rolling(336, min_periods=96).mean().to_numpy()
    std20 = pd.DataFrame(C).rolling(20, min_periods=10).std().to_numpy()
    tr7d = np.where(C > sma168, 1, -1).astype("i1")
    tr14d = np.where(C > sma336, 1, -1).astype("i1")

    # TTM Squeeze: BB(20, 2.0) inside KC(20, 1.5)
    bb_up = ema20 + 2.0 * std20; bb_dn = ema20 - 2.0 * std20
    kc_up = ema20 + 1.5 * atr20; kc_dn = ema20 - 1.5 * atr20
    in_sqz = (bb_up < kc_up) & (bb_dn > kc_dn)
    # Was in squeeze during at least one of the last 4 bars
    was_sqz = pd.DataFrame(in_sqz.astype(float)).rolling(4, min_periods=1).max().shift(1).to_numpy() > 0
    sqz_sig = np.where(was_sqz & (C > bb_up), 1, np.where(was_sqz & (C < bb_dn), -1, 0)).astype("i1")
    # BBW quantile squeeze (bottom 25% of last 168h)
    bbw = (bb_up - bb_dn) / np.maximum(ema20, 1e-12)
    bbw_q25 = pd.DataFrame(bbw).rolling(168, min_periods=48).quantile(0.25).shift(1).to_numpy()
    was_q = pd.DataFrame((bbw < bbw_q25).astype(float)).rolling(6, min_periods=1).max().shift(1).to_numpy() > 0
    sqzq_sig = np.where(was_q & (C > bb_up), 1, np.where(was_q & (C < bb_dn), -1, 0)).astype("i1")

    # 4h TTM Squeeze (sampled every 4h, forward-filled)
    m4 = np.arange(0, M_all - 3, 4)
    C4 = C[m4 + 3]; H4 = np.maximum.reduceat(H[:len(m4)*4], np.arange(0, len(m4)*4, 4)); L4 = np.minimum.reduceat(L[:len(m4)*4], np.arange(0, len(m4)*4, 4))
    pc4 = np.vstack([O[:1], C4[:-1]])
    tr4 = np.maximum(H4 - L4, np.maximum(np.abs(H4 - pc4), np.abs(L4 - pc4)))
    atr4_20 = pd.DataFrame(tr4).rolling(20, min_periods=5).mean().to_numpy()
    e4_20 = pd.DataFrame(C4).ewm(span=20, adjust=False).mean().to_numpy()
    s4_20 = pd.DataFrame(C4).rolling(20, min_periods=10).std().to_numpy()
    bu4 = e4_20 + 2.0 * s4_20; bd4 = e4_20 - 2.0 * s4_20
    sq4 = pd.DataFrame(((bu4 < e4_20 + 1.5 * atr4_20) & (bd4 > e4_20 - 1.5 * atr4_20)).astype(float)).rolling(3, min_periods=1).max().shift(1).to_numpy() > 0
    sg4 = np.where(sq4 & (C4 > bu4), 1, np.where(sq4 & (C4 < bd4), -1, 0)).astype("i1")
    sqz4_1h = np.zeros((M_all, 6), dtype="i1")
    sqz4_1h[m4 + 3] = sg4
    mid4_1h = np.repeat(e4_20, 4, axis=0)
    if len(mid4_1h) < M_all:
        mid4_1h = np.vstack([mid4_1h, np.repeat(e4_20[-1:], M_all - len(mid4_1h), axis=0)])

    pack = lambda arr, cap=2.5: events_to_sparse(t1, arr[off:], n, cap)
    al = lambda sg, tr_: np.where(sg == tr_, sg, 0).astype("i1")

    raw = {
        # A. Larry Williams Daily Range Breakout
        "lwb_k05_24h":      larry_williams_vb(t1_abs, O, H, L, C, w_iv, k_val=0.5, hold_days=1),
        "lwb_k04_24h":      larry_williams_vb(t1_abs, O, H, L, C, w_iv, k_val=0.4, hold_days=1),
        "lwb_k06_24h":      larry_williams_vb(t1_abs, O, H, L, C, w_iv, k_val=0.6, hold_days=1),
        "lwb_k05_kst":      larry_williams_vb(t1_abs, O, H, L, C, w_iv, k_val=0.5, tz_off_min=540, hold_days=1),
        "lwb_noise_24h":    larry_williams_vb(t1_abs, O, H, L, C, w_iv, noise_k=True, hold_days=1),
        "lwb_k05_ma5":      larry_williams_vb(t1_abs, O, H, L, C, w_iv, k_val=0.5, ma_days=5, hold_days=1),
        "lwb_k05_ma10":     larry_williams_vb(t1_abs, O, H, L, C, w_iv, k_val=0.5, ma_days=10, hold_days=1),
        "lwb_k05_ma5_kel":  larry_williams_vb(t1_abs, O, H, L, C, w_kel, k_val=0.5, ma_days=5, hold_days=1),
        "lwb_noise_ma5_k":  larry_williams_vb(t1_abs, O, H, L, C, w_kel, noise_k=True, ma_days=5, hold_days=1),
        "lwb_k05_48h":      larry_williams_vb(t1_abs, O, H, L, C, w_iv, k_val=0.5, hold_days=2),
        "lwb_k05_ma5_48h":  larry_williams_vb(t1_abs, O, H, L, C, w_kel, k_val=0.5, ma_days=5, hold_days=2),
        "lwb_k05_ma10_tr":  larry_williams_vb(t1_abs, O, H, L, C, w_kel, k_val=0.5, ma_days=10, hold_days=1, hold_trend=True),
        "lwb_k05_ma5_tr":   larry_williams_vb(t1_abs, O, H, L, C, w_kel, k_val=0.5, ma_days=5, hold_days=1, hold_trend=True),
        "lwb_noise_ma10_tr":larry_williams_vb(t1_abs, O, H, L, C, w_kel, noise_k=True, ma_days=10, hold_days=1, hold_trend=True),
        "lwb_k05_lo_ma5":   larry_williams_vb(t1_abs, O, H, L, C, w_kel, k_val=0.5, ma_days=5, long_only=True, hold_days=1),
        "lwb_k05_lo_ma10t": larry_williams_vb(t1_abs, O, H, L, C, w_kel, k_val=0.5, ma_days=10, long_only=True, hold_trend=True),

        # B. TTM Squeeze & BBW Quantile Breakout
        "sqz_1h_48h":       lock_entry_hold(sqz_sig, w_kel, hold_h=48),
        "sqz_1h_7d_48h":    lock_entry_hold(al(sqz_sig, tr7d), w_kel, hold_h=48),
        "sqz_1h_7d_96h":    lock_entry_hold(al(sqz_sig, tr7d), w_kel, hold_h=96),
        "sqzq_1h_7d_48h":   lock_entry_hold(al(sqzq_sig, tr7d), w_kel, hold_h=48),
        "sqz_4h_96h":       lock_entry_hold(sqz4_1h, w_kel, hold_h=96),
        "sqz_4h_7d_96h":    lock_entry_hold(al(sqz4_1h, tr7d), w_kel, hold_h=96),
        "sqz_4h_14d_96h":   lock_entry_hold(al(sqz4_1h, tr14d), w_kel, hold_h=96),

        # C. Keltner / ATR Channel Breakout
        "kc_20_2.5_mid":    channel_breakout(C, H, L, ema20, atr20, 2.5, w_kel, "mid"),
        "kc_48_2.5_mid":    channel_breakout(C, H, L, ema48, atr48, 2.5, w_kel, "mid"),
        "kc_48_3.0_mid":    channel_breakout(C, H, L, ema48, atr48, 3.0, w_kel, "mid"),
        "kc_48_2.5_ch3":    channel_breakout(C, H, L, ema48, atr48, 2.5, w_kel, "chand", trail_mult=3.0),
        "kc_48_2.5_7d_m":   channel_breakout(C, H, L, ema48, atr48, 2.5, w_kel, "mid", trend=tr7d),
        "kc_120_2.5_mid":   channel_breakout(C, H, L, ema120, atr120, 2.5, w_kel, "mid"),
        "kc_120_3.0_mid":   channel_breakout(C, H, L, ema120, atr120, 3.0, w_kel, "mid"),
        "kc_120_2.5_ch4":   channel_breakout(C, H, L, ema120, atr120, 2.5, w_kel, "chand", trail_mult=4.0),

        # D. Opening Range Breakout (ORB)
        "orb_4h_24h":       orb_vb(t1_abs, O, H, L, C, w_kel, orb_h=4, hold_days=1),
        "orb_6h_24h":       orb_vb(t1_abs, O, H, L, C, w_kel, orb_h=6, hold_days=1),
        "orb_4h_nar_24h":   orb_vb(t1_abs, O, H, L, C, w_kel, orb_h=4, narrow_filter=True, hold_days=1),
        "orb_4h_nar_48h":   orb_vb(t1_abs, O, H, L, C, w_kel, orb_h=4, narrow_filter=True, hold_days=2),

        # E. Crabel NR4 / NR7 / Inside-Day Breakout
        "nr7_48h":          nr_inside_vb(t1_abs, O, H, L, C, w_kel, "nr7", hold_h=48),
        "nr7_7d_48h":       nr_inside_vb(t1_abs, O, H, L, C, w_kel, "nr7", hold_h=48, trend=tr7d),
        "nr7_7d_96h":       nr_inside_vb(t1_abs, O, H, L, C, w_kel, "nr7", hold_h=96, trend=tr7d),
        "nr4_7d_48h":       nr_inside_vb(t1_abs, O, H, L, C, w_kel, "nr4", hold_h=48, trend=tr7d),
        "inside_7d_48h":    nr_inside_vb(t1_abs, O, H, L, C, w_kel, "ib", hold_h=48, trend=tr7d),

        # F. Classic Turtle Dual-Donchian (N enter / M exit flat)
        "turt_24_12":       turtle_donchian(C, H, L, 24, 12, w_kel),
        "turt_48_24":       turtle_donchian(C, H, L, 48, 24, w_kel),
        "turt_72_36":       turtle_donchian(C, H, L, 72, 36, w_kel),
        "turt_120_60":      turtle_donchian(C, H, L, 120, 60, w_kel),
        "turt_168_84":      turtle_donchian(C, H, L, 168, 84, w_kel),
        "turt_240_120":     turtle_donchian(C, H, L, 240, 120, w_kel),
        "turt_336_168":     turtle_donchian(C, H, L, 336, 168, w_kel),
        "turt_72_36_7d":    turtle_donchian(C, H, L, 72, 36, w_kel, trend=tr7d),
        "turt_120_60_14d":  turtle_donchian(C, H, L, 120, 60, w_kel, trend=tr14d),
        "turt_240_120_iv":  turtle_donchian(C, H, L, 240, 120, w_iv),
    }
    return t1, {k: pack(v) for k, v in raw.items()}


def main():
    t0 = time.time()
    _, _, _, base_slip = s.cases["base"]
    fee_res = {}; meta_stats = {}

    for w, first, z in s.accounts():
        n = len(z) - 1; mark = s.prices(w, n); b = s.tape(w, z)
        pz, pb, _ = cs.prefix(w, first, z)
        t1, wp = build_vb_panels(first, z, b, pz, pb)

        def run_one(k):
            ts, h = wp[k]
            out = {}
            for fbp in [0, 2, 5, 10]:
                lag = 5 if fbp == 10 else 1
                eq, st = br.exec_fee(z, ts, h, mark, b, 25, fbp, lag=lag, slip=base_slip)
                out[fbp] = (float((eq[-1] / 1000.0 - 1.0) * 100.0), float(st["stressDD"]), st)
            dt = np.diff(np.r_[ts, n]).astype("f8")
            tot_t = max(1.0, dt.sum())
            cflat = float(((np.abs(h) < 1e-6).mean(axis=1) * dt).sum() / tot_t * 100.0)
            avg_g = float((np.abs(h).sum(axis=1) * dt).sum() / tot_t)
            sg = np.sign(h)
            entries = int(((sg[1:] != 0) & (sg[1:] != sg[:-1])).sum()) + int((sg[0] != 0).sum())
            return k, out, (cflat, entries, avg_g)

        with ThreadPoolExecutor(max_workers=4) as pool:
            res = list(pool.map(run_one, list(wp.keys())))
        for k, out, ms in res:
            for fbp, val in out.items():
                fee_res.setdefault((k, fbp), {})[w] = val
            meta_stats.setdefault(k, []).append(ms)
        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b, pz, pb, wp; gc.collect()

    rows = []
    for k in sorted(meta_stats.keys()):
        def cagr_of(fbp):
            d = fee_res[(k, fbp)]
            pr = max(1e-6, (1 + d["older"][0]/100)*(1 + d["middle"][0]/100)*(1 + d["recent"][0]/100))
            return (pr ** (365/1395) - 1) * 100
        d5 = fee_res[(k, 5)]
        o, m, r = d5["older"][0], d5["middle"][0], d5["recent"][0]
        ddo, ddm, ddr = d5["older"][1], d5["middle"][1], d5["recent"][1]
        wdd = min(ddo, ddm, ddr)
        c5 = cagr_of(5)
        tot_to = sum(d5[w][2]["turnover"] for w in ("older", "middle", "recent"))
        tot_pf = sum(d5[w][2]["pnl"] + d5[w][2]["funding"] for w in ("older", "middle", "recent"))
        gmax = max(d5[w][2]["grossMax"] for w in ("older", "middle", "recent"))
        forced = sum(int(d5[w][2]["forced"]) for w in ("older", "middle", "recent"))
        dead = sum(int(d5[w][2]["dead"] >= 0) for w in ("older", "middle", "recent"))
        cf = float(np.mean([x[0] for x in meta_stats[k]]))
        tr_yr = sum(x[1] for x in meta_stats[k]) / (1395 / 365)
        ag = float(np.mean([x[2] for x in meta_stats[k]]))
        rows.append(dict(
            rule=k, cflat=round(cf, 1), tr_yr=int(round(tr_yr)), avg_g=round(ag, 2), gmax=round(gmax, 2),
            c0=round(cagr_of(0), 1), c2=round(cagr_of(2), 1), c5=round(c5, 1), c10=round(cagr_of(10), 1),
            older=round(o, 1), mid=round(m, 1), rec=round(r, 1),
            ddo=round(ddo, 1), ddm=round(ddm, 1), ddr=round(ddr, 1), wdd=round(wdd, 1),
            cal5=round(c5 / max(0.1, abs(wdd)), 2), be=round(tot_pf / max(1e-12, tot_to) * 1e4, 1),
            forced=forced, dead=dead,
        ))
    df = pd.DataFrame(rows).sort_values("cal5", ascending=False)
    df.to_csv(BASE / "vb_scan_2023_2026.csv", index=False)
    print(f"\n=== ALL {len(df)} CLASSIC VOLATILITY BREAKOUT STRATEGIES (2023-2026, ZERO ML/ROOM, SORTED BY 5bp CALMAR) ===")
    print(df.to_string(index=False))
    print(f"\nAll-3-pos @ 5bp: {int(((df.older>0)&(df.mid>0)&(df.rec>0)).sum())}/{len(df)} | Forced: {int(df.forced.sum())} | Dead: {int(df.dead.sum())}")


if __name__ == "__main__":
    main()
