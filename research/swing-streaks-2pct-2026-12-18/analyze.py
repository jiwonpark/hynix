"""Identify all >=2% up/down streaks (ZigZag swings & consecutive 1h candle streaks) across 6 coins."""
import hashlib
import os
import sys
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
STUDY_ROOT = Path(os.environ.get("STUDY_ROOT", "/Users/jiwon/.codex/visualizations/2026/09/12/01a09336-83b7-71c3-9d86-4ee240caeb60"))
RESEARCH_ROOT = os.environ.get("RESEARCH_ROOT", "/private/tmp/macd-spans-20261214.zRxTUU/transitions/pivots/capture/predictors/research")
os.chdir(RESEARCH_ROOT)
_dirs = "joint-scenarios balanced-execution signal-capacity trim-floor persistence barrier-time side-prints inventory-cost market-curvature step-orders volume-balance alignment-effect spot-leads activity-exit broad-transfer turnover-transfer cash-direction peer-disagreement pressure-return thresholds phases reversal defaults exposure prints exercise bursts decision extremes reserve race ladder roundtrip taker footprint fill-risk eth quick scale approach magnitude recurrent policy rebalance confirmation crossings duration defer cash-cost retrace activity tail capacity days discovery cascades offsets matching ranks order cadence resting attribution denominations clock exits slices events".split()
sys.path[:0] = [f"{STUDY_ROOT}/swing-{d}" for d in _dirs] + [f"{STUDY_ROOT}/swing", "."]

import safety as s
import four_state as raw

COINS = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE"]


def zigzag_legs(cl, hi, lo, thr=0.02, use_hl=False):
    """Ex-post ZigZag legs with fractional reversal threshold `thr` (e.g. 0.02 = 2%).
    Returns list of dicts: dir (+1/-1), i0, i1, conf_i, p0, p1, conf_p, pct.
    NOTE: i0/i1 are hindsight pivots; conf_i is the exact first bar where the leg is confirmed."""
    n = len(cl)
    if n < 2:
        return []
    h_arr = hi if use_hl else cl
    l_arr = lo if use_hl else cl
    # Initialize direction on first move >= thr from start
    p_low = l_arr[0]; i_low = 0
    p_high = h_arr[0]; i_high = 0
    direction = 0
    piv_i = 0; piv_p = cl[0]
    ext_i = 0; ext_p = cl[0]
    legs = []
    for i in range(1, n):
        hv = float(h_arr[i]); lv = float(l_arr[i]); cv = float(cl[i])
        if direction == 0:
            if lv < p_low: p_low = lv; i_low = i
            if hv > p_high: p_high = hv; i_high = i
            if p_low > 0 and hv / p_low - 1.0 >= thr:
                direction = 1; piv_i = i_low; piv_p = p_low; ext_i = i; ext_p = hv
            elif p_high > 0 and lv / p_high - 1.0 <= -thr:
                direction = -1; piv_i = i_high; piv_p = p_high; ext_i = i; ext_p = lv
        elif direction == 1:
            if hv >= ext_p:
                ext_i = i; ext_p = hv
            elif lv / ext_p - 1.0 <= -thr:
                legs.append(dict(
                    dir=1, i0=piv_i, i1=ext_i, conf_i=i,
                    p0=piv_p, p1=ext_p, conf_p=cv,
                    pct=(ext_p / piv_p - 1.0) * 100.0,
                ))
                direction = -1; piv_i = ext_i; piv_p = ext_p; ext_i = i; ext_p = lv
        else:
            if lv <= ext_p:
                ext_i = i; ext_p = lv
            elif hv / ext_p - 1.0 >= thr:
                legs.append(dict(
                    dir=-1, i0=piv_i, i1=ext_i, conf_i=i,
                    p0=piv_p, p1=ext_p, conf_p=cv,
                    pct=(ext_p / piv_p - 1.0) * 100.0,
                ))
                direction = 1; piv_i = ext_i; piv_p = ext_p; ext_i = i; ext_p = hv
    if direction != 0 and abs(ext_p / piv_p - 1.0) >= thr:
        legs.append(dict(
            dir=direction, i0=piv_i, i1=ext_i, conf_i=n - 1,
            p0=piv_p, p1=ext_p, conf_p=float(cl[-1]),
            pct=(ext_p / piv_p - 1.0) * 100.0, open=True,
        ))
    return legs


def consec_streaks(cl, thr=0.02):
    """Strictly consecutive same-sign 1h close-to-close runs with cumulative |move| >= thr."""
    n = len(cl)
    out = []
    if n < 2:
        return out
    i0 = 0
    cur_dir = 0
    for i in range(1, n):
        d = 1 if cl[i] > cl[i - 1] else (-1 if cl[i] < cl[i - 1] else 0)
        if d == 0 or (cur_dir != 0 and d != cur_dir):
            if cur_dir != 0:
                pct = (cl[i - 1] / cl[i0] - 1.0) * 100.0
                if abs(pct) >= thr * 100.0:
                    out.append(dict(dir=cur_dir, i0=i0, i1=i - 1, p0=float(cl[i0]), p1=float(cl[i - 1]), pct=pct))
            i0 = i - 1
            cur_dir = d
        elif cur_dir == 0:
            i0 = i - 1
            cur_dir = d
    if cur_dir != 0:
        pct = (cl[n - 1] / cl[i0] - 1.0) * 100.0
        if abs(pct) >= thr * 100.0:
            out.append(dict(dir=cur_dir, i0=i0, i1=n - 1, p0=float(cl[i0]), p1=float(cl[n - 1]), pct=pct))
    return out


