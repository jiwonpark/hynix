"""Strict trim.so audit of 20 blends combining kelly_p20 / vt65 / vt_er_shrink with dollar-neutral funding-rate carry."""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import chop_scan as cs
sdr = cs.sdr; soi = cs.soi; s = soi.s; cap_strict = soi.cap_strict; soi3 = cs.soi3; COINS = soi.COINS; CASES = soi.CASES


def cs_weights_invvol(score, vol_coin, gross=1.5, band=0.08):
    """Cross-sectional dollar-neutral weights scaled by 1/vol_coin (limits high-vol alt spikes)."""
    sc = np.where(np.isfinite(score), score, 0.0)
    dm = sc - sc.mean(axis=1, keepdims=True)
    raw = dm / np.maximum(0.20, vol_coin)
    raw = raw - raw.mean(axis=1, keepdims=True)  # keep dollar-neutral
    ab = np.abs(raw).sum(axis=1, keepdims=True)
    w = np.where(ab > 1e-12, raw / np.maximum(ab, 1e-12) * gross, 0.0)
    return cs.deadband_smooth(w, band)


def build_blend_panels(w, first, z, b, bt, CL, vol_ann, z24h, er168):
    n = len(z) - 1
    t4, r4, v4 = cap_strict.sample(w, first, z, b, False)
    ix4_1 = bt.searchsorted(first + t4, "right") - 1
    vc4 = np.maximum(0.15, vol_ann[ix4_1])
    va4 = vc4.mean(axis=1)
    er4 = er168[ix4_1]
    chop_soft = np.clip((0.12 - er4) / 0.06, 0.0, 1.0)[:, None]

    h_end4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "endpoint", "risk", "wait"))
    rm4_s = v4["room"][:, :, 1].astype("i1")
    z24_4 = z24h[ix4_1]
    nc4_rm = np.where(np.isfinite(z24_4) & ((rm4_s * z24_4) > 1.0), 0, rm4_s)
    h_rm4 = soi3.wait_schedule_cont(rm4_s, r4, 6, allowed=nc4_rm, clip_mult=1.5)
    cap = lambda x, c=4.0: soi.cap_gross(x, c)
    h_orth = cap(h_rm4 + h_end4, 4.5)

    h_vt65 = cap(h_orth * np.clip(0.65 / va4, 0.25, 1.5)[:, None], 4.0)
    h_kel20 = cap(h_orth * np.clip((0.65 / va4) ** 2.0, 0.10, 1.5)[:, None], 4.0)
    h_vter = cap(h_vt65 * np.clip(er4 / 0.10, 0.50, 1.00)[:, None], 4.0)

    # Exact funding rate
    fr_min = z[1:, :, 4] / np.maximum(z[:-1, :, 3], 1e-12)
    fr_cum = np.vstack([np.zeros((1, 6)), np.cumsum(fr_min, axis=0)])
    fr_4h = fr_cum[t4] - fr_cum[np.maximum(0, t4 - 240)]
    c7 = cs.cs_weights(-pd.DataFrame(fr_4h).rolling(42, min_periods=1).sum().to_numpy(), gross=1.5, band=0.08)
    fr14 = pd.DataFrame(fr_4h).rolling(84, min_periods=1).sum().to_numpy()
    c14 = cs.cs_weights(-fr14, gross=1.5, band=0.08)
    c14_iv = cs_weights_invvol(-fr14, vc4, gross=1.5, band=0.08)
    c21 = cs.cs_weights(-pd.DataFrame(fr_4h).rolling(126, min_periods=1).sum().to_numpy(), gross=1.5, band=0.08)
    c30 = cs.cs_weights(-pd.DataFrame(fr_4h).rolling(180, min_periods=1).sum().to_numpy(), gross=1.5, band=0.08)

    h_k_c14_50 = cap(h_kel20 + 0.50 * c14, 4.0)
    keep_d = (t4 + 240) < (n - 6)

    wpanels = {
        "kelly_p20": (t4, h_kel20),
        "vt65_100x": (t4, h_vt65),
        "vt65_050x": (t4, cap(0.5 * h_vt65, 4.0)),
        "vt_er_shrink": (t4, h_vter),
        "kel20_c7_033": (t4, cap(h_kel20 + 0.33 * c7, 4.0)),
        "kel20_c7_050": (t4, cap(h_kel20 + 0.50 * c7, 4.0)),
        "kel20_c7_075": (t4, cap(h_kel20 + 0.75 * c7, 4.0)),
        "kel20_c14_033": (t4, cap(h_kel20 + 0.33 * c14, 4.0)),
        "kel20_c14_050": (t4, h_k_c14_50),
        "kel20_c14_075": (t4, cap(h_kel20 + 0.75 * c14, 4.0)),
        "kel20_c14_100": (t4, cap(h_kel20 + 1.00 * c14, 4.0)),
        "kel20_c21_050": (t4, cap(h_kel20 + 0.50 * c21, 4.0)),
        "kel20_c30_050": (t4, cap(h_kel20 + 0.50 * c30, 4.0)),
        "kel20_c14_chop": (t4, cap(h_kel20 + 0.75 * c14 * chop_soft, 4.0)),
        "vter_c14_050": (t4, cap(h_vter + 0.50 * c14, 4.0)),
        "vter_c14_075": (t4, cap(h_vter + 0.75 * c14, 4.0)),
        "vt65_c14_050": (t4, cap(h_vt65 + 0.50 * c14, 4.0)),
        "kel20_c14_050_half": (t4, cap(0.5 * h_k_c14_50, 4.0)),
        "kel20_c14_050_del4h": ((t4[keep_d] + 240).astype("i8"), np.ascontiguousarray(h_k_c14_50[keep_d])),
        "kel20_c14_050_iv": (t4, cap(h_kel20 + 0.50 * c14_iv, 4.0)),
    }
    t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8")
    ix1 = bt.searchsorted(first + t1, "right") - 1
    return t1, t4, ix1, wpanels


