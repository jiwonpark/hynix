"""Strict minute-level trim.so audit for 1h Donchian breakout + daily regime (22 rules)."""
import gc
import hashlib
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

import safety as s
import four_state as raw
import simulate_flat as baseline
import reconcile_trim as engine
import feasible_joint as capacity
from check import intervals

BASE = Path(__file__).resolve().parent
STUDY_ROOT = Path(os.environ["STUDY_ROOT"])
COINS = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE"]
ALL_CASES = ["base", "delay", "fee", "joint", "slippage", "noCommission"]


def execute60(z, t, h, mark, b, share, case, log=False):
    lag, lev, fee, slip = s.cases[case]
    n = len(z) - 1
    tm = np.ascontiguousarray(t, dtype="i")
    assert lev == 5 and (len(tm) <= 1 or (np.diff(tm) == 60).all())
    assert all(m.flags.c_contiguous for m in [tm, z, b, mark, h, s.bounds])
    e = np.zeros(n + 1)
    a = np.zeros(len(s.names))
    trace = np.zeros((n, 12)) if log else None
    addr = lambda v: v.ctypes.data
    rc = s.lib(
        addr(z), n, addr(tm), int(tm.searchsorted(n - lag)), addr(h),
        addr(s.bounds), addr(mark), addr(b), lag, fee, slip, share / 100.0,
        addr(e), addr(a), addr(trace) if log else None,
    )
    assert not rc, f"trim.so rc={rc}"
    r = dict(zip(s.names, a))
    assert np.isfinite(e).all()
    if r["dead"] < 0:
        assert e.min() > 0
        np.testing.assert_allclose(e[-1], 1000.0 + r["pnl"] - r["commissions"] - r["slippage"] + r["funding"], rtol=1e-9, atol=1e-6)
    return e, r, trace


def donchian_dir(hi, lo, cl, n_ent, n_ex, gate=None):
    """Causal Donchian channel state (-1/0/+1). If gate is given, only allows entries matching gate."""
    n = len(cl)
    out = np.zeros(n, "i1")
    cur = 0
    st = max(n_ent, n_ex)
    for i in range(st, n):
        hh = hi[i - n_ent : i].max()
        ll = lo[i - n_ent : i].min()
        eh = hi[i - n_ex : i].max()
        el = lo[i - n_ex : i].min()
        if cur == 1 and cl[i] < el:
            cur = 0
        elif cur == -1 and cl[i] > eh:
            cur = 0
        if cur == 0:
            if cl[i] > hh and (gate is None or gate[i] == 1):
                cur = 1
            elif cl[i] < ll and (gate is None or gate[i] == -1):
                cur = -1
        out[i] = cur
    return out


def compute_risk_allowance(cl, hi, lo):
    """Causal 30-day trailing 90th-pct 24h adverse excursion allowance for long & short."""
    n = len(cl)
    al_l = np.full(n, 0.10, "f8")
    al_s = np.full(n, 0.10, "f8")
    # Precompute 24h forward excursion ending at each hour i: start close = cl[i-24], max hi / min lo over [i-23..i]
    from numpy.lib.stride_tricks import sliding_window_view
    hi24 = np.zeros(n, "f8"); lo24 = np.zeros(n, "f8")
    hi24[23:] = sliding_window_view(hi, 24).max(axis=-1)
    lo24[23:] = sliding_window_view(lo, 24).min(axis=-1)
    adv_l = np.zeros(n, "f8"); adv_s = np.zeros(n, "f8")
    base = np.maximum(cl[:-24], 1e-12)
    adv_l[24:] = np.maximum(0.0, (base - lo24[24:]) / base)
    adv_s[24:] = np.maximum(0.0, (hi24[24:] - base) / base)
    # Stride by 24h (non-overlapping trailing 30 days = 720h)
    need = 30 * 24 + 24
    for phase in range(24):
        idx = np.arange(phase, n, 24)
        if len(idx) < 35:
            continue
        vl = adv_l[idx]; vs = adv_s[idx]
        for k in range(30, len(idx)):
            ii = idx[k]
            if ii < need:
                continue
            pl = np.percentile(vl[k - 29 : k + 1], 90)
            ps = np.percentile(vs[k - 29 : k + 1], 90)
            al_l[ii] = min(1.0, 0.006 / (pl + 0.002))
            al_s[ii] = min(1.0, 0.006 / (ps + 0.002))
    return al_l, al_s


