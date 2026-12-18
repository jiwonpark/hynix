"""Step 2: Strict trim.so audit (lev=5, TRUE 29d warmup, zero cold-start!) of 20 short-burst volatility sniper strategies
(flat 60-90% of the time, crisp 12h-48h holds, tested at 0 / 2 / 5 / 10 bp/side).
"""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import burst_diag as bd
sys.path.insert(0, str(BASE.parent / "swing-oos-2022-2026-12-18"))
import oos_2022 as oos
soi = bd.soi; s = soi.s; cap_strict = soi.cap_strict; COINS = soi.COINS


def exec_fee(z, t, h, mark, b, share, fee_bp, lag=1, slip=0.0):
    n = len(z) - 1
    tm = np.ascontiguousarray(t, dtype="i")
    e = np.zeros(n + 1); a = np.zeros(len(s.names))
    addr = lambda v: v.ctypes.data
    rc = s.lib(
        addr(z), n, addr(tm), int(tm.searchsorted(n - lag)), addr(h),
        addr(s.bounds), addr(mark), addr(b), lag, fee_bp * 1e-4, slip, share / 100.0,
        addr(e), addr(a), None,
    )
    assert not rc, f"trim.so rc={rc}"
    r = dict(zip(s.names, a))
    return e, r


def hold_burst(trig, hold_hrs, per_coin_wt, cl=None, atr24=None, tsl_mult=None, reg=None):
    """Turn sparse 1h entry triggers (+1/-1/0) into clean non-overlapping fixed-hold (or TSL) target weights.
    Strictly causal & independent of simulated account equity/fills/positions (uses only signal & price history).
    """
    M, K = trig.shape
    out = np.zeros((M, K), dtype="f8")
    for j in range(K):
        cur_d = 0; rem = 0; ref = 0.0; dist = 0.0
        for i in range(M):
            c = float(cl[i, j]) if cl is not None else 0.0
            if cur_d != 0:
                rem -= 1
                exit_now = (rem <= 0)
                if not exit_now and reg is not None and reg[i, j] != cur_d and reg[i, j] != 0:
                    exit_now = True
                if not exit_now and tsl_mult is not None and cl is not None:
                    if cur_d == 1 and c > ref: ref = c
                    elif cur_d == -1 and c < ref: ref = c
                    if cur_d * (c / ref - 1.0) <= -dist:
                        exit_now = True
                if exit_now:
                    cur_d = 0; rem = 0
            if cur_d == 0:
                tg = int(trig[i, j])
                if tg != 0:
                    cur_d = tg; rem = hold_hrs
                    if tsl_mult is not None and cl is not None and atr24 is not None:
                        ref = c; dist = max(0.004, tsl_mult * float(atr24[i, j]) * np.sqrt(24.0))
            out[i, j] = cur_d * per_coin_wt
    return out


