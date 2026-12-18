"""Step 1: Test No-Chase / EMA48-Extension & Pullback-Entry filters on rb_b4rm_48h_kel & tp_8p_1m
(2023-2026 ONLY — keeping 2022 strictly BLIND!).

Directly addresses entries like ETH Nov 21 2026 (#81), where price was already stretched -12.6%
below EMA48 (>2.5σ) right at a local bottom. Strictly causal & position-independent.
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


def get_nc_inputs(first, z, b, pz, pb):
    n = len(z) - 1; warm = len(pb)
    z_all = np.concatenate((pz[:-1], z))
    t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8")
    t1 = t1[t1 >= 60]
    off = 336
    t1_all = np.arange(int(t1[0]) + warm - off * 60, int(t1[-1]) + warm + 1, 60, dtype="i8")
    st = int(t1_all[0]) - 59
    zb = z_all[st:st + len(t1_all) * 60].reshape(len(t1_all), 60, 6, 6)
    C = zb[:, -1, :, 3]; QV = zb[:, :, :, 5].sum(axis=1)

    r_all = oos.calc_risks_exact(z_all, t1_all)
    r_w = r_all[off:]
    room_w = np.sign(np.round(r_w[:, :, 0] - r_w[:, :, 1], 10)).astype("i1")
    del z_all

    ret1 = np.vstack([np.zeros((1, 6)), C[1:] / C[:-1] - 1.0])
    ret4 = np.vstack([np.zeros((4, 6)), C[4:] / C[:-4] - 1.0])
    v1 = np.maximum(pd.DataFrame(ret1).rolling(168, min_periods=24).std().to_numpy(), 0.001)
    v24 = v1 * np.sqrt(24.0)
    va_avg = np.maximum(0.15, v1 * np.sqrt(8760.0)).mean(axis=1)[off:]
    z4 = ret4 / (v1 * 2.0)
    qv_med = pd.DataFrame(QV).rolling(168, min_periods=24).median().to_numpy()
    qv4_rat = pd.DataFrame(QV).rolling(4, min_periods=1).sum().to_numpy() / np.maximum(4.0 * qv_med, 1e-6)

    d4 = np.sign(ret4).astype("i1")
    b4_raw = np.where((np.abs(z4) > 2.0) & (qv4_rat > 2.0), d4, 0)[off:]
    trig = np.where(b4_raw == room_w, b4_raw, 0).astype("i1")
    kel = np.clip((0.65 / va_avg) ** 2.0, 0.10, 2.0)[:, None]
    rmag = np.where(trig > 0, r_w[:, :, 0], np.where(trig < 0, r_w[:, :, 1], 0.0)) * 2.5 * kel

    ema48 = pd.DataFrame(C).ewm(span=48, adjust=False).mean().to_numpy()[off:]
    sma168 = pd.DataFrame(C).rolling(168, min_periods=48).mean().to_numpy()[off:]
    Cw = C[off:]; v24w = v24[off:]
    ext48_pct = (Cw / ema48 - 1.0) * 100.0
    ext48_sig = (Cw / ema48 - 1.0) / np.maximum(v24w, 0.005)
    ext168_sig = (Cw / sma168 - 1.0) / np.maximum(v24w * np.sqrt(7.0), 0.01)
    return t1, trig, rmag, v24w, ext48_sig, ext48_pct, ext168_sig, room_w


def build_nc_schedule(z, t1, trig, rmag, ext48_sig, ext48_pct, ext168_sig, room_w, *,
                      hold_h=48, tp_pct=0.08, sl_pct=None,
                      min_sig=None, max_sig=None, min_pct=None, max_pct=None, max_s7=None,
                      delay_h_gt=None, delay_thr=2.0, pb_target_sig=None, pb_expire_h=24,
                      half_gt_sig=None, tp_cooldown_h=0, sl_cooldown_h=0, gross_cap=2.5):
    n = len(z) - 1; M = len(t1)
    events = {}
    def add_ev(m, j, w):
        if m >= n - 1: return
        d = events.get(m)
        if d is None: events[m] = {j: w}
        else: d[j] = w

    for j in range(6):
        cl_1m = z[:, j, 3]
        i = 0; next_ok = 0
        # Pending pullback/delay order: (dir, w0, ready_i, expire_i, need_pb_sig)
        pend = None
        while i < M:
            # Check pending order first
            enter_d = 0; enter_w = 0.0
            if pend is not None:
                pd_, pw_, p_ready, p_exp, p_pb = pend
                if i > p_exp or room_w[i, j] == -pd_:
                    pend = None
                elif i >= next_ok and i >= p_ready:
                    e48 = pd_ * float(ext48_sig[i, j])
                    if p_pb is None or e48 <= p_pb:
                        enter_d = pd_; enter_w = pw_; pend = None

            if enter_d == 0 and i >= next_ok:
                d = int(trig[i, j])
                if d != 0:
                    w0 = float(rmag[i, j])
                    if w0 > 0.0:
                        e_s = d * float(ext48_sig[i, j])
                        e_p = d * float(ext48_pct[i, j])
                        e_7 = d * float(ext168_sig[i, j]) if np.isfinite(ext168_sig[i, j]) else 0.0
                        ok = True
                        if min_sig is not None and e_s < min_sig: ok = False
                        if max_sig is not None and e_s > max_sig: ok = False
                        if min_pct is not None and e_p < min_pct: ok = False
                        if max_pct is not None and e_p > max_pct: ok = False
                        if max_s7 is not None and e_7 > max_s7: ok = False

                        if ok and (delay_h_gt is not None or pb_target_sig is not None) and e_s > delay_thr:
                            # Defer entry instead of chasing!
                            rdy = i + (delay_h_gt if delay_h_gt is not None else 1)
                            exp = i + (pb_expire_h if pb_target_sig is not None else delay_h_gt)
                            pend = (d, w0, rdy, exp, pb_target_sig)
                        elif ok:
                            if half_gt_sig is not None and e_s > half_gt_sig:
                                w0 *= 0.5
                            enter_d = d; enter_w = w0

            if enter_d == 0:
                i += 1; continue

            m_sig = int(t1[i])
            if m_sig >= n - 6: break
            ep = float(cl_1m[m_sig])
            add_ev(m_sig, j, enter_d * enter_w)
            end_i = min(M - 1, i + hold_h)
            exited = False; exit_i = end_i; was_tp = False; was_sl = False

            k = i + 1
            while k <= end_i and k < M:
                mk_prev = int(t1[k - 1]); mk = int(t1[k])
                if tp_pct is not None or sl_pct is not None:
                    seg = cl_1m[mk_prev + 1 : mk]
                    if len(seg) > 0:
                        rr = (seg / ep - 1.0) if enter_d == 1 else (1.0 - seg / ep)
                        for o, rv in enumerate(rr):
                            if tp_pct is not None and rv >= tp_pct:
                                add_ev(mk_prev + 1 + o, j, 0.0); exited = True; was_tp = True; exit_i = k; break
                            if sl_pct is not None and rv <= -sl_pct:
                                add_ev(mk_prev + 1 + o, j, 0.0); exited = True; was_sl = True; exit_i = k; break
                        if exited: break
                rv = float((cl_1m[mk] / ep - 1.0) if enter_d == 1 else (1.0 - cl_1m[mk] / ep))
                hit_tp = (tp_pct is not None and rv >= tp_pct)
                hit_sl = (sl_pct is not None and rv <= -sl_pct)
                if hit_tp or hit_sl or k == end_i:
                    add_ev(mk, j, 0.0); was_tp = hit_tp; was_sl = hit_sl; exit_i = k; break
                k += 1

            pend = None
            cd = tp_cooldown_h if was_tp else (sl_cooldown_h if was_sl else 0)
            next_ok = exit_i + cd
            i = exit_i

    if not events:
        return t1[:1].copy(), np.zeros((1, 6), dtype="f8")
    ts = np.array(sorted(events.keys()), dtype="i8")
    h = np.zeros((len(ts), 6), dtype="f8")
    cur = np.zeros(6, dtype="f8")
    for idx, m in enumerate(ts):
        for j, w in events[int(m)].items(): cur[j] = w
        h[idx] = cur
    return ts, np.ascontiguousarray(soi.cap_gross(h, gross_cap))


SPECS = [
    ("base_48h",        dict(tp_pct=None)),
    ("tp_8p_1m",        dict(tp_pct=0.08)),
    # Skip < min_sig (dead-cat whipsaws near EMA48)
    ("tp8_min05",       dict(tp_pct=0.08, min_sig=0.5)),
    ("tp8_min075",      dict(tp_pct=0.08, min_sig=0.75)),
    ("tp8_min10",       dict(tp_pct=0.08, min_sig=1.0)),
    # Skip > max_sig (no-chase when stretched past EMA48)
    ("tp8_max15",       dict(tp_pct=0.08, max_sig=1.5)),
    ("tp8_max20",       dict(tp_pct=0.08, max_sig=2.0)),
    ("tp8_max25",       dict(tp_pct=0.08, max_sig=2.5)),
    ("tp8_max30",       dict(tp_pct=0.08, max_sig=3.0)),
    ("base_max20",      dict(tp_pct=None, max_sig=2.0)),
    ("base_max25",      dict(tp_pct=None, max_sig=2.5)),
    # Sweet-spot band [lo, hi] in sigma
    ("tp8_b_05_20",     dict(tp_pct=0.08, min_sig=0.5, max_sig=2.0)),
    ("tp8_b_05_25",     dict(tp_pct=0.08, min_sig=0.5, max_sig=2.5)),
    ("tp8_b_05_30",     dict(tp_pct=0.08, min_sig=0.5, max_sig=3.0)),
    ("tp8_b_075_20",    dict(tp_pct=0.08, min_sig=0.75, max_sig=2.0)),
    ("tp8_b_10_25",     dict(tp_pct=0.08, min_sig=1.0, max_sig=2.5)),
    ("base_b_05_20",    dict(tp_pct=None, min_sig=0.5, max_sig=2.0)),
    # Delay / pullback instead of skipping > 2.0σ
    ("tp8_del6_gt2",    dict(tp_pct=0.08, delay_h_gt=6, delay_thr=2.0)),
    ("tp8_del12_gt2",   dict(tp_pct=0.08, delay_h_gt=12, delay_thr=2.0)),
    ("tp8_del24_gt2",   dict(tp_pct=0.08, delay_h_gt=24, delay_thr=2.0)),
    ("tp8_pb15_gt2",    dict(tp_pct=0.08, pb_target_sig=1.5, delay_thr=2.0, pb_expire_h=24)),
    ("tp8_pb10_gt2",    dict(tp_pct=0.08, pb_target_sig=1.0, delay_thr=2.0, pb_expire_h=24)),
    ("tp8_half_gt2",    dict(tp_pct=0.08, half_gt_sig=2.0)),
    ("tp8_min05_hgt2",  dict(tp_pct=0.08, min_sig=0.5, half_gt_sig=2.0)),
    # Raw % distance from EMA48 (simplest human rule)
    ("tp8_max6p",       dict(tp_pct=0.08, max_pct=6.0)),
    ("tp8_max8p",       dict(tp_pct=0.08, max_pct=8.0)),
    ("tp8_max10p",      dict(tp_pct=0.08, max_pct=10.0)),
    ("tp8_b_1_8p",      dict(tp_pct=0.08, min_pct=1.0, max_pct=8.0)),
    ("tp8_b_2_10p",     dict(tp_pct=0.08, min_pct=2.0, max_pct=10.0)),
    # SMA7d no-chase & post-TP cooldown
    ("tp8_s7_max20",    dict(tp_pct=0.08, max_s7=2.0)),
    ("tp8_s7_max25",    dict(tp_pct=0.08, max_s7=2.5)),
    ("tp8_cd6h",        dict(tp_pct=0.08, tp_cooldown_h=6)),
    ("tp8_cd12h",       dict(tp_pct=0.08, tp_cooldown_h=12)),
    ("tp8_cd24h",       dict(tp_pct=0.08, tp_cooldown_h=24)),
]


def main():
    t0 = time.time()
    _, _, _, base_slip = s.cases["base"]
    fee_res = {}; meta_stats = {}

    for w, first, z in s.accounts():
        n = len(z) - 1; mark = s.prices(w, n); b = s.tape(w, z)
        pz, pb, _ = cs.prefix(w, first, z)
        t1, trig, rmag, v24w, e48s, e48p, e168s, room_w = get_nc_inputs(first, z, b, pz, pb)

        def run_one(item):
            name, kw = item
            ts, h = build_nc_schedule(z, t1, trig, rmag, e48s, e48p, e168s, room_w, **kw)
            out = {}
            for fbp in [2, 5, 10]:
                lag = 5 if fbp == 10 else 1
                eq, st = br.exec_fee(z, ts, h, mark, b, 25, fbp, lag=lag, slip=base_slip)
                out[fbp] = (float((eq[-1] / 1000.0 - 1.0) * 100.0), float(st["stressDD"]), st)
            dt = np.diff(np.r_[ts, n]).astype("f8")
            tot_t = max(1.0, dt.sum())
            cflat = float(((np.abs(h) < 1e-6).mean(axis=1) * dt).sum() / tot_t * 100.0)
            avg_g = float((np.abs(h).sum(axis=1) * dt).sum() / tot_t)
            sg = np.sign(h)
            entries = int(((sg[1:] != 0) & (sg[1:] != sg[:-1])).sum()) + int((sg[0] != 0).sum())
            return name, out, (cflat, entries, avg_g)

        with ThreadPoolExecutor(max_workers=4) as pool:
            res = list(pool.map(run_one, SPECS))
        for name, out, ms in res:
            for fbp, val in out.items():
                fee_res.setdefault((name, fbp), {})[w] = val
            meta_stats.setdefault(name, []).append(ms)
        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b, pz, pb; gc.collect()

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
        rows.append(dict(
            rule=name, cflat=round(cf, 1), tr_yr=int(round(tr_yr)), avg_g=round(ag, 2), gmax=round(gmax, 2),
            c2=round(cagr_of(2), 1), c5=round(c5, 1), c10=round(cagr_of(10), 1),
            older=round(o, 1), mid=round(m, 1), rec=round(r, 1),
            wdd=round(wdd, 1), cal5=round(c5 / max(0.1, abs(wdd)), 2),
            be=round(tot_pf / max(1e-12, tot_to) * 1e4, 1), forced=forced, dead=dead,
        ))
    df = pd.DataFrame(rows).sort_values("cal5", ascending=False)
    df.to_csv(BASE / "nc_scan_2023_2026.csv", index=False)
    print(f"\n=== ALL {len(SPECS)} NO-CHASE / EMA48-EXTENSION FILTERS (2023-2026, SORTED BY 5bp CALMAR) ===")
    print(df.to_string(index=False))
    print(f"\nAll-3-pos @ 5bp: {int(((df.older>0)&(df.mid>0)&(df.rec>0)).sum())}/{len(df)} | Forced: {int(df.forced.sum())} | Dead: {int(df.dead.sum())}")


if __name__ == "__main__":
    main()