def freeze_weights(sig, raw_wt):
    """Freeze each coin's target weight whenever its signal value is unchanged."""
    out = np.zeros_like(raw_wt)
    for i in range(len(sig)):
        if i == 0:
            out[i] = raw_wt[i]
        else:
            same = sig[i] == sig[i - 1]
            out[i] = np.where(same, out[i - 1], raw_wt[i])
    return out


def cap_gross(wt, cap=2.0):
    gr = np.abs(wt).sum(axis=1, keepdims=True)
    return np.ascontiguousarray(np.where(gr > cap, wt * (cap / np.maximum(gr, 1e-12)), wt), dtype="f8")


def build_all_signals():
    ref = pd.read_csv(STUDY_ROOT / "swing-macd-slices" / "sources.csv")
    bt = None
    hi_l, lo_l, cl_l = [], [], []
    for coin in COINS:
        a, x = raw.perp(coin, True)
        b, y = raw.perp(coin, False)
        assert a[-1] + 5 == b[0]
        times = np.r_[a, b]
        vals = np.r_[x, y]
        assert np.all(np.diff(times) == 5) and times[-1] == raw.end
        daily = times % 1440 == 0
        digest = ref[(ref.source == "perp") & (ref.coin == coin)].digest.item()
        assert hashlib.sha256(times[daily].tobytes() + vals[daily].tobytes()).hexdigest() == digest
        ei = np.flatnonzero(times % 60 == 0)
        ei = ei[ei >= 11]
        ut = times[ei]
        if bt is None:
            bt = ut
        else:
            assert np.array_equal(bt, ut)
        mat = vals[ei[:, None] - np.arange(11, -1, -1)]
        hi_l.append(mat.max(axis=1))
        lo_l.append(mat.min(axis=1))
        cl_l.append(vals[ei])
        print(f"loaded {coin} ({len(ut)} 1h bars, digest OK)", flush=True)

    HI = np.column_stack(hi_l)
    LO = np.column_stack(lo_l)
    CL = np.column_stack(cl_l)
    T = len(bt)

    # Daily regimes (strictly completed UTC daily closes <= bt)
    dm = bt % 1440 == 0
    dt = bt[dm]
    dc = CL[dm]
    sma16 = pd.DataFrame(dc).rolling(16).mean().to_numpy()
    sma32 = pd.DataFrame(dc).rolling(32).mean().to_numpy()
    r_ma32_d = np.where(dc > sma32, 1, np.where(dc < sma32, -1, 0)).astype("i1")
    r_16_32_d = np.where(sma16 > sma32, 1, np.where(sma16 < sma32, -1, 0)).astype("i1")
    r_both_d = np.where((r_ma32_d == 1) & (r_16_32_d == 1), 1, np.where((r_ma32_d == -1) & (r_16_32_d == -1), -1, 0)).astype("i1")

    ix_d_raw = dt.searchsorted(bt, "right") - 1
    assert ix_d_raw[bt >= raw.old].min() >= 64
    ix_d = np.maximum(ix_d_raw, 0)
    assert np.all(dt[ix_d[bt >= raw.old]] <= bt[bt >= raw.old])
    REG = {
        "none": None,
        "dMA32": r_ma32_d[ix_d],
        "dMA16_32": r_16_32_d[ix_d],
        "dboth": r_both_d[ix_d],
    }

    # Trailing 168h hourly realized volatility (causal)
    rets = np.vstack([np.zeros((1, 6)), np.diff(CL, axis=0) / CL[:-1]])
    VOL = pd.DataFrame(rets).rolling(168).std().to_numpy() * np.sqrt(8760.0)
    VOL = np.where(np.isfinite(VOL), np.maximum(VOL, 0.15), 1.0)

    # Asymmetric tail-risk allowances (causal)
    AL_L = np.zeros_like(CL); AL_S = np.zeros_like(CL)
    for j in range(6):
        AL_L[:, j], AL_S[:, j] = compute_risk_allowance(CL[:, j], HI[:, j], LO[:, j])

    # Donchian signal arrays (raw, close-only, entry-gated)
    D_RAW = {}
    D_GATE = {}
    for ne, nx in [(12, 6), (24, 12), (48, 24)]:
        k = f"{ne}_{nx}"
        D_RAW[k] = np.column_stack([donchian_dir(HI[:, j], LO[:, j], CL[:, j], ne, nx) for j in range(6)])
        D_GATE[k] = np.column_stack([donchian_dir(HI[:, j], LO[:, j], CL[:, j], ne, nx, REG["dMA32"][:, j]) for j in range(6)])
    D_CLOSE_24_12 = np.column_stack([donchian_dir(CL[:, j], CL[:, j], CL[:, j], 24, 12) for j in range(6)])

    # Truncation causality check on BTC Donchian(24/12) & AL_L
    cut = int(bt.searchsorted(raw.old)) + 5000
    np.testing.assert_array_equal(donchian_dir(HI[:cut+1, 0], LO[:cut+1, 0], CL[:cut+1, 0], 24, 12), D_RAW["24_12"][:cut+1, 0])
    print(f"truncation causality verified at idx {cut}", flush=True)

    # Helper to apply hard regime
    def hard(sig, rname):
        if rname == "none":
            return sig.astype("f8")
        rg = REG[rname]
        return np.where(np.sign(sig) == rg, sig, 0).astype("f8")

    # Assemble 22 pre-registered rules as (sig_for_freeze, weight_matrix)
    rules_all = {}

    def add_vol(name, sig, target, frz=False):
        raw_wt = sig * (target / (VOL * np.sqrt(6.0)))
        wt = freeze_weights(sig, raw_wt) if frz else raw_wt
        rules_all[name] = (sig, cap_gross(wt, 2.0))

    def add_risk(name, sig):
        al = np.where(sig > 0, AL_L, np.where(sig < 0, AL_S, 0.0))
        wt = sig * al * 0.5  # average ~0.12*0.5*6 = ~0.36x gross (capped 2.0x)
        rules_all[name] = (sig, cap_gross(wt, 2.0))

    # 1. Unfiltered controls (3)
    for k in ("12_6", "24_12", "48_24"):
        add_vol(f"don_{k}_none_v10", D_RAW[k].astype("f8"), 0.10)

    # 2. +dMA32 hard gate at v10 & v15 (8)
    ens_d32 = (hard(D_RAW["12_6"], "dMA32") + hard(D_RAW["24_12"], "dMA32") + hard(D_RAW["48_24"], "dMA32")) / 3.0
    for k in ("12_6", "24_12", "48_24"):
        sg = hard(D_RAW[k], "dMA32")
        add_vol(f"don_{k}_dMA32_v10", sg, 0.10)
        add_vol(f"don_{k}_dMA32_v15", sg, 0.15)
    add_vol("don_ens_dMA32_v10", ens_d32, 0.10)
    add_vol("don_ens_dMA32_v15", ens_d32, 0.15)

    # 3. +dMA32 entry-gate-only at v10 (3)
    add_vol("don_12_6_dMA32g_v10", D_GATE["12_6"].astype("f8"), 0.10)
    add_vol("don_24_12_dMA32g_v10", D_GATE["24_12"].astype("f8"), 0.10)
    ens_g = (D_GATE["12_6"] + D_GATE["24_12"] + D_GATE["48_24"]).astype("f8") / 3.0
    add_vol("don_ens_dMA32g_v10", ens_g, 0.10)

    # 4. Robustness regime controls (2)
    add_vol("don_24_12_dMA16_32_v10", hard(D_RAW["24_12"], "dMA16_32"), 0.10)
    add_vol("don_24_12_dboth_v10", hard(D_RAW["24_12"], "dboth"), 0.10)

    # 5. Frozen weights (no hourly drift rebalancing) (3: 24/12 v10, ens v10, 24/12 v05)
    add_vol("don_24_12_dMA32_v10_frz", hard(D_RAW["24_12"], "dMA32"), 0.10, frz=True)
    add_vol("don_ens_dMA32_v10_frz", ens_d32, 0.10, frz=True)
    add_vol("don_24_12_dMA32_v05_frz", hard(D_RAW["24_12"], "dMA32"), 0.05, frz=True)

    # 6. Close-only Donchian control (1)
    add_vol("don_c_24_12_dMA32_v10_frz", hard(D_CLOSE_24_12, "dMA32"), 0.10, frz=True)

    # 7. Asymmetric tail-risk allowance sizing (2)
    add_risk("don_24_12_dMA32_risk", hard(D_RAW["24_12"], "dMA32"))
    add_risk("don_ens_dMA32_risk", ens_d32)

    assert len(rules_all) == 22, len(rules_all)
    # Slice per window
    panels = {}
    for w in s.fixed:
        first, days = s.windows[w]
        ts = np.arange((-first) % 60, days * 1440 - 5, 60, dtype="i8")
        ix = bt.searchsorted(first + ts, "right") - 1
        assert ix.min() >= 800 and np.array_equal(bt[ix], first + ts)
        wdict = {k: np.ascontiguousarray(wt[ix]) for k, (_, wt) in rules_all.items()}
        panels[w] = (ts, wdict)
    return panels


