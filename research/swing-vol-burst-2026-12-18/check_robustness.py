"""Quick sanity check: forced trims, brakes, invalid, +1h/+2h/+4h delay, LOO, and per-leg hold stats."""
import sys, numpy as np, pandas as pd
from pathlib import Path
BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import burst_risk_sized as brs, burst_oos as bo
oos, br, soi, s, cs = brs.oos, brs.br, brs.soi, brs.s, brs.cap_strict

def main():
    bt_full, _, dboth_full, *_ = soi.load_hourly()
    _, _, _, slip = s.cases["base"]
    keys = ["rb_b4rm_48h_kel", "rb_b4rm_48h_kel_05x", "rb_b4rm_24h_kel", "hybrid_burst_kel50", "rb_blend_rm_s5_k", "kelly_p20_ref"]
    # Also check exact forced trims across ALL 19 frozen keys from burst_oos.py
    forced_tot = {k: 0 for k in bo.FROZEN_KEYS}
    brakes_tot = {k: 0 for k in bo.FROZEN_KEYS}
    inv_tot = {k: 0 for k in bo.FROZEN_KEYS}

    def chk(name, first, z, b, mark, pz, pb, btf, dbf):
        t1, wp = brs.build_risk_burst_panels(first, z, b, pz, pb, btf, dbf)
        wp_k = oos.build_frozen_from_archive(first, z, b, pz, pb, None, None, None, None, None)[1]
        wp = bo.add_derived_panels(wp, wp_k)
        print(f"\n--- {name} ---")
        for k in bo.FROZEN_KEYS:
            ts, h = wp[k]
            eq, st = br.exec_fee(z, ts, h, mark, b, 25, 5, lag=1, slip=slip)
            forced_tot[k] += int(st["forced"])
            brakes_tot[k] += int(st["brakes"])
            inv_tot[k] += int(st["invalid"])
            if k in keys:
                ret = (eq[-1]/1000-1)*100
                dd = st["stressDD"]; gm = st["grossMax"]
                print(f"  {k:22s} ret={ret:+7.1f}% dd={dd:+6.1f}% gmax={gm:.2f}x forced={int(st['forced'])} brakes={int(st['brakes'])} inv={int(st['invalid'])} dead={int(st['dead'])} fills={int(st['fills'])}")
        # Delay check on rb_b4rm_48h_kel
        ts, h = wp["rb_b4rm_48h_kel"]
        dstr = []
        for dl in [1, 60, 120, 240]:
            eq, st = br.exec_fee(z, ts, h, mark, b, 25, 5, lag=dl, slip=slip)
            dstr.append(f"+{dl}m={(eq[-1]/1000-1)*100:+.1f}% (dd {st['stressDD']:.1f}%)")
        print("  delay(b4rm_48h_kel): " + " | ".join(dstr))
        # LOO check on rb_b4rm_48h_kel
        loo = []
        for j, c in enumerate(soi.COINS):
            hm = h.copy(); hm[:, j] = 0.0
            eq, st = br.exec_fee(z, ts, hm, mark, b, 25, 5, lag=1, slip=slip)
            loo.append(f"-{c[:3]}={(eq[-1]/1000-1)*100:+.0f}%")
        print("  LOO(b4rm_48h_kel):   " + " ".join(loo))

    f22, z22, b22, m22, pz22, pb22 = oos.load_archive_slice("2022-01-01", 365, 29)
    chk("2022_OOS", f22, z22, b22, m22, pz22, pb22, None, None)
    del z22, b22, m22, pz22, pb22
    for w, first, z in s.accounts():
        mark = s.prices(w, len(z)-1); b = s.tape(w, z)
        pz, pb, _ = cs.prefix(w, first, z)
        chk(w, first, z, b, mark, pz, pb, bt_full, dboth_full)

    # Update trims column in burst_5yr_oos_summary.csv with exact forced trim counts!
    df = pd.read_csv(BASE / "burst_5yr_oos_summary.csv")
    df["forced"] = df["rule"].map(forced_tot)
    df["brakes"] = df["rule"].map(brakes_tot)
    df["invalid"] = df["rule"].map(inv_tot)
    if "trims" in df.columns:
        df = df.drop(columns=["trims"])
    df.to_csv(BASE / "burst_5yr_oos_summary.csv", index=False)
    print(f"\nUpdated burst_5yr_oos_summary.csv | total forced={sum(forced_tot.values())} brakes={sum(brakes_tot.values())} invalid={sum(inv_tot.values())}")
    for k in bo.FROZEN_KEYS:
        if forced_tot[k] > 0 or brakes_tot[k] > 0 or inv_tot[k] > 0:
            print(f"  NONZERO: {k} forced={forced_tot[k]} brakes={brakes_tot[k]} invalid={inv_tot[k]}")

if __name__ == "__main__":
    main()