def causal_zigzag_eval(legs, fee_bp=5.0):
    """Simple 1x uncompounded return of flipping direction at each leg's confirmation bar `conf_i`."""
    closed = [g for g in legs if not g.get("open")]
    if len(closed) < 2:
        return 0.0, 0.0, 0.0
    rets = []
    for k in range(len(closed) - 1):
        # At closed[k].conf_i, we know closed[k] ended, so we enter in opposite direction (-closed[k].dir)
        side = -closed[k]["dir"]
        ent = closed[k]["conf_p"]
        ex = closed[k + 1]["conf_p"]
        rets.append(side * (ex / ent - 1.0) * 100.0)
    gross = sum(rets)
    net = gross - len(rets) * (2 * fee_bp / 100.0)
    wr = 100.0 * sum(1 for r in rets if r > 0) / len(rets)
    return gross, net, wr


def fmt_kst(abs_min):
    return pd.Timestamp(abs_min * 60 + 9 * 3600, unit="s").strftime("%Y-%m-%d %H:%M")


def main():
    ref = pd.read_csv(STUDY_ROOT / "swing-macd-slices" / "sources.csv")
    first_r, days_r = s.windows["recent"]
    ts_rec = np.arange((-first_r) % 60, days_r * 1440 - 5, 60, dtype="i8")

    sum_rows = []
    eth_zz_rows = []
    for coin in COINS:
        a, x = raw.perp(coin, True); b, y = raw.perp(coin, False)
        times = np.r_[a, b]; vals = np.r_[x, y]
        daily = times % 1440 == 0
        digest = ref[(ref.source == "perp") & (ref.coin == coin)].digest.item()
        assert hashlib.sha256(times[daily].tobytes() + vals[daily].tobytes()).hexdigest() == digest
        ei = np.flatnonzero(times % 60 == 0); ei = ei[ei >= 11]
        ut = times[ei]
        mat = vals[ei[:, None] - np.arange(11, -1, -1)]
        hi, lo, cl = mat.max(axis=1), mat.min(axis=1), vals[ei]
        ix = ut.searchsorted(first_r + ts_rec, "right") - 1
        assert np.array_equal(ut[ix], first_r + ts_rec)
        h_r, l_r, c_r = hi[ix], lo[ix], cl[ix]

        zz = zigzag_legs(c_r, h_r, l_r, thr=0.02, use_hl=False)
        cs = consec_streaks(c_r, thr=0.02)
        up_zz = [g for g in zz if g["dir"] > 0]
        dn_zz = [g for g in zz if g["dir"] < 0]
        g_sum, n_sum, wr = causal_zigzag_eval(zz, fee_bp=5.0)
        sum_rows.append(dict(
            coin=coin,
            zz_count=len(zz), zz_up=len(up_zz), zz_dn=len(dn_zz),
            zz_per_day=round(len(zz) / days_r, 2),
            zz_med_abs_pct=round(float(np.median([abs(g["pct"]) for g in zz])), 2),
            zz_med_bars=round(float(np.median([g["i1"] - g["i0"] for g in zz])), 1),
            zz_hindsight_sum_pct=round(sum(abs(g["pct"]) for g in zz), 1),
            zz_causal_gross_pct=round(g_sum, 1),
            zz_causal_net5bp_pct=round(n_sum, 1),
            zz_causal_wr_pct=round(wr, 1),
            consec_count=len(cs),
            consec_up=sum(1 for g in cs if g["dir"] > 0),
            consec_dn=sum(1 for g in cs if g["dir"] < 0),
            consec_med_abs_pct=round(float(np.median([abs(g["pct"]) for g in cs])), 2),
        ))
        if coin == "ETH":
            for k, g in enumerate(zz, 1):
                eth_zz_rows.append(dict(
                    id=k, dir="UP" if g["dir"] > 0 else "DOWN",
                    start_kst=fmt_kst(int(first_r + ts_rec[g["i0"]])),
                    end_kst=fmt_kst(int(first_r + ts_rec[g["i1"]])),
                    bars=g["i1"] - g["i0"],
                    start_px=round(g["p0"], 2), end_px=round(g["p1"], 2),
                    pct=round(g["pct"], 2),
                    confirmed_kst=fmt_kst(int(first_r + ts_rec[g["conf_i"]])),
                    confirm_px=round(g["conf_p"], 2),
                ))

    sdf = pd.DataFrame(sum_rows)
    sdf.to_csv(BASE / "summary.csv", index=False)
    edf = pd.DataFrame(eth_zz_rows)
    edf.to_csv(BASE / "eth_zigzag_2pct.csv", index=False)
    print("\n=== >=2% STREAKS (RECENT 360 DAYS, 1H CLOSES) ===")
    print(sdf.to_string(index=False))
    print(f"\nETH ZigZag >=2% latest 12 streaks (out of {len(edf)}):")
    print(edf.tail(12).to_string(index=False))


if __name__ == "__main__":
    main()
