"""Step 2: TRUE BLIND 2022 OOS VERIFICATION, 5-YEAR TRUE-WARMUP AUDIT, & CORRELATION CHECK
for 22 FROZEN classic Volatility Breakout strategies (zero parameter tuning on 2022!).

Compares:
  - Pure classic VB winners (risk-sized to ~0.5-0.8x avg gross, matching tp_8p_1m budget):
    LWB (Larry Williams), TTM Squeeze, BBW Quantile Squeeze, NR4, Turtle 336/168, Keltner, ORB
  - Pure classic VB composite (LWB + Squeeze, ZERO ML, ZERO room_1h!)
  - Comparison against `tp_8p_1m` (burst sniper) and `kelly_p20` (multi-week core)
  - 50/50 & 70/30 orthogonal hybrids with `tp_8p_1m`
Runs full reconcile_trim.verify on all 2023-2026 `base` accounts.
"""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import vb_scan as vs
sys.path.insert(0, str(BASE.parent / "swing-burst-tpsl-2026-12-18"))
import tpsl_sweep as tpsl
br = vs.br; oos = vs.oos; soi = vs.soi; s = vs.s; cs = vs.cs


def build_frozen_vb(first, z, b, pz, pb):
    n = len(z) - 1; warm = len(pb)
    t1, wp = vs.build_vb_panels(first, z, b, pz, pb)
    scale = lambda k, m, c=2.5: (wp[k][0], np.ascontiguousarray(soi.cap_gross(m * wp[k][1], c)))

    def union_blend(pairs, cap=3.0):
        # pairs: [(ts, h, weight), ...]
        tu = np.unique(np.concatenate([p[0] for p in pairs]))
        tu = tu[tu < n - 2]
        hu = np.zeros((len(tu), 6), dtype="f8")
        for ts_, h_, wt in pairs:
            ix = ts_.searchsorted(tu, "right") - 1
            hu += wt * np.where((ix >= 0)[:, None], h_[np.maximum(ix, 0)], 0.0)
        return np.ascontiguousarray(tu, dtype="i8"), np.ascontiguousarray(soi.cap_gross(hu, cap), dtype="f8")

    # Also build room_1h-gated LWB & Squeeze (to separate trigger edge vs regime edge!)
    z_all = np.concatenate((pz[:-1], z))
    off = 672
    t1_all = np.arange(int(t1[0]) + warm - off * 60, int(t1[-1]) + warm + 1, 60, dtype="i8")
    r_all = oos.calc_risks_exact(z_all, t1_all)
    r_w = r_all[off:]
    room_w = np.sign(np.round(r_w[:, :, 0] - r_w[:, :, 1], 10)).astype("i1")
    st_i = int(t1_all[0]) - 59
    zb = z_all[st_i:st_i + len(t1_all) * 60].reshape(len(t1_all), 60, 6, 6)
    O = zb[:, 0, :, 0]; H = zb[:, :, :, 1].max(axis=1); L = zb[:, :, :, 2].min(axis=1); C = zb[:, -1, :, 3]
    del z_all
    ret1 = np.vstack([np.zeros((1, 6)), C[1:] / C[:-1] - 1.0])
    v1 = np.maximum(pd.DataFrame(ret1).rolling(168, min_periods=24).std().to_numpy(), 0.001)
    va_avg = np.maximum(0.15, v1 * np.sqrt(8760.0)).mean(axis=1)
    kel = np.clip((0.65 / va_avg) ** 2.0, 0.15, 2.0)[:, None]
    rm_mag = np.maximum(r_all[:, :, 0], r_all[:, :, 1]) * 2.5 * kel

    # LWB k=0.5 48h gated by room_1h (compare vs pure SMA5d!)
    t1_abs = first + (t1_all - warm)
    lwb_raw = vs.larry_williams_vb(t1_abs, O, H, L, C, rm_mag, k_val=0.5, ma_days=0, hold_days=2)[off:]
    lwb_rm = np.where(np.sign(lwb_raw) == room_w, lwb_raw, 0.0)
    # BBW squeeze gated by room_1h
    e20 = pd.DataFrame(C).ewm(span=20, adjust=False).mean().to_numpy()
    s20 = pd.DataFrame(C).rolling(20, min_periods=10).std().to_numpy()
    bu = e20 + 2.0 * s20; bd = e20 - 2.0 * s20
    bbw = (bu - bd) / np.maximum(e20, 1e-12)
    bq25 = pd.DataFrame(bbw).rolling(168, min_periods=48).quantile(0.25).shift(1).to_numpy()
    wq = pd.DataFrame((bbw < bq25).astype(float)).rolling(6, min_periods=1).max().shift(1).to_numpy() > 0
    sq_sg = np.where(wq & (C > bu), 1, np.where(wq & (C < bd), -1, 0))[off:]
    sq_rm = vs.lock_entry_hold(np.where(sq_sg == room_w, sq_sg, 0).astype("i1"), rm_mag[off:], hold_h=48)
    # NR4 48h gated by room_1h
    nr4_raw = vs.nr_inside_vb(t1_abs, O, H, L, C, rm_mag, "nr4", hold_h=48)[off:]
    nr4_rm = np.where(np.sign(nr4_raw) == room_w, nr4_raw, 0.0)

    # Benchmarks: tp_8p_1m & kelly_p20
    _, trig_b, rmag_b, v24_b = tpsl.get_base_inputs(first, z, b, pz, pb)
    p_tp8 = tpsl.build_schedule(z, t1, trig_b, rmag_b, v24_b, tp_pct=0.08, intrabar_1m=True)
    p_kel = oos.build_frozen_from_archive(first, z, b, pz, pb, None, None, None, None, None)[1]["kelly_p20"]

    p_lwb48 = scale("lwb_k05_ma5_48h", 0.50, 2.5)
    p_sqzq = scale("sqzq_1h_7d_48h", 0.45, 2.5)
    p_sqz = scale("sqz_1h_7d_48h", 0.45, 2.5)
    p_lwb_rm = vs.events_to_sparse(t1, lwb_rm * 0.70, n, 2.5)
    p_sq_rm = vs.events_to_sparse(t1, sq_rm * 0.70, n, 2.5)
    p_nr4_rm = vs.events_to_sparse(t1, nr4_rm, n, 2.5)

    out = {
        # Pure classic VB (ZERO room_1h, ZERO ML, risk-sized to match tp_8p_1m)
        "lwb_ma5_48h":      wp["lwb_k05_ma5_48h"],
        "lwb_ma5_48h_05x":  p_lwb48,
        "lwb_lo_ma10t_05x": scale("lwb_k05_lo_ma10t", 0.50, 2.5),
        "lwb_lo_ma5_24h":   wp["lwb_k05_lo_ma5"],
        "lwb_raw_24h":      wp["lwb_k05_24h"],
        "sqzq_7d_48h_045":  p_sqzq,
        "sqz_7d_48h_045":   p_sqz,
        "sqz_4h_14d_05x":   scale("sqz_4h_14d_96h", 0.50, 2.5),
        "nr4_7d_48h_05x":   scale("nr4_7d_48h", 0.50, 2.5),
        "turt_336_168_04x": scale("turt_336_168", 0.40, 2.5),
        "kc_20_2.5_05x":    scale("kc_20_2.5_mid", 0.50, 2.5),
        "orb_4h_nar_05x":   scale("orb_4h_nar_48h", 0.50, 2.5),
        # Pure classic VB composite (ZERO room_1h, ZERO ML)
        "vb_combo_pure":    union_blend([(*p_lwb48, 0.50), (*p_sqzq, 0.50)], 2.5),
        # Same classic VB triggers gated by room_1h (trigger vs regime ablation!)
        "lwb_room_48h":     p_lwb_rm,
        "sqzq_room_48h":    p_sq_rm,
        "nr4_room_48h":     p_nr4_rm,
        # Benchmarks & orthogonal hybrids
        "tp_8p_1m":         p_tp8,
        "kelly_p20":        p_kel,
        "hyb_tp8_lwb50":    union_blend([(*p_tp8, 0.50), (*p_lwb48, 0.50)], 3.0),
        "hyb_tp8_lwb30":    union_blend([(*p_tp8, 0.70), (*p_lwb48, 0.30)], 3.0),
        "hyb_tp8_sqz30":    union_blend([(*p_tp8, 0.70), (*p_sqzq, 0.30)], 3.0),
        "hyb_tp8_vb30":     union_blend([(*p_tp8, 0.70), (*p_lwb48, 0.15), (*p_sqzq, 0.15)], 3.0),
        "hyb_tp8_kel50":    union_blend([(*p_tp8, 0.50), (*p_kel, 0.50)], 3.0),
        "hyb_tri_burst":    union_blend([(*p_tp8, 0.50), (*p_kel, 0.25), (*p_lwb48, 0.25)], 3.0),
    }
    return t1, out


