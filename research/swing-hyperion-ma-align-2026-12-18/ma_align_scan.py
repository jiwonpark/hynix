"""Hyperion MA-Alignment Research — Phase 1: Dev Scan (2023–2026 ONLY, blind 2022 untouched!).

Tests all 3 exact Hyperion MA-alignment families from hynix (plus chart ribbon & burst gates):
  A. Hyperion MA Stack (MA7 / MA24 / MA60 strict order: P > MA7 > MA24 > MA60) — TREND-FOLLOWING
     - 15m, 1h, 4h single TF; 5m+1h, 15m+1h, 1h+4h, 1h+1d, 4h+1d dual TF
     - Exits: hold while intact, opposite stack (`ma_stack_opposite_only`), MA7/MA24 cross, 48h/72h hold
  B. Hyperion MA Stack — CONTRARIAN / DIP-BUY (exact Tab 3/5 `evaluate_ma_stack_signals` mode)
     - Buy bearish stack, short bullish stack; with/without stretch >= 0.3% / 2.0%, MA diff hook
  C. Hyperion Tab 12 MTF Alignment (close vs SMA20/EMA20 across 3 timeframes)
     - Exact 5m+1h+1d (all 6 coins), 15m+1h+1d, 1h+4h+1d (exit on fast flip, 4h flip, or opposite)
  D. Chart Ribbon Alignment (EMA12 / EMA48 / SMA7d / SMA16d — the exact chart MAs)
     - 3-MA, 4-MA, price+3-MA, and continuous pairwise alignment score (0 ML)
  E. Hyperion Macro MA Slope (`hourly_macro_alignment` MA60 rising/falling) & Burst Gates
     - Standalone slopes (1h, 4h, 1h+4h, EMA60 12-bar slope)
     - `baskets.risks * kelly` sized stack/ribbon + `tp_8p_1m` gated by MA alignment
"""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "swing-burst-nochase-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-final-suite-2026-12-18"))
import nc_oos as no
import new_ideas as ni
br = no.br; oos = no.oos; soi = no.soi; s = no.s; cs = no.cs
COINS = soi.COINS


def sma(a, w):
    return pd.DataFrame(a).rolling(w, min_periods=w).mean().to_numpy()


def ema(a, w):
    return pd.DataFrame(a).ewm(span=w, adjust=False, min_periods=w).mean().to_numpy()


def stack_dir(c, m1, m2, m3, require_price=True):
    """Strict MA ordering: +1 bullish, -1 bearish, 0 mixed."""
    if require_price:
        up = (c > m1) & (m1 > m2) & (m2 > m3)
        dn = (c < m1) & (m1 < m2) & (m2 < m3)
    else:
        up = (m1 > m2) & (m2 > m3)
        dn = (m1 < m2) & (m2 < m3)
    return np.where(up, 1, np.where(dn, -1, 0)).astype("i1")


def ma_diff_hook(m_fast, m_slow, min_bars=2):
    """Exact Hyperion `check_ma_diff_hook`: +1 entry hook (neg diff turning up after >=min_bars),
    -1 exit hook (pos diff turning down after >=min_bars).
    """
    d = m_fast - m_slow
    M, K = d.shape
    out = np.zeros((M, K), dtype="i1")
    for j in range(K):
        dj = d[:, j]
        neg_s = 0; pos_s = 0
        for i in range(1, M):
            v0 = dj[i]; v1 = dj[i - 1]
            if not (np.isfinite(v0) and np.isfinite(v1)):
                neg_s = 0; pos_s = 0; continue
            if v0 > v1 and v1 < 0 and neg_s >= min_bars:
                out[i, j] = 1
            elif v0 < v1 and v1 > 0 and pos_s >= min_bars:
                out[i, j] = -1
            if v0 < v1 and v0 < 0:
                neg_s += 1
            else:
                neg_s = 0
            if v0 > v1 and v0 > 0:
                pos_s += 1
            else:
                pos_s = 0
    return out


def state_hold(entry_sig, exit_mask_long, exit_mask_short, allow_flip=True):
    """Position-independent state machine driven only by signals (no account PnL/margin).
    Returns directional state matrix in {-1, 0, +1}.
    """
    M, K = entry_sig.shape
    st = np.zeros((M, K), dtype="i1")
    for j in range(K):
        cur = 0
        for i in range(M):
            e = int(entry_sig[i, j])
            if cur == 1:
                if allow_flip and e == -1:
                    cur = -1
                elif exit_mask_long[i, j]:
                    cur = 0
            elif cur == -1:
                if allow_flip and e == 1:
                    cur = 1
                elif exit_mask_short[i, j]:
                    cur = 0
            else:
                if e != 0:
                    cur = e
            st[i, j] = cur
    return st


