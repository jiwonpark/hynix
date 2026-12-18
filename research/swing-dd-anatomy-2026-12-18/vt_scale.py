"""Quick audited sensitivity & de-levered scaling check for orth_vtarget_naive."""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import sdd_run as sdd
soi = sdd.soi; s = soi.s; cap_strict = soi.cap_strict; soi3 = sdd.soi3

def main():
    t0 = time.time()
    bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12 = soi.load_hourly()
    rows, parts, checks = [], [], []
    verifier = FunctionType(soi.engine.verify.__code__, dict(soi.engine.verify.__globals__, schedule=soi.schedule, execute=soi.execute_any))
    pain = {}

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z); calendar = s.cuts(first, n)
        t4, r4, v4 = cap_strict.sample(w, first, z, b, False)
        h_end4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "endpoint", "risk", "wait"))
        ix4_1 = bt.searchsorted(first + t4, "right") - 1
        z24_4 = z24h[ix4_1]
        va4 = vol_ann[ix4_1].mean(axis=1)
        rm4_s = v4["room"][:, :, 1].astype("i1")
        nc4_rm = np.where(np.isfinite(z24_4) & ((rm4_s * z24_4) > 1.0), 0, rm4_s)
        h_rm4_c_nc = soi3.wait_schedule_cont(rm4_s, r4, 6, allowed=nc4_rm, clip_mult=1.5)
        cap = lambda x, c=4.0: soi.cap_gross(x, c)
        h_orth = cap(h_rm4_c_nc + h_end4, 4.0)

        def vt(tgt, lo=0.25, hi=1.5):
            return cap(h_orth * np.clip(tgt / np.maximum(0.15, va4), lo, hi)[:, None], 4.0)

        h_vt65 = vt(0.65)
        keep_d = (t4 + 240) < (n - 6)
        wpanels = {
            "vt65_025x": (t4, cap(0.25 * h_vt65)),
            "vt65_033x": (t4, cap(h_vt65 / 3.0)),
            "vt65_050x": (t4, cap(0.50 * h_vt65)),
            "vt65_067x": (t4, cap(2.0 * h_vt65 / 3.0)),
            "vt65_100x": (t4, h_vt65),
            "vt50_100x": (t4, vt(0.50)),
            "vt80_100x": (t4, vt(0.80)),
            "vt65_hi10": (t4, vt(0.65, 0.25, 1.0)),  # NO sizing UP above 1.0x (only shrink in high vol!)
            "vt65_delay4h": ((t4[keep_d] + 240).astype("i8"), np.ascontiguousarray(h_vt65[keep_d])),
            "vt65_drop_BTC": (t4, cap(np.column_stack([np.zeros(len(t4)), h_vt65[:, 1:]]) * (6.0 / 5.0))),
            "vt65_drop_XRP": (t4, cap(np.column_stack([h_vt65[:, :3], np.zeros(len(t4)), h_vt65[:, 4:]]) * (6.0 / 5.0))),
            "vt65_100x_gsoft": (t4, cap(h_vt65 * np.clip(np.abs(h_orth).sum(1, keepdims=True) / 0.80, 0.0, 1.0))),
        }
        t_day = np.arange(0, n + 1, 1440, dtype="i8")

        def run_one(key):
            ts, h = wpanels[key]; rr, rp = [], []; di = None
            for case in soi.CASES:
                eq, stats, _ = soi.execute_any(z, ts, h, mark, b, 25, case)
                p = []
                info = dict(window=w, rule=key, hold=1.0, mode="targets", case=case, signals=int(np.count_nonzero(h)), **stats)
                rr.append(s.summarize(eq, calendar, info, p)); rp.extend(p)
                if case == "base":
                    eq_d = eq[t_day]; pk = np.maximum.accumulate(eq_d); dd = (eq_d / pk - 1.0) * 100.0
                    mx = 0; cur = 0
                    for v in (dd < 0): cur = cur + 1 if v else 0; mx = max(mx, cur)
                    di = (dd, mx)
            return key, rr, rp, di

        with ThreadPoolExecutor(max_workers=3) as pool:
            res = list(pool.map(run_one, list(wpanels.keys())))
        for key, rr, rp, di in res:
            rows.extend(rr); parts.extend(rp)
            st = pain.setdefault(key, {"dds": [], "mx": 0})
            st["dds"].extend(di[0].tolist()); st["mx"] = max(st["mx"], di[1])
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
    agg = a.groupby(["rule", "case"])[["turnover", "pnl", "funding", "grossMax"]].agg({"turnover": "sum", "pnl": "sum", "funding": "sum", "grossMax": "max"}).reset_index()
    agg["be_bp"] = np.where(agg["turnover"] > 0, (agg["pnl"] + agg["funding"]) / agg["turnover"] * 1e4, 0.0)
    q = q.merge(agg[["rule", "case", "be_bp", "grossMax"]], on=["rule", "case"], how="left")
    q["ulcer"] = q.rule.map(lambda k: float(np.sqrt((np.array(pain[k]["dds"]) ** 2).mean())))
    q["max_uw_d"] = q.rule.map(lambda k: int(pain[k]["mx"]))
    q.to_csv(BASE / "vt_scale.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    piv = q.pivot(index="rule", columns="case", values="cagr")[soi.CASES]
    binfo = q[q.case == "base"].set_index("rule")[["older", "middle", "recent", "cagr", "worst_dd", "calmar", "ulcer", "max_uw_d", "month_loss", "be_bp", "grossMax"]]
    binfo["joint"] = piv["joint"]
    print("\n=== VOL-TARGET SCALING & SENSITIVITY (SORTED BY CALMAR) ===")
    print(binfo.sort_values("calmar", ascending=False).round(2).to_string())
    au = pd.DataFrame(checks)
    print(f"Audited {len(au)} accounts, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}")

if __name__ == "__main__":
    main()
