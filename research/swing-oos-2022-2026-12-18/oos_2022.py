"""TRUE BLIND OUT-OF-SAMPLE TEST ON 2022 (LUNA / 3AC / FTX: BTC -64%, ETH -68%, SOL -94%)
using exact frozen strategies from Iterations 1-5 + VolTarget + Kelly + Funding Carry.
Also runs a parity check on `older` (2023-2024) comparing reconstructed archive tape vs official s.tape/marks0,
and outputs a complete 5-year calendar breakdown (2022 OOS, 2023, 2024, 2025, 2026).
"""
import gc, importlib.util, os, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "swing-chop-engine-2026-12-18"))
import carry_blend as cb
cs_mod = cb.cs; sdr = cb.sdr; soi = cb.soi; s = soi.s; cap_strict = soi.cap_strict; soi3 = cb.soi3
COINS = soi.COINS; CASES = ["noCommission", "base", "joint"]

SR = Path(os.environ.get("STUDY_ROOT", "/Users/jiwon/.codex/visualizations/2026/09/12/01a09336-83b7-71c3-9d86-4ee240caeb60"))
RR = Path(os.environ.get("RESEARCH_ROOT", "/private/tmp/macd-spans-20261214.zRxTUU/transitions/pivots/capture/predictors/research"))
os.chdir(RR)

# Load exact baskets.risks formula (20-line pure numpy) without executing baskets' top-level imports
_src = (SR / "swing-broad-transfer" / "baskets.py").read_text()
_D = 1440
def calc_risks_exact(z, t):
    """Exact copy of swing-broad-transfer/baskets.py:risks(z, t)."""
    high = pd.DataFrame(z[:, :, 1]).rolling(_D).max().values
    low = pd.DataFrame(z[:, :, 2]).rolling(_D).min().values
    a = t[:, None] - np.arange(30)[None, :] * _D
    y = z[np.maximum(a - _D, 0), :, 3]
    down = 1.0 - low[np.maximum(a, 0)] / y
    up = high[np.maximum(a, 0)] / y - 1.0
    shock = np.stack([down, up], axis=3)
    shock[a < _D] = np.nan
    n = np.sum(a >= _D, axis=1)
    level = np.full((len(t), 6, 2), 0.10)
    for k in range(7, 31):
        m = n == k
        if m.any():
            level[m] = np.maximum(0.0, np.percentile(shock[m, :k], 90, axis=1))
    return np.minimum(1.0, 0.03 / (5.0 * (level + 0.002)))


