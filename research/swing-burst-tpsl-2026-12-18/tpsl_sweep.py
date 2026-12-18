"""Step 2: Strict trim.so sweep of data-driven TP / SL / TSL / Partial-TP / Time-Stop rules
on top of frozen rb_b4rm_48h_kel (lev=5, TRUE 29d warmup, 2023-2026 ONLY — 2022 stays 100% blind!).

Every rule is strictly causal & independent of simulated account equity/fills/positions:
it tracks only the hypothetical entry close price and vol24h of the signal stream.
Supports BOTH 1h-close evaluation AND exact 1m-close intrabar trigger evaluation (executed at m+1
in trim.so with lag=1, zero lookahead, using a sparse event-driven union timestamp schedule).
"""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "swing-vol-burst-2026-12-18"))
import burst_risk_sized as brs
br = brs.br; oos = brs.oos; soi = brs.soi; s = brs.s; cs = brs.cap_strict


def get_base_inputs(first, z, b, pz, pb):
    """Exact rb_b4rm_48h_kel triggers, entry risk weights, and vol24h on 1h grid t1."""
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
    va_avg = np.maximum(0.15, v1 * np.sqrt(8760.0)).mean(axis=1)[off:]
    v24 = (v1 * np.sqrt(24.0))[off:]
    z4 = ret4 / (v1 * 2.0)
    qv_med = pd.DataFrame(QV).rolling(168, min_periods=24).median().to_numpy()
    qv4_rat = pd.DataFrame(QV).rolling(4, min_periods=1).sum().to_numpy() / np.maximum(4.0 * qv_med, 1e-6)
    d4 = np.sign(ret4).astype("i1")
    b4_raw = np.where((np.abs(z4) > 2.0) & (qv4_rat > 2.0), d4, 0)[off:]
    trig = np.where(b4_raw == room_w, b4_raw, 0).astype("i1")

    kel = np.clip((0.65 / va_avg) ** 2.0, 0.10, 2.0)[:, None]
    rmag = np.where(trig > 0, r_w[:, :, 0], np.where(trig < 0, r_w[:, :, 1], 0.0)) * 2.5 * kel
    return t1, trig, rmag, v24


