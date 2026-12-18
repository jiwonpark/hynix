"""Test ER168 (Kaufman Efficiency Ratio), Kelly vol^(-p), and Absorption Ratio scaling against vt65_100x (18 rules x 4 cases x 3 windows)."""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "swing-5x-unified-2026-12-18"))
import s5x_run as s5x
soi = s5x.soi; s = soi.s; cap_strict = soi.cap_strict; soi3 = s5x.soi3; COINS = soi.COINS; CASES = soi.CASES


def compute_regime_features(CL):
    dcl = np.abs(np.diff(CL, axis=0, prepend=CL[:1]))
    net168 = np.abs(CL - np.roll(CL, 168, axis=0)); net168[:168] = 0.0
    tot168 = pd.DataFrame(dcl).rolling(168, min_periods=1).sum().to_numpy()
    er168 = (net168 / np.maximum(tot168, 1e-12)).mean(axis=1)

    lrets = pd.DataFrame(np.diff(np.log(CL), axis=0, prepend=np.log(CL[:1])), columns=COINS)
    ew_var = lrets.mean(axis=1).rolling(168, min_periods=24).var().to_numpy()
    mean_var = lrets.rolling(168, min_periods=24).var().mean(axis=1).to_numpy()
    absorb = np.clip(np.where(np.isfinite(ew_var / np.maximum(mean_var, 1e-12)), ew_var / np.maximum(mean_var, 1e-12), 0.70), 0.25, 1.0)
    return er168, absorb


def build_window_panels(w, first, z, b, bt, CL, vol_ann, z24h, er168, absorb):
    n = len(z) - 1
    t4, r4, v4 = cap_strict.sample(w, first, z, b, False)
    h_end4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "endpoint", "risk", "wait"))
    ix4_1 = bt.searchsorted(first + t4, "right") - 1
    z24_4 = z24h[ix4_1]
    va4 = np.maximum(0.15, vol_ann[ix4_1]).mean(axis=1)
    er4 = er168[ix4_1]
    ab4 = absorb[ix4_1]

    rm4_s = v4["room"][:, :, 1].astype("i1")
    nc4_rm = np.where(np.isfinite(z24_4) & ((rm4_s * z24_4) > 1.0), 0, rm4_s)
    h_rm4 = soi3.wait_schedule_cont(rm4_s, r4, 6, allowed=nc4_rm, clip_mult=1.5)
    cap = lambda x, c=4.0: soi.cap_gross(x, c)
    h_orth = cap(h_rm4 + h_end4, 4.5)

    def vtp(tgt, p, lo=0.20, hi=1.5, c=4.0):
        return cap(h_orth * np.clip((tgt / va4) ** p, lo, hi)[:, None], c)

    h_vt65 = vtp(0.65, 1.0, 0.25, 1.5, 4.0)
    h_kel15 = vtp(0.65, 1.5, 0.15, 1.5, 4.0)
    h_kel20 = vtp(0.65, 2.0, 0.10, 1.5, 4.0)
    h_kel15_hi20 = vtp(0.65, 1.5, 0.15, 2.0, 4.0)

    er_m1 = np.clip(er4 / 0.10, 0.50, 1.50)[:, None]
    er_m2 = np.clip(er4 / 0.10, 0.35, 1.50)[:, None]
    er_m3 = np.clip(er4 / 0.12, 0.35, 1.50)[:, None]
    er_shrink = np.clip(er4 / 0.10, 0.50, 1.00)[:, None]  # shrink-only in chop (never upsize!)
    ab_m = np.clip(0.65 / ab4, 0.50, 1.25)[:, None]
    ab_shrink = np.clip(0.70 / ab4, 0.50, 1.00)[:, None]

    # Combined clean candidates (keep cap=4.0 for strict <5x headroom!)
    h_k15_er1 = cap(h_kel15 * er_m1, 4.0)
    h_k15_ab = cap(h_kel15 * ab_m, 4.0)
    h_k15_er1_ab = cap(h_kel15 * er_m1 * ab_shrink, 4.0)
    h_vt_er1_ab = cap(h_vt65 * er_m1 * ab_shrink, 4.0)

    keep_d = (t4 + 240) < (n - 6)
    wpanels = {
        "vt65_100x": (t4, h_vt65),
        "vt65_050x": (t4, cap(0.5 * h_vt65, 4.0)),
        "kelly_p15": (t4, h_kel15),
        "kelly_p20": (t4, h_kel20),
        "kelly_p15_hi20": (t4, h_kel15_hi20),
        "vt_er_50_150": (t4, cap(h_vt65 * er_m1, 4.0)),
        "vt_er_35_150": (t4, cap(h_vt65 * er_m2, 4.0)),
        "vt_er12_35_150": (t4, cap(h_vt65 * er_m3, 4.0)),
        "vt_er_shrink": (t4, cap(h_vt65 * er_shrink, 4.0)),
        "vt_ab_50_125": (t4, cap(h_vt65 * ab_m, 4.0)),
        "vt_ab_shrink": (t4, cap(h_vt65 * ab_shrink, 4.0)),
        "vt_er_ab": (t4, h_vt_er1_ab),
        "kel15_er": (t4, h_k15_er1),
        "kel15_ab": (t4, h_k15_ab),
        "kel15_er_ab": (t4, h_k15_er1_ab),
        "kel15_er_ab_050x": (t4, cap(0.5 * h_k15_er1_ab, 4.0)),
        "kel15_er_ab_125x": (t4, cap(1.25 * h_k15_er1_ab, 4.2)),
        "kel15_er_ab_del4h": ((t4[keep_d] + 240).astype("i8"), np.ascontiguousarray(h_k15_er1_ab[keep_d])),
    }
    t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8")
    ix1 = bt.searchsorted(first + t1, "right") - 1
    return t1, t4, ix1, wpanels


