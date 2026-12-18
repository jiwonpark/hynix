"""Compute 100% honest, TRUE-WARMUP (no cold-start r4 artifact!) 5-year table (2022 OOS, 2023, 2024, 2025, 2026)
for the 8 canonical strategies and compare vs cold-start official numbers.
"""
import gc, sys, time
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import oos_2022 as oos
soi = oos.soi; s = soi.s; cs = oos.cap_strict


def run_warm_window(w, first, z, b, mark, pre_z, pre_b):
    """Run build_frozen_from_archive with TRUE 29d pre_z warmup on r4 (no cold-start!)."""
    _, wp = oos.build_frozen_from_archive(first, z, b, pre_z, pre_b, None, None, None, None, None)
    return wp


def main():
    t0 = time.time()
    keys = ["room_alone", "endpoint_risk", "room_plus_end_050x", "orth_100x", "vt65_050x", "vt65_100x", "kelly_p20", "vt_er_shrink", "carry_cs_14d", "kel20_c14_033", "kel20_c21_050", "kel20_c14_050_half"]
    res = {k: {} for k in keys}
    dds = {k: {} for k in keys}

    # 1. 2022 OOS (365d, Dec 2021 warmup)
    f22, z22, b22, m22, pz22, pb22 = oos.load_archive_slice("2022-01-01", 365, 29)
    wp22 = run_warm_window("2022", f22, z22, b22, m22, pz22, pb22)
    for k in keys:
        eq, st, _ = soi.execute_any(z22, *wp22[k], m22, b22, 25, "base")
        res[k]["2022_OOS"] = round(float((eq[-1]/1000-1)*100), 1)
        dds[k]["2022_OOS"] = round(float(st["stressDD"]), 1)
    del z22, b22, m22, pz22, pb22, wp22; gc.collect()
    print(f"2022_OOS done ({time.time()-t0:.1f}s)", flush=True)

    # 2. 2023-2024 (older 700d, TRUE Dec 2022 warmup, exact official z/b/mark!)
    for w, first, z in s.accounts():
        if w != "older": continue
        mark = s.prices(w, len(z)-1); b = s.tape(w, z)
        pz, pb, _ = cs.prefix(w, first, z)
        wp = run_warm_window(w, first, z, b, mark, pz, pb)
        d365 = 365 * 1440
        for k in keys:
            eq, st, _ = soi.execute_any(z, *wp[k], mark, b, 25, "base")
            res[k]["2023"] = round(float((eq[d365]/eq[0]-1)*100), 1)
            res[k]["2024"] = round(float((eq[-1]/eq[d365]-1)*100), 1)
            dds[k]["older"] = round(float(st["stressDD"]), 1)
        del z, mark, b, pz, pb, wp; gc.collect()
    print(f"2023-2024 done ({time.time()-t0:.1f}s)", flush=True)

    # 3. 2025 (middle 335d) & 2026 (recent 360d) with TRUE 29d warmup!
    for w, first, z in s.accounts():
        if w not in ("middle", "recent"): continue
        mark = s.prices(w, len(z)-1); b = s.tape(w, z)
        pz, pb, _ = cs.prefix(w, first, z)
        wp = run_warm_window(w, first, z, b, mark, pz, pb)
        yl = "2025" if w == "middle" else "2026"
        for k in keys:
            eq, st, _ = soi.execute_any(z, *wp[k], mark, b, 25, "base")
            res[k][yl] = round(float((eq[-1]/1000-1)*100), 1)
            dds[k][yl] = round(float(st["stressDD"]), 1)
        del z, mark, b, pz, pb, wp; gc.collect()
    print(f"2025-2026 done ({time.time()-t0:.1f}s)", flush=True)

    rows = []
    for k in keys:
        r = res[k]; d = dds[k]
        # 5-year compounded CAGR (365 + 700 + 335 + 360 = 1760 days = 4.82 yrs)
        prod5 = (1+r["2022_OOS"]/100)*(1+r["2023"]/100)*(1+r["2024"]/100)*(1+r["2025"]/100)*(1+r["2026"]/100)
        cagr5 = (prod5 ** (365/1760) - 1) * 100
        wdd5 = min(d["2022_OOS"], d["older"], d["2025"], d["2026"])
        # 4-year (2023-2026, 1395d) true-warmup CAGR
        prod4 = (1+r["2023"]/100)*(1+r["2024"]/100)*(1+r["2025"]/100)*(1+r["2026"]/100)
        cagr4 = (prod4 ** (365/1395) - 1) * 100
        rows.append(dict(
            rule=k, y2022_OOS=r["2022_OOS"], y2023=r["2023"], y2024=r["2024"], y2025=r["2025"], y2026=r["2026"],
            cagr_4yr_warm=round(cagr4, 1), cagr_5yr=round(cagr5, 1), worst_dd_5yr=round(wdd5, 1),
            calmar_5yr=round(cagr5 / max(0.1, abs(wdd5)), 2),
        ))
    df = pd.DataFrame(rows).sort_values("calmar_5yr", ascending=False)
    df.to_csv(BASE / "warm_5yr_summary.csv", index=False)
    print("\n=== TRUE-WARMUP (ZERO COLD-START!) 5-YEAR TABLE (BASE 1m/5bp %) ===")
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