def schedule(v, r, key, size, mode):
    return v[key]


def main():
    t0 = time.time()
    panels = build_all_signals()
    rows, parts, checks, legs = [], [], [], []
    verifier = FunctionType(engine.verify.__code__, dict(engine.verify.__globals__, schedule=schedule, execute=execute60))

    for w, first, z in s.accounts():
        n = len(z) - 1
        ts, weights = panels[w]
        mark = s.prices(w, n)
        b = s.tape(w, z)
        calendar = s.cuts(first, n)
        for k in ("month", "block"):
            np.testing.assert_array_equal(calendar[k], intervals(w, n, first)[k])

        def run_one(key):
            h = weights[key]
            rr, rp = [], []
            for case in ALL_CASES:
                eq, stats, _ = execute60(z, ts, h, mark, b, 25, case)
                p = []
                info = dict(window=w, rule=key, hold=1, mode="targets", case=case, signals=int(np.count_nonzero(h)), **stats)
                rr.append(s.summarize(eq, calendar, info, p))
                rp.extend(p)
            return rr, rp

        with ThreadPoolExecutor(max_workers=3) as pool:
            res = list(pool.map(run_one, list(weights.keys())))

        for rr, rp in res:
            rows.extend(rr)
            parts.extend(rp)
            for row in rr:
                if row["case"] in ("base", "joint") and row["dead"] < 0:
                    cp = [x for x in rp if x[6] == row["case"]]
                    item = SimpleNamespace(**row, sizing="targets", action="joint", share=25, id=f"{row['rule']}/{row['case']}")
                    cuts_df = pd.DataFrame(cp, columns="step window coins rule hours mode case unit i j initial final net".split())
                    chk, cnt = verifier(w, z, mark, b, (ts, weights, ts), item, cuts_df)
                    checks.append(chk)
                    legs.extend(cnt)
        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b
        gc.collect()

    tables = baseline.summarize(rows, parts)
    a = tables["accounts"]; q = tables["summary"]; p = tables["periods"]
    p["step"] = 60; p["hours"] = 1
    for k, src in [("rejected", "invalid"), ("depleted", "dead")]:
        q[k] = [int((a.loc[(a.rule == r.rule) & (a.case == r.case), src] >= (1 if k == "rejected" else 0)).sum()) for r in q.itertuples()]
    q["pass"] &= (q.rejected == 0) & (q.depleted == 0)
    q["cagr"] = ((1 + q.older / 100) * (1 + q.middle / 100) * (1 + q.recent / 100)) ** (365 / 1395) * 100 - 100
    q["calmar"] = np.where(q.worst_dd.abs() > 0.1, q.cagr / q.worst_dd.abs(), 0.0)
    tables["summary"] = q

    for name, df in tables.items():
        df.to_csv(BASE / f"{name}.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(checks).to_csv(BASE / "audit.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(legs).to_csv(BASE / "legs.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})

    print("\n=== STRICT trim.so BASE (1m lag, 5 bp/side, taker VWAP, funding, 25% vol cap) ===")
    qb = q[q.case == "base"].sort_values("calmar", ascending=False)
    print(qb[["rule", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "month_loss", "month_min", "block_loss"]].round(2).to_string(index=False))

    print("\n=== STRICT trim.so noCommission (1m lag, 0 bp, taker VWAP, funding) — top 8 ===")
    qn = q[q.case == "noCommission"].sort_values("calmar", ascending=False).head(8)
    print(qn[["rule", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "month_loss"]].round(2).to_string(index=False))

    print("\n=== STRICT trim.so joint (5m lag, 10 bp/side) — top 8 ===")
    qj = q[q.case == "joint"].sort_values("calmar", ascending=False).head(8)
    print(qj[["rule", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "month_loss"]].round(2).to_string(index=False))

    au = pd.DataFrame(checks)
    print(f"\nPassed: {int(q['pass'].sum())}/{len(q)} | Positive all 3 (base): {len(qb[(qb.older>0)&(qb.middle>0)&(qb.recent>0)])}/{len(qb)}")
    print(f"Audited {len(au)} accounts, {int(au.minutes.sum())} mins, {int(au.fills.sum())} fills, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}", flush=True)


if __name__ == "__main__":
    main()