def load_archive_slice(start_date, days, warm_days=29):
    """Load exact minute-level z (n+1, 6, 6), reconstructed b (n, 6, 4), and mark (n+1, 6, 2) from *-archive.npy."""
    epoch = int(pd.Timestamp("2021-12-01", tz="UTC").timestamp() // 60)
    first = int(pd.Timestamp(start_date, tz="UTC").timestamp() // 60)
    n = days * 1440
    warm = warm_days * 1440
    i0 = first - epoch
    assert i0 >= warm + 1, f"need {warm+1} warm minutes before {start_date}, got {i0}"

    arrs = [np.load(RR / f"{c}-archive.npy", mmap_mode="r") for c in COINS]
    def make_zb(pos, length):
        z = np.empty((length + 1, 6, 6), dtype="f8")
        b = np.zeros((length, 6, 4), dtype="f8")
        for j, a in enumerate(arrs):
            sl = a[pos - 1 : pos + length]
            z[:, j, :6] = sl[:, :6]
            qvol = sl[1:, 5]
            tbqv = np.clip(sl[1:, 6], 0.0, qvol)
            tsqv = qvol - tbqv
            lo, hi, cl = sl[1:, 2], sl[1:, 1], sl[1:, 3]
            typ = np.clip((hi + lo + cl) / 3.0, lo, hi)
            typ = np.where(typ > 0, typ, np.maximum(cl, 1e-12))
            bq = np.where(tbqv > 0, tbqv / typ, 0.0)
            sq = np.where(tsqv > 0, tsqv / typ, 0.0)
            b[:, j, 0] = sq; b[:, j, 1] = np.where(sq > 0, typ, 0.0)
            b[:, j, 2] = bq; b[:, j, 3] = np.where(bq > 0, typ, 0.0)
        return np.ascontiguousarray(z), np.ascontiguousarray(b)

    z, b = make_zb(i0, n)
    pre_z, pre_b = make_zb(i0 - warm, warm)
    np.testing.assert_array_equal(pre_z[-1], z[0])
    # Mark min-order steps: ceil(5.5 USDT / (px * stepSize)) clipped to >= 1
    step = s.bounds[:, 0]
    m_steps = np.maximum(1, np.ceil(5.5 / np.maximum(z[:, :, 3] * step[None, :], 1e-12))).astype(np.uint16)
    mark = np.ascontiguousarray(np.stack([m_steps, m_steps], axis=2))
    return first, z, b, mark, pre_z, pre_b


def build_frozen_from_archive(first, z, b, pre_z, pre_b, bt, CL, vol_ann, z24h, er168, use_official_r4=None, use_official_v4=None):
    """Build all 17 FROZEN strategies using exact cap_strict.signals + split_fit + baskets.risks."""
    n = len(z) - 1
    warm = len(pre_b)
    t4 = np.arange((-first) % 240, n - 5, 240, dtype="i8") + 5
    if use_official_r4 is not None and use_official_v4 is not None:
        r4, v4 = use_official_r4, use_official_v4
    else:
        # Exact baskets.risks using z with 29d prefix so even day 1 of 2022 uses full 30d history!
        z_full_r = np.concatenate((pre_z[:-1], z))
        r4 = calc_risks_exact(z_full_r, t4 + warm)
        del z_full_r
        # Exact cap_strict.panel + split_fit
        join = 12 * 1440
        z0 = np.concatenate((pre_z[:-1], z[:join + 1]))
        b0 = np.concatenate((pre_b, b[:join]))
        tx = np.arange((warm - first) % 240, len(b0) - 5, 240, dtype="i8") + 5
        x0, s0 = cap_strict.signals(z0, b0, tx, False)
        y0 = cap_strict.returns(z0, tx, s0, False)
        del z0, b0
        x1, s1 = cap_strict.signals(z, b, t4, False)
        y1 = cap_strict.returns(z, t4, s1, False)
        use = t4 >= 10080
        keep = tx < warm + 10080
        grid = np.r_[tx[keep], t4[use] + warm]
        start = int(grid.searchsorted(warm))
        assert np.array_equal(grid[start:] - warm, t4)
        x = np.concatenate((x0[keep], x1[use]))
        y = np.concatenate((y0[keep], y1[use]))
        fit, _ = cap_strict.split_fit(grid, x, y, False)
        c, m = fit["together"]; d, e = fit["endpoint"]
        sgn = lambda arr: np.sign(np.round(arr, 10)).astype("i1")
        market = sgn(np.broadcast_to(-c[start:, :, 0], m[start:, :, 0].shape))
        room = sgn(r4[:, :, 0] - r4[:, :, 1])
        data_v = {"room": room, "market": market, "endpoint": sgn((e - d)[start:, :, 0]), "agree": market * (market == room)}
        v4 = {k: np.stack([a, a], axis=-1) for k, a in data_v.items()}

    # Compute hourly CL/vol/z24/er168 from z+pre_z (for 2022) or bt/CL (identical)
    z_all = np.concatenate((pre_z[:-1], z))
    # 1h close indices relative to z_all
    first_all = first - warm
    h_idx = np.arange((-first_all) % 60, len(z_all), 60, dtype="i8")
    bt_loc = first_all + h_idx
    CL_loc = z_all[h_idx, :, 3]
    del z_all
    rets = np.vstack([np.zeros((1, 6)), np.diff(CL_loc, axis=0) / CL_loc[:-1]])
    vol_h = pd.DataFrame(rets).rolling(168).std().to_numpy()
    va_loc = np.where(np.isfinite(vol_h), np.maximum(vol_h * np.sqrt(8760.0), 0.15), 1.0)
    v24_loc = np.where(np.isfinite(vol_h), np.maximum(vol_h * np.sqrt(24.0), 0.005), 0.03)
    z24_loc = np.full_like(CL_loc, np.nan); z24_loc[24:] = (CL_loc[24:] / CL_loc[:-24] - 1.0) / v24_loc[24:]
    er_loc, _ = sdr.compute_regime_features(CL_loc)

    ix4 = bt_loc.searchsorted(first + t4, "right") - 1
    va4 = va_loc[ix4].mean(axis=1)
    z24_4 = z24_loc[ix4]
    er4 = er_loc[ix4]

    h_room4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "room", "risk", "wait"))
    h_agree4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "agree", "risk", "wait"))
    h_end4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "endpoint", "risk", "wait"))

    rm4_s = v4["room"][:, :, 1].astype("i1")
    ag4_s = v4["agree"][:, :, 1].astype("i1")
    nc4_rm = np.where(np.isfinite(z24_4) & ((rm4_s * z24_4) > 1.0), 0, rm4_s)
    h_rm4_c_nc = soi3.wait_schedule_cont(rm4_s, r4, 6, allowed=nc4_rm, clip_mult=1.5)
    cap = lambda x, c=4.0: soi.cap_gross(x, c)

    h_orth = cap(h_rm4_c_nc + h_end4, 4.5)
    h_vt65 = cap(h_orth * np.clip(0.65 / va4, 0.25, 1.5)[:, None], 4.0)
    h_kel15 = cap(h_orth * np.clip((0.65 / va4) ** 1.5, 0.15, 1.5)[:, None], 4.0)
    h_kel20 = cap(h_orth * np.clip((0.65 / va4) ** 2.0, 0.10, 1.5)[:, None], 4.0)
    h_vter = cap(h_vt65 * np.clip(er4 / 0.10, 0.50, 1.00)[:, None], 4.0)

    # Funding carry using pre_z warmup too so day 1 of 2022 has full 14d/21d funding!
    fr_pre = pre_z[1:, :, 4] / np.maximum(pre_z[:-1, :, 3], 1e-12)
    fr_cur = z[1:, :, 4] / np.maximum(z[:-1, :, 3], 1e-12)
    fr_all = np.vstack([fr_pre, fr_cur])
    fr_cum = np.vstack([np.zeros((1, 6)), np.cumsum(fr_all, axis=0)])
    t4_w = t4 + warm
    fr_4h = fr_cum[t4_w] - fr_cum[np.maximum(0, t4_w - 240)]
    c14 = cs_mod.cs_weights(-pd.DataFrame(fr_4h).rolling(84, min_periods=1).sum().to_numpy(), gross=1.5, band=0.08)
    c21 = cs_mod.cs_weights(-pd.DataFrame(fr_4h).rolling(126, min_periods=1).sum().to_numpy(), gross=1.5, band=0.08)
    h_k_c14_50 = cap(h_kel20 + 0.50 * c14, 4.0)

    wpanels = {
        "room_alone": (t4, h_room4),
        "agree_risk": (t4, h_agree4),
        "endpoint_risk": (t4, h_end4),
        "rm4h_cont_nc": (t4, h_rm4_c_nc),
        "room_plus_end_050x": (t4, cap(0.5 * (h_room4 + h_end4), 4.0)),
        "orth_100x": (t4, cap(h_orth, 4.0)),
        "vt65_025x": (t4, cap(0.25 * h_vt65, 4.0)),
        "vt65_050x": (t4, cap(0.50 * h_vt65, 4.0)),
        "vt65_100x": (t4, h_vt65),
        "kelly_p15": (t4, h_kel15),
        "kelly_p20": (t4, h_kel20),
        "vt_er_shrink": (t4, h_vter),
        "carry_cs_14d": (t4, cap(c14, 3.0)),
        "kel20_c14_033": (t4, cap(h_kel20 + 0.33 * c14, 4.0)),
        "kel20_c21_050": (t4, cap(h_kel20 + 0.50 * c21, 4.0)),
        "kel20_c14_050_half": (t4, cap(0.50 * h_k_c14_50, 4.0)),
        "vter_c14_050": (t4, cap(h_vter + 0.50 * c14, 4.0)),
    }
    return t4, wpanels


