"""Step 1: Exact 1-minute MAE/MFE & conditional E[remaining PnL] anatomy for rb_b4rm_48h_kel entries
on 2023-2026 (older, middle, recent — keeping 2022 strictly BLIND!).

For every non-overlapping rb_b4rm_48h_kel signal leg (up to 48h and 72h), measures:
- Raw signed price excursion: dir * (px / entry - 1) at 1m resolution (and 1h close)
- Vol-normalized excursion: raw / vol24h (where vol24h = std168(ret1h) * sqrt(24) at entry)
- MFE (max favorable), MAE (max adverse), time-to-MFE, time-to-MAE, final return, giveback
- Conditional E[remaining PnL to 48h] and P(finish > 0) after hitting -X% / -Xσ (SL thresholds)
- Conditional E[remaining PnL to 48h] and P(finish > +X) after hitting +X% / +Xσ (TP thresholds)
- Conditional E[remaining PnL to 48h] given sign/level at elapsed hour 6h, 12h, 24h, 36h (time-stops)
- Trailing pullback anatomy: once reaching +Aσ (or +A%), E[remaining] if dipping Bσ (or B%) from peak
"""
import gc, sys, time
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "swing-vol-burst-2026-12-18"))
import burst_risk_sized as brs
oos, soi, s, cs = brs.oos, brs.soi, brs.s, brs.cap_strict
COINS = soi.COINS


def get_signals_and_vol(first, z, b, pz, pb):
    n = len(z) - 1; warm = len(pb)
    z_all = np.concatenate((pz[:-1], z))
    t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8")
    t1 = t1[t1 >= 60]
    off = 336
    t1_all = np.arange(int(t1[0]) + warm - off * 60, int(t1[-1]) + warm + 1, 60, dtype="i8")
    st = int(t1_all[0]) - 59
    zb = z_all[st:st + len(t1_all) * 60].reshape(len(t1_all), 60, 6, 6)
    C = zb[:, -1, :, 3]; QV = zb[:, :, :, 5].sum(axis=1)

    r_all = oos.calc_risks_exact(z_all, t1_all)
    room_w = np.sign(np.round(r_all[off:, :, 0] - r_all[off:, :, 1], 10)).astype("i1")
    del z_all

    ret1 = np.vstack([np.zeros((1, 6)), C[1:] / C[:-1] - 1.0])
    ret4 = np.vstack([np.zeros((4, 6)), C[4:] / C[:-4] - 1.0])
    v1 = np.maximum(pd.DataFrame(ret1).rolling(168, min_periods=24).std().to_numpy(), 0.001)
    v24 = v1 * np.sqrt(24.0)
    z4 = ret4 / (v1 * 2.0)
    qv_med = pd.DataFrame(QV).rolling(168, min_periods=24).median().to_numpy()
    qv4_rat = pd.DataFrame(QV).rolling(4, min_periods=1).sum().to_numpy() / np.maximum(4.0 * qv_med, 1e-6)
    d4 = np.sign(ret4).astype("i1")
    b4_raw = np.where((np.abs(z4) > 2.0) & (qv4_rat > 2.0), d4, 0)[off:]
    trig = np.where(b4_raw == room_w, b4_raw, 0).astype("i1")
    return t1, trig, v24[off:]


