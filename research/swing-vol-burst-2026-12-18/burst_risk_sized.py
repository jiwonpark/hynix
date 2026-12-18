"""Step 2b: Risk-sized short-burst volatility snipers (TRUE 29d warmup, lev=5, 2023-2026 only — 2022 stays 100% blind!).

In Step 2 (burst_run.py), raw fixed-weight 0.75/coin b4_rm_48h hit +176.3% CAGR @ 5 bp (35.5 bp BE!),
but suffered -81.7% stressDD and 5.39x peak gross because it held 4.0x un-scaled across 6 correlated coins
during flash crashes. Here we replace fixed weights with exact causal risk-sizing (baskets.risks inverse
p90 tail-shock + vol targeting 1/sigma and Kelly 1/sigma^2 + strict gross caps 1.5x-3.0x), and test
continuation (b4, don24, re12, vs5) + counter-trend dip-fade (s5f_db, s5f_rm) + TSL/SL variants.
"""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import burst_run as br
oos = br.oos; soi = br.soi; s = br.s; cap_strict = br.cap_strict


def hold_burst_risk(trig, risk_w, hold_hrs, cl=None, atr24=None, tsl_mult=None, sl_mult=None, reg=None, cooldown=0, max_refresh=False):
    """Turn sparse 1h triggers (+1/-1/0) into non-overlapping risk-sized holds.
    risk_w is (M, 6) directional risk-weight magnitude locked at entry bar (no intra-trade churn!).
    Strictly causal & independent of simulated account equity/fills/positions.
    """
    M, K = trig.shape
    out = np.zeros((M, K), dtype="f8")
    for j in range(K):
        cur_d = 0; cur_w = 0.0; rem = 0; cd = 0; ref = 0.0; entry_p = 0.0; dist = 0.0; sl_d = 0.0
        for i in range(M):
            c = float(cl[i, j]) if cl is not None else 0.0
            if cd > 0:
                cd -= 1
            if cur_d != 0:
                rem -= 1
                exit_now = (rem <= 0)
                if not exit_now and reg is not None and reg[i, j] == -cur_d:
                    exit_now = True
                if not exit_now and cl is not None:
                    if tsl_mult is not None:
                        if cur_d == 1 and c > ref: ref = c
                        elif cur_d == -1 and c < ref: ref = c
                        if cur_d * (c / ref - 1.0) <= -dist:
                            exit_now = True
                    if not exit_now and sl_mult is not None:
                        if cur_d * (c / entry_p - 1.0) <= -sl_d:
                            exit_now = True
                if not exit_now and max_refresh and int(trig[i, j]) == cur_d:
                    rem = hold_hrs
                if exit_now:
                    cur_d = 0; cur_w = 0.0; rem = 0; cd = cooldown
            if cur_d == 0 and cd == 0:
                tg = int(trig[i, j])
                if tg != 0:
                    rw = float(risk_w[i, j])
                    if rw > 0.0:
                        cur_d = tg; cur_w = rw; rem = hold_hrs; entry_p = c; ref = c
                        if atr24 is not None:
                            a = float(atr24[i, j]) * np.sqrt(24.0)
                            if tsl_mult is not None: dist = max(0.004, tsl_mult * a)
                            if sl_mult is not None: sl_d = max(0.005, sl_mult * a)
            out[i, j] = cur_d * cur_w
    return out