def main():
    t0 = time.time()
    print("=== 1. CALIBRATION / PARITY CHECK ON `older` (2023-01-01 -> 2024-12-01) ===", flush=True)
    first_o, z_o, b_o, m_o, pz_o, pb_o = load_archive_slice("2023-01-01", 700, 29)
    # Compare against official older from s.accounts
    for w, first_off, z_off in s.accounts():
        if w != "older": continue
        mark_off = s.prices("older", len(z_off) - 1); b_off = s.tape("older", z_off)
        t4_off, r4_off, v4_off = cap_strict.sample("older", first_off, z_off, b_off, False)
        _, wp_rec = build_frozen_from_archive(first_o, z_o, b_o, pz_o, pb_o, None, None, None, None, None)
        _, wp_off = build_frozen_from_archive(first_off, z_off, b_off, pz_o, pb_o, None, None, None, None, None, r4_off, v4_off)
        for k in ["room_alone", "endpoint_risk", "vt65_100x", "kelly_p20", "kel20_c14_033"]:
            e1, st1, _ = soi.execute_any(z_o, *wp_rec[k], m_o, b_o, 25, "base")
            e2, st2, _ = soi.execute_any(z_off, *wp_off[k], mark_off, b_off, 25, "base")
            print(f"  {k:18s}: reconstructed={(e1[-1]/1000-1)*100:+6.1f}% (DD {st1['stressDD']:6.2f}%)  vs  official={(e2[-1]/1000-1)*100:+6.1f}% (DD {st2['stressDD']:6.2f}%)")
        # Also save 2023 vs 2024 split of official older for all 17 rules
        yr_rets = {}
        yr_dds = {}
        for k in wp_off:
            e2, st2, _ = soi.execute_any(z_off, *wp_off[k], mark_off, b_off, 25, "base")
            # 2023: day 0..365; 2024: day 365..700 (335d)
            d365 = 365 * 1440
            r23 = (e2[d365] / e2[0] - 1) * 100
            r24 = (e2[-1] / e2[d365] - 1) * 100
            pk23 = np.maximum.accumulate(e2[:d365+1:60]); dd23 = ((e2[:d365+1:60]/pk23-1)*100).min()
            pk24 = np.maximum.accumulate(e2[d365::60]); dd24 = ((e2[d365::60]/pk24-1)*100).min()
            yr_rets.setdefault(k, {})["2023"] = round(float(r23), 1)
            yr_rets[k]["2024"] = round(float(r24), 1)
            yr_dds.setdefault(k, {})["2023"] = round(float(dd23), 1)
            yr_dds[k]["2024"] = round(float(dd24), 1)
        del z_off, mark_off, b_off, wp_off, wp_rec
    del z_o, b_o, m_o, pz_o, pb_o; gc.collect()

    # Load 2025 (middle) and 2026 (recent) from official s.accounts
    for w, first, z in s.accounts():
        if w not in ("middle", "recent"): continue
        mark = s.prices(w, len(z) - 1); b = s.tape(w, z)
        t4_off, r4_off, v4_off = cap_strict.sample(w, first, z, b, False)
        pre_z, pre_b, _ = cap_strict.prefix(w, first, z)
        _, wp = build_frozen_from_archive(first, z, b, pre_z, pre_b, None, None, None, None, None, r4_off, v4_off)
        yl = "2025" if w == "middle" else "2026"
        for k in wp:
            eq, st, _ = soi.execute_any(z, *wp[k], mark, b, 25, "base")
            yr_rets[k][yl] = round(float((eq[-1] / 1000 - 1) * 100), 1)
            yr_dds[k][yl] = round(float(st["stressDD"]), 1)
        del z, mark, b, pre_z, pre_b, wp; gc.collect()

    print(f"\n=== 2. TRUE BLIND OUT-OF-SAMPLE TEST: 2022-01-01 -> 2022-12-31 (365d, LUNA/3AC/FTX) ===", flush=True)
    first_22, z_22, b_22, m_22, pz_22, pb_22 = load_archive_slice("2022-01-01", 365, 29)
    t4_22, wp_22 = build_frozen_from_archive(first_22, z_22, b_22, pz_22, pb_22, None, None, None, None, None)

    oos_rows = []
    for k, (ts, h) in wp_22.items():
        res_c = {}
        for case in CASES:
            eq, st, _ = soi.execute_any(z_22, ts, h, m_22, b_22, 25, case)
            res_c[case] = (float((eq[-1] / 1000 - 1) * 100), float(st["stressDD"]), st, eq)
        r_base, dd_base, st_b, eq_b = res_c["base"]
        be_bp = (st_b["pnl"] + st_b["funding"]) / max(1e-12, st_b["turnover"]) * 1e4
        t_day = np.arange(0, len(eq_b), 1440)
        eq_d = eq_b[t_day]; pk = np.maximum.accumulate(eq_d); dd_d = (eq_d / pk - 1) * 100
        mx = 0; cur = 0
        for v in (dd_d < 0): cur = cur + 1 if v else 0; mx = max(mx, cur)
        oos_rows.append(dict(
            rule=k,
            oos22_base=round(r_base, 1),
            oos22_dd=round(dd_base, 1),
            oos22_calmar=round(r_base / max(0.1, abs(dd_base)), 2),
            oos22_0bp=round(res_c["noCommission"][0], 1),
            oos22_joint=round(res_c["joint"][0], 1),
            oos22_be=round(be_bp, 1),
            oos22_gmax=round(float(st_b["grossMax"]), 2),
            oos22_dead=int(st_b["dead"] >= 0),
            oos22_uw=mx,
            y2023=yr_rets[k]["2023"],
            y2024=yr_rets[k]["2024"],
            y2025=yr_rets[k]["2025"],
            y2026=yr_rets[k]["2026"],
        ))
    odf = pd.DataFrame(oos_rows).sort_values("oos22_calmar", ascending=False)
    odf.to_csv(BASE / "oos_2022_summary.csv", index=False)
    print("\n=== FULL 5-YEAR CALENDAR TABLE (2022 = BLIND OOS | 2023-2026 = IN-SAMPLE, BASE 1m/5bp %) ===")
    print(odf[["rule", "oos22_base", "oos22_dd", "oos22_calmar", "oos22_joint", "oos22_be", "oos22_gmax", "oos22_dead", "y2023", "y2024", "y2025", "y2026"]].to_string(index=False))
    print(f"\nPositive in BLIND 2022 (base): {int((odf.oos22_base > 0).sum())}/{len(odf)} | Dead in 2022: {int(odf.oos22_dead.sum())}")
    print(f"Done in {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
