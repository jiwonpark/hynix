"""Part 1 diagnostic: Win/loss distribution (daily/weekly/monthly/trade-leg) & worst drawdown anatomy."""
import sys, time
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
for sub in ["swing-oracle-iter5-2026-12-18", "swing-oracle-iter4-2026-12-18", "swing-oracle-iter3-2026-12-18", "swing-oracle-iter2-2026-12-18", "swing-oracle-iter1-2026-12-18"]:
    p = str(BASE.parent / sub)
    if p not in sys.path:
        sys.path.insert(0, p)

import soi_run as soi
import soi5_run as soi5

s = soi.s
COINS = soi.COINS


def dist_stats(arr, name):
    a = np.asarray(arr, dtype="f8")
    a = a[np.isfinite(a)]
    w = a[a > 0]; l = a[a < 0]
    pf = float(w.sum() / max(1e-12, abs(l.sum())))
    return dict(
        bucket=name, n=len(a),
        win_pct=round(100 * len(w) / max(1, len(a)), 1),
        mean=round(float(a.mean()), 2),
        med=round(float(np.median(a)), 2),
        std=round(float(a.std()), 2),
        avg_win=round(float(w.mean()) if len(w) else 0, 2),
        avg_loss=round(float(l.mean()) if len(l) else 0, 2),
        payoff=round(float(w.mean() / abs(l.mean())) if len(w) and len(l) else 0, 2),
        pf=round(pf, 2),
        p1=round(float(np.percentile(a, 1)), 2),
        p5=round(float(np.percentile(a, 5)), 2),
        p95=round(float(np.percentile(a, 95)), 2),
        p99=round(float(np.percentile(a, 99)), 2),
        min=round(float(a.min()), 2),
        max=round(float(a.max()), 2),
        skew=round(float(pd.Series(a).skew()), 2),
    )


def find_dd_episodes(eq_h, ts_min, first_min, top_k=5):
    """Find top_k non-overlapping peak-to-trough drawdown episodes on hourly equity."""
    pk = np.maximum.accumulate(eq_h)
    dd = (eq_h / pk - 1.0) * 100.0
    eps = []
    i = 0; n = len(dd)
    while i < n:
        if dd[i] < 0:
            pk_i = max(0, i - 1)
            j = i
            while j < n and dd[j] < 0:
                j += 1
            seg = dd[pk_i:j]
            tr_rel = int(np.argmin(seg))
            tr_i = pk_i + tr_rel
            rec_i = j if j < n else -1
            eps.append(dict(
                pk_i=pk_i, tr_i=tr_i, rec_i=rec_i,
                depth=float(dd[tr_i]),
                to_trough_d=round((ts_min[tr_i] - ts_min[pk_i]) / 1440.0, 1),
                dur_d=round(((ts_min[rec_i] if rec_i >= 0 else ts_min[-1]) - ts_min[pk_i]) / 1440.0, 1),
                recovered=(rec_i >= 0),
                start=pd.Timestamp((first_min + ts_min[pk_i] + 540) * 60, unit="s").strftime("%Y-%m-%d"),
                trough=pd.Timestamp((first_min + ts_min[tr_i] + 540) * 60, unit="s").strftime("%Y-%m-%d"),
                end=pd.Timestamp((first_min + ts_min[rec_i] + 540) * 60, unit="s").strftime("%Y-%m-%d") if rec_i >= 0 else "unrec",
            ))
            i = j
        else:
            i += 1
    eps.sort(key=lambda x: x["depth"])
    return eps[:top_k]


