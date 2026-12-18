"""Deep-dive into vt65_100x's exact concentrated drawdown periods: coin, engine (room vs endpoint), & regime anatomy."""
import sys, time
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "swing-5x-unified-2026-12-18"))
import s5x_run as s5x
soi = s5x.soi; s = soi.s; cap_strict = soi.cap_strict; soi3 = s5x.soi3; COINS = soi.COINS


def main():
    t0 = time.time()
    bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12 = soi.load_hourly()

    # Efficiency ratio (Kaufman ER = |close_t - close_{t-N}| / sum(|diff|)) — 0=pure chop, 1=pure trend
    dcl = np.abs(np.diff(CL, axis=0, prepend=CL[:1]))
    def calc_er(win):
        net = np.abs(CL - np.roll(CL, win, axis=0)); net[:win] = 0.0
        tot = pd.DataFrame(dcl).rolling(win, min_periods=1).sum().to_numpy()
        return net / np.maximum(tot, 1e-12)
    er24 = calc_er(24).mean(axis=1)
    er72 = calc_er(72).mean(axis=1)
    er168 = calc_er(168).mean(axis=1)
    er336 = calc_er(336).mean(axis=1)

    # 7d & 30d BTC return
    btc = CL[:, 0]
    btc_r7 = np.zeros_like(btc); btc_r7[168:] = btc[168:] / btc[:-168] - 1.0
    btc_r30 = np.zeros_like(btc); btc_r30[720:] = btc[720:] / btc[:-720] - 1.0

    # Cross-coin 7d average pairwise correlation
    lrets = pd.DataFrame(np.diff(np.log(CL), axis=0, prepend=np.log(CL[:1])), columns=COINS)
    # Fast proxy: variance of equal-weight portfolio / average coin variance (1/6 = 0 corr, 1 = corr 1)
    ew_var = lrets.mean(axis=1).rolling(168).var().to_numpy()
    mean_var = lrets.rolling(168).var().mean(axis=1).to_numpy()
    absorb = ew_var / np.maximum(mean_var, 1e-12)  # absorption ratio proxy

    all_days = []
    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z)
        t4, r4, v4 = cap_strict.sample(w, first, z, b, False)
        h_end4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "endpoint", "risk", "wait"))
        ix4_1 = bt.searchsorted(first + t4, "right") - 1
        z24_4 = z24h[ix4_1]
        va4_avg = np.maximum(0.15, vol_ann[ix4_1]).mean(axis=1)
        rm4_s = v4["room"][:, :, 1].astype("i1")
        nc4_rm = np.where(np.isfinite(z24_4) & ((rm4_s * z24_4) > 1.0), 0, rm4_s)
        h_rm4 = soi3.wait_schedule_cont(rm4_s, r4, 6, allowed=nc4_rm, clip_mult=1.5)
        cap = lambda x, c=4.0: soi.cap_gross(x, c)
        h_orth = cap(h_rm4 + h_end4, 4.5)
        vt_m = np.clip(0.65 / va4_avg, 0.25, 1.5)[:, None]
        h_vt65 = cap(h_orth * vt_m, 4.0)
        h_rm_vt = cap(h_rm4 * vt_m, 4.0)
        h_en_vt = cap(h_end4 * vt_m, 4.0)

        eq, stats, tr = soi.execute_any(z, t4, h_vt65, mark, b, 25, "base", log=True)
        eq_rm, _, _ = soi.execute_any(z, t4, h_rm_vt, mark, b, 25, "base", log=False)
        eq_en, _, _ = soi.execute_any(z, t4, h_en_vt, mark, b, 25, "base", log=False)

        t_day = np.arange(0, n + 1, 1440, dtype="i8")
        eq_d = eq[t_day]; pk_d = np.maximum.accumulate(eq_d); dd_d = (eq_d / pk_d - 1.0) * 100.0
        eq_rm_d = eq_rm[t_day]; eq_en_d = eq_en[t_day]
        held_d = tr[np.maximum(0, t_day - 1), :6] * s.bounds[:, 0]
        px_d = z[t_day, :, 3]
        wt_d = (held_d * px_d) / np.maximum(1.0, eq_d[:, None])

        # Find worst 3 DD episodes in this window
        eps = []
        i = 0; m = len(dd_d)
        while i < m:
            if dd_d[i] < 0:
                pk_i = max(0, i - 1); j = i
                while j < m and dd_d[j] < 0: j += 1
                tr_i = pk_i + int(np.argmin(dd_d[pk_i:j]))
                rec_i = j if j < m else -1
                eps.append((float(dd_d[tr_i]), pk_i, tr_i, rec_i))
                i = j
            else:
                i += 1
        eps.sort()
        fmt = lambda d: pd.Timestamp((first + int(d) * 1440 + 540) * 60, unit="s").strftime("%Y-%m-%d")
        print(f"\n=== {w.upper()} (stressDD={stats['stressDD']:.2f}%, net={(eq[-1]/1000-1)*100:+.1f}%) ===")
        for depth, a_i, b_i, r_i in eps[:3]:
            ix_s = bt.searchsorted(first + int(t_day[a_i]), "right") - 1
            ix_e = bt.searchsorted(first + int(t_day[b_i]), "right") - 1
            rm_r = (eq_rm_d[b_i] / eq_rm_d[a_i] - 1.0) * 100.0
            en_r = (eq_en_d[b_i] / eq_en_d[a_i] - 1.0) * 100.0
            # Coin contribs
            cc = {}
            for cj, c in enumerate(COINS):
                rc = px_d[a_i+1:b_i+1, cj] / px_d[a_i:b_i, cj] - 1.0 if b_i > a_i else np.zeros(0)
                cc[c] = round(float((wt_d[a_i:b_i, cj] * rc).sum()) * 100.0, 1)
            net_wt = wt_d[a_i:b_i+1].sum(axis=1).mean()
            gr_wt = np.abs(wt_d[a_i:b_i+1]).sum(axis=1)
            print(f"  DD {depth:6.2f}% | {fmt(a_i)} -> {fmt(b_i)} ({b_i-a_i:3d}d) rec={fmt(r_i) if r_i>=0 else 'unrec'} ({(r_i-a_i) if r_i>=0 else m-1-a_i}d)")
            print(f"     Engines: RoomVT={rm_r:+.1f}%  EndVT={en_r:+.1f}% | Gross avg={gr_wt.mean():.2f}x max={gr_wt.max():.2f}x | NetWt={net_wt:+.2f}x")
            print(f"     Market @peak: BTC_7d={btc_r7[ix_s]*100:+.1f}% BTC_30d={btc_r30[ix_s]*100:+.1f}% vol={vol_ann[ix_s].mean():.2f} ER72={er72[ix_s]:.2f} ER168={er168[ix_s]:.2f} Absorb={absorb[ix_s]:.2f}")
            print(f"     Market during: BTC_chg={(px_d[b_i,0]/px_d[a_i,0]-1)*100:+.1f}% ETH_chg={(px_d[b_i,1]/px_d[a_i,1]-1)*100:+.1f}% avg_vol={vol_ann[ix_s:ix_e+1].mean():.2f} avg_ER168={er168[ix_s:ix_e+1].mean():.2f}")
            print(f"     Coins: {cc}")
            # Also show the worst 5 single days inside the episode if depth <= -15%
            if depth <= -15.0:
                dr = (eq_d[a_i+1:b_i+1] / eq_d[a_i:b_i] - 1.0) * 100.0
                worst_ix = np.argsort(dr)[:5]
                wdays = [f"{fmt(a_i+1+int(k))}({dr[k]:+.1f}%)" for k in worst_ix]
                print(f"     Worst 5 days: {', '.join(wdays)}")

        # Collect daily records for regime correlation scan
        dr_all = (eq_d[1:] / eq_d[:-1] - 1.0) * 100.0
        for d_i in range(len(dr_all)):
            ix = bt.searchsorted(first + int(t_day[d_i]), "right") - 1
            all_days.append(dict(
                ret=float(dr_all[d_i]), dd=float(dd_d[d_i]),
                vol=float(vol_ann[ix].mean()), er72=float(er72[ix]), er168=float(er168[ix]), er336=float(er336[ix]),
                absorb=float(absorb[ix]), abs_btc30=abs(float(btc_r30[ix])), abs_btc7=abs(float(btc_r7[ix])),
                vt_m=float(np.clip(0.65 / max(0.15, vol_ann[ix].mean()), 0.25, 1.5)),
                net_wt=float(wt_d[d_i].sum()), gross=float(np.abs(wt_d[d_i]).sum()),
                in_dd=int(dd_d[d_i] < -10.0),
            ))
        del z, mark, b

    df = pd.DataFrame(all_days)
    print("\n=== REGIME QUARTILE SCAN (VT65_100X DAILY RETURN %) ===")
    for col in ["er168", "er336", "absorb", "vol", "abs_btc30", "abs_btc7", "dd"]:
        df["b"] = pd.qcut(df[col], 4, duplicates="drop")
        g = df.groupby("b", observed=False)["ret"].agg(["count", "mean", "std", "min", lambda x: (x > 0).mean()*100]).rename(columns={"<lambda_0>": "win%"})
        g["sharpe_ann"] = g["mean"] / np.maximum(g["std"], 1e-6) * np.sqrt(365)
        print(f"\n-- {col} --")
        print(g.round(3).to_string())
    print(f"\nDone in {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