def state_opp(sig):
    """Hold last nonzero signal until opposite signal arrives."""
    df = pd.DataFrame(sig.astype("f8")).replace(0.0, np.nan).ffill().fillna(0.0)
    return df.to_numpy().astype("i1")


def resample_close(z_all, first, n, warm, step_m, warm_bars):
    """Strictly causal completed bar closes on UTC-aligned `step_m`-minute grid."""
    t_rel = np.arange((-first) % step_m, n - 6, step_m, dtype="i8")
    t_rel = t_rel[t_rel >= step_m]
    t_all = np.arange(int(t_rel[0]) + warm - warm_bars * step_m, int(t_rel[-1]) + warm + 1, step_m, dtype="i8")
    # Clamp if warmup slightly shorter than requested
    ok = t_all >= (step_m - 1)
    if not np.all(ok):
        t_all = t_all[ok]
        warm_bars = len(t_all) - len(t_rel)
    c_all = z_all[t_all, :, 3]
    return t_rel, t_all, warm_bars, c_all


def causal_map(t_src_all, arr_src, t_dst_rel, warm):
    """Map latest completed source bar (t_src <= t_dst) causally onto destination grid."""
    ix = t_src_all.searchsorted(t_dst_rel + warm, "right") - 1
    out = np.zeros((len(t_dst_rel),) + arr_src.shape[1:], dtype=arr_src.dtype)
    ok = ix >= 0
    out[ok] = arr_src[ix[ok]]
    return out


def size_invvol(state, vol, gross=1.5, cap=2.5):
    """Inverse-vol sizing locked at entry (sparse event-only, no hourly drift rebal!)."""
    iv = 1.0 / np.maximum(vol, 1e-4)
    iv_norm = iv / np.maximum(iv.sum(axis=1, keepdims=True), 1e-12) * gross
    chg = np.zeros_like(state, dtype=bool)
    chg[0] = True
    chg[1:] = state[1:] != state[:-1]
    w = np.where(chg, state.astype("f8") * iv_norm, np.nan)
    w = pd.DataFrame(w).ffill().fillna(0.0).to_numpy()
    return soi.cap_gross(w, cap)


def size_eq_locked(state, w_per_coin=0.25, cap=2.5):
    """Equal weight per coin locked at entry (zero drift rebalancing)."""
    return soi.cap_gross(state.astype("f8") * w_per_coin, cap)


def size_kelly_locked(state, r_long, r_short, kel, mult=1.2, cap=2.5):
    """Lock baskets.risks * kelly at entry (no drift rebal while held)."""
    chg = np.zeros_like(state, dtype=bool)
    chg[0] = True
    chg[1:] = state[1:] != state[:-1]
    val = np.where(state > 0, r_long * mult * kel[:, None],
          np.where(state < 0, -r_short * mult * kel[:, None], 0.0))
    w = np.where(chg, val, np.nan)
    w = pd.DataFrame(w).ffill().fillna(0.0).to_numpy()
    return soi.cap_gross(w, cap)


def hold_fixed(ts, trig, wmag, hold_bars, z=None, tp_pct=None, cap=2.5):
    """Sparse fixed-horizon hold (optional TP) locked at entry. Safe at i == M - 1."""
    M = len(ts); n = len(z) - 1 if z is not None else int(ts[-1]) + 60
    events = {}
    def add_ev(m, j, w):
        if m >= n - 1: return
        d = events.get(m)
        if d is None: events[m] = {j: w}
        else: d[j] = w
    cl = z[:, :, 3] if z is not None else None
    for j in range(6):
        i = 0
        while i < M - 1:
            d = int(trig[i, j])
            if d == 0: i += 1; continue
            w0 = float(wmag[i, j])
            if w0 <= 0: i += 1; continue
            m0 = int(ts[i]); ep = float(cl[m0, j]) if cl is not None else 1.0
            add_ev(m0, j, d * w0)
            end_i = min(M - 1, i + hold_bars)
            exit_i = end_i
            if tp_pct is not None and cl is not None:
                for k in range(i + 1, end_i + 1):
                    mk = int(ts[k])
                    rv = (cl[mk, j] / ep - 1.0) if d == 1 else (1.0 - cl[mk, j] / ep)
                    if rv >= tp_pct:
                        exit_i = k; break
            add_ev(int(ts[exit_i]), j, 0.0)
            i = max(i + 1, exit_i)
    if not events:
        return ts[:1].copy(), np.zeros((1, 6), dtype="f8")
    t_out = np.array(sorted(events.keys()), dtype="i8")
    h = np.zeros((len(t_out), 6), dtype="f8"); cur = np.zeros(6, dtype="f8")
    for idx, m in enumerate(t_out):
        for j, w in events[int(m)].items(): cur[j] = w
        h[idx] = cur
    return t_out, np.ascontiguousarray(soi.cap_gross(h, cap))