def build_schedule(z, t1, trig, rmag, v24, *,
                   hold_h=48, sl_pct=None, tp_pct=None, sl_sig=None, tp_sig=None,
                   intrabar_1m=False, arm_sig=None, tsl_sig=None, tsl_pct=None, be_sig=None,
                   part_pct=None, part_sig=None, part_frac=0.5, part_be=False,
                   cut_h=None, cut_thr_sig=0.0, cut_frac=1.0,
                   win_ext_h=None, win_ext_thr=0.0,
                   cooldown_h=0, lock_until_hold=False, gross_cap=2.5):
    """Build exact sparse (ts, h) weight schedule with event-driven TP/SL/TSL/time-stop exits.
    Returns (ts, h) where ts is strictly sorted int64 minute indices in [t1[0], n-2], capped at gross_cap.
    When intrabar_1m=True, SL/TP/TSL/partial are evaluated on 1m close prices inside each hour
    (executed at m + lag in trim.so, strictly causal, zero lookahead!).
    """
    n = len(z) - 1
    M = len(t1)
    # Per-coin event list: (minute, new_signed_weight)
    events = {}  # minute -> dict or list of (j, new_w)
    def add_ev(m, j, w):
        if m >= n - 1: return
        d = events.get(m)
        if d is None: events[m] = {j: w}
        else: d[j] = w

    for j in range(6):
        cl_1m = z[:, j, 3]
        i = 0
        next_allowed_i = 0
        while i < M:
            if i < next_allowed_i:
                i += 1; continue
            d = int(trig[i, j])
            if d == 0:
                i += 1; continue
            w0 = float(rmag[i, j])
            if w0 <= 0.0:
                i += 1; continue

            m_sig = int(t1[i])
            if m_sig >= n - 6: break
            ep = float(cl_1m[m_sig])  # signal-bar close (known at m_sig)
            vv = float(v24[i, j])
            sl_th = None
            if sl_pct is not None: sl_th = -abs(sl_pct)
            if sl_sig is not None: sl_th = -abs(sl_sig) * vv if sl_th is None else max(sl_th, -abs(sl_sig) * vv)
            tp_th = None
            if tp_pct is not None: tp_th = abs(tp_pct)
            if tp_sig is not None: tp_th = abs(tp_sig) * vv if tp_th is None else min(tp_th, abs(tp_sig) * vv)
            pt_th = None
            if part_pct is not None: pt_th = abs(part_pct)
            if part_sig is not None: pt_th = abs(part_sig) * vv

            cur_w = d * w0
            add_ev(m_sig, j, cur_w)
            orig_end_i = min(M - 1, i + hold_h)
            end_i = orig_end_i
            pk_r = 0.0
            be_armed = False
            tsl_armed = (arm_sig is None) and (tsl_sig is not None or tsl_pct is not None)
            part_done = False
            cut_done = False
            ext_done = False
            exited = False
            exit_i = end_i

            k = i + 1
            while k <= end_i and k < M:
                mk_prev = int(t1[k - 1])
                mk = int(t1[k])
                elapsed_h = k - i

                # Optional 1m-close intrabar check on (mk_prev .. mk-1]
                if intrabar_1m and (sl_th is not None or tp_th is not None or tsl_sig is not None or tsl_pct is not None or be_sig is not None or pt_th is not None):
                    seg = cl_1m[mk_prev + 1 : mk]
                    if len(seg) > 0:
                        rr = (seg / ep - 1.0) if d == 1 else (1.0 - seg / ep)
                        for o, rv in enumerate(rr):
                            rv = float(rv)
                            if rv > pk_r: pk_r = rv
                            mm = mk_prev + 1 + o
                            if be_sig is not None and not be_armed and rv >= be_sig * vv:
                                be_armed = True
                            if arm_sig is not None and not tsl_armed and rv >= arm_sig * vv:
                                tsl_armed = True
                            if pt_th is not None and not part_done and rv >= pt_th:
                                part_done = True
                                cur_w = d * w0 * (1.0 - part_frac)
                                add_ev(mm, j, cur_w)
                                if part_be: be_armed = True
                            hit_exit = False
                            if tp_th is not None and rv >= tp_th: hit_exit = True
                            if sl_th is not None and rv <= sl_th: hit_exit = True
                            if be_armed and rv <= 0.0: hit_exit = True
                            if tsl_armed:
                                dd_th = tsl_sig * vv if tsl_sig is not None else tsl_pct
                                if rv <= pk_r - dd_th: hit_exit = True
                            if hit_exit:
                                add_ev(mm, j, 0.0)
                                exited = True; exit_i = k
                                break
                        if exited:
                            break

                # 1h close check at mk
                rv = float((cl_1m[mk] / ep - 1.0) if d == 1 else (1.0 - cl_1m[mk] / ep))
                if rv > pk_r: pk_r = rv
                if be_sig is not None and not be_armed and rv >= be_sig * vv:
                    be_armed = True
                if arm_sig is not None and not tsl_armed and rv >= arm_sig * vv:
                    tsl_armed = True
                if pt_th is not None and not part_done and rv >= pt_th:
                    part_done = True
                    cur_w = d * w0 * (1.0 - part_frac)
                    add_ev(mk, j, cur_w)
                    if part_be: be_armed = True

                hit_exit = False
                if tp_th is not None and rv >= tp_th: hit_exit = True
                if sl_th is not None and rv <= sl_th: hit_exit = True
                if be_armed and rv <= 0.0: hit_exit = True
                if tsl_armed:
                    dd_th = tsl_sig * vv if tsl_sig is not None else tsl_pct
                    if rv <= pk_r - dd_th: hit_exit = True

                if not hit_exit and cut_h is not None and not cut_done and elapsed_h == cut_h:
                    cut_done = True
                    if rv < cut_thr_sig * vv:
                        if cut_frac >= 0.999:
                            hit_exit = True
                        else:
                            cur_w *= (1.0 - cut_frac)
                            add_ev(mk, j, cur_w)

                if not hit_exit and win_ext_h is not None and not ext_done and elapsed_h == hold_h:
                    ext_done = True
                    if rv > win_ext_thr * vv:
                        end_i = min(M - 1, i + win_ext_h)

                if hit_exit or k == end_i:
                    add_ev(mk, j, 0.0)
                    exited = True; exit_i = k
                    break
                k += 1

            if lock_until_hold:
                next_allowed_i = orig_end_i + cooldown_h
            else:
                next_allowed_i = exit_i + cooldown_h
            # Note: in original hold_burst_risk, on the exit bar it immediately re-enters if trig[exit_i] != 0!
            # Matching that exact behavior when cooldown_h == 0 (if exit_i was on t1).
            i = next_allowed_i

    if not events:
        return t1[:1].copy(), np.zeros((1, 6), dtype="f8")
    # Build sorted sparse schedule
    ts = np.array(sorted(events.keys()), dtype="i8")
    h = np.zeros((len(ts), 6), dtype="f8")
    cur = np.zeros(6, dtype="f8")
    for idx, m in enumerate(ts):
        for j, w in events[int(m)].items():
            cur[j] = w
        h[idx] = cur
    # Apply gross cap at every event row (preserving exact timing)
    h = soi.cap_gross(h, gross_cap)
    return ts, np.ascontiguousarray(h)