def main():
    t0 = time.time()
    _, _, _, base_slip = s.cases["base"]
    verifier = FunctionType(soi.engine.verify.__code__, dict(soi.engine.verify.__globals__, schedule=soi.schedule, execute=soi.execute_any))
    all_res = {}; all_checks = []
    keys = None

    def run_win(w, first, z, b, mark, pz, pb, do_audit):
        nonlocal keys
        n = len(z) - 1
        t1, wp = build_frozen_vb(first, z, b, pz, pb)
        if keys is None: keys = list(wp.keys())
        t_day = np.arange(0, len(z), 1440, dtype="i8")
        calendar = s.cuts(first, n) if do_audit else None

        def run_one(k):
            ts, h = wp[k]
            out = {}
            for fbp in [0, 2, 5, 10]:
                lag = 5 if fbp == 10 else 1
                eq, st = br.exec_fee(z, ts, h, mark, b, 25, fbp, lag=lag, slip=base_slip)
                out[fbp] = (float((eq[-1] / 1000.0 - 1.0) * 100.0), float(st["stressDD"]), st, eq[t_day], eq if (fbp == 5 and do_audit) else None)
            dt = np.diff(np.r_[ts, n]).astype("f8")
            tot_t = max(1.0, dt.sum())
            cflat = float(((np.abs(h) < 1e-6).mean(axis=1) * dt).sum() / tot_t * 100.0)
            avg_g = float((np.abs(h).sum(axis=1) * dt).sum() / tot_t)
            sg = np.sign(h)
            entries = int(((sg[1:] != 0) & (sg[1:] != sg[:-1])).sum()) + int((sg[0] != 0).sum())
            return k, out, (cflat, entries, avg_g)

        with ThreadPoolExecutor(max_workers=4) as pool:
            res = list(pool.map(run_one, keys))
        om = {}; chks = []
        for k, out, ms in res:
            om[k] = (out, ms)
            if do_audit:
                _, _, st5, _, eq5 = out[5]
                if st5["dead"] < 0 and eq5 is not None:
                    ts, h = wp[k]; p = []
                    info = dict(window=w, rule=k, hold=1.0, mode="targets", case="base", signals=int(np.count_nonzero(h)), **st5)
                    row = s.summarize(eq5, calendar, info, p)
                    item = SimpleNamespace(**row, sizing="targets", action="joint", share=25, id=f"{k}/base")
                    cuts_df = pd.DataFrame(p, columns="step window coins rule hours mode case unit i j initial final net".split())
                    chk, _ = verifier(w, z, mark, b, (ts, {k: h}, ts), item, cuts_df)
                    chks.append(chk)
        return om, chks

    f22, z22, b22, m22, pz22, pb22 = oos.load_archive_slice("2022-01-01", 365, 29)
    all_res["2022"], _ = run_win("2022", f22, z22, b22, m22, pz22, pb22, False)
    del z22, b22, m22, pz22, pb22; gc.collect()
    print(f"2022 BLIND OOS done ({time.time()-t0:.1f}s)", flush=True)

    for w, first, z in s.accounts():
        mark = s.prices(w, len(z) - 1); b = s.tape(w, z)
        pz, pb, _ = cs.prefix(w, first, z)
        om, chks = run_win(w, first, z, b, mark, pz, pb, True)
        all_res[w] = om; all_checks.extend(chks)
        del z, mark, b, pz, pb; gc.collect()
        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)

    # Daily return correlations vs tp_8p_1m & kelly_p20 (2022-2026, n=1760d)
    def dret(k):
        return np.concatenate([all_res[w][k][0][5][3][1:] / all_res[w][k][0][5][3][:-1] - 1.0 for w in ("2022", "older", "middle", "recent")])
    rt, rk = dret("tp_8p_1m"), dret("kelly_p20")
    print("\nDaily return correlation vs tp_8p_1m & kelly_p20 (2022-2026, 5bp):")
    for ck in ["lwb_ma5_48h_05x", "lwb_lo_ma10t_05x", "sqzq_7d_48h_045", "nr4_7d_48h_05x", "turt_336_168_04x", "lwb_room_48h", "sqzq_room_48h", "kelly_p20"]:
        rc = dret(ck)
        print(f"  {ck:18s}: corr(tp_8p)={np.corrcoef(rc, rt)[0,1]:+.3f}  corr(kelly_p20)={np.corrcoef(rc, rk)[0,1]:+.3f}")

    rows = []
    for k in keys:
        def get5(w): return all_res[w][k][0][5]
        r22, dd22, st22, _, _ = get5("2022")
        ro, ddo, sto, eqo, _ = get5("older")
        rm, ddm, stm, _, _ = get5("middle")
        rr, ddr, str_, _, _ = get5("recent")
        y23 = float((eqo[365] / eqo[0] - 1.0) * 100.0)
        y24 = float((eqo[-1] / eqo[365] - 1.0) * 100.0)
        def cagr5(fbp):
            p = 1.0
            for w in ("2022", "older", "middle", "recent"):
                p *= max(1e-6, 1.0 + all_res[w][k][0][fbp][0] / 100.0)
            return (p ** (365.0 / 1760.0) - 1.0) * 100.0
        c5_5 = cagr5(5); c5_2 = cagr5(2); c5_0 = cagr5(0); c5_10 = cagr5(10)
        wdd5 = min(dd22, ddo, ddm, ddr)
        sts = [st22, sto, stm, str_]
        tot_to = sum(x["turnover"] for x in sts)
        tot_pf = sum(x["pnl"] + x["funding"] for x in sts)
        gmax = max(x["grossMax"] for x in sts)
        forced = sum(int(x["forced"]) for x in sts)
        brakes = sum(int(x["brakes"]) for x in sts)
        inv = sum(int(x["invalid"]) for x in sts)
        dead = sum(int(x["dead"] >= 0) for x in sts)
        mss = [all_res[w][k][1] for w in ("2022", "older", "middle", "recent")]
        cf = float(np.mean([x[0] for x in mss]))
        tr_yr = sum(x[1] for x in mss) / (1760.0 / 365.0)
        ag = float(np.mean([x[2] for x in mss]))
        rows.append(dict(
            rule=k, cflat=round(cf, 1), tr_yr=int(round(tr_yr)), avg_g=round(ag, 2), gmax=round(gmax, 2),
            y22_OOS=round(r22, 1), dd22=round(dd22, 1), y23=round(y23, 1), y24=round(y24, 1),
            y25=round(rm, 1), y26=round(rr, 1),
            c5_0bp=round(c5_0, 1), c5_2bp=round(c5_2, 1), c5_5bp=round(c5_5, 1), c5_10bp=round(c5_10, 1),
            wdd5=round(wdd5, 1), cal5_5bp=round(c5_5 / max(0.1, abs(wdd5)), 2),
            be_bp=round(tot_pf / max(1e-12, tot_to) * 1e4, 1),
            forced=forced, brakes=brakes, invalid=inv, dead=dead,
        ))
    df = pd.DataFrame(rows).sort_values("cal5_5bp", ascending=False)
    df.to_csv(BASE / "vb_5yr_oos_summary.csv", index=False)
    au = pd.DataFrame(all_checks)
    au.to_csv(BASE / "audit_frozen.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})

    print(f"\n=== ALL {len(df)} CLASSIC VB + ABLATION + HYBRID STRATEGIES (5-YR TRUE WARMUP + BLIND 2022 OOS) ===")
    cols = ["rule", "cflat", "tr_yr", "avg_g", "gmax", "y22_OOS", "dd22", "y23", "y24", "y25", "y26", "c5_2bp", "c5_5bp", "c5_10bp", "wdd5", "cal5_5bp", "be_bp", "forced", "dead"]
    print(df[cols].to_string(index=False))
    print(f"\nBlind 2022 OOS pos: {int((df.y22_OOS>0).sum())}/{len(df)} | 5/5 yrs pos: {int(((df.y22_OOS>0)&(df.y23>0)&(df.y24>0)&(df.y25>0)&(df.y26>0)).sum())}/{len(df)} | Forced: {int(df.forced.sum())} | Dead: {int(df.dead.sum())}")
    print(f"Audited {len(au)} accounts (2023-2026 base), max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}")


if __name__ == "__main__":
    main()