def main():
    t0 = time.time()
    sl_pcts = [-1.5, -2.0, -3.0, -4.0, -5.0, -6.0, -8.0, -10.0, -12.0, -15.0]
    tp_pcts = [2.0, 3.0, 4.0, 6.0, 8.0, 10.0, 12.0, 15.0, 20.0]
    sl_sigs = [-0.5, -0.75, -1.0, -1.25, -1.5, -1.75, -2.0, -2.5, -3.0]
    tp_sigs = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0]

    sl_p_rem = {x: [] for x in sl_pcts}; tp_p_rem = {x: [] for x in tp_pcts}
    sl_s_rem = {x: [] for x in sl_sigs}; tp_s_rem = {x: [] for x in tp_sigs}
    sl_p_win = {x: [] for x in sl_pcts}; sl_s_win = {x: [] for x in sl_sigs}
    # 1h close check variants too (vs 1m high/low)
    sl_p_rem_1h = {x: [] for x in sl_pcts}; sl_s_rem_1h = {x: [] for x in sl_sigs}
    tp_p_rem_1h = {x: [] for x in tp_pcts}; tp_s_rem_1h = {x: [] for x in tp_sigs}

    # Trailing stop pullback after peak: (arm_pct, dd_pct) -> remaining PnL to 48h
    tsl_pairs_s = [(0.5, 0.5), (1.0, 0.5), (1.0, 0.75), (1.0, 1.0), (1.5, 0.75), (1.5, 1.0), (2.0, 1.0), (2.0, 1.5), (0.0, 1.0), (0.0, 1.5)]
    tsl_rem_s = {p: [] for p in tsl_pairs_s}

    leg_rows = []
    for w, first, z in s.accounts():
        n = len(z) - 1; b = s.tape(w, z); pz, pb, _ = cs.prefix(w, first, z)
        t1, trig, v24 = get_signals_and_vol(first, z, b, pz, pb)
        M = len(t1)
        for j, coin in enumerate(COINS):
            i = 0
            while i < M:
                d = int(trig[i, j])
                if d == 0:
                    i += 1; continue
                m0 = int(t1[i]) + 1  # lag=1 entry minute
                m48 = m0 + 48 * 60
                m72 = m0 + 72 * 60
                if m48 > n:
                    break
                ep = float(z[m0, j, 3])
                vv = float(v24[i, j])
                # 1m path [m0+1 .. m48]
                hi = z[m0 + 1 : m48 + 1, j, 1]
                lo = z[m0 + 1 : m48 + 1, j, 2]
                cl = z[m0 + 1 : m48 + 1, j, 3]
                if d == 1:
                    fav = (hi / ep - 1.0) * 100.0
                    adv = (lo / ep - 1.0) * 100.0
                    c_r = (cl / ep - 1.0) * 100.0
                else:
                    fav = (1.0 - lo / ep) * 100.0
                    adv = (1.0 - hi / ep) * 100.0
                    c_r = (1.0 - cl / ep) * 100.0
                ret48 = float(c_r[-1])
                ret72 = float(d * (z[m72, j, 3] / ep - 1.0) * 100.0) if m72 <= n else np.nan
                mfe_idx = int(np.argmax(fav)); mae_idx = int(np.argmin(adv))
                mfe48 = float(fav[mfe_idx]); mae48 = float(adv[mae_idx])
                mfe12 = float(fav[:720].max()); mae12 = float(adv[:720].min())
                mfe24 = float(fav[:1440].max()); mae24 = float(adv[:1440].min())
                r6 = float(c_r[359]); r12 = float(c_r[719]); r24 = float(c_r[1439]); r36 = float(c_r[2159])
                vv_p = vv * 100.0  # vol24h in %

                leg_rows.append(dict(
                    win=w, coin=coin, dir=d, m0=m0, vol24_pct=round(vv_p, 3),
                    mfe12=round(mfe12, 3), mae12=round(mae12, 3),
                    mfe24=round(mfe24, 3), mae24=round(mae24, 3),
                    mfe48=round(mfe48, 3), mae48=round(mae48, 3),
                    mfe_s=round(mfe48 / vv_p, 3), mae_s=round(mae48 / vv_p, 3),
                    t_mfe_h=round((mfe_idx + 1) / 60.0, 2), t_mae_h=round((mae_idx + 1) / 60.0, 2),
                    r6=round(r6, 3), r12=round(r12, 3), r24=round(r24, 3), r36=round(r36, 3),
                    r48=round(ret48, 3), r72=round(ret72, 3) if np.isfinite(ret72) else np.nan,
                    giveback=round(mfe48 - ret48, 3),
                ))

                # 1m conditional remaining PnL (ret48 - thresh) for SL/TP
                for x in sl_pcts:
                    if mae48 <= x:
                        sl_p_rem[x].append(ret48 - x); sl_p_win[x].append(ret48 > 0)
                for x in tp_pcts:
                    if mfe48 >= x:
                        tp_p_rem[x].append(ret48 - x)
                for x in sl_sigs:
                    xp = x * vv_p
                    if mae48 <= xp:
                        sl_s_rem[x].append(ret48 - xp); sl_s_win[x].append(ret48 > 0)
                for x in tp_sigs:
                    xp = x * vv_p
                    if mfe48 >= xp:
                        tp_s_rem[x].append(ret48 - xp)

                # 1h close conditional remaining PnL
                h_r = c_r[59::60]  # 48 hourly closes
                for x in sl_pcts:
                    hits = np.where(h_r <= x)[0]
                    if len(hits): sl_p_rem_1h[x].append(ret48 - float(h_r[hits[0]]))
                for x in tp_pcts:
                    hits = np.where(h_r >= x)[0]
                    if len(hits): tp_p_rem_1h[x].append(ret48 - float(h_r[hits[0]]))
                for x in sl_sigs:
                    hits = np.where(h_r <= x * vv_p)[0]
                    if len(hits): sl_s_rem_1h[x].append(ret48 - float(h_r[hits[0]]))
                for x in tp_sigs:
                    hits = np.where(h_r >= x * vv_p)[0]
                    if len(hits): tp_s_rem_1h[x].append(ret48 - float(h_r[hits[0]]))

                # Trailing stop on 1h close (in vol24h units)
                h_s = h_r / vv_p
                pk_s = np.maximum.accumulate(np.r_[0.0, h_s])[1:]
                for arm, dd in tsl_pairs_s:
                    hits = np.where((pk_s >= arm) & (h_s <= pk_s - dd))[0]
                    if len(hits):
                        tsl_rem_s[(arm, dd)].append(ret48 - float(h_r[hits[0]]))

                i += 48  # non-overlapping 48h hold (matches rb_b4rm_48h_kel)
        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)
        del z, b, pz, pb; gc.collect()

    df = pd.DataFrame(leg_rows)
    df.to_csv(BASE / "mae_mfe_legs.csv", index=False)
    wins = df[df.r48 > 0]; loss = df[df.r48 <= 0]
    print(f"\n=== TOTAL NON-OVERLAPPING 48h LEGS (2023-2026): n={len(df)} | Win={len(wins)} ({100*len(wins)/len(df):.1f}%) | Mean r48={df.r48.mean():+.2f}% | Med r48={df.r48.median():+.2f}% | Mean r72={df.r72.mean():+.2f}% ===")
    print(f"Entry vol24h: med={df.vol24_pct.median():.2f}%, mean={df.vol24_pct.mean():.2f}%, p25={df.vol24_pct.quantile(0.25):.2f}%, p75={df.vol24_pct.quantile(0.75):.2f}%")
    for lbl, sub in [("ALL   ", df), ("WINNERS", wins), ("LOSERS ", loss)]:
        print(f"  {lbl} (n={len(sub):4d}): MFE48 med={sub.mfe48.median():+5.2f}% (p75={sub.mfe48.quantile(0.75):+5.2f}%) | MAE48 med={sub.mae48.median():+6.2f}% (p25={sub.mae48.quantile(0.25):+6.2f}%, p10={sub.mae48.quantile(0.10):+6.2f}%) | giveback med={sub.giveback.median():+5.2f}% | t_MFE med={sub.t_mfe_h.median():4.1f}h | t_MAE med={sub.t_mae_h.median():4.1f}h")
    print("\n--- Vol-normalized (× vol24h) quantiles ---")
    for lbl, sub in [("WINNERS", wins), ("LOSERS ", loss)]:
        print(f"  {lbl}: MFE/σ med={sub.mfe_s.median():+4.2f} (p75={sub.mfe_s.quantile(0.75):+4.2f}, p90={sub.mfe_s.quantile(0.90):+4.2f}) | MAE/σ med={sub.mae_s.median():+5.2f} (p25={sub.mae_s.quantile(0.25):+5.2f}, p10={sub.mae_s.quantile(0.10):+5.2f})")

    print("\n--- STOP-LOSS EV: E[ret48 - hit] (NEGATIVE => cutting at SL SAVES money! POSITIVE => holding recovers!) ---")
    print("  Fixed % SL (1m H/L vs 1h close):")
    for x in sl_pcts:
        a = np.array(sl_p_rem[x]); b_ = np.array(sl_p_rem_1h[x]); wp = np.mean(sl_p_win[x])*100 if sl_p_win[x] else 0
        print(f"    SL {x:+5.1f}%: 1m n={len(a):4d} ({100*len(a)/len(df):4.1f}%) P(win48)={wp:4.1f}% E[rem]={a.mean():+6.2f}% | 1h n={len(b_):4d} E[rem]={b_.mean() if len(b_) else np.nan:+6.2f}%")
    print("  Vol-normalized σ SL (1m H/L vs 1h close):")
    for x in sl_sigs:
        a = np.array(sl_s_rem[x]); b_ = np.array(sl_s_rem_1h[x]); wp = np.mean(sl_s_win[x])*100 if sl_s_win[x] else 0
        print(f"    SL {x:+5.2f}σ: 1m n={len(a):4d} ({100*len(a)/len(df):4.1f}%) P(win48)={wp:4.1f}% E[rem]={a.mean():+6.2f}% | 1h n={len(b_):4d} E[rem]={b_.mean() if len(b_) else np.nan:+6.2f}%")

    print("\n--- TAKE-PROFIT EV: E[ret48 - hit] (NEGATIVE => taking TP LOCKS gain! POSITIVE => keep holding!) ---")
    print("  Fixed % TP (1m H/L vs 1h close):")
    for x in tp_pcts:
        a = np.array(tp_p_rem[x]); b_ = np.array(tp_p_rem_1h[x])
        print(f"    TP {x:+5.1f}%: 1m n={len(a):4d} ({100*len(a)/len(df):4.1f}%) E[rem]={a.mean():+6.2f}% | 1h n={len(b_):4d} E[rem]={b_.mean() if len(b_) else np.nan:+6.2f}%")
    print("  Vol-normalized σ TP (1m H/L vs 1h close):")
    for x in tp_sigs:
        a = np.array(tp_s_rem[x]); b_ = np.array(tp_s_rem_1h[x])
        print(f"    TP {x:+5.2f}σ: 1m n={len(a):4d} ({100*len(a)/len(df):4.1f}%) E[rem]={a.mean():+6.2f}% | 1h n={len(b_):4d} E[rem]={b_.mean() if len(b_) else np.nan:+6.2f}%")

    print("\n--- TRAILING STOP EV (1h close, σ units): E[ret48 - exit] (NEGATIVE => TSL SAVES money!) ---")
    for (arm, dd) in tsl_pairs_s:
        a = np.array(tsl_rem_s[(arm, dd)])
        print(f"    arm={arm:3.1f}σ, trail={dd:4.2f}σ: n={len(a):4d} ({100*len(a)/len(df):4.1f}%) E[rem]={a.mean():+6.2f}%")

    print("\n--- TIME-CHECK EV: E[ret48 - r_t] at elapsed hour t ---")
    for col in ["r6", "r12", "r24", "r36"]:
        los = df[df[col] < 0]; bigl = df[df[col] < -df.vol24_pct]; winn = df[df[col] >= 0]
        print(f"    {col:3s}: if <0 (n={len(los):4d}) E[rem]={(los.r48-los[col]).mean():+5.2f}% | if <-1σ (n={len(bigl):4d}) E[rem]={(bigl.r48-bigl[col]).mean():+5.2f}% | if >=0 (n={len(winn):4d}) E[rem]={(winn.r48-winn[col]).mean():+5.2f}%")


if __name__ == "__main__":
    main()