def build_burst_panels_from_slice(first, z, b, pre_z, pre_b, bt_full=None, dboth_full=None):
    """Build all 20 short-burst strategies on [0, n] using TRUE 29d prefix for zero cold-start warmup."""
    n = len(z) - 1; warm = len(pre_b)
    z_all = np.concatenate((pre_z[:-1], z))
    b_all = np.concatenate((pre_b, b))
    # 1h bars on [0, n]
    t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8")
    t1 = t1[t1 >= 60]
    # Also include 336 warmup 1h bars before t1[0]
    t1_all = np.arange(int(t1[0]) + warm - 336 * 60, int(t1[-1]) + warm + 1, 60, dtype="i8")
    assert t1_all[0] >= 60 and np.all(np.diff(t1_all) == 60)
    M_all = len(t1_all); off = 336; M = len(t1)
    assert M_all - off == M and np.array_equal(t1_all[off:] - warm, t1)

    st = int(t1_all[0]) - 59; en = st + M_all * 60
    zb = z_all[st:en].reshape(M_all, 60, 6, 6)
    O = zb[:, 0, :, 0]; H = zb[:, :, :, 1].max(axis=1); L = zb[:, :, :, 2].min(axis=1); C = zb[:, -1, :, 3]
    QV = zb[:, :, :, 5].sum(axis=1)

    # Exact room_1h via baskets.risks on t1_all
    r_all = oos.calc_risks_exact(z_all, t1_all)
    room_w = np.sign(np.round(r_all[off:, :, 0] - r_all[off:, :, 1], 10)).astype("i1")
    del z_all, b_all

    # Daily regime dboth (if bt_full provided use it; else compute from C)
    if bt_full is not None and dboth_full is not None:
        ix_f = bt_full.searchsorted(first + t1, "right") - 1
        dboth_w = dboth_full[ix_f]
    else:
        # Compute 1D SMA16/SMA32 directly from pre_z + z (note 29d prefix + window -> first 3d use available)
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
    d1 = np.sign(ret1).astype("i1"); d4 = np.sign(ret4).astype("i1")
    strong = ((d1 > 0) & (pos > 0.72)) | ((d1 < 0) & (pos < 0.28))

    # Triggers on full array, then slice [off:]
    b4_raw = np.where((np.abs(z4) > 2.0) & (qv4_rat > 2.0), d4, 0)[off:]
    vs5_raw = np.where((qv_rat > 5.0) & (np.abs(z1) > 2.0) & strong, d1, 0)[off:]
    re12_raw = np.where((rng > 2.2 * atr24) & (body > 0.60) & ((C > hi12) | (C < lo12)), d1, 0)[off:]
    up5 = (z1 > 1.5).sum(axis=1, keepdims=True) >= 5
    dn5 = (z1 < -1.5).sum(axis=1, keepdims=True) >= 5
    s5_fade_raw = np.where(up5, -1, np.where(dn5, 1, 0))[off:] * np.ones((1, 6), "i1")

    al = lambda sg, rg: np.where(sg == rg, sg, 0)
    both_w = np.where(dboth_w == room_w, dboth_w, 0)
    Cw = C[off:]; atrw = atr24[off:]; vaw = va_avg[off:]
    cap = lambda x, c=4.0: soi.cap_gross(x, c)
    vt_m = np.clip(0.65 / vaw, 0.25, 1.5)[:, None]

    # Wait 2h after vol_surge5
    vs5_db = al(vs5_raw, dboth_w)
    vs5_db_w2 = np.vstack([np.zeros((2, 6), "i1"), vs5_db[:-2]])

    b4_db_12 = hold_burst(al(b4_raw, dboth_w), 12, 0.75)
    b4_db_24 = hold_burst(al(b4_raw, dboth_w), 24, 0.75)
    b4_db_48 = hold_burst(al(b4_raw, dboth_w), 48, 0.75)
    b4_db_tsl = hold_burst(al(b4_raw, dboth_w), 48, 0.75, cl=Cw, atr24=atrw, tsl_mult=0.8, reg=dboth_w)
    b4_rm_24 = hold_burst(al(b4_raw, room_w), 24, 0.75)
    b4_rm_48 = hold_burst(al(b4_raw, room_w), 48, 0.75)
    b4_bo_24 = hold_burst(al(b4_raw, both_w), 24, 1.00)
    b4_bo_48 = hold_burst(al(b4_raw, both_w), 48, 1.00)

    s5f_db_12 = hold_burst(al(s5_fade_raw, dboth_w), 12, 0.50)
    s5f_db_24 = hold_burst(al(s5_fade_raw, dboth_w), 24, 0.50)
    s5f_db_48 = hold_burst(al(s5_fade_raw, dboth_w), 48, 0.50)
    s5f_rm_24 = hold_burst(al(s5_fade_raw, room_w), 24, 0.50)
    s5f_rm_48 = hold_burst(al(s5_fade_raw, room_w), 48, 0.50)

    vs5_12 = hold_burst(vs5_db, 12, 1.00)
    vs5_24 = hold_burst(vs5_db, 24, 1.00)
    vs5_w2_24 = hold_burst(vs5_db_w2, 24, 1.00)
    re12_24 = hold_burst(al(re12_raw, dboth_w), 24, 0.75)
    re12_48 = hold_burst(al(re12_raw, dboth_w), 48, 0.75)

    dual_24 = (0.67 * b4_db_24 + 0.67 * s5f_db_24) * vt_m
    dual_48 = (0.60 * b4_db_48 + 0.60 * s5f_db_48 + 0.40 * vs5_24) * vt_m

    wpanels = {
        "b4_db_12h": (t1, cap(b4_db_12)),
        "b4_db_24h": (t1, cap(b4_db_24)),
        "b4_db_48h": (t1, cap(b4_db_48)),
        "b4_db_tsl": (t1, cap(b4_db_tsl)),
        "b4_rm_24h": (t1, cap(b4_rm_24)),
        "b4_rm_48h": (t1, cap(b4_rm_48)),
        "b4_both_24h": (t1, cap(b4_bo_24)),
        "b4_both_48h": (t1, cap(b4_bo_48)),
        "s5f_db_12h": (t1, cap(s5f_db_12)),
        "s5f_db_24h": (t1, cap(s5f_db_24)),
        "s5f_db_48h": (t1, cap(s5f_db_48)),
        "s5f_rm_24h": (t1, cap(s5f_rm_24)),
        "s5f_rm_48h": (t1, cap(s5f_rm_48)),
        "vs5_db_12h": (t1, cap(vs5_12)),
        "vs5_db_24h": (t1, cap(vs5_24)),
        "vs5_db_w2_24h": (t1, cap(vs5_w2_24)),
        "re12_db_24h": (t1, cap(re12_24)),
        "re12_db_48h": (t1, cap(re12_48)),
        "dual_24h_vt": (t1, cap(dual_24)),
        "dual_48h_vt": (t1, cap(dual_48)),
    }
    return t1, wpanels