SPECS = [
    # Baselines
    ("base_48h", dict(hold_h=48)),
    ("base_36h", dict(hold_h=36)),
    ("base_72h", dict(hold_h=72)),
    # 1h-close Fixed % SL
    ("sl_4p_1h", dict(sl_pct=0.04)),
    ("sl_6p_1h", dict(sl_pct=0.06)),
    ("sl_8p_1h", dict(sl_pct=0.08)),
    ("sl_10p_1h", dict(sl_pct=0.10)),
    # 1m-close Fixed % SL (exact lag=1)
    ("sl_6p_1m", dict(sl_pct=0.06, intrabar_1m=True)),
    ("sl_8p_1m", dict(sl_pct=0.08, intrabar_1m=True)),
    ("sl_10p_1m", dict(sl_pct=0.10, intrabar_1m=True)),
    # Vol-normalized σ SL (1h close & 1m close)
    ("sl_1.0s_1h", dict(sl_sig=1.0)),
    ("sl_1.5s_1h", dict(sl_sig=1.5)),
    ("sl_2.0s_1h", dict(sl_sig=2.0)),
    ("sl_2.5s_1h", dict(sl_sig=2.5)),
    ("sl_1.5s_1m", dict(sl_sig=1.5, intrabar_1m=True)),
    ("sl_2.0s_1m", dict(sl_sig=2.0, intrabar_1m=True)),
    # Blow-off Fixed % TP (1m close & 1h close)
    ("tp_8p_1m", dict(tp_pct=0.08, intrabar_1m=True)),
    ("tp_10p_1m", dict(tp_pct=0.10, intrabar_1m=True)),
    ("tp_12p_1m", dict(tp_pct=0.12, intrabar_1m=True)),
    ("tp_15p_1m", dict(tp_pct=0.15, intrabar_1m=True)),
    ("tp_20p_1m", dict(tp_pct=0.20, intrabar_1m=True)),
    ("tp_12p_1h", dict(tp_pct=0.12)),
    ("tp_15p_1h", dict(tp_pct=0.15)),
    # Vol-normalized σ TP (1m close)
    ("tp_3.0s_1m", dict(tp_sig=3.0, intrabar_1m=True)),
    ("tp_4.0s_1m", dict(tp_sig=4.0, intrabar_1m=True)),
    ("tp_5.0s_1m", dict(tp_sig=5.0, intrabar_1m=True)),
    # Trailing & Breakeven Stops
    ("be_1.5s_1h", dict(be_sig=1.5)),
    ("arm_2s_tsl_1s", dict(arm_sig=2.0, tsl_sig=1.0)),
    ("arm_3s_tsl_1.5s", dict(arm_sig=3.0, tsl_sig=1.5)),
    ("tsl_8p_1m", dict(tsl_pct=0.08, intrabar_1m=True)),
    # Partial TP (50% off at TP1, hold 50% to 48h)
    ("part50_8p_1m", dict(part_pct=0.08, part_frac=0.5, intrabar_1m=True)),
    ("part50_10p_1m", dict(part_pct=0.10, part_frac=0.5, intrabar_1m=True)),
    ("part50_10p_be", dict(part_pct=0.10, part_frac=0.5, part_be=True, intrabar_1m=True)),
    ("part50_3s_1m", dict(part_sig=3.0, part_frac=0.5, intrabar_1m=True)),
    # Asymmetric Time-Stop (from Step 1: r6<0 E[rem]=+0.18% vs r6>=0 +1.06%!)
    ("cut_neg_6h", dict(cut_h=6, cut_thr_sig=0.0, cut_frac=1.0)),
    ("cut_neg_12h", dict(cut_h=12, cut_thr_sig=0.0, cut_frac=1.0)),
    ("cut_neg_24h", dict(cut_h=24, cut_thr_sig=0.0, cut_frac=1.0)),
    ("cut_neg_36h", dict(cut_h=36, cut_thr_sig=0.0, cut_frac=1.0)),
    ("half_neg_6h", dict(cut_h=6, cut_thr_sig=0.0, cut_frac=0.5)),
    ("half_neg_12h", dict(cut_h=12, cut_thr_sig=0.0, cut_frac=0.5)),
    ("win_run_60h", dict(hold_h=48, win_ext_h=60, win_ext_thr=0.0)),
    ("cut6_win60", dict(hold_h=48, cut_h=6, cut_thr_sig=0.0, win_ext_h=60, win_ext_thr=0.0)),
    # Data-driven combinations (no brute-force grid!)
    ("tp12_sl8_1m", dict(tp_pct=0.12, sl_pct=0.08, intrabar_1m=True)),
    ("tp12_sl2s_1m", dict(tp_pct=0.12, sl_sig=2.0, intrabar_1m=True)),
    ("tp15_sl2s_1m", dict(tp_pct=0.15, sl_sig=2.0, intrabar_1m=True)),
    ("tp12_sl8_lock", dict(tp_pct=0.12, sl_pct=0.08, intrabar_1m=True, lock_until_hold=True)),
    ("tp12_cutneg6h", dict(tp_pct=0.12, intrabar_1m=True, cut_h=6, cut_thr_sig=0.0)),
    ("tp12_halfneg6h", dict(tp_pct=0.12, intrabar_1m=True, cut_h=6, cut_thr_sig=0.0, cut_frac=0.5)),
    ("tp15_halfneg6h", dict(tp_pct=0.15, intrabar_1m=True, cut_h=6, cut_thr_sig=0.0, cut_frac=0.5)),
    ("tp12_sl2s_c36", dict(tp_pct=0.12, sl_sig=2.0, intrabar_1m=True, cut_h=36, cut_thr_sig=0.0)),
    ("part10_half6h", dict(part_pct=0.10, part_frac=0.5, intrabar_1m=True, cut_h=6, cut_thr_sig=0.0, cut_frac=0.5)),
]


