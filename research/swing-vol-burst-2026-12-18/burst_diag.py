"""Step 1 diagnostic: Measure exact forward returns (+2h, +4h, +8h, +12h, +24h, +48h) in bps
for 1h (and 15m) short-burst volatility triggers across all 6 coins on 2023-2026 (2022 kept strictly blind!).
Also tests regime conditioning (unfiltered vs SMA7d vs 1D dboth vs room_4h).
"""
import gc, os, sys, time
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "swing-chop-engine-2026-12-18"))
import carry_blend as cb
soi = cb.soi; s = soi.s; cap_strict = soi.cap_strict; COINS = soi.COINS


def load_window_1h(w, first, z, b):
    """Build exact closed-1h OHLC, quoteVol, takerBuyRatio, vol, ATR, and room_4h/SMA7d/dboth on [0, n]."""
    n = len(z) - 1
    t1 = np.arange((-first) % 60, n - 50, 60, dtype="i8")  # leave 50m slack
    # Exact hourly OHLC & volume from minute-level z
    m_cnt = len(t1)
    # Build block edges: each bar i covers [t1[i]-59 .. t1[i]] (60 mins ending at t1[i])
    valid = t1 >= 60
    t1 = t1[valid]; m_cnt = len(t1)
    O = np.empty((m_cnt, 6)); H = np.empty((m_cnt, 6)); L = np.empty((m_cnt, 6)); C = np.empty((m_cnt, 6))
    QV = np.empty((m_cnt, 6)); BV = np.empty((m_cnt, 6)); SV = np.empty((m_cnt, 6))
    # Reshape contiguous 60-min slices starting at t1[0]-59
    st = int(t1[0]) - 59; en = st + m_cnt * 60
    assert en <= len(z) and np.all(np.diff(t1) == 60)
    zb = z[st:en].reshape(m_cnt, 60, 6, 6)
    O = zb[:, 0, :, 0]
    H = zb[:, :, :, 1].max(axis=1)
    L = zb[:, :, :, 2].min(axis=1)
    C = zb[:, -1, :, 3]
    QV = zb[:, :, :, 5].sum(axis=1)
    # Taker buy/sell base from b (b has len n, b[m-1] corresponds to z[m])
    bb = b[st - 1 : en - 1].reshape(m_cnt, 60, 6, 4)
    SV = bb[:, :, :, 0].sum(axis=1)
    BV = bb[:, :, :, 2].sum(axis=1)
    IMB = (BV - SV) / np.maximum(BV + SV, 1e-12)

    # Funding & room from travel/baskets (with 29d prefix so zero cold-start!)
    pz, pb, _ = cap_strict.prefix(w, first, z)
    sys.path.insert(0, str(BASE.parent / "swing-oos-2022-2026-12-18"))
    import oos_2022 as oos
    r1 = oos.calc_risks_exact(np.concatenate((pz[:-1], z)), t1 + len(pb))
    room = np.sign(np.round(r1[:, :, 0] - r1[:, :, 1], 10)).astype("i1")
    return t1, O, H, L, C, QV, IMB, room