def main():
    t0 = time.time()
    bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12 = soi.load_hourly()
    er168, absorb = compute_regime_features(CL)
    print(f"loaded 6-coin 1h data + ER168/absorb ({time.time()-t0:.1f}s)", flush=True)

    oracle_rec = float(np.mean([
        soi.zigzag_dir_arr(CL[bt.searchsorted(s.windows["recent"][0] + np.arange((-s.windows["recent"][0]) % 60, s.windows["recent"][1] * 1440 - 6, 60), "right") - 1, j], 0.02)[1]
        for j in range(6)
    ]))

    rows, parts, checks = [], [], []
    pain = {}
    verifier = FunctionType(soi.engine.verify.__code__, dict(soi.engine.verify.__globals__, schedule=soi.schedule, execute=soi.execute_any))

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z); calendar = s.cuts(first, n)
        t1, t4, ix1, wpanels = build_window_panels(w, first, z, b, bt, CL, vol_ann, z24h, er168, absorb)
        t_day = np.arange(0, n + 1, 1440, dtype="i8")

        def run_one(key):
            ts, h = wpanels[key]; rr, rp = [], []; di = None
            tgr = np.abs(h).sum(axis=1)
            for case in CASES:
                eq, stats, _ = soi.execute_any(z, ts, h, mark, b, 25, case)
                p = []
                info = dict(window=w, rule=key, hold=1.0, mode="targets", case=case, signals=int(np.count_nonzero(h)), **stats)
                rr.append(s.summarize(eq, calendar, info, p)); rp.extend(p)
                if case == "base":
                    eq_d = eq[t_day]; pk = np.maximum.accumulate(eq_d); dd = (eq_d / pk - 1.0) * 100.0
                    mx = 0; cur = 0
                    for v in (dd < 0): cur = cur + 1 if v else 0; mx = max(mx, cur)
                    di = (dd, mx, tgr)
            return key, rr, rp, di

        with ThreadPoolExecutor(max_workers=3) as pool:
            res = list(pool.map(run_one, list(wpanels.keys())))

        for key, rr, rp, di in res:
            rows.extend(rr); parts.extend(rp)
            st = pain.setdefault(key, {"dds": [], "mx": 0, "grs": []})
            st["dds"].extend(di[0].tolist()); st["mx"] = max(st["mx"], di[1]); st["grs"].extend(di[2].tolist())
            for row in rr:
                if row["case"] == "base" and row["dead"] < 0:
                    ts, h = wpanels[row["rule"]]
                    cp = [x for x in rp if x[6] == "base"]
                    item = SimpleNamespace(**row, sizing="targets", action="joint", share=25, id=f"{row['rule']}/base")
                    cuts_df = pd.DataFrame(cp, columns="step window coins rule hours mode case unit i j initial final net".split())
                    chk, _ = verifier(w, z, mark, b, (ts, {row["rule"]: h}, ts), item, cuts_df)
                    checks.append(chk)

        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b, wpanels; gc.collect()

    tables = soi.baseline.summarize(rows, parts)
    a = tables["accounts"]; q = tables["summary"]
    q["cagr"] = ((1 + q.older / 100) * (1 + q.middle / 100) * (1 + q.recent / 100)) ** (365 / 1395) * 100 - 100
    q["calmar"] = np.where(q.worst_dd.abs() > 0.1, q.cagr / q.worst_dd.abs(), 0.0)
    q["cap_rec_pct"] = 100.0 * np.log(1 + q.recent / 100) / oracle_rec
    agg = a.groupby(["rule", "case"])[["turnover", "pnl", "funding", "grossMax", "invalid", "forced", "dead"]].agg({
        "turnover": "sum", "pnl": "sum", "funding": "sum", "grossMax": "max", "invalid": "sum", "forced": "sum",
        "dead": lambda x: int((x >= 0).sum()),
    }).reset_index()
    agg["be_bp"] = np.where(agg["turnover"] > 0, (agg["pnl"] + agg["funding"]) / agg["turnover"] * 1e4, 0.0)
    q = q.merge(agg[["rule", "case", "be_bp", "grossMax", "invalid", "forced", "dead"]], on=["rule", "case"], how="left")
    q["ulcer"] = q.rule.map(lambda k: float(np.sqrt((np.array(pain[k]["dds"]) ** 2).mean())))
    q["max_uw_d"] = q.rule.map(lambda k: int(pain[k]["mx"]))
    q["pct_uw10"] = q.rule.map(lambda k: float((np.array(pain[k]["dds"]) <= -10.0).mean() * 100.0))
    q["avg_gross"] = q.rule.map(lambda k: float(np.mean(pain[k]["grs"])))
    tables["summary"] = q

    for name, df in tables.items():
        df.to_csv(BASE / f"{name}.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(checks).to_csv(BASE / "audit.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})

    piv = q.pivot(index="rule", columns="case", values="cagr")[CASES]
    binfo = q[q.case == "base"].set_index("rule")[["cap_rec_pct", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "ulcer", "max_uw_d", "pct_uw10", "avg_gross", "grossMax", "month_loss", "be_bp"]]
    binfo["joint"] = piv["joint"]
    print("\n=== ALL 18 REGIME-SCALING RULES (SORTED BY CALMAR) ===")
    print(binfo.sort_values("calmar", ascending=False).round(2).to_string())

    au = pd.DataFrame(checks); qb = q[q.case == "base"]
    print(f"\nPositive all 3: {len(qb[(qb.older>0)&(qb.middle>0)&(qb.recent>0)])}/{len(qb)} | Dead: {int(qb.dead.sum())} | Invalid: {int(qb.invalid.sum())}")
    print(f"Audited {len(au)} accounts, {int(au.minutes.sum())} mins, {int(au.fills.sum())} fills, max_err={au.error.max():.2e}", flush=True)


if __name__ == "__main__":
    main()