def main():
    t0 = time.time()
    _, _, _, base_slip = s.cases["base"]
    fee_res = {}; meta_stats = {}

    for w, first, z in s.accounts():
        n = len(z) - 1; mark = s.prices(w, n); b = s.tape(w, z)
        pz, pb, _ = cs.prefix(w, first, z)
        t1, trig, rmag, v24 = get_base_inputs(first, z, b, pz, pb)

        def run_one(item):
            name, kw = item
            ts, h = build_schedule(z, t1, trig, rmag, v24, **kw)
            out = {}
            for fbp in [0, 2, 5, 10]:
                lag = 5 if fbp == 10 else 1
                eq, st = br.exec_fee(z, ts, h, mark, b, 25, fbp, lag=lag, slip=base_slip)
                out[fbp] = (float((eq[-1] / 1000.0 - 1.0) * 100.0), float(st["stressDD"]), st)
            # Time-weighted avg gross & coin-flat %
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
        ddo, ddm, ddr = d5["older"][1], d5["middle"][1], d5["recent"][1]
        wdd = min(ddo, ddm, ddr)
        c5 = cagr_of(5); c2 = cagr_of(2)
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
            c0=round(cagr_of(0), 1), c2=round(c2, 1), c5=round(c5, 1), c10=round(cagr_of(10), 1),
            older=round(o, 1), mid=round(m, 1), rec=round(r, 1),
            ddo=round(ddo, 1), ddm=round(ddm, 1), ddr=round(ddr, 1), wdd=round(wdd, 1),
            cal5=round(c5 / max(0.1, abs(wdd)), 2), be=round(tot_pf / max(1e-12, tot_to) * 1e4, 1),
            forced=forced, dead=dead,
        ))
    df = pd.DataFrame(rows).sort_values("cal5", ascending=False)
    df.to_csv(BASE / "tpsl_sweep_2023_2026.csv", index=False)
    print(f"\n=== ALL {len(SPECS)} TP/SL/TSL/TIME-STOP VARIANTS (2023-2026 TRUE WARMUP, SORTED BY 5bp CALMAR) ===")
    print(df.to_string(index=False))
    print(f"\nAll-3-pos @ 5bp: {int(((df.older>0)&(df.mid>0)&(df.rec>0)).sum())}/{len(df)} | Forced: {int(df.forced.sum())} | Dead: {int(df.dead.sum())}")


if __name__ == "__main__":
    main()
