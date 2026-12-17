"""Strict minute-level trim.so co-audit: 1h Donchian upgrades + multi-sleeve weight-level blends."""
import gc
import hashlib
import importlib.util
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
import pandas as pd

BASE = Path(__file__).resolve().parent
STUDY_ROOT = Path(os.environ.get("STUDY_ROOT", "/Users/jiwon/.codex/visualizations/2026/09/12/01a09336-83b7-71c3-9d86-4ee240caeb60"))
RESEARCH_ROOT = os.environ.get("RESEARCH_ROOT", "/private/tmp/macd-spans-20261214.zRxTUU/transitions/pivots/capture/predictors/research")
os.chdir(RESEARCH_ROOT)
_dirs = "joint-scenarios balanced-execution signal-capacity trim-floor persistence barrier-time side-prints inventory-cost market-curvature step-orders volume-balance alignment-effect spot-leads activity-exit broad-transfer turnover-transfer cash-direction peer-disagreement pressure-return thresholds phases reversal defaults exposure prints exercise bursts decision extremes reserve race ladder roundtrip taker footprint fill-risk eth quick scale approach magnitude recurrent policy rebalance confirmation crossings duration defer cash-cost retrace activity tail capacity days discovery cascades offsets matching ranks order cadence resting attribution denominations clock exits slices events".split()
sys.path[:0] = [f"{STUDY_ROOT}/swing-{d}" for d in _dirs] + [f"{STUDY_ROOT}/swing", "."]

import safety as s
import four_state as raw
import simulate_flat as baseline
import reconcile_trim as engine
import travel
from check import intervals

# Load swing-signal-capacity/strict.py under alias to avoid shadowing
_spec = importlib.util.spec_from_file_location("cap_strict", STUDY_ROOT / "swing-signal-capacity" / "strict.py")
cap_strict = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cap_strict)

COINS = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE"]
CASES = ["noCommission", "base", "delay", "joint", "slippage"]


def execute_any(z, t, h, mark, b, share, case, log=False):
    lag, lev, fee, slip = s.cases[case]
    n = len(z) - 1
    tm = np.ascontiguousarray(t, dtype="i")
    assert lev == 5 and (len(tm) <= 1 or (np.diff(tm) > 0).all())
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
        np.testing.assert_allclose(
            e[-1],
            1000.0 + r["pnl"] - r["commissions"] - r["slippage"] + r["funding"],
            rtol=1e-9, atol=1e-6,
        )
    return e, r, trace


def donchian_dir(hi, lo, cl, n_ent, n_ex, gate=None):
    n = len(cl)
    out = np.zeros(n, "i1")
    st = max(n_ent, n_ex)
    hh = sliding_window_view(hi, n_ent).max(axis=-1)[st - n_ent : n - n_ent].tolist()
    ll = sliding_window_view(lo, n_ent).min(axis=-1)[st - n_ent : n - n_ent].tolist()
    eh = sliding_window_view(hi, n_ex).max(axis=-1)[st - n_ex : n - n_ex].tolist()
    el = sliding_window_view(lo, n_ex).min(axis=-1)[st - n_ex : n - n_ex].tolist()
    cl_a = cl[st:].tolist()
    res = [0] * (n - st)
    cur = 0
    if gate is None:
        for k, (c, h1, l1, h2, l2) in enumerate(zip(cl_a, hh, ll, eh, el)):
            if cur == 1 and c < l2: cur = 0
            elif cur == -1 and c > h2: cur = 0
            if cur == 0:
                if c > h1: cur = 1
                elif c < l1: cur = -1
            res[k] = cur
    else:
        ga = gate[st:].tolist()
        for k, (c, h1, l1, h2, l2, g) in enumerate(zip(cl_a, hh, ll, eh, el, ga)):
            if cur == 1 and c < l2: cur = 0
            elif cur == -1 and c > h2: cur = 0
            if cur == 0:
                if c > h1 and g == 1: cur = 1
                elif c < l1 and g == -1: cur = -1
            res[k] = cur
    out[st:] = res
    return out


def freeze_weights(sig, raw_wt):
    changed = np.empty_like(sig, dtype=bool)
    changed[0] = True
    changed[1:] = sig[1:] != sig[:-1]
    masked = np.where(changed, raw_wt, np.nan)
    return pd.DataFrame(masked).ffill().fillna(0.0).to_numpy(dtype="f8")


