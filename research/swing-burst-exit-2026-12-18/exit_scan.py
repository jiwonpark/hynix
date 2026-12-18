"""Step 1: Test ~40 'exit when the surge dies' rules vs fixed 48h timer (base_48h) and tp_8p_1m
on 2023-2026 (keeping 2022 strictly BLIND!), lev=5, true 29d warmup, sparse event-only holds.

All rules use the exact frozen rb_b4rm_48h_kel entry & risk-sizing, and are strictly causal &
independent of simulated account equity/fills/positions.
"""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "swing-burst-tpsl-2026-12-18"))
import tpsl_sweep as ts_mod
br = ts_mod.br; oos = ts_mod.oos; soi = ts_mod.soi; s = ts_mod.s; cs = ts_mod.cs


def get_exit_features(first, z, b, pz, pb):
    """Exact rb_b4rm_48h_kel inputs + causal 1h exit-signal features."""
    n = len(z) - 1; warm = len(pb)
    z_all = np.concatenate((pz[:-1], z))
    t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8")
    t1 = t1[t1 >= 60]
    off = 336
    t1_all = np.arange(int(t1[0]) + warm - off * 60, int(t1[-1]) + warm + 1, 60, dtype="i8")
    st = int(t1_all[0]) - 59
    zb = z_all[st:st + len(t1_all) * 60].reshape(len(t1_all), 60, 6, 6)
    O = zb[:, 0, :, 0]; H = zb[:, :, :, 1].max(axis=1); L = zb[:, :, :, 2].min(axis=1); C = zb[:, -1, :, 3]
    QV = zb[:, :, :, 5].sum(axis=1)

    r_all = oos.calc_risks_exact(z_all, t1_all)
    r_w = r_all[off:]
    room_w = np.sign(np.round(r_w[:, :, 0] - r_w[:, :, 1], 10)).astype("i1")
    del z_all

    ret1 = np.vstack([np.zeros((1, 6)), C[1:] / C[:-1] - 1.0])
    ret4 = np.vstack([np.zeros((4, 6)), C[4:] / C[:-4] - 1.0])
    ret8 = np.vstack([np.zeros((8, 6)), C[8:] / C[:-8] - 1.0])
    ret12 = np.vstack([np.zeros((12, 6)), C[12:] / C[:-12] - 1.0])
    v1 = np.maximum(pd.DataFrame(ret1).rolling(168, min_periods=24).std().to_numpy(), 0.001)
    va_avg = np.maximum(0.15, v1 * np.sqrt(8760.0)).mean(axis=1)[off:]
    z1 = ret1 / v1; z4 = ret4 / (v1 * 2.0)

    qv_med = pd.DataFrame(QV).rolling(168, min_periods=24).median().to_numpy()
    qv_rat = QV / np.maximum(qv_med, 1e-6)
    qv4_rat = pd.DataFrame(QV).rolling(4, min_periods=1).sum().to_numpy() / np.maximum(4.0 * qv_med, 1e-6)

    d4 = np.sign(ret4).astype("i1")
    b4_raw = np.where((np.abs(z4) > 2.0) & (qv4_rat > 2.0), d4, 0)[off:]
    trig = np.where(b4_raw == room_w, b4_raw, 0).astype("i1")
    kel = np.clip((0.65 / va_avg) ** 2.0, 0.10, 2.0)[:, None]
    rmag = np.where(trig > 0, r_w[:, :, 0], np.where(trig < 0, r_w[:, :, 1], 0.0)) * 2.5 * kel

    # Exit features
    ema6 = pd.DataFrame(C).ewm(span=6, adjust=False).mean().to_numpy()[off:]
    ema12 = pd.DataFrame(C).ewm(span=12, adjust=False).mean().to_numpy()[off:]
    ema24 = pd.DataFrame(C).ewm(span=24, adjust=False).mean().to_numpy()[off:]
    ema26 = pd.DataFrame(C).ewm(span=26, adjust=False).mean().to_numpy()[off:]
    macd = ema12 - ema26
    macd_sig = pd.DataFrame(macd).ewm(span=9, adjust=False).mean().to_numpy()
    macd_h = macd - macd_sig
    rng = (H - L) / np.maximum(O, 1e-12)
    atr24 = pd.DataFrame(rng).rolling(24, min_periods=6).mean().to_numpy()
    rng4_rat = (pd.DataFrame(rng).rolling(4, min_periods=1).mean().to_numpy() / np.maximum(atr24, 1e-6))[off:]

    feats = dict(
        O=O[off:], H=H[off:], L=L[off:], C=C[off:],
        z1=z1[off:], z4=z4[off:], ret4=ret4[off:], ret8=ret8[off:], ret12=ret12[off:],
        qv_rat=qv_rat[off:], qv4_rat=qv4_rat[off:],
        ema6=ema6, ema12=ema12, ema24=ema24, macd_h=macd_h,
        rng4_rat=rng4_rat, room=room_w,
    )
    return t1, trig, rmag, feats