def build_risk_burst_panels(first, z, b, pre_z, pre_b, bt_full=None, dboth_full=None):
    """Build risk-sized short-burst strategies on [0, n] using TRUE 29d prefix."""
    n = len(z) - 1; warm = len(pre_b)
    z_all = np.concatenate((pre_z[:-1], z))
    t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8")
    t1 = t1[t1 >= 60]
    off = 336
    t1_all = np.arange(int(t1[0]) + warm - off * 60, int(t1[-1]) + warm + 1, 60, dtype="i8")
    M_all = len(t1_all); M = len(t1)
    assert M_all - off == M and t1_all[0] >= 60

    st = int(t1_all[0]) - 59; en = st + M_all * 60
    zb = z_all[st:en].reshape(M_all, 60, 6, 6)
    O = zb[:, 0, :, 0]; H = zb[:, :, :, 1].max(axis=1); L = zb[:, :, :, 2].min(axis=1); C = zb[:, -1, :, 3]
    QV = zb[:, :, :, 5].sum(axis=1)

    # Exact baskets.risks on t1_all (true 29d warmup -> 0 cold-start!)
    r_all = oos.calc_risks_exact(z_all, t1_all)
    r_w = r_all[off:]  # (M, 6, 2): [long_risk_wt, short_risk_wt]
    room_w = np.sign(np.round(r_w[:, :, 0] - r_w[:, :, 1], 10)).astype("i1")
    # Also smoothed room_1h (12h sum) & symmetric risk weight magnitude
    r_diff = r_all[:, :, 0] - r_all[:, :, 1]
    room12_w = np.sign(pd.DataFrame(r_diff).rolling(12, min_periods=1).mean().to_numpy()[off:]).astype("i1")
    # Also room_4h via sampling every 4h (0 mod 240)
    r4_idx = (np.arange(M_all) // 4) * 4
    room4_w = np.sign(np.round(r_all[r4_idx, :, 0] - r_all[r4_idx, :, 1], 10)).astype("i1")[off:]
    del z_all

    # Daily regime dboth
    if bt_full is not None and dboth_full is not None:
        ix_f = bt_full.searchsorted(first + t1, "right") - 1
        dboth_w = dboth_full[ix_f]
    else:
        bt_loc = first + (t1_all - warm)
        dm = bt_loc % 1440 == 0
        dt, dc = bt_loc[dm], C[dm]
        s16 = pd.DataFrame(dc).rolling(16, min_periods=8).mean().to_numpy()
        s32 = pd.DataFrame(dc).rolling(32, min_periods=16).mean().to_numpy()
        r32 = np.where(dc > s32, 1, np.where(dc < s32, -1, 0)).astype("i1")
        r16 = np.where(s16 > s32, 1, np.where(s16 < s32, -1, 0)).astype("i1")
        rb = np.where((r32 == 1) & (r16 == 1), 1, np.where((r32 == -1) & (r16 == -1), -1, 0)).astype("i1")
        ixd = np.maximum(dt.searchsorted(first + t1, "right") - 1, 0)
        dboth_w = rb[ixd]

    ret1 = np.vstack([np.zeros((1, 6)), C[1:] / C[:-1] - 1.0])
    ret4 = np.vstack([np.zeros((4, 6)), C[4:] / C[:-4] - 1.0])
    vol168 = pd.DataFrame(ret1).rolling(168, min_periods=24).std().to_numpy()
    v1 = np.maximum(vol168, 0.001)
    va_avg = np.maximum(0.15, vol168 * np.sqrt(8760.0)).mean(axis=1)
    z1 = ret1 / v1; z4 = ret4 / (v1 * 2.0)
    rng = (H - L) / np.maximum(O, 1e-12)
    atr24 = pd.DataFrame(rng).rolling(24, min_periods=6).mean().to_numpy()
    body = np.abs(C - O) / np.maximum(H - L, 1e-12)
    pos = (C - L) / np.maximum(H - L, 1e-12)
    qv_med = pd.DataFrame(QV).rolling(168, min_periods=24).median().to_numpy()
    qv_rat = QV / np.maximum(qv_med, 1e-6)
    qv4_rat = pd.DataFrame(QV).rolling(4, min_periods=1).sum().to_numpy() / np.maximum(4.0 * qv_med, 1e-6)
    hi12 = pd.DataFrame(H).rolling(12).max().shift(1).to_numpy()
    lo12 = pd.DataFrame(L).rolling(12).min().shift(1).to_numpy()
    hi24 = pd.DataFrame(H).rolling(24).max().shift(1).to_numpy()
    lo24 = pd.DataFrame(L).rolling(24).min().shift(1).to_numpy()
    d1 = np.sign(ret1).astype("i1"); d4 = np.sign(ret4).astype("i1")
    strong = ((d1 > 0) & (pos > 0.72)) | ((d1 < 0) & (pos < 0.28))

    # Triggers on [off:]
    b4_raw = np.where((np.abs(z4) > 2.0) & (qv4_rat > 2.0), d4, 0)[off:]
    vs5_raw = np.where((qv_rat > 5.0) & (np.abs(z1) > 2.0) & strong, d1, 0)[off:]
    re12_raw = np.where((rng > 2.2 * atr24) & (body > 0.60) & ((C > hi12) | (C < lo12)), d1, 0)[off:]
    don24_raw = np.where(C > hi24, 1, np.where(C < lo24, -1, 0))[off:]
    up5 = (z1 > 1.5).sum(axis=1, keepdims=True) >= 5
    dn5 = (z1 < -1.5).sum(axis=1, keepdims=True) >= 5
    s5_fade_raw = np.where(up5, -1, np.where(dn5, 1, 0))[off:] * np.ones((1, 6), "i1")

    al = lambda sg, rg: np.where(sg == rg, sg, 0)
    both_w = np.where(dboth_w == room_w, dboth_w, 0)
    Cw = C[off:]; atrw = atr24[off:]; vaw = va_avg[off:]

    # Directional risk weight magnitude from baskets.risks (typically 0.08-0.25 per coin)
    # Use r_w[:,:,0] for long, r_w[:,:,1] for short
    def rmag(trig, scale=1.0):
        return np.where(trig > 0, r_w[:, :, 0], np.where(trig < 0, r_w[:, :, 1], 0.0)) * scale

    # Vol-target & Kelly 1/sigma^2 multipliers (locked at entry so zero intra-trade churn)
    vt1 = np.clip(0.65 / vaw, 0.20, 1.8)[:, None]
    kel = np.clip((0.65 / vaw) ** 2.0, 0.10, 2.0)[:, None]
    # Also inverse-vol per-coin weight (1% daily vol target per coin at scale=1)
    v24_w = np.maximum(0.008, v1[off:] * np.sqrt(24.0))
    iv_w = np.clip(0.015 / v24_w, 0.05, 0.50)

    cap = lambda x, c=2.5: soi.cap_gross(x, c)

    b4_rm = al(b4_raw, room_w)
    b4_rm12 = al(b4_raw, room12_w)
    b4_rm4 = al(b4_raw, room4_w)
    b4_db = al(b4_raw, dboth_w)
    b4_bo = al(b4_raw, both_w)
    s5_db = al(s5_fade_raw, dboth_w)
    s5_rm = al(s5_fade_raw, room_w)
    don_rm = al(don24_raw, room_w)
    re_db = al(re12_raw, dboth_w)
    vs5_db = al(vs5_raw, dboth_w)

    # Pure baskets.risks sized (no fixed 0.75!)
    r_b4rm_12 = hold_burst_risk(b4_rm, rmag(b4_rm, 2.0), 12)
    r_b4rm_24 = hold_burst_risk(b4_rm, rmag(b4_rm, 2.0), 24)
    r_b4rm_48 = hold_burst_risk(b4_rm, rmag(b4_rm, 2.0), 48)
    r_b4rm_48_1x = hold_burst_risk(b4_rm, rmag(b4_rm, 1.0), 48)
    r_b4rm_48_3x = hold_burst_risk(b4_rm, rmag(b4_rm, 3.0), 48)
    r_b4rm_72 = hold_burst_risk(b4_rm, rmag(b4_rm, 2.0), 72)
    r_b4rm_48_ref = hold_burst_risk(b4_rm, rmag(b4_rm, 2.0), 48, max_refresh=True)
    r_b4rm_tsl = hold_burst_risk(b4_rm, rmag(b4_rm, 2.0), 48, cl=Cw, atr24=atrw, tsl_mult=1.2)
    r_b4rm_sl = hold_burst_risk(b4_rm, rmag(b4_rm, 2.0), 48, cl=Cw, atr24=atrw, sl_mult=1.5)
    r_b4rm_regx = hold_burst_risk(b4_rm, rmag(b4_rm, 2.0), 48, reg=room_w)
    r_b4rm12_48 = hold_burst_risk(b4_rm12, rmag(b4_rm12, 2.0), 48)
    r_b4rm4_48 = hold_burst_risk(b4_rm4, rmag(b4_rm4, 2.0), 48)
    r_b4rm_48_vt = hold_burst_risk(b4_rm, rmag(b4_rm, 2.0) * vt1, 48)
    r_b4rm_48_kel = hold_burst_risk(b4_rm, rmag(b4_rm, 2.5) * kel, 48)
    r_b4rm_24_kel = hold_burst_risk(b4_rm, rmag(b4_rm, 3.0) * kel, 24)
    r_b4rm_48_iv = hold_burst_risk(b4_rm, iv_w * 0.8, 48)

    r_b4db_48 = hold_burst_risk(b4_db, rmag(b4_db, 2.0), 48)
    r_b4bo_48 = hold_burst_risk(b4_bo, rmag(b4_bo, 2.5), 48)
    r_s5db_48 = hold_burst_risk(s5_db, rmag(s5_db, 1.5), 48)
    r_s5rm_48 = hold_burst_risk(s5_rm, rmag(s5_rm, 1.5), 48)
    r_don_rm_48 = hold_burst_risk(don_rm, rmag(don_rm, 2.0), 48)
    r_re_db_48 = hold_burst_risk(re_db, rmag(re_db, 2.0), 48)
    r_vs5_db_24 = hold_burst_risk(vs5_db, rmag(vs5_db, 2.5), 24)

    # Blends (continuation + fade!)
    blend_rm_s5 = 0.70 * r_b4rm_48 + 0.50 * r_s5db_48
    blend_rm_s5_kel = (0.70 * r_b4rm_48 + 0.50 * r_s5db_48) * kel
    blend_all4 = 0.55 * r_b4rm_48 + 0.35 * r_s5db_48 + 0.25 * r_re_db_48 + 0.20 * r_vs5_db_24
    blend_all4_kel = blend_all4 * kel

    wpanels = {
        "rb_b4rm_12h": (t1, cap(r_b4rm_12, 2.5)),
        "rb_b4rm_24h": (t1, cap(r_b4rm_24, 2.5)),
        "rb_b4rm_48h_1x": (t1, cap(r_b4rm_48_1x, 1.8)),
        "rb_b4rm_48h_2x": (t1, cap(r_b4rm_48, 2.5)),
        "rb_b4rm_48h_3x": (t1, cap(r_b4rm_48_3x, 3.0)),
        "rb_b4rm_72h": (t1, cap(r_b4rm_72, 2.5)),
        "rb_b4rm_48h_ref": (t1, cap(r_b4rm_48_ref, 2.5)),
        "rb_b4rm_tsl12": (t1, cap(r_b4rm_tsl, 2.5)),
        "rb_b4rm_sl15": (t1, cap(r_b4rm_sl, 2.5)),
        "rb_b4rm_regx": (t1, cap(r_b4rm_regx, 2.5)),
        "rb_b4rm12_48h": (t1, cap(r_b4rm12_48, 2.5)),
        "rb_b4rm4_48h": (t1, cap(r_b4rm4_48, 2.5)),
        "rb_b4rm_48h_vt": (t1, cap(r_b4rm_48_vt, 2.5)),
        "rb_b4rm_48h_kel": (t1, cap(r_b4rm_48_kel, 2.5)),
        "rb_b4rm_24h_kel": (t1, cap(r_b4rm_24_kel, 2.5)),
        "rb_b4rm_48h_iv": (t1, cap(r_b4rm_48_iv, 2.5)),
        "rb_b4db_48h": (t1, cap(r_b4db_48, 2.5)),
        "rb_b4bo_48h": (t1, cap(r_b4bo_48, 2.5)),
        "rb_s5db_48h": (t1, cap(r_s5db_48, 2.5)),
        "rb_s5rm_48h": (t1, cap(r_s5rm_48, 2.5)),
        "rb_don_rm_48h": (t1, cap(r_don_rm_48, 2.5)),
        "rb_re_db_48h": (t1, cap(r_re_db_48, 2.5)),
        "rb_vs5_db_24h": (t1, cap(r_vs5_db_24, 2.5)),
        "rb_blend_rm_s5": (t1, cap(blend_rm_s5, 2.5)),
        "rb_blend_rm_s5_k": (t1, cap(blend_rm_s5_kel, 2.5)),
        "rb_blend_all4": (t1, cap(blend_all4, 2.5)),
        "rb_blend_all4_k": (t1, cap(blend_all4_kel, 2.5)),
    }
    return t1, wpanels


def main():
    t0 = time.time()
    bt_full, _, dboth_full, _, _, _, _, _ = soi.load_hourly()
    _, _, _, base_slip = s.cases["base"]
    fee_res = {}; flat_stats = {}

    for w, first, z in s.accounts():
        n = len(z) - 1; mark = s.prices(w, n); b = s.tape(w, z)
        pz, pb, _ = cap_strict.prefix(w, first, z)
        t1, wpanels = build_risk_burst_panels(first, z, b, pz, pb, bt_full, dboth_full)

        def run_one(key):
            ts, h = wpanels[key]
            out = {}
            for fbp in [0, 2, 5, 10]:
                lag = 5 if fbp == 10 else 1
                eq, st = br.exec_fee(z, ts, h, mark, b, 25, fbp, lag=lag, slip=base_slip)
                out[fbp] = (float((eq[-1] / 1000.0 - 1.0) * 100.0), float(st["stressDD"]), st)
            sg = np.sign(h)
            entries = int(((sg[1:] != 0) & (sg[1:] != sg[:-1])).sum()) + int((sg[0] != 0).sum())
            flat_pct = float((np.abs(h).sum(axis=1) < 1e-6).mean() * 100.0)
            avg_gr = float(np.abs(h).sum(axis=1).mean())
            return key, out, (flat_pct, entries, avg_gr)

        with ThreadPoolExecutor(max_workers=3) as pool:
            res = list(pool.map(run_one, list(wpanels.keys())))
        for key, out, fs in res:
            for fbp, val in out.items():
                fee_res.setdefault((key, fbp), {})[w] = val
            flat_stats.setdefault(key, []).append(fs)
        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b, pz, pb, wpanels; gc.collect()

    rows = []
    for k in sorted(flat_stats.keys()):
        def cagr_of(fbp):
            d = fee_res[(k, fbp)]
            pr = max(1e-6, (1 + d["older"][0]/100)*(1 + d["middle"][0]/100)*(1 + d["recent"][0]/100))
            return (pr ** (365/1395) - 1) * 100
        d5 = fee_res[(k, 5)]
        o, m, r = d5["older"][0], d5["middle"][0], d5["recent"][0]
        ddo, ddm, ddr = d5["older"][1], d5["middle"][1], d5["recent"][1]
        wdd = min(ddo, ddm, ddr)
        c5 = cagr_of(5); c2 = cagr_of(2)
        tot_to = sum(d5[w][2]["turnover"] for w in ("older", "middle", "recent"))
        tot_pf = sum(d5[w][2]["pnl"] + d5[w][2]["funding"] for w in ("older", "middle", "recent"))
        gmax = max(d5[w][2]["grossMax"] for w in ("older", "middle", "recent"))
        dead = sum(int(d5[w][2]["dead"] >= 0) for w in ("older", "middle", "recent"))
        trims = sum(int(d5[w][2].get("trims", 0)) for w in ("older", "middle", "recent"))
        fp = float(np.mean([x[0] for x in flat_stats[k]]))
        tr_yr = sum(x[1] for x in flat_stats[k]) / (1395 / 365)
        ag = float(np.mean([x[2] for x in flat_stats[k]]))
        rows.append(dict(
            rule=k, flat=round(fp, 1), tr_yr=int(round(tr_yr)), avg_g=round(ag, 2), gmax=round(gmax, 2),
            c0=round(cagr_of(0), 1), c2=round(c2, 1), c5=round(c5, 1), c10=round(cagr_of(10), 1),
            older=round(o, 1), mid=round(m, 1), rec=round(r, 1),
            ddo=round(ddo, 1), ddm=round(ddm, 1), ddr=round(ddr, 1), wdd=round(wdd, 1),
            cal5=round(c5 / max(0.1, abs(wdd)), 2), be=round(tot_pf / max(1e-12, tot_to) * 1e4, 1),
            trims=trims, dead=dead,
        ))
    df = pd.DataFrame(rows).sort_values("cal5", ascending=False)
    df.to_csv(BASE / "burst_risk_summary.csv", index=False)
    print("\n=== 27 RISK-SIZED SHORT-BURST SNIPERS (TRUE WARMUP, 2023-2026, SORTED BY 5bp CALMAR) ===")
    print(df.to_string(index=False))
    print(f"\nAll-3-pos @ 5bp: {int(((df.older>0)&(df.mid>0)&(df.rec>0)).sum())}/{len(df)} | Dead: {int(df.dead.sum())} | Trims: {int(df.trims.sum())}")


if __name__ == "__main__":
    main()