def cap_gross(wt, cap=5.0):
    gr = np.abs(wt).sum(axis=1, keepdims=True)
    return np.ascontiguousarray(np.where(gr > cap, wt * (cap / np.maximum(gr, 1e-12)), wt), dtype="f8")


def align_ffill(t_src, h_src, t_dst):
    """Strictly causal forward-fill from t_src to t_dst (zeros before first t_src)."""
    ix = t_src.searchsorted(t_dst, side="right") - 1
    out = np.zeros((len(t_dst), h_src.shape[1]), dtype="f8")
    ok = ix >= 0
    out[ok] = h_src[ix[ok]]
    assert np.all(t_src[ix[ok]] <= t_dst[ok])
    return out


def load_hourly_donchian():
    ref = pd.read_csv(STUDY_ROOT / "swing-macd-slices" / "sources.csv")
    bt = None
    hi_l, lo_l, cl_l = [], [], []
    for coin in COINS:
        a, x = raw.perp(coin, True)
        b, y = raw.perp(coin, False)
        times = np.r_[a, b]; vals = np.r_[x, y]
        assert np.all(np.diff(times) == 5) and times[-1] == raw.end
        daily = times % 1440 == 0
        digest = ref[(ref.source == "perp") & (ref.coin == coin)].digest.item()
        assert hashlib.sha256(times[daily].tobytes() + vals[daily].tobytes()).hexdigest() == digest
        ei = np.flatnonzero(times % 60 == 0)
        ei = ei[ei >= 11]
        ut = times[ei]
        if bt is None: bt = ut
        else: assert np.array_equal(bt, ut)
        mat = vals[ei[:, None] - np.arange(11, -1, -1)]
        hi_l.append(mat.max(axis=1)); lo_l.append(mat.min(axis=1)); cl_l.append(vals[ei])
    HI, LO, CL = np.column_stack(hi_l), np.column_stack(lo_l), np.column_stack(cl_l)

    dm = bt % 1440 == 0
    dt, dc = bt[dm], CL[dm]
    sma16 = pd.DataFrame(dc).rolling(16).mean().to_numpy()
    sma32 = pd.DataFrame(dc).rolling(32).mean().to_numpy()
    r32 = np.where(dc > sma32, 1, np.where(dc < sma32, -1, 0)).astype("i1")
    r16 = np.where(sma16 > sma32, 1, np.where(sma16 < sma32, -1, 0)).astype("i1")
    rboth = np.where((r32 == 1) & (r16 == 1), 1, np.where((r32 == -1) & (r16 == -1), -1, 0)).astype("i1")
    ix_d = np.maximum(dt.searchsorted(bt, "right") - 1, 0)
    d32_h, dboth_h = r32[ix_d], rboth[ix_d]

    rets = np.vstack([np.zeros((1, 6)), np.diff(CL, axis=0) / CL[:-1]])
    vol = pd.DataFrame(rets).rolling(168).std().to_numpy() * np.sqrt(8760.0)
    vol = np.where(np.isfinite(vol), np.maximum(vol, 0.15), 1.0)

    d_raw = np.column_stack([donchian_dir(HI[:, j], LO[:, j], CL[:, j], 24, 12) for j in range(6)])
    d_gate = np.column_stack([donchian_dir(HI[:, j], LO[:, j], CL[:, j], 24, 12, d32_h[:, j]) for j in range(6)])
    d_both = np.where(d_raw == dboth_h, d_raw, 0).astype("i1")
    return bt, d_raw, d_gate, d_both, dboth_h, vol


def schedule(v, r, key, size, mode):
    return v[key]


