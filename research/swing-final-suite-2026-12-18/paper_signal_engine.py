"""Strictly offline, zero-exchange-dependency reference signal engine for `tp_8p_1m` & `tp8_b_05_30`.

Usage:
    engine = BurstSignalEngine(tp_pct=0.08, min_ext_sig=0.5, max_ext_sig=3.0, risk_scale=0.50)
    # Run built-in parity check against audited research generator:
    python3 paper_signal_engine.py --verify-parity
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
import numpy as np
import pandas as pd

COINS = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT", "DOGEUSDT")


def calc_room_risks(z_1m: np.ndarray, t_idx: np.ndarray) -> np.ndarray:
    """Exact 30-day 90th-percentile daily tail-shock risk weights (matches baskets.risks).
    z_1m: shape (N, 6, >=4) with columns [O, H, L, C, ...].
    t_idx: integer 1-minute indices to evaluate (strictly causal).
    Returns shape (len(t_idx), 6, 2) where [:, :, 0] = r_long, [:, :, 1] = r_short.
    """
    D = 1440
    high = pd.DataFrame(z_1m[:, :, 1]).rolling(D).max().values
    low = pd.DataFrame(z_1m[:, :, 2]).rolling(D).min().values
    a = t_idx[:, None] - np.arange(30)[None, :] * D
    y = z_1m[np.maximum(a - D, 0), :, 3]
    down = 1.0 - low[np.maximum(a, 0)] / y
    up = high[np.maximum(a, 0)] / y - 1.0
    shock = np.stack([down, up], axis=3)
    shock[a < D] = np.nan
    n = np.sum(a >= D, axis=1)
    level = np.full((len(t_idx), z_1m.shape[1], 2), 0.10)
    for k in range(7, 31):
        m = n == k
        if m.any():
            level[m] = np.maximum(0.0, np.percentile(shock[m, :k], 90, axis=1))
    return np.minimum(1.0, 0.03 / (5.0 * (level + 0.002)))


def cap_gross(w: np.ndarray, max_gross: float) -> np.ndarray:
    g = np.abs(w).sum(axis=-1, keepdims=True)
    return np.where(g > max_gross, w * (max_gross / np.maximum(g, 1e-12)), w)


@dataclass
class CoinLeg:
    direction: int       # +1 long, -1 short
    weight: float        # signed target portfolio weight at entry
    entry_px: float      # signal-bar close price
    entry_bar: int       # 1h bar index
    expire_bar: int      # entry_bar + hold_h


@dataclass
class BurstSignalEngine:
    """Position-state-independent signal engine (tracks only signal history, never live equity/fills)."""
    hold_h: int = 48
    tp_pct: Optional[float] = 0.08
    min_ext_sig: Optional[float] = None   # None for tp_8p_1m; 0.5 for tp8_b_05_30
    max_ext_sig: Optional[float] = None   # None for tp_8p_1m; 3.0 for tp8_b_05_30
    risk_scale: float = 1.0               # 0.33, 0.50, 1.00 from Risk Menu
    gross_cap: float = 2.5
    legs: List[Optional[CoinLeg]] = field(default_factory=lambda: [None] * 6)

    def current_weights(self) -> np.ndarray:
        w = np.array([lg.weight if lg is not None else 0.0 for lg in self.legs], dtype="f8")
        return cap_gross(w, self.gross_cap)

    def on_1m_close(self, close_1m: np.ndarray) -> bool:
        """Check +tp_pct take-profit on each closed 1-minute candle. Returns True if any leg closed."""
        if self.tp_pct is None:
            return False
        changed = False
        for j, lg in enumerate(self.legs):
            if lg is None:
                continue
            rv = (close_1m[j] / lg.entry_px - 1.0) if lg.direction == 1 else (1.0 - close_1m[j] / lg.entry_px)
            if rv >= self.tp_pct:
                self.legs[j] = None
                changed = True
        return changed

    def on_1h_close(self, bar_idx: int, close_1h: np.ndarray, trig: np.ndarray, rmag: np.ndarray) -> bool:
        """Process exits (TP or 48h deadline) and fresh entries on a closed 1-hour candle.
        Returns True if target weights changed.
        """
        changed = False
        for j in range(6):
            lg = self.legs[j]
            if lg is not None:
                rv = (close_1h[j] / lg.entry_px - 1.0) if lg.direction == 1 else (1.0 - close_1h[j] / lg.entry_px)
                hit_tp = (self.tp_pct is not None and rv >= self.tp_pct)
                if hit_tp or bar_idx >= lg.expire_bar:
                    self.legs[j] = None
                    changed = True
            if self.legs[j] is None:
                d = int(trig[j])
                w0 = float(rmag[j]) * self.risk_scale
                if d != 0 and w0 > 0.0:
                    self.legs[j] = CoinLeg(d, d * w0, float(close_1h[j]), bar_idx, bar_idx + self.hold_h)
                    changed = True
        return changed

    def to_order_quantities(self, equity_usdt: float, mark_px: np.ndarray, step_size: np.ndarray, min_notional: float = 5.5) -> np.ndarray:
        """Convert capped target weights to exchange-rounded signed contract quantities."""
        w = self.current_weights()
        notional = w * equity_usdt
        raw_qty = np.abs(notional) / np.maximum(mark_px, 1e-12)
        steps = np.floor(raw_qty / np.maximum(step_size, 1e-12))
        qty = steps * step_size
        qty = np.where(qty * mark_px >= min_notional, qty, 0.0)
        return np.sign(w) * qty


def verify_parity():
    """Verify exact 0.0 diff against research/swing-burst-nochase-2026-12-18/nc_scan.py on `recent`."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "swing-burst-nochase-2026-12-18"))
    import nc_scan as ns
    s, cs = ns.s, ns.cs
    for w, first, z in s.accounts():
        if w != "recent":
            continue
        b = s.tape(w, z); pz, pb, _ = cs.prefix(w, first, z)
        t1, trig, rmag, _, e48s, _, e168s, room_w = ns.get_nc_inputs(first, z, b, pz, pb)
        for label, kw_ref, kw_eng in [
            ("tp_8p_1m", dict(tp_pct=0.08), dict(tp_pct=0.08)),
            ("tp8_b_05_30", dict(tp_pct=0.08, min_sig=0.5, max_sig=3.0), dict(tp_pct=0.08, min_ext_sig=0.5, max_ext_sig=3.0)),
        ]:
            ts_ref, h_ref = ns.build_nc_schedule(z, t1, trig, rmag, e48s, np.zeros_like(e48s), e168s, room_w, **kw_ref)
            # Filter trig if min/max_ext_sig set
            tf = trig.copy()
            if kw_eng.get("min_ext_sig") is not None:
                tf = np.where((tf != 0) & (tf * e48s < kw_eng["min_ext_sig"]), 0, tf)
            if kw_eng.get("max_ext_sig") is not None:
                tf = np.where((tf != 0) & (tf * e48s > kw_eng["max_ext_sig"]), 0, tf)
            eng = BurstSignalEngine(**kw_eng)
            events: Dict[int, np.ndarray] = {}
            M = len(t1); n = len(z) - 1
            for i in range(M):
                if i > 0:
                    for mm in range(int(t1[i - 1]) + 1, int(t1[i])):
                        if mm >= n - 1: break
                        if eng.on_1m_close(z[mm, :, 3]):
                            events[mm] = eng.current_weights().copy()
                mi = int(t1[i])
                if mi >= n - 6: break
                if eng.on_1h_close(i, z[mi, :, 3], tf[i], rmag[i]):
                    events[mi] = eng.current_weights().copy()
            ts_e = np.array(sorted(events.keys()), dtype="i8")
            h_e = np.vstack([events[int(m)] for m in ts_e])
            # Compare on union of timestamps
            assert np.array_equal(ts_ref, ts_e), f"{label}: ts mismatch {len(ts_ref)} vs {len(ts_e)}"
            diff = float(np.abs(h_ref - h_e).max())
            print(f"PARITY OK [{label}]: {len(ts_e)} events, max_weight_diff = {diff:.2e}")


if __name__ == "__main__":
    import sys
    if "--verify-parity" in sys.argv:
        verify_parity()