def main():
    t0 = time.time()
    bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12 = soi.load_hourly()
    er168, _ = sdr.compute_regime_features(CL)
    print(f"loaded 6-coin data ({time.time()-t0:.1f}s)", flush=True)

    oracle_rec = float(np.mean([
        soi.zigzag_dir_arr(CL[bt.searchsorted(s.windows["recent"][0] + np.arange((-s.windows["recent"][0]) % 60, s.windows["recent"][1] * 1440 - 6, 60), "right") - 1, j], 0.02)[1]
        for j in range(6)
    ]))
    dd_spans = [
        ("older", "2023-01-30", "2023-08-15", "dd23"),
        ("older", "2024-05-02", "2024-10-04", "dd24"),
        ("middle", "2025-02-28", "2025-05-06", "dd25"),
        ("recent", "2026-06-06", "2026-06-16", "dd26"),
    ]
    rows, parts, checks = [], [], []
    pain, span_ret = {}, {}
    verifier = FunctionType(soi.engine.verify.__code__, dict(soi.engine.verify.__globals__, schedule=soi.schedule, execute=soi.execute_any))

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z); calendar = s.cuts(first, n)
        t1, t4, ix1, wpanels = build_blend_panels(w, first, z, b, bt, CL, vol_ann, z24h, er168)
        t_day = np.arange(0, n + 1, 1440, dtype="i8")
        dates = [pd.Timestamp((first + int(m) + 540) * 60, unit="s").strftime("%Y-%m-%d") for m in t_day]

        def run_one(key):
            ts, h = wpanels[key]; rr, rp = [], []; di = None; sr = {}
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
                    for sw, d0, d1, tag in dd_spans:
                        if sw == w:
                            i0 = dates.index(d0) if d0 in dates else 0
                            i1 = dates.index(d1) if d1 in dates else len(dates) - 1
                            sr[tag] = round(float(eq_d[i1] / eq_d[i0] - 1.0) * 100.0, 1)
            return key, rr, rp, di, sr

        with ThreadPoolExecutor(max_workers=3) as pool:
            res = list(pool.map(run_one, list(wpanels.keys())))

        for key, rr, rp, di, sr in res:
            rows.extend(rr); parts.extend(rp)
            st = pain.setdefault(key, {"dds": [], "mx": 0, "grs": []})
            st["dds"].extend(di[0].tolist()); st["mx"] = max(st["mx"], di[1]); st["grs"].extend(di[2].tolist())
            span_ret.setdefault(key, {}).update(sr)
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
    agg = a.groupby(["rule", "case"])[["turnover", "pnl", "funding", "grossMax", "invalid", "dead"]].agg({
        "turnover": "sum", "pnl": "sum", "funding": "sum", "grossMax": "max", "invalid": "sum",
        "dead": lambda x: int((x >= 0).sum()),
    }).reset_index()
    agg["be_bp"] = np.where(agg["turnover"] > 0, (agg["pnl"] + agg["funding"]) / agg["turnover"] * 1e4, 0.0)
    q = q.merge(agg[["rule", "case", "be_bp", "grossMax", "invalid", "dead"]], on=["rule", "case"], how="left")
    q["ulcer"] = q.rule.map(lambda k: float(np.sqrt((np.array(pain[k]["dds"]) ** 2).mean())))
    q["max_uw_d"] = q.rule.map(lambda k: int(pain[k]["mx"]))
    q["avg_gross"] = q.rule.map(lambda k: float(np.mean(pain[k]["grs"])))
    for tag in ["dd23", "dd24", "dd25", "dd26"]:
        q[tag] = q.rule.map(lambda k, t=tag: span_ret.get(k, {}).get(t, 0.0))
    tables["summary"] = q

    for name, df in tables.items():
        df.to_csv(BASE / f"{name}.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(checks).to_csv(BASE / "audit.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})

    piv = q.pivot(index="rule", columns="case", values="cagr")[CASES]
    binfo = q[q.case == "base"].set_index("rule")[["cap_rec_pct", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "ulcer", "max_uw_d", "dd23", "dd24", "dd25", "dd26", "avg_gross", "grossMax", "be_bp"]]
    binfo["joint"] = piv["joint"]
    print("\n=== ALL 20 CARRY-BLENDED RULES (SORTED BY CALMAR) ===")
    print(binfo.sort_values("calmar", ascending=False).round(2).to_string())

    au = pd.DataFrame(checks); qb = q[q.case == "base"]
    print(f"\nPositive all 3: {len(qb[(qb.older>0)&(qb.middle>0)&(qb.recent>0)])}/{len(qb)} | Dead: {int(qb.dead.sum())} | Invalid: {int(qb.invalid.sum())}")
    print(f"Audited {len(au)} accounts, {int(au.minutes.sum())} mins, {int(au.fills.sum())} fills, max_err={au.error.max():.2e}", flush=True)


if __name__ == "__main__":
    main()
