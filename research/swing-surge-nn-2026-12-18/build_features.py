"""Surge/Purge Pattern & NN Classification — Step 1: Strictly Causal Feature & Label Builder.

Extracts 46 rich microstructure, volume, 1-minute taker order-flow (CVD), candle-shape,
VWAP, funding-rate, cross-coin, and regime features across all 6 perpetuals and all 5 years
(2022 + 2023-2024 + 2025 + 2026, true 29-day warmup, ZERO lookahead).

Builds & saves `dataset.npz` containing:
  - Task A (Event-level, on every completed 1h bar with `|z4| > 1.5` & `qv4_rat > 1.5`):
      Direction-aligned features (`d = sign(ret4)`), plus labels:
        y_ret48:  1 if next 48h return in direction d > +0.002 (covers 10 bp RT fee) else 0
        y_tb:     1 if +6% hit before -4% within 48h (1m-accurate) else 0 (excluding neither -> -1)
        y_tp8:    1 if +8% hit before 48h expires (1m-accurate) else 0
        ret48_d:  exact realized 48h return in direction d (for profit analysis)
        is_tp8:   1 if matches exact tp_8p_1m trigger (|z4|>2 & qr4>2 & d==room_1h)
  - Task B (Bar-level, every completed 4h bar, all 6 coins):
      Signed (non-direction-aligned) features for 3-class prediction of next 24h:
        y3: +1 if UP surge (>= +1.5*vol24) hits before DOWN (-1.5*vol24), -1 if DOWN first, 0 else.

Also prints a plain-English anatomy comparison of REAL surges vs FAKE-OUTS (univariate AUC & means).
"""
import gc, json, sys, time
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "swing-directionality-regime-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-hyperion-ma-align-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-burst-nochase-2026-12-18"))
import dir_scan as ds
import ma_align_scan as ms
import nc_oos as no
oos = no.oos; soi = no.soi; s = no.s; cs = no.cs
COINS = soi.COINS


def roll_sum(a, w):
    return pd.DataFrame(a).rolling(w, min_periods=1).sum().to_numpy()


