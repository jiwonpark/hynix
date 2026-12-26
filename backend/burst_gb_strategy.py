"""Strictly causal feature extraction, pure-NumPy HistGB inference, and replay for `sz_r48_gb_percoin_cv`.

Matches `research/swing-surge-nn-2026-12-18/build_features.py` and
`research/swing-5fold-cv-mlp-2026-12-18/build_all.py` without requiring scikit-learn or scipy at runtime.

Universe:
  - Feature universe (6 coins): BTCUSDT, ETHUSDT, SOLUSDT, XRPUSDT, BNBUSDT, DOGEUSDT
    (XRPUSDT is used strictly for cross-coin median/breadth features to match training 1:1; never traded.)
  - Traded universe (5 coins):  BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT, DOGEUSDT
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

KST = timezone(timedelta(hours=9))
STRATEGY_ID = "sz_r48_gb_percoin_cv"
MODELS_PATH = Path(__file__).resolve().parent / "burst_gb_models.json"

# Exact column order matching build_features.py / soi.COINS
COINS_ALL: Tuple[str, ...] = ("BTC", "ETH", "SOL", "XRP", "BNB", "DOGE")
ALL_SYMBOLS: Tuple[str, ...] = tuple(f"{c}USDT" for c in COINS_ALL)
TRADED_COINS: Tuple[str, ...] = ("BTC", "ETH", "SOL", "BNB", "DOGE")
TRADED_SYMBOLS: Tuple[str, ...] = tuple(f"{c}USDT" for c in TRADED_COINS)
SYMBOL_TO_IDX: Dict[str, int] = {sym: i for i, sym in enumerate(ALL_SYMBOLS)}
XRP_IDX = COINS_ALL.index("XRP")
KEEP5_IDX: Tuple[int, ...] = tuple(i for i in range(6) if i != XRP_IDX)

N_DIR_FEATURES = 41
N_FEATURES = 55
MIN_1H_WARMUP_BARS = 696  # 29 days of completed 1h bars for 28d SMA & 30d shock risks
MIN_5M_HOURS_FOR_EFF24 = 24  # 24h of 5m bars needed for exact eff24 / vol_conc

DEFAULT_CONFIG: Dict[str, Any] = {
    "enabled_coins": list(TRADED_SYMBOLS),
    "direction_mode": "both",  # "both" | "long_only" | "short_only"
    # Entry conditions
    "use_z4_gate": True,
    "z4_min": 2.0,
    "use_qr4_gate": True,
    "qr4_min": 2.0,
    "use_room_gate": True,
    "use_ml_prob_gate": False,  # OFF by default to match sz_r48_gb_percoin_cv exactly
    "ml_prob_min": 0.45,
    # Sizing conditions
    "use_ml_sizing": True,
    "ml_p_floor": 0.36,
    "ml_p_span": 0.18,
    "ml_mult_min": 0.25,
    "ml_mult_max": 1.55,
    "use_kelly_vol": True,
    "kelly_target_vol": 0.65,
    # Exit conditions
    "use_take_profit": True,
    "tp_pct": 8.0,
    "use_max_hold": True,
    "max_hold_hours": 48,
    # Exposure / risk caps (aggressive research default: 1.0x scale, 4.5x gross hard cap, < 5x exchange lev)
    "risk_scale": 1.0,
    "per_coin_cap": 2.5,
    "max_gross_leverage": 4.5,
    "exchange_leverage": 5,
    "max_book_spread_bps": 15.0,
    "fee_bps": 5.0,
}


def fmt_kst(epoch_s: Optional[float]) -> Optional[str]:
    if epoch_s is None or not math.isfinite(float(epoch_s)):
        return None
    return datetime.fromtimestamp(float(epoch_s), tz=KST).strftime("%Y-%m-%d %H:%M:%S KST")


def fmt_utc(epoch_s: Optional[float]) -> Optional[str]:
    if epoch_s is None or not math.isfinite(float(epoch_s)):
        return None
    return datetime.fromtimestamp(float(epoch_s), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _clamp(val: Any, lo: float, hi: float, default: float) -> float:
    try:
        v = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v):
        return default
    return max(lo, min(hi, v))


def normalize_config(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    cfg = dict(DEFAULT_CONFIG)
    for bkey in (
        "use_z4_gate",
        "use_qr4_gate",
        "use_room_gate",
        "use_ml_prob_gate",
        "use_ml_sizing",
        "use_kelly_vol",
        "use_take_profit",
        "use_max_hold",
    ):
        if bkey in src:
            cfg[bkey] = bool(src[bkey])

    dm = str(src.get("direction_mode", cfg["direction_mode"])).strip().lower()
    cfg["direction_mode"] = dm if dm in ("both", "long_only", "short_only") else "both"

    if "enabled_coins" in src and isinstance(src["enabled_coins"], list):
        cleaned = []
        for item in src["enabled_coins"]:
            s = str(item or "").strip().upper()
            if not s.endswith("USDT") and s in TRADED_COINS:
                s = f"{s}USDT"
            if s in TRADED_SYMBOLS and s not in cleaned:
                cleaned.append(s)
        cfg["enabled_coins"] = cleaned
    else:
        cfg["enabled_coins"] = list(DEFAULT_CONFIG["enabled_coins"])

    cfg["z4_min"] = round(_clamp(src.get("z4_min", cfg["z4_min"]), 0.25, 8.0, 2.0), 4)
    cfg["qr4_min"] = round(_clamp(src.get("qr4_min", cfg["qr4_min"]), 0.25, 10.0, 2.0), 4)
    cfg["ml_prob_min"] = round(_clamp(src.get("ml_prob_min", cfg["ml_prob_min"]), 0.05, 0.95, 0.45), 4)
    cfg["ml_p_floor"] = round(_clamp(src.get("ml_p_floor", cfg["ml_p_floor"]), 0.05, 0.85, 0.36), 4)
    cfg["ml_p_span"] = round(_clamp(src.get("ml_p_span", cfg["ml_p_span"]), 0.02, 1.0, 0.18), 4)
    cfg["ml_mult_min"] = round(_clamp(src.get("ml_mult_min", cfg["ml_mult_min"]), 0.0, 2.0, 0.25), 4)
    cfg["ml_mult_max"] = round(
        _clamp(src.get("ml_mult_max", cfg["ml_mult_max"]), cfg["ml_mult_min"], 3.0, 1.55), 4
    )
    cfg["kelly_target_vol"] = round(
        _clamp(src.get("kelly_target_vol", cfg["kelly_target_vol"]), 0.15, 2.0, 0.65), 4
    )
    cfg["tp_pct"] = round(_clamp(src.get("tp_pct", cfg["tp_pct"]), 0.5, 50.0, 8.0), 4)
    cfg["max_hold_hours"] = int(round(_clamp(src.get("max_hold_hours", cfg["max_hold_hours"]), 1, 336, 48)))
    cfg["risk_scale"] = round(_clamp(src.get("risk_scale", cfg["risk_scale"]), 0.1, 1.5, 1.0), 4)
    cfg["per_coin_cap"] = round(_clamp(src.get("per_coin_cap", cfg["per_coin_cap"]), 0.2, 3.0, 2.5), 4)
    cfg["max_gross_leverage"] = round(
        _clamp(src.get("max_gross_leverage", cfg["max_gross_leverage"]), 0.5, 5.0, 4.5), 4
    )
    cfg["exchange_leverage"] = int(
        round(_clamp(src.get("exchange_leverage", cfg["exchange_leverage"]), 1, 10, 5))
    )
    cfg["max_book_spread_bps"] = round(
        _clamp(src.get("max_book_spread_bps", cfg["max_book_spread_bps"]), 1.0, 100.0, 15.0), 2
    )
    cfg["fee_bps"] = round(_clamp(src.get("fee_bps", cfg["fee_bps"]), 0.0, 50.0, 5.0), 2)
    return cfg


@lru_cache(maxsize=2)
def load_model_bundle(path: str = str(MODELS_PATH)) -> Dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(
            f"Missing exported HistGB model file: {p}. Run scripts/export_burst_gb_models.py."
        )
    bundle = json.loads(p.read_text(encoding="utf-8"))
    if bundle.get("schema_version") != 1 or bundle.get("strategy_id") != STRATEGY_ID:
        raise ValueError(f"Unsupported model bundle schema in {p}")
    return bundle


def model_set_for_timestamp(bundle: Dict[str, Any], close_epoch_s: float) -> str:
    cutoff = float(bundle.get("live_cutoff_epoch_s", 1797379200))
    return "live_2027" if float(close_epoch_s) >= cutoff else "fold_2026"


def predict_proba_single(model: Dict[str, Any], x_row: Sequence[float]) -> float:
    mean = model["mean"]
    scale = model["scale"]
    n = len(mean)
    xs = [0.0] * n
    for k in range(n):
        v = float(x_row[k])
        if not math.isfinite(v):
            xs[k] = float("nan")
        else:
            s = scale[k]
            z = (v - mean[k]) / s if s != 0.0 else 0.0
            if z < -5.0:
                z = -5.0
            elif z > 5.0:
                z = 5.0
            xs[k] = z
    acc = float(model["baseline"])
    for nodes in model["trees"]:
        idx = 0
        while True:
            nd = nodes[idx]
            if len(nd) == 1:
                acc += nd[0]
                break
            v = xs[nd[0]]
            if math.isnan(v):
                idx = nd[2] if nd[4] else nd[3]
            elif v <= nd[1]:
                idx = nd[2]
            else:
                idx = nd[3]
    if acc >= 0.0:
        e = math.exp(-acc)
        return 1.0 / (1.0 + e)
    e = math.exp(acc)
    return e / (1.0 + e)


def predict_proba_batch(model: Dict[str, Any], X: np.ndarray) -> np.ndarray:
    arr = np.asarray(X, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr[None, :]
    out = np.empty(len(arr), dtype=np.float64)
    for i in range(len(arr)):
        out[i] = predict_proba_single(model, arr[i])
    return out


def bundle_public_summary(bundle: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "strategy_id": bundle.get("strategy_id"),
        "exported_at_utc": bundle.get("exported_at_utc"),
        "live_cutoff_utc": bundle.get("live_cutoff_utc"),
        "live_cutoff_epoch_s": bundle.get("live_cutoff_epoch_s"),
        "n_features": len(bundle.get("fnames", [])),
        "n_dir": bundle.get("n_dir", N_DIR_FEATURES),
        "sets": {},
    }
    for sname in ("live_2027", "fold_2026"):
        out["sets"][sname] = {
            sym: {
                "n_trees": m["n_trees"],
                **(m.get("meta") or {}),
            }
            for sym, m in bundle["models"].get(sname, {}).items()
        }
    return out


# ---- Rolling helpers (exact copies of build_features.py / ma_align_scan.py / dir_scan.py) ----

def _roll_sum(a: np.ndarray, w: int) -> np.ndarray:
    return pd.DataFrame(a).rolling(w, min_periods=1).sum().to_numpy()


def _roll_mean(a: np.ndarray, w: int) -> np.ndarray:
    return pd.DataFrame(a).rolling(w, min_periods=max(1, w // 4)).mean().to_numpy()


def _roll_std(a: np.ndarray, w: int) -> np.ndarray:
    return pd.DataFrame(a).rolling(w, min_periods=max(2, w // 4)).std().to_numpy()


def _roll_med(a: np.ndarray, w: int) -> np.ndarray:
    return pd.DataFrame(a).rolling(w, min_periods=max(1, w // 4)).median().to_numpy()


def _roll_max(a: np.ndarray, w: int) -> np.ndarray:
    return pd.DataFrame(a).rolling(w, min_periods=1).max().to_numpy()


def _roll_min(a: np.ndarray, w: int) -> np.ndarray:
    return pd.DataFrame(a).rolling(w, min_periods=1).min().to_numpy()


def _sma(a: np.ndarray, w: int) -> np.ndarray:
    return pd.DataFrame(a).rolling(w, min_periods=w).mean().to_numpy()


def _ema(a: np.ndarray, w: int) -> np.ndarray:
    return pd.DataFrame(a).ewm(span=w, adjust=False, min_periods=w).mean().to_numpy()


def _consec_same(sign_arr: np.ndarray) -> np.ndarray:
    M, K = sign_arr.shape
    out = np.zeros((M, K), dtype="f8")
    for j in range(K):
        cur = 0
        for i in range(M):
            v = sign_arr[i, j]
            if v > 0:
                cur = cur + 1 if cur > 0 else 1
            elif v < 0:
                cur = cur - 1 if cur < 0 else -1
            else:
                cur = 0
            out[i, j] = cur
    return out


def calc_risks_1h(H1: np.ndarray, L1: np.ndarray, C1: np.ndarray) -> np.ndarray:
    """Exact 1h-sampled equivalent of `oos_2022.calc_risks_exact` (30 daily 24h high/low shocks)."""
    M, K = C1.shape
    D = 24
    high24 = pd.DataFrame(H1).rolling(D, min_periods=D).max().to_numpy()
    low24 = pd.DataFrame(L1).rolling(D, min_periods=D).min().to_numpy()
    t = np.arange(M, dtype="i8")
    a = t[:, None] - np.arange(30, dtype="i8")[None, :] * D
    y = C1[np.maximum(a - D, 0)]
    down = 1.0 - low24[np.maximum(a, 0)] / np.maximum(y, 1e-12)
    up = high24[np.maximum(a, 0)] / np.maximum(y, 1e-12) - 1.0
    shock = np.stack([down, up], axis=3)  # (M, 30, K, 2)
    valid = (a >= D) & (a - D >= 0)
    shock[~valid] = np.nan
    n = np.sum(valid, axis=1)
    level = np.full((M, K, 2), 0.10, dtype="f8")
    for k in range(7, 31):
        mask = n == k
        if mask.any():
            level[mask] = np.maximum(0.0, np.nanpercentile(shock[mask, :k], 90, axis=1))
    return np.minimum(1.0, 0.03 / (5.0 * (level + 0.002)))


def hyperion_trend_score(c: np.ndarray, W: int = 168) -> np.ndarray:
    M, K = c.shape
    out = np.full((M, K), np.nan, dtype="f8")
    if M < W:
        return out
    logs = np.log(np.maximum(c, 1e-12))
    lret = np.diff(logs, axis=0)
    rstd = pd.DataFrame(lret).rolling(W - 1, min_periods=W - 1).std(ddof=0).to_numpy()
    rstd_full = np.vstack([np.full((1, K), np.nan), rstd])
    x = np.arange(W, dtype="f8") - (W - 1) / 2.0
    kern = x[::-1] / float((x * x).sum())
    slope = np.full((M, K), np.nan, dtype="f8")
    for j in range(K):
        slope[W - 1 :, j] = np.convolve(logs[:, j], kern, mode="valid")
    slope_score = np.tanh(2.0 * slope / np.maximum(rstd_full, 1e-9))

    df = pd.DataFrame(c)
    ma7 = df.rolling(min(7, W), min_periods=min(7, W)).mean().to_numpy()
    maW = df.rolling(W, min_periods=W).mean().to_numpy()
    pstd = df.rolling(W, min_periods=W).std(ddof=0).to_numpy()
    ma_score = np.tanh((ma7 - maW) / np.maximum(pstd, 1e-9))

    adiff = np.abs(np.diff(c, axis=0))
    travel = pd.DataFrame(adiff).rolling(W - 1, min_periods=W - 1).sum().to_numpy()
    travel_full = np.vstack([np.full((1, K), np.nan), travel])
    net = np.full((M, K), np.nan, dtype="f8")
    net[W - 1 :] = c[W - 1 :] - c[: M - W + 1]
    eff = np.where(travel_full > 1e-12, net / np.maximum(travel_full, 1e-12), 0.0)
    out = np.clip(0.45 * slope_score + 0.35 * ma_score + 0.20 * eff, -1.0, 1.0)
    out[: W - 1] = np.nan
    return out


def calc_chop(H: np.ndarray, L: np.ndarray, C: np.ndarray, n: int = 14) -> np.ndarray:
    pc = np.vstack([C[:1], C[:-1]])
    tr = np.maximum(H - L, np.maximum(np.abs(H - pc), np.abs(L - pc)))
    tr_sum = pd.DataFrame(tr).rolling(n, min_periods=n).sum().to_numpy()
    hh = pd.DataFrame(H).rolling(n, min_periods=n).max().to_numpy()
    ll = pd.DataFrame(L).rolling(n, min_periods=n).min().to_numpy()
    return 100.0 * np.log10(np.maximum(tr_sum / np.maximum(hh - ll, 1e-12), 1.0)) / np.log10(n)


def parse_raw_klines(
    rows: Sequence[Sequence[Any]], interval_sec: int, now_sec: float
) -> Tuple[Dict[int, Tuple[float, float, float, float, float, float]], Optional[Dict[str, Any]]]:
    """Parse Binance Futures klines into {open_s: (O, H, L, C, qvol, tb_qvol)} for completed bars."""
    completed: Dict[int, Tuple[float, float, float, float, float, float]] = {}
    forming: Optional[Dict[str, Any]] = None
    for r in rows or ():
        try:
            open_s = int(int(r[0]) // 1000)
            o, h, l, c = float(r[1]), float(r[2]), float(r[3]), float(r[4])
            qv = float(r[7])
            tbqv = float(r[10])
        except (IndexError, TypeError, ValueError):
            continue
        if not (math.isfinite(o) and math.isfinite(h) and math.isfinite(l) and math.isfinite(c)):
            continue
        if l <= 0.0 or h < l or c <= 0.0 or o <= 0.0:
            continue
        if open_s % interval_sec != 0:
            continue
        tbqv = max(0.0, min(max(qv, 0.0), tbqv if math.isfinite(tbqv) else 0.0))
        qv = max(0.0, qv if math.isfinite(qv) else 0.0)
        if open_s + interval_sec <= now_sec:
            completed[open_s] = (o, h, l, c, qv, tbqv)
        elif open_s <= now_sec < open_s + interval_sec:
            if forming is None or open_s > forming["open_s"]:
                forming = {
                    "open_s": open_s,
                    "close_s": open_s + interval_sec,
                    "open": o,
                    "high": h,
                    "low": l,
                    "close": c,
                    "qvol": qv,
                    "tb_qvol": tbqv,
                    "forming": True,
                }
    return completed, forming


def extract_features_from_klines(
    k1h_by_sym: Dict[str, Sequence[Sequence[Any]]],
    k5m_by_sym: Dict[str, Sequence[Sequence[Any]]],
    funding_by_sym: Dict[str, Sequence[Dict[str, Any]]],
    now_sec: float,
) -> Dict[str, Any]:
    """Build exact 55-feature matrix and indicator panels across the 6-coin universe."""
    parsed_1h: Dict[str, Dict[int, Tuple[float, float, float, float, float, float]]] = {}
    parsed_5m: Dict[str, Dict[int, Tuple[float, float, float, float, float, float]]] = {}
    forming_1h: Dict[str, Optional[Dict[str, Any]]] = {}

    for sym in ALL_SYMBOLS:
        c1, f1 = parse_raw_klines(k1h_by_sym.get(sym, ()), 3600, now_sec)
        c5, _ = parse_raw_klines(k5m_by_sym.get(sym, ()), 300, now_sec)
        parsed_1h[sym] = c1
        parsed_5m[sym] = c5
        forming_1h[sym] = f1

    common_opens: Optional[set] = None
    for sym in ALL_SYMBOLS:
        ks = set(parsed_1h[sym].keys())
        common_opens = ks if common_opens is None else (common_opens & ks)
    opens = sorted(common_opens) if common_opens else []
    M = len(opens)
    if M < 32:
        raise ValueError(
            f"Insufficient aligned completed 1h candles across 6 coins ({M} < 32). "
            + ", ".join(f"{s}:{len(parsed_1h[s])}" for s in ALL_SYMBOLS)
        )

    close_s = np.array([op + 3600 for op in opens], dtype="i8")
    open_to_idx = {op: i for i, op in enumerate(opens)}

    O1 = np.empty((M, 6), dtype="f8")
    H1 = np.empty((M, 6), dtype="f8")
    L1 = np.empty((M, 6), dtype="f8")
    C1 = np.empty((M, 6), dtype="f8")
    QV1 = np.empty((M, 6), dtype="f8")
    BQV1 = np.empty((M, 6), dtype="f8")
    SQV1 = np.empty((M, 6), dtype="f8")

    # Sub-hourly arrays populated from 12 x 5m bars per hour
    O15 = np.empty((M, 6), dtype="f8")
    H15 = np.empty((M, 6), dtype="f8")
    L15 = np.empty((M, 6), dtype="f8")
    C15 = np.empty((M, 6), dtype="f8")
    C15_prev = np.empty((M, 6), dtype="f8")
    C5_prev = np.empty((M, 6), dtype="f8")
    QV15 = np.empty((M, 6), dtype="f8")
    max15_1h = np.empty((M, 6), dtype="f8")
    BQV15 = np.empty((M, 6), dtype="f8")
    SQV15 = np.empty((M, 6), dtype="f8")
    BQV5 = np.empty((M, 6), dtype="f8")
    SQV5 = np.empty((M, 6), dtype="f8")
    trav1_5m = np.empty((M, 6), dtype="f8")
    up15_cnt = np.empty((M, 6), dtype="f8")
    dn15_cnt = np.empty((M, 6), dtype="f8")
    has_5m = np.ones(M, dtype=bool)

    for j, sym in enumerate(ALL_SYMBOLS):
        c1 = parsed_1h[sym]
        c5 = parsed_5m[sym]
        prev_c5_last: Optional[float] = None
        for i, op in enumerate(opens):
            o, h, l, c, qv, tbqv = c1[op]
            O1[i, j] = o
            H1[i, j] = h
            L1[i, j] = l
            C1[i, j] = c
            QV1[i, j] = qv
            BQV1[i, j] = tbqv
            SQV1[i, j] = max(0.0, qv - tbqv)

            # Check if all 12 5m bars exist for [op, op + 3600)
            slots = [c5.get(op + k * 300) for k in range(12)]
            if all(s is not None for s in slots):
                # 4 x 15m blocks
                q15_list = []
                up_c = 0
                dn_c = 0
                for q in range(4):
                    b0, b1, b2 = slots[q * 3], slots[q * 3 + 1], slots[q * 3 + 2]
                    q15_list.append(b0[4] + b1[4] + b2[4])
                    if b2[3] > b0[0]:
                        up_c += 1
                    elif b2[3] < b0[0]:
                        dn_c += 1
                s9, s10, s11 = slots[9], slots[10], slots[11]
                O15[i, j] = s9[0]
                H15[i, j] = max(s9[1], s10[1], s11[1])
                L15[i, j] = min(s9[2], s10[2], s11[2])
                C15[i, j] = s11[3]
                C15_prev[i, j] = slots[8][3]
                C5_prev[i, j] = s10[3]
                QV15[i, j] = q15_list[3]
                max15_1h[i, j] = max(q15_list)
                BQV15[i, j] = s9[5] + s10[5] + s11[5]
                SQV15[i, j] = max(0.0, QV15[i, j] - BQV15[i, j])
                BQV5[i, j] = s11[5]
                SQV5[i, j] = max(0.0, s11[4] - s11[5])
                up15_cnt[i, j] = float(up_c)
                dn15_cnt[i, j] = float(dn_c)
                # 5m path travel inside this hour
                trv = 0.0
                pc = prev_c5_last if prev_c5_last is not None else slots[0][3]
                for s in slots:
                    trv += abs(s[3] - pc)
                    pc = s[3]
                trav1_5m[i, j] = trv
                prev_c5_last = s11[3]
            else:
                has_5m[i] = False
                # Fallback used ONLY for warmup bars outside 5m window (never traded/scored as exact)
                O15[i, j] = o
                H15[i, j] = h
                L15[i, j] = l
                C15[i, j] = c
                C15_prev[i, j] = C1[i - 1, j] if i > 0 else o
                C5_prev[i, j] = C1[i - 1, j] if i > 0 else o
                QV15[i, j] = qv * 0.25
                max15_1h[i, j] = qv * 0.25
                BQV15[i, j] = tbqv * 0.25
                SQV15[i, j] = SQV1[i, j] * 0.25
                BQV5[i, j] = tbqv / 12.0
                SQV5[i, j] = SQV1[i, j] / 12.0
                up15_cnt[i, j] = 2.0 if c >= o else 1.0
                dn15_cnt[i, j] = 1.0 if c >= o else 2.0
                trav1_5m[i, j] = abs(h - l)
                prev_c5_last = c

    # Require consecutive 24h of 5m coverage for exact eff24
    has_5m_full = np.zeros(M, dtype=bool)
    run_len = 0
    for i in range(M):
        run_len = run_len + 1 if has_5m[i] else 0
        has_5m_full[i] = run_len >= MIN_5M_HOURS_FOR_EFF24

    # Funding rate (bp) bucketed onto the 1h bar containing fundingTime
    F1_bp = np.zeros((M, 6), dtype="f8")
    for j, sym in enumerate(ALL_SYMBOLS):
        for row in funding_by_sym.get(sym, ()) or ():
            try:
                ft_ms = int(row["fundingTime"])
                fr = float(row["fundingRate"])
            except (KeyError, TypeError, ValueError):
                continue
            if not math.isfinite(fr):
                continue
            ft_s = ft_ms // 1000
            if ft_s > now_sec:
                continue
            # Snap to the completed 1h bar closing at or right after fundingTime
            op = (ft_s // 3600) * 3600
            # Binance stamps 00:00:00 / 08:00:00 / 16:00:00 — attribute to the hour ending there
            idx = open_to_idx.get(op - 3600)
            if idx is None:
                idx = open_to_idx.get(op)
            if idx is not None:
                F1_bp[idx, j] += fr * 1e4

    TQV1 = np.maximum(BQV1 + SQV1, 1e-6)
    PV1 = ((H1 + L1 + C1) / 3.0) * QV1

    # Exact 30d shock risks & room_1h
    r1_all = calc_risks_1h(H1, L1, C1)
    r1_l = r1_all[:, :, 0]
    r1_s = r1_all[:, :, 1]
    room_raw = r1_l - r1_s
    room_sgn = np.sign(np.round(room_raw, 10)).astype("i1")

    # Resample completed 1h bars onto UTC 4h grid for chop4
    b4_map: Dict[int, List[int]] = {}
    for i, op in enumerate(opens):
        k4 = (op // 14400) * 14400
        b4_map.setdefault(k4, []).append(i)
    k4_sorted = sorted(b4_map.keys())
    t4_close = np.array([k + 14400 for k in k4_sorted], dtype="i8")
    H4 = np.zeros((len(k4_sorted), 6), dtype="f8")
    L4 = np.zeros((len(k4_sorted), 6), dtype="f8")
    C4 = np.zeros((len(k4_sorted), 6), dtype="f8")
    for bi, k4 in enumerate(k4_sorted):
        idxs = b4_map[k4]
        H4[bi] = H1[idxs].max(axis=0)
        L4[bi] = L1[idxs].min(axis=0)
        C4[bi] = C1[idxs[-1]]
    chop4_r = calc_chop(H4, L4, C4, 14)
    ix4 = np.clip(t4_close.searchsorted(close_s, "right") - 1, 0, len(t4_close) - 1)
    chop4 = np.where((close_s >= t4_close[0])[:, None], chop4_r[ix4], 50.0)

    sc1_168 = hyperion_trend_score(C1, 168)

    # --- Basic returns & vol ---
    def lret(k: int) -> np.ndarray:
        a = np.zeros_like(C1)
        if M > k:
            a[k:] = C1[k:] / np.maximum(C1[:-k], 1e-12) - 1.0
        return a

    r1 = lret(1)
    r4 = lret(4)
    r12 = lret(12)
    r24 = lret(24)
    r15 = C1 / np.maximum(C15_prev, 1e-12) - 1.0
    r5 = C1 / np.maximum(C5_prev, 1e-12) - 1.0
    v1 = np.maximum(_roll_std(r1, 168), 0.001)
    v24 = np.maximum(v1 * math.sqrt(24.0), 0.005)
    v1_24 = np.maximum(_roll_std(r1, 24), 0.001)
    v_pre_ratio = np.vstack([np.ones((4, 6)), v1_24[:-4] / v1[:-4]]) if M > 4 else np.ones((M, 6))

    z5 = r5 / (v1 / math.sqrt(12.0))
    z15 = r15 / (v1 / 2.0)
    z1 = r1 / v1
    z4 = r4 / (v1 * 2.0)
    z12 = r12 / (v1 * math.sqrt(12.0))
    z24 = r24 / v24

    # 5-coin inverse-variance Kelly scaling
    va5 = np.maximum(0.15, v1[:, list(KEEP5_IDX)] * math.sqrt(8760.0)).mean(axis=1)

    # --- 1. Candle shape ---
    rng15 = np.maximum(H15 - L15, 1e-12)
    clv15 = (C15 - L15) / rng15 * 2.0 - 1.0
    body15 = (C15 - O15) / rng15
    rng1 = np.maximum(H1 - L1, 1e-12)
    clv1 = (C1 - L1) / rng1 * 2.0 - 1.0
    body1 = (C1 - O1) / rng1
    uwick1 = (H1 - np.maximum(O1, C1)) / rng1
    lwick1 = (np.minimum(O1, C1) - L1) / rng1
    H4r = _roll_max(H1, 4)
    L4r = _roll_min(L1, 4)
    O4r = np.vstack([O1[:3], O1[:-3]]) if M > 3 else O1.copy()
    rng4 = np.maximum(H4r - L4r, 1e-12)
    clv4 = (C1 - L4r) / rng4 * 2.0 - 1.0
    body4 = (C1 - O4r) / rng4
    uwick4 = (H4r - np.maximum(O4r, C1)) / rng4
    lwick4 = (np.minimum(O4r, C1) - L4r) / rng4
    rng4_z = (rng4 / C1) / (v1 * 2.0)
    rng_pre24 = _roll_mean(rng1 / C1, 24)
    rng_pre_rat = (
        np.vstack([np.ones((4, 6)), rng_pre24[:-4] / np.maximum(v1[:-4], 0.001)])
        if M > 4
        else np.ones((M, 6))
    )

    # --- 2. Order flow / CVD ---
    ofi5 = (BQV5 - SQV5) / np.maximum(BQV5 + SQV5, 1e-6)
    ofi15 = (BQV15 - SQV15) / np.maximum(BQV15 + SQV15, 1e-6)
    ofi1 = (BQV1 - SQV1) / TQV1
    ofi4 = (_roll_sum(BQV1, 4) - _roll_sum(SQV1, 4)) / np.maximum(_roll_sum(BQV1 + SQV1, 4), 1e-6)
    ofi24 = (_roll_sum(BQV1, 24) - _roll_sum(SQV1, 24)) / np.maximum(_roll_sum(BQV1 + SQV1, 24), 1e-6)
    ofi_acc = ofi1 - ofi4
    ofi_acc15 = ofi15 - ofi1

    # --- 3. Volume patterns ---
    qm1 = np.maximum(_roll_med(QV1, 168), 1e-6)
    qr15 = np.log1p(np.clip(QV15 / (qm1 / 4.0), 0.0, 50.0))
    qr1 = np.log1p(np.clip(QV1 / qm1, 0.0, 50.0))
    qv4 = _roll_sum(QV1, 4)
    qr4_raw = qv4 / (4.0 * qm1)
    qr4 = np.log1p(np.clip(qr4_raw, 0.0, 50.0))
    qr24_pre = (
        np.vstack(
            [np.zeros((4, 6)), np.log1p(np.clip(_roll_sum(QV1, 24)[:-4] / (24.0 * qm1[:-4]), 0.0, 50.0))]
        )
        if M > 4
        else np.zeros((M, 6))
    )
    vol_conc = _roll_max(max15_1h, 4) / np.maximum(qv4, 1e-6)
    vol_ramp = QV1 / np.maximum(qv4 / 4.0, 1e-6)

    # --- 4. Path & extension ---
    ema12 = _ema(C1, 12)
    ema48 = _ema(C1, 48)
    sma7d = _sma(C1, 168)
    sma16d = _sma(C1, 384)
    sma28d = _sma(C1, 672)
    ext48 = (C1 / np.maximum(ema48, 1e-12) - 1.0) / v24
    ext168 = (C1 / np.maximum(sma7d, 1e-12) - 1.0) / (v24 * math.sqrt(7.0))
    h7d = _roll_max(H1, 168)
    l7d = _roll_min(L1, 168)
    pos7d = (C1 - l7d) / np.maximum(h7d - l7d, 1e-12) * 2.0 - 1.0
    eff4 = (
        (C1 - (np.vstack([C1[:4], C1[:-4]]) if M > 4 else C1[:1]))
        / np.maximum(_roll_sum(trav1_5m, 4), 1e-12)
    )
    eff24 = (
        (C1 - (np.vstack([C1[:24], C1[:-24]]) if M > 24 else C1[:1]))
        / np.maximum(_roll_sum(trav1_5m, 24), 1e-12)
    )
    cs1h = np.clip(_consec_same(np.sign(r1)), -8, 8) / 8.0
    net15_4h = (_roll_sum(up15_cnt, 4) - _roll_sum(dn15_cnt, 4)) / 16.0
    vwap4 = _roll_sum(PV1, 4) / np.maximum(qv4, 1e-6)
    vwap24 = _roll_sum(PV1, 24) / np.maximum(_roll_sum(QV1, 24), 1e-6)
    d_vwap4 = (C1 / np.maximum(vwap4, 1e-12) - 1.0) / v1
    d_vwap24 = (C1 / np.maximum(vwap24, 1e-12) - 1.0) / v24
    r24_pre = (np.vstack([np.zeros((4, 6)), r24[:-4]]) if M > 4 else np.zeros((M, 6))) / v24

    # --- 5. Funding rate ---
    f_last = pd.DataFrame(np.where(F1_bp != 0.0, F1_bp, np.nan)).ffill().fillna(0.0).to_numpy()
    f_3d = _roll_sum(F1_bp, 72)

    # --- 6. Cross-coin & regime ---
    btc_z4 = np.repeat(z4[:, 0:1], 6, axis=1)
    btc_ofi4 = np.repeat(ofi4[:, 0:1], 6, axis=1)
    med_r4 = np.median(r4, axis=1, keepdims=True)
    med_r24 = np.median(r24, axis=1, keepdims=True)
    rs4 = (r4 - med_r4) / (v1 * 2.0)
    rs24 = (r24 - med_r24) / v24
    burst_sgn = np.where((np.abs(z4) > 1.5) & (qr4_raw > 1.5), np.sign(r4), 0.0)
    n_burst_up = (burst_sgn > 0).sum(axis=1, keepdims=True)
    n_burst_dn = (burst_sgn < 0).sum(axis=1, keepdims=True)
    n_burst_net = (n_burst_up - n_burst_dn) / 6.0 * np.ones((1, 6))

    mas = [ema12, ema48, sma7d, sma16d, sma28d]
    rscore = np.zeros_like(C1)
    for im in range(5):
        for jm in range(im + 1, 5):
            rscore += np.where(mas[im] > mas[jm], 1.0, np.where(mas[im] < mas[jm], -1.0, 0.0))
    rscore /= 10.0

    ts_utc_m = close_s // 60
    hod = (ts_utc_m // 60) % 24
    dow = (ts_utc_m // 1440 + 3) % 7  # 1970-01-01 was Thursday (3)
    sin_h = np.repeat(np.sin(2.0 * np.pi * hod / 24.0)[:, None], 6, axis=1)
    cos_h = np.repeat(np.cos(2.0 * np.pi * hod / 24.0)[:, None], 6, axis=1)
    is_wknd = np.repeat((dow >= 5).astype("f8")[:, None], 6, axis=1)

    dir_feats = [
        ("z5", z5), ("z15", z15), ("z1", z1), ("z4", z4), ("z12", z12), ("z24", z24),
        ("r24_pre", r24_pre), ("clv15", clv15), ("body15", body15), ("clv1", clv1), ("body1", body1),
        ("clv4", clv4), ("body4", body4), ("wick_asym1", lwick1 - uwick1), ("wick_asym4", lwick4 - uwick4),
        ("ofi5", ofi5), ("ofi15", ofi15), ("ofi1", ofi1), ("ofi4", ofi4), ("ofi24", ofi24),
        ("ofi_acc", ofi_acc), ("ofi_acc15", ofi_acc15),
        ("ext48", ext48), ("ext168", ext168), ("pos7d", pos7d),
        ("eff4", eff4), ("eff24", eff24), ("cs1h", cs1h), ("net15_4h", net15_4h),
        ("d_vwap4", d_vwap4), ("d_vwap24", d_vwap24),
        ("f_last", f_last), ("f_3d", f_3d),
        ("btc_z4", btc_z4), ("btc_ofi4", btc_ofi4), ("rs4", rs4), ("rs24", rs24),
        ("n_burst_net", n_burst_net), ("room_raw", room_raw), ("rscore", rscore),
        ("ht168", np.nan_to_num(sc1_168, nan=0.0)),
    ]
    undir_feats = [
        ("qr15", qr15), ("qr1", qr1), ("qr4", qr4), ("qr24_pre", qr24_pre),
        ("vol_conc", vol_conc), ("vol_ramp", vol_ramp),
        ("rng4_z", rng4_z), ("v_pre_rat", v_pre_ratio), ("rng_pre_rat", rng_pre_rat),
        ("chop4", np.nan_to_num(chop4, nan=50.0)),
        ("v1_ann", v1 * math.sqrt(8760.0)),
        ("sin_h", sin_h), ("cos_h", cos_h), ("is_wknd", is_wknd),
    ]
    assert len(dir_feats) == N_DIR_FEATURES
    fnames = [k for k, _ in dir_feats] + [k for k, _ in undir_feats]
    X_dir = np.stack([np.nan_to_num(a, nan=0.0, posinf=0.0, neginf=0.0) for _, a in dir_feats], axis=-1)
    X_und = np.stack([np.nan_to_num(a, nan=0.0, posinf=0.0, neginf=0.0) for _, a in undir_feats], axis=-1)

    return {
        "opens_s": np.array(opens, dtype="i8"),
        "close_s": close_s,
        "M": M,
        "O1": O1, "H1": H1, "L1": L1, "C1": C1, "QV1": QV1,
        "ema12": ema12, "ema48": ema48, "sma7d": sma7d,
        "z4": z4, "qr4_raw": qr4_raw, "r4": r4, "v1": v1, "va5": va5,
        "ofi4": ofi4, "btc_ofi4": btc_ofi4,
        "r1_l": r1_l, "r1_s": r1_s, "room_raw": room_raw, "room_sgn": room_sgn,
        "X_dir": X_dir, "X_und": X_und,
        "fnames": fnames,
        "has_5m": has_5m,
        "has_5m_full": has_5m_full,
        "forming_1h": forming_1h,
    }


def _cond(
    key: str,
    label: str,
    role: str,
    enabled: bool,
    status: str,
    measured: str,
    threshold: str,
    detail: str = "",
) -> Dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "role": role,
        "enabled": enabled,
        "status": status,
        "measured": measured,
        "threshold": threshold,
        "detail": detail,
    }


def evaluate_coin_bar(
    feat: Dict[str, Any],
    bundle: Dict[str, Any],
    cfg: Dict[str, Any],
    i: int,
    sym: str,
    *,
    open_position: Optional[Dict[str, Any]] = None,
    source: str = "LIVE",
) -> Dict[str, Any]:
    """Evaluate all entry, sizing, and exit conditions for one coin on completed 1h bar `i`.

    Entry predicates NEVER consult `open_position`.
    """
    j = SYMBOL_TO_IDX[sym]
    close_s = int(feat["close_s"][i])
    open_s = int(feat["opens_s"][i])
    price = float(feat["C1"][i, j])
    z4 = float(feat["z4"][i, j])
    qr4 = float(feat["qr4_raw"][i, j])
    r4 = float(feat["r4"][i, j])
    room_sgn = int(feat["room_sgn"][i, j])
    room_raw = float(feat["room_raw"][i, j])
    va5 = float(feat["va5"][i])
    ofi4 = float(feat["ofi4"][i, j])
    has_5m_full = bool(feat["has_5m_full"][i])
    has_warmup = i >= 168  # minimum 7d vol/median warmup for z4/qr4
    coin_enabled = sym in cfg["enabled_coins"]

    cand_dir = 1 if r4 > 0 else (-1 if r4 < 0 else 0)
    model_set = model_set_for_timestamp(bundle, close_s)

    # Always compute HistGB P(real) when cand_dir != 0 so the user can inspect it even when gates wait
    p_real: Optional[float] = None
    if cand_dir != 0 and has_warmup and has_5m_full:
        x_row = np.concatenate([feat["X_dir"][i, j] * float(cand_dir), feat["X_und"][i, j]])
        p_real = predict_proba_single(bundle["models"][model_set][sym], x_row)

    # 1. Entry conditions (position-independent!)
    conditions: List[Dict[str, Any]] = []
    if not has_warmup:
        z4_st = "UNAVAILABLE"
        qr4_st = "UNAVAILABLE"
        room_st = "UNAVAILABLE"
    else:
        z4_pass = abs(z4) > cfg["z4_min"]
        z4_st = ("PASS" if z4_pass else "WAITING") if cfg["use_z4_gate"] else "OFF"
        qr4_pass = qr4 > cfg["qr4_min"]
        qr4_st = ("PASS" if qr4_pass else "WAITING") if cfg["use_qr4_gate"] else "OFF"
        room_pass = cand_dir != 0 and cand_dir == room_sgn
        room_st = ("PASS" if room_pass else "WAITING") if cfg["use_room_gate"] else "OFF"

    conditions.append(_cond(
        "coin_enabled", f"{sym} enabled", "entry", coin_enabled,
        "PASS" if coin_enabled else "OFF",
        "ON" if coin_enabled else "OFF", "Enabled",
        "Toggle coin in 5-coin basket (XRP excluded).",
    ))
    conditions.append(_cond(
        "z4_gate", "4h Move Z-Score", "entry", cfg["use_z4_gate"], z4_st,
        f"{z4:+.2f}σ" if has_warmup else "—",
        f"|z4| > {cfg['z4_min']:.2f}σ",
        "Sudden 4h price burst relative to 7-day hourly volatility.",
    ))
    conditions.append(_cond(
        "qr4_gate", "4h Volume Ratio", "entry", cfg["use_qr4_gate"], qr4_st,
        f"{qr4:.2f}×" if has_warmup else "—",
        f"> {cfg['qr4_min']:.2f}×",
        "4h quote volume vs 4× 7-day median 1h volume.",
    ))
    conditions.append(_cond(
        "room_gate", "30d Shock Room Align", "entry", cfg["use_room_gate"], room_st,
        f"{'LONG' if room_sgn > 0 else ('SHORT' if room_sgn < 0 else 'FLAT')} ({room_raw:+.4f})" if has_warmup else "—",
        "Matches burst dir",
        "30-day 90th-percentile asymmetric upside vs downside shock bias.",
    ))

    dm = cfg["direction_mode"]
    if dm == "both":
        dir_ok = cand_dir != 0
        dir_st = "PASS" if dir_ok else "WAITING"
        dir_thr = "LONG or SHORT"
    elif dm == "long_only":
        dir_ok = cand_dir == 1
        dir_st = "PASS" if dir_ok else "WAITING"
        dir_thr = "LONG only"
    else:
        dir_ok = cand_dir == -1
        dir_st = "PASS" if dir_ok else "WAITING"
        dir_thr = "SHORT only"
    conditions.append(_cond(
        "direction_mode", "Direction Filter", "entry", dm != "both", dir_st if dm != "both" else "PASS",
        "LONG" if cand_dir > 0 else ("SHORT" if cand_dir < 0 else "FLAT"),
        dir_thr,
        "Allowed trade side.",
    ))

    if not cfg["use_ml_prob_gate"]:
        ml_gate_st = "OFF"
    elif p_real is None:
        ml_gate_st = "UNAVAILABLE"
    else:
        ml_gate_st = "PASS" if p_real >= cfg["ml_prob_min"] else "WAITING"
    conditions.append(_cond(
        "ml_prob_gate", "HistGB Min P(real)", "entry", cfg["use_ml_prob_gate"], ml_gate_st,
        f"{p_real * 100:.1f}%" if p_real is not None else "—",
        f"≥ {cfg['ml_prob_min'] * 100:.1f}%",
        "Optional hard probability cutoff (OFF in default sz_r48_gb_percoin_cv).",
    ))

    # 2. Sizing predicates
    if not cfg["use_ml_sizing"]:
        ml_mult = 1.0
        ml_sz_st = "OFF"
    elif p_real is None:
        ml_mult = 1.0
        ml_sz_st = "UNAVAILABLE"
    else:
        ml_mult = max(cfg["ml_mult_min"], min(cfg["ml_mult_max"], (p_real - cfg["ml_p_floor"]) / cfg["ml_p_span"]))
        ml_sz_st = "PASS"
    conditions.append(_cond(
        "ml_sizing", "HistGB Size Multiplier", "sizing", cfg["use_ml_sizing"], ml_sz_st,
        f"{ml_mult:.2f}× (P={p_real * 100:.1f}%)" if p_real is not None else "—",
        f"[{cfg['ml_mult_min']:.2f}×, {cfg['ml_mult_max']:.2f}×]",
        f"clip((P − {cfg['ml_p_floor']:.2f}) / {cfg['ml_p_span']:.2f}) using {model_set}.",
    ))

    if not has_warmup:
        kelly_mult = 1.0
        kel_st = "UNAVAILABLE"
    elif not cfg["use_kelly_vol"]:
        kelly_mult = 1.0
        kel_st = "OFF"
    else:
        kelly_mult = max(0.10, min(2.0, (cfg["kelly_target_vol"] / max(0.15, va5)) ** 2.0))
        kel_st = "PASS"
    conditions.append(_cond(
        "kelly_vol", "Kelly Vol Scaling", "sizing", cfg["use_kelly_vol"], kel_st,
        f"{kelly_mult:.2f}× (σ₅={va5 * 100:.1f}%)" if has_warmup else "—",
        f"({cfg['kelly_target_vol']:.2f} / σ₅)²",
        "5-coin inverse-variance sizing clipped to [0.10×, 2.00×].",
    ))

    # Exact 5m coverage requirement when ML is active
    need_ml = cfg["use_ml_sizing"] or cfg["use_ml_prob_gate"]
    if need_ml and not has_5m_full:
        conditions.append(_cond(
            "subhourly_5m", "5m Order-Flow History", "entry", True, "UNAVAILABLE",
            "< 24h", "≥ 24h exact 5m",
            "Required for exact 5m/15m microstructure features fed into HistGB.",
        ))

    # Determine position-independent entry signal
    entry_statuses = [c["status"] for c in conditions if c["role"] == "entry" and c["enabled"]]
    if not coin_enabled or not dir_ok or not has_warmup or (need_ml and not has_5m_full):
        signal_dir = 0
    elif all(st == "PASS" for st in entry_statuses):
        signal_dir = cand_dir
    else:
        signal_dir = 0

    # Target weight (fraction of equity, signed by signal_dir, capped at per_coin_cap)
    base_risk = float(feat["r1_l"][i, j] if cand_dir >= 0 else feat["r1_s"][i, j])
    raw_weight = base_risk * 2.5 * kelly_mult * ml_mult * cfg["risk_scale"]
    capped_weight = min(cfg["per_coin_cap"], max(0.0, raw_weight))
    target_weight = capped_weight * float(signal_dir) if signal_dir != 0 else 0.0

    # 3. Exit conditions (require open_position; N/A when flat)
    if open_position is None:
        conditions.append(_cond(
            "tp_exit", "Take-Profit Exit", "exit", cfg["use_take_profit"],
            "N/A" if cfg["use_take_profit"] else "OFF",
            "Flat", f"+{cfg['tp_pct']:.1f}%",
            "Checked on live price every ~30s while open.",
        ))
        conditions.append(_cond(
            "max_hold_exit", "Max-Hold Time Exit", "exit", cfg["use_max_hold"],
            "N/A" if cfg["use_max_hold"] else "OFF",
            "Flat", f"{cfg['max_hold_hours']}h",
            "Closes position once hold duration reaches limit.",
        ))
    else:
        ep = float(open_position.get("entry_price", 0.0))
        side_s = 1 if str(open_position.get("side", "")).upper() == "LONG" else -1
        mark = float(open_position.get("mark_price", price))
        pnl_pct = ((mark / ep - 1.0) * side_s * 100.0) if ep > 0 else 0.0
        if not cfg["use_take_profit"]:
            tp_st = "OFF"
        elif ep <= 0:
            tp_st = "UNAVAILABLE"
        else:
            tp_st = "PASS" if pnl_pct >= cfg["tp_pct"] else "WAITING"
        conditions.append(_cond(
            "tp_exit", "Take-Profit Exit", "exit", cfg["use_take_profit"], tp_st,
            f"{pnl_pct:+.2f}%", f"+{cfg['tp_pct']:.1f}%",
            f"Entry {ep:.4g} · Mark {mark:.4g}.",
        ))
        et_ms = float(open_position.get("entry_time_ms", 0.0))
        age_h = max(0.0, (close_s * 1000.0 - et_ms) / 3600000.0) if et_ms > 0 else 0.0
        if not cfg["use_max_hold"]:
            mh_st = "OFF"
        elif et_ms <= 0:
            mh_st = "UNAVAILABLE"
        else:
            mh_st = "PASS" if age_h >= cfg["max_hold_hours"] else "WAITING"
        conditions.append(_cond(
            "max_hold_exit", "Max-Hold Time Exit", "exit", cfg["use_max_hold"], mh_st,
            f"{age_h:.1f}h", f"{cfg['max_hold_hours']}h",
            "Time since entry fill.",
        ))

    return {
        "symbol": sym,
        "coin": COINS_ALL[j],
        "source": source,
        "bar_open_s": open_s,
        "bar_close_s": close_s,
        "bar_close_kst": fmt_kst(close_s),
        "bar_close_utc": fmt_utc(close_s),
        "price": price,
        "z4": round(z4, 4) if has_warmup else None,
        "qr4": round(qr4, 4) if has_warmup else None,
        "r4_pct": round(r4 * 100.0, 4),
        "ofi4": round(ofi4, 4),
        "room_sgn": room_sgn if has_warmup else None,
        "room_raw": round(room_raw, 6) if has_warmup else None,
        "va5_pct": round(va5 * 100.0, 2) if has_warmup else None,
        "cand_dir": cand_dir,
        "signal_dir": signal_dir,
        "signal_label": "LONG" if signal_dir > 0 else ("SHORT" if signal_dir < 0 else "WAIT"),
        "p_real": round(p_real, 6) if p_real is not None else None,
        "ml_mult": round(ml_mult, 4),
        "kelly_mult": round(kelly_mult, 4),
        "base_risk": round(base_risk, 4),
        "raw_weight": round(raw_weight, 4),
        "target_weight": round(target_weight, 4),
        "model_set": model_set,
        "has_5m_full": has_5m_full,
        "has_warmup": has_warmup,
        "coin_enabled": coin_enabled,
        "conditions": conditions,
    }


def unavailable_coin_snapshot(sym: str, cfg: Dict[str, Any], reason: str, source: str = "LIVE") -> Dict[str, Any]:
    return {
        "symbol": sym,
        "coin": sym.replace("USDT", ""),
        "source": source,
        "bar_open_s": None,
        "bar_close_s": None,
        "bar_close_kst": None,
        "bar_close_utc": None,
        "price": None,
        "z4": None,
        "qr4": None,
        "r4_pct": None,
        "ofi4": None,
        "room_sgn": None,
        "room_raw": None,
        "va5_pct": None,
        "cand_dir": 0,
        "signal_dir": 0,
        "signal_label": "UNAVAILABLE",
        "p_real": None,
        "ml_mult": None,
        "kelly_mult": None,
        "base_risk": None,
        "raw_weight": None,
        "target_weight": 0.0,
        "model_set": None,
        "has_5m_full": False,
        "has_warmup": False,
        "coin_enabled": sym in cfg["enabled_coins"],
        "error": reason,
        "conditions": [
            _cond("z4_gate", "4h Move Z-Score", "entry", cfg["use_z4_gate"], "UNAVAILABLE", "—", f"|z4| > {cfg['z4_min']:.2f}σ", reason),
            _cond("qr4_gate", "4h Volume Ratio", "entry", cfg["use_qr4_gate"], "UNAVAILABLE", "—", f"> {cfg['qr4_min']:.2f}×", reason),
            _cond("room_gate", "30d Shock Room Align", "entry", cfg["use_room_gate"], "UNAVAILABLE", "—", "Matches burst dir", reason),
            _cond("ml_prob_gate", "HistGB Min P(real)", "entry", cfg["use_ml_prob_gate"], "OFF" if not cfg["use_ml_prob_gate"] else "UNAVAILABLE", "—", f"≥ {cfg['ml_prob_min'] * 100:.1f}%", reason),
            _cond("ml_sizing", "HistGB Size Multiplier", "sizing", cfg["use_ml_sizing"], "OFF" if not cfg["use_ml_sizing"] else "UNAVAILABLE", "—", f"[{cfg['ml_mult_min']:.2f}×, {cfg['ml_mult_max']:.2f}×]", reason),
            _cond("kelly_vol", "Kelly Vol Scaling", "sizing", cfg["use_kelly_vol"], "OFF" if not cfg["use_kelly_vol"] else "UNAVAILABLE", "—", f"({cfg['kelly_target_vol']:.2f} / σ₅)²", reason),
            _cond("tp_exit", "Take-Profit Exit", "exit", cfg["use_take_profit"], "OFF" if not cfg["use_take_profit"] else "UNAVAILABLE", "—", f"+{cfg['tp_pct']:.1f}%", reason),
            _cond("max_hold_exit", "Max-Hold Time Exit", "exit", cfg["use_max_hold"], "OFF" if not cfg["use_max_hold"] else "UNAVAILABLE", "—", f"{cfg['max_hold_hours']}h", reason),
        ],
    }


def run_paper_replay(
    feat: Dict[str, Any],
    bundle: Dict[str, Any],
    cfg: Dict[str, Any],
    *,
    days: int = 14,
    fee_bps: Optional[float] = None,
    initial_equity: float = 1000.0,
) -> Dict[str, Any]:
    """Run 5-coin causal paper replay with a STRICTLY position-independent `entry_signals` stream."""
    M = int(feat["M"])
    n_bars = max(24, min(M - 1, int(days) * 24))
    start_idx = max(168, M - n_bars)
    if start_idx >= M:
        start_idx = max(0, M - 1)
    fee_rate = (float(fee_bps) if fee_bps is not None else float(cfg["fee_bps"])) / 10000.0
    tp_frac = float(cfg["tp_pct"]) / 100.0
    max_hold = int(cfg["max_hold_hours"])

    # 1. Position-independent entry_signals stream across EVERY completed 1h candle
    entry_signals: List[Dict[str, Any]] = []
    # Also keep lookup {(i, sym): eval_dict} for the simulation step below
    sig_lookup: Dict[Tuple[int, str], Dict[str, Any]] = {}
    model_sets_used = set()
    latest_paper_eval: Dict[str, Dict[str, Any]] = {}

    for i in range(start_idx, M):
        for sym in TRADED_SYMBOLS:
            ev = evaluate_coin_bar(feat, bundle, cfg, i, sym, open_position=None, source="PAPER")
            if i == M - 1:
                latest_paper_eval[sym] = ev
            if ev["signal_dir"] != 0:
                model_sets_used.add(ev["model_set"])
                sig_lookup[(i, sym)] = ev
                entry_signals.append({
                    "symbol": sym,
                    "coin": ev["coin"],
                    "bar_index": i,
                    "time": ev["bar_open_s"],
                    "close_time": ev["bar_close_s"],
                    "time_kst": ev["bar_close_kst"],
                    "side": ev["signal_label"],
                    "direction": ev["signal_dir"],
                    "price": ev["price"],
                    "z4": ev["z4"],
                    "qr4": ev["qr4"],
                    "p_real": ev["p_real"],
                    "ml_mult": ev["ml_mult"],
                    "target_weight": ev["target_weight"],
                    "model_set": ev["model_set"],
                    "filled": False,  # annotated below when matched to a simulated fill
                })

    # 2. Separate position-aware portfolio simulation (never mutates/suppresses entry_signals!)
    sig_index_map = {(s["bar_index"], s["symbol"]): idx for idx, s in enumerate(entry_signals)}
    equity = float(initial_equity)
    peak_eq = equity
    max_dd_pct = 0.0
    # open_pos[sym] = {side_dir, entry_i, entry_time_s, entry_open_s, entry_price, notional, qty, weight, p_real, ml_mult, model_set}
    open_pos: Dict[str, Dict[str, Any]] = {}
    trades: List[Dict[str, Any]] = []
    equity_curve: List[Dict[str, Any]] = []
    gross_samples: List[float] = []
    peak_gross = 0.0
    fills_count = 0
    weights_by_sym: Dict[str, List[float]] = {sym: [] for sym in TRADED_SYMBOLS}

    for i in range(start_idx, M):
        op_s = int(feat["opens_s"][i])
        cl_s = int(feat["close_s"][i])

        # 2a. Check exits on currently open positions (TP intrabar high/low on completed bar, then max hold)
        to_close: List[Tuple[str, float, str]] = []
        for sym, pos in open_pos.items():
            j = SYMBOL_TO_IDX[sym]
            d = pos["direction"]
            ep = pos["entry_price"]
            hi = float(feat["H1"][i, j])
            lo = float(feat["L1"][i, j])
            cl = float(feat["C1"][i, j])
            held_h = i - pos["entry_i"]
            if held_h <= 0:
                continue
            hit_tp = False
            if cfg["use_take_profit"]:
                tp_px = ep * (1.0 + tp_frac) if d > 0 else ep * (1.0 - tp_frac)
                if (d > 0 and hi >= tp_px) or (d < 0 and lo <= tp_px):
                    to_close.append((sym, tp_px, "TP"))
                    hit_tp = True
            if not hit_tp and cfg["use_max_hold"] and held_h >= max_hold:
                to_close.append((sym, cl, "MAX_HOLD"))

        for sym, exit_px, reason in to_close:
            pos = open_pos.pop(sym)
            d = pos["direction"]
            ep = pos["entry_price"]
            gross_ret = (exit_px / ep - 1.0) * d
            notional = pos["notional"]
            # Entry fee was deducted at entry; deduct exit fee here on exit notional
            exit_notional = abs(pos["qty"] * exit_px)
            exit_fee = exit_notional * fee_rate
            gross_pnl = pos["qty"] * (exit_px - ep) * d
            net_pnl = gross_pnl - pos["entry_fee"] - exit_fee
            equity += gross_pnl - exit_fee
            trades.append({
                "symbol": sym,
                "coin": sym.replace("USDT", ""),
                "side": "LONG" if d > 0 else "SHORT",
                "direction": d,
                "entry_time": pos["entry_open_s"],
                "entry_close_time": pos["entry_close_s"],
                "entry_kst": fmt_kst(pos["entry_close_s"]),
                "exit_time": op_s,
                "exit_close_time": cl_s,
                "exit_kst": fmt_kst(cl_s),
                "entry_price": round(ep, 6),
                "exit_price": round(exit_px, 6),
                "notional_usd": round(notional, 2),
                "weight": round(pos["weight"], 4),
                "p_real": pos["p_real"],
                "ml_mult": pos["ml_mult"],
                "model_set": pos["model_set"],
                "hold_hours": i - pos["entry_i"],
                "exit_reason": reason,
                "gross_return_pct": round(gross_ret * 100.0, 4),
                "net_pnl_usd": round(net_pnl, 2),
                "fee_usd": round(pos["entry_fee"] + exit_fee, 4),
                "status": "CLOSED",
            })

        # 2b. Compute mark-to-market equity & current gross leverage before new entries
        mtm_equity = equity
        cur_gross_usd = 0.0
        for sym, pos in open_pos.items():
            j = SYMBOL_TO_IDX[sym]
            cl = float(feat["C1"][i, j])
            mtm_equity += pos["qty"] * (cl - pos["entry_price"]) * pos["direction"]
            cur_gross_usd += pos["qty"] * cl

        # 2c. Process new entry signals on completed bar `i` (fill at bar close; skip if already open in coin)
        if mtm_equity > 10.0:
            for sym in TRADED_SYMBOLS:
                ev = sig_lookup.get((i, sym))
                if ev is None or sym in open_pos:
                    continue
                tgt_abs_w = abs(float(ev["target_weight"]))
                if tgt_abs_w <= 1e-6:
                    continue
                cur_gross_lev = cur_gross_usd / mtm_equity
                avail_lev = max(0.0, cfg["max_gross_leverage"] - cur_gross_lev)
                eff_w = min(tgt_abs_w, cfg["per_coin_cap"], avail_lev)
                if eff_w < 0.02:
                    continue
                ep = float(ev["price"])
                notional = mtm_equity * eff_w
                qty = notional / ep
                entry_fee = notional * fee_rate
                equity -= entry_fee
                mtm_equity -= entry_fee
                cur_gross_usd += notional
                fills_count += 1
                open_pos[sym] = {
                    "direction": int(ev["signal_dir"]),
                    "entry_i": i,
                    "entry_open_s": op_s,
                    "entry_close_s": cl_s,
                    "entry_price": ep,
                    "notional": notional,
                    "qty": qty,
                    "weight": eff_w * int(ev["signal_dir"]),
                    "entry_fee": entry_fee,
                    "p_real": ev["p_real"],
                    "ml_mult": ev["ml_mult"],
                    "model_set": ev["model_set"],
                }
                sidx = sig_index_map.get((i, sym))
                if sidx is not None:
                    entry_signals[sidx]["filled"] = True

        # 2d. Record MTM equity & drawdown (including intrabar adverse mark for open positions)
        adv_equity = equity
        final_mtm = equity
        final_gross_usd = 0.0
        for sym, pos in open_pos.items():
            j = SYMBOL_TO_IDX[sym]
            d = pos["direction"]
            cl = float(feat["C1"][i, j])
            adv_px = float(feat["L1"][i, j]) if d > 0 else float(feat["H1"][i, j])
            final_mtm += pos["qty"] * (cl - pos["entry_price"]) * d
            adv_equity += pos["qty"] * (adv_px - pos["entry_price"]) * d
            final_gross_usd += pos["qty"] * cl
        if final_mtm > peak_eq:
            peak_eq = final_mtm
        dd_adv = (min(final_mtm, adv_equity) / peak_eq - 1.0) * 100.0 if peak_eq > 0 else 0.0
        if dd_adv < max_dd_pct:
            max_dd_pct = dd_adv
        gross_lev = final_gross_usd / max(1.0, final_mtm)
        gross_samples.append(gross_lev)
        if gross_lev > peak_gross:
            peak_gross = gross_lev
        for sym in TRADED_SYMBOLS:
            pos = open_pos.get(sym)
            if pos is not None and final_mtm > 0:
                cl_s_px = float(feat["C1"][i, SYMBOL_TO_IDX[sym]])
                weights_by_sym[sym].append(round((pos["qty"] * cl_s_px / final_mtm) * pos["direction"], 4))
            else:
                weights_by_sym[sym].append(0.0)
        equity_curve.append({
            "time": op_s,
            "close_time": cl_s,
            "equity": round(final_mtm, 2),
            "dd_pct": round((final_mtm / peak_eq - 1.0) * 100.0, 2) if peak_eq > 0 else 0.0,
            "gross": round(gross_lev, 3),
        })

    # Include still-open simulated positions (marked to latest close, labeled OPEN)
    last_cl_s = int(feat["close_s"][M - 1])
    last_op_s = int(feat["opens_s"][M - 1])
    open_sim_list: List[Dict[str, Any]] = []
    for sym, pos in open_pos.items():
        j = SYMBOL_TO_IDX[sym]
        cl = float(feat["C1"][M - 1, j])
        d = pos["direction"]
        ep = pos["entry_price"]
        upnl = pos["qty"] * (cl - ep) * d - pos["entry_fee"]
        open_sim_list.append({
            "symbol": sym,
            "coin": sym.replace("USDT", ""),
            "side": "LONG" if d > 0 else "SHORT",
            "direction": d,
            "entry_time": pos["entry_open_s"],
            "entry_close_time": pos["entry_close_s"],
            "entry_kst": fmt_kst(pos["entry_close_s"]),
            "exit_time": last_op_s,
            "exit_close_time": last_cl_s,
            "exit_kst": fmt_kst(last_cl_s),
            "entry_price": round(ep, 6),
            "exit_price": round(cl, 6),
            "notional_usd": round(pos["notional"], 2),
            "weight": round(pos["weight"], 4),
            "p_real": pos["p_real"],
            "ml_mult": pos["ml_mult"],
            "model_set": pos["model_set"],
            "hold_hours": (M - 1) - pos["entry_i"],
            "exit_reason": "OPEN",
            "gross_return_pct": round((cl / ep - 1.0) * d * 100.0, 4),
            "net_pnl_usd": round(upnl, 2),
            "fee_usd": round(pos["entry_fee"], 4),
            "status": "OPEN",
        })

    # Re-evaluate latest bar conditions with simulated open positions so PAPER exit badges match
    for sym in TRADED_SYMBOLS:
        pos = open_pos.get(sym)
        if pos is not None:
            latest_paper_eval[sym] = evaluate_coin_bar(
                feat, bundle, cfg, M - 1, sym,
                open_position={
                    "side": "LONG" if pos["direction"] > 0 else "SHORT",
                    "entry_price": pos["entry_price"],
                    "entry_time_ms": pos["entry_close_s"] * 1000,
                    "mark_price": float(feat["C1"][M - 1, SYMBOL_TO_IDX[sym]]),
                },
                source="PAPER",
            )

    wins = sum(1 for t in trades if t["net_pnl_usd"] > 0)
    end_eq = equity_curve[-1]["equity"] if equity_curve else initial_equity
    net_ret_pct = (end_eq / initial_equity - 1.0) * 100.0

    chart_bars = chart_series(feat, start_idx, M, TRADED_SYMBOLS)

    exact_5m_bars = int(feat["has_5m_full"][start_idx:M].sum())
    return {
        "strategy_id": STRATEGY_ID,
        "source": "PAPER",
        "config": cfg,
        "summary": {
            "days_requested": int(days),
            "bars_evaluated": M - start_idx,
            "bars_with_exact_5m": exact_5m_bars,
            "start_time_s": int(feat["opens_s"][start_idx]),
            "start_kst": fmt_kst(feat["opens_s"][start_idx]),
            "end_time_s": last_cl_s,
            "end_kst": fmt_kst(last_cl_s),
            "initial_equity": initial_equity,
            "ending_equity": round(end_eq, 2),
            "net_return_pct": round(net_ret_pct, 2),
            "max_drawdown_pct": round(max_dd_pct, 2),
            "entry_signals_count": len(entry_signals),
            "simulated_fills_count": fills_count,
            "closed_trades": len(trades),
            "open_trades": len(open_sim_list),
            "win_count": wins,
            "win_rate_pct": round(wins / len(trades) * 100.0, 1) if trades else None,
            "avg_gross_leverage": round(float(np.mean(gross_samples)), 3) if gross_samples else 0.0,
            "peak_gross_leverage": round(peak_gross, 3),
            "fee_bps": round(fee_rate * 10000.0, 2),
            "model_sets_used": sorted(m for m in model_sets_used if m),
            "live_only_note": "Replay models completed 1h candles, intrabar H/L TP (hypothetical), and 48h timeout. Live execution safeguards (margin buffer, exchange lot filters, order-book spread, reconciliation, duplicate-bar guard) are live-only.",
        },
        "entry_signals": entry_signals,
        "trades": trades,
        "open_trades": open_sim_list,
        "equity_curve": equity_curve,
        "weights_by_sym": weights_by_sym,
        "chart_bars": chart_bars,
        "forming_1h": {sym: feat["forming_1h"].get(sym) for sym in TRADED_SYMBOLS},
        "latest_paper_eval": latest_paper_eval,
    }


def chart_series(feat, start_idx, M, symbols):
    # Compact per-coin 1h chart series over [start_idx, M) with zero-warmup 5 MAs (chart-only; ML features untouched)
    c1_df = pd.DataFrame(feat["C1"])
    s16_zw = c1_df.rolling(384, min_periods=1).mean().to_numpy()
    s32_zw = c1_df.rolling(768, min_periods=1).mean().to_numpy()
    chart_bars: Dict[str, List[Dict[str, Any]]] = {}
    for sym in symbols:
        j = SYMBOL_TO_IDX[sym]
        rows = []
        for i in range(start_idx, M):
            e12 = float(feat["ema12"][i, j])
            e48 = float(feat["ema48"][i, j])
            s7 = float(feat["sma7d"][i, j])
            s16 = float(s16_zw[i, j])
            s32 = float(s32_zw[i, j])
            rows.append({
                "time": int(feat["opens_s"][i]),
                "open": float(feat["O1"][i, j]),
                "high": float(feat["H1"][i, j]),
                "low": float(feat["L1"][i, j]),
                "close": float(feat["C1"][i, j]),
                "ema12": round(e12, 6) if math.isfinite(e12) else None,
                "ema48": round(e48, 6) if math.isfinite(e48) else None,
                "sma7d": round(s7, 6) if math.isfinite(s7) else None,
                "sma16d": round(s16, 6) if math.isfinite(s16) else None,
                "sma32d": round(s32, 6) if math.isfinite(s32) else None,
            })
        chart_bars[sym] = rows
    return chart_bars