def main():
    t0 = time.time()
    bt, d_raw, d_gate, d_both, dboth_h, vol = load_hourly_donchian()
    print(f"loaded 6-coin 1h Donchian ({len(bt)} bars, digests OK, {time.time()-t0:.1f}s)", flush=True)

    rows, parts, checks, legs = [], [], [], []
    verifier = FunctionType(engine.verify.__code__, dict(engine.verify.__globals__, schedule=schedule, execute=execute_any))

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n)
        b = s.tape(w, z)
        calendar = s.cuts(first, n)
        for k in ("month", "block"):
            np.testing.assert_array_equal(calendar[k], intervals(w, n, first)[k])

        # 1. Compute 4h strict.py sleeves (room, agree_risk, agree_swap)
        t4, r4, v4 = cap_strict.sample(w, first, z, b, False)
        h_room = cap_strict.schedule(v4, r4, "room", "risk", "wait")
        h_agree = cap_strict.schedule(v4, r4, "agree", "risk", "wait")
        h_aswap = cap_strict.schedule(v4, r4, "agree", "swap", "wait")

        # 2. Slice 1h Donchian & map causal 1h travel.data(w) risk
        t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8")
        ix1 = bt.searchsorted(first + t1, "right") - 1
        assert np.array_equal(bt[ix1], first + t1)

        tr_ts, _, tr_risk = travel.data(w)
        ir = tr_ts.searchsorted(t1, side="right") - 1
        r1 = np.zeros((len(t1), 6, 2), dtype="f8")
        ok_r = ir >= 0
        r1[ok_r] = tr_risk[ir[ok_r]]
        assert np.all(tr_ts[ir[ok_r]] <= t1[ok_r])
        room1 = np.sign(np.round(r1[:, :, 0] - r1[:, :, 1], 10)).astype("i1")

        sig_raw = d_raw[ix1]
        sig_gate = d_gate[ix1]
        sig_both = d_both[ix1]
        sig_room = np.where(sig_raw == room1, sig_raw, 0).astype("i1")
        sig_both_room = np.where(sig_both == room1, sig_both, 0).astype("i1")
        v1 = vol[ix1]

        def frz_vol(sig):
            rw = sig.astype("f8") * (0.10 / (v1 * np.sqrt(6.0)))
            return cap_gross(freeze_weights(sig, rw), 2.0)

        h_don = frz_vol(sig_both)
        h_dong = frz_vol(sig_gate)
        h_don_room = frz_vol(sig_room)
        h_don_both_room = frz_vol(sig_both_room)
        # Asymmetric risk-allowance sizing on 1h Donchian + dboth (capped 2.0x gross)
        al1 = np.where(sig_both > 0, r1[:, :, 0], np.where(sig_both < 0, r1[:, :, 1], 0.0))
        h_don_rsize = cap_gross(freeze_weights(sig_both, sig_both.astype("f8") * al1 * (1.0 / 3.0)), 2.0)

        # 3. Union grid for true single-account weight-level blends
        tu = np.unique(np.r_[t1, t4]).astype("i8")
        u_don = align_ffill(t1, h_don, tu)
        u_dong = align_ffill(t1, h_dong, tu)
        u_room = align_ffill(t4, h_room, tu)
        u_agree = align_ffill(t4, h_agree, tu)
        u_aswap = align_ffill(t4, h_aswap, tu)

        wpanels = {
            "don_dboth_frz": (t1, h_don),
            "don_dMA32g_frz": (t1, h_dong),
            "don_room_frz": (t1, h_don_room),
            "don_dboth_room_frz": (t1, h_don_both_room),
            "don_dboth_rsize_frz": (t1, h_don_rsize),
            "room_alone": (t4, np.ascontiguousarray(h_room)),
            "room_half": (t4, np.ascontiguousarray(0.5 * h_room)),
            "agree_risk": (t4, np.ascontiguousarray(h_agree)),
            "agree_swap": (t4, np.ascontiguousarray(h_aswap)),
            "agree_swap_half": (t4, np.ascontiguousarray(0.5 * h_aswap)),
            "blend_don_room_50_50": (tu, cap_gross(0.5 * u_don + 0.5 * u_room, 5.0)),
            "blend_don_room_70_30": (tu, cap_gross(0.7 * u_don + 0.3 * u_room, 5.0)),
            "blend_don_room_30_70": (tu, cap_gross(0.3 * u_don + 0.7 * u_room, 5.0)),
            "blend_don_agree_50_50": (tu, cap_gross(0.5 * u_don + 0.5 * u_agree, 5.0)),
            "blend_don_aswap_50_50": (tu, cap_gross(0.5 * u_don + 0.5 * u_aswap, 5.0)),
            "blend_don_aswap_30_70": (tu, cap_gross(0.3 * u_don + 0.7 * u_aswap, 5.0)),
            "blend_dong_aswap_50_50": (tu, cap_gross(0.5 * u_dong + 0.5 * u_aswap, 5.0)),
            "blend_eq3_don_aswap_room": (tu, cap_gross((u_don + u_aswap + u_room) / 3.0, 5.0)),
        }
        assert len(wpanels) == 18

        def run_one(key):
            ts, h = wpanels[key]
            rr, rp = [], []
            for case in CASES:
                eq, stats, _ = execute_any(z, ts, h, mark, b, 25, case)
                p = []
                info = dict(window=w, rule=key, hold=1.0, mode="targets", case=case, signals=int(np.count_nonzero(h)), **stats)
                rr.append(s.summarize(eq, calendar, info, p))
                rp.extend(p)
            return rr, rp

        with ThreadPoolExecutor(max_workers=3) as pool:
            res = list(pool.map(run_one, list(wpanels.keys())))

        for rr, rp in res:
            rows.extend(rr); parts.extend(rp)
            for row in rr:
                if row["case"] == "base" and row["dead"] < 0:
                    ts, h = wpanels[row["rule"]]
                    cp = [x for x in rp if x[6] == "base"]
                    item = SimpleNamespace(**row, sizing="targets", action="joint", share=25, id=f"{row['rule']}/base")
                    cuts_df = pd.DataFrame(cp, columns="step window coins rule hours mode case unit i j initial final net".split())
                    chk, cnt = verifier(w, z, mark, b, (ts, {row["rule"]: h}, ts), item, cuts_df)
                    checks.append(chk); legs.extend(cnt)

        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b, wpanels
        gc.collect()

    tables = baseline.summarize(rows, parts)
    a = tables["accounts"]; q = tables["summary"]; p = tables["periods"]
    for k, src in [("rejected", "invalid"), ("depleted", "dead")]:
        q[k] = [int((a.loc[(a.rule == r.rule) & (a.case == r.case), src] >= (1 if k == "rejected" else 0)).sum()) for r in q.itertuples()]
    q["pass"] &= (q.rejected == 0) & (q.depleted == 0)
    q["cagr"] = ((1 + q.older / 100) * (1 + q.middle / 100) * (1 + q.recent / 100)) ** (365 / 1395) * 100 - 100
    q["calmar"] = np.where(q.worst_dd.abs() > 0.1, q.cagr / q.worst_dd.abs(), 0.0)
    agg = a.groupby(["rule", "case"])[["fills", "turnover", "commissions", "pnl", "funding", "ending", "grossMax"]].agg({
        "fills": "sum", "turnover": "sum", "commissions": "sum", "pnl": "sum", "funding": "sum", "ending": "sum", "grossMax": "max"
    }).reset_index()
    agg["be_bp"] = np.where(agg["turnover"] > 0, (agg["pnl"] + agg["funding"]) / agg["turnover"] * 1e4, 0.0)
    q = q.merge(agg[["rule", "case", "fills", "commissions", "be_bp", "grossMax"]], on=["rule", "case"], how="left")
    tables["summary"] = q

    for name, df in tables.items():
        df.to_csv(BASE / f"{name}.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(checks).to_csv(BASE / "audit.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(legs).to_csv(BASE / "legs.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})

    piv = q.pivot(index="rule", columns="case", values="cagr")[CASES]
    binfo = q[q.case == "base"].set_index("rule")[["older", "middle", "recent", "cagr", "worst_dd", "calmar", "month_loss", "month_min", "fills", "commissions", "be_bp", "grossMax"]]
    binfo["delay"] = piv["delay"]; binfo["joint"] = piv["joint"]; binfo["slip"] = piv["slippage"]
    print("\n=== ALL 18 RULES (BASE + DELAY/JOINT/SLIP, SORTED BY CALMAR) ===")
    print(binfo.sort_values("calmar", ascending=False).round(2).to_string())

    # 43-month Pearson correlation matrix across core standalone sleeves (base)
    core = ["don_dboth_frz", "don_dMA32g_frz", "don_room_frz", "room_alone", "agree_risk", "agree_swap"]
    pm = p[(p.unit == "month") & (p.case == "base") & (p.rule.isin(core))].copy()
    pm["mkey"] = pm["window"] + "_" + pm["i"].astype(str)
    mpiv = pm.pivot(index="mkey", columns="rule", values="net")[core]
    print(f"\n=== 43-MONTH CORRELATION MATRIX (n={len(mpiv)}) ===")
    print(mpiv.corr().round(3).to_string())

    au = pd.DataFrame(checks)
    qb = q[q.case == "base"]
    print(f"\nPassed: {int(q['pass'].sum())}/{len(q)} | Positive all 3 (base): {len(qb[(qb.older>0)&(qb.middle>0)&(qb.recent>0)])}/{len(qb)}")
    print(f"Audited {len(au)} accounts, {int(au.minutes.sum())} mins, {int(au.fills.sum())} fills, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}", flush=True)


if __name__ == "__main__":
    main()