def roll_mean(a, w):
    return pd.DataFrame(a).rolling(w, min_periods=max(1, w // 4)).mean().to_numpy()


def roll_std(a, w):
    return pd.DataFrame(a).rolling(w, min_periods=max(2, w // 4)).std().to_numpy()


def roll_med(a, w):
    return pd.DataFrame(a).rolling(w, min_periods=max(1, w // 4)).median().to_numpy()


def roll_max(a, w):
    return pd.DataFrame(a).rolling(w, min_periods=1).max().to_numpy()


def roll_min(a, w):
    return pd.DataFrame(a).rolling(w, min_periods=1).min().to_numpy()


def consec_same(sign_arr):
    """Count consecutive bars with same nonzero sign (signed: +k up, -k down)."""
    M, K = sign_arr.shape
    out = np.zeros((M, K), dtype="f8")
    for j in range(K):
        cur = 0
        for i in range(M):
            v = sign_arr[i, j]
            if v > 0: cur = cur + 1 if cur > 0 else 1
            elif v < 0: cur = cur - 1 if cur < 0 else -1
            else: cur = 0
            out[i, j] = cur
    return out


def extract_window(wk, first, z, b, pz, pb):
    n = len(z) - 1; warm = len(pb)
    z_all = np.concatenate((pz[:-1], z))
    b_all = np.concatenate((pb, b))

    # Align on UTC 1h grid with 672h (28d) warmup
    t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8"); t1 = t1[t1 >= 60]
    off1 = 672
    t1a = np.arange(int(t1[0]) + warm - off1 * 60, int(t1[-1]) + warm + 1, 60, dtype="i8")
    st1 = int(t1a[0]) - 59
    M = len(t1a)

    # Reshape 1m slices into (M, 60, 6, ...) for exact hourly & sub-hourly features
    # Note: z_all[m] is minute close at m; b_all[m-1] corresponds to minute bar ending at m
    zb = z_all[st1 : st1 + M * 60].reshape(M, 60, 6, 6)
    bb = b_all[st1 - 1 : st1 - 1 + M * 60].reshape(M, 60, 6, 4)

    O1 = zb[:, 0, :, 0]; H1 = zb[:, :, :, 1].max(axis=1); L1 = zb[:, :, :, 2].min(axis=1); C1 = zb[:, -1, :, 3]
    QV1 = zb[:, :, :, 5].sum(axis=1)
    # Funding rate (z col 4 is per-unit USD funding at 8h marks; divide by close for rate)
    F1_raw = zb[:, :, :, 4].sum(axis=1)
    F1_bp = F1_raw / np.maximum(C1, 1e-12) * 1e4  # in basis points

    # Exact 1m taker buy & sell quote volume from b_all: [sq, spx, bq, bpx]
    sqv_m = bb[:, :, :, 0] * bb[:, :, :, 1]
    bqv_m = bb[:, :, :, 2] * bb[:, :, :, 3]
    tqv_m = sqv_m + bqv_m
    BQV1 = bqv_m.sum(axis=1); SQV1 = sqv_m.sum(axis=1); TQV1 = np.maximum(BQV1 + SQV1, 1e-6)
    # Last 15m and 5m slices inside each closed 1h bar
    O15 = zb[:, 45, :, 0]; H15 = zb[:, 45:, :, 1].max(axis=1); L15 = zb[:, 45:, :, 2].min(axis=1)
    C15 = C1; C15_prev = zb[:, 44, :, 3]
    QV15 = zb[:, 45:, :, 5].sum(axis=1)
    QV15_4 = zb[:, :, :, 5].reshape(M, 4, 15, 6).sum(axis=2)  # 4 x 15m quote vols per hour
    BQV15 = bqv_m[:, 45:].sum(axis=1); SQV15 = sqv_m[:, 45:].sum(axis=1)
    BQV5 = bqv_m[:, 55:].sum(axis=1); SQV5 = sqv_m[:, 55:].sum(axis=1)
    C5_prev = zb[:, 54, :, 3]

    # 5m path travel inside each hour (for 4h straightness / efficiency)
    c5_in = zb[:, 4::5, :, 3]  # (M, 12, 6)
    c5_flat = c5_in.reshape(M * 12, 6)
    trav1_5m = np.abs(np.diff(c5_flat, axis=0, prepend=c5_flat[:1])).reshape(M, 12, 6).sum(axis=1)

    # 15m closes inside each hour for reversal count
    c15_in = zb[:, 14::15, :, 3]  # (M, 4, 6)
    c15_o = zb[:, 0::15, :, 0]
    up15_cnt = (c15_in > c15_o).sum(axis=1).astype("f8")
    dn15_cnt = (c15_in < c15_o).sum(axis=1).astype("f8")

    # Typical-price * vol for VWAP
    PV1 = ((H1 + L1 + C1) / 3.0) * QV1
    del zb, bb, sqv_m, bqv_m, tqv_m

    # Exact room_1h & baskets.risks on t1a
    r1_all = oos.calc_risks_exact(z_all, t1a)
    # 4h & 1d OHLC for Choppiness & Hyperion regime
    t4, t4a, o4, h4, l4, c4, _ = ds.resample_ohlc(z_all, first, n, warm, 240, 168)
    _, _, chop4_r = ds.calc_adx_chop(h4, l4, c4, 14)
    sc1_168 = ds.hyperion_trend_score(C1, 168)
    del z_all, b_all

    # --- Basic returns & vol ---
    def lret(k):
        a = np.zeros_like(C1); a[k:] = C1[k:] / C1[:-k] - 1.0; return a
    r1 = lret(1); r4 = lret(4); r12 = lret(12); r24 = lret(24); r168 = lret(168)
    r15 = C1 / np.maximum(C15_prev, 1e-12) - 1.0
    r5 = C1 / np.maximum(C5_prev, 1e-12) - 1.0
    v1 = np.maximum(roll_std(r1, 168), 0.001)
    v24 = np.maximum(v1 * np.sqrt(24.0), 0.005)
    v1_24 = np.maximum(roll_std(r1, 24), 0.001)
    # Pre-surge volatility (4h..28h ago vs 7d)
    v_pre_ratio = np.vstack([np.ones((4, 6)), v1_24[:-4] / v1[:-4]])

    z5 = r5 / (v1 / np.sqrt(12.0))
    z15 = r15 / (v1 / 2.0)
    z1 = r1 / v1
    z4 = r4 / (v1 * 2.0)
    z12 = r12 / (v1 * np.sqrt(12.0))
    z24 = r24 / v24

    # --- 1. Candle shape (15m, 1h, 4h) ---
    rng15 = np.maximum(H15 - L15, 1e-12)
    clv15 = (C15 - L15) / rng15 * 2.0 - 1.0  # -1..+1
    body15 = (C15 - O15) / rng15              # -1..+1
    rng1 = np.maximum(H1 - L1, 1e-12)
    clv1 = (C1 - L1) / rng1 * 2.0 - 1.0
    body1 = (C1 - O1) / rng1
    uwick1 = (H1 - np.maximum(O1, C1)) / rng1
    lwick1 = (np.minimum(O1, C1) - L1) / rng1
    H4r = roll_max(H1, 4); L4r = roll_min(L1, 4); O4r = np.vstack([O1[:3], O1[:-3]])
    rng4 = np.maximum(H4r - L4r, 1e-12)
    clv4 = (C1 - L4r) / rng4 * 2.0 - 1.0
    body4 = (C1 - O4r) / rng4
    uwick4 = (H4r - np.maximum(O4r, C1)) / rng4
    lwick4 = (np.minimum(O4r, C1) - L4r) / rng4
    rng4_z = (rng4 / C1) / (v1 * 2.0)
    rng_pre24 = roll_mean(rng1 / C1, 24)
    rng_pre_rat = np.vstack([np.ones((4, 6)), rng_pre24[:-4] / np.maximum(v1[:-4], 0.001)])

    # --- 2. Order flow / CVD (taker buy - sell) / total ---
    ofi5 = (BQV5 - SQV5) / np.maximum(BQV5 + SQV5, 1e-6)
    ofi15 = (BQV15 - SQV15) / np.maximum(BQV15 + SQV15, 1e-6)
    ofi1 = (BQV1 - SQV1) / TQV1
    ofi4 = (roll_sum(BQV1, 4) - roll_sum(SQV1, 4)) / np.maximum(roll_sum(BQV1 + SQV1, 4), 1e-6)
    ofi24 = (roll_sum(BQV1, 24) - roll_sum(SQV1, 24)) / np.maximum(roll_sum(BQV1 + SQV1, 24), 1e-6)
    ofi_acc = ofi1 - ofi4  # accelerating or fading flow inside the 4h surge!
    ofi_acc15 = ofi15 - ofi1

    # --- 3. Volume patterns ---
    qm1 = np.maximum(roll_med(QV1, 168), 1e-6)
    qr15 = np.log1p(np.clip(QV15 / (qm1 / 4.0), 0.0, 50.0))
    qr1 = np.log1p(np.clip(QV1 / qm1, 0.0, 50.0))
    qv4 = roll_sum(QV1, 4)
    qr4_raw = qv4 / (4.0 * qm1)
    qr4 = np.log1p(np.clip(qr4_raw, 0.0, 50.0))
    qr24_pre = np.vstack([np.zeros((4, 6)), np.log1p(np.clip(roll_sum(QV1, 24)[:-4] / (24.0 * qm1[:-4]), 0.0, 50.0))])
    # Volume concentration: max 15m bar inside last 4h / total 4h vol (high = climax spike, low = steady)
    max15_1h = QV15_4.max(axis=1)
    vol_conc = roll_max(max15_1h, 4) / np.maximum(qv4, 1e-6)
    # Volume ramp: last 1h / avg 4h (is volume still surging or dying?)
    vol_ramp = QV1 / np.maximum(qv4 / 4.0, 1e-6)

    # --- 4. Path & extension ---
    ema12 = ms.ema(C1, 12); ema48 = ms.ema(C1, 48)
    sma7d = ms.sma(C1, 168); sma16d = ms.sma(C1, 384); sma28d = ms.sma(C1, 672)
    ext48 = (C1 / np.maximum(ema48, 1e-12) - 1.0) / v24
    ext168 = (C1 / np.maximum(sma7d, 1e-12) - 1.0) / (v24 * np.sqrt(7.0))
    h7d = roll_max(H1, 168); l7d = roll_min(L1, 168)
    pos7d = (C1 - l7d) / np.maximum(h7d - l7d, 1e-12) * 2.0 - 1.0  # -1..+1
    # 4h & 24h efficiency (straightness)
    eff4 = (C1 - np.vstack([C1[:4], C1[:-4]])) / np.maximum(roll_sum(trav1_5m, 4), 1e-12)
    eff24 = (C1 - np.vstack([C1[:24], C1[:-24]])) / np.maximum(roll_sum(trav1_5m, 24), 1e-12)
    # Consecutive 1h & 15m up-minus-down inside 4h
    cs1h = np.clip(consec_same(np.sign(r1)), -8, 8) / 8.0
    net15_4h = (roll_sum(up15_cnt, 4) - roll_sum(dn15_cnt, 4)) / 16.0  # -1..+1
    # VWAP distance
    vwap4 = roll_sum(PV1, 4) / np.maximum(qv4, 1e-6)
    vwap24 = roll_sum(PV1, 24) / np.maximum(roll_sum(QV1, 24), 1e-6)
    d_vwap4 = (C1 / np.maximum(vwap4, 1e-12) - 1.0) / v1
    d_vwap24 = (C1 / np.maximum(vwap24, 1e-12) - 1.0) / v24
    # Prior 24h return BEFORE this 4h burst (is it a continuation or reversal?)
    r24_pre = np.vstack([np.zeros((4, 6)), r24[:-4]]) / v24

    # --- 5. Funding rate ---
    f_last = pd.DataFrame(np.where(F1_bp != 0, F1_bp, np.nan)).ffill().fillna(0.0).to_numpy()
    f_3d = roll_sum(F1_bp, 72)

    # --- 6. Cross-coin & regime ---
    btc_z4 = np.repeat(z4[:, 0:1], 6, axis=1)
    btc_ofi4 = np.repeat(ofi4[:, 0:1], 6, axis=1)
    med_r4 = np.median(r4, axis=1, keepdims=True)
    med_r24 = np.median(r24, axis=1, keepdims=True)
    rs4 = (r4 - med_r4) / (v1 * 2.0)
    rs24 = (r24 - med_r24) / v24
    burst_sgn = np.where((np.abs(z4) > 1.5) & (qr4_raw > 1.5), np.sign(r4), 0.0)
    n_burst_up = (burst_sgn > 0).sum(axis=1, keepdims=True)
    n_burst_dn = (burst_sgn < 0).sum(axis=1, keepdims=True)
    n_burst_net = (n_burst_up - n_burst_dn) / 6.0 * np.ones((1, 6))

    room_raw = r1_all[:, :, 0] - r1_all[:, :, 1]
    room_sgn = np.sign(np.round(room_raw, 10))
    mas = [ema12, ema48, sma7d, sma16d, sma28d]
    rscore = np.zeros_like(C1)
    for im in range(5):
        for jm in range(im + 1, 5):
            rscore += np.where(mas[im] > mas[jm], 1.0, np.where(mas[im] < mas[jm], -1.0, 0.0))
    rscore /= 10.0

    # Map chop4 onto t1a
    ix4 = np.clip(t4a.searchsorted(t1a, "right") - 1, 0, len(t4a) - 1)
    chop4 = chop4_r[ix4]

    # Time of day / weekend (broadcast)
    ts_utc_m = (first - warm) + t1a
    hod = (ts_utc_m // 60) % 24
    dow = (ts_utc_m // 1440 + 3) % 7  # 1970-01-01 was Thursday (3)
    sin_h = np.repeat(np.sin(2 * np.pi * hod / 24.0)[:, None], 6, axis=1)
    cos_h = np.repeat(np.cos(2 * np.pi * hod / 24.0)[:, None], 6, axis=1)
    is_wknd = np.repeat((dow >= 5).astype("f8")[:, None], 6, axis=1)

    # Assemble signed feature dictionary (for Task B, or multiplied by d for Task A!)
    # Split into directional (flip sign when shorting) and unsigned (same sign for long & short)
    dir_feats = [
        ("z5", z5), ("z15", z15), ("z1", z1), ("z4", z4), ("z12", z12), ("z24", z24),
        ("r24_pre", r24_pre), ("clv15", clv15), ("body15", body15), ("clv1", clv1), ("body1", body1),
        ("clv4", clv4), ("body4", body4), ("wick_asym1", lwick1 - uwick1), ("wick_asym4", lwick4 - uwick4),
        ("ofi5", ofi5), ("ofi15", ofi15), ("ofi1", ofi1), ("ofi4", ofi4), ("ofi24", ofi24),
        ("ofi_acc", ofi_acc), ("ofi_acc15", ofi_acc15),
        ("ext48", ext48), ("ext168", ext168), ("pos7d", pos7d),
        ("eff4", eff4), ("eff24", eff24), ("cs1h", cs1h), ("net15_4h", net15_4h),
        ("d_vwap4", d_vwap4), ("d_vwap24", d_vwap24),
        ("f_last", f_last), ("f_3d", f_3d),
        ("btc_z4", btc_z4), ("btc_ofi4", btc_ofi4), ("rs4", rs4), ("rs24", rs24),
        ("n_burst_net", n_burst_net), ("room_raw", room_raw), ("rscore", rscore),
        ("ht168", np.nan_to_num(sc1_168, nan=0.0)),
    ]
    undir_feats = [
        ("qr15", qr15), ("qr1", qr1), ("qr4", qr4), ("qr24_pre", qr24_pre),
        ("vol_conc", vol_conc), ("vol_ramp", vol_ramp),
        ("rng4_z", rng4_z), ("v_pre_rat", v_pre_ratio), ("rng_pre_rat", rng_pre_rat),
        ("chop4", np.nan_to_num(chop4, nan=50.0)),
        ("v1_ann", v1 * np.sqrt(8760.0)),
        ("sin_h", sin_h), ("cos_h", cos_h), ("is_wknd", is_wknd),
    ]
    fnames = [k for k, _ in dir_feats] + [k for k, _ in undir_feats]
    n_dir = len(dir_feats)

    X_dir = np.stack([np.nan_to_num(a[off1:], nan=0.0, posinf=0.0, neginf=0.0) for _, a in dir_feats], axis=-1)
    X_und = np.stack([np.nan_to_num(a[off1:], nan=0.0, posinf=0.0, neginf=0.0) for _, a in undir_feats], axis=-1)
    Mw = len(t1)

    # --- Task A: Candidate bursts (|z4| > 1.5 & qr4_raw > 1.5) ---
    z4w = z4[off1:]; qr4w = qr4_raw[off1:]; r4w = r4[off1:]; rmsw = room_sgn[off1:]
    cand_d = np.where((np.abs(z4w) > 1.5) & (qr4w > 1.5), np.sign(r4w), 0).astype("i1")
    ci, cj = np.where(cand_d != 0)
    # Require full 48h future inside window for label
    cl_m = z[:, :, 3]
    Xa, da, ya_r48, ya_tb, ya_tp8, ra_48, isa_tp8, ta_m, ja_c = [], [], [], [], [], [], [], [], []
    for i, j in zip(ci, cj):
        m0 = int(t1[i])
        if m0 + 48 * 60 >= len(cl_m): continue
        d = int(cand_d[i, j])
        ep = float(cl_m[m0, j])
        seg = cl_m[m0 + 1 : m0 + 48 * 60 + 1, j]
        r_seg = (seg / ep - 1.0) * d
        r48_v = float(r_seg[-1])
        h_up6 = np.where(r_seg >= 0.06)[0]
        h_dn4 = np.where(r_seg <= -0.04)[0]
        h_up8 = np.where(r_seg >= 0.08)[0]
        if len(h_up6) and (not len(h_dn4) or h_up6[0] < h_dn4[0]):
            tb = 1
        elif len(h_dn4) and (not len(h_up6) or h_dn4[0] < h_up6[0]):
            tb = 0
        else:
            tb = -1
        fx = np.concatenate([X_dir[i, j] * d, X_und[i, j]])
        Xa.append(fx); da.append(d); ya_r48.append(1 if r48_v > 0.002 else 0)
        ya_tb.append(tb); ya_tp8.append(1 if len(h_up8) > 0 else 0); ra_48.append(r48_v)
        isa_tp8.append(1 if (abs(z4w[i, j]) > 2.0 and qr4w[i, j] > 2.0 and d == rmsw[i, j]) else 0)
        ta_m.append(m0); ja_c.append(j)

    # --- Task B: Every 4h bar (3-class next 24h: +1 UP >= 1.5*v24 before DOWN, -1 DOWN first, 0 else) ---
    v24w = v24[off1:]
    Xb, yb3, tb_m, jb_c = [], [], [], []
    for i in range(0, Mw, 4):
        m0 = int(t1[i])
        if m0 + 24 * 60 >= len(cl_m): continue
        for j in range(6):
            ep = float(cl_m[m0, j]); thr = max(0.025, 1.25 * float(v24w[i, j]))
            seg = cl_m[m0 + 1 : m0 + 24 * 60 + 1, j] / ep - 1.0
            hu = np.where(seg >= thr)[0]; hd = np.where(seg <= -thr)[0]
            if len(hu) and (not len(hd) or hu[0] < hd[0]): y3 = 1
            elif len(hd) and (not len(hu) or hd[0] < hu[0]): y3 = -1
            else: y3 = 0
            Xb.append(np.concatenate([X_dir[i, j], X_und[i, j]]))
            yb3.append(y3); tb_m.append(m0); jb_c.append(j)

    abs_a = np.array(ta_m, dtype="i8") + first
    abs_b = np.array(tb_m, dtype="i8") + first
    return dict(
        fnames=fnames,
        Xa=np.array(Xa, dtype="f4"), da=np.array(da, dtype="i1"),
        ya_r48=np.array(ya_r48, dtype="i1"), ya_tb=np.array(ya_tb, dtype="i1"),
        ya_tp8=np.array(ya_tp8, dtype="i1"), ra_48=np.array(ra_48, dtype="f4"),
        isa_tp8=np.array(isa_tp8, dtype="i1"), ta_m=np.array(ta_m, dtype="i8"),
        ja_c=np.array(ja_c, dtype="i1"), abs_a=abs_a,
        Xb=np.array(Xb, dtype="f4"), yb3=np.array(yb3, dtype="i1"),
        tb_m=np.array(tb_m, dtype="i8"), jb_c=np.array(jb_c, dtype="i1"), abs_b=abs_b,
        # Also save per-window dense 1h timestamps & exact cand trigger + risks for fast sim
        t1=t1, first=np.int64(first),
    )


def main():
    t0 = time.time()
    parts = {}
    f22, z22, b22, _, pz22, pb22 = oos.load_archive_slice("2022-01-01", 365, 29)
    parts["oos22"] = extract_window("oos22", f22, z22, b22, pz22, pb22)
    print(f"oos22: TaskA={len(parts['oos22']['Xa'])} (tp8={parts['oos22']['isa_tp8'].sum()}) TaskB={len(parts['oos22']['Xb'])} ({time.time()-t0:.1f}s)", flush=True)
    del z22, b22, pz22, pb22; gc.collect()

    for w, first, z in s.accounts():
        b = s.tape(w, z); pz, pb, _ = cs.prefix(w, first, z)
        parts[w] = extract_window(w, first, z, b, pz, pb)
        print(f"{w}: TaskA={len(parts[w]['Xa'])} (tp8={parts[w]['isa_tp8'].sum()}) TaskB={len(parts[w]['Xb'])} ({time.time()-t0:.1f}s)", flush=True)
        del z, b, pz, pb; gc.collect()

    fnames = parts["oos22"]["fnames"]
    (BASE / "fnames.json").write_text(json.dumps(fnames))
    pack = {}
    for wk, d in parts.items():
        for k, v in d.items():
            if k == "fnames": continue
            pack[f"{wk}__{k}"] = v
    np.savez_compressed(BASE / "dataset.npz", **pack)
    print(f"Saved dataset.npz ({(BASE/'dataset.npz').stat().st_size/1e6:.1f} MB) with {len(fnames)} features in {time.time()-t0:.1f}s", flush=True)

    # Print univariate surge-vs-fakeout anatomy on 2022-2025 (strictly before 2026!)
    Xa = np.vstack([parts[w]["Xa"] for w in ("oos22", "older", "middle")])
    ya = np.concatenate([parts[w]["ya_r48"] for w in ("oos22", "older", "middle")])
    ytb = np.concatenate([parts[w]["ya_tb"] for w in ("oos22", "older", "middle")])
    print(f"\n=== SURGE/PURGE ANATOMY (2022-2025, N={len(Xa):,}, win48={ya.mean()*100:.1f}%, tb_valid={(ytb>=0).sum():,} win={ytb[ytb>=0].mean()*100:.1f}%) ===")
    rows = []
    for fi, fn in enumerate(fnames):
        col = Xa[:, fi]
        auc = roc_auc_score(ya, col)
        m1, m0 = col[ya == 1].mean(), col[ya == 0].mean()
        rows.append((abs(auc - 0.5), auc, fn, m1, m0))
    rows.sort(reverse=True)
    for _, auc, fn, m1, m0 in rows[:20]:
        print(f"  {fn:14s}: AUC={auc:.4f} ({'HIGHER=REAL' if auc>0.5 else 'LOWER =REAL'})  real={m1:+.3f}  fake={m0:+.3f}")


if __name__ == "__main__":
    main()