def build_ma_align_rules(first, z, b, pz, pb, full_set=True):
    n = len(z) - 1; warm = len(pb)
    z_all = np.concatenate((pz[:-1], z))

    # Build multi-timeframe completed closes (all fit cleanly inside 29-day warmup!)
    t5, t5a, o5, c5 = resample_close(z_all, first, n, warm, 5, 288)        # 1d warm for 5m
    t15, t15a, o15, c15 = resample_close(z_all, first, n, warm, 15, 192)   # 2d warm for 15m
    t1, t1a, o1, c1 = resample_close(z_all, first, n, warm, 60, 672)       # 28d warm for 1h
    t4, t4a, o4, c4 = resample_close(z_all, first, n, warm, 240, 168)      # 28d warm for 4h
    td, tda, od, cd = resample_close(z_all, first, n, warm, 1440, 28)      # 28d warm for 1d

    # Exact room_1h & baskets.risks on t1a (for Family E comparison only)
    r1_all = oos.calc_risks_exact(z_all, t1a)
    # 4h burst trigger (for Family E gate comparison)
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
    v1w = v1[o1:]
    v5w = causal_map(t1a, v1, t5, warm)
    v15w = causal_map(t1a, v1, t15, warm)
    v4w = causal_map(t1a, v1, t4, warm)

    # Burst trigger (same as tp_8p_1m)
    ret4 = np.vstack([np.zeros((4, 6)), c1[4:] / c1[:-4] - 1.0])
    z4 = ret4 / (v1 * 2.0)
    qm1 = pd.DataFrame(qv1).rolling(168, min_periods=24).median().to_numpy()
    qr4 = pd.DataFrame(qv1).rolling(4, min_periods=1).sum().to_numpy() / np.maximum(4.0 * qm1, 1e-6)
    burst_raw = np.where((np.abs(z4) > 2.0) & (qr4 > 2.0), np.sign(ret4), 0)[o1:].astype("i1")

    # ---- Compute MAs per timeframe ----
    # 5m
    s5_7, s5_20, s5_24, s5_60 = sma(c5, 7), sma(c5, 20), sma(c5, 24), sma(c5, 60)
    st5 = stack_dir(c5, s5_7, s5_24, s5_60)
    a5_20 = np.where(c5 > s5_20, 1, np.where(c5 < s5_20, -1, 0)).astype("i1")

    # 15m
    s15_7, s15_20, s15_24, s15_60 = sma(c15, 7), sma(c15, 20), sma(c15, 24), sma(c15, 60)
    st15 = stack_dir(c15, s15_7, s15_24, s15_60)
    a15_20 = np.where(c15 > s15_20, 1, np.where(c15 < s15_20, -1, 0)).astype("i1")

    # 1h
    s1_7, s1_20, s1_24, s1_60 = sma(c1, 7), sma(c1, 20), sma(c1, 24), sma(c1, 60)
    e1_7, e1_12, e1_20, e1_24, e1_48, e1_60 = ema(c1, 7), ema(c1, 12), ema(c1, 20), ema(c1, 24), ema(c1, 48), ema(c1, 60)
    s1_7d, s1_16d, s1_28d = sma(c1, 168), sma(c1, 384), sma(c1, 672)
    st1_s = stack_dir(c1, s1_7, s1_24, s1_60)
    st1_e = stack_dir(c1, e1_7, e1_24, e1_60)
    a1_20s = np.where(c1 > s1_20, 1, np.where(c1 < s1_20, -1, 0)).astype("i1")
    a1_20e = np.where(c1 > e1_20, 1, np.where(c1 < e1_20, -1, 0)).astype("i1")
    sl1_60 = np.zeros_like(st1_s)
    sl1_60[1:] = np.where(s1_60[1:] > s1_60[:-1], 1, np.where(s1_60[1:] < s1_60[:-1], -1, 0))
    sl1_e60_12 = np.zeros_like(st1_s)
    sl1_e60_12[12:] = np.where(e1_60[12:] > e1_60[:-12], 1, np.where(e1_60[12:] < e1_60[:-12], -1, 0))
    str1_60 = np.abs(c1 - s1_60) / np.maximum(s1_60, 1e-12)
    hk1 = ma_diff_hook(s1_7, s1_24, 2)

    # 4h
    s4_7, s4_20, s4_24, s4_60 = sma(c4, 7), sma(c4, 20), sma(c4, 24), sma(c4, 60)
    e4_7, e4_20, e4_24, e4_60 = ema(c4, 7), ema(c4, 20), ema(c4, 24), ema(c4, 60)
    st4_s = stack_dir(c4, s4_7, s4_24, s4_60)
    st4_e = stack_dir(c4, e4_7, e4_24, e4_60)
    a4_20s = np.where(c4 > s4_20, 1, np.where(c4 < s4_20, -1, 0)).astype("i1")
    a4_20e = np.where(c4 > e4_20, 1, np.where(c4 < e4_20, -1, 0)).astype("i1")
    sl4_60 = np.zeros_like(st4_s)
    sl4_60[1:] = np.where(s4_60[1:] > s4_60[:-1], 1, np.where(s4_60[1:] < s4_60[:-1], -1, 0))

    # 1d (fits inside 28d warmup!)
    sd_5, sd_12, sd_20, sd_24 = sma(cd, 5), sma(cd, 12), sma(cd, 20), sma(cd, 24)
    ed_20 = ema(cd, 20)
    std_s = stack_dir(cd, sd_5, sd_12, sd_24)
    ad_20s = np.where(cd > sd_20, 1, np.where(cd < sd_20, -1, 0)).astype("i1")
    ad_20e = np.where(cd > ed_20, 1, np.where(cd < ed_20, -1, 0)).astype("i1")

    # Helper to align higher TF onto lower TF
    def m(src_t, src_a, dst_t):
        return causal_map(src_t, src_a, dst_t, warm)

    st5_w = st5[o5:]; a5_w = a5_20[o5:]
    st15_w = st15[o15:]; a15_w = a15_20[o15:]
    st1_sw = st1_s[o1:]; st1_ew = st1_e[o1:]; a1_sw = a1_20s[o1:]; a1_ew = a1_20e[o1:]
    sl1_w = sl1_60[o1:]; sl1e_w = sl1_e60_12[o1:]; str1_w = str1_60[o1:]; hk1_w = hk1[o1:]
    st4_sw = st4_s[o4:]; st4_ew = st4_e[o4:]; a4_sw = a4_20s[o4:]
    s1_7w, s1_24w = s1_7[o1:], s1_24[o1:]
    s4_7w, s4_24w = s4_7[o4:], s4_24[o4:]

    # Mapped higher TFs
    st1_on_5 = m(t1a, st1_s, t5); a1_on_5 = m(t1a, a1_20s, t5); ad_on_5 = m(tda, ad_20s, t5)
    st1_on_15 = m(t1a, st1_s, t15); a1_on_15 = m(t1a, a1_20s, t15); ad_on_15 = m(tda, ad_20s, t15)
    st4_on_1 = m(t4a, st4_s, t1); st4e_on_1 = m(t4a, st4_e, t1)
    a4_on_1 = m(t4a, a4_20s, t1); a4e_on_1 = m(t4a, a4_20e, t1)
    sl4_on_1 = m(t4a, sl4_60, t1)
    std_on_1 = m(tda, std_s, t1); ad_on_1 = m(tda, ad_20s, t1); ade_on_1 = m(tda, ad_20e, t1)
    std_on_4 = m(tda, std_s, t4)

    # Chart ribbons on 1h
    rib3 = stack_dir(c1, e1_12, e1_48, s1_7d, require_price=False)[o1:]
    rib3p = stack_dir(c1, e1_12, e1_48, s1_7d, require_price=True)[o1:]
    rib4 = np.where((e1_12 > e1_48) & (e1_48 > s1_7d) & (s1_7d > s1_16d), 1,
           np.where((e1_12 < e1_48) & (e1_48 < s1_7d) & (s1_7d < s1_16d), -1, 0))[o1:].astype("i1")
    rib5 = np.where((e1_12 > e1_48) & (e1_48 > s1_7d) & (s1_7d > s1_16d) & (s1_16d > s1_28d), 1,
           np.where((e1_12 < e1_48) & (e1_48 < s1_7d) & (s1_7d < s1_16d) & (s1_16d < s1_28d), -1, 0))[o1:].astype("i1")
    # Continuous pairwise ribbon alignment score across [EMA12, EMA48, SMA7d, SMA16d, SMA28d] (10 pairs)
    mas = [e1_12[o1:], e1_48[o1:], s1_7d[o1:], s1_16d[o1:], s1_28d[o1:]]
    rscore = np.zeros_like(c1[o1:], dtype="f8")
    for i_m in range(len(mas)):
        for j_m in range(i_m + 1, len(mas)):
            rscore += np.where(mas[i_m] > mas[j_m], 1.0, np.where(mas[i_m] < mas[j_m], -1.0, 0.0))
    rscore /= 10.0
    # Quantize to 0.2 steps to keep sparse
    rscore_q = np.round(rscore * 5.0) / 5.0

    # Cross-sectionally aligned ribbon (dollar-neutral: sum(w) == 0!)
    rscore_mn = ni.cs_top_bot(rscore, 1.5, 2, 24)
    # Multi-TF MA alignment score (-1..+1) on 1h for market-neutral
    mtf_sc = (st1_sw + st4_on_1 + std_on_1 + rib3 + rib4).astype("f8") / 5.0
    mtf_mn = ni.cs_top_bot(mtf_sc, 1.5, 2, 48)

    # Helper to wrap sparse weight matrix
    def sp(ts, state, vol, gross=1.5):
        return ni.to_sparse(ts, size_invvol(state, vol, gross=gross, cap=2.5), n, cap=2.5)

    def sp_w(ts, w):
        return ni.to_sparse(ts, w, n, cap=2.5)

    # Dual-TF strict stack
    d_5_1 = np.where((st5_w != 0) & (st5_w == st1_on_5), st5_w, 0).astype("i1")
    d_15_1 = np.where((st15_w != 0) & (st15_w == st1_on_15), st15_w, 0).astype("i1")
    d_1_4 = np.where((st1_sw != 0) & (st1_sw == st4_on_1), st1_sw, 0).astype("i1")
    d_1_4e = np.where((st1_ew != 0) & (st1_ew == st4e_on_1), st1_ew, 0).astype("i1")
    d_1_d = np.where((st1_sw != 0) & (st1_sw == std_on_1), st1_sw, 0).astype("i1")
    d_4_d = np.where((st4_sw != 0) & (st4_sw == std_on_4), st4_sw, 0).astype("i1")

    # Tab 12 MTF 3-TF alignment
    m_5_1_d = np.where((a5_w != 0) & (a5_w == a1_on_5) & (a5_w == ad_on_5), a5_w, 0).astype("i1")
    m_15_1_d = np.where((a15_w != 0) & (a15_w == a1_on_15) & (a15_w == ad_on_15), a15_w, 0).astype("i1")
    m_1_4_d = np.where((a1_sw != 0) & (a1_sw == a4_on_1) & (a1_sw == ad_on_1), a1_sw, 0).astype("i1")
    m_1_4_de = np.where((a1_ew != 0) & (a1_ew == a4e_on_1) & (a1_ew == ade_on_1), a1_ew, 0).astype("i1")

    # Inv-vol magnitude on 1h for fixed-hold rules
    iv1 = 1.0 / np.maximum(v1w, 1e-4)
    iv1_m = iv1 / np.maximum(iv1.sum(axis=1, keepdims=True), 1e-12) * 1.5
    kel_m_l = r1_l * 2.5 * kel1[:, None]
    kel_m_s = r1_s * 2.5 * kel1[:, None]

    out = {
        # ---- A. Hyperion MA Stack (7/24/60) — TREND-FOLLOWING ----
        "ms_1h_hold":      sp(t1, st1_sw, v1w),
        "ms_1h_ema_hold":  sp(t1, st1_ew, v1w),
        "ms_1h_opp":       sp(t1, state_opp(st1_sw), v1w),
        "ms_1h_x724":      sp(t1, state_hold(st1_sw, s1_7w <= s1_24w, s1_7w >= s1_24w), v1w),
        "ms_4h_hold":      sp(t4, st4_sw, v4w),
        "ms_4h_opp":       sp(t4, state_opp(st4_sw), v4w),
        "ms_4h_x724":      sp(t4, state_hold(st4_sw, s4_7w <= s4_24w, s4_7w >= s4_24w), v4w),
        "ms_15m_opp":      sp(t15, state_opp(st15_w), v15w),
        "ms_5m1h_hold":    sp(t5, d_5_1, v5w),
        "ms_5m1h_opp":     sp(t5, state_opp(d_5_1), v5w),
        "ms_15m1h_opp":    sp(t15, state_opp(d_15_1), v15w),
        "ms_1h4h_hold":    sp(t1, d_1_4, v1w),
        "ms_1h4h_opp":     sp(t1, state_opp(d_1_4), v1w),
        "ms_1h4h_ema_opp": sp(t1, state_opp(d_1_4e), v1w),
        "ms_1h4h_x724":    sp(t1, state_hold(d_1_4, s1_7w <= s1_24w, s1_7w >= s1_24w), v1w),
        "ms_1h1d_hold":    sp(t1, d_1_d, v1w),
        "ms_1h1d_opp":     sp(t1, state_opp(d_1_d), v1w),
        "ms_4h1d_hold":    sp(t4, d_4_d, v4w),
        "ms_4h1d_opp":     sp(t4, state_opp(d_4_d), v4w),
        "ms_1h4h_48h":     hold_fixed(t1, d_1_4, iv1_m, 48, z=z),
        "ms_1h4h_72h":     hold_fixed(t1, d_1_4, iv1_m, 72, z=z),
        "ms_1h_hook_48h":  hold_fixed(t1, np.where(st1_sw == hk1_w, st1_sw, 0).astype("i1"), iv1_m, 48, z=z),

        # ---- B. Hyperion MA Stack — CONTRARIAN / DIP-BUY (exact Tab 3/5 mode!) ----
        "dip_5m1h_opp":    sp(t5, state_opp(-d_5_1), v5w),
        "dip_15m1h_opp":   sp(t15, state_opp(-d_15_1), v15w),
        "dip_1h_x724":     sp(t1, state_hold(-st1_sw, s1_7w >= s1_24w, s1_7w <= s1_24w), v1w),
        "dip_1h_opp":      sp(t1, state_opp(-st1_sw), v1w),
        "dip_1h_str2_x":   sp(t1, state_hold(np.where(str1_w >= 0.02, -st1_sw, 0).astype("i1"),
                                             s1_7w >= s1_24w, s1_7w <= s1_24w), v1w),
        "dip_1h_hook_x":   sp(t1, state_hold(np.where(-st1_sw == hk1_w, -st1_sw, 0).astype("i1"),
                                             s1_7w >= s1_24w, s1_7w <= s1_24w), v1w),
        "dip_4h_x724":     sp(t4, state_hold(-st4_sw, s4_7w >= s4_24w, s4_7w <= s4_24w), v4w),
        "dip_4h_opp":      sp(t4, state_opp(-st4_sw), v4w),

        # ---- C. Hyperion Tab 12 MTF Alignment (close vs SMA20/EMA20 across 3 TFs) ----
        "mtf_5m1h1d_tab12": sp(t5, state_hold(m_5_1_d, a5_w != 1, a5_w != -1), v5w),
        "mtf_15m1h1d":      sp(t15, state_hold(m_15_1_d, a15_w != 1, a15_w != -1), v15w),
        "mtf_1h4h1d_sma":   sp(t1, state_hold(m_1_4_d, a1_sw != 1, a1_sw != -1), v1w),
        "mtf_1h4h1d_ema":   sp(t1, state_hold(m_1_4_de, a1_ew != 1, a1_ew != -1), v1w),
        "mtf_1h4h1d_x4h":   sp(t1, state_hold(m_1_4_d, a4_on_1 != 1, a4_on_1 != -1), v1w),
        "mtf_1h4h1d_opp":   sp(t1, state_opp(m_1_4_d), v1w),

        # ---- D. Chart Ribbon Alignment (EMA12 / EMA48 / SMA7d / SMA16d / SMA28d) ----
        "rib3_hold":       sp(t1, rib3, v1w),
        "rib3_opp":        sp(t1, state_opp(rib3), v1w),
        "rib3p_hold":      sp(t1, rib3p, v1w),
        "rib4_hold":       sp(t1, rib4, v1w),
        "rib4_opp":        sp(t1, state_opp(rib4), v1w),
        "rib5_hold":       sp(t1, rib5, v1w),
        "rib_cont_iv":     sp_w(t1, size_invvol(np.round(rscore * 5.0).astype("i1"), v1w, gross=0.30)),
        "rib_mn_24h":      sp_w(t1, rscore_mn),
        "mtf_mn_48h":      sp_w(t1, mtf_mn),

        # ---- E. Hyperion Macro MA Slope + Kelly Sizing + Burst Gates ----
        "slope_1h_60":     sp(t1, sl1_w, v1w),
        "slope_1h_e60_12": sp(t1, sl1e_w, v1w),
        "slope_4h_60":     sp(t4, sl4_60[o4:], v4w),
        "slope_1h4h":      sp(t1, np.where(sl1_w == sl4_on_1, sl1_w, 0).astype("i1"), v1w),
        "ms_1h_sl4_opp":   sp(t1, state_opp(np.where(st1_sw == sl4_on_1, st1_sw, 0).astype("i1")), v1w),
        "rib3_kel":        sp_w(t1, size_kelly_locked(rib3, r1_l, r1_s, kel1, mult=1.2)),
        "rib4_kel":        sp_w(t1, size_kelly_locked(rib4, r1_l, r1_s, kel1, mult=1.5)),
        "ms_1h4h_kel":     sp_w(t1, size_kelly_locked(state_opp(d_1_4), r1_l, r1_s, kel1, mult=1.2)),
        "mtf_1h4h1d_kel":  sp_w(t1, size_kelly_locked(state_opp(m_1_4_d), r1_l, r1_s, kel1, mult=1.2)),
        "rib3_room_kel":   sp_w(t1, size_kelly_locked(np.where(rib3 == room1, rib3, 0).astype("i1"), r1_l, r1_s, kel1, mult=1.5)),
        "rib4_room_kel":   sp_w(t1, size_kelly_locked(np.where(rib4 == room1, rib4, 0).astype("i1"), r1_l, r1_s, kel1, mult=1.8)),
        "ms_1h4h_room_k":  sp_w(t1, size_kelly_locked(np.where(d_1_4 == room1, d_1_4, 0).astype("i1"), r1_l, r1_s, kel1, mult=1.8)),
        "mtf_1h4h1d_rm_k": sp_w(t1, size_kelly_locked(np.where(m_1_4_d == room1, m_1_4_d, 0).astype("i1"), r1_l, r1_s, kel1, mult=1.8)),
        # Burst sniper gated by MA alignment (instead of room_1h, or + room_1h)
        "b4_gate_mtf":     hold_fixed(t1, np.where(burst_raw == m_1_4_d, burst_raw, 0).astype("i1"),
                                      np.where(burst_raw > 0, kel_m_l, kel_m_s), 48, z=z, tp_pct=0.08),
        "b4_gate_rib3":    hold_fixed(t1, np.where(burst_raw == rib3, burst_raw, 0).astype("i1"),
                                      np.where(burst_raw > 0, kel_m_l, kel_m_s), 48, z=z, tp_pct=0.08),
        "b4_gate_ms4h":    hold_fixed(t1, np.where(burst_raw == st4_on_1, burst_raw, 0).astype("i1"),
                                      np.where(burst_raw > 0, kel_m_l, kel_m_s), 48, z=z, tp_pct=0.08),
        "b4_rm_and_rib3":  hold_fixed(t1, np.where((burst_raw == room1) & (burst_raw == rib3), burst_raw, 0).astype("i1"),
                                      np.where(burst_raw > 0, kel_m_l, kel_m_s), 48, z=z, tp_pct=0.08),
        "b4_rm_and_sl4":   hold_fixed(t1, np.where((burst_raw == room1) & (burst_raw == sl4_on_1), burst_raw, 0).astype("i1"),
                                      np.where(burst_raw > 0, kel_m_l, kel_m_s), 48, z=z, tp_pct=0.08),
    }
    return t1, out