def build_exit_schedule(z, t1, trig, rmag, F, *,
                        max_h=72, min_h=1, tp_pct=None,
                        mode="none", only_if_profit=False, gross_cap=2.5):
    """Build sparse event-only schedule for a 'surge-is-dead' exit rule."""
    n = len(z) - 1; M = len(t1)
    events = {}
    def add_ev(m, j, w):
        if m >= n - 1: return
        d = events.get(m)
        if d is None: events[m] = {j: w}
        else: d[j] = w

    hold_hrs = []
    C = F["C"]; O = F["O"]; H = F["H"]; L = F["L"]
    z1 = F["z1"]; z4 = F["z4"]; r4 = F["ret4"]; r8 = F["ret8"]; r12 = F["ret12"]
    qvr = F["qv_rat"]; qv4r = F["qv4_rat"]
    e6 = F["ema6"]; e12 = F["ema12"]; e24 = F["ema24"]
    mh = F["macd_h"]; rr4 = F["rng4_rat"]; rm = F["room"]

    for j in range(6):
        cl_1m = z[:, j, 3]
        i = 0
        while i < M:
            d = int(trig[i, j])
            if d == 0: i += 1; continue
            w0 = float(rmag[i, j])
            if w0 <= 0.0: i += 1; continue
            m_sig = int(t1[i])
            if m_sig >= n - 6: break
            ep = float(cl_1m[m_sig])
            add_ev(m_sig, j, d * w0)
            end_i = min(M - 1, i + max_h)
            pk_r = 0.0; stall_bars = 0; consec_brk = 0
            exited = False; exit_i = end_i

            k = i + 1
            while k <= end_i and k < M:
                mk_prev = int(t1[k - 1]); mk = int(t1[k]); el = k - i
                # Optional 1m-close TP check (same as tp_8p_1m)
                if tp_pct is not None:
                    seg = cl_1m[mk_prev + 1 : mk]
                    if len(seg) > 0:
                        rr = (seg / ep - 1.0) if d == 1 else (1.0 - seg / ep)
                        hits = np.where(rr >= tp_pct)[0]
                        if len(hits):
                            mm = mk_prev + 1 + int(hits[0])
                            add_ev(mm, j, 0.0)
                            hold_hrs.append((mm - m_sig) / 60.0)
                            exited = True; exit_i = k; break

                rv = float((cl_1m[mk] / ep - 1.0) if d == 1 else (1.0 - cl_1m[mk] / ep))
                if rv > pk_r: pk_r = rv; stall_bars = 0
                else: stall_bars += 1

                hit_tp = (tp_pct is not None and rv >= tp_pct)
                sig_dead = False
                if el >= min_h and (not only_if_profit or rv > 0.0):
                    if mode == "vol_dry_1x": sig_dead = qv4r[k, j] < 1.0
                    elif mode == "vol_dry_08x": sig_dead = qv4r[k, j] < 0.8
                    elif mode == "ema6": sig_dead = d * (C[k, j] - e6[k, j]) < 0
                    elif mode == "ema12": sig_dead = d * (C[k, j] - e12[k, j]) < 0
                    elif mode == "ema12_2b":
                        if d * (C[k, j] - e12[k, j]) < 0: consec_brk += 1
                        else: consec_brk = 0
                        sig_dead = consec_brk >= 2
                    elif mode == "ema24": sig_dead = d * (C[k, j] - e24[k, j]) < 0
                    elif mode == "rev_15s": sig_dead = d * z1[k, j] < -1.5
                    elif mode == "rev_20s": sig_dead = d * z1[k, j] < -2.0
                    elif mode == "rev_vol": sig_dead = (d * z1[k, j] < -1.5) and (qvr[k, j] > 2.0)
                    elif mode == "rev_4h_15s": sig_dead = d * z4[k, j] < -1.5
                    elif mode == "rev_engulf":
                        body = abs(C[k, j] - O[k, j]) / max(H[k, j] - L[k, j], 1e-12)
                        pbody = abs(C[k - 1, j] - O[k - 1, j])
                        sig_dead = (d * (C[k, j] - O[k, j]) < 0) and (body > 0.60) and (abs(C[k, j] - O[k, j]) > pbody)
                    elif mode == "mom_4h": sig_dead = d * r4[k, j] < 0
                    elif mode == "mom_8h": sig_dead = d * r8[k, j] < 0
                    elif mode == "mom_12h": sig_dead = d * r12[k, j] < 0
                    elif mode == "macd": sig_dead = d * mh[k, j] < 0
                    elif mode == "stall_12": sig_dead = stall_bars >= 12
                    elif mode == "stall_18": sig_dead = stall_bars >= 18
                    elif mode == "stall_24": sig_dead = stall_bars >= 24
                    elif mode == "rng_cool": sig_dead = rr4[k, j] < 0.8
                    elif mode == "room_flip": sig_dead = rm[k, j] == -d

                if hit_tp or sig_dead or k == end_i:
                    add_ev(mk, j, 0.0)
                    hold_hrs.append(float(el))
                    exited = True; exit_i = k; break
                k += 1
            i = exit_i

    if not events:
        return t1[:1].copy(), np.zeros((1, 6), dtype="f8"), hold_hrs
    ts = np.array(sorted(events.keys()), dtype="i8")
    h = np.zeros((len(ts), 6), dtype="f8")
    cur = np.zeros(6, dtype="f8")
    for idx, m in enumerate(ts):
        for j, w in events[int(m)].items():
            cur[j] = w
        h[idx] = cur
    return ts, np.ascontiguousarray(soi.cap_gross(h, gross_cap)), hold_hrs