def main():
    t0 = time.time()
    bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12 = soi.load_hourly()
    keys = ["orth_033x", "orth_050x", "orth_100x", "tri_c_100x", "room_plus_end_050x"]
    daily = {k: [] for k in keys}
    weekly = {k: [] for k in keys}
    monthly = {k: [] for k in keys}
    legs = {k: [] for k in keys}
    dd_rows = []
    # Also check conditional daily return of orth_050x & orth_100x by vol regime and gross exposure
    cond_rows = []

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z)
        t1, t4, ix1, wpanels = soi5.build_window_panels(w, first, z, b, bt, z24h, ema4, ema12)
        t_day = np.arange(0, n + 1, 1440, dtype="i8")
        # 6-coin average realized 7d annualized vol & 24h vol at t1
        v_avg_h = vol_ann[ix1].mean(axis=1)
        v_med30_h = pd.Series(v_avg_h).rolling(720, min_periods=24).median().to_numpy()

        # Also inspect room vs endpoint agreement
        t4_s, r4_s, v4_s = soi.cap_strict.sample(w, first, z, b, False)
        rm_sg = soi.align_ffill(t4_s, v4_s["room"][:, :, 1].astype("f8"), t1)
        en_sg = soi.align_ffill(t4_s, v4_s["endpoint"][:, :, 1].astype("f8"), t1)
        agree_frac = (np.sign(rm_sg) == np.sign(en_sg)).mean(axis=1)

        for k in keys:
            ts, h, sh = wpanels[k]
            eq, stats, tr = soi.execute_any(z, ts, h, mark, b, sh, "base", log=True)
            eq_d = eq[t_day]
            dr = (eq_d[1:] / eq_d[:-1] - 1.0) * 100.0
            daily[k].extend(dr.tolist())
            t_wk = np.arange(0, len(eq_d), 7)
            if len(t_wk) > 1:
                weekly[k].extend(((eq_d[t_wk[1:]] / eq_d[t_wk[:-1]] - 1.0) * 100.0).tolist())

            # Hourly equity for DD episodes & conditional stats
            eq_h = eq[t1]
            held = tr[np.maximum(0, t1 - 1), :6] * s.bounds[:, 0]
            px = z[t1, :, 3]
            wt = (held * px) / np.maximum(1.0, eq_h[:, None])
            gr = np.abs(wt).sum(axis=1)

            # Per-coin round-trip legs (sign flips on 4h held weight approx at t1)
            for j in range(6):
                sg = np.sign(wt[:, j]).astype("i1")
                i = 0; m = len(sg)
                while i < m:
                    if sg[i] != 0:
                        d0 = sg[i]; st_i = i
                        while i < m and sg[i] == d0:
                            i += 1
                        en_i = i - 1
                        # Mark-to-market price return of the leg (approx gross + average weight)
                        # Better: integrate wt[t]*dlogP - rough 10bp turnover for portfolio-impact %
                        if en_i > st_i:
                            r_coin = (px[st_i+1:en_i+1, j] / px[st_i:en_i, j] - 1.0)
                            imp = float((wt[st_i:en_i, j] * r_coin).sum()) * 100.0
                            raw_leg = float(d0 * (px[en_i, j] / px[st_i, j] - 1.0)) * 100.0
                            legs[k].append((imp, raw_leg, (en_i - st_i)))
                    else:
                        i += 1

            if k in ("orth_050x", "orth_100x"):
                eps = find_dd_episodes(eq_h, t1, first, top_k=3)
                for ep in eps:
                    a_i, b_i = ep["pk_i"], ep["tr_i"]
                    # Approx per-coin contribution during [a_i, b_i]
                    contribs = {}
                    for j, c in enumerate(COINS):
                        if b_i > a_i:
                            rc = px[a_i+1:b_i+1, j] / px[a_i:b_i, j] - 1.0
                            contribs[c] = round(float((wt[a_i:b_i, j] * rc).sum()) * 100.0, 1)
                        else:
                            contribs[c] = 0.0
                    worst_c = min(contribs.items(), key=lambda kv: kv[1])
                    dd_rows.append(dict(
                        rule=k, window=w, start=ep["start"], trough=ep["trough"], end=ep["end"],
                        depth_h=round(ep["depth"], 2), to_trough_d=ep["to_trough_d"], dur_d=ep["dur_d"],
                        avg_gross=round(float(gr[a_i:b_i+1].mean()), 2),
                        max_gross=round(float(gr[a_i:b_i+1].max()), 2),
                        avg_vol_ann=round(float(v_avg_h[a_i:b_i+1].mean()), 2),
                        vol_ratio=round(float((v_avg_h[a_i:b_i+1] / np.maximum(0.1, v_med30_h[a_i:b_i+1])).mean()), 2),
                        agree_frac=round(float(agree_frac[a_i:b_i+1].mean()), 2),
                        worst_coin=f"{worst_c[0]}({worst_c[1]:+.1f}%)",
                        contribs=str(contribs),
                    ))
            if k == "orth_100x":
                # Daily conditional stats by vol_ratio and gross at day start
                for d_idx in range(len(t_day) - 1):
                    h_ix = int(np.searchsorted(t1, t_day[d_idx], side="left"))
                    if h_ix >= len(t1): continue
                    vr = float(v_avg_h[h_ix] / max(0.1, v_med30_h[h_ix]))
                    cond_rows.append(dict(
                        ret=float(dr[d_idx]), gross=float(gr[h_ix]), vol=float(v_avg_h[h_ix]),
                        vr=vr, agree=float(agree_frac[h_ix]),
                    ))
        del z, mark, b

    # Monthly from Iter 5 periods.csv.gz
    p5 = pd.read_csv(BASE.parent / "swing-oracle-iter5-2026-12-18" / "periods.csv.gz")
    for k in keys:
        monthly[k] = p5[(p5.rule == k) & (p5.case == "base") & (p5.unit == "month")]["net"].tolist()

    print("\n=== DAILY RETURN DISTRIBUTION (%) ===")
    print(pd.DataFrame([dist_stats(daily[k], k) for k in keys]).to_string(index=False))
    print("\n=== WEEKLY RETURN DISTRIBUTION (%) ===")
    print(pd.DataFrame([dist_stats(weekly[k], k) for k in keys]).to_string(index=False))
    print("\n=== MONTHLY RETURN DISTRIBUTION (%) ===")
    print(pd.DataFrame([dist_stats(monthly[k], k) for k in keys]).to_string(index=False))
    print("\n=== PER-COIN DIRECTIONAL LEG PORTFOLIO IMPACT (%) ===")
    lrows = []
    for k in keys:
        imps = [x[0] for x in legs[k]]
        hrs = [x[2] for x in legs[k]]
        st = dist_stats(imps, k)
        st["med_hrs"] = round(float(np.median(hrs)), 1)
        st["mean_hrs"] = round(float(np.mean(hrs)), 1)
        lrows.append(st)
    print(pd.DataFrame(lrows).to_string(index=False))

    print("\n=== TOP DRAWDOWN EPISODES (HOURLY MARK-TO-MARKET) ===")
    ddf = pd.DataFrame(dd_rows).sort_values(["rule", "depth_h"])
    print(ddf.drop(columns=["contribs"]).to_string(index=False))

    print("\n=== ORTH_100X DAILY RETURN BY VOL RATIO QUARTILE ===")
    cdf = pd.DataFrame(cond_rows)
    cdf["vr_bin"] = pd.qcut(cdf["vr"], 4, labels=["Q1(low vol)", "Q2", "Q3", "Q4(high vol)"])
    print(cdf.groupby("vr_bin", observed=False)["ret"].agg(["count", "mean", "std", "min", lambda x: (x > 0).mean()*100]).rename(columns={"<lambda_0>": "win%"}).round(3).to_string())
    print("\n=== ORTH_100X DAILY RETURN BY GROSS EXPOSURE QUARTILE ===")
    cdf["gr_bin"] = pd.qcut(cdf["gross"], 4, labels=["Q1(low gr)", "Q2", "Q3", "Q4(high gr)"])
    print(cdf.groupby("gr_bin", observed=False)[["gross", "ret"]].agg({"gross": "mean", "ret": ["mean", "std", "min"]}).round(3).to_string())
    print("\n=== ORTH_100X DAILY RETURN BY ROOM-vs-ENDPOINT AGREEMENT ===")
    cdf["ag_bin"] = pd.cut(cdf["agree"], [-0.01, 0.34, 0.67, 1.01], labels=["Disagree(<=2/6)", "Mixed(3-4/6)", "Agree(5-6/6)"])
    print(cdf.groupby("ag_bin", observed=False)["ret"].agg(["count", "mean", "std", "min", lambda x: (x > 0).mean()*100]).rename(columns={"<lambda_0>": "win%"}).round(3).to_string())
    print(f"\nDone in {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