def main():
    t0 = time.time()
    _, _, _, slip = s.cases["base"]
    all_res = {}; meta = {}
    keys = None

    # DEV ONLY: 2023-2026 (older, middle, recent). Blind 2022 stays untouched!
    for w, first, z in s.accounts():
        mark = s.prices(w, len(z) - 1); b = s.tape(w, z)
        pz, pb, _ = cs.prefix(w, first, z)
        tb = time.time()
        t1, wp = build_ma_align_rules(first, z, b, pz, pb)
        _, wp_nc, _ = no.build_frozen_nc(first, z, b, pz, pb)
        wp["_tp8"] = wp_nc["tp_8p_1m"]
        wp["_kel"] = wp_nc["kelly_p20"]
        print(f"DEV {w} built {len(wp)} rules in {time.time()-tb:.1f}s (max ev={max(len(v[0]) for v in wp.values())})", flush=True)
        if keys is None: keys = list(wp.keys())
        t_day = np.arange(0, len(z), 1440, dtype="i8")

        def run_one(k):
            ts, h = wp[k]
            out = {}
            for fbp in [5]:
                eq, st = br.exec_fee(z, ts, h, mark, b, 25, fbp, lag=1, slip=slip)
                y23 = float((eq[365*1440]/eq[0]-1)*100) if w == "older" else np.nan
                y24 = float((eq[-1]/eq[365*1440]-1)*100) if w == "older" else np.nan
                out[fbp] = (float((eq[-1]/1000-1)*100), float(st["stressDD"]), st, eq[t_day], y23, y24)
            sg = np.sign(h)
            entries = int(((sg[1:] != 0) & (sg[1:] != sg[:-1])).sum()) + int((sg[0] != 0).sum())
            return k, out, entries

        with ThreadPoolExecutor(max_workers=6) as pool:
            done_c = 0
            for k, out, ent in pool.map(run_one, keys):
                all_res.setdefault(w, {})[k] = out
                meta.setdefault(k, []).append(ent)
                done_c += 1
                if done_c % 15 == 0 or done_c == len(keys):
                    print(f"  DEV {w} {done_c}/{len(keys)} ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b, pz, pb, wp; gc.collect()

    def dret(k, fbp=5):
        return np.concatenate([all_res[w][k][fbp][3][1:] / all_res[w][k][fbp][3][:-1] - 1.0 for w in ("older", "middle", "recent")])
    rt = dret("_tp8"); rk = dret("_kel")

    # Dev span: older(730) + middle(365) + recent(300) = 1395 days
    dev_days = 1395.0
    rows = []
    for k in keys:
        if k.startswith("_"): continue
        def cagr_d(fbp):
            p = 1.0
            for w in ("older", "middle", "recent"):
                p *= max(1e-6, 1.0 + all_res[w][k][fbp][0] / 100.0)
            return (p ** (365.0 / dev_days) - 1.0) * 100.0
        d5 = {w: all_res[w][k][5] for w in ("older", "middle", "recent")}
        c5 = cagr_d(5)
        wdd = min(d5[w][1] for w in d5)
        tot_to = sum(d5[w][2]["turnover"] for w in d5)
        tot_pf = sum(d5[w][2]["pnl"] + d5[w][2]["funding"] for w in d5)
        # Fast fee-adjusted 2bp estimate (exact 0/2/5/10bp run in OOS phase)
        c2 = c5 + (tot_to * 3e-4 / (dev_days / 365.0)) * 0.1
        gm = max(d5[w][2]["grossMax"] for w in d5)
        forced = sum(int(d5[w][2].get("forced", 0)) for w in d5)
        dead = sum(int(d5[w][2].get("dead", 0)) for w in d5)
        tr_yr = sum(meta[k]) / (dev_days / 365.0)
        dr = dret(k)
        ct = float(np.corrcoef(dr, rt)[0, 1]) if dr.std() > 1e-12 else 0.0
        ck = float(np.corrcoef(dr, rk)[0, 1]) if dr.std() > 1e-12 else 0.0
        yrs = [d5["older"][4], d5["older"][5], d5["middle"][0], d5["recent"][0]]
        npos = sum(1 for y in yrs if y > 0)
        rows.append(dict(
            rule=k, tr_yr=int(round(tr_yr)), gmax=round(gm, 2),
            c2=round(c2, 1), c5=round(c5, 1),
            y23=round(yrs[0], 1), y24=round(yrs[1], 1), y25=round(yrs[2], 1), y26=round(yrs[3], 1),
            pos4=f"{npos}/4", wdd=round(wdd, 1), cal=round(c5 / max(0.1, abs(wdd)), 2),
            be_bp=round(tot_pf / max(1e-12, tot_to) * 1e4, 1),
            c_tp8=round(ct, 2), c_kel=round(ck, 2), frc=forced, dead=dead,
        ))
    df = pd.DataFrame(rows).sort_values("cal", ascending=False)
    df.to_csv(BASE / "dev_scan_63.csv", index=False)
    print(f"\n=== HYPERION MA-ALIGNMENT DEV SCAN ({len(df)} rules, 2023-2026 ONLY, 2022 BLIND!) ===")
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
