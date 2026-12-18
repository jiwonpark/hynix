"""Track 1: Exact Risk-Sizing Menu (0.20x..1.00x), Long-vs-Short Breakdown, and Full Stress Audit
(fee ladder 0..20 bp, execution delay 1m..240m, Leave-One-Coin-Out 6/6) across all 5 years (2022-2026)
with true 29-day warmup and lev=5.
"""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "swing-burst-nochase-2026-12-18"))
import nc_oos as no
ns = no.ns; br = no.br; oos = no.oos; soi = no.soi; s = no.s; cs = no.cs
COINS = soi.COINS


def main():
    t0 = time.time()
    _, _, _, slip = s.cases["base"]
    mults = [0.20, 0.25, 0.33, 0.40, 0.50, 0.67, 0.80, 1.00]
    core_keys = ["hyb_b0525_kel50", "hyb_tp8_kel50", "tp8_b_05_30", "tp_8p_1m"]

    # Storage: w -> {tag: (ret_pct, dd, st, eq_day)}
    res_risk = {}; res_ls = {}; res_fee = {}; res_lag = {}; res_loo = {}

    windows = [("2022", *oos.load_archive_slice("2022-01-01", 365, 29))]
    for w, first, z in s.accounts():
        mark = s.prices(w, len(z) - 1); b = s.tape(w, z)
        pz, pb, _ = cs.prefix(w, first, z)
        windows.append((w, first, z, b, mark, pz, pb))

    # Actually iterate one window at a time to keep RAM low
    del windows; gc.collect()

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
        t1, wp, _ = no.build_frozen_nc(first, z, b, pz, pb)
        t_day = np.arange(0, len(z), 1440, dtype="i8")

        jobs = []
        # 1. Risk menu (5 bp)
        for k in core_keys:
            ts, h = wp[k]
            for m in mults:
                hs = np.ascontiguousarray(soi.cap_gross(m * h, 4.0))
                jobs.append(("risk", (k, m), ts, hs, 5, 1))
        # 2. Long-only vs Short-only vs Both (5 bp)
        for k in ["tp_8p_1m", "tp8_b_05_30", "hyb_tp8_kel50"]:
            ts, h = wp[k]
            jobs.append(("ls", (k, "both"), ts, h, 5, 1))
            jobs.append(("ls", (k, "long_only"), ts, np.ascontiguousarray(np.maximum(h, 0.0)), 5, 1))
            jobs.append(("ls", (k, "short_only"), ts, np.ascontiguousarray(np.minimum(h, 0.0)), 5, 1))
        # 3. Fee ladder (0, 2, 5, 10, 15, 20 bp)
        for k in ["tp_8p_1m", "tp8_b_05_30", "hyb_tp8_kel50", "hyb_b0525_kel50"]:
            ts, h = wp[k]
            for fbp in [0, 2, 5, 10, 15, 20]:
                jobs.append(("fee", (k, fbp), ts, h, fbp, 1))
        # 4. Delay ladder (1, 5, 15, 60, 240 min)
        for k in ["tp_8p_1m", "tp8_b_05_30", "hyb_tp8_kel50"]:
            ts, h = wp[k]
            for lg in [1, 5, 15, 60, 240]:
                jobs.append(("lag", (k, lg), ts, h, 5, lg))
        # 5. Leave-One-Coin-Out
        for k in ["tp_8p_1m", "tp8_b_05_30"]:
            ts, h = wp[k]
            for j, c in enumerate(COINS):
                hm = h.copy(); hm[:, j] = 0.0
                jobs.append(("loo", (k, c), ts, np.ascontiguousarray(hm), 5, 1))

        def run_job(jb):
            cat, key, ts, h, fbp, lg = jb
            eq, st = br.exec_fee(z, ts, h, mark, b, 25, fbp, lag=lg, slip=slip)
            y23 = float((eq[365*1440]/eq[0]-1)*100) if w == "older" else np.nan
            y24 = float((eq[-1]/eq[365*1440]-1)*100) if w == "older" else np.nan
            return cat, key, float((eq[-1]/1000-1)*100), float(st["stressDD"]), float(st["grossMax"]), int(st["forced"]), int(st["dead"] >= 0), y23, y24

        with ThreadPoolExecutor(max_workers=4) as pool:
            for cat, key, ret, dd, gm, frc, dd_, y23, y24 in pool.map(run_job, jobs):
                dst = dict(risk=res_risk, ls=res_ls, fee=res_fee, lag=res_lag, loo=res_loo)[cat]
                dst.setdefault(key, {})[w] = (ret, dd, gm, frc, dd_, y23, y24)
        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)

    def summarize_5yr(d):
        p = 1.0
        for w in ("2022", "older", "middle", "recent"):
            p *= max(1e-6, 1.0 + d[w][0] / 100.0)
        c5 = (p ** (365.0 / 1760.0) - 1.0) * 100.0
        wdd = min(d[w][1] for w in ("2022", "older", "middle", "recent"))
        gm = max(d[w][2] for w in ("2022", "older", "middle", "recent"))
        frc = sum(d[w][3] for w in ("2022", "older", "middle", "recent"))
        dead = sum(d[w][4] for w in ("2022", "older", "middle", "recent"))
        return dict(
            y22=round(d["2022"][0], 1), dd22=round(d["2022"][1], 1),
            y23=round(d["older"][5], 1), y24=round(d["older"][6], 1),
            y25=round(d["middle"][0], 1), y26=round(d["recent"][0], 1),
            cagr5=round(c5, 1), wdd5=round(wdd, 1), cal5=round(c5 / max(0.1, abs(wdd)), 2),
            gmax=round(gm, 2), forced=frc, dead=dead,
        )

    # 1. Risk menu
    rr = [dict(rule=k, size=f"{m:.2f}x", **summarize_5yr(res_risk[(k, m)])) for k in core_keys for m in mults]
    df_r = pd.DataFrame(rr); df_r.to_csv(BASE / "risk_sizing.csv", index=False)
    print("\n=== 1. RISK-SIZING MENU (5 bp/side, 5-YR TRUE WARMUP) ===")
    print(df_r[["rule", "size", "y22", "dd22", "cagr5", "wdd5", "cal5", "gmax", "forced", "dead"]].to_string(index=False))

    # 2. Long vs Short
    rls = [dict(rule=k, side=sd, **summarize_5yr(res_ls[(k, sd)])) for k in ["tp_8p_1m", "tp8_b_05_30", "hyb_tp8_kel50"] for sd in ["both", "long_only", "short_only"]]
    df_ls = pd.DataFrame(rls); df_ls.to_csv(BASE / "long_vs_short.csv", index=False)
    print("\n=== 2. LONG VS SHORT BREAKDOWN (5 bp/side) ===")
    print(df_ls[["rule", "side", "y22", "y23", "y24", "y25", "y26", "cagr5", "wdd5", "cal5"]].to_string(index=False))

    # 3. Fee ladder
    rf = [dict(rule=k, fee_bp=fbp, **summarize_5yr(res_fee[(k, fbp)])) for k in ["tp_8p_1m", "tp8_b_05_30", "hyb_tp8_kel50", "hyb_b0525_kel50"] for fbp in [0, 2, 5, 10, 15, 20]]
    df_f = pd.DataFrame(rf); df_f.to_csv(BASE / "fee_ladder.csv", index=False)
    print("\n=== 3. FEE LADDER (CAGR5% / WDD5% / CAL5, 0 to 20 bp/side) ===")
    for k in ["tp_8p_1m", "tp8_b_05_30", "hyb_tp8_kel50", "hyb_b0525_kel50"]:
        sub = df_f[df_f.rule == k]
        print(f"  {k:16s}: " + " | ".join(f"{r.fee_bp:2d}bp={r.cagr5:+5.1f}% (cal {r.cal5:.2f})" for r in sub.itertuples()))

    # 4. Delay ladder
    rl = [dict(rule=k, lag_m=lg, **summarize_5yr(res_lag[(k, lg)])) for k in ["tp_8p_1m", "tp8_b_05_30", "hyb_tp8_kel50"] for lg in [1, 5, 15, 60, 240]]
    df_l = pd.DataFrame(rl); df_l.to_csv(BASE / "delay_ladder.csv", index=False)
    print("\n=== 4. EXECUTION DELAY LADDER (5 bp/side, 1m to 4h late) ===")
    for k in ["tp_8p_1m", "tp8_b_05_30", "hyb_tp8_kel50"]:
        sub = df_l[df_l.rule == k]
        print(f"  {k:16s}: " + " | ".join(f"+{r.lag_m:3d}m={r.cagr5:+5.1f}% (22:{r.y22:+5.1f}%)" for r in sub.itertuples()))

    # 5. LOO
    rloo = [dict(rule=k, dropped=c, **summarize_5yr(res_loo[(k, c)])) for k in ["tp_8p_1m", "tp8_b_05_30"] for c in COINS]
    df_loo = pd.DataFrame(rloo); df_loo.to_csv(BASE / "loo_audit.csv", index=False)
    print("\n=== 5. LEAVE-ONE-COIN-OUT (5 bp/side, 5-yr CAGR & 2022 OOS) ===")
    for k in ["tp_8p_1m", "tp8_b_05_30"]:
        sub = df_loo[df_loo.rule == k]
        print(f"  {k:16s}: " + " | ".join(f"-{r.dropped[:3]}={r.cagr5:+5.1f}% (22:{r.y22:+5.1f}%)" for r in sub.itertuples()))


if __name__ == "__main__":
    main()