SPECS = [
    # Baselines
    ("base_48h",       dict(max_h=48, mode="none")),
    ("tp_8p_1m",       dict(max_h=48, tp_pct=0.08, mode="none")),
    ("tp_8p_72h",      dict(max_h=72, tp_pct=0.08, mode="none")),
    ("tp_8p_96h",      dict(max_h=96, tp_pct=0.08, mode="none")),
    # 1. Volume dries up
    ("vol_dry_1x",     dict(max_h=96, min_h=4, mode="vol_dry_1x")),
    ("vol_dry_08x",    dict(max_h=96, min_h=4, mode="vol_dry_08x")),
    ("vol_dry_1x_m12", dict(max_h=96, min_h=12, mode="vol_dry_1x")),
    ("vol_dry_1x_48",  dict(max_h=48, min_h=4, mode="vol_dry_1x")),
    ("vol_dry_prof",   dict(max_h=72, min_h=4, mode="vol_dry_1x", only_if_profit=True)),
    # 2. Fast EMA break
    ("ema6_brk",       dict(max_h=96, min_h=2, mode="ema6")),
    ("ema12_brk",      dict(max_h=96, min_h=2, mode="ema12")),
    ("ema12_brk_m6",   dict(max_h=96, min_h=6, mode="ema12")),
    ("ema12_brk_m12",  dict(max_h=96, min_h=12, mode="ema12")),
    ("ema12_brk_2b",   dict(max_h=96, min_h=4, mode="ema12_2b")),
    ("ema12_brk_48",   dict(max_h=48, min_h=4, mode="ema12")),
    ("ema12_brk_prof", dict(max_h=72, min_h=4, mode="ema12", only_if_profit=True)),
    ("ema24_brk",      dict(max_h=96, min_h=4, mode="ema24")),
    ("ema24_brk_48",   dict(max_h=48, min_h=4, mode="ema24")),
    # 3. Opposite reversal candle
    ("rev_15s",        dict(max_h=72, min_h=1, mode="rev_15s")),
    ("rev_20s",        dict(max_h=72, min_h=1, mode="rev_20s")),
    ("rev_20s_48",     dict(max_h=48, min_h=1, mode="rev_20s")),
    ("rev_vol",        dict(max_h=72, min_h=1, mode="rev_vol")),
    ("rev_4h_15s",     dict(max_h=72, min_h=4, mode="rev_4h_15s")),
    ("rev_engulf",     dict(max_h=72, min_h=2, mode="rev_engulf")),
    # 4. Momentum flips / stalled breakout
    ("mom_4h_m8",      dict(max_h=96, min_h=8, mode="mom_4h")),
    ("mom_8h_m12",     dict(max_h=96, min_h=12, mode="mom_8h")),
    ("mom_12h_m12",    dict(max_h=96, min_h=12, mode="mom_12h")),
    ("macd_m6",        dict(max_h=96, min_h=6, mode="macd")),
    ("stall_12h",      dict(max_h=96, min_h=12, mode="stall_12")),
    ("stall_18h",      dict(max_h=96, min_h=18, mode="stall_18")),
    ("stall_24h",      dict(max_h=96, min_h=24, mode="stall_24")),
    # 5. Range contraction & 30d regime flip
    ("rng_cool",       dict(max_h=96, min_h=4, mode="rng_cool")),
    ("rng_cool_m12",   dict(max_h=96, min_h=12, mode="rng_cool")),
    ("room_flip_96",   dict(max_h=96, min_h=1, mode="room_flip")),
    # 6. Combos with TP +8%
    ("tp8_ema12_m12",  dict(max_h=72, min_h=12, tp_pct=0.08, mode="ema12")),
    ("tp8_ema12_prof", dict(max_h=72, min_h=4, tp_pct=0.08, mode="ema12", only_if_profit=True)),
    ("tp8_ema24_72",   dict(max_h=72, min_h=4, tp_pct=0.08, mode="ema24")),
    ("tp8_rev20s_48",  dict(max_h=48, min_h=1, tp_pct=0.08, mode="rev_20s")),
    ("tp8_rev_vol_48", dict(max_h=48, min_h=1, tp_pct=0.08, mode="rev_vol")),
    ("tp8_voldry_m12", dict(max_h=72, min_h=12, tp_pct=0.08, mode="vol_dry_1x")),
    ("tp8_stall_24h",  dict(max_h=72, min_h=24, tp_pct=0.08, mode="stall_24")),
    ("tp8_mom12h",     dict(max_h=72, min_h=12, tp_pct=0.08, mode="mom_12h")),
    ("tp8_room_flip",  dict(max_h=96, min_h=1, tp_pct=0.08, mode="room_flip")),
]