def main():
    t0 = time.time()
    bt_full, CL_full, dboth_full, _, _, _, _, _ = soi.load_hourly()
    all_trigs = {}  # name -> list of arrays (N_events, len(horizons)) in bps
    horizons = [2, 4, 8, 12, 24, 48]

    for w, first, z in s.accounts():
        n = len(z) - 1; b = s.tape(w, z)
        t1, O, H, L, C, QV, IMB, room = load_window_1h(w, first, z, b)
        ix_f = bt_full.searchsorted(first + t1, "right") - 1
        dboth = dboth_full[ix_f]

        # Features (strictly causal)
        ret1 = np.vstack([np.zeros((1, 6)), C[1:] / C[:-1] - 1.0])
        ret4 = np.vstack([np.zeros((4, 6)), C[4:] / C[:-4] - 1.0])
        vol24 = pd.DataFrame(ret1).rolling(24).std().to_numpy()
        vol168 = pd.DataFrame(ret1).rolling(168).std().to_numpy()
        v1 = np.maximum(vol168, 0.001)  # 1h sigma baseline
        z1 = ret1 / v1
        z4 = ret4 / (v1 * 2.0)
        sqz_ratio = vol24 / np.maximum(vol168, 1e-6)
        rng = (H - L) / np.maximum(O, 1e-12)
        atr24 = pd.DataFrame(rng).rolling(24).mean().to_numpy()
        body = np.abs(C - O) / np.maximum(H - L, 1e-12)
        pos_in_bar = (C - L) / np.maximum(H - L, 1e-12)  # 1=close at high, 0=close at low
        qv_med = pd.DataFrame(QV).rolling(168).median().to_numpy()
        qv_rat = QV / np.maximum(qv_med, 1e-6)
        hi24 = pd.DataFrame(H).rolling(24).max().shift(1).to_numpy()
        lo24 = pd.DataFrame(L).rolling(24).min().shift(1).to_numpy()
        hi12 = pd.DataFrame(H).rolling(12).max().shift(1).to_numpy()
        lo12 = pd.DataFrame(L).rolling(12).min().shift(1).to_numpy()
        sma168 = pd.DataFrame(C).rolling(168).mean().to_numpy()
        sma7d_dir = np.where(C > sma168, 1, np.where(C < sma168, -1, 0)).astype("i1")
        imb4 = pd.DataFrame(IMB).rolling(4).mean().to_numpy()
        qv4_rat = pd.DataFrame(QV).rolling(4).sum().to_numpy() / np.maximum(4.0 * qv_med, 1e-6)
        # Bollinger width squeeze (24h std / 168h rolling 20th pct)
        bw24 = pd.DataFrame(C).rolling(24).std().to_numpy() / np.maximum(C, 1e-12)
        bw_q20 = pd.DataFrame(bw24).rolling(336).quantile(0.20).to_numpy()

        # Forward returns (bps)
        M = len(C)
        fwd = np.full((M, 6, len(horizons)), np.nan)
        for hi, h in enumerate(horizons):
            fwd[:-h, :, hi] = (C[h:] / C[:-h] - 1.0) * 1e4

        # Wait 168 bars warmup + 48 bars end
        ok = np.zeros((M, 6), dtype=bool); ok[336 : M - 48] = True
        d1 = np.sign(ret1).astype("i1")
        d4 = np.sign(ret4).astype("i1")
        strong_close = ((d1 > 0) & (pos_in_bar > 0.72)) | ((d1 < 0) & (pos_in_bar < 0.28))

        def rec(name, sig):
            sig_m = np.where(ok, sig, 0)
            ii, jj = np.nonzero(sig_m)
            if len(ii) == 0: return
            vals = fwd[ii, jj] * sig_m[ii, jj, None]
            all_trigs.setdefault(name, []).append(vals)

        # 1. Squeeze -> breakout
        sqz_brk15 = np.where((sqz_ratio < 0.75) & (np.abs(z1) > 1.5) & strong_close, d1, 0)
        sqz_brk20 = np.where((sqz_ratio < 0.75) & (np.abs(z1) > 2.0) & strong_close, d1, 0)
        sqz_don24 = np.where((sqz_ratio < 0.75) & (C > hi24), 1, np.where((sqz_ratio < 0.75) & (C < lo24), -1, 0))
        bw_don24 = np.where((bw24 < bw_q20) & (C > hi24), 1, np.where((bw24 < bw_q20) & (C < lo24), -1, 0))

        # 2. Volume surge + directional bar
        v_s3 = np.where((qv_rat > 3.0) & (np.abs(z1) > 1.5) & strong_close, d1, 0)
        v_s4 = np.where((qv_rat > 4.0) & (np.abs(z1) > 2.0) & strong_close, d1, 0)
        v_s5 = np.where((qv_rat > 5.0) & (np.abs(z1) > 2.0) & strong_close, d1, 0)

        # 3. Taker-flow imbalance burst
        fl_1h = np.where((qv_rat > 2.5) & (np.abs(IMB) > 0.30) & (np.sign(IMB) == d1), d1, 0)
        fl_4h = np.where((qv4_rat > 2.5) & (np.abs(imb4) > 0.25) & (np.sign(imb4) == d4), d4, 0)

        # 4. Range expansion + Donchian breakout
        re_12 = np.where((rng > 2.2 * atr24) & (body > 0.60) & ((C > hi12) | (C < lo12)), d1, 0)
        re_24 = np.where((rng > 2.5 * atr24) & (body > 0.60) & ((C > hi24) | (C < lo24)), d1, 0)

        # 5. Cross-coin synchronized burst (>= 4/6 or >= 5/6 coins > 1.5 sigma same dir)
        up_cnt = (z1 > 1.5).sum(axis=1, keepdims=True)
        dn_cnt = (z1 < -1.5).sum(axis=1, keepdims=True)
        sync4 = np.where(up_cnt >= 4, 1, np.where(dn_cnt >= 4, -1, 0)) * np.ones((1, 6), "i1")
        sync5 = np.where(up_cnt >= 5, 1, np.where(dn_cnt >= 5, -1, 0)) * np.ones((1, 6), "i1")
        # Sync burst + fade? Also check!
        # 6. BTC leads laggard altcoin
        btc_z = z1[:, 0:1]
        btc_lead = np.where((np.abs(btc_z) > 2.0) & (np.abs(z1) < 1.0), np.sign(btc_z), 0).astype("i1")
        btc_lead[:, 0] = 0

        # 7. Post-burst pullback continuation (burst 2-3h ago > 2 sigma, now tiny opposite bar)
        b_dir = np.where(np.abs(z1) > 2.0, d1, 0).astype("i1")
        b_prev2 = np.vstack([np.zeros((2, 6), "i1"), b_dir[:-2]])
        pb_cont = np.where((b_prev2 != 0) & (d1 == -b_prev2) & (np.abs(z1) < 0.8) & (qv_rat < 1.2), b_prev2, 0)

        # 8. Exhaustion fade (huge spike > 3 sigma + weak wick close OR vol > 5x)
        exh_fade = np.where((np.abs(z1) > 3.0) & (body < 0.35), -d1, 0)
        v_fade = np.where((qv_rat > 5.0) & (np.abs(z1) > 2.5), -d1, 0)
        sync5_fade = -sync5

        # 9. Strong 4h burst
        b4_20 = np.where((np.abs(z4) > 2.0) & (qv4_rat > 2.0), d4, 0)
        b4_25 = np.where((np.abs(z4) > 2.5) & (qv4_rat > 2.5), d4, 0)

        # 10. Plain 12h/24h Donchian entry
        don24 = np.where(C > hi24, 1, np.where(C < lo24, -1, 0))

        base_sigs = [
            ("sqz_brk15", sqz_brk15), ("sqz_brk20", sqz_brk20), ("sqz_don24", sqz_don24), ("bw_don24", bw_don24),
            ("vol_surge3", v_s3), ("vol_surge4", v_s4), ("vol_surge5", v_s5),
            ("flow_1h", fl_1h), ("flow_4h", fl_4h),
            ("rng_exp12", re_12), ("rng_exp24", re_24),
            ("sync4", sync4), ("sync5", sync5), ("sync5_fade", sync5_fade),
            ("btc_lead", btc_lead), ("pb_cont", pb_cont),
            ("exh_fade", exh_fade), ("vol_fade5", v_fade),
            ("burst4h_20", b4_20), ("burst4h_25", b4_25), ("don24", don24),
        ]
        for nm, sg in base_sigs:
            rec(nm, sg)
            rec(nm + "__sma7d", np.where(sg == sma7d_dir, sg, 0))
            rec(nm + "__dboth", np.where(sg == dboth, sg, 0))
            rec(nm + "__room", np.where(sg == room, sg, 0))
        del z, b; gc.collect()

    rows = []
    for nm, lst in all_trigs.items():
        mat = np.vstack(lst)
        n_ev = len(mat)
        if n_ev < 60: continue  # require enough events for statistical sanity
        r = dict(trigger=nm, n=n_ev, n_yr=round(n_ev / 3.82, 0))
        for hi, h in enumerate(horizons):
            v = mat[:, hi]
            r[f"m{h}h"] = round(float(v.mean()), 1)
        r["win24"] = round(float((mat[:, 4] > 0).mean() * 100), 1)
        r["t24"] = round(float(mat[:, 4].mean() / (mat[:, 4].std() / np.sqrt(n_ev))), 2)
        r["t48"] = round(float(mat[:, 5].mean() / (mat[:, 5].std() / np.sqrt(n_ev))), 2)
        rows.append(r)
    df = pd.DataFrame(rows)
    df.to_csv(BASE / "burst_diag.csv", index=False)
    print(f"=== TOP 25 TRIGGERS BY +24h MEAN BPS (2023-2026, n>=60; need >+10 bp to beat 5bp/side!) ===")
    print(df.sort_values("m24h", ascending=False).head(25).to_string(index=False))
    print(f"\n=== TOP 15 TRIGGERS BY +48h t-STAT (MOST STATISTICALLY SIGNIFICANT) ===")
    print(df.sort_values("t48", ascending=False).head(15).to_string(index=False))
    print(f"\n=== BOTTOM 10 (BEST IF FADING!) BY +24h MEAN BPS ===")
    print(df.sort_values("m24h", ascending=True).head(10).to_string(index=False))
    print(f"\nDone in {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