def main():
    t0 = time.time()
    bt_full, CL_full, dboth_full, _, _, _, _, _ = soi.load_hourly()
    print(f"loaded 6-coin hourly ({time.time()-t0:.1f}s)", flush=True)

    _, _, _, base_slip = s.cases["base"]
    fee_res = {}  # (rule, fbp) -> {w: (ret_pct, stressDD, st)}
    flat_stats = {}  # rule -> [flat_frac, n_entries, avg_gross]
    checks = []
    verifier = FunctionType(soi.engine.verify.__code__, dict(soi.engine.verify.__globals__, schedule=soi.schedule, execute=soi.execute_any))

    for w, first, z in s.accounts():
        n = len(z) - 1; mark = s.prices(w, n); b = s.tape(w, z); calendar = s.cuts(first, n)
        pz, pb, _ = cap_strict.prefix(w, first, z)
        t1, wpanels = build_burst_panels_from_slice(first, z, b, pz, pb, bt_full, dboth_full)

        def run_one(key):
            ts, h = wpanels[key]
            out = {}
            for fbp in [0, 2, 5, 10]:
                lag = 5 if fbp == 10 else 1
                eq, st = exec_fee(z, ts, h, mark, b, 25, fbp, lag=lag, slip=base_slip)
                out[fbp] = (float((eq[-1] / 1000.0 - 1.0) * 100.0), float(st["stressDD"]), st, eq)
            sg = np.sign(h)
            entries = int(((sg[1:] != 0) & (sg[1:] != sg[:-1])).sum()) + int((sg[0] != 0).sum())
            flat_pct = float((np.abs(h).sum(axis=1) < 1e-6).mean() * 100.0)
            avg_gr = float(np.abs(h).sum(axis=1).mean())
            return key, out, (flat_pct, entries, avg_gr)

        with ThreadPoolExecutor(max_workers=3) as pool:
            res = list(pool.map(run_one, list(wpanels.keys())))

        for key, out, fs in res:
            for fbp, val in out.items():
                fee_res.setdefault((key, fbp), {})[w] = val[:3]
            flat_stats.setdefault(key, []).append(fs)
            # Audit base (5 bp)
            r5, dd5, st5, eq5 = out[5]
            if st5["dead"] < 0:
                p = []
                info = dict(window=w, rule=key, hold=1.0, mode="targets", case="base", signals=int(np.count_nonzero(wpanels[key][1])), **st5)
                row = s.summarize(eq5, calendar, info, p)
                item = SimpleNamespace(**row, sizing="targets", action="joint", share=25, id=f"{key}/base")
                cuts_df = pd.DataFrame(p, columns="step window coins rule hours mode case unit i j initial final net".split())
                chk, _ = verifier(w, z, mark, b, (wpanels[key][0], {key: wpanels[key][1]}, wpanels[key][0]), item, cuts_df)
                checks.append(chk)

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
        wdd = min(d5["older"][1], d5["middle"][1], d5["recent"][1])
        c5 = cagr_of(5)
        tot_to = sum(d5[w][2]["turnover"] for w in ("older", "middle", "recent"))
        tot_pf = sum(d5[w][2]["pnl"] + d5[w][2]["funding"] for w in ("older", "middle", "recent"))
        gmax = max(d5[w][2]["grossMax"] for w in ("older", "middle", "recent"))
        dead = sum(int(d5[w][2]["dead"] >= 0) for w in ("older", "middle", "recent"))
        fp = float(np.mean([x[0] for x in flat_stats[k]]))
        tr_yr = sum(x[1] for x in flat_stats[k]) / (1395 / 365)
        ag = float(np.mean([x[2] for x in flat_stats[k]]))
        rows.append(dict(
            rule=k, flat_pct=round(fp, 1), tr_yr=round(tr_yr, 0), avg_gr=round(ag, 2), gmax=round(gmax, 2),
            cagr_0bp=round(cagr_of(0), 1), cagr_2bp=round(cagr_of(2), 1), cagr_5bp=round(c5, 1), cagr_10bp=round(cagr_of(10), 1),
            older=round(o, 1), middle=round(m, 1), recent=round(r, 1), worst_dd=round(wdd, 1),
            calmar=round(c5 / max(0.1, abs(wdd)), 2), be_bp=round(tot_pf / max(1e-12, tot_to) * 1e4, 1), dead=dead,
        ))
    df = pd.DataFrame(rows).sort_values("calmar", ascending=False)
    df.to_csv(BASE / "burst_summary.csv", index=False)
    au = pd.DataFrame(checks)
    au.to_csv(BASE / "audit.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    print("\n=== ALL 20 SHORT-BURST VOLATILITY SNIPERS (TRUE WARMUP, 2023-2026, SORTED BY 5bp CALMAR) ===")
    print(df.to_string(index=False))
    print(f"\nAll-3-pos @ 5bp: {int(((df.older>0)&(df.middle>0)&(df.recent>0)).sum())}/{len(df)} | Dead: {int(df.dead.sum())}")
    print(f"Audited {len(au)} accounts, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}")


if __name__ == "__main__":
    main()