def main():
    t0 = time.time()
    _, _, _, base_slip = s.cases["base"]
    fee_res = {}; meta_stats = {}

    for w, first, z in s.accounts():
        n = len(z) - 1; mark = s.prices(w, n); b = s.tape(w, z)
        pz, pb, _ = cs.prefix(w, first, z)
        t1, trig, rmag, F = get_exit_features(first, z, b, pz, pb)

        def run_one(item):
            name, kw = item
            ts, h, hrs = build_exit_schedule(z, t1, trig, rmag, F, **kw)
            out = {}
            for fbp in [0, 2, 5, 10]:
                lag = 5 if fbp == 10 else 1
                eq, st = br.exec_fee(z, ts, h, mark, b, 25, fbp, lag=lag, slip=base_slip)
                out[fbp] = (float((eq[-1] / 1000.0 - 1.0) * 100.0), float(st["stressDD"]), st)
            dt = np.diff(np.r_[ts, n]).astype("f8")
            tot_t = max(1.0, dt.sum())
            cflat = float(((np.abs(h) < 1e-6).mean(axis=1) * dt).sum() / tot_t * 100.0)
            avg_g = float((np.abs(h).sum(axis=1) * dt).sum() / tot_t)
            sg = np.sign(h)
            entries = int(((sg[1:] != 0) & (sg[1:] != sg[:-1])).sum()) + int((sg[0] != 0).sum())
            return name, out, (cflat, entries, avg_g, hrs)

        with ThreadPoolExecutor(max_workers=4) as pool:
            res = list(pool.map(run_one, SPECS))
        for name, out, ms in res:
            for fbp, val in out.items():
                fee_res.setdefault((name, fbp), {})[w] = val
            meta_stats.setdefault(name, []).append(ms)
        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b, pz, pb, F; gc.collect()

    rows = []
    for name, _ in SPECS:
        def cagr_of(fbp):
            d = fee_res[(name, fbp)]
            pr = max(1e-6, (1 + d["older"][0]/100)*(1 + d["middle"][0]/100)*(1 + d["recent"][0]/100))
            return (pr ** (365/1395) - 1) * 100
        d5 = fee_res[(name, 5)]
        o, m, r = d5["older"][0], d5["middle"][0], d5["recent"][0]
        wdd = min(d5["older"][1], d5["middle"][1], d5["recent"][1])
        c5 = cagr_of(5)
        tot_to = sum(d5[w][2]["turnover"] for w in ("older", "middle", "recent"))
        tot_pf = sum(d5[w][2]["pnl"] + d5[w][2]["funding"] for w in ("older", "middle", "recent"))
        gmax = max(d5[w][2]["grossMax"] for w in ("older", "middle", "recent"))
        forced = sum(int(d5[w][2]["forced"]) for w in ("older", "middle", "recent"))
        dead = sum(int(d5[w][2]["dead"] >= 0) for w in ("older", "middle", "recent"))
        cf = float(np.mean([x[0] for x in meta_stats[name]]))
        tr_yr = sum(x[1] for x in meta_stats[name]) / (1395 / 365)
        ag = float(np.mean([x[2] for x in meta_stats[name]]))
        all_hrs = [h_ for x in meta_stats[name] for h_ in x[3]]
        med_h = float(np.median(all_hrs)) if all_hrs else 0.0
        rows.append(dict(
            rule=name, med_h=round(med_h, 0), cflat=round(cf, 1), tr_yr=int(round(tr_yr)),
            avg_g=round(ag, 2), gmax=round(gmax, 2),
            c2=round(cagr_of(2), 1), c5=round(c5, 1), c10=round(cagr_of(10), 1),
            older=round(o, 1), mid=round(m, 1), rec=round(r, 1),
            wdd=round(wdd, 1), cal5=round(c5 / max(0.1, abs(wdd)), 2),
            be=round(tot_pf / max(1e-12, tot_to) * 1e4, 1), forced=forced, dead=dead,
        ))
    df = pd.DataFrame(rows).sort_values("cal5", ascending=False)
    df.to_csv(BASE / "exit_scan_2023_2026.csv", index=False)
    print(f"\n=== ALL {len(SPECS)} 'EXIT WHEN SURGE DIES' RULES (2023-2026, SORTED BY 5bp CALMAR) ===")
    print(df.to_string(index=False))
    print(f"\nAll-3-pos @ 5bp: {int(((df.older>0)&(df.mid>0)&(df.rec>0)).sum())}/{len(df)} | Forced: {int(df.forced.sum())} | Dead: {int(df.dead.sum())}")


if __name__ == "__main__":
    main()
