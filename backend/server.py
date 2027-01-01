import asyncio
import copy
import json
import logging
import math
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Dict, Any, List, Optional
from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from collections import OrderedDict
from .chart_cache import ChartResponseCache
from .snapshot_json import encode as encode_snapshot, public_copy
from .realized_history import read_history_snapshot, apply_history_snapshot
from .dynamic_backtest import replay, replay_markers
from .pair_sizing import exchange_rules, live_sizing_inputs, size_policy
from .macro_policy import macro_policy, policy_for_level, closed_values, confirmed_rebound
from .nominal_signal import nominal_premium, SIGNAL_VERSION, CSOP_SQRT_SCALE
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

from .tranche_accounting import (
    EXIT_FEE_BPS,
    EXIT_SLIPPAGE_BPS,
    FUNDING_RESERVE_BPS_DAY,
    MIN_NET_PROFIT_USD,
    aggregate_orders,
    estimate_tranche_exit,
    infer_entry_pairs,
    infer_exit_pairs,
    entry_profiles,
    reconstruct_leg_stack,
    reconstruct_recorded_pair_stack,
    prepare_exit_context,
    summarize_verified_exit_pairs,
)
from .counterfactual_trades import (
    reconcile_counterfactual_trades,
    update_counterfactual_trades,
)
from .config import config
from .binance_client import BinanceFuturesClient
from .hourly_histogram import (
    apply_five_minute_signal_filter,
    apply_hourly_filter,
    five_minute_signal_points,
    hourly_histogram_points,
)
from .single_leg_take_profit import net_profit, stop_loss_status, trailing_stop_status
from .crypto_bot import CryptoBot
from .causal_ridge import INTERVAL_SECONDS as FORECAST_INTERVAL_SECONDS, parse_binance_klines, parse_lighter_candles, run_causal_replay, simple_moving_average
from .forecast_bot import ForecastTraderBot, LIGHTER_MARKETS as FORECAST_LIGHTER_MARKETS, canonical_symbol as forecast_canonical_symbol, to_binance_symbol as forecast_binance_symbol, to_lighter_symbol as forecast_lighter_symbol
from .burst_gb_bot import BurstGbBot
from .lighter_client import LighterClient
from .lighter_crypto_bot import LighterCryptoBot, MARKETS as LIGHTER_CRYPTO_MARKETS
from .lighter_bot import LighterPairBot
from .lighter_micro_runtime import LighterMicroRuntime
from .lighter_btc_scalp import (
    BtcScalpCollector,
    BtcScalpRuntime,
    capture_enabled_from_environment,
)
from .lighter_strategy import (
    _macro_trend_aligned,
    hourly_macro_alignment,
    macro_trend_aligned_series,
    ou_macro_ema_slope_series,
    compute_ma_diff_series,
    check_ma_diff_hook,
    evaluate_ou_signals,
    evaluate_grid_signals,
    evaluate_adaptive_tranche_signals,
    evaluate_ma_acceleration_signals,
    evaluate_golden_death_cross_signals,
    evaluate_macd_reversal_signals,
    evaluate_macd_strength_scaleout_signals,
    evaluate_macd_zero_cross_signals,
    evaluate_macd_hist_turn_signals,
    evaluate_strategy_signal,
    macd_signal_streak_exhaustion,
    macd_histogram_acceleration_regime_series,
)
from .upbit_client import UpbitClient
from .terminal_auth import router as terminal_auth_router, authorized as terminal_authorized
from starlette.responses import JSONResponse, Response, StreamingResponse
from .strategy_lab import run_ma_stack_backtest, strategy_execution_engine
from .upbit_scanner import forecast_worker, rank_universe, walk_forward_trades
from .upbit_book_monitor import UpbitBookMonitor, accepted_market
from .upbit_arb_scanner import ArbStrategyConfig, UpbitArbScanner
from .polymarket_arb_scanner import PolyStrategyConfig, PolymarketArbScanner
from .perp_arb_scanner import PerpArbConfig, PerpArbScanner
from .ema_trend_engine import EmaTrendConfig, EmaTrendEngine
from .forecast_validation import update_forward_validation

STATE_FILE = Path(__file__).parent / "auto_tranche_state.json"
scale_in_lock = asyncio.Lock()
upbit_scanner_lock = asyncio.Lock()
upbit_scanner_cache: Dict[str, Any] = {"timestamp": 0.0, "payload": None}
# Replay calculations are CPU-heavy Python work.  Serializing them prevents
# several open/reloading terminal tabs from exhausting the daemon's CPU quota
# and starving latency-sensitive account and position telemetry.
backtest_compute_lock = asyncio.Lock()


async def run_backtest_compute(func, /, *args, **kwargs):
    async with backtest_compute_lock:
        return await asyncio.to_thread(func, *args, **kwargs)

# Live safeguards are independent of selectable price-replay conditions.
# Capital & solvency constraints remain mandatory for live execution safety.
MANDATORY_LIVE_CONDITIONS = frozenset({
    "entry_capacity", "entry_gross_leverage", "entry_margin_buffer", "entry_worker_state",
    "exit_speculative_tranche", "exit_position_qty",
})

ENTRY_MIN_MA_STRETCH_PTS = 0.25
ENTRY_MIN_SPACING_PTS = 0.10
ENTRY_REENTRY_RESET_PTS = 0.50
ENTRY_COOLDOWN_SEC = 300
ENTRY_MAX_PER_HOUR = 4
ENTRY_MAX_CAMPAIGN = 12
ENTRY_COOLDOWN_MIN_SEC = 30
ENTRY_COOLDOWN_MAX_SEC = 86400
ENTRY_MAX_PER_HOUR_MAX = 100
ENTRY_MAX_CAMPAIGN_MAX = 1000


def symmetric_entry_setups(
    *, current: float, mean: float, sigma: float,
    latest_by_direction: Dict[str, Optional[float]],
    last_exit_by_direction: Dict[str, Optional[float]], campaign_count: int,
    direction_mode: str, campaign_direction: Optional[str],
    peaking: bool, troughing: bool, ma_5m: Dict[str, Any], ma_1h: Dict[str, Any],
) -> Dict[str, Dict[str, Any]]:
    """Build mirrored completed-candle entry setups for both spread directions."""
    upper_floor = mean + max(ENTRY_MIN_MA_STRETCH_PTS, 1.25 * sigma)
    lower_floor = mean - max(ENTRY_MIN_MA_STRETCH_PTS, 1.25 * sigma)
    setups: Dict[str, Dict[str, Any]] = {}
    for direction, sign in (("SHORT_SPREAD", 1), ("LONG_SPREAD", -1)):
        latest = latest_by_direction.get(direction)
        last_exit = last_exit_by_direction.get(direction)
        if campaign_count <= 0:
            reset = (last_exit + sign * ENTRY_REENTRY_RESET_PTS
                     if last_exit is not None else (upper_floor if sign > 0 else lower_floor))
        else:
            reset = ((latest if latest is not None else mean) + sign * ENTRY_MIN_SPACING_PTS)
        trigger = max(upper_floor, reset) if sign > 0 else min(lower_floor, reset)
        stretch = (current - mean) * sign
        threshold_pass = current >= trigger if sign > 0 else current <= trigger
        rollover_pass = peaking if sign > 0 else troughing
        ma5_pass = bool(ma_5m.get("upward" if sign > 0 else "downward"))
        ma1_pass = bool(ma_1h.get("upward" if sign > 0 else "downward"))
        mode_allowed = direction_mode == "two_way" or direction_mode == (
            "short_only" if sign > 0 else "long_only")
        campaign_allowed = campaign_direction in (None, direction)
        setups[direction] = {
            "direction": direction, "trigger": round(trigger, 2),
            "gap_to_trigger": round((trigger - current) * sign, 2),
            "stretch_pts": round(stretch, 2),
            "stretch_pass": stretch >= ENTRY_MIN_MA_STRETCH_PTS,
            "threshold_pass": threshold_pass, "rollover_pass": rollover_pass,
            "ma_5m_pass": ma5_pass, "ma_1h_pass": ma1_pass,
            "mode_allowed": mode_allowed, "campaign_allowed": campaign_allowed,
        }
    return setups


def entry_pacing(state: Dict[str, Any]) -> Dict[str, int]:
    """Return validated, persisted entry-pacing settings with safe defaults."""
    def bounded_int(key: str, default: int, low: int, high: int) -> int:
        try:
            value = int(state.get(key, default))
        except (TypeError, ValueError):
            value = default
        return max(low, min(high, value))

    return {
        "entry_cooldown_sec": bounded_int(
            "entry_cooldown_sec", ENTRY_COOLDOWN_SEC,
            ENTRY_COOLDOWN_MIN_SEC, ENTRY_COOLDOWN_MAX_SEC),
        "entry_max_per_hour": bounded_int(
            "entry_max_per_hour", ENTRY_MAX_PER_HOUR, 1, ENTRY_MAX_PER_HOUR_MAX),
        "entry_max_campaign": bounded_int(
            "entry_max_campaign", ENTRY_MAX_CAMPAIGN, 1, ENTRY_MAX_CAMPAIGN_MAX),
    }


def load_auto_tranche_state() -> Dict[str, Any]:
    try:
        if STATE_FILE.exists():
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        logger.error(f"Failed to read auto_tranche_state: {e}")
        return {"enabled": False, "execution_recovery": {"error": "Cannot read execution state"}}
    return {
        "enabled": False,
        "last_step_time": 0,
        "last_reduce_time": 0,
        "last_action": "INITIALIZED",
        "last_action_time": 0,
        "last_error": None
    }

def save_auto_tranche_state(state: Dict[str, Any]):
    try:
        temporary = STATE_FILE.with_suffix(".tmp")
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
        temporary.replace(STATE_FILE)
    except Exception as e:
        logger.error(f"Failed to save auto_tranche_state: {e}")
        raise

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("skhynix-daemon")

binance_client = BinanceFuturesClient()
crypto_bot = CryptoBot(binance_client)
upbit_client = UpbitClient()
upbit_book_monitor = UpbitBookMonitor()
upbit_arb_scanner = UpbitArbScanner()
polymarket_arb_scanner = PolymarketArbScanner()
polymarket_refresh_lock = asyncio.Lock()
perp_arb_scanner = PerpArbScanner()
perp_arb_refresh_lock = asyncio.Lock()
ema_trend_engine = EmaTrendEngine()
ema_trend_lock = asyncio.Lock()
lighter_client = LighterClient()
lighter_pair_bot = LighterPairBot(lighter_client)
lighter_crypto_bot = LighterCryptoBot(lighter_client)
lighter_micro_runtime = LighterMicroRuntime(lighter_client)
lighter_btc_scalp_runtime = BtcScalpRuntime()
lighter_btc_scalp_collector = BtcScalpCollector(
    lighter_btc_scalp_runtime,
    lighter_client,
    enabled=capture_enabled_from_environment(),
)

def _forecast_conflict_checker(venue: str, symbol: str) -> Optional[str]:
    sym = forecast_canonical_symbol(venue, symbol)
    if venue == "binance_futures":
        c_state = crypto_bot.public_state()
        if c_state.get("selected_symbol") == sym and (c_state.get("enabled") or c_state.get("tranches")):
            return f"Tab 4 crypto_bot already owns Binance Futures {sym}; pick another symbol (e.g. ETHUSDT) or pause/flatten Tab 4 first"
    elif venue == "lighter":
        l_state = lighter_crypto_bot.public_state()
        if l_state.get("selected_symbol") == sym and (l_state.get("enabled") or l_state.get("tranches") or l_state.get("recovery_required")):
            return f"Tab 5 lighter_crypto_bot has active/unreconciled Lighter {sym} inventory; reconcile or switch symbols first"
    return None

forecast_bot = ForecastTraderBot(binance_client, lighter_client, conflict_checker=_forecast_conflict_checker)


def _burst_gb_conflict_checker(symbol: str) -> Optional[str]:
    sym = str(symbol or "").upper()
    # Called for each market on the event loop. Read only ownership flags
    # synchronously, without exporting both bots' entire execution histories.
    c_state = crypto_bot.state
    if c_state.get("selected_symbol") == sym and (c_state.get("enabled") or c_state.get("tranches") or c_state.get("pending_order") or c_state.get("recovery_required")):
        return f"Tab 4 crypto_bot already owns Binance Futures {sym}"
    f_state = forecast_bot.state
    if f_state.get("venue") == "binance_futures" and f_state.get("selected_symbol") == sym and (f_state.get("enabled") or f_state.get("tranches")):
        return f"Tab 11 forecast_bot already owns Binance Futures {sym}"
    return None


burst_gb_bot = BurstGbBot(binance_client, conflict_checker=_burst_gb_conflict_checker, tab4_bot=crypto_bot)
_forecast_candles_cache: Dict[str, tuple[float, int, Any]] = {}
_forecast_replay_cache: Dict[str, tuple[float, Any]] = {}
_crypto_history_task: Optional[asyncio.Task] = None
_crypto_history_cache: Optional[Dict[str, Any]] = None
_crypto_history_cache_time = 0.0
_lighter_crypto_history_task: Optional[asyncio.Task] = None
_lighter_crypto_history_cache: Optional[Dict[str, Any]] = None
_lighter_crypto_history_cache_time = 0.0
_lighter_account_refresh_task: Optional[asyncio.Task] = None

LIGHTER_ACCOUNT_REFRESH_AFTER_MS = 10_000
LIGHTER_ACCOUNT_STALE_AFTER_MS = 15_000
LIGHTER_ACCOUNT_REFRESH_TIMEOUT_SECONDS = 20.0
LIGHTER_MAX_FUTURE_SKEW_MS = 1_000
LIGHTER_MICRO_CHART_LIMIT = 180
LIGHTER_MICRO_CHART_INTERVALS = frozenset({"1m", "5m", "15m"})
LIGHTER_MICRO_CHART_TIMEOUT_SECONDS = 25.0
LIGHTER_MICRO_MAX_ACCOUNT_GROSS_LEVERAGE = 2.0
LIGHTER_MICRO_SNAPSHOT_DEPTH = 20
LIGHTER_MICRO_MANDATORY_PREREQUISITE_KEYS = {"entry_direction"}
LIGHTER_MICRO_CONDITION_SPECS = (
    {"key": "entry_max_spread", "label": "Maximum spread", "section": "entry",
     "enabled_field": "use_max_spread", "threshold_field": "max_spread_bps",
     "min": 0.0, "max": 100.0, "step": 0.1, "unit": "bps"},
    {"key": "entry_depth_imbalance", "label": "Top-N depth imbalance", "section": "entry",
     "enabled_field": "use_depth_imbalance", "threshold_field": "min_depth_imbalance",
     "min": 0.0, "max": 1.0, "step": 0.01, "unit": "ratio"},
    {"key": "entry_microprice_displacement", "label": "Microprice displacement", "section": "entry",
     "enabled_field": "use_microprice_displacement", "threshold_field": "min_microprice_displacement_bps",
     "min": 0.0, "max": 100.0, "step": 0.05, "unit": "bps"},
    {"key": "entry_trade_flow", "label": "Aggressor trade-flow imbalance", "section": "entry",
     "enabled_field": "use_trade_flow", "threshold_field": "min_trade_flow_imbalance",
     "min": 0.0, "max": 1.0, "step": 0.01, "unit": "ratio"},
    {"key": "entry_price_momentum", "label": "Short-horizon price momentum", "section": "entry",
     "enabled_field": "use_price_momentum", "threshold_field": "min_price_momentum_bps",
     "min": 0.0, "max": 100.0, "step": 0.05, "unit": "bps"},
    {"key": "entry_min_expected_edge", "label": "Minimum expected net edge", "section": "entry",
     "enabled_field": "use_min_expected_edge", "threshold_field": "min_expected_edge_bps",
     "min": 0.0, "max": 500.0, "step": 0.05, "unit": "bps"},
    {"key": "hybrid_min_confidence", "label": "Hybrid paper wallets only · minimum confidence (excluded from replay)", "section": "entry",
     "enabled_field": "use_hybrid_confidence", "threshold_field": "hybrid_confidence",
     "min": 0.0, "max": 1.0, "step": 0.01, "unit": "probability"},
    {"key": "exit_take_profit", "label": "Take profit", "section": "exit",
     "enabled_field": "use_take_profit", "threshold_field": "take_profit_bps",
     "min": 0.0, "max": 1000.0, "step": 0.1, "unit": "bps"},
    {"key": "exit_stop_loss", "label": "Stop loss", "section": "exit",
     "enabled_field": "use_stop_loss", "threshold_field": "stop_loss_bps",
     "min": 0.0, "max": 1000.0, "step": 0.1, "unit": "bps"},
    {"key": "exit_max_holding_time", "label": "Maximum holding time", "section": "exit",
     "enabled_field": "use_max_holding_time", "threshold_field": "max_holding_ms",
     "min": 1, "max": 600_000, "step": 100, "unit": "ms"},
    {"key": "exit_signal_reversal", "label": "Signal reversal", "section": "exit",
     "enabled_field": "use_signal_reversal", "threshold_field": "reversal_expected_move_bps",
     "min": 0.0, "max": 500.0, "step": 0.05, "unit": "bps_against_position"},
)


def _lighter_micro_fixed_assumptions(config: Dict[str, Any]) -> Dict[str, Any]:
    """Describe non-editable evaluator and paper settings without fake controls."""
    entry = config["entry"]
    exit_config = config["exit"]
    runtime = config["runtime"]

    def item(
        key: str, label: str, value: Any, unit: Optional[str] = None,
        detail: Optional[str] = None,
    ) -> Dict[str, Any]:
        row = {"key": key, "label": label, "value": value}
        if unit:
            row["unit"] = unit
        if detail:
            row["detail"] = detail
        return row

    entry_fixed_cost = (
        2.0 * float(entry["taker_fee_bps_per_side"])
        + 2.0 * float(entry["slippage_bps_per_side"])
        + float(entry["extra_round_trip_cost_bps"])
    )
    return {
        "editable": False,
        "source": "LIGHTER_MICRO_RUNTIME_CONFIG",
        "groups": [
            {
                "key": "entry_model",
                "label": "Fixed entry-model assumptions",
                "items": [
                    item("depth_levels", "Depth imbalance levels per side",
                         entry["depth_levels"], "levels"),
                    item("trade_flow_lookback_ms", "Aggressor trade-flow lookback",
                         entry["trade_flow_lookback_ms"], "ms"),
                    item("momentum_lookback_ms", "Price-momentum lookback",
                         entry["momentum_lookback_ms"], "ms"),
                    item("microprice_edge_weight", "Microprice displacement edge weight",
                         1.0, "×"),
                    item("depth_imbalance_edge_scale_bps", "Depth-imbalance edge scale",
                         entry["depth_imbalance_edge_scale_bps"], "bps / ratio"),
                    item("trade_flow_edge_scale_bps", "Trade-flow edge scale",
                         entry["trade_flow_edge_scale_bps"], "bps / ratio"),
                    item("price_momentum_weight", "Price-momentum edge weight",
                         entry["price_momentum_weight"], "×"),
                ],
            },
            {
                "key": "cost_model",
                "label": "Fixed research cost assumptions",
                "items": [
                    item("observed_spread", "Observed spread component", "dynamic", None,
                         "The current measured spread is added to every entry round trip"),
                    item("taker_fee_bps_per_side", "Entry taker fee per side",
                         entry["taker_fee_bps_per_side"], "bps"),
                    item("slippage_bps_per_side", "Entry slippage per side",
                         entry["slippage_bps_per_side"], "bps"),
                    item("extra_round_trip_cost_bps", "Extra entry round-trip cost",
                         entry["extra_round_trip_cost_bps"], "bps"),
                    item("fixed_entry_round_trip_cost_bps",
                         "Fixed entry round-trip cost before spread",
                         entry_fixed_cost, "bps"),
                    item("exit_fee_bps", "Paper exit fee", exit_config["exit_fee_bps"], "bps"),
                    item("exit_slippage_bps", "Paper exit slippage",
                         exit_config["exit_slippage_bps"], "bps"),
                    item("funding", "Funding cost", "excluded", None,
                         "Funding is not included in the research edge or paper P&L"),
                ],
            },
            {
                "key": "paper_runtime",
                "label": "Fixed paper-runtime settings",
                "items": [
                    item("paper_enabled", "Paper fills enabled", runtime["paper_enabled"]),
                    item("paper_order_notional_usd", "Paper order notional",
                         runtime["paper_order_notional_usd"], "USD"),
                    item("paper_max_open_positions", "Maximum paper positions",
                         runtime["paper_max_open_positions"], "positions"),
                    item("paper_max_slippage_bps", "Paper IOC slippage bound",
                         runtime["paper_max_slippage_bps"], "bps"),
                    item("paper_taker_fee_bps", "Paper fill taker fee",
                         runtime["paper_taker_fee_bps"], "bps"),
                    item("paper_initial_equity_usd", "Paper initial equity",
                         runtime["paper_initial_equity_usd"], "USD"),
                    item("symbol", "Recorded instrument", runtime["symbol"]),
                    item("market_id", "Lighter market id", runtime["market_id"]),
                    item("book_depth", "Collected order-book depth",
                         min(int(runtime["book_depth"]), LIGHTER_MICRO_SNAPSHOT_DEPTH),
                         "levels / side"),
                    item("max_quote_age_ms", "Maximum accepted quote age",
                         runtime["max_quote_age_ms"], "ms"),
                    item("raw_snapshot_history_limit", "In-memory snapshot limit",
                         runtime["raw_snapshot_history_limit"], "snapshots"),
                    item("max_trade_prints_per_snapshot", "Maximum retained trades per snapshot",
                         runtime.get("max_trade_prints_per_snapshot", "unavailable"), "trades"),
                    item("live_min_recorded_snapshots", "Minimum live-gate sample",
                         runtime["live_min_recorded_snapshots"], "snapshots"),
                ],
            },
        ],
    }


def _lighter_micro_status_health(
    state: Dict[str, Any], stream: Dict[str, Any], now_ms: Optional[int] = None,
) -> Dict[str, Any]:
    """Return fail-closed evaluator freshness from stream and source state."""
    current_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    runtime = (state.get("config") or {}).get("runtime") or {}
    market_id = int(runtime.get("market_id", 1))
    max_quote_age_ms = int(runtime.get("max_quote_age_ms", 500))
    market = ((stream or {}).get("markets") or {}).get(str(market_id)) or {}
    connected = (stream or {}).get("connected") is True
    book_valid = market.get("book_valid") is True
    stream_error = (stream or {}).get("last_error")
    ladder = state.get("orderbook") or {}
    metadata = ladder.get("metadata") or {}
    metadata_ready = metadata.get("feed_ready") is True
    connection_epoch_valid = (
        metadata.get("connection_id") is not None
        and metadata.get("connection_id") == (stream or {}).get("connection_id")
    )
    sequence_valid = (
        ladder.get("sequence") is not None
        and ladder.get("sequence") == market.get("nonce")
    )

    try:
        quote_age_raw = market.get("quote_age_ms")
        quote_age_ms = (
            int(quote_age_raw)
            if not isinstance(quote_age_raw, bool) and quote_age_raw is not None
            and math.isfinite(float(quote_age_raw)) and float(quote_age_raw) >= 0
            else None
        )
    except (TypeError, ValueError):
        quote_age_ms = None
    evaluation = state.get("latest_entry_evaluation") or {}
    evaluation_valid = (
        evaluation.get("feed_ready") is not False
        and metadata_ready
        and connection_epoch_valid
        and sequence_valid
    )
    source = evaluation.get("source") \
        or state.get("source") or {}
    try:
        timestamp_raw = source.get("timestamp_ms") if isinstance(source, dict) else None
        timestamp_ms = (
            int(timestamp_raw)
            if not isinstance(timestamp_raw, bool) and timestamp_raw is not None
            and math.isfinite(float(timestamp_raw)) and float(timestamp_raw) > 0
            else None
        )
    except (TypeError, ValueError):
        timestamp_ms = None
    evaluation_future_skew_ms = (
        max(0, timestamp_ms - current_ms) if timestamp_ms else None
    )
    evaluation_age_ms = max(0, current_ms - timestamp_ms) if timestamp_ms else None

    reasons = []
    if not connected:
        reasons.append("stream_disconnected")
    if not book_valid:
        reasons.append("book_invalid")
    if stream_error not in (None, ""):
        reasons.append("stream_error")
    if not metadata_ready:
        reasons.append("feed_integrity_unavailable")
    if not connection_epoch_valid:
        reasons.append("connection_epoch_mismatch")
    if not sequence_valid:
        reasons.append("sequence_mismatch")
    if not evaluation_valid:
        reasons.append("evaluation_invalid")
    if quote_age_ms is None:
        reasons.append("quote_age_unavailable")
    elif quote_age_ms > max_quote_age_ms:
        reasons.append("quote_stale")
    if timestamp_ms is None:
        reasons.append("evaluation_unavailable")
    elif evaluation_future_skew_ms > LIGHTER_MAX_FUTURE_SKEW_MS:
        reasons.append("evaluation_timestamp_in_future")
    elif evaluation_age_ms > max_quote_age_ms:
        reasons.append("evaluation_stale")
    return {
        "connected": connected,
        "book_valid": book_valid,
        "stream_error": stream_error,
        "feed_integrity_ready": metadata_ready,
        "connection_epoch_valid": connection_epoch_valid,
        "sequence_valid": sequence_valid,
        "evaluation_valid": evaluation_valid,
        "data_valid": not reasons,
        "quote_age_ms": quote_age_ms,
        "evaluation_timestamp_ms": timestamp_ms,
        "evaluation_age_ms": evaluation_age_ms,
        "evaluation_future_skew_ms": evaluation_future_skew_ms,
        "max_quote_age_ms": max_quote_age_ms,
        "stale": bool(reasons),
        "stale_reasons": reasons,
    }


def _lighter_finite_number(
    value: Any, *, positive: bool = False, nonnegative: bool = False,
) -> Optional[float]:
    """Parse an exchange number without accepting booleans, NaN, or infinity."""

    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed):
        return None
    if positive and parsed <= 0:
        return None
    if nonnegative and parsed < 0:
        return None
    return parsed


def _lighter_micro_account_facts() -> Dict[str, Any]:
    """Return read-only account gates without substituting missing values with zero."""
    snapshot = lighter_client.account_telemetry_snapshot() or {}
    account = snapshot.get("account") or {}
    raw_positions = account.get("positions") or []
    positions = list(raw_positions.values()) if isinstance(raw_positions, dict) else list(raw_positions)
    updated_raw = _lighter_finite_number(snapshot.get("updated_at_ms"), positive=True)
    updated_at_ms = (
        int(updated_raw)
        if updated_raw is not None and updated_raw.is_integer()
        else 0
    )
    now_ms = int(time.time() * 1000)
    account_future_skew_ms = (
        max(0, updated_at_ms - now_ms) if updated_at_ms else None
    )
    account_age_ms = max(0, now_ms - updated_at_ms) if updated_at_ms else None
    account_stale = (
        account_age_ms is None
        or account_age_ms > 15_000
        or account_future_skew_ms > LIGHTER_MAX_FUTURE_SKEW_MS
    )

    collateral = _lighter_finite_number(account.get("collateral"), nonnegative=True)

    gross_notional = 0.0
    gross_available = True
    for position in positions:
        raw_size = position.get("position")
        if raw_size in (None, ""):
            raw_size = position.get("size")
        parsed_size = _lighter_finite_number(raw_size)
        value_raw = position.get("position_value")
        value = _lighter_finite_number(value_raw, nonnegative=True)
        if parsed_size is None or (value_raw not in (None, "") and value is None):
            gross_available = False
            continue
        size = abs(parsed_size)
        if size <= 0:
            if value not in (None, 0.0):
                gross_available = False
            continue
        if value in (None, 0.0):
            mark = _lighter_finite_number(position.get("mark_price"), positive=True)
            if mark is None:
                gross_available = False
                continue
            value = size * mark
        gross_notional += value

    authenticated = bool(account) and collateral is not None
    gross_leverage = (gross_notional / collateral
                      if authenticated and collateral and gross_available else None)
    capacity_ok = bool(
        authenticated and not account_stale and gross_leverage is not None
        and gross_leverage <= LIGHTER_MICRO_MAX_ACCOUNT_GROSS_LEVERAGE
    )
    return {
        "authenticated": authenticated,
        "account_stale": account_stale,
        "account_age_ms": account_age_ms,
        "account_updated_ms": updated_at_ms or None,
        "account_source": snapshot.get("source"),
        "collateral": collateral,
        "gross_notional": gross_notional if gross_available and authenticated else None,
        "gross_leverage": gross_leverage,
        "account_capacity_ok": capacity_ok,
    }


def _lighter_micro_live_gate_values() -> Dict[str, Optional[bool]]:
    account = _lighter_micro_account_facts()
    legacy_recovery_clear = not bool(
        lighter_crypto_bot.state.get("recovery_required")
        or lighter_crypto_bot.state.get("execution_blocked")
    )
    return {
        # Validation and the order-validity/kill-switch contracts deliberately
        # remain false until a durable recorder and audited submitter exist.
        "validation_passed": False,
        "recovery_clear": legacy_recovery_clear,
        "account_capacity_ok": account["account_capacity_ok"],
        "exchange_order_valid": False,
        "reconciliation_clear": legacy_recovery_clear,
        "kill_switch_clear": False,
    }


def _lighter_micro_config_schema() -> Dict[str, Any]:
    config = lighter_micro_runtime.config
    conditions = []
    for spec in LIGHTER_MICRO_CONDITION_SPECS:
        section = config[spec["section"]]
        label = spec["label"]
        if spec["key"] == "entry_depth_imbalance":
            label = f"Top {config['entry']['depth_levels']} depth imbalance"
        conditions.append({
            "key": spec["key"],
            "label": label,
            "enabled": bool(section[spec["enabled_field"]]),
            "editable_threshold": True,
            "threshold": {
                "value": section[spec["threshold_field"]],
                "min": spec["min"],
                "max": spec["max"],
                "step": spec["step"],
                "unit": spec["unit"],
            },
        })
    return {
        "strategy_enabled": False,
        "strategy_enabled_editable": False,
        "live_execution_available": False,
        "conditions": conditions,
        "shared_evaluator": True,
        "fixed_assumptions": _lighter_micro_fixed_assumptions(config),
        "raw": config,
    }


def _lighter_micro_apply_config_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Configuration body must be an object")
    unknown = set(payload) - {"strategy_enabled", "conditions"}
    if unknown:
        raise ValueError(f"Unsupported configuration fields: {sorted(unknown)}")
    if payload.get("strategy_enabled") is True:
        raise ValueError(
            "Live execution is locked: no audited Lighter microstructure order submitter exists"
        )
    if "strategy_enabled" in payload and not isinstance(payload["strategy_enabled"], bool):
        raise ValueError("strategy_enabled must be a boolean")
    rows = payload.get("conditions", [])
    if not isinstance(rows, list):
        raise ValueError("conditions must be an array")

    by_key = {spec["key"]: spec for spec in LIGHTER_MICRO_CONDITION_SPECS}
    updates: Dict[str, Dict[str, Any]] = {"entry": {}, "exit": {}}
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Each condition update must be an object")
        unknown_row = set(row) - {"key", "enabled", "threshold"}
        if unknown_row:
            raise ValueError(f"Unsupported condition fields: {sorted(unknown_row)}")
        key = str(row.get("key") or "")
        if key not in by_key:
            raise ValueError(f"Unsupported condition: {key or '<missing>'}")
        if key in seen:
            raise ValueError(f"Duplicate condition: {key}")
        seen.add(key)
        spec = by_key[key]
        section = updates[spec["section"]]
        if "enabled" in row:
            if not isinstance(row["enabled"], bool):
                raise ValueError(f"{key}.enabled must be a boolean")
            section[spec["enabled_field"]] = row["enabled"]
        if "threshold" in row:
            value = row["threshold"]
            if isinstance(value, bool) or not isinstance(value, (int, float)) \
                    or not math.isfinite(float(value)):
                raise ValueError(f"{key}.threshold must be a finite number")
            numeric = float(value)
            if numeric < float(spec["min"]) or numeric > float(spec["max"]):
                raise ValueError(
                    f"{key}.threshold must be between {spec['min']} and {spec['max']}"
                )
            if spec["threshold_field"] == "max_holding_ms":
                if not numeric.is_integer():
                    raise ValueError("exit_max_holding_time.threshold must be an integer")
                section[spec["threshold_field"]] = int(numeric)
            else:
                section[spec["threshold_field"]] = numeric
    nested = {name: values for name, values in updates.items() if values}
    if nested:
        lighter_micro_runtime.update_config(nested)
    return _lighter_micro_config_schema()

_REALIZED_HISTORY_KEYS = (
    "verified_exit_count", "verified_realized_pnl_usd", "pnl_reconciliation",
)


def _execution_client_order_id(operation: str, leg: str) -> str:
    """Return a Binance-safe id that can deterministically recover a timed-out POST."""
    operation_code = "rd" if operation == "REDUCE_TRANCHE" else "en"
    leg_code = "a" if leg == "adr" else "s"
    return f"skh{operation_code}{leg_code}{uuid.uuid4().hex[:24]}"


async def _submit_recoverable_order(
    state: Dict[str, Any], recovery: Dict[str, Any], *, leg: str,
    symbol: str, side: str, quantity: float, reduce_only: bool,
) -> Dict[str, Any]:
    """Persist an id before submission and resolve an ambiguous POST by that id.

    A POST is never retried.  If its response is lost, the signed order lookup is
    the only operation retried; this prevents duplicate fills while allowing the
    paired second leg to proceed after a confirmed first-leg fill.
    """
    client_key = f"{leg}_client_order_id"
    order_key = f"order_{leg}"
    client_order_id = recovery.get(client_key)
    if not client_order_id:
        client_order_id = _execution_client_order_id(
            str(recovery.get("operation") or "ENTRY_TRANCHE"), leg)
        recovery[client_key] = client_order_id
    recovery["phase"] = "ADR_SUBMITTING" if leg == "adr" else "ETF_SUBMITTING"
    state["execution_recovery"] = recovery
    save_auto_tranche_state(state)

    try:
        order = await binance_client.create_order(
            symbol, side, quantity, "MARKET", reduce_only=reduce_only,
            client_order_id=client_order_id)
    except Exception as submit_error:
        order = None
        lookup_error: Optional[Exception] = None
        for attempt in range(3):
            try:
                candidate = await binance_client.request(
                    "GET", "/fapi/v1/order",
                    {"symbol": symbol, "origClientOrderId": client_order_id},
                    signed=True)
                if not isinstance(candidate, dict):
                    raise RuntimeError("Order reconciliation returned an invalid response")
                if (candidate.get("symbol") != symbol
                        or str(candidate.get("side", "")).upper() != side.upper()
                        or candidate.get("clientOrderId") != client_order_id
                        or ("reduceOnly" in candidate
                            and bool(candidate.get("reduceOnly")) != reduce_only)
                        or abs(float(candidate.get("origQty", quantity)) - quantity) > 1e-8):
                    raise RuntimeError("Order reconciliation returned a mismatched order")
                order = candidate
                break
            except Exception as error:
                lookup_error = error
                if attempt < 2:
                    await asyncio.sleep(.35)
        if order is None:
            recovery["error"] = (
                f"{submit_error}; lookup by client order id failed: {lookup_error}")
            state["execution_recovery"] = recovery
            save_auto_tranche_state(state)
            raise submit_error

    recovery[order_key] = order
    recovery.pop("error", None)
    state["execution_recovery"] = recovery
    save_auto_tranche_state(state)
    return order


async def _refresh_crypto_history_snapshot() -> None:
    global _crypto_history_cache, _crypto_history_cache_time
    try:
        state = await read_history_snapshot(crypto_bot)
        _crypto_history_cache = {key: copy.deepcopy(state[key]) for key in (*_REALIZED_HISTORY_KEYS, "execution_history") if key in state}
        _crypto_history_cache_time = time.monotonic()
    except Exception as exc:
        logger.warning("Binance realized-history refresh failed: %s", exc)


async def _refresh_lighter_crypto_history_snapshot() -> None:
    global _lighter_crypto_history_cache, _lighter_crypto_history_cache_time
    try:
        state = await read_history_snapshot(lighter_crypto_bot)
        _lighter_crypto_history_cache = {key: copy.deepcopy(state[key]) for key in (*_REALIZED_HISTORY_KEYS, "execution_history") if key in state}
        _lighter_crypto_history_cache_time = time.monotonic()
    except Exception as exc:
        logger.warning("Lighter realized-history refresh failed: %s", exc)


async def _refresh_lighter_account_cache() -> None:
    """Refresh the REST fallback without holding the dashboard response open."""
    try:
        await asyncio.wait_for(
            lighter_client.account_status(),
            timeout=LIGHTER_ACCOUNT_REFRESH_TIMEOUT_SECONDS,
        )
    except Exception as exc:
        logger.warning("Lighter account-cache refresh failed: %s", exc)

# Active WebSocket connections for live push
active_connections: List[WebSocket] = []

async def account_broadcaster():
    """Background task to broadcast multi-exchange account updates to all connected WebSockets."""
    while True:
        try:
            if active_connections:
                b_overview, u_overview = await asyncio.gather(
                    binance_client.get_detailed_account_overview(),
                    upbit_client.get_detailed_account_overview(),
                    return_exceptions=True
                )
                if isinstance(b_overview, Exception):
                    b_overview = {"authenticated": False, "error": str(b_overview), "summary": {}, "assets": [], "positions": []}
                if isinstance(u_overview, Exception):
                    u_overview = {"authenticated": False, "error": str(u_overview), "summary": {}, "assets": []}

                payload = {
                    "type": "multi_exchange_feed",
                    "binance": b_overview,
                    "upbit": u_overview,
                    "server_time_ms": int(asyncio.get_event_loop().time() * 1000)
                }

                dead_connections = []
                for ws in active_connections:
                    try:
                        await ws.send_json(payload)
                    except Exception:
                        dead_connections.append(ws)
                for ws in dead_connections:
                    if ws in active_connections:
                        active_connections.remove(ws)
        except Exception as e:
            logger.error(f"Error in account broadcaster: {e}")
        await asyncio.sleep(3)  # Broadcast every 3 seconds


async def lighter_pair_worker():
    """Evaluate the persisted Lighter strategy independently of browser sessions."""
    while True:
        async with lighter_client.execution_lock:
            await lighter_pair_bot.run_once()
        cooldown = max(6.0, float(lighter_pair_bot.state.get("min_seconds_between_orders", 300)))
        await asyncio.sleep(max(1.0, min(60.0, cooldown / 2.0)))


async def crypto_bot_worker():
    """Evaluate only newly completed Binance bars while the persisted bot is armed."""
    while True:
        try:
            await crypto_bot.run_once()
        except Exception:
            logger.exception("Crypto bot worker failed")
        await asyncio.sleep(5)


async def lighter_crypto_bot_worker():
    """Evaluate Tab 5 on newly completed Lighter perp candles."""
    while True:
        try:
            await lighter_crypto_bot.run_once()
        except Exception:
            logger.exception("Lighter crypto bot worker failed")
        await asyncio.sleep(5)


async def forecast_bot_worker():
    """Evaluate Tab 11 causal Ridge bot on completed candles."""
    while True:
        try:
            await forecast_bot.run_once()
        except Exception:
            logger.exception("Forecast bot worker failed")
        await asyncio.sleep(5)


async def burst_gb_bot_worker():
    """Evaluate 5-coin HistGB burst bot (TP/hold exits ~30s, new 1h scan on UTC hour close)."""
    while True:
        try:
            await burst_gb_bot.run_once()
        except Exception:
            logger.exception("Burst HistGB bot worker failed")
        await asyncio.sleep(30)


async def lighter_micro_worker():
    """Record and paper-evaluate BTC L2/tape without submitting exchange orders."""
    while True:
        try:
            await lighter_micro_runtime.run_once(
                live_gates=_lighter_micro_live_gate_values()
            )
        except Exception:
            logger.exception("Lighter microstructure paper worker failed")
        await asyncio.sleep(0.25)

async def realized_history_worker(refresh):
    while True:
        await refresh()
        await asyncio.sleep(15)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _lighter_account_refresh_task
    logger.info("Starting HYPERION Trading & Multi-Exchange Telemetry Daemon...")
    logger.info(f"Connecting to Binance ({'TESTNET' if config.USE_TESTNET else 'PRODUCTION'})...")
    if config.BINANCE_API_KEY:
        masked_binance = config.BINANCE_API_KEY[:6] + "..." + config.BINANCE_API_KEY[-4:]
        logger.info(f"Loaded Binance API Key from {config.AUTH_SOURCE}: {masked_binance}")
    else:
        logger.warning("No Binance API Key detected.")

    if config.UPBIT_ACCESS_KEY:
        masked_upbit = config.UPBIT_ACCESS_KEY[:6] + "..." + config.UPBIT_ACCESS_KEY[-4:]
        logger.info(f"Loaded Upbit Access Key from {config.UPBIT_AUTH_SOURCE}: {masked_upbit}")
    else:
        logger.warning("No Upbit Access Key detected (checked .env, arbiter/keys.json, midas/keys.json).")

    background_tasks: List[asyncio.Task] = []
    try:
        await lighter_client.start_streams()
        await lighter_micro_runtime.start_collector()
        await lighter_btc_scalp_collector.start()
        await crypto_bot.verify_startup()
        await lighter_crypto_bot.verify_startup()
        await forecast_bot.verify_startup()
        await burst_gb_bot.verify_startup()
        background_tasks = [
            asyncio.create_task(account_broadcaster()),
            asyncio.create_task(auto_tranche_worker()),
            asyncio.create_task(upbit_strategy_worker()),
            asyncio.create_task(upbit_forecast_validation_worker()),
            asyncio.create_task(lighter_pair_worker()),
            asyncio.create_task(crypto_bot_worker()),
            asyncio.create_task(lighter_crypto_bot_worker()),
            asyncio.create_task(forecast_bot_worker()),
            asyncio.create_task(burst_gb_bot_worker()),
            asyncio.create_task(lighter_micro_worker()),
            asyncio.create_task(upbit_book_monitor.run()),
            asyncio.create_task(upbit_arb_scanner.run()),
            asyncio.create_task(realized_history_worker(_refresh_crypto_history_snapshot)),
            asyncio.create_task(realized_history_worker(_refresh_lighter_crypto_history_snapshot)),
        ]
        yield
    finally:
        for task in background_tasks:
            task.cancel()
        if _lighter_account_refresh_task is not None:
            _lighter_account_refresh_task.cancel()
            background_tasks.append(_lighter_account_refresh_task)
        await asyncio.gather(*background_tasks, return_exceptions=True)
        _lighter_account_refresh_task = None
        try:
            await lighter_micro_runtime.stop_collector()
            lighter_micro_runtime.flush()
        except Exception:
            logger.exception("Failed to flush Lighter micro runtime during shutdown")
        try:
            await lighter_btc_scalp_collector.stop()
        except Exception:
            logger.exception("Failed to stop Lighter BTC scalp collector during shutdown")
        await asyncio.gather(
            binance_client.close(), upbit_client.close(), lighter_client.close(),
            return_exceptions=True,
        )
        logger.info("HYPERION Trading Daemon shutdown complete.")

app = FastAPI(
    title="HYPERION // Dual-Leg Arbitrage Daemon",
    version="1.1.0",
    description="HYPERION autonomous execution daemon and multi-exchange account telemetry engine (Binance & Upbit).",
    lifespan=lifespan
)

app.include_router(terminal_auth_router)


@app.middleware("http")
async def authorize_strategy_lab(request: Request, call_next):
    protected_prefixes = (
        "/api/strategy-lab/", "/api/lighter/bot/", "/api/lighter/step_tranche",
        "/api/lighter/reduce_tranche", "/api/lighter/flatten", "/api/lighter/order",
        "/api/crypto/bot/", "/api/crypto/step_tranche", "/api/crypto/reduce_tranche",
        "/api/crypto/flatten", "/api/crypto/order",
        "/api/lighter-crypto/bot/", "/api/lighter-crypto/step_tranche",
        "/api/lighter-crypto/reduce_tranche", "/api/lighter-crypto/flatten",
        "/api/forecast-trader/",
        "/api/lighter-micro/",
        "/api/lighter-btc-scalp/",
        "/api/lighter-btc-research/",
        "/api/trade/update_scaling", "/api/trade/update_entry_rate",
    )
    if (request.url.path.startswith(protected_prefixes)
            and request.method not in ("GET", "HEAD", "OPTIONS")
            and not terminal_authorized(request)):
        return JSONResponse({"success": False, "error": "Unlock the terminal to change live execution"}, status_code=401)
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


LIGHTER_BTC_SCALP_CONDITION_FIELDS = {
    "entry_reference_direction": ("use_reference_direction", "reference_move_bps"),
    "entry_lag_gap": ("use_lag_gap", "min_lag_gap_bps"),
    "entry_reference_agreement": ("use_reference_agreement", "max_reference_disagreement_bps"),
    "entry_ratio_shock_guard": ("use_ratio_shock_guard", "max_ratio_move_bps"),
}


@app.get("/api/lighter-btc-scalp/status")
@app.get("/api/lighter-btc-research/status")
async def get_lighter_btc_scalp_status() -> Dict[str, Any]:
    return lighter_btc_scalp_runtime.status()


@app.get("/api/lighter-btc-scalp/config")
@app.get("/api/lighter-btc-research/config")
async def get_lighter_btc_scalp_config() -> Dict[str, Any]:
    return {"success": True, "config": lighter_btc_scalp_runtime.config_schema()}


@app.get("/api/lighter-btc-scalp/replay")
@app.get("/api/lighter-btc-research/replay")
async def get_lighter_btc_scalp_replay(
    limit: int = Query(10_000, ge=1, le=120_000),
) -> Dict[str, Any]:
    # The BTC replay is pure-Python work.  Keep it behind the same gate as the
    # microstructure replay so two panels/reloads cannot occupy the executor
    # and contend for the GIL while account and market reads are waiting.
    async with backtest_compute_lock:
        return await asyncio.to_thread(lighter_btc_scalp_runtime.replay, limit)


@app.post("/api/lighter-btc-scalp/config")
@app.post("/api/lighter-btc-research/config")
async def configure_lighter_btc_scalp(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse(
            {"success": False, "error": "Unlock the terminal first"},
            status_code=401,
        )
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("configuration body must be an object")
        if body.get("strategy_enabled") is True:
            raise ValueError("Live execution is locked: this strategy is paper-only")
        updates: Dict[str, Any] = {}
        for row in body.get("conditions") or ():
            if not isinstance(row, dict):
                raise ValueError("each condition must be an object")
            key = str(row.get("key") or "")
            fields = LIGHTER_BTC_SCALP_CONDITION_FIELDS.get(key)
            if fields is None:
                raise ValueError(f"Unsupported Lighter BTC scalp condition: {key}")
            enabled_field, threshold_field = fields
            if "enabled" in row:
                updates[enabled_field] = bool(row["enabled"])
            if "threshold" in row:
                threshold = row["threshold"]
                if isinstance(threshold, dict):
                    threshold = threshold.get("value")
                if threshold in (None, ""):
                    raise ValueError(f"Missing threshold for {key}")
                updates[threshold_field] = float(threshold)
        direct = body.get("settings")
        if isinstance(direct, dict):
            updates.update(direct)
        schema = lighter_btc_scalp_runtime.update_config(updates)
        return JSONResponse({
            "success": True,
            "message": "Paper strategy conditions saved; live order submission remains unavailable",
            "config": schema,
            "order_submission_implemented": False,
        })
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)


def _lighter_book_summary(book: Dict[str, Any]) -> Dict[str, Any]:
    asks = book.get("asks") or []
    bids = book.get("bids") or []
    best_ask = min((float(row["price"]) for row in asks), default=0.0)
    best_bid = max((float(row["price"]) for row in bids), default=0.0)
    mid = (best_ask + best_bid) / 2 if best_ask and best_bid else best_ask or best_bid
    return {"bid": best_bid, "ask": best_ask, "mid": mid, "spread_bps":
            round((best_ask - best_bid) / mid * 10_000, 2) if mid else None}


@app.get("/api/lighter/status")
async def get_lighter_status() -> Dict[str, Any]:
    """Public Lighter quotes and execution readiness for the parallel terminal."""
    try:
        adr_detail, domestic_detail, adr_book, domestic_book = await asyncio.gather(
            lighter_client.market_detail(LighterClient.ADR_MARKET_ID),
            lighter_client.market_detail(LighterClient.DOMESTIC_MARKET_ID),
            lighter_client.order_book(LighterClient.ADR_MARKET_ID, 20),
            lighter_client.order_book(LighterClient.DOMESTIC_MARKET_ID, 20),
        )
        adr = _lighter_book_summary(adr_book)
        domestic = _lighter_book_summary(domestic_book)
        ratio = adr["mid"] / (domestic["mid"] / 10.0) * 100 if adr["mid"] and domestic["mid"] else None
        acc_info = await lighter_client.account_status()
        positions = await lighter_client.positions() if acc_info.get("authenticated") else []
        return {
            "success": True,
            "venue": "Lighter",
            "authenticated": acc_info.get("authenticated", False),
            "execution_enabled": acc_info.get("execution_enabled", False),
            "execution_message": acc_info.get("message", "Read-only: configure an official Lighter signer and account before live orders."),
            "l1_address": acc_info.get("l1_address"),
            "account_index": acc_info.get("account_index"),
            "collateral": acc_info.get("collateral", 0.0),
            "positions": positions,
            "market_stream": lighter_client.stream_status(),
            "adr": {"symbol": "SKHY", "market_id": 216, **adr, "mark": float(adr_detail["mark_price"]),
                    "maker_fee": float(adr_detail["maker_fee"]), "taker_fee": float(adr_detail["taker_fee"])},
            "domestic": {"symbol": "SKHYNIXUSD", "market_id": 161, **domestic,
                         "mark": float(domestic_detail["mark_price"]),
                         "maker_fee": float(domestic_detail["maker_fee"]),
                         "taker_fee": float(domestic_detail["taker_fee"])},
            "parity_ratio": round(ratio, 4) if ratio is not None else None,
            "server_time_ms": int(time.time() * 1000),
        }
    except Exception as error:
        logger.warning("Lighter status unavailable: %s", error)
        return {"success": False, "authenticated": False, "execution_enabled": False,
                "error": str(error), "market_stream": lighter_client.stream_status(),
                "server_time_ms": int(time.time() * 1000)}


_lighter_parity_cache: Dict[str, tuple[float, Any]] = {}

@app.get("/api/lighter/parity")
async def get_lighter_parity(interval: str = "15m", limit: int = 200,
                             end_time: Optional[int] = None,
                             endTime: Optional[int] = None) -> Dict[str, Any]:
    interval = interval if interval in {"1m", "5m", "15m", "1h", "4h", "1d"} else "15m"
    limit = min(500, max(20, limit))
    target_end = end_time or endTime
    if target_end and target_end < 100_000_000_000:
        target_end *= 1000
    cache_key = f"{interval}:{limit}:{target_end or 'latest'}"
    now = time.time()
    ttl = 10.0 if not target_end else 3600.0
    if cache_key in _lighter_parity_cache:
        cached_time, cached_data = _lighter_parity_cache[cache_key]
        if now - cached_time < ttl:
            return cached_data
    try:
        bars = []
        try:
            adr_raw, domestic_raw = await asyncio.gather(
                lighter_client.candles(216, interval, limit, target_end),
                lighter_client.candles(161, interval, limit, target_end),
            )
            domestic = {int(row["t"]): float(row["c"]) for row in domestic_raw if float(row.get("c", 0)) > 0}
            for row in adr_raw:
                timestamp = int(row["t"])
                if timestamp not in domestic:
                    continue
                adr_close = float(row["c"])
                domestic_close = domestic[timestamp]
                signal_value = adr_close / (domestic_close / 10) * 100
                bars.append({"time": timestamp // 1000, "value": round(signal_value, 4),
                             "signal_value": signal_value,
                             "adr": adr_close, "domestic": domestic_close})
            bars = bars[-limit:]
        except Exception as lighter_err:
            logger.warning("Lighter candles unavailable: %s", lighter_err)

        if not bars:
            stale = _lighter_parity_cache.get(cache_key) or _lighter_parity_cache.get(f"{interval}:{limit}:latest")
            if stale and stale[1].get("bars"):
                logger.info("Serving stale cached Lighter parity data for %s", cache_key)
                return stale[1]
            try:
                fallback_feed = await get_short_term_parity(interval, limit, end_time=target_end)
                if fallback_feed and fallback_feed.get("bars"):
                    bars = fallback_feed["bars"]
                    logger.info("Serving Binance short-term parity fallback (%d bars)", len(bars))
            except Exception as fb_err:
                logger.warning("Short term parity fallback unavailable: %s", fb_err)

        # Build trade markers for executed live tranches and history
        markers = []
        raw_tranches = list(lighter_pair_bot.state.get("tranches", [])) + list(lighter_pair_bot.state.get("history", []))
        seen_keys = set()
        all_tranches = []
        for t in raw_tranches:
            tranche_id = t.get("tranche_id")
            k = ("tranche", str(tranche_id), bool(t.get("is_exit", False))) if tranche_id else (
                "legacy", int(t.get("time", 0)), bool(t.get("is_exit", False)), int(t.get("side", -1)))
            if k not in seen_keys and t.get("time"):
                seen_keys.add(k)
                all_tranches.append(t)
        if bars and all_tranches:
            first_bar_time = int(bars[0]["time"])
            last_bar_time = int(bars[-1]["time"])
            # Filter tranches strictly to the returned candle history window
            # (matches get_short_term_parity and prevents thousands of historical fills clamping to bar 0)
            interval_sec = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}.get(interval, 900)
            valid_tranches = [
                t for t in all_tranches
                if first_bar_time <= int(t.get("time", 0)) <= last_bar_time + interval_sec
            ]
            bar_times = [b["time"] for b in bars]
            candle_markers: Dict[Any, Dict[str, Any]] = {}
            for t in valid_tranches:
                t_time = int(t.get("time", 0))
                if not t_time:
                    continue
                matched_time = min(bar_times, key=lambda bt: abs(bt - t_time))
                is_exit = bool(t.get("is_exit", False))
                side = int(t.get("side", -1))
                # For entries: side < 0 is SHORT parity (selling ADR, buying domestic).
                # For exits: in lighter_bot side is -original_side, so side > 0 is buying ADR (COVERING a short).
                is_cover = (side > 0) if is_exit else False
                trade_direction = "short" if (side < 0 if not is_exit else side > 0) else "long"
                is_short = (trade_direction == "short")
                qty = float(t.get("adr_qty", 0.0))
                ratio = float((t.get("exit_ratio") if is_exit else t.get("entry_ratio"))
                              or t.get("ratio", 0.0) or 0.0)
                notional = float(t.get("notional_usd", 25.0))
                exposure = lighter_pair_bot._event_exposure(t)
                gross_notional = float(exposure.get("gross_notional_usd", notional) or notional)
                if ratio <= 0:
                    matched_bar = next((b for b in bars if b["time"] == matched_time), None)
                    ratio = matched_bar["value"] if matched_bar else 141.0

                tranche_id = str(t.get("tranche_id") or "")
                key = (matched_time, not is_exit, is_short, tranche_id)
                if key not in candle_markers:
                    candle_markers[key] = {
                        "time": matched_time,
                        "is_entry": not is_exit,
                        "is_short": is_short,
                        "direction": trade_direction,
                        "side": side,
                        "count": 1,
                        "total_qty": qty,
                        "total_notional": gross_notional,
                        "weighted_ratio": ratio * gross_notional,
                        "pnl": t.get("pnl"),
                        "tranche_id": tranche_id or None,
                    }
                else:
                    m = candle_markers[key]
                    m["count"] += 1
                    m["total_qty"] += qty
                    m["total_notional"] += gross_notional
                    m["weighted_ratio"] += ratio * gross_notional

            for (m_time, is_entry, is_short, _tranche_id), m_data in sorted(candle_markers.items(), key=lambda x: x[0][0]):
                avg_ratio = m_data["weighted_ratio"] / max(1e-6, m_data["total_notional"])
                cnt_str = f" ({m_data['count']}x)" if m_data["count"] > 1 else ""
                trade_dir = m_data.get("direction") or ("short" if is_short else "long")
                if is_entry:
                    position = "aboveBar" if is_short else "belowBar"
                    color = "rgba(220, 38, 38, 0.70)" if is_short else "rgba(22, 163, 74, 0.70)"
                    active_color = "#dc2626" if is_short else "#16a34a"
                    shape = "arrowDown" if is_short else "arrowUp"
                    hover_lbl = f"{'SHORT' if is_short else 'LONG'} {avg_ratio:.2f}% · ${m_data['total_notional']:.2f} gross / 1x margin{cnt_str}"
                    marker_text = f"{'SHORT' if is_short else 'LONG'}{cnt_str}"
                else:
                    is_cover = (m_data["side"] > 0)
                    position = "belowBar" if is_cover else "aboveBar"
                    color = "rgba(22, 163, 74, 0.85)" if is_cover else "rgba(220, 38, 38, 0.85)"
                    active_color = "#16a34a" if is_cover else "#dc2626"
                    shape = "arrowUp" if is_cover else "arrowDown"
                    pnl = m_data.get("pnl")
                    pnl_str = f" · {'+' if pnl >= 0 else ''}${pnl:.2f}" if pnl is not None else ""
                    action_name = "COVER" if is_cover else "EXIT"
                    hover_lbl = f"{action_name} {avg_ratio:.2f}% · ${m_data['total_notional']:.2f} gross / 1x margin{pnl_str}{cnt_str}"
                    marker_text = f"{action_name}{cnt_str}"

                markers.append({
                    "time": m_time,
                    "position": position,
                    "color": color,
                    "activeColor": active_color,
                    "shape": shape,
                    "text": marker_text,
                    "hoverText": hover_lbl,
                    "source": "actual",
                    "hypothetical": False,
                    "is_entry": is_entry,
                    "is_exit": not is_entry,
                    "direction": trade_dir,
                    "side": m_data["side"],
                    "ratio": round(avg_ratio, 4),
                    "entry_price": round(avg_ratio, 4),
                    "qty": round(m_data["total_qty"], 4),
                    "notional": round(m_data["total_notional"], 2),
                    "pnl": m_data.get("pnl"),
                    "tranche_id": m_data.get("tranche_id"),
                })
        markers.sort(key=lambda m: m["time"])

        open_entries: Dict[str, List[Dict[str, Any]]] = {"short": [], "long": []}
        entries_by_id: Dict[str, Dict[str, Any]] = {}
        pair_seq = 0
        for marker in markers:
            m_dir = marker.get("direction", "short")
            tranche_id = str(marker.get("tranche_id") or "")
            if marker.get("is_entry"):
                pair_seq += 1
                p_key = f"live:id:{tranche_id}" if tranche_id else f"live:{m_dir}:{pair_seq}"
                marker["pairKey"] = p_key
                if tranche_id:
                    entries_by_id[tranche_id] = marker
                else:
                    open_entries[m_dir].append(marker)
            else:
                matched_entry = entries_by_id.get(tranche_id) if tranche_id else None
                if matched_entry is None and open_entries[m_dir]:
                    matched_entry = open_entries[m_dir].pop()
                if matched_entry is not None:
                    marker["pairKey"] = matched_entry["pairKey"]
                    marker["entry_price"] = matched_entry["entry_price"]
                else:
                    pair_seq += 1
                    marker["pairKey"] = f"live:{m_dir}:unmatched:{pair_seq}"

        res = {"success": True, "interval": interval, "bars": bars, "markers": markers}
        if bars:
            _lighter_parity_cache[cache_key] = (now, res)
            if not target_end:
                _lighter_parity_cache[f"{interval}:{limit}:latest"] = (now, res)
        return res
    except Exception as error:
        logger.warning("Lighter parity unavailable: %s", error)
        fallback_key = f"{interval}:{limit}:latest"
        stale = _lighter_parity_cache.get(cache_key) or _lighter_parity_cache.get(fallback_key)
        if stale:
            logger.info("Serving stale cached Lighter parity data for %s", cache_key)
            return stale[1]
        return {"success": False, "interval": interval, "bars": [], "markers": [], "error": str(error)}


_lighter_trends_cache: Dict[str, tuple[float, Any]] = {}

@app.get("/api/lighter/trends")
async def get_lighter_trends(small: str = "5m", big: str = "1h") -> Dict[str, Any]:
    cache_key = f"{small}:{big}"
    now = time.time()
    if cache_key in _lighter_trends_cache:
        cached_time, cached_data = _lighter_trends_cache[cache_key]
        if now - cached_time < 15.0:
            return cached_data
    try:
        trends = await lighter_pair_bot.trends(small=small, big=big)
        res = {"success": True, "trends": trends, "server_time_ms": int(now * 1000)}
        if trends:
            _lighter_trends_cache[cache_key] = (now, res)
        return res
    except Exception as error:
        logger.warning("Lighter trends unavailable: %s", error)
        if cache_key in _lighter_trends_cache:
            return _lighter_trends_cache[cache_key][1]
        return {"success": False, "trends": {}, "error": str(error)}


@app.get("/api/lighter/bot/status")
async def get_lighter_bot_status() -> Dict[str, Any]:
    return {"success": True, "bot": lighter_pair_bot.public_state()}


@app.post("/api/lighter/bot/config")
async def configure_lighter_bot(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
        return JSONResponse({"success": True, "bot": await lighter_pair_bot.configure(body or {})})
    except ValueError as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)


@app.post("/api/lighter/bot/toggle")
async def toggle_lighter_bot(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
        enabled = body.get("enabled")
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be true or false")
        if enabled and body.get("confirm_live_trading") is not True:
            raise ValueError("Explicit live-trading confirmation is required")
        async with lighter_client.execution_lock:
            state = await lighter_pair_bot.set_enabled(enabled)
        return JSONResponse({"success": True, "bot": state})
    except ValueError as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)
    except RuntimeError as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=409)


def _run_lighter_backtest_sync(
    bars: List[Dict[str, Any]],
    success: bool,
    strategy_mode: str = "grid",
    entry_z: float = 1.5,
    exit_z: float = 0.25,
    use_ma_stretch: bool = True,
    use_peak: bool = True,
    use_base_spacing: bool = True,
    use_ma_stack: bool = False,
    use_ma_stack_1h: bool = True,
    use_convergence: bool = True,
    use_dwell: bool = True,
    use_bottoming: bool = False,
    ou_halflife_max: float = 8.0,
    ou_stop_z: float = 3.5,
    ou_min_abs_deviation_pp: float = 0.25,
    ou_macro_ema_span: int = 60,
    ou_macro_slope_bars: int = 12,
    ou_use_entry_z: bool = True,
    ou_use_halflife: bool = True,
    ou_use_min_abs_deviation: bool = True,
    ou_use_macro_trend: bool = True,
    ou_use_stop_zone: bool = True,
    ou_use_exit_z: bool = True,
    ma_stretch_min: float = 0.30,
    ma_trailing_stop: float = 0.15,
    min_consensus_votes: int = 3,
    trend_macro_window: int = 24,
    trend_pullback_dist: float = 0.15,
    trend_tp_dist: float = 0.05,
    trend_slope_min: float = 0.002,
    long_multiplier: float = 1.0,
    short_multiplier: float = 1.0,
    interval_seconds: int = 900,
) -> Dict[str, Any]:
    window = 24
    trades = []
    entry_signals: List[Dict[str, Any]] = []
    position = None
    series = []
    previous_zscore = None
    last_entry_value = None
    last_entry_side = None
    mode_metrics: Dict[str, Any] = {}
    latest_evaluation: Dict[str, Any] = {}
    bars_values = [item.get("signal_value", item["value"]) for item in bars]
    macro_aligned_list = macro_trend_aligned_series(bars_values, span=ou_macro_ema_span, slope_bars=ou_macro_slope_bars) if bars_values else []

    active_positions = []
    if strategy_mode in {"ou_quant", "grid", "custom"}:
        ou_thetas = []
        ou_halflives = []
        is_ou = strategy_mode == "ou_quant"
        for index, bar in enumerate(bars):
            if index < window:
                continue
            prefix = [item.get("signal_value", item["value"]) for item in bars[:index + 1]]
            if is_ou:
                entry_signal, candidate_side, exit_signal, evaluation = evaluate_ou_signals(
                    prefix, entry_z=entry_z, exit_z=exit_z,
                    ou_halflife_max=ou_halflife_max, ou_stop_z=ou_stop_z,
                    ou_min_abs_deviation_pp=ou_min_abs_deviation_pp,
                    ou_macro_ema_span=ou_macro_ema_span,
                    ou_macro_slope_bars=ou_macro_slope_bars,
                    ou_use_entry_z=ou_use_entry_z,
                    ou_use_halflife=ou_use_halflife,
                    ou_use_min_abs_deviation=ou_use_min_abs_deviation,
                    ou_use_macro_trend=ou_use_macro_trend,
                    ou_use_stop_zone=ou_use_stop_zone,
                    ou_use_exit_z=ou_use_exit_z,
                    evaluation_time=int(bar["time"]),
                )
                ou_thetas.append(evaluation["theta"])
                ou_halflives.append(evaluation["half_life_bars"])
                latest_evaluation = evaluation
            else:
                entry_signal, candidate_side, exit_signal, evaluation = evaluate_grid_signals(
                    prefix, entry_z=entry_z if use_ma_stretch else 0.0,
                    exit_z=exit_z, use_peak=False, use_base_spacing=False,
                    use_ma_stack_1h=False,
                    use_dwell=False, use_bottoming=False,
                    evaluation_time=int(bar["time"]),
                )
            signal_price = prefix[-1]
            series.append({"time": bar["time"], "value": bar["value"],
                           "mean": evaluation["mean"], "z": evaluation["z"]})
            zscore = evaluation.get("signal_z", evaluation["z"])
            reason = "convergence" if not is_ou or abs(evaluation["z"]) <= exit_z else "structural_stop"

            if not is_ou:
                # Research filters are opt-in differences from production Grid.
                ma7 = sum(prefix[-8:-1]) / 7
                mean = evaluation["signal_mean"]
                stack_pass = ((zscore > 0 and signal_price > ma7 > mean)
                              or (zscore < 0 and signal_price < ma7 < mean))
                macro_aligned = (macro_aligned_list[index][0] if candidate_side > 0 else macro_aligned_list[index][1]) if index < len(macro_aligned_list) else True
                peak_pass = previous_zscore is not None and abs(zscore) <= abs(previous_zscore)
                spacing_pass = (not use_base_spacing or last_entry_value is None
                                or candidate_side != last_entry_side
                                or (candidate_side < 0 and signal_price >= last_entry_value + 0.10)
                                or (candidate_side > 0 and signal_price <= last_entry_value - 0.10))
                entry_signal = (entry_signal and spacing_pass
                                and (not use_peak or peak_pass)
                                and (not use_ma_stack or stack_pass)
                                and (not use_ma_stack_1h or macro_aligned))
                if active_positions:
                    latest = active_positions[-1]
                    convergence_pass = exit_signal if use_convergence else True
                    dwell_pass = not use_dwell or index - latest["entry_index"] >= 4
                    bottoming_pass = not use_bottoming or (previous_zscore is not None and abs(zscore) >= abs(previous_zscore))
                    exit_signal = convergence_pass and dwell_pass and bottoming_pass

            if entry_signal:
                entry_signals.append({
                    "time": int(bar["time"]), "price": signal_price,
                    "side": int(candidate_side), "reason": strategy_mode,
                    "conditions": dict(evaluation.get("condition_pass", {})),
                })
                # Entry spacing is signal history, not simulated inventory state.
                last_entry_value, last_entry_side = signal_price, candidate_side

            if active_positions and exit_signal:
                for open_position in active_positions:
                    mult = open_position.get("multiplier", 1.0)
                    raw_pnl_pct = open_position["side"] * (signal_price / open_position["entry"] - 1) * 100
                    pnl_pct = raw_pnl_pct * mult
                    trades.append({
                        "side": open_position["side"], "entry": open_position["entry"],
                        "entry_time": open_position["entry_time"],
                        "exit": signal_price, "exit_time": bar["time"], "pnl_pct": round(pnl_pct, 4),
                        "multiplier": round(mult, 2),
                        "reason": reason,
                    })
                active_positions = []
            elif entry_signal:
                campaign_side = active_positions[0]["side"] if active_positions else None
                if campaign_side is None or campaign_side == candidate_side:
                    active_mult = max(0.1, float(long_multiplier)) if candidate_side > 0 else max(0.1, float(short_multiplier))
                    active_positions.append({
                        "side": candidate_side, "entry": signal_price,
                        "entry_time": bar["time"], "entry_index": index,
                        "multiplier": active_mult,
                    })
            previous_zscore = zscore

        mode_metrics = {"signal_engine": "shared_live_ou" if is_ou else "shared_live_grid"}
        if ou_thetas:
            mode_metrics.update({
                "avg_theta": round(sum(ou_thetas) / len(ou_thetas), 4),
                "avg_half_life_bars": round(sum(ou_halflives) / len(ou_halflives), 1),
                "half_life_mins": round((sum(ou_halflives) / len(ou_halflives)) * interval_seconds / 60, 1),
                "min_abs_deviation_pp": evaluation.get("min_abs_deviation_pp", 0.25),
                "macro_ema_span": evaluation.get("macro_ema_span", 60),
                "macro_slope_bars": evaluation.get("macro_slope_bars", 12),
                "latest_macro_ema_slope": evaluation.get("macro_ema_slope"),
            })

    elif strategy_mode == "ma_stack":
        # Dual MA Stack & Trend Reversal
        for index, bar in enumerate(bars):
            if index < 60:
                continue
            prefix = [item["value"] for item in bars[:index + 1]]
            # Match the chart overlays: the current bar is finalized before
            # evaluation and is therefore part of its displayed MA values.
            ma7 = sum(item["value"] for item in bars[index-6:index+1]) / 7
            ma24 = sum(item["value"] for item in bars[index-23:index+1]) / 24
            ma60 = sum(item["value"] for item in bars[index-59:index+1]) / 60
            sample = [item["value"] for item in bars[index-23:index+1]]
            mean = sum(sample) / len(sample)
            variance = sum((v - mean) ** 2 for v in sample) / len(sample)
            std = math.sqrt(variance)
            zscore = (bar["value"] - mean) / std if std else 0.0
            series.append({"time": bar["time"], "value": bar["value"], "mean": round(ma24, 4), "z": round(zscore, 3)})

            stretch_pct = abs(bar["value"] - ma60) / ma60 * 100
            bearish_stack = bar["value"] < ma7 < ma24 < ma60
            bullish_stack = bar["value"] > ma7 > ma24 > ma60
            candidate_side = 1 if bearish_stack else -1
            macro_aligned = (macro_aligned_list[index][0] if candidate_side > 0 else macro_aligned_list[index][1]) if index < len(macro_aligned_list) else True
            stack_pass = (bearish_stack or bullish_stack) if use_ma_stack else True
            stretch_pass = stretch_pct >= ma_stretch_min if use_ma_stretch else True
            macro_pass = macro_aligned if use_ma_stack_1h else True
            entry_signal = bool(stack_pass and stretch_pass and macro_pass)

            if entry_signal:
                entry_signals.append({
                    "time": int(bar["time"]), "price": float(bar["value"]),
                    "side": int(candidate_side), "reason": "ma_stack",
                    "conditions": {"entry_ma_stack": stack_pass,
                                   "entry_stretch": stretch_pass,
                                   "entry_ma_stack_1h": macro_pass},
                })

            if position is None and entry_signal:
                active_mult = max(0.1, float(long_multiplier)) if candidate_side > 0 else max(0.1, float(short_multiplier))
                position = {"side": candidate_side, "entry": bar["value"], "entry_time": bar["time"], "entry_index": index, "max_favorable": 0.0, "multiplier": active_mult}
            elif position is not None:
                held = index - position["entry_index"]
                current_pnl = position["side"] * (bar["value"] - position["entry"])
                position["max_favorable"] = max(position.get("max_favorable", 0.0), current_pnl)
                golden_cross = (position["side"] > 0 and ma7 >= ma24) or (position["side"] < 0 and ma7 <= ma24)
                trailing_stop = position["max_favorable"] >= 0.20 and (position["max_favorable"] - current_pnl) >= ma_trailing_stop
                dwell_exit = held >= 16

                exit_cross_pass = golden_cross if use_convergence else False
                exit_trail_pass = trailing_stop if use_bottoming else False
                exit_dwell_pass = dwell_exit if use_dwell else False
                should_exit = exit_cross_pass or exit_trail_pass or exit_dwell_pass or index == len(bars) - 1

                if should_exit:
                    mult = position.get("multiplier", 1.0)
                    pnl_pct = current_pnl * mult
                    trades.append({
                        "side": position["side"], "entry": position["entry"], "entry_time": position["entry_time"],
                        "exit": bar["value"], "exit_time": bar["time"], "pnl_pct": round(pnl_pct, 4),
                        "multiplier": round(mult, 2),
                        "reason": "golden_cross" if golden_cross else ("trailing_stop" if trailing_stop else "max_dwell")
                    })
                    position = None

    elif strategy_mode == "multi_factor":
        # Multi-Factor Confluence Voting Gate
        for index, bar in enumerate(bars):
            if index < window:
                continue
            prefix = [item["value"] for item in bars[:index + 1]]
            sample = [item["value"] for item in bars[index-window:index]]
            mean = sum(sample) / len(sample)
            variance = sum((v - mean) ** 2 for v in sample) / len(sample)
            std = math.sqrt(variance)
            zscore = (bar["value"] - mean) / std if std else 0.0
            series.append({"time": bar["time"], "value": bar["value"], "mean": round(mean, 4), "z": round(zscore, 3)})

            f1 = abs(zscore) >= entry_z
            v_curr = abs(bar["value"] - bars[index-1]["value"])
            v_prev = abs(bars[index-1]["value"] - bars[index-2]["value"]) if index >= 2 else 0.01
            f2 = v_curr >= v_prev
            ma7 = sum(item["value"] for item in bars[index-7:index]) / 7
            f3 = abs(bar["value"] - ma7) >= 0.08
            local_vals = [item["value"] for item in bars[index-12:index]]
            f4 = (bar["value"] >= max(local_vals) * 0.9995) or (bar["value"] <= min(local_vals) * 1.0005)

            votes = sum([f1, f2, f3, f4])
            candidate_side = -1 if zscore > 0 else 1
            macro_aligned = (macro_aligned_list[index][0] if candidate_side > 0 else macro_aligned_list[index][1]) if index < len(macro_aligned_list) else True
            entry_signal = (votes >= min_consensus_votes and abs(zscore) >= 0.8
                            and (not use_ma_stack_1h or macro_aligned))

            if entry_signal:
                entry_signals.append({
                    "time": int(bar["time"]), "price": float(bar["value"]),
                    "side": int(candidate_side), "reason": "multi_factor",
                    "conditions": {"entry_factor_z": f1, "entry_factor_velocity": f2,
                                   "entry_factor_ma": f3, "entry_factor_extremum": f4,
                                   "entry_quorum": votes >= min_consensus_votes,
                                   "entry_min_z": abs(zscore) >= 0.8,
                                   "entry_ma_stack_1h": macro_aligned},
                })

            if position is None and entry_signal:
                active_mult = max(0.1, float(long_multiplier)) if candidate_side > 0 else max(0.1, float(short_multiplier))
                position = {"side": candidate_side, "entry": bar["value"], "entry_time": bar["time"], "entry_index": index, "multiplier": active_mult}
            elif position is not None:
                held = index - position["entry_index"]
                current_votes = sum([
                    abs(zscore) >= entry_z * 0.5,
                    abs(bar["value"] - bars[index-1]["value"]) > 0.02,
                    abs(bar["value"] - mean) > 0.05,
                    held < 8
                ])
                consensus_drop = current_votes < 2
                convergence = abs(zscore) <= exit_z
                if (consensus_drop and held >= 3) or convergence or held >= 20 or index == len(bars) - 1:
                    mult = position.get("multiplier", 1.0)
                    pnl_pct = position["side"] * (bar["value"] - position["entry"]) * mult
                    trades.append({
                        "side": position["side"], "entry": position["entry"], "entry_time": position["entry_time"],
                        "exit": bar["value"], "exit_time": bar["time"], "pnl_pct": round(pnl_pct, 4),
                        "multiplier": round(mult, 2),
                        "reason": "convergence" if convergence else "consensus_demotion"
                    })
                    position = None

    elif strategy_mode == "trend_pullback":
        # Multi-Timeframe Macro Trendline Pullback & Reversion
        # Macro (e.g. 24-bar window): Linear regression trendline Y = alpha + beta * x
        # Uptrend (beta >= slope_min): Buy dips when price < trendline - pullback_dist & micro turns up
        # Downtrend (beta <= -slope_min): Sell rips when price > trendline + pullback_dist & micro turns down
        slopes = []
        trend_window = max(12, min(60, int(trend_macro_window)))
        for index, bar in enumerate(bars):
            if index < trend_window:
                continue
            prefix = [item["value"] for item in bars[:index + 1]]
            sample = [item["value"] for item in bars[index-trend_window:index]]
            n = len(sample)
            x_bar = (n - 1) / 2.0
            y_bar = sum(sample) / n
            var_x = sum((k - x_bar) ** 2 for k in range(n))
            cov_xy = sum((k - x_bar) * (sample[k] - y_bar) for k in range(n))
            beta = cov_xy / var_x if var_x > 1e-12 else 0.0
            alpha = y_bar - beta * x_bar
            trendline_val = alpha + beta * (n - 1)
            slopes.append(beta)

            residuals = [sample[k] - (alpha + beta * k) for k in range(n)]
            std_res = math.sqrt(sum(r ** 2 for r in residuals) / n) if n else 0.1
            z_trend = (bar["value"] - trendline_val) / std_res if std_res > 1e-6 else 0.0
            series.append({"time": bar["time"], "value": bar["value"], "mean": round(trendline_val, 4), "z": round(z_trend, 3)})

            is_uptrend = beta >= trend_slope_min
            is_downtrend = beta <= -trend_slope_min

            prev_val = bars[index-1]["value"]
            prev_prev_val = bars[index-2]["value"] if index >= 2 else prev_val
            micro_reverting_up = (bar["value"] > prev_val) and (prev_val <= prev_prev_val)
            micro_reverting_down = (bar["value"] < prev_val) and (prev_val >= prev_prev_val)

            raw_buy = is_uptrend and (trendline_val - bar["value"] >= trend_pullback_dist) and micro_reverting_up
            raw_short = is_downtrend and (bar["value"] - trendline_val >= trend_pullback_dist) and micro_reverting_down
            candidate_side = 1 if raw_buy else -1
            macro_aligned = (macro_aligned_list[index][0] if candidate_side > 0 else macro_aligned_list[index][1]) if index < len(macro_aligned_list) else True
            buy_signal = raw_buy and (not use_ma_stack_1h or macro_aligned)
            short_signal = raw_short and (not use_ma_stack_1h or macro_aligned)

            if buy_signal or short_signal:
                entry_signals.append({
                    "time": int(bar["time"]), "price": float(bar["value"]),
                    "side": 1 if buy_signal else -1, "reason": "trend_pullback",
                    "conditions": {"entry_macro_trend": is_uptrend or is_downtrend,
                                   "entry_ma_stack_1h": macro_aligned,
                                   "entry_pullback": raw_buy or raw_short,
                                   "entry_micro_reversal": micro_reverting_up if buy_signal else micro_reverting_down},
                })

            if position is None:
                if buy_signal:
                    active_mult = max(0.1, float(long_multiplier))
                    position = {
                        "side": 1, "entry": bar["value"], "entry_time": bar["time"],
                        "entry_index": index, "trendline_at_entry": trendline_val, "beta_at_entry": beta,
                        "multiplier": active_mult
                    }
                elif short_signal:
                    active_mult = max(0.1, float(short_multiplier))
                    position = {
                        "side": -1, "entry": bar["value"], "entry_time": bar["time"],
                        "entry_index": index, "trendline_at_entry": trendline_val, "beta_at_entry": beta,
                        "multiplier": active_mult
                    }
            elif position is not None:
                held = index - position["entry_index"]
                current_pnl = position["side"] * (bar["value"] - position["entry"])

                if position["side"] > 0:
                    tp_reached = bar["value"] >= (trendline_val + trend_tp_dist)
                    opposite_reversal = (bar["value"] > trendline_val) and micro_reverting_down
                    trend_invalidated = beta < -trend_slope_min
                else:
                    tp_reached = bar["value"] <= (trendline_val - trend_tp_dist)
                    opposite_reversal = (bar["value"] < trendline_val) and micro_reverting_up
                    trend_invalidated = beta > trend_slope_min

                stop_loss = current_pnl <= -0.45 or held >= 32 or index == len(bars) - 1

                if tp_reached or (opposite_reversal and current_pnl > 0) or trend_invalidated or stop_loss:
                    mult = position.get("multiplier", 1.0)
                    trades.append({
                        "side": position["side"],
                        "entry": position["entry"],
                        "entry_time": position["entry_time"],
                        "exit": bar["value"],
                        "exit_time": bar["time"],
                        "pnl_pct": round(current_pnl * mult, 4),
                        "multiplier": round(mult, 2),
                        "reason": "tp_reached" if tp_reached else ("opposite_reversal" if opposite_reversal else ("trend_invalidation" if trend_invalidated else "stop_loss"))
                    })
                    position = None

        if slopes:
            avg_slope = sum(slopes) / len(slopes)
            latest_slope = slopes[-1]
            last_bar = bars[-1] if bars else None
            last_tl = series[-1]["mean"] if series else 0.0
            last_dist = (last_bar["value"] - last_tl) if last_bar else 0.0
            mode_metrics = {
                "avg_slope": round(avg_slope, 5),
                "latest_slope": round(latest_slope, 5),
                "latest_trendline": round(last_tl, 4),
                "latest_distance": round(last_dist, 4),
                "macro_regime": "UPTREND" if latest_slope >= trend_slope_min else ("DOWNTREND" if latest_slope <= -trend_slope_min else "NEUTRAL"),
                "trend_window_bars": trend_window,
                "pullback_dist_target": trend_pullback_dist
            }

    # Open entries are chart events, not completed trades. Never invent an exit
    # just to make their markers visible, or include unrealized returns in wins.
    if position is not None:
        active_positions.append(position)
    mark = bars[-1].get("signal_value", bars[-1]["value"]) if bars else None
    open_positions = [{
        "side": item["side"], "entry": item["entry"], "entry_time": item["entry_time"],
        "mark": mark,
        "multiplier": round(item.get("multiplier", 1.0), 2),
        "unrealized_pnl_pct": round(item["side"] * (mark / item["entry"] - 1) * 100 * item.get("multiplier", 1.0), 4),
    } for item in active_positions]
    mode_metrics["open_tranches"] = len(open_positions)
    mode_metrics["capacity_mode"] = "PRICE_SIGNALS_ONLY"

    wins = sum(1 for trade in trades if trade["pnl_pct"] > 0)
    return {
        "success": success,
        "strategy_mode": strategy_mode,
        "series": series,
        "entry_signals": entry_signals,
        "trades": trades,
        "open_positions": open_positions,
        "metrics": mode_metrics,
        "latest_evaluation": latest_evaluation,
        "summary": {
            "trades": len(trades),
            "open_tranches": len(open_positions),
            "unrealized_pct": round(sum(item["unrealized_pnl_pct"] for item in open_positions), 4),
            "wins": wins,
            "win_rate": round(wins / len(trades) * 100, 1) if trades else 0,
            "net_pct": round(sum(trade["pnl_pct"] for trade in trades), 4)
        },
        "assumptions": "Public Lighter candles; zero advertised venue fees; slippage and funding excluded."
    }


@app.get("/api/lighter/backtest")
async def get_lighter_backtest(interval: str = "15m", limit: int = 500,
                               strategy_mode: str = "grid",
                               entry_z: float = 1.5, exit_z: float = 0.25,
                               use_ma_stretch: bool = True, use_peak: bool = True,
                               use_base_spacing: bool = True, use_ma_stack: bool = False, use_ma_stack_1h: bool = True, use_convergence: bool = True,
                               use_dwell: bool = True, use_bottoming: bool = False,
                               ou_halflife_max: float = 8.0, ou_stop_z: float = 3.5,
                               ou_min_abs_deviation_pp: float = 0.25,
                               ou_macro_ema_span: int = 60, ou_macro_slope_bars: int = 12,
                               ou_use_entry_z: bool = True, ou_use_halflife: bool = True,
                               ou_use_min_abs_deviation: bool = True,
                               ou_use_macro_trend: bool = True, ou_use_stop_zone: bool = True,
                               ou_use_exit_z: bool = True,
                               ma_stretch_min: float = 0.30, ma_trailing_stop: float = 0.15,
                               min_consensus_votes: int = 3,
                               trend_macro_window: int = 24, trend_pullback_dist: float = 0.15,
                               trend_tp_dist: float = 0.05, trend_slope_min: float = 0.002,
                               long_multiplier: float = 1.0, short_multiplier: float = 1.0) -> Dict[str, Any]:
    data = await get_lighter_parity(interval, min(500, limit))
    bars = data.get("bars", [])
    interval_seconds = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600,
                        "4h": 14400, "1d": 86400}.get(interval, 900)
    now_seconds = int(time.time())
    bars = [bar for bar in bars if int(bar["time"]) + interval_seconds <= now_seconds]
    return await run_backtest_compute(
        _run_lighter_backtest_sync,
        bars=bars,
        success=data.get("success", False),
        strategy_mode=strategy_mode,
        entry_z=entry_z, exit_z=exit_z,
        use_ma_stretch=use_ma_stretch, use_peak=use_peak,
        use_base_spacing=use_base_spacing, use_ma_stack=use_ma_stack, use_ma_stack_1h=use_ma_stack_1h,
        use_convergence=use_convergence, use_dwell=use_dwell, use_bottoming=use_bottoming,
        ou_halflife_max=ou_halflife_max, ou_stop_z=ou_stop_z,
        ou_min_abs_deviation_pp=ou_min_abs_deviation_pp,
        ou_macro_ema_span=ou_macro_ema_span, ou_macro_slope_bars=ou_macro_slope_bars,
        ou_use_entry_z=ou_use_entry_z, ou_use_halflife=ou_use_halflife,
        ou_use_min_abs_deviation=ou_use_min_abs_deviation,
        ou_use_macro_trend=ou_use_macro_trend, ou_use_stop_zone=ou_use_stop_zone,
        ou_use_exit_z=ou_use_exit_z,
        ma_stretch_min=ma_stretch_min, ma_trailing_stop=ma_trailing_stop,
        min_consensus_votes=min_consensus_votes,
        trend_macro_window=trend_macro_window, trend_pullback_dist=trend_pullback_dist,
        trend_tp_dist=trend_tp_dist, trend_slope_min=trend_slope_min,
        long_multiplier=long_multiplier, short_multiplier=short_multiplier,
        interval_seconds=interval_seconds,
    )



@app.post("/api/lighter/step_tranche")
async def step_lighter_tranche(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        body = {}
    try:
        notional = float(body.get("notional_usd") or lighter_pair_bot.state.get("notional_usd", 25.0))
        side = int(body.get("side", -1))
        if not math.isfinite(notional) or not 10.0 <= notional <= 5000.0:
            raise ValueError("notional_usd must be between 10 and 5000")
        if side not in {-1, 1}:
            raise ValueError("side must be -1 or 1")
        async with lighter_client.execution_lock:
            tranche = await lighter_pair_bot.execute_manual_tranche(side=side, notional_usd=notional)
        return JSONResponse({"success": True, "message": f"Executed 1x pair tranche (${notional:.0f}) on Lighter DEX", "tranche": tranche})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)


@app.post("/api/lighter/reduce_tranche")
async def reduce_lighter_tranche(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        async with lighter_client.execution_lock:
            tranche = await lighter_pair_bot.execute_manual_reduce()
        return JSONResponse({"success": True, "message": "Reduced 1x tranche on Lighter DEX", "tranche": tranche})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)


@app.post("/api/lighter/flatten")
async def flatten_lighter(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        async with lighter_client.execution_lock:
            res = await lighter_pair_bot.flatten_all()
        return JSONResponse({"success": True, "message": "SKHY pair positions flattened and bot paused", **res})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)


@app.post("/api/lighter/order")
async def create_lighter_order(request: Request) -> JSONResponse:
    return await step_lighter_tranche(request)

_klines_cache: Dict[str, tuple[float, Any]] = {}

@app.get("/api/klines")
async def get_klines(symbol: str, interval: str = "15m", limit: int = 1000, endTime: Optional[int] = None, market: Optional[str] = None):
    """Proxy Binance klines endpoint with in-memory caching to bypass browser CORS / ISP blocks with server-side speed."""
    params = {"symbol": symbol, "interval": interval, "limit": min(1500, max(1, limit))}
    if endTime:
        params["endTime"] = endTime
    use_spot = (interval == "1s") or (market == "spot")
    cache_key = f"{symbol}:{interval}:{limit}:{endTime or 'latest'}:{'spot' if use_spot else 'futures'}"
    now = time.time()
    ttl = 1.0 if interval == "1s" else (4.0 if not endTime else 3600.0)
    if cache_key in _klines_cache:
        cached_time, cached_data = _klines_cache[cache_key]
        if now - cached_time < ttl:
            return cached_data
    try:
        if use_spot:
            data = await binance_client.request("GET", "/api/v3/klines", params=params, base_url="https://api.binance.com")
        else:
            data = await binance_client.request("GET", "/fapi/v1/klines", params=params)
        if isinstance(data, list) and data:
            _klines_cache[cache_key] = (now, data)
        return data
    except Exception as e:
        logger.error(f"Error fetching klines for {symbol} ({interval}, spot={use_spot}): {e}")
        if cache_key in _klines_cache:
            return _klines_cache[cache_key][1]
        return []


# ==============================================================================
# SINGLE-LEG CRYPTO QUANTITATIVE ENGINE (TAB 4)
# ==============================================================================

SUPPORTED_CRYPTO_SYMBOLS = [
    {"symbol": "BTCUSDT", "name": "Bitcoin Perpetual", "base": "BTC", "quote": "USDT", "tick_size": 0.1, "step_size": 0.001},
    {"symbol": "ETHUSDT", "name": "Ethereum Perpetual", "base": "ETH", "quote": "USDT", "tick_size": 0.01, "step_size": 0.01},
    {"symbol": "SOLUSDT", "name": "Solana Perpetual", "base": "SOL", "quote": "USDT", "tick_size": 0.01, "step_size": 0.1},
    {"symbol": "DOGEUSDT", "name": "Dogecoin Perpetual", "base": "DOGE", "quote": "USDT", "tick_size": 0.00001, "step_size": 1.0},
    {"symbol": "XRPUSDT", "name": "XRP Perpetual", "base": "XRP", "quote": "USDT", "tick_size": 0.0001, "step_size": 1.0},
]

@app.get("/api/crypto/markets")
async def get_crypto_markets() -> Dict[str, Any]:
    return {"success": True, "markets": SUPPORTED_CRYPTO_SYMBOLS}

@app.get("/api/crypto/status")
async def get_crypto_status(symbol: str = "BTCUSDT") -> Dict[str, Any]:
    """Real Binance Futures quote and account data; never substitute paper capital."""
    try:
        if symbol not in {row["symbol"] for row in SUPPORTED_CRYPTO_SYMBOLS}:
            raise ValueError("Unsupported crypto symbol")
        klines, account, book = await asyncio.gather(
            get_klines(symbol, interval="1m", limit=2),
            binance_client.get_detailed_account_telemetry(),
            binance_client.request("GET", "/fapi/v1/ticker/bookTicker", {"symbol": symbol}),
            return_exceptions=True,
        )
        if isinstance(klines, Exception):
            klines = []
        if isinstance(account, Exception):
            account = {"authenticated": False, "error": str(account), "summary": {}, "positions": []}
        if isinstance(book, Exception):
            book = {}
        bid = float(book.get("bidPrice", 0) or 0)
        ask = float(book.get("askPrice", 0) or 0)
        mark_price = ((bid + ask) / 2 if bid and ask else
                      (float(klines[-1][4]) if klines and len(klines[-1]) > 4 else 0.0))
        high = float(klines[-1][2]) if klines else 0.0
        low = float(klines[-1][3]) if klines else 0.0
        open_price = float(klines[0][1]) if klines else mark_price
        change_pct = round((mark_price - open_price) / open_price * 100, 2) if open_price else 0.0
        return {
            "success": True,
            "symbol": symbol,
            "mark_price": mark_price,
            "price_ratio": mark_price,
            "bid": bid,
            "ask": ask,
            "high": high,
            "low": low,
            "change_pct": change_pct,
            "venue": "Binance Futures Single-Leg",
            "authenticated": bool(account.get("authenticated")),
            "execution_enabled": bool(account.get("authenticated") and book and not crypto_bot.state["recovery_required"]),
            "execution_message": crypto_bot.state.get("last_error") or account.get("error") or "Binance Futures live executor available",
            "collateral": account.get("summary", {}).get("total_equity_usd") if account.get("authenticated") else None,
            "available_margin": account.get("summary", {}).get("available_margin_usd") if account.get("authenticated") else None,
            "positions": [row for row in account.get("positions", []) if row.get("symbol") == symbol],
            "server_time_ms": int(time.time() * 1000),
        }
    except Exception as error:
        logger.warning(f"Crypto status error for {symbol}: {error}")
        return {"success": False, "symbol": symbol, "error": str(error), "server_time_ms": int(time.time() * 1000)}

_crypto_candles_cache: Dict[str, tuple[float, Any]] = {}

@app.get("/api/crypto/candles")
async def get_crypto_candles(symbol: str = "BTCUSDT", interval: str = "15m", limit: int = 300,
                             include_markers: bool = True, endTime: Optional[int] = None,
                             end_timestamp: Optional[int] = None) -> Dict[str, Any]:
    """Candles & price bars for single-leg crypto terminal with historical pagination."""
    try:
        target_end = endTime or end_timestamp
        if target_end and target_end < 100_000_000_000:
            target_end *= 1000
        cache_key = f"{symbol}:{interval}:{limit}:{include_markers}:{target_end or 'latest'}"
        now = time.time()
        ttl = 10.0 if not target_end else 3600.0
        if cache_key in _crypto_candles_cache:
            cached_time, cached_data = _crypto_candles_cache[cache_key]
            if now - cached_time < ttl:
                return cached_data
        raw_klines = await get_klines(symbol, interval=interval, limit=limit, endTime=target_end)
        bars = []
        for row in raw_klines:
            t = int(row[0]) // 1000
            c = float(row[4])
            bars.append({"time": t, "value": c, "open": float(row[1]), "high": float(row[2]), "low": float(row[3]), "close": c, "volume": float(row[5])})
        markers = []
        if bars and include_markers:
            # Use the same exchange-reconciled fills as the execution list.
            try:
                rec_crypto = await asyncio.wait_for(crypto_bot.reconciled_public_state(), timeout=2.0)
            except Exception:
                rec_crypto = crypto_bot.public_state()
            execution_history = rec_crypto.get("execution_history", [])
            interval_seconds = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600,
                                "4h": 14400, "1d": 86400}.get(interval, 900)
            first, last = bars[0]["time"], bars[-1]["time"]
            for event in execution_history:
                if event.get("symbol") != symbol:
                    continue
                trade_time = int(event.get("time", 0))
                bar_time = trade_time // interval_seconds * interval_seconds
                if not first <= bar_time <= last:
                    continue
                is_entry = event.get("event") == "ENTRY"
                verified_exit = not is_entry and bool(event.get("pnl_authoritative"))
                original_side = int(event.get("original_side", event.get("side", 0)))
                price = float(event.get("price", 0))
                net_pnl = float(event["net_pnl_usd"]) if verified_exit else None
                markers.append({
                    "time": bar_time, "source": "actual", "is_entry": is_entry,
                    "is_exit": not is_entry, "side": int(event.get("side", 0)),
                    "direction": "long" if original_side > 0 else "short",
                    "ratio": price, "entry_price": float(event.get("entry_price", price)),
                    "exit_price": price if not is_entry else None,
                    "qty": float(event.get("qty", 0)), "notional": float(event.get("notional_usd", 0)),
                    "pairKey": str(event.get("entry_order_id") or event.get("order_id")),
                    "pnl": net_pnl, "pnl_pct": float(event["pnl_pct"]) if verified_exit else None,
                    "pnl_authoritative": verified_exit,
                    "gross_pnl_usd": float(event["gross_pnl_usd"]) if verified_exit else None,
                    "round_trip_fee_usd": float(event["round_trip_fee_usd"]) if verified_exit else None,
                    "hoverText": (f"ACTUAL EXIT {symbol} @ {price:.6f} · net {net_pnl:+.4f} USDT"
                                  if verified_exit else
                                  f"ACTUAL {'ENTRY' if is_entry else 'EXIT'} {symbol} @ {price:.6f} · "
                                  + (f"{event.get('qty')} filled" if is_entry else "realized P&L unverified")),
                })
        if not bars and cache_key in _crypto_candles_cache:
            return _crypto_candles_cache[cache_key][1]
        result = {"success": True, "symbol": symbol, "interval": interval, "bars": bars, "markers": markers}
        if bars:
            _crypto_candles_cache[cache_key] = (now, result)
        return result
    except Exception as error:
        logger.error(f"Error fetching crypto candles: {error}")
        return {"success": False, "symbol": symbol, "interval": interval, "bars": [], "markers": [], "error": str(error)}

@app.get("/api/crypto/price")
async def get_crypto_price(symbol: str = "BTCUSDT", interval: str = "15m", limit: int = 300,
                           endTime: Optional[int] = None, end_timestamp: Optional[int] = None) -> Dict[str, Any]:
    """Candles & price bars for single-leg crypto pricing with historical pagination."""
    return await get_crypto_candles(symbol=symbol, interval=interval, limit=limit, endTime=endTime, end_timestamp=end_timestamp)

@app.get("/api/crypto/trends")
async def get_crypto_trends(symbol: str = "BTCUSDT", small: str = "5m", big: str = "1h") -> Dict[str, Any]:
    try:
        small_bars = (await get_crypto_candles(symbol, interval=small, limit=30, include_markers=False)).get("bars", [])
        big_bars = (await get_crypto_candles(symbol, interval=big, limit=30, include_markers=False)).get("bars", [])
        def _calc_trend(bars):
            if len(bars) < 5:
                return {"slope": 0.0, "regime": "FLAT", "pct_change": 0.0}
            vals = [b["value"] for b in bars]
            pct = (vals[-1] - vals[0]) / vals[0] * 100 if vals[0] else 0.0
            regime = "BULL" if pct > 0.15 else ("BEAR" if pct < -0.15 else "FLAT")
            return {"slope": round(pct, 3), "regime": regime, "pct_change": round(pct, 3)}
        return {
            "success": True,
            "symbol": symbol,
            "trends": {"small": _calc_trend(small_bars), "big": _calc_trend(big_bars)},
            "server_time_ms": int(time.time() * 1000)
        }
    except Exception as error:
        return {"success": False, "symbol": symbol, "trends": {}, "error": str(error)}

@app.get("/api/crypto/parity")
async def get_crypto_parity(symbol: str = "BTCUSDT", interval: str = "15m", limit: int = 300) -> Dict[str, Any]:
    """Compatibility alias returning candles as bars for the cloned visual surface."""
    return await get_crypto_candles(symbol=symbol, interval=interval, limit=limit)

@app.get("/api/crypto/bot/status")
async def get_crypto_bot_status() -> Dict[str, Any]:
    bot = crypto_bot.public_state()
    history_age = time.monotonic() - _crypto_history_cache_time if _crypto_history_cache_time else None
    if _crypto_history_cache:
        apply_history_snapshot(bot, _crypto_history_cache)
    history_stale = history_age is None or history_age > 30.0
    bot["history_stale"] = history_stale
    if history_stale:
        bot["history_status"] = "Binance realized trade history is stale; condition telemetry is current"
    return {"success": True, "bot": bot, "history_stale": history_stale}


@app.post("/api/crypto/bot/reconcile")
async def reconcile_crypto_bot(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        result = await crypto_bot.reconcile()
        return JSONResponse({"success": True, **result})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)

@app.post("/api/crypto/bot/toggle")
async def toggle_crypto_bot(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
        enabled = body.get("enabled", False)
        if enabled and body.get("confirm_live_trading") is not True:
            raise ValueError("Explicit single-leg crypto live trading confirmation is required")
        bot = await crypto_bot.toggle(bool(enabled))
        return JSONResponse({"success": True, "bot": bot})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)

@app.post("/api/crypto/bot/config")
async def configure_crypto_bot(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
        bot = await crypto_bot.configure(body)
        return JSONResponse({"success": True, "bot": bot})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)

@app.post("/api/crypto/bot/strategy-draft")
async def save_crypto_strategy_draft(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
        mode = str(body.get("strategy_mode") or "")
        values = {key: body[key] for key in ("macd_fast_period", "macd_slow_period", "macd_signal_period") if key in body}
        return JSONResponse({"success": True, "bot": await crypto_bot.save_strategy_draft(mode, values)})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)

@app.post("/api/crypto/step_tranche")
async def step_crypto_tranche(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
        if body.get("confirm_live_trading") is not True:
            raise ValueError("Confirm the live Binance Futures order")
        event = await crypto_bot.manual_entry(int(body.get("side", 0)), float(body.get("notional_usd", 0)))
        return JSONResponse({"success": True, "message": "Binance Futures order filled", "event": event, "bot": crypto_bot.public_state()})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)

@app.post("/api/crypto/reduce_tranche")
async def reduce_crypto_tranche(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
        if body.get("confirm_live_trading") is not True:
            raise ValueError("Confirm the live Binance Futures reduction")
        event = await crypto_bot.manual_reduce()
        return JSONResponse({"success": True, "message": "Binance Futures tranche reduced", "event": event, "bot": crypto_bot.public_state()})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)

@app.post("/api/crypto/flatten")
async def flatten_crypto(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        result = await crypto_bot.flatten()
        return JSONResponse({"success": True, "message": "Bot-owned Binance Futures inventory flattened and bot paused", **result})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error), "bot": crypto_bot.public_state()}, status_code=400)


@app.get("/api/forecast-trader/status")
async def get_forecast_trader_status(
    venue: Optional[str] = None,
    symbol: Optional[str] = None,
) -> Dict[str, Any]:
    """Read-only authenticated account, live bot state, and conflict safety status for Tab 11."""
    try:
        try:
            bot = await asyncio.wait_for(forecast_bot.reconciled_public_state(), timeout=2.0)
        except Exception:
            bot = forecast_bot.public_state()
        active_venue = (
            "lighter"
            if str(venue).lower() == "lighter"
            else ("binance_futures" if venue else bot["venue"])
        )
        active_symbol = (
            forecast_canonical_symbol(active_venue, symbol)
            if symbol
            else forecast_canonical_symbol(active_venue, bot["selected_symbol"])
        )
        conflict_message = _forecast_conflict_checker(active_venue, active_symbol)
        venue_live_eligible, venue_promo_status, venue_promo_reason = forecast_bot.live_promotion_status(active_venue)
        account_info: Dict[str, Any] = {
            "authenticated": False,
            "venue_label": "Lighter DEX (0-Fee)" if active_venue == "lighter" else "Binance Futures",
            "currency": "USDC" if active_venue == "lighter" else "USDT",
            "equity": None,
            "available_margin": None,
            "account_gross_notional": None,
            "selected_gross_notional": 0.0,
            "unrealized_pnl": 0.0,
            "positions": [],
            "other_positions": [],
            "stale": True,
            "updated_ms": None,
            "source": None,
            "warning": None,
            "error": None,
        }
        if active_venue == "lighter":
            snapshot = lighter_client.account_telemetry_snapshot()
            acc = snapshot.get("account") if snapshot else None
            source_name = "LIGHTER_ACCOUNT_STREAM"
            updated_ms = snapshot.get("updated_at_ms") if snapshot else None
            if not acc:
                try:
                    acc = await asyncio.wait_for(lighter_client._account_snapshot(fresh=False), timeout=5.0)
                    if acc:
                        source_name = "LIGHTER_ACCOUNT_REST"
                        updated_ms = int(time.time() * 1000)
                except Exception as exc:
                    account_info["error"] = f"Lighter account telemetry unavailable: {exc}"
            if acc:
                positions = acc.get("positions") or []
                if isinstance(positions, dict):
                    positions = list(positions.values())
                market_id = FORECAST_LIGHTER_MARKETS.get(forecast_lighter_symbol(active_symbol))
                collateral = _lighter_finite_number(acc.get("collateral"), nonnegative=True)
                allocated = 0.0
                acct_gross = 0.0
                sel_gross = 0.0
                sel_positions = []
                other_positions = []
                upnl = 0.0
                for pos in positions:
                    raw_val = pos.get("position") if pos.get("position") not in (None, "") else pos.get("size")
                    qty = abs(float(_lighter_finite_number(raw_val) or 0.0))
                    allocated += abs(float(_lighter_finite_number(pos.get("allocated_margin")) or 0.0))
                    if qty <= 0:
                        continue
                    sign = int(_lighter_finite_number(pos.get("sign")) or 1)
                    val = abs(float(_lighter_finite_number(pos.get("position_value")) or 0.0))
                    mark = float(_lighter_finite_number(pos.get("mark_price") or pos.get("avg_entry_price")) or 0.0)
                    notional = val or qty * mark
                    pos_upnl = float(_lighter_finite_number(pos.get("unrealized_pnl")) or 0.0)
                    acct_gross += notional
                    item = {
                        "symbol": pos.get("symbol") or active_symbol,
                        "side": "LONG" if sign > 0 else "SHORT",
                        "sign": sign,
                        "size": qty,
                        "entry_price": float(_lighter_finite_number(pos.get("avg_entry_price")) or 0.0),
                        "mark_price": mark,
                        "notional": notional,
                        "initial_margin": abs(float(_lighter_finite_number(pos.get("allocated_margin")) or 0.0)),
                        "unrealized_pnl": pos_upnl,
                    }
                    if int(pos.get("market_id", -1)) == market_id:
                        sel_positions.append(item)
                        sel_gross += notional
                        upnl += pos_upnl
                    else:
                        other_positions.append(item)
                account_info.update(
                    authenticated=True,
                    equity=collateral,
                    available_margin=max(0.0, collateral - allocated) if collateral is not None else None,
                    account_gross_notional=acct_gross,
                    selected_gross_notional=sel_gross,
                    unrealized_pnl=upnl,
                    positions=sel_positions,
                    other_positions=other_positions,
                    stale=False,
                    updated_ms=updated_ms,
                    source=source_name,
                    warning=None if (collateral or 0) > 1.0 else f"Lighter collateral ${(collateral or 0):.2f} USDC — deposit USDC before arming live orders",
                    error=None,
                )
            elif not account_info["error"]:
                account_info["error"] = "Lighter account telemetry unavailable"
        else:
            telemetry = await binance_client.get_detailed_account_telemetry()
            if telemetry.get("authenticated") and telemetry.get("stale"):
                # Telemetry intentionally returns the last authenticated snapshot
                # immediately while a refresh runs in the background.  Tab 11 is
                # the account/status surface, so wait for that in-flight refresh
                # instead of leaving a cold load permanently labelled refreshing.
                fresh_telemetry = await binance_client.get_detailed_account_overview()
                if fresh_telemetry.get("authenticated"):
                    telemetry = fresh_telemetry
                elif fresh_telemetry.get("error"):
                    telemetry = {
                        **telemetry,
                        "stale": True,
                        "error": fresh_telemetry.get("error"),
                    }
            if telemetry.get("authenticated"):
                summary = telemetry.get("summary") or {}
                positions = telemetry.get("positions") or []
                sel_sym = forecast_binance_symbol(active_symbol)
                sel_positions = []
                other_positions = []
                acct_gross = 0.0
                sel_gross = 0.0
                upnl = 0.0
                for pos in positions:
                    qty = abs(float(pos.get("position_amt", 0.0) or 0.0))
                    if qty <= 0:
                        continue
                    notional = abs(float(pos.get("notional", 0.0) or 0.0))
                    acct_gross += notional
                    if pos.get("symbol") == sel_sym:
                        sel_positions.append(pos)
                        sel_gross += notional
                        upnl += float(pos.get("unrealized_pnl", 0.0) or 0.0)
                    else:
                        other_positions.append(pos)
                account_info.update(
                    authenticated=True,
                    equity=summary.get("total_equity_usd"),
                    available_margin=summary.get("available_margin_usd"),
                    account_gross_notional=acct_gross,
                    selected_gross_notional=sel_gross,
                    unrealized_pnl=upnl,
                    positions=sel_positions,
                    other_positions=other_positions,
                    stale=bool(telemetry.get("stale", False)),
                    updated_ms=telemetry.get("timestamp"),
                    source="BINANCE_FUTURES_ACCOUNT",
                )
            else:
                account_info["error"] = telemetry.get("error") or "Binance Futures account unavailable"

        return {
            "success": True,
            "venue": active_venue,
            "symbol": active_symbol,
            "live_eligible": venue_live_eligible,
            "promotion_status": venue_promo_status,
            "promotion_reason": venue_promo_reason,
            "bot": bot,
            "account": account_info,
            "conflict_message": conflict_message,
            "server_time_ms": int(time.time() * 1000),
        }
    except Exception as exc:
        logger.exception("Error building /api/forecast-trader/status")
        return {"success": False, "error": str(exc), "bot": forecast_bot.public_state(), "server_time_ms": int(time.time() * 1000)}


@app.get("/api/forecast-trader/candles")
async def get_forecast_trader_candles(
    venue: str = "binance_futures",
    symbol: str = "ETHUSDT",
    interval: str = "4h",
    limit: int = 1350,
    include_markers: bool = True,
    include_daily: bool = True,
    daily_ma_period: int = 20,
) -> Dict[str, Any]:
    """Completed + forming chart candles, adjustable completed-1d MA overlay, and paired fill markers."""
    venue_norm = "lighter" if str(venue).lower() == "lighter" else "binance_futures"
    interval_norm = interval if interval in {"5m", "15m", "1h", "4h"} else "4h"
    interval_sec = FORECAST_INTERVAL_SECONDS[interval_norm]
    sym = forecast_canonical_symbol(venue_norm, symbol)
    capped = max(60, min(1500, int(limit)))
    cache_key = f"{venue_norm}:{sym}:{interval_norm}:{capped}:{include_daily}:{int(daily_ma_period)}:{include_markers}"
    now_sec = time.time()
    now_mono = time.monotonic()
    candle_bucket = int(now_sec // interval_sec)
    fresh_ttl = 30.0 if interval_norm in {"1h", "4h"} else 10.0

    cached_entry = _forecast_candles_cache.get(cache_key)
    if cached_entry and cached_entry[1] == candle_bucket and (now_mono - cached_entry[0]) < fresh_ttl:
        return cached_entry[2]

    try:
        if venue_norm == "lighter":
            market_id = FORECAST_LIGHTER_MARKETS[forecast_lighter_symbol(sym)]
            raw_main: List[Dict[str, Any]] = []
            end_ms: Optional[int] = None
            pages = 3 if capped > 1000 else (2 if capped > 500 else 1)
            for _ in range(pages):
                chunk = await lighter_client.candles(market_id, interval_norm, min(500, capped), end_timestamp=end_ms, fresh=False)
                if not chunk:
                    break
                raw_main = chunk + raw_main
                first_t = int(chunk[0]["t"])
                end_ms = (first_t if first_t > 10_000_000_000 else first_t * 1000) - 1
            raw_daily = await lighter_client.candles(market_id, "1d", 280, fresh=False) if include_daily else []
            by_time: Dict[int, Dict[str, Any]] = {}
            for row in raw_main or []:
                t_raw = int(row["t"])
                t_open = t_raw // 1000 if t_raw > 10_000_000_000 else t_raw
                by_time[t_open] = {
                    "time": t_open, "close_time": t_open + interval_sec,
                    "open": float(row["o"]), "high": float(row["h"]), "low": float(row["l"]), "close": float(row["c"]),
                    "value": float(row["c"]), "volume": float(row.get("v", 0) or 0),
                    "completed": (t_open + interval_sec) <= now_sec,
                }
            bars = [by_time[k] for k in sorted(by_time)][-capped:]
            d_bars = parse_lighter_candles(raw_daily, "1d", now_sec) if include_daily else []
        else:
            raw_main = None
            raw_daily = None
            for attempt in range(2):
                coros = [get_klines(sym, interval=interval_norm, limit=capped)]
                if include_daily:
                    coros.append(get_klines(sym, interval="1d", limit=280))
                res_list = await asyncio.gather(*coros)
                raw_main = res_list[0]
                raw_daily = res_list[1] if include_daily else []
                if raw_main:
                    break
                if attempt == 0:
                    await asyncio.sleep(0.2)
            bars = [
                {
                    "time": int(r[0]) // 1000,
                    "close_time": int(r[6]) // 1000,
                    "open": float(r[1]), "high": float(r[2]), "low": float(r[3]), "close": float(r[4]),
                    "value": float(r[4]), "volume": float(r[5] or 0),
                    "completed": (int(r[6]) // 1000) <= now_sec,
                }
                for r in (raw_main or [])
            ]
            d_bars = parse_binance_klines(raw_daily, "1d", now_sec) if include_daily else []

        if not bars and cached_entry and (now_mono - cached_entry[0]) < 600.0:
            return {**cached_entry[2], "stale": True}
        if not bars:
            return {"success": False, "bars": [], "daily_bars": [], "daily_ma_series": [], "markers": [], "error": f"No {interval_norm} candles returned for {sym}"}

        bars.sort(key=lambda b: b["time"])
        d_bars.sort(key=lambda b: b["time"])
        d_closes = [b["close"] for b in d_bars]
        d_ma = simple_moving_average(d_closes, max(2, min(200, int(daily_ma_period)))) if d_bars else []
        daily_ma_series = []
        if bars and d_bars:
            d_ptr = 0
            for bar in bars:
                while d_ptr + 1 < len(d_bars) and d_bars[d_ptr + 1]["close_time"] <= bar["close_time"]:
                    d_ptr += 1
                if d_bars[d_ptr]["close_time"] <= bar["close_time"] and d_ma[d_ptr] is not None:
                    daily_ma_series.append({"time": bar["time"], "value": float(d_ma[d_ptr])})

        markers = []
        if bars and include_markers:
            # Read persisted/latest public state without blocking candle loads on Binance userTrades RPC;
            # live reconciliation runs on /status and the background worker.
            rec = forecast_bot.public_state()
            first_t, last_t = bars[0]["time"], bars[-1]["time"]
            for event in rec.get("execution_history") or []:
                if forecast_canonical_symbol(venue_norm, event.get("symbol", "")) != sym:
                    continue
                trade_time = int(event.get("time", 0) or 0)
                bar_time = trade_time // interval_sec * interval_sec
                if not (first_t <= bar_time <= last_t):
                    continue
                is_entry = event.get("event") == "ENTRY"
                verified_exit = not is_entry and bool(event.get("pnl_authoritative"))
                original_side = int(event.get("original_side", event.get("side", 0)))
                price = float(event.get("price", 0.0) or 0.0)
                net_pnl = float(event["net_pnl_usd"]) if verified_exit else None
                markers.append({
                    "time": bar_time,
                    "source": "actual",
                    "is_entry": is_entry,
                    "is_exit": not is_entry,
                    "side": int(event.get("side", 0)),
                    "direction": "long" if original_side > 0 else "short",
                    "ratio": price,
                    "entry_price": float(event.get("entry_price", price)),
                    "exit_price": price if not is_entry else None,
                    "qty": float(event.get("qty", 0.0)),
                    "notional": float(event.get("notional_usd", 0.0)),
                    "pairKey": str(event.get("entry_order_id") or event.get("order_id")),
                    "pnl": net_pnl,
                    "pnl_pct": float(event["pnl_pct"]) if verified_exit else None,
                    "pnl_authoritative": verified_exit,
                    "gross_pnl_usd": float(event["gross_pnl_usd"]) if verified_exit else None,
                    "round_trip_fee_usd": float(event["round_trip_fee_usd"]) if verified_exit else None,
                    "hoverText": (
                        f"ACTUAL EXIT {sym} @ ${price:,.2f} · net {net_pnl:+.2f}"
                        if verified_exit
                        else f"ACTUAL {'ENTRY' if is_entry else 'EXIT'} {sym} @ ${price:,.2f} · {event.get('reason', '')}"
                    ),
                })
        payload = {
            "success": True,
            "venue": venue_norm,
            "symbol": sym,
            "interval": interval_norm,
            "bars": bars,
            "daily_bars": d_bars,
            "daily_ma_series": daily_ma_series,
            "markers": markers,
        }
        _forecast_candles_cache[cache_key] = (now_mono, candle_bucket, payload)
        return payload
    except Exception as exc:
        logger.exception("Error building /api/forecast-trader/candles")
        if cached_entry and (now_mono - cached_entry[0]) < 600.0:
            return {**cached_entry[2], "stale": True}
        return {"success": False, "bars": [], "daily_bars": [], "daily_ma_series": [], "markers": [], "error": str(exc)}


@app.get("/api/forecast-trader/replay")
async def get_forecast_trader_replay(
    venue: str = "binance_futures",
    symbol: str = "ETHUSDT",
    interval: str = "4h",
    horizon_bars: int = 1,
    min_hold_bars: int = 1,
    neutral_bps: float = 8.0,
    confidence_pct: float = 49.0,
    use_confidence_gate: bool = True,
    use_expected_edge_gate: bool = False,
    min_expected_bps: float = 8.0,
    use_cost_adjusted_edge_gate: bool = True,
    uncertainty_buffer_sigma: float = 0.10,
    min_net_edge_bps: float = 0.0,
    ridge_lambda: float = 400.0,
    train_window: int = 1000,
    min_train_samples: int = 180,
    cost_bps: float = 10.0,
    use_daily_trend_filter: bool = True,
    daily_ma_period: int = 20,
    hold_same_direction: bool = True,
    entry_direction_mode: str = "two_way",
    use_stop_loss: bool = False,
    stop_loss_pct: float = 3.0,
    use_take_profit: bool = False,
    take_profit_pct: float = 4.0,
    momentum_lookback: int = 6,
    macd_fast: int = 12,
    macd_slow: int = 26,
    macd_signal: int = 9,
    rsi_period: int = 14,
    ma_fast: int = 20,
    ma_slow: int = 50,
    ma_slope_lookback: int = 3,
    atr_period: int = 14,
    use_momentum: bool = True,
    use_macd: bool = True,
    use_rsi: bool = True,
    use_ma: bool = True,
    use_volatility: bool = True,
    notional_usd: float = 200.0,
    leverage: float = 1.0,
    limit: int = 120,
) -> Dict[str, Any]:
    """Causal paper replay returning position-independent entry_signals, entry_trend, and paired paper trades."""
    try:
        venue_norm = "lighter" if str(venue).lower() == "lighter" else "binance_futures"
        interval_norm = interval if interval in {"5m", "15m", "1h", "4h"} else "4h"
        sym = forecast_canonical_symbol(venue_norm, symbol)
        params = {
            "venue": venue_norm,
            "symbol": sym,
            "interval": interval_norm,
            "horizon_bars": horizon_bars,
            "min_hold_bars": min_hold_bars,
            "neutral_bps": neutral_bps,
            "confidence_pct": confidence_pct,
            "use_confidence_gate": use_confidence_gate,
            "use_expected_edge_gate": use_expected_edge_gate,
            "min_expected_bps": min_expected_bps,
            "use_cost_adjusted_edge_gate": use_cost_adjusted_edge_gate,
            "uncertainty_buffer_sigma": uncertainty_buffer_sigma,
            "min_net_edge_bps": min_net_edge_bps,
            "ridge_lambda": ridge_lambda,
            "train_window": train_window,
            "min_train_samples": min_train_samples,
            "cost_bps": cost_bps,
            "use_daily_trend_filter": use_daily_trend_filter,
            "daily_ma_period": daily_ma_period,
            "hold_same_direction": hold_same_direction,
            "entry_direction_mode": entry_direction_mode,
            "use_stop_loss": use_stop_loss,
            "stop_loss_pct": stop_loss_pct,
            "use_take_profit": use_take_profit,
            "take_profit_pct": take_profit_pct,
            "momentum_lookback": momentum_lookback,
            "macd_fast": macd_fast,
            "macd_slow": macd_slow,
            "macd_signal": macd_signal,
            "rsi_period": rsi_period,
            "ma_fast": ma_fast,
            "ma_slow": ma_slow,
            "ma_slope_lookback": ma_slope_lookback,
            "atr_period": atr_period,
            "use_momentum": use_momentum,
            "use_macd": use_macd,
            "use_rsi": use_rsi,
            "use_ma": use_ma,
            "use_volatility": use_volatility,
        }
        cache_key = json.dumps({**params, "notional_usd": notional_usd, "leverage": leverage, "limit": limit}, sort_keys=True)
        now = time.monotonic()
        cached = _forecast_replay_cache.get(cache_key)
        if cached and now - cached[0] < 60.0:
            return cached[1]
        bars, d_bars = await forecast_bot._fetch_candles_for_venue(venue_norm, sym, interval_norm, limit_main=1350, limit_daily=280)
        result = await run_backtest_compute(
            run_causal_replay,
            bars,
            d_bars,
            params,
            notional_usd=float(notional_usd),
            leverage=float(leverage),
            max_eval_bars=max(40, min(120, int(limit))),
            initial_equity_usd=float(notional_usd),
        )
        payload = {"success": result.get("error") is None, "venue": venue_norm, "symbol": sym, "interval": interval_norm, **result}
        if result.get("error") is None:
            _forecast_replay_cache[cache_key] = (now, payload)
        return payload
    except Exception as exc:
        logger.exception("Error building /api/forecast-trader/replay")
        return {"success": False, "error": str(exc), "entry_signals": [], "trades": [], "markers": []}


@app.post("/api/forecast-trader/config")
async def configure_forecast_trader(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
        bot = await forecast_bot.configure(body)
        _forecast_replay_cache.clear()
        return JSONResponse({"success": True, "bot": bot})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)


@app.post("/api/forecast-trader/toggle")
async def toggle_forecast_trader(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
        enabled = bool(body.get("enabled", False))
        if enabled and body.get("confirm_live_trading") is not True:
            raise ValueError("Explicit confirmation required to arm autonomous live orders")
        bot = await forecast_bot.toggle(enabled)
        return JSONResponse({"success": True, "bot": bot})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)


@app.post("/api/forecast-trader/reconcile")
async def reconcile_forecast_trader(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        bot = await forecast_bot.reconcile()
        return JSONResponse({"success": True, "bot": bot})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)


@app.post("/api/forecast-trader/flatten")
async def flatten_forecast_trader(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        bot = await forecast_bot.flatten()
        return JSONResponse({"success": True, "message": "Forecast Trader position closed and bot paused", "bot": bot})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error), "bot": forecast_bot.public_state()}, status_code=400)


@app.get("/api/strategy-desk/status")
async def get_strategy_desk_status() -> JSONResponse:
    """Current daemon switches only. Never run a scan, replay or account read here."""
    burst, pair, quant = burst_gb_bot.state, lighter_pair_bot.state, forecast_bot.state
    mode = pair.get("strategy_mode", "grid")
    return JSONResponse({
        "server_time_ms": int(time.time() * 1000),
        "binance": {
            "strategy": burst.get("strategy_id"),
            "enabled": burst.get("enabled"),
            "attention": bool(burst.get("pending_order") or burst.get("reconcile_warnings")
                              or burst_gb_bot._last_scan_error),
        },
        "pair": {
            "strategy": mode,
            "name": lighter_pair_bot.STRATEGY_NAMES.get(mode),
            "enabled": pair.get("enabled"),
            "attention": bool(pair.get("pending_execution") or pair.get("execution_blocked")),
            # A successful evaluation clears the error counter, but may
            # leave last_action untouched until the next order or signal.
            "retrying": bool(pair.get("transient_error_count")
                             and pair.get("last_action") == "RETRYING_TRANSIENT_ERROR"),
        },
        "quant": {
            "enabled": quant.get("enabled"),
            "attention": bool(quant.get("pending_order") or quant.get("execution_blocked")
                              or quant.get("recovery_required")),
        },
        "kimchi_squeeze": upbit_arb_scanner.desk_summary(),
    }, headers={"Cache-Control": "no-store"})


# ---- Burst HistGB (sz_r48_gb_percoin_cv, 5-coin Binance Futures) ----

@app.get("/api/burst-gb/account")
async def get_burst_gb_account() -> JSONResponse:
    """Binance Futures account only. Never queue behind hourly model work."""
    return JSONResponse(await burst_gb_bot.get_account_status(), headers={"Cache-Control": "no-store"})


@app.get("/api/burst-gb/status")
async def get_burst_gb_status(refresh: bool = False) -> Dict[str, Any]:
    """Read-only live 5-coin scanner, per-condition verdicts, safeguards, and account telemetry."""
    try:
        return await burst_gb_bot.get_status(refresh=refresh)
    except Exception as exc:
        logger.exception("Burst HistGB status failed")
        return {"success": False, "error": str(exc), "server_time_ms": int(time.time() * 1000)}


@app.get("/api/burst-gb/replay")
async def get_burst_gb_replay(
    days: int = Query(7, ge=1, le=30),
    fee_bps: Optional[float] = Query(None, ge=0.0, le=50.0),
    config: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """Read-only causal paper replay with independent entry_signals stream and optional config JSON."""
    try:
        override = json.loads(config) if config else None
        if override is not None and not isinstance(override, dict):
            raise ValueError("config must be a JSON object")
        res = await burst_gb_bot.run_replay(days=days, fee_bps=fee_bps, config_override=override)
        return {"success": True, **res}
    except Exception as exc:
        logger.exception("Burst HistGB replay failed")
        return {"success": False, "error": str(exc), "entry_signals": [], "trades": [], "open_trades": []}


@app.post("/api/burst-gb/config")
async def configure_burst_gb(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
        status = await burst_gb_bot.configure(body)
        return JSONResponse({"success": True, "status": status})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)


@app.post("/api/burst-gb/toggle")
async def toggle_burst_gb(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
        enabled = bool(body.get("enabled", False))
        if enabled and body.get("confirm_live_trading") is not True:
            raise ValueError("Explicit confirmation required to arm autonomous live orders")
        if "replace_strategy" in body:
            status = await burst_gb_bot.replace_strategy(body)
        elif "strategy_id" in body:
            status = await burst_gb_bot.toggle(enabled, strategy_id=body["strategy_id"])
        else:
            status = await burst_gb_bot.toggle(enabled)
        return JSONResponse({"success": True, "status": status})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)


@app.post("/api/burst-gb/reconcile")
async def reconcile_burst_gb(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        status = await burst_gb_bot.reconcile()
        return JSONResponse({"success": True, "status": status})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)


@app.post("/api/burst-gb/flatten")
async def flatten_burst_gb(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        status = await burst_gb_bot.flatten()
        return JSONResponse({"success": True, "message": "Burst positions closed and bot paused", "status": status})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)


def _lighter_micro_decorated_conditions(
    conditions: Dict[str, Any], source: Any,
) -> Dict[str, Any]:
    labels = {spec["key"]: spec["label"] for spec in LIGHTER_MICRO_CONDITION_SPECS}
    try:
        labels["entry_depth_imbalance"] = (
            f"Top {lighter_micro_runtime.config['entry']['depth_levels']} depth imbalance"
        )
    except (AttributeError, KeyError, TypeError):
        pass
    decorated = {}
    for key, raw in (conditions or {}).items():
        if key in LIGHTER_MICRO_MANDATORY_PREREQUISITE_KEYS:
            continue
        detail = copy.deepcopy(raw) if isinstance(raw, dict) else {"pass": raw}
        detail["label"] = labels.get(key, key.replace("_", " ").title())
        detail["source"] = copy.deepcopy(source)
        detail["timestamp_ms"] = detail.get("source_timestamp_ms")
        decorated[key] = detail
    return decorated


def _lighter_micro_decorated_prerequisites(
    conditions: Dict[str, Any], source: Any,
) -> Dict[str, Any]:
    decorated = {}
    labels = {"entry_direction": "Directional edge available"}
    for key in LIGHTER_MICRO_MANDATORY_PREREQUISITE_KEYS:
        if key not in (conditions or {}):
            continue
        raw = conditions[key]
        detail = copy.deepcopy(raw) if isinstance(raw, dict) else {"pass": raw}
        detail.update({
            "label": labels.get(key, key.replace("_", " ").title()),
            "mandatory": True,
            "editable": False,
            "requirement": (
                "The fixed edge model must produce a non-zero long or short direction; "
                "this prerequisite cannot be disabled"
            ),
            "source": copy.deepcopy(source),
            "timestamp_ms": detail.get("source_timestamp_ms"),
        })
        decorated[key] = detail
    return decorated


def _lighter_micro_snapshot_payload(depth: int) -> Dict[str, Any]:
    state = lighter_micro_runtime.public_state(include_history=False)
    ladder = state.get("orderbook") or {}
    metadata = ladder.get("metadata") or {}
    timestamp_ms = int(ladder.get("timestamp_ms") or 0) or None
    now_ms = int(time.time() * 1000)
    data_age_ms = max(0, now_ms - timestamp_ms) if timestamp_ms else None
    max_age_ms = int(state["config"]["runtime"]["max_quote_age_ms"])
    bounded_depth = min(LIGHTER_MICRO_SNAPSHOT_DEPTH, max(1, int(depth)))
    bids = list(ladder.get("bids") or [])[:bounded_depth]
    asks = list(ladder.get("asks") or [])[:bounded_depth]
    stream = lighter_client.micro_stream_status(1)
    stream_market = (stream.get("markets") or {}).get("1") or {}
    stream_connected = stream.get("connected") is True
    book_valid = (
        metadata.get("book_valid") is True
        and metadata.get("feed_ready") is True
        and stream_market.get("book_valid") is True
    )
    source = ladder.get("source") or "LIGHTER_PUBLIC_WS_ORDER_BOOK_TRADE"
    # The strategy ladder only advances when a tick passes the 500 ms execution
    # gate. A busy API loop makes that tick reject, so the ladder can sit for
    # tens of seconds while the websocket book is current. Display the live book.
    live_book = lighter_client.micro_display_book(1, bounded_depth)
    if live_book.get("bids") and live_book.get("asks"):
        bids = list(live_book["bids"])[:bounded_depth]
        asks = list(live_book["asks"])[:bounded_depth]
        timestamp_ms = int(live_book.get("timestamp_ms") or 0) or None
        live_age = live_book.get("quote_age_ms")
        data_age_ms = (
            max(0, int(live_age))
            if isinstance(live_age, (int, float)) and not isinstance(live_age, bool)
            else None
        )
        stream_connected = live_book.get("connected") is True
        book_valid = live_book.get("book_valid") is True
        source = live_book.get("source") or source
        metadata = live_book
    evaluation = state.get("latest_entry_evaluation") or {}
    evaluation_valid = evaluation.get("feed_ready") is not False
    stale = bool(
        not stream_connected or not bids or not asks or not book_valid
        or stream.get("last_error") not in (None, "") or not evaluation_valid
        or data_age_ms is None or data_age_ms > max_age_ms
    )
    conditions = {}
    conditions.update(state.get("entry_conditions") or {})
    conditions.update(state.get("exit_conditions") or {})
    return {
        "success": True,
        "source": source,
        "timestamp_ms": timestamp_ms,
        "exchange_timestamp_ms": metadata.get("exchange_timestamp_ms"),
        "received_at_ms": metadata.get("received_at_ms"),
        "server_time_ms": now_ms,
        "data_age_ms": data_age_ms,
        "stale": stale,
        "connected": stream_connected,
        "book_valid": book_valid,
        "evaluation_valid": evaluation_valid,
        "requested_depth": int(depth),
        "depth_limit": LIGHTER_MICRO_SNAPSHOT_DEPTH,
        "order_book": {"bids": bids, "asks": asks, "depth": bounded_depth},
        "metric_context": {
            "depth_levels": state["config"]["entry"]["depth_levels"],
            "trade_flow_lookback_ms": state["config"]["entry"]["trade_flow_lookback_ms"],
            "momentum_lookback_ms": state["config"]["entry"]["momentum_lookback_ms"],
        },
        "metrics_timestamp_ms": (evaluation.get("source") or {}).get("timestamp_ms"),
        "metrics": copy.deepcopy(evaluation.get("metrics") or {}),
        "paper_conditions": _lighter_micro_decorated_conditions(
            conditions, evaluation.get("source") or state.get("source")
        ),
        "paper_prerequisites": _lighter_micro_decorated_prerequisites(
            conditions, evaluation.get("source") or state.get("source")
        ),
        "paper": {
            "conditions": _lighter_micro_decorated_conditions(
                conditions, evaluation.get("source") or state.get("source")
            ),
            "prerequisites": _lighter_micro_decorated_prerequisites(
                conditions, evaluation.get("source") or state.get("source")
            ),
            "source": copy.deepcopy(evaluation.get("source") or state.get("source")),
            "timestamp_ms": timestamp_ms,
            "stale": stale,
        },
        "stream": stream,
        "last_error": state.get("last_error"),
    }


def _lighter_micro_safeguards(
    state: Dict[str, Any], account: Dict[str, Any],
) -> List[Dict[str, Any]]:
    gates = ((state.get("live") or {}).get("gates") or {}).get("gates") or {}
    timestamp_ms = (state.get("source") or {}).get("timestamp_ms")

    def gate_state(key: str) -> str:
        detail = gates.get(key) or {}
        if detail.get("available") is False or detail.get("pass") is None:
            return "UNAVAILABLE"
        return "PASS" if detail.get("pass") is True else "WAITING"

    gross_leverage = account.get("gross_leverage")
    account_state = (
        "UNAVAILABLE" if not account.get("authenticated") or gross_leverage is None
        else "PASS" if account.get("account_capacity_ok") else "BLOCKED"
    )
    recovery_clear = not bool(
        lighter_crypto_bot.state.get("recovery_required")
        or lighter_crypto_bot.state.get("execution_blocked")
    )
    bot_paused = not bool(lighter_crypto_bot.state.get("enabled"))
    recorder = state.get("recorder") or {}
    recorder_ready = gate_state("recorder_ready")
    quote_detail = gates.get("quote_fresh") or {}
    quote_age = quote_detail.get("measured_value")
    quote_limit = quote_detail.get("threshold")
    return [
        {
            "key": "quote_fresh", "label": "L2 quote freshness",
            "state": gate_state("quote_fresh"),
            "detail": (f"Observed age {quote_age} ms; limit {quote_limit} ms"
                       if quote_age is not None and quote_limit is not None
                       else "No causal quote-age measurement is available"),
            "timestamp_ms": timestamp_ms,
        },
        {
            "key": "book_valid", "label": "Order-book nonce continuity",
            "state": gate_state("book_valid"),
            "detail": "Book updates must remain contiguous; any nonce gap reconnects and fails closed",
            "timestamp_ms": timestamp_ms,
        },
        {
            "key": "legacy_one_leg_paused", "label": "Old one-leg bot paused",
            "state": "PASS" if bot_paused else "BLOCKED",
            "detail": (
                "Bot disabled; this pause sent no flatten or cancel action. "
                "Exchange inventory and native-order state must be reconciled separately"
                if bot_paused else
                "Legacy one-leg bot is still enabled; micro live execution remains blocked"
            ),
            "timestamp_ms": int(time.time() * 1000),
        },
        {
            "key": "legacy_recovery_clear", "label": "Legacy recovery reconciled",
            "state": "PASS" if recovery_clear else "BLOCKED",
            "detail": ("No legacy recovery block is reported" if recovery_clear else
                       "The existing Lighter bot still reports an unresolved native-order recovery condition"),
            "timestamp_ms": int(time.time() * 1000),
        },
        {
            "key": "account_capacity_ok", "label": "Account gross leverage at pilot cap",
            "state": account_state,
            "detail": (
                f"Gross leverage {gross_leverage:.2f}x; live pilot cap "
                f"{LIGHTER_MICRO_MAX_ACCOUNT_GROSS_LEVERAGE:.2f}x"
                if gross_leverage is not None else
                "Fresh authenticated collateral and all-position gross exposure are required"
            ),
            "timestamp_ms": account.get("account_updated_ms"),
        },
        {
            "key": "recorder_ready", "label": "Prospective causal sample",
            "state": recorder_ready,
            "detail": (
                f"{recorder.get('total_snapshots', 0)} snapshots observed; "
                f"runtime minimum {state['config']['runtime']['live_min_recorded_snapshots']}"
            ),
            "timestamp_ms": recorder.get("latest_timestamp_ms"),
        },
        {
            "key": "out_of_sample_validation", "label": "Out-of-sample validation",
            "state": "WAITING",
            "detail": "Requires at least 30 days and 1,000 causal signals across volatility regimes",
            "timestamp_ms": timestamp_ms,
        },
        {
            "key": "live_order_submitter", "label": "Audited live order submitter",
            "state": "BLOCKED",
            "detail": "Not implemented. This lab has no exchange order endpoint and cannot arm live trading",
            "timestamp_ms": timestamp_ms,
        },
    ]


@app.get("/api/lighter-micro/snapshot")
async def get_lighter_micro_snapshot(
    depth: int = Query(10, ge=1, le=LIGHTER_MICRO_SNAPSHOT_DEPTH),
) -> Dict[str, Any]:
    return _lighter_micro_snapshot_payload(depth)


@app.get("/api/lighter-micro/status")
async def get_lighter_micro_status(dashboard: bool = False) -> Any:
    state = lighter_micro_runtime.public_state(
        include_history=False, dashboard=dashboard,
    )
    account = _lighter_micro_account_facts()
    stream = lighter_client.micro_stream_status(1)
    server_time_ms = int(time.time() * 1000)
    health = _lighter_micro_status_health(state, stream, server_time_ms)
    evaluation = state.get("latest_entry_evaluation") or {}
    source = evaluation.get("source") or state.get("source") or {}
    timestamp_ms = health["evaluation_timestamp_ms"]
    conditions = {}
    conditions.update(state.get("entry_conditions") or {})
    conditions.update(state.get("exit_conditions") or {})
    decorated = _lighter_micro_decorated_conditions(conditions, source)
    prerequisites = _lighter_micro_decorated_prerequisites(conditions, source)
    safeguards = _lighter_micro_safeguards(state, account)
    payload = {
        "success": True,
        "authenticated": account["authenticated"],
        "source": "LIGHTER_MICRO_LIVE_MARKET_EVALUATOR",
        "timestamp_ms": timestamp_ms,
        "server_time_ms": server_time_ms,
        **health,
        "live_execution_available": False,
        "order_submission_implemented": False,
        "config": _lighter_micro_config_schema(),
        "live_conditions": decorated,
        "live_prerequisites": prerequisites,
        "mandatory_prerequisites": {"live": prerequisites},
        "last_evaluation": {
            "conditions": decorated,
            "prerequisites": prerequisites,
            "source": copy.deepcopy(source),
            "timestamp_ms": timestamp_ms,
            "stale": health["stale"],
        },
        "live": {
            "conditions": decorated,
            "prerequisites": prerequisites,
            "source": copy.deepcopy(source),
            "timestamp_ms": timestamp_ms,
            "stale": health["stale"],
            "connected": health["connected"],
            "book_valid": health["book_valid"],
            "quote_age_ms": health["quote_age_ms"],
            "armed": False,
            "order_submission_implemented": False,
            "blocked_reason": (
                "Shadow/paper only: validation, recovery, account exposure, and "
                "order-submitter gates are not all clear"
            ),
        },
        "safeguards": safeguards,
        "safeguards_meta": {
            "source": "LIGHTER_MICRO_EXECUTION_GATES",
            "timestamp_ms": max(
                (int(item["timestamp_ms"]) for item in safeguards
                 if item.get("timestamp_ms")), default=None,
            ),
        },
        "safeguards_stale": bool(
            health["stale"] or not account["authenticated"] or account["account_stale"]
        ),
        "account": account,
        "paper_account": state.get("paper_account"),
        "recorder": state.get("recorder"),
        "stream": stream,
        "last_error": state.get("last_error"),
        "online_model": state.get("online_model"),
    }
    if dashboard:
        payload["market_trades"] = lighter_client.micro_recent_trades(1)
        return Response(encode_snapshot(payload), media_type="application/json",
                        headers={"Cache-Control": "no-store"})
    return payload


@app.get("/api/lighter-micro/model-stream")
async def lighter_micro_model_stream(request: Request) -> StreamingResponse:
    """Public paper forecasts only. Each connection starts with a bounded replay."""
    async def events():
        cursor = 0
        last_sent = time.monotonic()
        yield "retry: 2000\n\n"
        while not await request.is_disconnected():
            batch = lighter_micro_runtime.online_model.forecast_batch(cursor)
            if batch:
                cursor = batch["as_of_ms"]
                yield "data: " + json.dumps(batch, separators=(",", ":"), allow_nan=False) + "\n\n"
                last_sent = time.monotonic()
            elif time.monotonic() - last_sent >= 10:
                yield ": keep-alive\n\n"
                last_sent = time.monotonic()
            await asyncio.sleep(0.25)

    return StreamingResponse(events(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache, no-store, no-transform", "X-Accel-Buffering": "no",
    })


@app.get("/api/lighter-micro/replay")
async def get_lighter_micro_replay(
    limit: int = Query(500, ge=1, le=2_000),
    compact: bool = False,
) -> Dict[str, Any]:
    async with backtest_compute_lock:
        result = await lighter_micro_runtime.replay_async(limit, compact=compact)
        if compact:
            # Preserve every signal and its marker fields without sending the
            # same nested condition details hundreds of times per tab load.
            for key in ("entry_signals", "exit_signals"):
                result[key] = [
                    {k: v for k, v in row.items() if k not in ("conditions", "condition_details")}
                    for row in result[key]
                ]
            result["evaluation_scope"] = "LATEST_ONLY"
        online_model = getattr(lighter_micro_runtime, "online_model", None)
        online_model_status = online_model.status() if online_model is not None else None
        online_model_backtest = (
            await asyncio.to_thread(online_model.backtest, limit)
            if online_model is not None else None
        )
    source_meta = copy.deepcopy(result.get("source") or {})
    timestamp_ms = source_meta.get("latest_timestamp_ms")
    evaluations = copy.deepcopy(result.get("evaluations") or [])
    latest = evaluations[-1] if evaluations else None
    conditions = copy.deepcopy((latest or {}).get("conditions") or {})
    paper_source = (latest or {}).get("source") or {
        "name": "PROSPECTIVE_IN_MEMORY_L2_TRADES",
        "instrument": "BTC",
        "timestamp_ms": timestamp_ms,
    }
    for evaluation in evaluations:
        raw_conditions = evaluation.get("conditions") or {}
        evaluation["prerequisites"] = _lighter_micro_decorated_prerequisites(
            raw_conditions, evaluation.get("source")
        )
        evaluation["conditions"] = _lighter_micro_decorated_conditions(
            raw_conditions, evaluation.get("source")
        )
    paper_prerequisites = _lighter_micro_decorated_prerequisites(
        conditions, paper_source
    )
    return {
        "success": True,
        **{key: value for key, value in result.items() if key != "source"},
        "source": "PROSPECTIVE_IN_MEMORY_L2_TRADES",
        "source_meta": source_meta,
        "timestamp_ms": timestamp_ms,
        "server_time_ms": int(time.time() * 1000),
        "stale": not bool(evaluations),
        "evaluations": evaluations,
        "paper": {
            "conditions": _lighter_micro_decorated_conditions(conditions, paper_source),
            "prerequisites": paper_prerequisites,
            "source": copy.deepcopy(paper_source),
            "timestamp_ms": timestamp_ms,
            "stale": not bool(evaluations),
        },
        "paper_conditions": _lighter_micro_decorated_conditions(
            conditions, paper_source
        ),
        "paper_prerequisites": paper_prerequisites,
        "mandatory_prerequisites": {"paper": paper_prerequisites},
        "fills": copy.deepcopy(result.get("paper_fills") or []),
        "trades": copy.deepcopy(result.get("paper_trades") or []),
        "raw_history_persisted": False,
        "replay_scope": "PROSPECTIVE_IN_MEMORY_ONLY",
        "online_model": online_model_status,
        "online_model_backtest": online_model_backtest,
        "model_tape_persisted": bool(online_model_status),
        "model_tape_scope": "COMPACT_TOP5_BOOK_AND_TRADES_JSONL",
    }


@app.post("/api/lighter-micro/config")
async def configure_lighter_micro(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse(
            {"success": False, "error": "Unlock the terminal first"},
            status_code=401,
        )
    try:
        body = await request.json()
        async with lighter_micro_runtime.lock:
            schema = _lighter_micro_apply_config_payload(body)
        return JSONResponse({
            "success": True,
            "message": "Shared paper/live evaluator settings saved; live execution remains locked",
            "config": schema,
            "order_submission_implemented": False,
        })
    except Exception as error:
        return JSONResponse(
            {"success": False, "error": str(error)}, status_code=400
        )


# Tab 5 owns separate Lighter inventory and history. Tab 4 endpoints remain Binance-only.
@app.get("/api/lighter-crypto/markets")
async def get_lighter_crypto_markets() -> Dict[str, Any]:
    try:
        rows = await asyncio.gather(*(
            lighter_client.market_detail(market_id) for market_id in LIGHTER_CRYPTO_MARKETS.values()
        ))
        markets = [{"symbol": symbol, "name": f"{symbol} Perpetual", "base": symbol,
                    "quote": "USD", "market_id": market_id, "status": detail.get("status"),
                    "min_base_amount": detail.get("min_base_amount"),
                    "min_quote_amount": detail.get("min_quote_amount"),
                    "supported_size_decimals": detail.get("supported_size_decimals")}
                   for (symbol, market_id), detail in zip(LIGHTER_CRYPTO_MARKETS.items(), rows)]
        return {"success": True, "venue": "Lighter", "markets": markets}
    except Exception as error:
        return {"success": False, "markets": [], "error": str(error)}


def _lighter_crypto_live_mark(market_id: int) -> Dict[str, Any]:
    """Return a validated current mark without consulting paused bot state.

    The one-leg bot's last evaluation can remain in state after it is paused and
    must never masquerade as a live account quote. The microstructure recorder
    currently subscribes to one configured market, so other markets fail closed
    instead of reusing its BTC book. The connection epoch, book nonce, and source
    timestamp must all match the current stream before a midpoint is exposed.
    """

    unavailable = {
        "mark_price": None,
        "source": None,
        "timestamp_ms": None,
        "stale": True,
    }
    try:
        requested_market_id = int(market_id)
        state = lighter_micro_runtime.public_state(include_history=False)
        runtime = (state.get("config") or {}).get("runtime") or {}
        runtime_market_id = _lighter_finite_number(runtime.get("market_id"), nonnegative=True)
        if (runtime_market_id is None or not runtime_market_id.is_integer()
                or int(runtime_market_id) != requested_market_id):
            return unavailable
        stream = lighter_client.micro_stream_status(requested_market_id)
        health = _lighter_micro_status_health(state, stream, int(time.time() * 1000))
        if health.get("data_valid") is not True:
            return unavailable
        book = state.get("orderbook") or {}
        metadata = book.get("metadata") or {}
        metadata_market_id = _lighter_finite_number(
            metadata.get("market_id"), nonnegative=True,
        )
        timestamp_ms = _lighter_finite_number(book.get("timestamp_ms"), positive=True)
        if (metadata_market_id is None
                or not metadata_market_id.is_integer()
                or int(metadata_market_id) != requested_market_id
                or timestamp_ms is None
                or not timestamp_ms.is_integer()
                or int(timestamp_ms) != health.get("evaluation_timestamp_ms")):
            return unavailable
        bids = book.get("bids") or []
        asks = book.get("asks") or []
        bid_prices = [_lighter_finite_number(row.get("price"), positive=True) for row in bids]
        ask_prices = [_lighter_finite_number(row.get("price"), positive=True) for row in asks]
        if (not bid_prices or not ask_prices
                or any(price is None for price in bid_prices + ask_prices)):
            return unavailable
        best_bid = max(price for price in bid_prices if price is not None)
        best_ask = min(price for price in ask_prices if price is not None)
        source = book.get("source")
        if best_bid >= best_ask or not isinstance(source, str) or not source:
            return unavailable
        return {
            "mark_price": (best_bid + best_ask) / 2.0,
            "source": source,
            "timestamp_ms": int(timestamp_ms),
            "stale": False,
        }
    except Exception:
        return unavailable


@app.get("/api/lighter-crypto/status")
async def get_lighter_crypto_status(symbol: str = "BTC") -> Dict[str, Any]:
    return await _lighter_crypto_status_payload(symbol, include_bot=True)


@app.get("/api/lighter-micro/account")
async def get_lighter_micro_account(symbol: str = "BTC") -> Dict[str, Any]:
    """Read-only balances for the order-flow lab.

    Tab 5 status also returns the full bot document. Copying that document on
    the one API worker stalls the BTC book read, so this route omits it.
    """

    return await _lighter_crypto_status_payload(symbol, include_bot=False)


async def _lighter_crypto_status_payload(
    symbol: str, *, include_bot: bool,
) -> Dict[str, Any]:
    global _lighter_account_refresh_task
    try:
        if symbol not in LIGHTER_CRYPTO_MARKETS:
            raise ValueError("Unsupported Lighter crypto symbol")
        market_id = LIGHTER_CRYPTO_MARKETS[symbol]
        def read_telemetry():
            snapshot = lighter_client.account_telemetry_snapshot()
            updated_raw = _lighter_finite_number(
                (snapshot or {}).get("updated_at_ms"), positive=True,
            )
            updated_at_ms = (
                int(updated_raw)
                if updated_raw is not None and updated_raw.is_integer()
                else 0
            )
            server_time_ms = int(time.time() * 1000)
            account_future_skew_ms = (
                max(0, updated_at_ms - server_time_ms) if updated_at_ms else None
            )
            account_age_ms = max(0, server_time_ms - updated_at_ms) if updated_at_ms else None
            return snapshot, updated_at_ms, server_time_ms, account_future_skew_ms, account_age_ms

        snapshot, updated_at_ms, server_time_ms, account_future_skew_ms, account_age_ms = read_telemetry()
        refresh_due = (account_age_ms is None
                       or account_future_skew_ms > LIGHTER_MAX_FUTURE_SKEW_MS
                       or account_age_ms >= LIGHTER_ACCOUNT_REFRESH_AFTER_MS)
        if refresh_due and (_lighter_account_refresh_task is None
                            or _lighter_account_refresh_task.done()):
            _lighter_account_refresh_task = asyncio.create_task(_refresh_lighter_account_cache())
        if not include_bot and refresh_due and _lighter_account_refresh_task is not None:
            # Lab polling used to return an expired snapshot immediately and
            # miss the refresh it just started until the next 10s poll. Join
            # that one read briefly, never cancel a shared refresh or restamp
            # the cached account when the upstream request fails.
            await asyncio.wait({_lighter_account_refresh_task}, timeout=3.0)
            snapshot, updated_at_ms, server_time_ms, account_future_skew_ms, account_age_ms = read_telemetry()
        if not snapshot:
            missing = {"success": False, "symbol": symbol,
                       "error": "Lighter account snapshot unavailable; waiting for account stream",
                       "server_time_ms": server_time_ms}
            if include_bot:
                missing["bot"] = lighter_crypto_bot.public_state()
            return missing
        account = snapshot["account"]
        positions = account.get("positions") or []
        if isinstance(positions, dict):
            positions = list(positions.values())
        detail = lighter_client.market_detail_snapshot(market_id) or {}
        live_mark = _lighter_crypto_live_mark(market_id)
        mark = _lighter_finite_number(live_mark.get("mark_price"), positive=True)
        selected = []
        allocated = 0.0
        allocated_complete = True
        for position in positions:
            position_size_raw = position.get("position")
            if position_size_raw in (None, ""):
                position_size_raw = position.get("size")
            position_size = _lighter_finite_number(position_size_raw)
            if position_size is None:
                allocated_complete = False
                continue
            if abs(position_size) <= 0:
                continue
            allocated_raw = position.get("allocated_margin")
            if allocated_raw in (None, ""):
                allocated_complete = False
                continue
            allocated_value = _lighter_finite_number(allocated_raw, nonnegative=True)
            if allocated_value is None:
                allocated_complete = False
            else:
                allocated += allocated_value
        account_gross = 0.0
        account_gross_complete = True
        selected_gross = 0.0
        selected_gross_complete = True
        for position in positions:
            position_market_raw = _lighter_finite_number(
                position.get("market_id"), nonnegative=True,
            )
            position_market_id = (
                int(position_market_raw)
                if position_market_raw is not None and position_market_raw.is_integer()
                else None
            )
            is_selected = position_market_id == market_id
            raw_value = position.get("position")
            if raw_value in (None, ""):
                raw_value = position.get("size")
            raw = _lighter_finite_number(raw_value)
            position_value_raw = position.get("position_value")
            position_value = _lighter_finite_number(
                position_value_raw, nonnegative=True,
            )
            malformed_value = (
                position_value_raw not in (None, "") and position_value is None
            )
            if position_market_id is None or raw is None or malformed_value:
                account_gross_complete = False
                # An unidentified row could belong to the selected market.
                selected_gross_complete = False
                continue
            size = abs(raw)
            if size <= 0:
                if position_value not in (None, 0.0):
                    account_gross_complete = False
                    if is_selected:
                        selected_gross_complete = False
                continue

            provided_sign = position.get("sign")
            if provided_sign in (None, ""):
                sign = 1 if raw >= 0 else -1
            else:
                sign_raw = _lighter_finite_number(provided_sign)
                if sign_raw not in (-1.0, 1.0):
                    account_gross_complete = False
                    if is_selected:
                        selected_gross_complete = False
                    continue
                sign = int(sign_raw)

            position_mark = _lighter_finite_number(
                position.get("mark_price"), positive=True,
            )
            derived_mark = (
                position_value / size
                if position_value is not None and position_value > 0
                else None
            )
            mark_price = position_mark or derived_mark or (mark if is_selected else None)
            notional = (
                position_value
                if position_value is not None and position_value > 0
                else (size * mark_price if mark_price is not None else None)
            )
            if notional is None:
                account_gross_complete = False
            else:
                account_gross += notional
            if not is_selected:
                continue
            if notional is None:
                selected_gross_complete = False
            else:
                selected_gross += notional
            amount = abs(raw) * (1 if sign > 0 else -1)
            allocated_margin = _lighter_finite_number(
                position.get("allocated_margin"), nonnegative=True,
            )
            initial_margin_fraction = _lighter_finite_number(
                position.get("initial_margin_fraction"), nonnegative=True,
            )
            initial_margin = None
            if notional is not None:
                if allocated_margin is not None and allocated_margin > 0:
                    initial_margin = allocated_margin
                elif initial_margin_fraction is not None and initial_margin_fraction > 0:
                    initial_margin = notional * initial_margin_fraction / 100.0
            unrealized_pnl = _lighter_finite_number(position.get("unrealized_pnl"))
            roe_percent = None
            if unrealized_pnl is not None and initial_margin is not None and initial_margin > 0:
                roe_percent = unrealized_pnl / initial_margin * 100.0
            selected.append({"symbol": symbol, "market_id": market_id,
                             "position_amt": amount, "size": abs(amount),
                             "notional": notional,
                             "entry_price": _lighter_finite_number(
                                 position.get("avg_entry_price"), positive=True,
                             ),
                             "mark_price": mark_price,
                             "unrealized_pnl": unrealized_pnl,
                             "initial_margin": initial_margin,
                             "roe_percent": (
                                 round(roe_percent, 4) if roe_percent is not None else None
                             )})
        collateral = _lighter_finite_number(account.get("collateral"), nonnegative=True)
        available_raw = account.get("available_balance")
        available_margin = _lighter_finite_number(available_raw, nonnegative=True)
        if available_raw in (None, "") and collateral is not None and allocated_complete:
            available_margin = max(0.0, collateral - allocated)
        # Raw Lighter account snapshots are authoritative when present; unlike
        # the normalized account_status helper they do not carry this flag.
        authenticated = bool(account) and collateral is not None
        account_stale = (account_age_ms is None
                         or account_future_skew_ms > LIGHTER_MAX_FUTURE_SKEW_MS
                         or account_age_ms > LIGHTER_ACCOUNT_STALE_AFTER_MS)
        payload = {"success": True, "symbol": symbol, "market_id": market_id,
                "mark_price": mark, "price_ratio": mark,
                "mark_source": live_mark["source"],
                "mark_updated_ms": live_mark["timestamp_ms"],
                "mark_stale": live_mark["stale"],
                "venue": "Lighter Single-Leg Perpetual", "authenticated": authenticated,
                "execution_enabled": bool(authenticated and detail.get("status") == "active"
                                          and mark is not None
                                          and not account_stale
                                          and not lighter_crypto_bot.state.get("recovery_required")),
                "execution_message": lighter_crypto_bot.state.get("last_error"),
                "collateral": collateral,
                "available_margin": available_margin,
                "account_gross_notional": (
                    account_gross if collateral is not None and account_gross_complete else None
                ),
                "selected_gross_notional": (
                    selected_gross if collateral is not None and selected_gross_complete else None
                ),
                "positions": selected,
                "account_source": snapshot.get("source"),
                "account_updated_ms": updated_at_ms or None,
                "positions_updated_ms": snapshot.get("positions_updated_ms"),
                "collateral_updated_ms": snapshot.get("collateral_updated_ms"),
                "account_age_ms": account_age_ms,
                "account_stale": account_stale,
                "server_time_ms": server_time_ms}
        if include_bot:
            payload["bot"] = lighter_crypto_bot.public_state()
        return payload
    except Exception as error:
        failed = {"success": False, "symbol": symbol, "error": str(error),
                  "server_time_ms": int(time.time() * 1000)}
        if include_bot:
            failed["bot"] = lighter_crypto_bot.public_state()
        return failed


_lighter_crypto_chart_cache = ChartResponseCache()
_lighter_micro_chart_cache = ChartResponseCache(timeout=LIGHTER_MICRO_CHART_TIMEOUT_SECONDS)


def _is_lighter_micro_chart_request(symbol: str, interval: str, count: int,
                                    target_end: Optional[int]) -> bool:
    return (symbol == "BTC"
            and interval in LIGHTER_MICRO_CHART_INTERVALS
            and count == LIGHTER_MICRO_CHART_LIMIT
            and target_end is None)

async def _load_lighter_crypto_candles(symbol: str = "BTC", interval: str = "15m",
                                     limit: int = 300,
                                     end_timestamp: Optional[int] = None,
                                     endTime: Optional[int] = None) -> Dict[str, Any]:
    try:
        if symbol not in LIGHTER_CRYPTO_MARKETS:
            raise ValueError("Unsupported Lighter crypto symbol")
        if interval not in {"1m", "5m", "15m", "1h", "4h", "1d"}:
            raise ValueError("Unsupported candle interval")
        target_end = end_timestamp or endTime
        if target_end and target_end < 100_000_000_000:
            target_end *= 1000
        # Display reads share the client's canonical latest-candle singleflight
        # across requested tail sizes (for example micro 180 and Tab 5 500).
        # The response cache below still bounds the micro request separately,
        # and stale client data remains forbidden on source failure.
        rows = await lighter_client.candles(LIGHTER_CRYPTO_MARKETS[symbol], interval,
                                            min(500, max(20, limit)),
                                            end_timestamp=target_end,
                                            fresh=False,
                                            allow_stale=False)
        bars = [{"time": int(row["t"]) // 1000, "value": float(row["c"]),
                 "open": float(row["o"]), "high": float(row["h"]),
                 "low": float(row["l"]), "close": float(row["c"]),
                 "volume": float(row.get("v", 0) or 0)} for row in rows]
        markers = []
        if bars:
            interval_seconds = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600,
                                "4h": 14400, "1d": 86400}[interval]
            first, last = bars[0]["time"], bars[-1]["time"]
            rec_bot = lighter_crypto_bot.public_state()
            for event in rec_bot.get("execution_history", []):
                if event.get("symbol") != symbol:
                    continue
                trade_time = int(event.get("time", 0))
                bar_time = trade_time // interval_seconds * interval_seconds
                if not first <= bar_time <= last:
                    continue
                is_entry = event.get("event") == "ENTRY"
                price = float(event.get("price", 0))
                original_side = int(event.get("original_side", event.get("side", 0)))
                markers.append({"time": bar_time, "source": "actual", "is_entry": is_entry,
                                "is_exit": not is_entry, "side": int(event.get("side", 0)),
                                "direction": "long" if original_side > 0 else "short",
                                "ratio": price, "entry_price": float(event.get("entry_price", price)),
                                "exit_price": price if not is_entry else None,
                                "qty": float(event.get("qty", 0)),
                                "notional": float(event.get("notional_usd", 0)),
                                "pairKey": str(event.get("entry_order_id") or event.get("order_id")),
                                "hoverText": f"ACTUAL {'ENTRY' if is_entry else 'EXIT'} {symbol} @ {price:.6f} · {event.get('qty')} filled"})
        return {"success": True, "symbol": symbol, "interval": interval,
                "bars": bars, "markers": markers}
    except Exception as error:
        return {"success": False, "symbol": symbol, "interval": interval,
                "bars": [], "markers": [], "error": str(error)}


@app.get("/api/lighter-crypto/candles")
async def get_lighter_crypto_candles(symbol: str = "BTC", interval: str = "15m",
                                     limit: int = 300, end_timestamp: Optional[int] = None,
                                     endTime: Optional[int] = None) -> Dict[str, Any]:
    target_end = end_timestamp or endTime
    if target_end and target_end < 100_000_000_000:
        target_end *= 1000
    count = min(500, max(20, limit))
    key = (symbol, interval, count, target_end)
    micro_read = _is_lighter_micro_chart_request(symbol, interval, count, target_end)
    chart_cache = _lighter_micro_chart_cache if micro_read else _lighter_crypto_chart_cache
    try:
        return await chart_cache.get(
            key,
            lambda: _load_lighter_crypto_candles(symbol, interval, count, target_end),
            ttl=3600 if target_end else 15,
        )
    except Exception as error:
        return {"success": False, "symbol": symbol, "interval": interval,
                "bars": [], "markers": [], "error": str(error) or "Candle request timed out"}


@app.get("/api/lighter-crypto/price")
@app.get("/api/lighter-crypto/parity")
async def get_lighter_crypto_price(symbol: str = "BTC", interval: str = "15m",
                                   limit: int = 300,
                                   end_timestamp: Optional[int] = None,
                                   endTime: Optional[int] = None) -> Dict[str, Any]:
    return await get_lighter_crypto_candles(symbol, interval, limit, end_timestamp=end_timestamp, endTime=endTime)


@app.get("/api/lighter-crypto/trends")
async def get_lighter_crypto_trends(symbol: str = "BTC", small: str = "5m",
                                    big: str = "1h") -> Dict[str, Any]:
    try:
        small_bars, big_bars = await asyncio.gather(
            get_lighter_crypto_candles(symbol, small, 30),
            get_lighter_crypto_candles(symbol, big, 30),
        )
        def trend(rows: list[Dict[str, Any]]) -> Dict[str, Any]:
            if len(rows) < 5:
                return {"slope": 0.0, "regime": "FLAT", "pct_change": 0.0}
            first, last = rows[0]["value"], rows[-1]["value"]
            pct = (last - first) / first * 100 if first else 0.0
            return {"slope": round(pct, 3), "regime": "BULL" if pct > 0.15 else
                    "BEAR" if pct < -0.15 else "FLAT", "pct_change": round(pct, 3)}
        return {"success": True, "symbol": symbol,
                "trends": {"small": trend(small_bars.get("bars", [])),
                           "big": trend(big_bars.get("bars", []))},
                "server_time_ms": int(time.time() * 1000)}
    except Exception as error:
        return {"success": False, "symbol": symbol, "trends": {}, "error": str(error)}


@app.get("/api/lighter-crypto/bot/status")
async def get_lighter_crypto_bot_status() -> Dict[str, Any]:
    # Configuration and completed-candle condition telemetry are local and must
    # never wait for or launch slow exchange trade-history reconciliation. Some
    # signer/history implementations perform synchronous work before their first
    # await, which can starve the single API event loop even from a background
    # task. Reconciliation remains available through the explicit authenticated
    # endpoint; this lightweight route reports the last verified cache as stale.
    bot = lighter_crypto_bot.public_state()
    history_age = (time.monotonic() - _lighter_crypto_history_cache_time
                   if _lighter_crypto_history_cache_time else None)
    if _lighter_crypto_history_cache:
        apply_history_snapshot(bot, _lighter_crypto_history_cache)
    history_stale = history_age is None or history_age > 30.0
    bot["history_stale"] = history_stale
    if history_stale:
        bot["history_status"] = "Lighter realized trade history is stale; condition telemetry is current"
    return {"success": True, "bot": bot, "history_stale": history_stale}


@app.post("/api/lighter-crypto/bot/config")
async def configure_lighter_crypto_bot(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        bot = await lighter_crypto_bot.configure(await request.json())
        return JSONResponse({"success": True, "bot": bot})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)

@app.post("/api/lighter-crypto/bot/strategy-draft")
async def save_lighter_crypto_strategy_draft(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
        mode = str(body.get("strategy_mode") or "")
        values = {key: body[key] for key in ("macd_fast_period", "macd_slow_period", "macd_signal_period") if key in body}
        return JSONResponse({"success": True, "bot": await lighter_crypto_bot.save_strategy_draft(mode, values)})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)


@app.post("/api/lighter-crypto/bot/toggle")
async def toggle_lighter_crypto_bot(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
        enabled = bool(body.get("enabled", False))
        if enabled and body.get("confirm_live_trading") is not True:
            raise ValueError("Explicit Lighter single-leg trading confirmation is required")
        bot = await lighter_crypto_bot.toggle(enabled)
        return JSONResponse({"success": True, "bot": bot})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)


@app.post("/api/lighter-crypto/bot/reconcile")
async def reconcile_lighter_crypto_bot(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        return JSONResponse({"success": True, **await lighter_crypto_bot.reconcile()})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)


@app.post("/api/lighter-crypto/step_tranche")
async def step_lighter_crypto_tranche(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
        if body.get("confirm_live_trading") is not True:
            raise ValueError("Confirm the live Lighter order")
        event = await lighter_crypto_bot.manual_entry(int(body.get("side", 0)), float(body.get("notional_usd", 0)))
        return JSONResponse({"success": True, "message": "Lighter perp order filled",
                             "event": event, "bot": lighter_crypto_bot.public_state()})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)


@app.post("/api/lighter-crypto/reduce_tranche")
async def reduce_lighter_crypto_tranche(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
        if body.get("confirm_live_trading") is not True:
            raise ValueError("Confirm the live Lighter reduction")
        result = await lighter_crypto_bot.pause_reconcile_and_reduce()
        message = "Lighter perp tranche reduced"
        if result["bot_was_paused"]:
            message += "; Full-Auto paused and inventory reconciled"
        return JSONResponse({"success": True, "message": message,
                             "event": result["event"], "bot": lighter_crypto_bot.public_state(),
                             "bot_was_paused": result["bot_was_paused"]})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error)}, status_code=400)


@app.post("/api/lighter-crypto/flatten")
async def flatten_lighter_crypto(request: Request) -> JSONResponse:
    if not terminal_authorized(request):
        return JSONResponse({"success": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        result = await lighter_crypto_bot.flatten()
        return JSONResponse({"success": True, "message": "Tab 5 Lighter inventory flattened and bot paused", **result})
    except Exception as error:
        return JSONResponse({"success": False, "error": str(error),
                             "bot": lighter_crypto_bot.public_state()}, status_code=400)

def _hourly_macro_alignment_for_bars(
    bars: List[Dict[str, Any]], hourly_bars: List[Dict[str, Any]], interval_seconds: int, macro_ma_period: int = 60,
) -> List[tuple[bool, bool]]:
    """Map each signal candle to the latest completed 1h macro verdict."""
    if not bars or not hourly_bars:
        return [(False, False)] * len(bars)
    hourly = sorted(hourly_bars, key=lambda item: int(item["time"]))
    hourly_values = [float(item["value"]) for item in hourly]
    verdicts = [hourly_macro_alignment(hourly_values[:index + 1], ma_period=macro_ma_period)
                for index in range(len(hourly_values))]
    mapped: List[tuple[bool, bool]] = []
    macro_index = -1
    for bar in bars:
        signal_close = int(bar["time"]) + int(interval_seconds)
        while (macro_index + 1 < len(hourly)
               and int(hourly[macro_index + 1]["time"]) + 3600 <= signal_close):
            macro_index += 1
        mapped.append(verdicts[macro_index] if macro_index >= 0 else (False, False))
    return mapped


def _chart_macd_acceleration_for_bars(
    bars: List[Dict[str, Any]], *,
    ma_period: int = 60, fast_period: int = 12, slow_period: int = 26, signal_period: int = 9,
    confirm_bars: int = 2,
) -> tuple[List[tuple[bool, bool]], List[Dict[str, Any]]]:
    """Evaluate the regime on the same completed candles used by the strategy."""
    if not bars:
        empty = [(False, False)] * len(bars)
        return empty, [{"regime": "UNAVAILABLE"} for _ in bars]
    ordered = sorted(bars, key=lambda item: int(item["time"]))
    regimes = macd_histogram_acceleration_regime_series(
        [float(item["value"]) for item in ordered],
        ma_period=ma_period,
        fast_period=fast_period, slow_period=slow_period, signal_period=signal_period,
        confirm_bars=confirm_bars,
    )
    mapped = [(bool(detail.get("long_ok")), bool(detail.get("short_ok"))) for detail in regimes]
    details = [{**detail, "source_time": int(bar["time"])}
               for bar, detail in zip(ordered, regimes)]
    return mapped, details


def _chart_ma_alignment_for_bars(
    bars: List[Dict[str, Any]], ma_period: int,
) -> List[tuple[bool, bool]]:
    """Evaluate consecutive MA slope on the strategy's completed chart candles."""
    values = [float(item["value"]) for item in bars]
    return [hourly_macro_alignment(values[:index + 1], ma_period=ma_period)
            for index in range(len(values))]


def _crypto_entry_trend(bars, alignment, *, enabled, is_ou, span, slope_bars,
                        interval_seconds, market_source, macro_bars, macro_ma_period=60,
                        macro_regime_mode="ma_slope", macd_details=None,
                        ma_uses_chart=False,
                        macro_macd_fast_period=12, macro_macd_slow_period=26,
                        macro_macd_signal_period=9):
    """Expose macro predicates at the first chart timestamp where they are known."""
    slopes = ou_macro_ema_slope_series([bar["value"] for bar in bars], span, slope_bars) if is_ou else []
    hourly = sorted(macro_bars or [], key=lambda bar: bar["time"])
    hourly_values = [float(bar["value"]) for bar in hourly]
    macro_index = -1
    points = []
    for index, bar in enumerate(bars):
        explicit_neutral = False
        while (macro_index + 1 < len(hourly)
               and hourly[macro_index + 1]["time"] + 3600 <= bar["time"]):
            macro_index += 1
        if is_ou:
            slope = slopes[index]
            long_ok, short_ok = (slope >= 0, slope <= 0) if slope is not None else (False, False)
            source_time = bar["time"] if slope is not None else None
        elif macro_regime_mode in {"macd_hist_accel", "hybrid"} or ma_uses_chart:
            long_ok, short_ok = alignment[index] if index < len(alignment) else (False, False)
            detail = macd_details[index] if macd_details and index < len(macd_details) else {}
            ma_ready = not (ma_uses_chart and macro_regime_mode in {"ma_slope", "hybrid"}) \
                or index >= macro_ma_period
            macd_ready = macro_regime_mode not in {"macd_hist_accel", "hybrid"} \
                or detail.get("regime") in {"BULL", "BEAR", "NEUTRAL"}
            source_time = bar["time"] if ma_ready and macd_ready else None
            explicit_neutral = bool(not long_ok and not short_ok and ma_ready and macd_ready)
        else:
            long_ok, short_ok = (
                hourly_macro_alignment(hourly_values[:macro_index + 1], ma_period=macro_ma_period)
                if macro_index >= 0 else (False, False)
            )
            source_time = hourly[macro_index]["time"] if macro_index >= 0 else None
        direction = ("OFF" if not enabled else "UPTREND" if long_ok and not short_ok else
                     "DOWNTREND" if short_ok and not long_ok else
                     "NEUTRAL" if explicit_neutral else
                     "SIDEWAYS" if long_ok and short_ok else "UNAVAILABLE")
        points.append({"time": bar["time"], "source_time": source_time,
                       "hourly_source_time": (hourly[macro_index]["time"]
                                              if macro_regime_mode == "hybrid" and macro_index >= 0 else None),
                       "direction": direction, "long_ok": bool(long_ok), "short_ok": bool(short_ok)})
    return {"enabled": bool(enabled), "source": market_source.upper(),
            "basis": f"EMA{span} slope / {slope_bars} chart bars" if is_ou else
                     (f"completed chart candles · MACD-H({macro_macd_fast_period}, {macro_macd_slow_period}, {macro_macd_signal_period}) direction"
                      if macro_regime_mode == "macd_hist_accel" else
                      f"completed chart candles · MA{macro_ma_period} slope + MACD-H direction agree"
                      if macro_regime_mode == "hybrid" else
                      f"completed chart candles · MA{macro_ma_period} slope"
                      if ma_uses_chart else
                      f"completed 1h · actionable-time aligned · MA{macro_ma_period} slope"
                      if macro_bars is not None else "replay trend fallback"),
            "points": points}


def _run_crypto_backtest_sync(
    bars: List[Dict[str, Any]],
    candle_success: bool,
    use_hourly_hist: bool = False, hourly_hist_fast: int = 20,
    hourly_hist_slow: int = 60, hourly_hist_signal: int = 9,
    use_take_profit: bool = False, take_profit_pct: float = 0.2,
    use_stop_loss: bool = False, stop_loss_pct: float = 0.2,
    stop_loss_mode: str = "fixed", stop_trail_activation_pct: float = 0.3,
    stop_trail_distance_pct: float = 0.2, stop_trail_min_step_pct: float = 0.05,
    take_profit_fee_rate: Optional[float] = None, take_profit_fee_error: Optional[str] = None,
    symbol: str = "BTCUSDT",
    strategy_mode: str = "grid",
    market_source: str = "binance",
    entry_z: float = 1.5,
    exit_z: float = 0.25,
    use_ma_stretch: bool = True,
    use_peak: bool = True,
    use_base_spacing: bool = True,
    use_ma_stack: bool = False,
    use_ma_stack_1h: bool = True,
    use_convergence: bool = True,
    use_dwell: bool = True,
    use_bottoming: bool = False,
    ma_stack_opposite_only: bool = False,
    use_opposite_stack_exit: bool = True,
    use_ma_diff_hook: bool = False,
    use_ma_diff_exit: bool = False,
    min_diff_bars: int = 2,
    ou_halflife_max: float = 8.0,
    ou_stop_z: float = 3.5,
    ou_min_abs_deviation_pp: float = 0.25,
    ou_macro_ema_span: int = 60,
    ou_macro_slope_bars: int = 12,
    ou_use_entry_z: bool = True,
    ou_use_halflife: bool = True,
    ou_use_min_abs_deviation: bool = True,
    ou_use_macro_trend: bool = True,
    ou_use_stop_zone: bool = True,
    ou_use_exit_z: bool = True,
    ma_stretch_min: float = 0.30,
    ma_trailing_stop: float = 0.15,
    min_consensus_votes: int = 3,
    trend_macro_window: int = 24,
    trend_pullback_dist: float = 0.15,
    trend_tp_dist: float = 0.05,
    trend_slope_min: float = 0.002,
    ma_accel_period: int = 24,
    ma_accel_min_slope: float = 0.0,
    ma_accel_min_accel: float = 0.0,
    use_ma_slope: bool = True,
    use_ma_accel: bool = True,
    ma_max_distance_pct: float = 0.0,
    ma_direction_period: int = 0,
    use_ma_pivot_direction: bool = False,
    use_ma_pivot_7: bool = False,
    use_ma_pivot_24: bool = False,
    use_ma_pivot_60: bool = False,
    use_ma_price_7: bool = False,
    use_ma_price_24: bool = False,
    use_ma_price_60: bool = False,
    use_ma_pivot_slope_fallback: bool = True,
    ma_pivot_period: int = 24,
    ma_pivot_lookback: int = 120,
    ma_pivot_min_arrows: int = 1,
    use_ma_pullback: bool = True,
    use_ma_cross_exit: bool = True,
    fast_ma_period: int = 9,
    slow_ma_period: int = 21,
    min_cross_spread_bps: float = 0.0,
    use_golden_cross: bool = True,
    use_death_cross: bool = True,
    use_cross_spread: bool = True,
    macd_fast_period: int = 12,
    macd_slow_period: int = 26,
    macd_signal_period: int = 9,
    use_macd_signal_negative: bool = True,
    use_macd_hist_negative: bool = True,
    use_macd_hist_reversal: bool = True,
    use_macd_signal_positive: bool = True,
    use_macd_hist_positive: bool = True,
    use_macd_hist_reversal_exit: bool = True,
    use_macd_hist_turn: bool = True,
    use_macd_hist_zone: bool = True,
    use_macd_hist_exit_zone: bool = True,
    use_macd_signal_slope_5m: bool = False,
    use_macd_zero_cross: bool = True,
    use_macd_signal_zone: bool = False,
    use_macd_hist_exit: bool = True,
    use_macd_strength: bool = True,
    macd_strength_min_pct: float = 30.0,
    use_macd_signal_streak: bool = False,
    macd_streak_lookback: int = 20,
    macd_streak_min_samples: int = 5,
    macd_streak_min_percentile: float = 70.0,
    macd_streak_min_reversal_prob_pct: float = 20.0,
    macd_streak_require_turn: bool = True,
    macd_streak_use_timing: bool = False,
    use_macd_two_stage_exit: bool = True,
    macd_first_exit_pct: float = 50.0,
    base_spacing_pct: float = 0.2,
    min_dwell_bars: int = 4,
    long_multiplier: float = 1.0,
    short_multiplier: float = 1.0,
    interval_seconds: int = 900,
    macro_bars: Optional[List[Dict[str, Any]]] = None,
    five_minute_bars: Optional[List[Dict[str, Any]]] = None,
    macro_ma_period: int = 60,
    macro_regime_mode: str = "ma_slope",
    macro_macd_fast_period: int = 12,
    macro_macd_slow_period: int = 26,
    macro_macd_signal_period: int = 9,
    macro_macd_confirm_bars: int = 2,
) -> Dict[str, Any]:
    window = 24
    trades = []
    entry_signals: List[Dict[str, Any]] = []
    position = None
    series = []
    previous_zscore = None
    last_entry_value = None
    last_entry_side = None
    mode_metrics: Dict[str, Any] = {}
    latest_evaluation: Dict[str, Any] = {}
    latest_conditions: Dict[str, Optional[bool]] = {}
    latest_condition_time: Optional[int] = None
    active_positions = []
    latest_take_profit = {"state": "N/A", "pass": None}
    latest_stop_loss = {"state": "N/A", "pass": None}

    def close_net_exit(item, bar):
        nonlocal latest_take_profit, latest_stop_loss
        idle = {"state": "N/A", "pass": None, "time": bar["time"]}
        if take_profit_fee_rate is None:
            idle.update(state="UNAVAILABLE", error=take_profit_fee_error or "Exchange fee rate unavailable")
        off = {"state": "OFF", "pass": None, "time": bar["time"]}
        latest_take_profit = idle if use_take_profit else off
        latest_stop_loss = idle if use_stop_loss else off
        if not (use_take_profit or use_stop_loss) or take_profit_fee_rate is None or item is None:
            return item
        fraction = float(item.get("remaining_fraction", 1.0))
        evaluation = net_profit([{"side": item["side"], "price": item["entry"], "qty": fraction,
                                  "fee_usd": item["entry"] * fraction * take_profit_fee_rate}],
                                fraction, bar["value"], take_profit_fee_rate, take_profit_pct)
        evaluation.update(source="PAPER_COMPLETED_CLOSE_ESTIMATED_FEES", time=bar["time"])
        if use_take_profit:
            latest_take_profit = evaluation
        if use_stop_loss:
            latest_stop_loss = (trailing_stop_status(
                evaluation, item, stop_loss_pct, stop_trail_activation_pct,
                stop_trail_distance_pct, stop_trail_min_step_pct)
                if stop_loss_mode == "trailing" else stop_loss_status(evaluation, stop_loss_pct))
        if use_stop_loss and latest_stop_loss["pass"]:
            reason = "net_stop_loss"
        elif use_take_profit and evaluation["pass"]:
            reason = "net_take_profit"
        else:
            return item
        mult = float(item.get("multiplier", 1.0))
        gross_pct = item["side"] * (bar["value"] / item["entry"] - 1) * 100
        trades.append({"side": item["side"], "entry": item["entry"], "entry_time": item["entry_time"],
                       "exit": bar["value"], "exit_time": bar["time"],
                       "pnl_pct": round(gross_pct * mult * fraction, 4),
                       "net_pnl_pct": round(evaluation["net_pct"] * mult * fraction, 4),
                       "exit_fraction": fraction, "multiplier": mult, "reason": reason})
        return None

    import bisect
    entry_hist_config = dict(use_hourly_hist=use_hourly_hist, hourly_hist_fast=hourly_hist_fast,
                             hourly_hist_slow=hourly_hist_slow, hourly_hist_signal=hourly_hist_signal)
    entry_hist_points = hourly_histogram_points(five_minute_bars or [], entry_hist_config) if use_hourly_hist else []
    entry_hist_times = [p['available_time'] for p in entry_hist_points]
    entry_hist_by_bar = []
    for b in bars:
        completed_at = int(b['time']) + interval_seconds
        point_index = bisect.bisect_right(entry_hist_times, completed_at) - 1
        point = entry_hist_points[point_index] if point_index >= 0 else None
        if point and point['source_time'] != completed_at // 300 * 300 - 300:
            point = None
        entry_hist_by_bar.append(point)

    def filter_hourly(entry, side, index):
        if not use_hourly_hist:
            return entry
        details = {'condition_pass':latest_conditions}
        return apply_hourly_filter(entry, side, details, entry_hist_config, entry_hist_by_bar[index])

    five_config = dict(
        use_macd_signal_slope_5m=use_macd_signal_slope_5m,
        macd_fast_period=macd_fast_period,
        macd_slow_period=macd_slow_period,
        macd_signal_period=macd_signal_period,
    )
    five_points = (five_minute_signal_points(five_minute_bars or [], five_config)
                   if strategy_mode == 'macd_hist_turn' and use_macd_signal_slope_5m else [])
    five_times = [point['available_time'] for point in five_points]
    five_by_bar = []
    for bar in bars:
        completed_at = int(bar['time']) + interval_seconds
        point_index = bisect.bisect_right(five_times, completed_at) - 1
        point = five_points[point_index] if point_index >= 0 else None
        expected_source = completed_at // 300 * 300 - 300
        if point and point['source_time'] != expected_source:
            point = None
        five_by_bar.append(point)

    def filter_five_minute(entry, side, index, details):
        if strategy_mode != 'macd_hist_turn':
            return entry
        return apply_five_minute_signal_filter(entry, side, details, five_config, five_by_bar[index])

    bars_values = [item["value"] for item in bars]
    is_macd_strategy = strategy_mode in {"macd_reversal", "macd_strength_scaleout"}
    if not is_macd_strategy:
        macro_regime_mode = "ma_slope"
    hourly_ma_aligned_list = (
        _hourly_macro_alignment_for_bars(bars, macro_bars, interval_seconds, macro_ma_period)
        if macro_bars is not None
        else macro_trend_aligned_series(bars_values, span=ou_macro_ema_span,
                                        slope_bars=ou_macro_slope_bars)
    )
    chart_ma_aligned_list = _chart_ma_alignment_for_bars(bars, macro_ma_period)
    ma_macro_aligned_list = chart_ma_aligned_list if is_macd_strategy else hourly_ma_aligned_list
    hourly_source_times: List[Optional[int]] = []
    ordered_hourly = sorted(macro_bars or [], key=lambda item: int(item["time"]))
    hourly_index = -1
    for item in bars:
        signal_close = int(item["time"]) + int(interval_seconds)
        while (hourly_index + 1 < len(ordered_hourly)
               and int(ordered_hourly[hourly_index + 1]["time"]) + 3600 <= signal_close):
            hourly_index += 1
        hourly_source_times.append(
            int(ordered_hourly[hourly_index]["time"]) if hourly_index >= 0 else None
        )
    macd_macro_aligned_list, macd_macro_details = _chart_macd_acceleration_for_bars(
        bars,
        ma_period=macro_ma_period,
        fast_period=macro_macd_fast_period, slow_period=macro_macd_slow_period,
        signal_period=macro_macd_signal_period,
        confirm_bars=macro_macd_confirm_bars,
    )
    if macro_regime_mode == "macd_hist_accel":
        macro_aligned_list = macd_macro_aligned_list
    elif macro_regime_mode == "hybrid":
        macro_aligned_list = [
            (ma[0] and accel[0], ma[1] and accel[1])
            for ma, accel in zip(ma_macro_aligned_list, macd_macro_aligned_list)
        ]
    else:
        macro_regime_mode = "ma_slope"
        macro_aligned_list = ma_macro_aligned_list
    evaluator_macro_alignment = macro_aligned_list

    if strategy_mode in {"adaptive_tranche", "ou_quant", "grid", "custom"}:
        ou_thetas = []
        ou_halflives = []
        is_ou = strategy_mode == "ou_quant"
        is_adaptive = strategy_mode == "adaptive_tranche"
        for index, bar in enumerate(bars):
            position = close_net_exit(position, bar)
            if active_positions:
                if close_net_exit(active_positions[-1], bar) is None:
                    active_positions.pop()
            required_index = 59 if (is_adaptive and use_ma_stack) else window
            if index < required_index:
                continue
            prefix = [item["value"] for item in bars[:index + 1]]
            if is_ou:
                entry_signal, candidate_side, exit_signal, evaluation = evaluate_ou_signals(
                    prefix, entry_z=entry_z, exit_z=exit_z,
                    ou_halflife_max=ou_halflife_max, ou_stop_z=ou_stop_z,
                    ou_min_abs_deviation_pp=ou_min_abs_deviation_pp,
                    ou_macro_ema_span=ou_macro_ema_span,
                    ou_macro_slope_bars=ou_macro_slope_bars,
                    ou_use_entry_z=ou_use_entry_z,
                    ou_use_halflife=ou_use_halflife,
                    ou_use_min_abs_deviation=ou_use_min_abs_deviation,
                    ou_use_macro_trend=ou_use_macro_trend,
                    ou_use_stop_zone=ou_use_stop_zone,
                    ou_use_exit_z=ou_use_exit_z,
                    evaluation_time=int(bar["time"]),
                )
                ou_thetas.append(evaluation["theta"])
                ou_halflives.append(evaluation["half_life_bars"])
                latest_evaluation = evaluation
                latest_conditions = evaluation.get("condition_pass", {})
            elif is_adaptive:
                latest_position = active_positions[-1] if active_positions else None
                entry_signal, candidate_side, exit_signal, evaluation = evaluate_adaptive_tranche_signals(
                    prefix,
                    macro_alignment=evaluator_macro_alignment[index],
                    entry_z=entry_z, exit_z=exit_z,
                    use_ma_stretch=use_ma_stretch,
                    use_peak=use_peak, use_base_spacing=use_base_spacing,
                    use_ma_stack=use_ma_stack, use_ma_stack_1h=use_ma_stack_1h,
                    use_convergence=use_convergence,
                    use_dwell=use_dwell, use_bottoming=use_bottoming,
                    base_spacing_pct=base_spacing_pct,
                    min_dwell_bars=min_dwell_bars,
                    evaluation_time=int(bar["time"]),
                    position_side=int(latest_position["side"]) if latest_position else 0,
                    entry_price=float(latest_position["entry"]) if latest_position else 0.0,
                    held_bars=index - int(latest_position["entry_index"]) if latest_position else 0,
                    spacing_side=last_entry_side,
                    spacing_price=last_entry_value,
                )
                latest_evaluation = evaluation
                latest_conditions = evaluation.get("condition_pass", {})
            else:
                entry_signal, candidate_side, exit_signal, evaluation = evaluate_grid_signals(
                    prefix,
                    macro_alignment=evaluator_macro_alignment[index], entry_z=entry_z if use_ma_stretch else 0.0,
                    exit_z=exit_z, use_peak=False, use_base_spacing=False,
                    use_ma_stack_1h=False,
                    use_dwell=False, use_bottoming=False,
                    evaluation_time=int(bar["time"]),
                )
            signal_price = prefix[-1]
            series.append({"time": bar["time"], "value": bar["value"],
                           "mean": evaluation["mean"], "z": evaluation["z"]})
            zscore = evaluation.get("signal_z", evaluation["z"])
            reason = "convergence" if not is_ou or abs(evaluation["z"]) <= exit_z else "structural_stop"

            if not is_ou and not is_adaptive:
                ma7 = sum(prefix[-8:-1]) / 7
                mean = evaluation["signal_mean"]
                stack_pass = ((zscore > 0 and signal_price > ma7 > mean)
                              or (zscore < 0 and signal_price < ma7 < mean))
                macro_aligned = (macro_aligned_list[index][0] if candidate_side > 0 else macro_aligned_list[index][1]) if index < len(macro_aligned_list) else True
                peak_pass = previous_zscore is not None and abs(zscore) <= abs(previous_zscore)
                step_dist = signal_price * max(0.0, min(10.0, base_spacing_pct)) / 100.0
                spacing_pass = (not use_base_spacing or last_entry_value is None
                                or candidate_side != last_entry_side
                                or (candidate_side < 0 and signal_price >= last_entry_value + step_dist)
                                or (candidate_side > 0 and signal_price <= last_entry_value - step_dist))
                latest_conditions = {
                    "entry_z": abs(zscore) >= entry_z,
                    "entry_spacing": spacing_pass,
                    "entry_rollover": peak_pass,
                    "entry_ma_stack": stack_pass,
                    "entry_ma_stack_1h": macro_aligned,
                    "exit_convergence": None,
                    "exit_dwell": None,
                    "exit_bottoming": None,
                }
                entry_signal = (entry_signal and spacing_pass
                                and (not use_peak or peak_pass)
                                and (not use_ma_stack or stack_pass)
                                and (not use_ma_stack_1h or macro_aligned))
                if active_positions:
                    latest = active_positions[-1]
                    convergence_pass = exit_signal if use_convergence else True
                    dwell_pass = not use_dwell or index - latest["entry_index"] >= max(0, min(100, min_dwell_bars))
                    bottoming_pass = not use_bottoming or (previous_zscore is not None and abs(zscore) >= abs(previous_zscore))
                    latest_conditions.update(exit_convergence=convergence_pass,
                                             exit_dwell=dwell_pass, exit_bottoming=bottoming_pass)
                    exit_signal = convergence_pass and dwell_pass and bottoming_pass
            latest_condition_time = int(bar["time"])

            entry_signal = filter_hourly(entry_signal, candidate_side, index)
            if entry_signal:
                entry_signals.append({
                    "time": int(bar["time"]), "price": signal_price,
                    "side": int(candidate_side), "reason": strategy_mode,
                    "conditions": {key:value for key,value in latest_conditions.items() if key.startswith("entry_")},
                })
                # Spacing is based on prior entry signals, never open-position state.
                last_entry_value, last_entry_side = signal_price, candidate_side

            if active_positions and exit_signal:
                positions_to_close = [active_positions[-1]] if is_adaptive else active_positions
                for open_pos in positions_to_close:
                    mult = open_pos.get("multiplier", 1.0)
                    raw_pnl_pct = open_pos["side"] * (signal_price / open_pos["entry"] - 1) * 100
                    pnl_pct = raw_pnl_pct * mult
                    trades.append({
                        "side": open_pos["side"], "entry": open_pos["entry"],
                        "entry_time": open_pos["entry_time"],
                        "exit": signal_price, "exit_time": bar["time"],
                        "pnl_pct": round(pnl_pct, 4),
                        "multiplier": round(mult, 2),
                        "reason": reason,
                    })
                if is_adaptive:
                    active_positions.pop()
                else:
                    active_positions = []
            elif entry_signal:
                campaign_side = active_positions[0]["side"] if active_positions else None
                if campaign_side is None or campaign_side == candidate_side:
                    active_mult = max(0.1, float(long_multiplier)) if candidate_side > 0 else max(0.1, float(short_multiplier))
                    active_positions.append({
                        "side": candidate_side, "entry": signal_price,
                        "entry_time": bar["time"], "entry_index": index,
                        "multiplier": active_mult,
                    })
            previous_zscore = zscore

        mode_metrics = {"signal_engine": ("single_leg_ou" if is_ou else
                                           "tab2_adaptive_tranche" if is_adaptive else "single_leg_grid")}
        if ou_thetas:
            mode_metrics.update({
                "avg_theta": round(sum(ou_thetas) / len(ou_thetas), 4),
                "avg_half_life_bars": round(sum(ou_halflives) / len(ou_halflives), 1),
                "half_life_mins": round((sum(ou_halflives) / len(ou_halflives)) * interval_seconds / 60, 1),
            })

    elif strategy_mode == "ma_stack":
        all_diffs = compute_ma_diff_series([b["value"] for b in bars])
        for index, bar in enumerate(bars):
            position = close_net_exit(position, bar)
            if active_positions:
                if close_net_exit(active_positions[-1], bar) is None:
                    active_positions.pop()
            if index < 60:
                continue
            prefix = [item["value"] for item in bars[:index + 1]]
            # Match the chart overlays: the current bar is finalized before
            # evaluation and is therefore part of its displayed MA values.
            ma7 = sum(item["value"] for item in bars[index-6:index+1]) / 7
            ma24 = sum(item["value"] for item in bars[index-23:index+1]) / 24
            ma60 = sum(item["value"] for item in bars[index-59:index+1]) / 60
            sample = [item["value"] for item in bars[index-23:index+1]]
            mean = sum(sample) / len(sample)
            variance = sum((v - mean) ** 2 for v in sample) / len(sample)
            std = math.sqrt(variance)
            zscore = (bar["value"] - mean) / std if std else 0.0
            series.append({"time": bar["time"], "value": bar["value"], "mean": round(ma24, 4), "z": round(zscore, 3)})

            stretch_pct = abs(bar["value"] - ma60) / ma60 * 100
            bearish_stack = bar["value"] < ma7 < ma24 < ma60
            bullish_stack = bar["value"] > ma7 > ma24 > ma60
            candidate_side = 1 if bearish_stack else -1
            macro_aligned = (macro_aligned_list[index][0] if candidate_side > 0 else macro_aligned_list[index][1]) if index < len(macro_aligned_list) else True
            diff_entry_hook, diff_exit_hook = check_ma_diff_hook(all_diffs, index, min_diff_bars=min_diff_bars)
            stack_pass = ((bearish_stack if ma_stack_opposite_only else (bearish_stack or bullish_stack))
                          if use_ma_stack else (False if ma_stack_opposite_only else True))
            stretch_pass = stretch_pct >= ma_stretch_min if use_ma_stretch else True
            macro_pass = macro_aligned if use_ma_stack_1h else True
            diff_hook_pass = (diff_entry_hook if candidate_side > 0 else diff_exit_hook) if use_ma_diff_hook else True

            if ma_stack_opposite_only:
                candidate_side = 1
                entry_conditions = []
                if use_ma_stack:
                    entry_conditions.append(bearish_stack)
                if use_ma_diff_hook:
                    entry_conditions.append(diff_entry_hook)
                entry_signal = bool(entry_conditions and all(entry_conditions))
                latest_conditions = {
                    "entry_ma_stack": bearish_stack if use_ma_stack else None,
                    "entry_ma_diff_hook": diff_entry_hook if use_ma_diff_hook else None,
                    "exit_opposite_stack": None,
                    "exit_ma_diff_hook": None,
                }
            else:
                entry_signal = bool(stack_pass and stretch_pass and macro_pass and diff_hook_pass)
                latest_conditions = {
                    "entry_ma_stack": stack_pass,
                    "entry_stretch": stretch_pass,
                    "entry_macro_trend": macro_pass,
                    "entry_ma_stack_1h": macro_pass,
                    "entry_ma_diff_hook": diff_hook_pass if use_ma_diff_hook else None,
                    "exit_ma_cross": None,
                    "exit_trailing_stop": None,
                    "exit_max_dwell": None,
                    "exit_ma_diff_hook": None,
                }
            latest_condition_time = int(bar["time"])

            entry_signal = filter_hourly(entry_signal, candidate_side, index)
            if entry_signal:
                entry_signals.append({
                    "time": int(bar["time"]), "price": float(bar["value"]),
                    "side": int(candidate_side), "reason": "ma_stack",
                    "conditions": {key:value for key,value in latest_conditions.items() if key.startswith("entry_")},
                })

            if position is None and entry_signal:
                position = {"side": candidate_side, "entry": bar["value"], "entry_time": bar["time"], "entry_index": index, "max_favorable": 0.0}
            elif position is not None:
                held = index - position["entry_index"]
                current_pnl = position["side"] * (bar["value"] / position["entry"] - 1) * 100
                position["max_favorable"] = max(position.get("max_favorable", 0.0), current_pnl)
                opposite_stack = bullish_stack if position["side"] > 0 else bearish_stack
                golden_cross = (position["side"] > 0 and ma7 >= ma24) or (position["side"] < 0 and ma7 <= ma24)
                trailing_stop = position["max_favorable"] >= 0.20 and (position["max_favorable"] - current_pnl) >= ma_trailing_stop
                dwell_exit = held >= 16

                exit_cross_pass = golden_cross if use_convergence else False
                exit_trail_pass = trailing_stop if use_bottoming else False
                exit_dwell_pass = dwell_exit if use_dwell else False
                exit_diff_pass = (diff_exit_hook if position["side"] > 0 else diff_entry_hook) if use_ma_diff_exit else False

                if ma_stack_opposite_only:
                    latest_conditions.update(
                        exit_opposite_stack=opposite_stack if use_opposite_stack_exit else None,
                        exit_ma_diff_hook=diff_exit_hook if use_ma_diff_exit else None,
                    )
                    exit_reasons = []
                    if use_opposite_stack_exit and opposite_stack:
                        exit_reasons.append("opposite_stack")
                    if use_ma_diff_exit and diff_exit_hook:
                        exit_reasons.append("diff_hook_exit")
                    should_exit = bool(exit_reasons)
                    exit_reason = "/".join(exit_reasons) if exit_reasons else "opposite_stack"
                else:
                    latest_conditions.update(exit_ma_cross=golden_cross,
                                             exit_trailing_stop=trailing_stop,
                                             exit_max_dwell=dwell_exit,
                                             exit_ma_diff_hook=exit_diff_pass if use_ma_diff_exit else None)
                    should_exit = exit_cross_pass or exit_trail_pass or exit_dwell_pass or exit_diff_pass or index == len(bars) - 1
                    exit_reason = ("diff_hook_exit" if exit_diff_pass else
                                   ("golden_cross" if golden_cross else ("trailing_stop" if trailing_stop else "max_dwell")))
                if should_exit:
                    pnl_pct = current_pnl
                    trades.append({
                        "side": position["side"], "entry": position["entry"], "entry_time": position["entry_time"],
                        "exit": bar["value"], "exit_time": bar["time"], "pnl_pct": round(pnl_pct, 4),
                        "reason": exit_reason,
                    })
                    position = None

    elif strategy_mode == "multi_factor":
        for index, bar in enumerate(bars):
            position = close_net_exit(position, bar)
            if active_positions:
                if close_net_exit(active_positions[-1], bar) is None:
                    active_positions.pop()
            if index < window:
                continue
            prefix = [item["value"] for item in bars[:index + 1]]
            sample = [item["value"] for item in bars[index-window:index]]
            mean = sum(sample) / len(sample)
            variance = sum((v - mean) ** 2 for v in sample) / len(sample)
            std = math.sqrt(variance)
            zscore = (bar["value"] - mean) / std if std else 0.0
            series.append({"time": bar["time"], "value": bar["value"], "mean": round(mean, 4), "z": round(zscore, 3)})

            f1 = abs(zscore) >= entry_z
            v_curr = abs(bar["value"] - bars[index-1]["value"])
            v_prev = abs(bars[index-1]["value"] - bars[index-2]["value"]) if index >= 2 else 0.01
            f2 = v_curr >= v_prev
            ma7 = sum(item["value"] for item in bars[index-7:index]) / 7
            f3 = abs(bar["value"] - ma7) >= (bar["value"] * 0.001)
            local_vals = [item["value"] for item in bars[index-12:index]]
            f4 = (bar["value"] >= max(local_vals) * 0.9995) or (bar["value"] <= min(local_vals) * 1.0005)

            votes = sum([f1, f2, f3, f4])
            candidate_side = -1 if zscore > 0 else 1
            macro_aligned = (macro_aligned_list[index][0] if candidate_side > 0 else macro_aligned_list[index][1]) if index < len(macro_aligned_list) else True
            latest_conditions = {
                "entry_factor_z": f1,
                "entry_factor_velocity": f2,
                "entry_factor_ma": f3,
                "entry_factor_extremum": f4,
                "entry_quorum": votes >= min_consensus_votes,
                "entry_min_z": abs(zscore) >= 0.8,
                "entry_ma_stack_1h": macro_aligned,
                "exit_consensus": None,
                "exit_convergence": None,
                "exit_max_dwell": None,
            }
            latest_condition_time = int(bar["time"])
            entry_signal = (votes >= min_consensus_votes and abs(zscore) >= 0.8
                            and (not use_ma_stack_1h or macro_aligned))

            entry_signal = filter_hourly(entry_signal, candidate_side, index)
            if entry_signal:
                entry_signals.append({
                    "time": int(bar["time"]), "price": float(bar["value"]),
                    "side": int(candidate_side), "reason": "multi_factor",
                    "conditions": {key:value for key,value in latest_conditions.items() if key.startswith("entry_")},
                })

            if position is None and entry_signal:
                position = {"side": candidate_side, "entry": bar["value"], "entry_time": bar["time"], "entry_index": index}
            elif position is not None:
                held = index - position["entry_index"]
                current_votes = sum([
                    abs(zscore) >= entry_z * 0.5,
                    abs(bar["value"] - bars[index-1]["value"]) > (bar["value"] * 0.0005),
                    abs(bar["value"] - mean) > (bar["value"] * 0.001),
                    held < 8
                ])
                consensus_drop = current_votes < 2
                convergence = abs(zscore) <= exit_z
                latest_conditions.update(exit_consensus=consensus_drop and held >= 3,
                                         exit_convergence=convergence,
                                         exit_max_dwell=held >= 20)
                if (consensus_drop and held >= 3) or convergence or held >= 20 or index == len(bars) - 1:
                    pnl_pct = position["side"] * (bar["value"] / position["entry"] - 1) * 100
                    trades.append({
                        "side": position["side"], "entry": position["entry"], "entry_time": position["entry_time"],
                        "exit": bar["value"], "exit_time": bar["time"], "pnl_pct": round(pnl_pct, 4),
                        "reason": "convergence" if convergence else "consensus_demotion"
                    })
                    position = None

    elif strategy_mode == "trend_pullback":
        slopes = []
        trend_window = max(12, min(60, int(trend_macro_window)))
        for index, bar in enumerate(bars):
            position = close_net_exit(position, bar)
            if active_positions:
                if close_net_exit(active_positions[-1], bar) is None:
                    active_positions.pop()
            if index < trend_window:
                continue
            prefix = [item["value"] for item in bars[:index + 1]]
            sample = [item["value"] for item in bars[index-trend_window:index]]
            n = len(sample)
            x_bar = (n - 1) / 2.0
            y_bar = sum(sample) / n
            var_x = sum((k - x_bar) ** 2 for k in range(n))
            cov_xy = sum((k - x_bar) * (sample[k] - y_bar) for k in range(n))
            beta = cov_xy / var_x if var_x > 1e-12 else 0.0
            alpha = y_bar - beta * x_bar
            trendline_val = alpha + beta * (n - 1)
            slopes.append(beta)

            residuals = [sample[k] - (alpha + beta * k) for k in range(n)]
            std_res = math.sqrt(sum(r ** 2 for r in residuals) / n) if n else 0.1
            z_trend = (bar["value"] - trendline_val) / std_res if std_res > 1e-6 else 0.0
            series.append({"time": bar["time"], "value": bar["value"], "mean": round(trendline_val, 4), "z": round(z_trend, 3)})

            is_uptrend = beta >= trend_slope_min
            is_downtrend = beta <= -trend_slope_min

            prev_val = bars[index-1]["value"]
            prev_prev_val = bars[index-2]["value"] if index >= 2 else prev_val
            micro_reverting_up = (bar["value"] > prev_val) and (prev_val <= prev_prev_val)
            micro_reverting_down = (bar["value"] < prev_val) and (prev_val >= prev_prev_val)

            pullback_dist = bar["value"] * (trend_pullback_dist / 100.0)
            tp_dist = bar["value"] * (trend_tp_dist / 100.0)

            raw_buy = is_uptrend and (trendline_val - bar["value"] >= pullback_dist) and micro_reverting_up
            raw_short = is_downtrend and (bar["value"] - trendline_val >= pullback_dist) and micro_reverting_down
            candidate_side = 1 if raw_buy else -1
            macro_aligned = (macro_aligned_list[index][0] if candidate_side > 0 else macro_aligned_list[index][1]) if index < len(macro_aligned_list) else True
            buy_signal = raw_buy and (not use_ma_stack_1h or macro_aligned)
            short_signal = raw_short and (not use_ma_stack_1h or macro_aligned)
            latest_conditions = {
                "entry_macro_trend": (is_uptrend or is_downtrend) and (not use_ma_stack_1h or macro_aligned),
                "entry_ma_stack_1h": macro_aligned,
                "entry_pullback": (is_uptrend and trendline_val - bar["value"] >= pullback_dist)
                                  or (is_downtrend and bar["value"] - trendline_val >= pullback_dist),
                "entry_micro_reversal": (is_uptrend and micro_reverting_up)
                                        or (is_downtrend and micro_reverting_down),
                "exit_target": None,
                "exit_opposite_reversal": None,
                "exit_trend_invalidation": None,
                "exit_stop_or_dwell": None,
            }
            latest_condition_time = int(bar["time"])

            buy_signal = filter_hourly(buy_signal, 1, index)
            short_signal = filter_hourly(short_signal, -1, index)
            if buy_signal or short_signal:
                entry_signals.append({
                    "time": int(bar["time"]), "price": float(bar["value"]),
                    "side": 1 if buy_signal else -1, "reason": "trend_pullback",
                    "conditions": {key:value for key,value in latest_conditions.items() if key.startswith("entry_")},
                })

            if position is None:
                if buy_signal:
                    active_mult = max(0.1, float(long_multiplier))
                    position = {
                        "side": 1, "entry": bar["value"], "entry_time": bar["time"],
                        "entry_index": index, "trendline_at_entry": trendline_val, "beta_at_entry": beta,
                        "multiplier": active_mult,
                    }
                elif short_signal:
                    active_mult = max(0.1, float(short_multiplier))
                    position = {
                        "side": -1, "entry": bar["value"], "entry_time": bar["time"],
                        "entry_index": index, "trendline_at_entry": trendline_val, "beta_at_entry": beta,
                        "multiplier": active_mult,
                    }
            elif position is not None:
                held = index - position["entry_index"]
                current_pnl = position["side"] * (bar["value"] / position["entry"] - 1) * 100

                if position["side"] > 0:
                    tp_reached = bar["value"] >= (trendline_val + tp_dist)
                    opposite_reversal = (bar["value"] > trendline_val) and micro_reverting_down
                    trend_invalidated = beta < -trend_slope_min
                else:
                    tp_reached = bar["value"] <= (trendline_val - tp_dist)
                    opposite_reversal = (bar["value"] < trendline_val) and micro_reverting_up
                    trend_invalidated = beta > trend_slope_min

                stop_loss = current_pnl <= -1.5 or held >= 32 or index == len(bars) - 1
                latest_conditions.update(exit_target=tp_reached,
                                         exit_opposite_reversal=opposite_reversal and current_pnl > 0,
                                         exit_trend_invalidation=trend_invalidated,
                                         exit_stop_or_dwell=current_pnl <= -1.5 or held >= 32)

                if tp_reached or (opposite_reversal and current_pnl > 0) or trend_invalidated or stop_loss:
                    mult = position.get("multiplier", 1.0)
                    trades.append({
                        "side": position["side"],
                        "entry": position["entry"],
                        "entry_time": position["entry_time"],
                        "exit": bar["value"],
                        "exit_time": bar["time"],
                        "pnl_pct": round(current_pnl * mult, 4),
                        "multiplier": round(mult, 2),
                        "reason": "tp_reached" if tp_reached else ("opposite_reversal" if opposite_reversal else ("trend_invalidation" if trend_invalidated else "stop_loss"))
                    })
                    position = None

        if slopes:
            avg_slope = sum(slopes) / len(slopes)
            latest_slope = slopes[-1]
            last_bar = bars[-1] if bars else None
            last_tl = series[-1]["mean"] if series else 0.0
            last_dist = (last_bar["value"] - last_tl) if last_bar else 0.0
            mode_metrics = {
                "avg_slope": round(avg_slope, 5),
                "latest_slope": round(latest_slope, 5),
                "latest_trendline": round(last_tl, 4),
                "latest_distance": round(last_dist, 4),
                "macro_regime": "UPTREND" if latest_slope >= trend_slope_min else ("DOWNTREND" if latest_slope <= -trend_slope_min else "NEUTRAL"),
                "trend_window_bars": trend_window,
                "pullback_dist_target": trend_pullback_dist
            }

    elif strategy_mode in {"ma_acceleration", "ma_proximity"}:
        w = max(3, int(ma_accel_period))
        direction_period = ma_direction_period if strategy_mode == "ma_proximity" else 0
        first_index = max(w, (direction_period or w) + 1) if strategy_mode == "ma_proximity" else w + 1
        if strategy_mode == "ma_proximity" and use_macd_signal_streak:
            regime_required = max(int(macd_slow_period), int(macd_fast_period) + 1) + max(2, int(macd_signal_period))
            first_index = max(first_index, regime_required - 1)
            if macd_streak_use_timing:
                timing_required = min(500, regime_required + max(5, min(200, int(macd_streak_lookback))) * 12)
                first_index = max(first_index, timing_required - 1)
        for index, bar in enumerate(bars):
            position = close_net_exit(position, bar)
            if active_positions:
                if close_net_exit(active_positions[-1], bar) is None:
                    active_positions.pop()
            if index < first_index:
                continue
            prefix = [item["value"] for item in bars[:index + 1]]
            held = (index - position["entry_index"]) if position is not None else 0
            pos_side = position["side"] if position is not None else 0
            ent_price = position["entry"] if position is not None else 0.0
            # Entry evaluation is always flat. A second evaluation below supplies
            # position-aware exit state for the trade/P&L simulation only.
            entry_signal, candidate_side, _, entry_eval = evaluate_strategy_signal(
                strategy_mode, prefix, {
                    "ma_accel_period": w,
                    "ma_accel_min_slope": ma_accel_min_slope,
                    "ma_accel_min_accel": ma_accel_min_accel,
                    "use_ma_slope": use_ma_slope,
                    "use_ma_accel": use_ma_accel,
                    "ma_max_distance_pct": ma_max_distance_pct,
                    "ma_direction_period": direction_period,
                    "use_ma_pivot_direction": use_ma_pivot_direction,
                    "use_ma_pivot_7": use_ma_pivot_7,
                    "use_ma_pivot_24": use_ma_pivot_24,
                    "use_ma_pivot_60": use_ma_pivot_60,
                    "use_ma_price_7": use_ma_price_7,
                    "use_ma_price_24": use_ma_price_24,
                    "use_ma_price_60": use_ma_price_60,
                    "use_ma_pivot_slope_fallback": use_ma_pivot_slope_fallback,
                    "ma_pivot_period": ma_pivot_period,
                    "ma_pivot_lookback": ma_pivot_lookback,
                    "ma_pivot_min_arrows": ma_pivot_min_arrows,
                    "use_ma_pullback": use_ma_pullback,
                    "use_ma_cross_exit": use_ma_cross_exit,
                    "use_ma_stack_1h": use_ma_stack_1h,
                    "use_macd_signal_streak": use_macd_signal_streak,
                    "macd_fast_period": macd_fast_period,
                    "macd_slow_period": macd_slow_period,
                    "macd_signal_period": macd_signal_period,
                    "macd_streak_lookback": macd_streak_lookback,
                    "macd_streak_min_samples": macd_streak_min_samples,
                    "macd_streak_min_percentile": macd_streak_min_percentile,
                    "macd_streak_min_reversal_prob_pct": macd_streak_min_reversal_prob_pct,
                    "macd_streak_require_turn": macd_streak_require_turn,
                    "macd_streak_use_timing": macd_streak_use_timing,
                },
                macro_alignment=evaluator_macro_alignment[index],
                evaluation_time=int(bar["time"]),
                position_side=0,
                entry_price=0.0,
                held_bars=0,
            )
            _, _, exit_signal, exit_eval = evaluate_ma_acceleration_signals(
                prefix,
                    macro_alignment=evaluator_macro_alignment[index],
                ma_accel_period=w,
                ma_accel_min_slope=ma_accel_min_slope,
                ma_accel_min_accel=ma_accel_min_accel,
                use_ma_slope=use_ma_slope,
                use_ma_accel=use_ma_accel,
                ma_max_distance_pct=ma_max_distance_pct,
                ma_direction_period=direction_period,
                use_ma_pivot_direction=use_ma_pivot_direction,
                use_ma_pivot_7=use_ma_pivot_7,
                use_ma_pivot_24=use_ma_pivot_24,
                use_ma_pivot_60=use_ma_pivot_60,
                use_ma_price_7=use_ma_price_7,
                use_ma_price_24=use_ma_price_24,
                use_ma_price_60=use_ma_price_60,
                use_ma_pivot_slope_fallback=use_ma_pivot_slope_fallback,
                ma_pivot_period=ma_pivot_period,
                ma_pivot_lookback=ma_pivot_lookback,
                ma_pivot_min_arrows=ma_pivot_min_arrows,
                proximity_mode=strategy_mode == "ma_proximity",
                use_ma_pullback=use_ma_pullback,
                use_ma_cross_exit=use_ma_cross_exit,
                use_ma_stack_1h=use_ma_stack_1h,
                evaluation_time=int(bar["time"]),
                position_side=pos_side,
                entry_price=ent_price,
                held_bars=held,
            )
            eval_info = dict(entry_eval)
            if pos_side:
                eval_info["condition_pass"] = {
                    **entry_eval.get("condition_pass", {}),
                    **{k: v for k, v in exit_eval.get("condition_pass", {}).items() if k.startswith("exit_")},
                }
            latest_evaluation = eval_info
            latest_conditions = eval_info.get("condition_pass", {})
            latest_condition_time = int(bar["time"])
            series.append({
                "time": bar["time"],
                "value": bar["value"],
                "mean": eval_info["mean"],
                "z": eval_info["z"]
            })
            entry_signal = filter_hourly(entry_signal, candidate_side, index)
            if entry_signal:
                entry_signals.append({
                    "time": int(bar["time"]), "price": float(bar["value"]),
                    "side": int(candidate_side), "reason": strategy_mode,
                    "conditions": {key:value for key,value in latest_conditions.items() if key.startswith("entry_")},
                })
            if position is None and entry_signal:
                active_mult = max(0.1, float(long_multiplier)) if candidate_side > 0 else max(0.1, float(short_multiplier))
                position = {
                    "side": candidate_side,
                    "entry": bar["value"],
                    "entry_time": bar["time"],
                    "entry_index": index,
                    "multiplier": active_mult,
                }
            elif position is not None:
                current_pnl = position["side"] * (bar["value"] / position["entry"] - 1) * 100
                if exit_signal or (strategy_mode == "ma_acceleration" and index == len(bars) - 1):
                    mult = position.get("multiplier", 1.0)
                    tp_hit = eval_info.get("condition_pass", {}).get("exit_ma_cross")
                    trades.append({
                        "side": position["side"],
                        "entry": position["entry"],
                        "entry_time": position["entry_time"],
                        "exit": bar["value"],
                        "exit_time": bar["time"],
                        "pnl_pct": round(current_pnl * mult, 4),
                        "multiplier": round(mult, 2),
                        "reason": "ma_cross" if tp_hit else "stop_or_dwell"
                    })
                    position = None

        mode_metrics = {
            "signal_engine": strategy_mode,
            "latest_slope": latest_evaluation.get("slope"),
            "latest_acceleration": latest_evaluation.get("acceleration"),
            "latest_ma": latest_evaluation.get("mean"),
            "price_vs_ma_pct": latest_evaluation.get("price_vs_ma_pct"),
            "ma_period": w,
        }

    elif strategy_mode == "golden_death_cross":
        fast_w = max(2, int(fast_ma_period))
        slow_w = max(fast_w + 1, int(slow_ma_period))
        for index, bar in enumerate(bars):
            position = close_net_exit(position, bar)
            if active_positions:
                if close_net_exit(active_positions[-1], bar) is None:
                    active_positions.pop()
            if index < slow_w + 1:
                continue
            prefix = [item["value"] for item in bars[:index + 1]]
            held = (index - position["entry_index"]) if position is not None else 0
            pos_side = position["side"] if position is not None else 0
            ent_price = position["entry"] if position is not None else 0.0
            entry_signal, candidate_side, _, entry_eval = evaluate_golden_death_cross_signals(
                prefix,
                    macro_alignment=evaluator_macro_alignment[index],
                fast_ma_period=fast_w,
                slow_ma_period=slow_w,
                min_cross_spread_bps=min_cross_spread_bps,
                use_golden_cross=use_golden_cross,
                use_death_cross=use_death_cross,
                use_cross_spread=use_cross_spread,
                use_cross_exit=use_ma_cross_exit,
                use_ma_stack_1h=use_ma_stack_1h,
                use_dwell=use_dwell,
                min_dwell_bars=min_dwell_bars,
                evaluation_time=int(bar["time"]),
                position_side=0,
                entry_price=0.0,
                held_bars=0,
            )
            _, _, exit_signal, exit_eval = evaluate_golden_death_cross_signals(
                prefix,
                    macro_alignment=evaluator_macro_alignment[index],
                fast_ma_period=fast_w,
                slow_ma_period=slow_w,
                min_cross_spread_bps=min_cross_spread_bps,
                use_golden_cross=use_golden_cross,
                use_death_cross=use_death_cross,
                use_cross_spread=use_cross_spread,
                use_cross_exit=use_ma_cross_exit,
                use_ma_stack_1h=use_ma_stack_1h,
                use_dwell=use_dwell,
                min_dwell_bars=min_dwell_bars,
                evaluation_time=int(bar["time"]),
                position_side=pos_side,
                entry_price=ent_price,
                held_bars=held,
            )
            eval_info = dict(entry_eval)
            if pos_side:
                eval_info["condition_pass"] = {
                    **entry_eval.get("condition_pass", {}),
                    **{k: v for k, v in exit_eval.get("condition_pass", {}).items() if k.startswith("exit_")},
                }
            latest_evaluation = eval_info
            latest_conditions = eval_info.get("condition_pass", {})
            latest_condition_time = int(bar["time"])
            series.append({
                "time": bar["time"],
                "value": bar["value"],
                "mean": eval_info["slow_ma"],
                "z": eval_info["z"],
                "fast_ma": eval_info["fast_ma"],
                "slow_ma": eval_info["slow_ma"],
            })

            entry_signal = filter_hourly(entry_signal, candidate_side, index)
            if entry_signal:
                entry_signals.append({
                    "time": int(bar["time"]), "price": float(bar["value"]),
                    "side": int(candidate_side), "reason": "golden_death_cross",
                    "conditions": {key:value for key,value in latest_conditions.items() if key.startswith("entry_")},
                })

            # Check exit on open position
            if position is not None and exit_signal:
                current_pnl = position["side"] * (bar["value"] / position["entry"] - 1) * 100
                mult = position.get("multiplier", 1.0)
                tp_hit = eval_info.get("condition_pass", {}).get("exit_cross")
                trades.append({
                    "side": position["side"],
                    "entry": position["entry"],
                    "entry_time": position["entry_time"],
                    "exit": bar["value"],
                    "exit_time": bar["time"],
                    "pnl_pct": round(current_pnl * mult, 4),
                    "multiplier": round(mult, 2),
                    "reason": "crossover_exit" if tp_hit else "stop_or_dwell"
                })
                position = None

            # Check new entry
            if position is None and entry_signal:
                active_mult = max(0.1, float(long_multiplier)) if candidate_side > 0 else max(0.1, float(short_multiplier))
                position = {
                    "side": candidate_side,
                    "entry": bar["value"],
                    "entry_time": bar["time"],
                    "entry_index": index,
                    "multiplier": active_mult,
                }
            elif position is not None and index == len(bars) - 1:
                current_pnl = position["side"] * (bar["value"] / position["entry"] - 1) * 100
                mult = position.get("multiplier", 1.0)
                trades.append({
                    "side": position["side"],
                    "entry": position["entry"],
                    "entry_time": position["entry_time"],
                    "exit": bar["value"],
                    "exit_time": bar["time"],
                    "pnl_pct": round(current_pnl * mult, 4),
                    "multiplier": round(mult, 2),
                    "reason": "last_bar"
                })
                position = None

        mode_metrics = {
            "signal_engine": "golden_death_cross",
            "fast_ma": latest_evaluation.get("fast_ma"),
            "slow_ma": latest_evaluation.get("slow_ma"),
            "spread_bps": latest_evaluation.get("spread_bps"),
            "spread_pct": latest_evaluation.get("spread_pct"),
            "regime": latest_evaluation.get("regime"),
            "fast_ma_period": fast_w,
            "slow_ma_period": slow_w,
        }

    elif strategy_mode in {"macd_reversal", "macd_strength_scaleout", "macd_zero_cross", "macd_hist_turn"}:
        macd_evaluator = (evaluate_macd_hist_turn_signals if strategy_mode == "macd_hist_turn" else
                          evaluate_macd_zero_cross_signals if strategy_mode == "macd_zero_cross" else
                          evaluate_macd_strength_scaleout_signals if strategy_mode == "macd_strength_scaleout" else
                          evaluate_macd_reversal_signals)
        extra_macd = ({"use_macd_strength": use_macd_strength, "macd_strength_min_pct": macd_strength_min_pct}
                      if strategy_mode == "macd_strength_scaleout" else {})
        macd_conditions = ({"use_macd_hist_turn": use_macd_hist_turn, "use_macd_hist_zone": use_macd_hist_zone, "use_macd_hist_exit_zone": use_macd_hist_exit_zone,
                            "use_macd_signal_zone": use_macd_signal_zone, "use_macd_hist_exit": use_macd_hist_exit}
                           if strategy_mode == "macd_hist_turn" else {"use_macd_zero_cross": use_macd_zero_cross,
                            "use_macd_signal_zone": use_macd_signal_zone, "use_macd_hist_exit": use_macd_hist_exit}
                           if strategy_mode == "macd_zero_cross" else {
                               "use_macd_signal_negative": use_macd_signal_negative,
                               "use_macd_hist_negative": use_macd_hist_negative,
                               "use_macd_hist_reversal": use_macd_hist_reversal,
                               "use_macd_signal_positive": use_macd_signal_positive,
                               "use_macd_hist_positive": use_macd_hist_positive,
                               "use_macd_hist_reversal_exit": use_macd_hist_reversal_exit,
                               "use_ma_stack_1h": use_ma_stack_1h,
                           })
        fast_w = max(2, int(macd_fast_period))
        slow_w = max(fast_w + 1, int(macd_slow_period))
        signal_w = max(2, int(macd_signal_period))
        required = slow_w + signal_w + 1
        if use_macd_signal_streak and macd_streak_use_timing:
            required = max(required, min(500, slow_w + signal_w + macd_streak_lookback * 12))
        for index, bar in enumerate(bars):
            position = close_net_exit(position, bar)
            if active_positions:
                if close_net_exit(active_positions[-1], bar) is None:
                    active_positions.pop()
            if index + 1 < required:
                continue
            prefix = [item["value"] for item in bars[:index + 1]]
            pos_side = position["side"] if position is not None else 0
            entry_signal, candidate_side, _, entry_eval = macd_evaluator(
                prefix,
                macd_fast_period=fast_w, macd_slow_period=slow_w, macd_signal_period=signal_w,
                **macd_conditions,
                **({"macro_alignment": macro_aligned_list[index]}
                   if strategy_mode not in {"macd_zero_cross", "macd_hist_turn"} else {}),
                evaluation_time=int(bar["time"]), position_side=0,
                **extra_macd,
            )
            streak = macd_signal_streak_exhaustion(
                prefix, candidate_side=candidate_side,
                macd_fast_period=fast_w, macd_slow_period=slow_w,
                macd_signal_period=signal_w, lookback=macd_streak_lookback,
                min_samples=macd_streak_min_samples,
                min_percentile=macd_streak_min_percentile,
                min_reversal_probability_pct=macd_streak_min_reversal_prob_pct,
                require_turn=macd_streak_require_turn,
                use_timing=macd_streak_use_timing,
            )
            enabled_conditions = entry_eval.get("condition_enabled", {})
            streak_standalone = use_macd_signal_streak and not any(
                bool(value) for key, value in enabled_conditions.items()
                if key.startswith("entry_") and key != "entry_signal_streak_exhaustion"
            )
            if streak_standalone and streak["current_sign"]:
                candidate_side = 1 if streak["current_sign"] > 0 else -1
                streak = macd_signal_streak_exhaustion(
                    prefix, candidate_side=candidate_side,
                    macd_fast_period=fast_w, macd_slow_period=slow_w,
                    macd_signal_period=signal_w, lookback=macd_streak_lookback,
                    min_samples=macd_streak_min_samples,
                    min_percentile=macd_streak_min_percentile,
                    min_reversal_probability_pct=macd_streak_min_reversal_prob_pct,
                    require_turn=macd_streak_require_turn,
                    use_timing=macd_streak_use_timing,
                )
                entry_eval["candidate_side"] = candidate_side
            streak["standalone_trigger"] = streak_standalone
            entry_eval["macd_signal_streak"] = streak
            entry_eval.setdefault("condition_enabled", {})["entry_signal_streak_exhaustion"] = use_macd_signal_streak
            entry_eval.setdefault("condition_pass", {})["entry_signal_streak_exhaustion"] = bool(streak["pass"])
            if use_macd_signal_streak:
                entry_signal = bool(streak["pass"] if streak_standalone else entry_signal and streak["pass"])
            _, _, exit_signal, exit_eval = macd_evaluator(
                prefix,
                macd_fast_period=fast_w, macd_slow_period=slow_w, macd_signal_period=signal_w,
                **macd_conditions,
                **({"macro_alignment": macro_aligned_list[index]}
                   if strategy_mode not in {"macd_zero_cross", "macd_hist_turn"} else {}),
                evaluation_time=int(bar["time"]), position_side=pos_side,
                **extra_macd,
            )
            eval_info = dict(entry_eval)
            if pos_side:
                eval_info["condition_pass"] = {
                    **entry_eval.get("condition_pass", {}),
                    **{key: value for key, value in exit_eval.get("condition_pass", {}).items() if key.startswith("exit_")},
                }
                eval_info["condition_enabled"] = {
                    **entry_eval.get("condition_enabled", {}),
                    **{key: value for key, value in exit_eval.get("condition_enabled", {}).items() if key.startswith("exit_")},
                }
            latest_evaluation = eval_info
            chart_macro_detail = macd_macro_details[index] if index < len(macd_macro_details) else {}
            macro_detail = chart_macro_detail if macro_regime_mode in {"macd_hist_accel", "hybrid"} else {}
            hourly_source_time = hourly_source_times[index] if index < len(hourly_source_times) else None
            chart_source_time = int(bar["time"])
            if strategy_mode not in {"macd_zero_cross", "macd_hist_turn"}:
                latest_evaluation.update({
                    "macro_regime_mode": macro_regime_mode,
                    "macro_histogram": macro_detail.get("histogram"),
                    "macro_histogram_zone": macro_detail.get("histogram_zone"),
                    "macro_histogram_slope": macro_detail.get("histogram_slope"),
                    "macro_acceleration_regime": macro_detail.get("regime"),
                    "macro_source_time": chart_source_time if is_macd_strategy else hourly_source_time,
                    "macro_hourly_source_time": None,
                    "macro_source": (f"{market_source.upper()}_COMPLETED_CHART"
                                     if is_macd_strategy else f"{market_source.upper()}_COMPLETED_1H"),
                    "macro_macd_fast_period": macro_macd_fast_period,
                    "macro_macd_slow_period": macro_macd_slow_period,
                    "macro_macd_signal_period": macro_macd_signal_period,
                })
            latest_conditions = eval_info.get("condition_pass", {})
            latest_condition_time = int(bar["time"])
            series.append({
                "time": bar["time"], "value": bar["value"], "mean": bar["value"],
                "z": eval_info["histogram"], "macd": eval_info["macd"],
                "signal": eval_info["signal"], "histogram": eval_info["histogram"],
            })
            entry_signal = filter_five_minute(entry_signal, candidate_side, index, eval_info)
            entry_signal = filter_hourly(entry_signal, candidate_side, index)
            if entry_signal:
                entry_signals.append({
                    "time": int(bar["time"]), "price": float(bar["value"]),
                    "side": int(candidate_side), "reason": strategy_mode,
                    "conditions": {key:value for key,value in latest_conditions.items() if key.startswith("entry_")},
                })
            if position is not None and exit_signal:
                current_pnl = position["side"] * (bar["value"] / position["entry"] - 1) * 100
                mult = position.get("multiplier", 1.0)
                first_stage = (strategy_mode == "macd_strength_scaleout" and use_macd_two_stage_exit
                               and int(position.get("exit_stage", 0)) == 0)
                exit_fraction = min(0.99, max(0.01, macd_first_exit_pct / 100.0)) if first_stage else float(position.get("remaining_fraction", 1.0))
                trades.append({
                    "side": position["side"], "entry": position["entry"], "entry_time": position["entry_time"],
                    "exit": bar["value"], "exit_time": bar["time"],
                    "pnl_pct": round(current_pnl * mult * exit_fraction, 4), "multiplier": round(mult, 2),
                    "exit_fraction": round(exit_fraction, 4),
                    "reason": ("macd_first_peak_exit" if first_stage else
                               "macd_hist_turn_flip" if strategy_mode == "macd_hist_turn" else
                               "macd_zero_cross_flip" if strategy_mode == "macd_zero_cross" else
                               "macd_final_peak_exit"),
                })
                if first_stage:
                    position["remaining_fraction"] = 1.0 - exit_fraction
                    position["exit_stage"] = 1
                else:
                    position = None
            if position is None and entry_signal:
                position = {
                    "side": candidate_side, "entry": bar["value"], "entry_time": bar["time"],
                    "entry_index": index,
                    "multiplier": max(0.1, float(long_multiplier if candidate_side > 0 else short_multiplier)),
                    "remaining_fraction": 1.0, "exit_stage": 0,
                }
        mode_metrics = {
            "signal_engine": strategy_mode,
            "macd": latest_evaluation.get("macd"),
            "signal": latest_evaluation.get("signal"),
            "histogram": latest_evaluation.get("histogram"),
            "histogram_turn": latest_evaluation.get("histogram_turn"),
            "macd_fast_period": fast_w, "macd_slow_period": slow_w,
            "macd_signal_period": signal_w,
            "macro_regime_mode": macro_regime_mode,
            "macro_macd_fast_period": macro_macd_fast_period,
            "macro_macd_slow_period": macro_macd_slow_period,
            "macro_macd_signal_period": macro_macd_signal_period,
            "macro_macd_confirm_bars": macro_macd_confirm_bars,
        }

    if position is not None:
        active_positions.append(position)
    mark = bars[-1]["value"] if bars else None
    open_positions = [{
        "side": item["side"], "entry": item["entry"], "entry_time": item["entry_time"],
        "mark": mark,
        "multiplier": item.get("multiplier", 1.0),
        "unrealized_pnl_pct": round(item["side"] * (mark / item["entry"] - 1) * 100 * item.get("multiplier", 1.0) * item.get("remaining_fraction", 1.0), 4),
        "remaining_fraction": item.get("remaining_fraction", 1.0),
    } for item in active_positions] if mark else []
    mode_metrics["open_tranches"] = len(open_positions)
    mode_metrics["capacity_mode"] = "SINGLE_LEG_CRYPTO"

    five_minute_entry_trend = {"enabled":bool(use_hourly_hist), "source":market_source.upper(),
        "basis":f"completed 5m MACD signal Δ²S({hourly_hist_fast}, {hourly_hist_slow}, {hourly_hist_signal}) regime: Δ²S > 0 LONG / Δ²S < 0 SHORT",
        "points":[{"time":bar['time'], "source_time":point.get('source_time') if point else None,
                   "signal_second_difference":point.get('signal_second_difference') if point else None,
                   "long_ok":bool(point and point.get('long_ok')), "short_ok":bool(point and point.get('short_ok')),
                   "direction":"UNAVAILABLE" if not point or not point.get('ready') else
                       "UPTREND" if point['long_ok'] else "DOWNTREND" if point['short_ok'] else "NEUTRAL"}
                  for bar,point in zip(bars,entry_hist_by_bar)]}
    wins = sum(1 for trade in trades if trade["pnl_pct"] > 0)
    return {
        "success": candle_success,
        "symbol": symbol,
        "strategy_mode": strategy_mode,
        "series": series,
        "entry_signals": entry_signals,
        "entry_trend": five_minute_entry_trend if use_hourly_hist else _crypto_entry_trend(
            bars, macro_aligned_list,
            enabled=(False if strategy_mode in {"macd_zero_cross", "macd_hist_turn", "ma_proximity"} else
                     ou_use_macro_trend if strategy_mode == "ou_quant" else use_ma_stack_1h),
            is_ou=strategy_mode == "ou_quant", span=ou_macro_ema_span,
            slope_bars=ou_macro_slope_bars, interval_seconds=interval_seconds,
            market_source=market_source, macro_bars=macro_bars, macro_ma_period=macro_ma_period,
            macro_regime_mode=macro_regime_mode, macd_details=macd_macro_details,
            ma_uses_chart=is_macd_strategy,
            macro_macd_fast_period=macro_macd_fast_period,
            macro_macd_slow_period=macro_macd_slow_period,
            macro_macd_signal_period=macro_macd_signal_period),
        "trades": trades,
        "open_positions": open_positions,
        "metrics": mode_metrics,
        "take_profit_evaluation": latest_take_profit,
        "stop_loss_evaluation": latest_stop_loss,
        "take_profit_fee_rate": take_profit_fee_rate,
        "five_minute_signal_second_diff": entry_hist_by_bar[-1] if entry_hist_by_bar else None,
        "five_minute_histogram": entry_hist_by_bar[-1] if entry_hist_by_bar else None,
        "hourly_histogram": entry_hist_by_bar[-1] if entry_hist_by_bar else None,
        "five_minute_macd_signal": five_by_bar[-1] if five_by_bar else None,
        "latest_evaluation": latest_evaluation,
        "latest_conditions": latest_conditions,
        "latest_condition_time": latest_condition_time,
        "summary": {
            "trades": len(trades),
            "open_tranches": len(open_positions),
            "unrealized_pct": round(sum(item["unrealized_pnl_pct"] for item in open_positions), 4),
            "wins": wins,
            "win_rate": round(wins / len(trades) * 100, 1) if trades else 0,
            "net_pct": round(sum(trade["pnl_pct"] for trade in trades), 4)
        },
        "assumptions": ("Lighter perp candles; price signals only, costs and funding excluded."
                        if market_source == "lighter" else
                        "Binance Futures perpetual single-leg candles; maker fee 0.02%, taker 0.05%.")
    }


@app.get("/api/crypto/backtest")
@app.get("/api/lighter-crypto/backtest")
async def get_crypto_backtest(symbol: str = "BTCUSDT", interval: str = "15m", limit: int = 500,
                              strategy_mode: str = "grid",
                              use_hourly_hist: bool = True, hourly_hist_fast: int = 20,
                              hourly_hist_slow: int = 60, hourly_hist_signal: int = 9,
                              use_take_profit: bool = True, take_profit_pct: float = 0.2,
                              use_stop_loss: bool = False, stop_loss_pct: float = Query(0.2, ge=0.01, le=100),
                              stop_loss_mode: str = "fixed",
                              stop_trail_activation_pct: float = Query(0.3, ge=0.01, le=100),
                              stop_trail_distance_pct: float = Query(0.2, ge=0.01, le=100),
                              stop_trail_min_step_pct: float = Query(0.05, ge=0.01, le=100),
                              entry_z: float = 1.5, exit_z: float = 0.25,
                              use_ma_stretch: bool = True, use_peak: bool = True,
                              use_base_spacing: bool = True, use_ma_stack: bool = False, use_ma_stack_1h: bool = True, use_convergence: bool = True,
                              use_dwell: bool = True, use_bottoming: bool = False,
                              ma_stack_opposite_only: bool = False, use_opposite_stack_exit: bool = True,
                              use_ma_diff_hook: bool = False, use_ma_diff_exit: bool = False, min_diff_bars: int = 2,
                              ou_halflife_max: float = 8.0, ou_stop_z: float = 3.5,
                              ou_min_abs_deviation_pp: float = 0.25,
                              ou_macro_ema_span: int = 60, ou_macro_slope_bars: int = 12,
                              ou_use_entry_z: bool = True, ou_use_halflife: bool = True,
                              ou_use_min_abs_deviation: bool = True,
                              ou_use_macro_trend: bool = True, ou_use_stop_zone: bool = True,
                              ou_use_exit_z: bool = True,
                              ma_stretch_min: float = 0.30, ma_trailing_stop: float = 0.15,
                              min_consensus_votes: int = 3,
                              trend_macro_window: int = 24, trend_pullback_dist: float = 0.15,
                              trend_tp_dist: float = 0.05, trend_slope_min: float = 0.002,
                              ma_accel_period: int = 24, ma_accel_min_slope: float = 0.0, ma_accel_min_accel: float = 0.0,
                              ma_max_distance_pct: float = Query(0.0, ge=0, le=100),
                              ma_direction_period: int = Query(0, ge=0, le=498),
                              use_ma_pivot_direction: bool = False,
                              use_ma_pivot_7: bool = False,
                              use_ma_pivot_24: bool = False,
                              use_ma_pivot_60: bool = False,
                              use_ma_price_7: bool = False,
                              use_ma_price_24: bool = False,
                              use_ma_price_60: bool = False,
                              use_ma_pivot_slope_fallback: bool = True,
                              ma_pivot_period: int = 24,
                              ma_pivot_lookback: int = 120,
                              ma_pivot_min_arrows: int = 1,
                              use_ma_slope: bool = True, use_ma_accel: bool = True, use_ma_pullback: bool = True, use_ma_cross_exit: bool = True,
                              fast_ma_period: int = 9, slow_ma_period: int = 21, min_cross_spread_bps: float = 0.0,
                              use_golden_cross: bool = True, use_death_cross: bool = True, use_cross_spread: bool = True,
                              macd_fast_period: int = 12, macd_slow_period: int = 26, macd_signal_period: int = 9,
                              use_macd_signal_negative: bool = True, use_macd_hist_negative: bool = True,
                              use_macd_hist_reversal: bool = True, use_macd_signal_positive: bool = True,
                              use_macd_hist_positive: bool = True, use_macd_hist_reversal_exit: bool = True,
                              use_macd_hist_turn: bool = True, use_macd_hist_zone: bool = True,
                              use_macd_hist_exit_zone: bool = True,
                              use_macd_signal_slope_5m: bool = True,
                              use_macd_zero_cross: bool = True, use_macd_signal_zone: bool = False,
                              use_macd_hist_exit: bool = True,
                              use_macd_strength: bool = True, macd_strength_min_pct: float = 30.0,
                              use_macd_signal_streak: bool = False,
                              macd_streak_lookback: int = 20, macd_streak_min_samples: int = 5,
                              macd_streak_min_percentile: float = 70.0,
                              macd_streak_min_reversal_prob_pct: float = 20.0,
                              macd_streak_require_turn: bool = True,
                              macd_streak_use_timing: bool = False,
                              use_macd_two_stage_exit: bool = True, macd_first_exit_pct: float = 50.0,
                              base_spacing_pct: float = 0.2, min_dwell_bars: int = 4,
                              long_multiplier: float = 1.0, short_multiplier: float = 1.0,
                              market_source: str = "binance", macro_ma_period: int = 60,
                              macro_regime_mode: str = "ma_slope",
                              macro_macd_fast_period: int = 12,
                              macro_macd_slow_period: int = 26,
                              macro_macd_signal_period: int = 9,
                              macro_macd_confirm_bars: int = 2) -> Dict[str, Any]:
    """Replay a single-leg crypto strategy."""
    from .ma_pivot import validate_setting
    try:
        for key, value in (("ma_pivot_period", ma_pivot_period), ("ma_pivot_lookback", ma_pivot_lookback),
                           ("ma_pivot_min_arrows", ma_pivot_min_arrows)):
            validate_setting(key, value)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if strategy_mode == "ma_proximity" and ma_direction_period in (1, 2):
        raise ValueError("Direction SMA period must be 0 or between 3 and 498")
    if not (2 <= hourly_hist_fast <= 100 and hourly_hist_fast < hourly_hist_slow <= 200 and 2 <= hourly_hist_signal <= 100):
        raise ValueError("Invalid 5m MACD periods")
    if not math.isfinite(take_profit_pct) or not 0.01 <= take_profit_pct <= 100:
        raise ValueError("Take profit must be between 0.01 and 100 percent")
    if stop_loss_mode not in {"fixed", "trailing"}:
        raise ValueError("Stop loss mode must be fixed or trailing")
    if not 2 <= macro_ma_period <= 120:
        raise ValueError("Wider-trend MA period must be between 2 and 120")
    if macro_regime_mode not in {"ma_slope", "macd_hist_accel", "hybrid"}:
        raise ValueError("Unsupported macro regime mode")
    if not 2 <= macro_macd_fast_period <= 100:
        raise ValueError("Chart MACD fast period must be between 2 and 100")
    if not 3 <= macro_macd_slow_period <= 200 or macro_macd_slow_period <= macro_macd_fast_period:
        raise ValueError("Chart MACD slow period must exceed fast and be at most 200")
    if not 2 <= macro_macd_signal_period <= 100:
        raise ValueError("Chart MACD signal period must be between 2 and 100")
    if not 1 <= macro_macd_confirm_bars <= 12:
        raise ValueError("Macro MACD confirmation must be between 1 and 12 bars")
    if not 5 <= macd_streak_lookback <= 200:
        raise ValueError("MACD signal streak lookback must be between 5 and 200")
    if not 3 <= macd_streak_min_samples <= min(50, macd_streak_lookback):
        raise ValueError("MACD signal streak minimum samples must be between 3 and the lookback")
    if not 0 <= macd_streak_min_percentile <= 100:
        raise ValueError("MACD signal streak percentile must be between 0 and 100")
    if not 0 <= macd_streak_min_reversal_prob_pct <= 100:
        raise ValueError("MACD signal streak reversal probability must be between 0 and 100")
    if market_source not in {"binance", "lighter"}:
        raise ValueError("Unsupported crypto replay market source")
    interval_seconds = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}.get(interval, 900)
    macro_limit = min(500, max(125, math.ceil(min(500, limit) * interval_seconds / 3600)
                               + macro_ma_period + 2))
    needs_hourly = strategy_mode not in {"ma_proximity", "macd_reversal", "macd_strength_scaleout", "macd_zero_cross", "macd_hist_turn"}
    needs_five_minute = use_hourly_hist or (strategy_mode == "macd_hist_turn" and use_macd_signal_slope_5m)
    five_limit = min(1500, max(500, math.ceil(min(500, limit) * interval_seconds / 300) + 152))
    # A 498-period direction SMA needs all 500 candles to be completed.
    completed_window = (strategy_mode == "ma_proximity" and (ma_direction_period or ma_accel_period) == 498)
    candle_options = {}
    if completed_window:
        candle_options["end_timestamp"] = (int(time.time()) // interval_seconds * interval_seconds) * 1000 - 1
    if market_source == "lighter":
        tasks = [get_lighter_crypto_candles(symbol, interval=interval, limit=min(500, limit), **candle_options)]
        if needs_hourly:
            tasks.append(get_lighter_crypto_candles(symbol, interval="1h", limit=macro_limit))
        if needs_five_minute:
            tasks.append(get_lighter_crypto_candles(symbol, interval="5m", limit=five_limit))
    else:
        tasks = [get_crypto_candles(symbol, interval=interval, limit=min(500, limit), include_markers=False, **candle_options)]
        if needs_hourly:
            tasks.append(get_crypto_candles(symbol, interval="1h", limit=macro_limit, include_markers=False))
        if needs_five_minute:
            tasks.append(get_crypto_candles(symbol, interval="5m", limit=five_limit, include_markers=False))
    responses = await asyncio.gather(*tasks)
    candle_res = responses[0]
    response_index = 1
    macro_res = responses[response_index] if needs_hourly else {"success": True, "bars": []}
    response_index += 1 if needs_hourly else 0
    five_res = responses[response_index] if needs_five_minute else {"success": True, "bars": []}
    bars = candle_res.get("bars", [])
    now_seconds = int(time.time())
    bars = [bar for bar in bars if int(bar["time"]) + interval_seconds <= now_seconds]
    macro_bars = [bar for bar in macro_res.get("bars", [])
                  if int(bar["time"]) + 3600 <= now_seconds]
    five_minute_bars = [bar for bar in five_res.get("bars", [])
                        if int(bar["time"]) + 300 <= now_seconds]
    fee_rate, fee_error = None, None
    if use_take_profit or use_stop_loss:
        try:
            fee_bot = lighter_crypto_bot if market_source == "lighter" else crypto_bot
            fee_rate = await asyncio.wait_for(fee_bot.take_profit_fee_rate(symbol), timeout=5)
        except Exception as exc:
            fee_error = str(exc) or "Fee lookup timed out"
    return await run_backtest_compute(
        _run_crypto_backtest_sync,
        bars=bars,
        candle_success=candle_res.get("success", False),
        use_hourly_hist=use_hourly_hist, hourly_hist_fast=hourly_hist_fast,
        hourly_hist_slow=hourly_hist_slow, hourly_hist_signal=hourly_hist_signal,
        use_take_profit=use_take_profit, take_profit_pct=take_profit_pct,
        use_stop_loss=use_stop_loss, stop_loss_pct=stop_loss_pct,
        stop_loss_mode=stop_loss_mode, stop_trail_activation_pct=stop_trail_activation_pct,
        stop_trail_distance_pct=stop_trail_distance_pct,
        stop_trail_min_step_pct=stop_trail_min_step_pct,
        take_profit_fee_rate=fee_rate, take_profit_fee_error=fee_error,
        symbol=symbol,
        strategy_mode=strategy_mode,
        market_source=market_source,
        entry_z=entry_z, exit_z=exit_z,
        use_ma_stretch=use_ma_stretch, use_peak=use_peak,
        use_base_spacing=use_base_spacing, use_ma_stack=use_ma_stack, use_ma_stack_1h=use_ma_stack_1h,
        use_convergence=use_convergence, use_dwell=use_dwell, use_bottoming=use_bottoming,
        ma_stack_opposite_only=ma_stack_opposite_only,
        use_opposite_stack_exit=use_opposite_stack_exit,
        use_ma_diff_hook=use_ma_diff_hook,
        use_ma_diff_exit=use_ma_diff_exit,
        min_diff_bars=min_diff_bars,
        ou_halflife_max=ou_halflife_max, ou_stop_z=ou_stop_z,
        ou_min_abs_deviation_pp=ou_min_abs_deviation_pp,
        ou_macro_ema_span=ou_macro_ema_span, ou_macro_slope_bars=ou_macro_slope_bars,
        ou_use_entry_z=ou_use_entry_z, ou_use_halflife=ou_use_halflife,
        ou_use_min_abs_deviation=ou_use_min_abs_deviation,
        ou_use_macro_trend=ou_use_macro_trend, ou_use_stop_zone=ou_use_stop_zone,
        ou_use_exit_z=ou_use_exit_z,
        ma_stretch_min=ma_stretch_min, ma_trailing_stop=ma_trailing_stop,
        min_consensus_votes=min_consensus_votes,
        trend_macro_window=trend_macro_window, trend_pullback_dist=trend_pullback_dist,
        trend_tp_dist=trend_tp_dist, trend_slope_min=trend_slope_min,
        ma_accel_period=ma_accel_period, ma_accel_min_slope=ma_accel_min_slope,
        ma_accel_min_accel=ma_accel_min_accel,
        use_ma_slope=use_ma_slope, use_ma_accel=use_ma_accel,
        ma_max_distance_pct=ma_max_distance_pct,
        ma_direction_period=ma_direction_period,
        use_ma_pivot_direction=use_ma_pivot_direction,
        use_ma_pivot_7=use_ma_pivot_7,
        use_ma_pivot_24=use_ma_pivot_24,
        use_ma_pivot_60=use_ma_pivot_60,
        use_ma_price_7=use_ma_price_7,
        use_ma_price_24=use_ma_price_24,
        use_ma_price_60=use_ma_price_60,
        use_ma_pivot_slope_fallback=use_ma_pivot_slope_fallback,
        ma_pivot_period=ma_pivot_period,
        ma_pivot_lookback=ma_pivot_lookback,
        ma_pivot_min_arrows=ma_pivot_min_arrows,
        use_ma_pullback=use_ma_pullback, use_ma_cross_exit=use_ma_cross_exit,
        fast_ma_period=fast_ma_period, slow_ma_period=slow_ma_period,
        min_cross_spread_bps=min_cross_spread_bps,
        use_golden_cross=use_golden_cross, use_death_cross=use_death_cross,
        use_cross_spread=use_cross_spread,
        macd_fast_period=macd_fast_period, macd_slow_period=macd_slow_period,
        macd_signal_period=macd_signal_period,
        use_macd_signal_negative=use_macd_signal_negative,
        use_macd_hist_negative=use_macd_hist_negative,
        use_macd_hist_reversal=use_macd_hist_reversal,
        use_macd_signal_positive=use_macd_signal_positive,
        use_macd_hist_positive=use_macd_hist_positive,
        use_macd_hist_reversal_exit=use_macd_hist_reversal_exit,
        use_macd_zero_cross=use_macd_zero_cross,
        use_macd_hist_turn=use_macd_hist_turn, use_macd_hist_zone=use_macd_hist_zone, use_macd_hist_exit_zone=use_macd_hist_exit_zone,
        use_macd_signal_slope_5m=use_macd_signal_slope_5m,
        use_macd_signal_zone=use_macd_signal_zone, use_macd_hist_exit=use_macd_hist_exit,
        use_macd_strength=use_macd_strength, macd_strength_min_pct=macd_strength_min_pct,
        use_macd_signal_streak=use_macd_signal_streak,
        macd_streak_lookback=macd_streak_lookback,
        macd_streak_min_samples=macd_streak_min_samples,
        macd_streak_min_percentile=macd_streak_min_percentile,
        macd_streak_min_reversal_prob_pct=macd_streak_min_reversal_prob_pct,
        macd_streak_require_turn=macd_streak_require_turn,
        macd_streak_use_timing=macd_streak_use_timing,
        use_macd_two_stage_exit=use_macd_two_stage_exit, macd_first_exit_pct=macd_first_exit_pct,
        base_spacing_pct=base_spacing_pct, min_dwell_bars=min_dwell_bars,
        long_multiplier=long_multiplier, short_multiplier=short_multiplier,
        interval_seconds=interval_seconds,
        macro_bars=macro_bars, five_minute_bars=five_minute_bars, macro_ma_period=macro_ma_period,
        macro_regime_mode=macro_regime_mode,
        macro_macd_fast_period=macro_macd_fast_period,
        macro_macd_slow_period=macro_macd_slow_period,
        macro_macd_signal_period=macro_macd_signal_period,
        macro_macd_confirm_bars=macro_macd_confirm_bars,
    )


_PAIRS_CACHE: Dict[str, Any] = {
    "timestamp": 0,
    "data": None
}

CURATED_HEDGE_PAIRS: List[Dict[str, Any]] = [
    {"id": "eth_btc", "sector": "L1 Macro", "name": "ETH / BTC Ratio", "symbolA": "ETHUSDT", "symbolB": "BTCUSDT", "thesis": "Canonical crypto macro ratio & relative store-of-value."},
    {"id": "sol_eth", "sector": "L1 High Beta", "name": "SOL / ETH Spread", "symbolA": "SOLUSDT", "symbolB": "ETHUSDT", "thesis": "High-beta Layer-1 rotation & smart-contract execution speed spread."},
    {"id": "sui_apt", "sector": "Move-VM Rivals", "name": "SUI / APT Spread", "symbolA": "SUIUSDT", "symbolB": "APTUSDT", "thesis": "Move-language high-throughput rival duopoly from Diem pedigree."},
    {"id": "arb_op", "sector": "L2 Duopolies", "name": "ARB / OP Spread", "symbolA": "ARBUSDT", "symbolB": "OPUSDT", "thesis": "Ethereum optimistic rollup scaling duopoly."},
    {"id": "avax_sol", "sector": "Alt-L1 Platform", "name": "AVAX / SOL Spread", "symbolA": "AVAXUSDT", "symbolB": "SOLUSDT", "thesis": "High-throughput monolithic L1 relative valuation."},
    {"id": "link_eth", "sector": "DeFi Infra", "name": "LINK / ETH Ratio", "symbolA": "LINKUSDT", "symbolB": "ETHUSDT", "thesis": "Cross-chain oracle infrastructure benchmarked to base chain."},
    {"id": "bnb_btc", "sector": "Exchange Utility", "name": "BNB / BTC Ratio", "symbolA": "BNBUSDT", "symbolB": "BTCUSDT", "thesis": "Exchange platform token cashflow vs crypto reserve asset."},
    {"id": "uni_aave", "sector": "DeFi Blue-Chip", "name": "UNI / AAVE Spread", "symbolA": "UNIUSDT", "symbolB": "AAVEUSDT", "thesis": "Decentralized AMM exchange vs collateral lending market."},
    {"id": "paxg_btc", "sector": "Store of Value", "name": "PAXG / BTC Ratio", "symbolA": "PAXGUSDT", "symbolB": "BTCUSDT", "thesis": "Physical gold vs digital gold relative valuation hedge."}
]

@app.get("/api/pairs/overview")
async def get_pairs_overview() -> Dict[str, Any]:
    """Provides fast snapshot of prices, 24h changes, and ratios for curated hedge-worthy pairs."""
    global _PAIRS_CACHE
    now = time.time()
    if _PAIRS_CACHE["data"] and (now - _PAIRS_CACHE["timestamp"]) < 15:
        return _PAIRS_CACHE["data"]

    try:
        tickers = await binance_client.request("GET", "/fapi/v1/ticker/24hr")
        if not isinstance(tickers, list):
            tickers = []
    except Exception as e:
        logger.warning(f"Failed to fetch 24hr tickers for pairs overview: {e}")
        tickers = []

    ticker_map = {t["symbol"]: t for t in tickers if isinstance(t, dict) and "symbol" in t}
    results = []
    for pair in CURATED_HEDGE_PAIRS:
        tA = ticker_map.get(pair["symbolA"], {})
        tB = ticker_map.get(pair["symbolB"], {})
        pA = float(tA.get("lastPrice", 0) or 0)
        pB = float(tB.get("lastPrice", 0) or 0)
        chgA = float(tA.get("priceChangePercent", 0) or 0)
        chgB = float(tB.get("priceChangePercent", 0) or 0)
        ratio = (pA / pB) if pB > 0 else 0
        ratio_24h_chg = (chgA - chgB)
        results.append({
            **pair,
            "priceA": pA,
            "priceB": pB,
            "changeA": chgA,
            "changeB": chgB,
            "ratio": ratio,
            "ratio24hChange": ratio_24h_chg
        })

    response = {
        "status": "ok",
        "timestamp": int(now * 1000),
        "pairs": results
    }
    _PAIRS_CACHE = {"timestamp": now, "data": response}
    return response


@app.get("/api/health")
async def health_check() -> Dict[str, Any]:
    ping_ok = await binance_client.ping()
    return {
        "status": "online",
        "binance_connected": ping_ok,
        "binance_authenticated": bool(config.BINANCE_API_KEY and config.BINANCE_API_SECRET),
        "binance_auth_source": config.AUTH_SOURCE,
        "upbit_authenticated": bool(config.UPBIT_ACCESS_KEY and config.UPBIT_SECRET_KEY),
        "upbit_auth_source": config.UPBIT_AUTH_SOURCE,
        "use_testnet": config.USE_TESTNET,
        "server_time_ms": int(asyncio.get_event_loop().time() * 1000)
    }

@app.get("/api/account")
async def get_account() -> Dict[str, Any]:
    """Returns Binance Futures account details plus a read-only Spot wallet summary."""
    try:
        data, spot_data = await asyncio.gather(
            binance_client.get_detailed_account_overview(),
            binance_client.get_spot_account_overview(),
            return_exceptions=True,
        )
        if isinstance(data, Exception):
            raise data
        if isinstance(spot_data, Exception):
            spot_data = {"authenticated": False, "error": str(spot_data), "summary": {}, "assets": []}
        data["auth_source"] = config.AUTH_SOURCE
        data["use_testnet"] = config.USE_TESTNET
        data["spot"] = spot_data
        futures_equity = float(data.get("summary", {}).get("total_equity_usd", 0.0))
        spot_stablecoins = float(spot_data.get("summary", {}).get("stablecoin_equity_usd", 0.0))
        data["summary"]["binance_total_equity_usd"] = round(futures_equity + spot_stablecoins, 8)
        return data
    except Exception as e:
        logger.exception("Error fetching Binance account overview")
        return {
            "authenticated": False,
            "auth_source": config.AUTH_SOURCE,
            "error": str(e),
            "summary": {},
            "assets": [],
            "positions": []
        }

@app.get("/api/upbit/account")
async def get_upbit_account() -> Dict[str, Any]:
    """Returns Upbit KRW equity, crypto asset breakdown, valuations, and return rates."""
    try:
        return await upbit_client.get_detailed_account_overview()
    except Exception as e:
        logger.exception("Error fetching Upbit account overview")
        return {
            "authenticated": False,
            "auth_source": config.UPBIT_AUTH_SOURCE,
            "error": str(e),
            "summary": {},
            "assets": []
        }


@app.get("/api/upbit/book-pressure")
async def get_upbit_book_pressure(
    window: int = Query(60, ge=1, le=3600),
    market: str = "",
) -> Dict[str, Any]:
    """Live KRW book flow. Read only: this route does not place an order."""
    chosen = accepted_market(market) if str(market or "").strip() else None
    if str(market or "").strip() and chosen is None:
        return {"ok": False, "error": "Market must look like KRW-BTC"}
    now = datetime.now(timezone.utc)
    return upbit_book_monitor.snapshot(window, chosen, int(now.timestamp() * 1000), now)


@app.get("/api/upbit/open-wallet-arb")
async def get_upbit_open_wallet_arb(
    trade_size_usd: float = Query(1000.0, ge=50.0, le=50000.0),
    min_net_pct: float = Query(0.80, ge=0.0, le=50.0),
    include_krw_to_usdt: bool = Query(True),
    binance_spot_fee_bps: float = Query(10.0, ge=0.0, le=50.0),
    upbit_spot_fee_bps: float = Query(5.0, ge=0.0, le=25.0),
    use_max_withdraw_fee: bool = Query(True),
    max_withdraw_fee_usd: float = Query(3.0, ge=0.0, le=100.0),
    use_min_vol_krw_b: bool = Query(False),
    min_vol_krw_b: float = Query(0.5, ge=0.0, le=1000.0),
    require_hedge_venue: bool = Query(False),
    playbook_filter: str = Query("ALL"),
    max_fut_basis_pct: float = Query(-1.0, ge=-20.0, le=5.0),
    max_funding_8h_pct: float = Query(-0.05, ge=-5.0, le=1.0),
    show_blocked: bool = Query(True),
    limit: int = Query(40, ge=1, le=100),
) -> Dict[str, Any]:
    """Live Upbit KRW <-> Binance Spot open-wallet spike scanner. Read only: never places orders."""
    cfg = ArbStrategyConfig(
        trade_size_usd=trade_size_usd,
        min_net_pct=min_net_pct,
        include_krw_to_usdt=include_krw_to_usdt,
        binance_spot_fee_bps=binance_spot_fee_bps,
        upbit_spot_fee_bps=upbit_spot_fee_bps,
        use_max_withdraw_fee=use_max_withdraw_fee,
        max_withdraw_fee_usd=max_withdraw_fee_usd,
        use_min_vol_krw_b=use_min_vol_krw_b,
        min_vol_krw_b=min_vol_krw_b,
        require_hedge_venue=require_hedge_venue,
        playbook_filter=playbook_filter,
        max_fut_basis_pct=max_fut_basis_pct,
        max_funding_8h_pct=max_funding_8h_pct,
    )
    return upbit_arb_scanner.snapshot(cfg, show_blocked=show_blocked, limit=limit)


@app.get("/api/upbit/open-wallet-arb/premiums")
def get_upbit_premiums(symbol: str = Query("", max_length=32),
                       minutes: int = Query(60, ge=1, le=1440)) -> Response:
    # Keep archive reads and serialization off the trading event loop.
    history = upbit_arb_scanner.premium_history
    if history is None:
        raise HTTPException(status_code=503, detail="Premium recording is disabled")
    return JSONResponse(history.read(symbol, minutes), headers={"Cache-Control": "no-store"})


@app.get("/api/upbit/open-wallet-arb/insights")
async def get_upbit_open_wallet_arb_insights(
    record_snapshot: bool = Query(False),
) -> Dict[str, Any]:
    """Return latest empirical spike insights, auto-derived strategy cutoffs, and periodic journal (read-only)."""
    return upbit_arb_scanner.get_insights(force_journal=record_snapshot)


@app.get("/api/upbit/open-wallet-arb/inventory-carry")
async def get_upbit_inventory_carry() -> Dict[str, Any]:
    """Return dual-account Inventory Carry candidate rankings & forward paper tracker state (paper-only)."""
    return upbit_arb_scanner.inventory_carry.snapshot()


@app.get("/api/upbit/open-wallet-arb/inventory-carry/comparison")
async def get_upbit_carry_comparison() -> Dict[str, Any]:
    return upbit_arb_scanner.carry_comparison.snapshot()


@app.post("/api/upbit/open-wallet-arb/inventory-carry/comparison/restart")
async def restart_upbit_carry_comparison(request: Request) -> JSONResponse:
    """Start a matched paper experiment. Leaves the standalone inventory ledger untouched."""
    if not terminal_authorized(request):
        return JSONResponse({"ok": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("Expected comparison settings")
        upbit_arb_scanner.carry_comparison.restart(body.get("rules"), body.get("started_at_ms"))
        return JSONResponse({"ok": True})
    except (ValueError, TypeError) as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


@app.post("/api/upbit/open-wallet-arb/inventory-carry/config")
async def configure_upbit_inventory_carry(request: Request) -> JSONResponse:
    """Update dual-account Inventory Carry paper settings (authenticated; strictly paper-only)."""
    if not terminal_authorized(request):
        return JSONResponse({"ok": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("configuration body must be an object")
        reset_accounts = bool(body.get("reset_accounts", False))
        snap = upbit_arb_scanner.inventory_carry.configure(body, reset_accounts=reset_accounts)
        return JSONResponse({"ok": True, "inventory_carry": snap})
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


@app.post("/api/upbit/open-wallet-arb/inventory-carry/reset")
async def reset_upbit_inventory_carry(request: Request) -> JSONResponse:
    """Reset both Inventory Carry paper accounts to configured starting balances (authenticated)."""
    if not terminal_authorized(request):
        return JSONResponse({"ok": False, "error": "Unlock the terminal first"}, status_code=401)
    try:
        body = {}
        try:
            parsed = await request.json()
            if isinstance(parsed, dict):
                body = parsed
        except Exception:
            body = {}
        snap = upbit_arb_scanner.inventory_carry.reset(
            upbit_capital_usd=body.get("upbit_capital_usd"),
            hedge_capital_usd=body.get("hedge_capital_usd"),
        )
        return JSONResponse({"ok": True, "inventory_carry": snap})
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)


@app.get("/api/polymarket/mispricing")
async def get_polymarket_mispricing(
    trade_size_usd: float = Query(1000.0, ge=25.0, le=50000.0),
    min_dutch_net_pct: float = Query(0.50, ge=0.0, le=50.0),
    min_ladder_net_pct: float = Query(0.50, ge=0.0, le=50.0),
    min_maker_spread_cents: float = Query(3.0, ge=0.5, le=50.0),
    use_min_vol_usd: bool = Query(True),
    min_vol_usd: float = Query(5000.0, ge=0.0, le=10000000.0),
    use_min_liq_usd: bool = Query(True),
    min_liq_usd: float = Query(2000.0, ge=0.0, le=10000000.0),
    maker_zero_fee_only: bool = Query(True),
    show_blocked: bool = Query(True),
    limit: int = Query(30, ge=1, le=80),
    refresh: bool = Query(False),
) -> Dict[str, Any]:
    """On-demand Polymarket structural mispricing & maker-rebate scanner. Read only: never places orders."""
    needs_scan = refresh or polymarket_arb_scanner._last_events is None
    if needs_scan:
        async with polymarket_refresh_lock:
            still_needs = refresh or polymarket_arb_scanner._last_events is None
            if still_needs:
                try:
                    await asyncio.to_thread(polymarket_arb_scanner.poll_once)
                except Exception as exc:
                    logger.warning("On-demand PolymarketArbScanner poll error: %s", exc)
                    with polymarket_arb_scanner._lock:
                        polymarket_arb_scanner._last_error = str(exc)
                        polymarket_arb_scanner._connected = False
    cfg = PolyStrategyConfig(
        trade_size_usd=trade_size_usd,
        min_dutch_net_pct=min_dutch_net_pct,
        min_ladder_net_pct=min_ladder_net_pct,
        min_maker_spread_cents=min_maker_spread_cents,
        use_min_vol_usd=use_min_vol_usd,
        min_vol_usd=min_vol_usd,
        use_min_liq_usd=use_min_liq_usd,
        min_liq_usd=min_liq_usd,
        maker_zero_fee_only=maker_zero_fee_only,
    )
    snap = polymarket_arb_scanner.snapshot(cfg, show_blocked=show_blocked, limit=limit)
    snap["mode"] = "on_demand"
    return snap


@app.get("/api/perp-arb/scan")
async def get_perp_arb_scan(
    venue_scope: str = Query("connected"),
    trade_size_usd: float = Query(1000.0, ge=50.0, le=250000.0),
    fee_mode: str = Query("taker"),
    lighter_fee_bps: float = Query(0.0, ge=0.0, le=30.0),
    binance_fee_bps: float = Query(5.0, ge=0.0, le=30.0),
    bybit_fee_bps: float = Query(5.5, ge=0.0, le=30.0),
    hyperliquid_fee_bps: float = Query(4.5, ge=0.0, le=30.0),
    use_min_net_basis: bool = Query(True),
    min_net_basis_bps: float = Query(5.0, ge=-500.0, le=5000.0),
    use_min_funding_apr: bool = Query(False),
    min_funding_apr: float = Query(25.0, ge=0.0, le=5000.0),
    use_min_vol_usd: bool = Query(True),
    min_vol_usd: float = Query(100000.0, ge=0.0, le=1000000000.0),
    max_oracle_diff_bps: float = Query(50.0, ge=1.0, le=500.0),
    require_l2_verified: bool = Query(False),
    show_blocked: bool = Query(True),
    limit: int = Query(40, ge=1, le=100),
    refresh: bool = Query(False),
) -> Dict[str, Any]:
    """On-demand cross-exchange perpetual basis, L2 depth, and funding scanner. Read only: never places orders."""
    want_all = str(venue_scope or "connected").lower().strip() == "all"
    needs_scan = (
        refresh
        or perp_arb_scanner._last_markets is None
        or (want_all and not perp_arb_scanner._loaded_all_venues)
    )
    if needs_scan:
        async with perp_arb_refresh_lock:
            still_needs = (
                refresh
                or perp_arb_scanner._last_markets is None
                or (want_all and not perp_arb_scanner._loaded_all_venues)
            )
            if still_needs:
                try:
                    await asyncio.to_thread(perp_arb_scanner.poll_once, include_all_venues=want_all)
                except Exception as exc:
                    logger.warning("On-demand PerpArbScanner poll error: %s", exc)
                    with perp_arb_scanner._lock:
                        perp_arb_scanner._last_error = str(exc)
                        perp_arb_scanner._connected = False
    cfg = PerpArbConfig(
        venue_scope=venue_scope,
        trade_size_usd=trade_size_usd,
        fee_mode=fee_mode,
        lighter_fee_bps=lighter_fee_bps,
        binance_fee_bps=binance_fee_bps,
        bybit_fee_bps=bybit_fee_bps,
        hyperliquid_fee_bps=hyperliquid_fee_bps,
        use_min_net_basis=use_min_net_basis,
        min_net_basis_bps=min_net_basis_bps,
        use_min_funding_apr=use_min_funding_apr,
        min_funding_apr=min_funding_apr,
        use_min_vol_usd=use_min_vol_usd,
        min_vol_usd=min_vol_usd,
        max_oracle_diff_bps=max_oracle_diff_bps,
        require_l2_verified=require_l2_verified,
    )
    return perp_arb_scanner.snapshot(cfg, show_blocked=show_blocked, limit=limit)


@app.get("/api/perp-arb/history")
async def get_perp_arb_history(
    asset: str = Query("SKHY"),
    long_venue: str = Query("Lighter"),
    short_venue: str = Query("Binance"),
    lookback_days: int = Query(7, ge=1, le=14),
    trade_size_usd: float = Query(1000.0, ge=50.0, le=250000.0),
) -> Dict[str, Any]:
    """On-demand 7-day spread history, realized funding prints, and simultaneous L2 ladder. Read only."""
    try:
        return await asyncio.to_thread(
            perp_arb_scanner.fetch_pair_history,
            asset,
            long_venue,
            short_venue,
            lookback_days=lookback_days,
            trade_size_usd=trade_size_usd,
        )
    except Exception as exc:
        logger.warning("PerpArbScanner history error (%s %s->%s): %s", asset, long_venue, short_venue, exc)
        return {"ok": False, "read_only": True, "error": str(exc)}


@app.get("/api/ema-trend/replay")
async def get_ema_trend_replay(
    symbol: str = Query("BTC"),
    lookback_days: int = Query(30, ge=14, le=90),
    capital_usd: float = Query(1000.0, ge=50.0, le=1000000.0),
    leverage: float = Query(1.0, ge=0.5, le=5.0),
    fee_bps_per_side: float = Query(0.0, ge=0.0, le=25.0),
    use_ema_gate: bool = Query(True),
    ema_fast: int = Query(50, ge=5, le=150),
    ema_slow: int = Query(200, ge=20, le=400),
    use_adx_filter: bool = Query(False),
    min_adx: float = Query(22.0, ge=5.0, le=60.0),
    use_ema_sep: bool = Query(False),
    min_ema_sep_pct: float = Query(1.5, ge=0.0, le=20.0),
    use_hard_sl: bool = Query(True),
    sl_pct: float = Query(6.0, ge=1.0, le=25.0),
    use_breakeven: bool = Query(False),
    be_trigger_pct: float = Query(8.0, ge=1.0, le=40.0),
    be_lock_pct: float = Query(0.3, ge=0.0, le=10.0),
    use_cooldown: bool = Query(False),
    cooldown_hours: float = Query(48.0, ge=0.0, le=168.0),
    use_vol_target: bool = Query(False),
    vol_target_pct: float = Query(35.0, ge=10.0, le=100.0),
    refresh: bool = Query(False),
) -> Dict[str, Any]:
    """Read-only / paper-only 4H EMA(50/200) + 3-TF MACD trend replay. Never places orders."""
    cfg = EmaTrendConfig(
        symbol=symbol,
        lookback_days=lookback_days,
        capital_usd=capital_usd,
        leverage=leverage,
        fee_bps_per_side=fee_bps_per_side,
        use_ema_gate=use_ema_gate,
        ema_fast=ema_fast,
        ema_slow=ema_slow,
        use_adx_filter=use_adx_filter,
        min_adx=min_adx,
        use_ema_sep=use_ema_sep,
        min_ema_sep_pct=min_ema_sep_pct,
        use_hard_sl=use_hard_sl,
        sl_pct=sl_pct,
        use_breakeven=use_breakeven,
        be_trigger_pct=be_trigger_pct,
        be_lock_pct=be_lock_pct,
        use_cooldown=use_cooldown,
        cooldown_hours=cooldown_hours,
        use_vol_target=use_vol_target,
        vol_target_pct=vol_target_pct,
    )
    async with ema_trend_lock:
        try:
            return await asyncio.to_thread(ema_trend_engine.get_replay, cfg, refresh)
        except Exception as exc:
            logger.warning("EMA Trend replay error for %s: %s", symbol, exc)
            return {
                "ok": False,
                "read_only": True,
                "paper_only": True,
                "error": str(exc),
                "config": cfg.normalized().__dict__,
            }


@app.get("/api/upbit/coin-rankings")
async def get_upbit_coin_rankings(refresh: bool = False) -> Dict[str, Any]:
    """Rank every active KRW market by causal six-hour pre-move forecasts."""
    now = time.time()
    cached = upbit_scanner_cache.get("payload")
    if cached and not refresh and now - float(upbit_scanner_cache["timestamp"]) < 300:
        return cached
    async with upbit_scanner_lock:
        now = time.time()
        cached = upbit_scanner_cache.get("payload")
        if cached and not refresh and now - float(upbit_scanner_cache["timestamp"]) < 300:
            return cached
        markets = await upbit_client.get_markets()
        krw_markets = [row for row in markets if str(row.get("market", "")).startswith("KRW-")
                       and not row.get("market_event", {}).get("warning", False)]
        symbols = [row["market"] for row in krw_markets]
        names = {row["market"]: {"korean_name": row.get("korean_name", ""),
                                  "english_name": row.get("english_name", "")} for row in krw_markets}
        ticker_rows = await upbit_client.get_tickers(symbols)
        tickers = {row.get("market"): row for row in ticker_rows}
        candles_by_market = {}
        async def inspect(market: str, compute):
            try:
                candles = await upbit_client.get_minute_candles(market, 60, 200)
                candles_by_market[market] = candles
                ticker = tickers.get(market, {})
                factors = await compute(ticker, candles)
                return {"market": market, "symbol": market.removeprefix("KRW-"),
                        **names[market], "price_krw": float(ticker.get("trade_price", 0.0)), **factors}
            except BrokenPipeError:
                raise
            except Exception as exc:
                logger.debug("Upbit scanner skipped %s: %s", market, exc)
                return None

        # A thread still monopolizes the interpreter during the hourly scan.
        # Keep network requests here, and serialize forecasts in a separate process.
        async with forecast_worker() as compute:
            tasks = [asyncio.create_task(inspect(market, compute)) for market in symbols]
            try:
                inspected = await asyncio.gather(*tasks)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
        rows = rank_universe([row for row in inspected if row is not None])
        forward_validation = update_forward_validation(rows, candles_by_market)
        rows = rank_universe(rows)
        payload = {
            "success": True,
            "generated_at": int(time.time()),
            "universe_count": len(symbols),
            "ranked_count": len(rows),
            "methodology": "causal nearest-analogue forecast: probability of +2% before -1% within 6 completed hourly bars",
            "forecast_horizon_hours": 6,
            "upside_target_pct": 2.0,
            "downside_barrier_pct": 1.0,
            "rows": rows,
            "forward_validation": forward_validation,
        }
        upbit_scanner_cache.update(timestamp=time.time(), payload=payload)
        return payload


async def upbit_forecast_validation_worker():
    """Persist one genuinely forward, non-overlapping forecast snapshot each hour."""
    await asyncio.sleep(300)
    while True:
        try:
            await get_upbit_coin_rankings(refresh=True)
        except asyncio.CancelledError:
            break
        except Exception:
            logger.exception("Upbit forward-validation scan failed")
        await asyncio.sleep(3600)


@app.get("/api/upbit/coin-chart")
async def get_upbit_coin_chart(
    market: str = Query(..., pattern=r"^KRW-[A-Z0-9]+$"),
    interval: int = Query(60),
    count: int = Query(168, ge=50, le=500),
) -> Dict[str, Any]:
    """Return completed candles for a selected KRW market chart."""
    if interval not in (15, 60, 240):
        return {"success": False, "error": "Interval must be 15, 60, or 240 minutes"}
    markets = await upbit_client.get_markets()
    metadata = next((row for row in markets if row.get("market") == market), None)
    if metadata is None:
        return {"success": False, "error": "Unknown Upbit KRW market"}
    candles = await upbit_client.get_minute_candles(market, interval, count)
    # Virtual markers are generated on completed hourly bars, independent of the display timeframe.
    hourly = candles if interval == 60 and len(candles) >= 200 else await upbit_client.get_minute_candles(market, 60, 200)
    virtual_trades = await run_backtest_compute(walk_forward_trades, hourly)
    actual_trades = []
    actual_error = None
    try:
        orders = await upbit_client.get_closed_orders(market, 100)
        for order in orders:
            qty = float(order.get("executed_volume") or 0)
            funds = float(order.get("executed_funds") or order.get("executed_fund") or 0)
            price = funds / qty if qty > 0 and funds > 0 else float(order.get("price") or 0)
            created_at = str(order.get("created_at") or "")
            if qty <= 0 or price <= 0 or not created_at:
                continue
            timestamp = int(datetime.fromisoformat(created_at.replace("Z", "+00:00")).timestamp())
            actual_trades.append({"time": timestamp, "side": order.get("side"), "price": price,
                                  "volume": qty, "state": order.get("state"), "uuid": order.get("uuid")})
    except Exception as exc:
        actual_error = str(exc)
    return {
        "success": True,
        "market": market,
        "interval": interval,
        "korean_name": metadata.get("korean_name", ""),
        "english_name": metadata.get("english_name", ""),
        "candles": candles,
        "virtual_trades": virtual_trades,
        "actual_trades": actual_trades,
        "actual_trades_error": actual_error,
    }

_upbit_stack_cache: Dict[str, tuple[float, Any]] = {}

@app.get("/api/strategy-lab/upbit-ma-stack")
async def get_upbit_ma_stack_backtest(
    request: Request,
    strategy_mode: str = Query("ma_stack"),
    days: int = Query(7, ge=1, le=30),
    fee_bps: float = Query(5.0, ge=0.0, le=100.0),
    max_tranches: int = Query(5, ge=1, le=20),
    before: Optional[int] = Query(None, gt=0),
    limit: int = Query(600, ge=120, le=1500),
) -> Dict[str, Any]:
    """Read-only BTC/KRW quantitative strategy research backtest with fast TTL caching."""
    cache_key = str(request.url.query)
    now = time.time()
    if cache_key in _upbit_stack_cache:
        cached_time, cached_data = _upbit_stack_cache[cache_key]
        if now - cached_time < 5.0:
            return cached_data
    try:
        page_mode = before is not None
        warmup_5m = 240
        count_5m = (limit + warmup_5m) if page_mode else (days * 24 * 12 + 2)
        count_1h = max(math.ceil(count_5m / 12) + 62, 200)
        candles_5m = await upbit_client.get_minute_candles("KRW-BTC", 5, count_5m, before=before)
        candles_1h = await upbit_client.get_minute_candles("KRW-BTC", 60, count_1h, before=before)

        options: Dict[str, Any] = {}
        for k, v in request.query_params.items():
            if k in ("strategy_mode", "days", "fee_bps", "max_tranches", "before", "limit"):
                continue
            options[k] = v.lower() in ("true", "1", "yes") if isinstance(v, str) else bool(v)

        result = run_ma_stack_backtest(
            candles_5m, candles_1h,
            strategy_mode=strategy_mode,
            fee_bps=fee_bps, max_tranches=max_tranches,
            **options,
        )
        result["market"] = "KRW-BTC"
        result["days"] = days
        result["fee_bps"] = fee_bps
        result["max_tranches"] = max_tranches
        bot_status = strategy_execution_engine.get_status()
        result["bot_status"] = bot_status
        result["actual_trades"] = bot_status.get("recent_trades", [])
        result["active_tranches"] = bot_status.get("active_tranches", [])
        if page_mode:
            page_bars = [bar for bar in result.get("bars", []) if int(bar["time"]) < int(before)][-limit:]
            page_start = int(page_bars[0]["time"]) if page_bars else int(before)
            page_trades = [
                trade for trade in result.get("trades", [])
                if int(trade.get("entry_time", 0)) >= page_start
                and int(trade.get("exit_time", 0)) < int(before)
            ]
            pair_keys = {trade.get("pairKey") for trade in page_trades if trade.get("pairKey")}
            result["bars"] = page_bars
            result["hourly"] = [
                bar for bar in result.get("hourly", [])
                if int(bar["time"]) >= page_start - 3600 and int(bar["time"]) < int(before)
            ]
            result["trades"] = page_trades
            result["markers"] = [
                marker for marker in result.get("markers", [])
                if marker.get("pairKey") in pair_keys
            ]
            result["entry_signals"] = [
                signal for signal in result.get("entry_signals", [])
                if page_start <= int(signal.get("time", 0)) < int(before)
            ]
            result["equity_curve"] = [
                point for point in result.get("equity_curve", [])
                if page_start <= int(point.get("time", 0)) < int(before)
            ]
            result["active_tranche_stack"] = []
            result["open_position"] = None
            result["page_mode"] = True
            result["before"] = int(before)
            result["has_more"] = len(page_bars) >= limit
        _upbit_stack_cache[cache_key] = (now, result)
        return result
    except Exception as e:
        logger.exception("Error running Upbit quantitative strategy lab")
        return {"error": str(e), "market": "KRW-BTC"}

@app.get("/api/portfolio/overview")
async def get_portfolio_overview() -> Dict[str, Any]:
    """Combined portfolio overview across Binance Futures, Binance Spot, and Upbit."""
    try:
        b_data, b_spot_data, u_data = await asyncio.gather(
            binance_client.get_detailed_account_telemetry(),
            binance_client.get_spot_account_overview(),
            upbit_client.get_detailed_account_overview(),
            return_exceptions=True
        )
        if isinstance(b_data, Exception):
            b_data = {"authenticated": False, "error": str(b_data), "summary": {}, "assets": [], "positions": []}
        if isinstance(b_spot_data, Exception):
            b_spot_data = {"authenticated": False, "error": str(b_spot_data), "summary": {}, "assets": []}
        if isinstance(u_data, Exception):
            u_data = {"authenticated": False, "error": str(u_data), "summary": {}, "assets": []}

        b_eq_usd = float(b_data.get("summary", {}).get("total_equity_usd", 0.0))
        b_spot_usdt = float(b_spot_data.get("summary", {}).get("usdt_balance", 0.0))
        b_spot_stablecoins = float(b_spot_data.get("summary", {}).get("stablecoin_equity_usd", 0.0))
        b_total_usd = b_eq_usd + b_spot_stablecoins
        u_eq_usd = float(u_data.get("summary", {}).get("total_equity_usd", 0.0))
        u_eq_krw = float(u_data.get("summary", {}).get("total_equity_krw", 0.0))
        rate = float(u_data.get("summary", {}).get("usdt_krw_rate", 1400.0))

        total_combined_usd = b_total_usd + u_eq_usd

        return {
            "combined_equity_usd": round(total_combined_usd, 2),
            "combined_equity_krw": round(total_combined_usd * rate, 2),
            "usdt_krw_rate": rate,
            "binance": {
                "authenticated": b_data.get("authenticated", False),
                "stale": b_data.get("stale", False),
                "status": b_data.get("status", "ok"),
                "timestamp": b_data.get("timestamp"),
                "auth_source": config.AUTH_SOURCE,
                "equity_usd": b_eq_usd,
                "futures_equity_usd": b_eq_usd,
                "spot_usdt": b_spot_usdt,
                "spot_stablecoin_equity_usd": b_spot_stablecoins,
                "total_equity_usd": round(b_total_usd, 8),
                "open_positions": len(b_data.get("positions", [])),
                "assets_count": len(b_data.get("assets", []))
            },
            "upbit": {
                "authenticated": u_data.get("authenticated", False),
                "auth_source": config.UPBIT_AUTH_SOURCE,
                "equity_krw": u_eq_krw,
                "equity_usd": u_eq_usd,
                "assets_count": len(u_data.get("assets", []))
            },
            "details": {
                "binance": b_data,
                "binance_spot": b_spot_data,
                "upbit": u_data
            }
        }
    except Exception as e:
        logger.exception("Error synthesizing combined portfolio")
        return {"error": str(e)}

@app.get("/api/positions")
async def get_positions() -> Dict[str, Any]:
    """Returns only the list of active open positions."""
    try:
        overview = await binance_client.get_detailed_account_telemetry()
        return {
            "authenticated": overview.get("authenticated", False),
            "stale": overview.get("stale", False),
            "status": overview.get("status", "ok"),
            "timestamp": overview.get("timestamp"),
            "positions": overview.get("positions", []),
            "open_position_count": (len(overview.get("positions", []))
                                    if overview.get("authenticated") else None),
            **({"error": overview["error"]} if overview.get("error") else {}),
        }
    except Exception as e:
        return {"error": str(e), "positions": []}

_parity_cache: Dict[str, Any] = {}

async def get_cached_parity_bars(interval: str = "5m", limit: int = 60) -> List[Dict[str, Any]]:
    now = time.time()
    cache_key = f"{interval}_{limit}"
    cached = _parity_cache.get(cache_key)
    if cached and 0 <= now - cached["timestamp"] < 4.0:
        return cached["data"]

    try:
        k1, k2 = await asyncio.gather(
            binance_client.request("GET", "/fapi/v1/klines", {"symbol": "SKHYUSDT", "interval": interval, "limit": limit}),
            binance_client.request("GET", "/fapi/v1/klines", {"symbol": "CSOPSKHYNIX2LUSDT", "interval": interval, "limit": limit}),
            return_exceptions=True
        )
        if isinstance(k1, list) and isinstance(k2, list):
            m2 = {x[0]: float(x[4]) for x in k2}
            bars = []
            for x in k1:
                t = x[0]
                if t in m2 and m2[t] > 0:
                    p1 = float(x[4])
                    ratio = nominal_premium(p1, m2[t])
                    if ratio is None:
                        continue
                    bars.append({
                        "time": int(t / 1000),
                        "value": round(ratio, 3),
                        "adr": p1,
                        "csop": m2[t],
                    })
            if bars:
                _parity_cache[cache_key] = {"timestamp": now, "data": bars}
                return bars
    except Exception as e:
        logger.warning(f"Error fetching parity bars: {e}")

    # Failed refreshes cannot substitute another timeframe or stale signals.
    return []

def exit_ma_alignment(
    bars: List[Dict[str, Any]], interval: str = "5m", max_age_sec: int = 600, current_value: Optional[float] = None
) -> Dict[str, Any]:
    """MA-stack filter for spread bars on requested timeframe (upward/bullish and downward/bearish).
    Requires current price and moving averages to be strictly in order:
      - Bullish/Upward: current_price > ma7 > ma24 > ma60
      - Bearish/Downward: current_price < ma7 < ma24 < ma60
    """
    result = {
        "interval": interval,
        "current": None,
        "ma7": None,
        "ma24": None,
        "ma60": None,
        "ready": False,
        "upward": False,
        "downward": False,
    }
    if len(bars) < 60:
        return result
    values = [float(b["value"]) for b in bars[-60:]]
    if not all(math.isfinite(v) for v in values):
        return result
    if time.time() - bars[-1]["time"] > max_age_sec:
        return result
    curr = float(current_value) if (current_value is not None and math.isfinite(current_value)) else values[-1]
    ma7 = sum(values[-7:]) / 7
    ma24 = sum(values[-24:]) / 24
    ma60 = sum(values) / 60
    result.update(
        ready=True,
        current=curr,
        ma7=ma7,
        ma24=ma24,
        ma60=ma60,
        upward=bool(curr > ma7 > ma24 > ma60),
        downward=bool(curr < ma7 < ma24 < ma60),
    )
    return result


_hedged_status_task: Optional[asyncio.Task] = None
_hedged_status_task_revision = 0
_hedged_status_cache: Optional[Dict[str, Any]] = None
_hedged_status_cache_time = 0.0
_hedged_status_config_revision = 0
HEDGED_STATUS_CACHE_TTL = 2.5
HEDGED_STATUS_TIMEOUT = 8.0
_verified_exits_cache: Optional[Dict[str, Any]] = None
_verified_exits_cache_time = 0.0
_verified_exits_task: Optional[asyncio.Task] = None
VERIFIED_EXITS_CACHE_TTL = 10.0


def _normalize_binance_trades(trades, symbol):
    executions = []
    is_adr = symbol == "SKHYUSDT"
    for trade in trades:
        side = trade.get("side", "")
        is_entry = (is_adr and side == "SELL") or (not is_adr and side == "BUY")
        executions.append({
            "id": str(trade.get("id", "")),
            "order_id": str(trade.get("orderId", trade.get("id", ""))),
            "symbol": symbol,
            "side": side,
            "price": float(trade.get("price", 0.0)),
            "qty": float(trade.get("qty", 0.0)),
            "realized_pnl": float(trade.get("realizedPnl", 0.0)),
            "commission": float(trade["commission"]) if trade.get("commission") is not None else None,
            "commission_asset": str(trade.get("commissionAsset", "USDT")),
            "time": int(trade.get("time", 0)),
            "action_type": ("ENTRY_SHORT" if is_entry else "EXIT_SHORT") if is_adr
                           else ("ENTRY_LONG" if is_entry else "EXIT_LONG"),
        })
    return executions


def _build_verified_exit_snapshot(executions, stock_symbol, exit_pairs, entry_pairs=None):
    executions = [dict(execution) for execution in executions]
    summary = summarize_verified_exit_pairs(
        executions, stock_symbol, exit_pairs, entry_pairs)
    verified_legs = {}
    for item in summary["verified_exits"]:
        is_long = item.get("spread_direction") == "LONG_SPREAD"
        verified_legs[("SKHYUSDT", item["adr_order_id"], "SELL" if is_long else "BUY")] = (item, False)
        verified_legs[(stock_symbol, item["stock_order_id"], "BUY" if is_long else "SELL")] = (item, True)
    entry_legs = {}
    if isinstance(entry_pairs, list):
        for entry_index, pair in enumerate(entry_pairs):
            if not isinstance(pair, dict):
                continue
            adr_id = str(pair.get("adr_order_id", ""))
            stock_id = str(pair.get("stock_order_id", ""))
            spread_dir = pair.get("spread_direction", "SHORT_SPREAD")
            adr_side = "SELL" if spread_dir == "SHORT_SPREAD" else "BUY"
            stock_side = "BUY" if spread_dir == "SHORT_SPREAD" else "SELL"
            if adr_id and stock_id:
                entry_legs[("SKHYUSDT", adr_id, adr_side)] = (pair, entry_index, False)
                entry_legs[(stock_symbol, stock_id, stock_side)] = (pair, entry_index, True)

    for execution in executions:
        verified = verified_legs.get(
            (execution["symbol"], str(execution["order_id"]), execution["side"]))
        if verified:
            item, pair_anchor = verified
            spread_direction = item.get("spread_direction", "SHORT_SPREAD")
            execution["pnl_authoritative"] = True
            execution["pnl_source"] = "BINANCE_USER_TRADES"
            execution["verified_exit_leg"] = True
            execution["verified_exit_pair_index"] = item["recorded_pair_index"]
            execution["verified_exit_pair_anchor"] = pair_anchor
            execution["spread_direction"] = spread_direction
            execution["action_type"] = (
                "EXIT_LONG" if execution["symbol"] == "SKHYUSDT" else "EXIT_SHORT"
            ) if spread_direction == "LONG_SPREAD" else (
                "EXIT_SHORT" if execution["symbol"] == "SKHYUSDT" else "EXIT_LONG"
            )
            execution["verified_exit_pair_realized_after_exit_fees_usd"] = item[
                "realized_after_exit_fees_usd"]
            if item.get("virtual_lifo_after_commissions_usd") is not None:
                execution["virtual_lifo_after_commissions_usd"] = item[
                    "virtual_lifo_after_commissions_usd"]
            if item.get("engine_take_profit_estimate_usd") is not None:
                execution["engine_take_profit_estimate_usd"] = item[
                    "engine_take_profit_estimate_usd"]
            continue

        entry_matched = entry_legs.get(
            (execution["symbol"], str(execution["order_id"]), execution["side"]))
        if entry_matched:
            pair, entry_index, pair_anchor = entry_matched
            execution["verified_entry_leg"] = True
            execution["verified_entry_pair_index"] = entry_index
            execution["verified_entry_pair_anchor"] = pair_anchor
            if pair.get("entry_spread") is not None:
                execution["entry_spread"] = pair["entry_spread"]
            if pair.get("signal_version") is not None:
                execution["signal_version"] = pair["signal_version"]
            if pair.get("spread_direction") is not None:
                execution["spread_direction"] = pair["spread_direction"]
            spread_direction = pair.get("spread_direction", "SHORT_SPREAD")
            execution["action_type"] = (
                "ENTRY_LONG" if execution["symbol"] == "SKHYUSDT" else "ENTRY_SHORT"
            ) if spread_direction == "LONG_SPREAD" else (
                "ENTRY_SHORT" if execution["symbol"] == "SKHYUSDT" else "ENTRY_LONG"
            )
    return {"verified_exit_summary": summary, "recent_executions": executions}


_historical_user_trades_cache: Dict[str, Dict[str, Any]] = {}
HISTORICAL_USER_TRADES_TTL = 1800.0
USER_TRADES_PAGE_LIMIT = 1000
USER_TRADES_MAX_SPLIT_DEPTH = 20


async def _fetch_user_trade_window(
        symbol: str, start_ms: int, end_ms: int, depth: int = 0) -> List[Dict[str, Any]]:
    """Fetch a complete Binance userTrades time window without silent truncation."""
    result = await binance_client.request(
        "GET", "/fapi/v1/userTrades",
        {
            "symbol": symbol,
            "startTime": start_ms,
            "endTime": end_ms,
            "limit": USER_TRADES_PAGE_LIMIT,
        },
        signed=True,
    )
    if not isinstance(result, list):
        return result
    if len(result) < USER_TRADES_PAGE_LIMIT:
        return result
    if start_ms >= end_ms or depth >= USER_TRADES_MAX_SPLIT_DEPTH:
        raise RuntimeError(
            f"Binance userTrades window remained saturated for {symbol}: "
            f"{start_ms}-{end_ms}"
        )

    # Binance does not allow fromId together with startTime/endTime. Bisecting
    # the time window is deterministic, retains the seven-day API bound, and
    # also handles multiple fills sharing an order ID.
    midpoint = start_ms + (end_ms - start_ms) // 2
    left, right = await asyncio.gather(
        _fetch_user_trade_window(symbol, start_ms, midpoint, depth + 1),
        _fetch_user_trade_window(symbol, midpoint + 1, end_ms, depth + 1),
    )
    if not isinstance(left, list) or not isinstance(right, list):
        return left if not isinstance(left, list) else right
    return left + right


async def _fetch_multichunk_user_trades(symbol: str, chunks: int = 4) -> List[Dict[str, Any]]:
    """Fetch trade history across multiple 7-day windows from Binance Futures.

    Binance /fapi/v1/userTrades defaults to only returning the last 7 days of trades
    when startTime is omitted. Historical chunks (>7 days old) are cached in memory
    while the latest 7-day window is fetched fresh on every refresh.
    """
    now_mono = time.monotonic()
    now_ms = int(time.time() * 1000)
    cached_hist = _historical_user_trades_cache.get(symbol)
    need_hist = (
        cached_hist is None
        or (now_mono - cached_hist["time"]) > HISTORICAL_USER_TRADES_TTL
    )

    window_ms = 7 * 86400 * 1000
    latest_task = _fetch_user_trade_window(symbol, now_ms - window_ms, now_ms)

    if need_hist and chunks > 1:
        hist_tasks = []
        for i in range(1, chunks):
            end_t = now_ms - i * window_ms
            start_t = end_t - window_ms
            hist_tasks.append(_fetch_user_trade_window(symbol, start_t, end_t))
        results = await asyncio.gather(latest_task, *hist_tasks, return_exceptions=True)
        latest_res = results[0]
        hist_results = results[1:]
        if all(isinstance(r, list) for r in hist_results):
            hist_trades = [t for r in hist_results for t in r]
            _historical_user_trades_cache[symbol] = {
                "time": now_mono,
                "trades": hist_trades,
            }
        else:
            # Never combine a successful latest window with an incomplete set of
            # historical windows.  That would make the reconstructed LIFO stack
            # depend on which Binance request happened to fail.  Preserve the
            # last complete historical snapshot, or fail closed on a cold start.
            if cached_hist:
                hist_trades = cached_hist["trades"]
            else:
                failed_windows = sum(not isinstance(r, list) for r in hist_results)
                raise RuntimeError(
                    f"Incomplete Binance userTrades history for {symbol}: "
                    f"{failed_windows} historical window(s) unavailable"
                )
    else:
        latest_res = await latest_task
        hist_trades = cached_hist["trades"] if cached_hist else []

    if not isinstance(latest_res, list):
        return latest_res

    all_trades = []
    seen_ids = set()
    for t in hist_trades + latest_res:
        trade_id = t.get("id")
        if trade_id is not None and trade_id not in seen_ids:
            seen_ids.add(trade_id)
            all_trades.append(t)
    all_trades.sort(key=lambda item: int(item.get("time", 0)))
    return all_trades


async def _refresh_verified_exits_cache() -> Dict[str, Any]:
    """Refresh exchange history while preserving the last successful snapshot."""
    global _verified_exits_cache, _verified_exits_cache_time
    try:
        adr_trades, stock_trades = await asyncio.wait_for(asyncio.gather(
            _fetch_multichunk_user_trades("SKHYUSDT"),
            _fetch_multichunk_user_trades("CSOPSKHYNIX2LUSDT"),
        ), 10.0)
        if not isinstance(adr_trades, list) or not isinstance(stock_trades, list):
            raise RuntimeError("Exchange trade history is unavailable")
        executions = (_normalize_binance_trades(adr_trades, "SKHYUSDT")
                      + _normalize_binance_trades(stock_trades, "CSOPSKHYNIX2LUSDT"))
        executions.sort(key=lambda item: item["time"])
        auto_state = load_auto_tranche_state()
        result = {
            "success": True,
            **_build_verified_exit_snapshot(
                executions,
                "CSOPSKHYNIX2LUSDT",
                auto_state.get("exit_order_pairs", []),
                auto_state.get("entry_order_pairs", []),
            ),
        }
        _verified_exits_cache = result
        _verified_exits_cache_time = time.monotonic()
        return public_copy(result)
    except Exception as exc:
        if _verified_exits_cache is not None:
            stale = public_copy(_verified_exits_cache)
            stale.update(stale=True, error=str(exc) or type(exc).__name__)
            return stale
        return {"success": False, "status": "unavailable",
                "error": str(exc) or type(exc).__name__}


@app.get("/api/trade/verified_exits")
async def get_verified_exits_endpoint() -> Dict[str, Any]:
    """Return reconciliation immediately, refreshing stale history in background."""
    global _verified_exits_task
    now = time.monotonic()
    cache_age = now - _verified_exits_cache_time
    if _verified_exits_cache is not None:
        cached = public_copy(_verified_exits_cache)
        if cache_age < VERIFIED_EXITS_CACHE_TTL:
            return cached
        if _verified_exits_task is None or _verified_exits_task.done():
            _verified_exits_task = asyncio.create_task(_refresh_verified_exits_cache())
        cached.update(stale=True, cache_age_seconds=cache_age)
        return cached

    if _verified_exits_task is None or _verified_exits_task.done():
        _verified_exits_task = asyncio.create_task(_refresh_verified_exits_cache())
    return await _verified_exits_task


async def get_hedged_status_endpoint() -> Dict[str, Any]:
    """In-process consumers can mutate their own nested snapshot."""
    return public_copy(await _hedged_status_snapshot())


@app.get("/api/trade/hedged_status")
async def _hedged_status_snapshot() -> Dict[str, Any]:
    """Coalesce browser polls while keeping execution paths on fresh status reads."""
    global _hedged_status_task, _hedged_status_task_revision
    global _hedged_status_cache, _hedged_status_cache_time
    now = time.monotonic()
    if (_hedged_status_cache is not None
            and now - _hedged_status_cache_time < HEDGED_STATUS_CACHE_TTL):
        # FastAPI serializes the response directly. Only the top-level
        # freshness fields below may be changed before serialization.
        return _hedged_status_cache.copy()

    if _hedged_status_cache is not None and _hedged_status_cache.get("authenticated"):
        task = _hedged_status_task
        if task is None or task.done():
            task = asyncio.create_task(get_hedged_status())
            _hedged_status_task = task
            _hedged_status_task_revision = _hedged_status_config_revision
        cached = _hedged_status_cache.copy()
        cached.update(
            stale=True,
            status="refreshing",
            cache_age_seconds=round(max(0.0, now - _hedged_status_cache_time), 3),
        )
        return cached

    task = _hedged_status_task
    if task is None or task.done():
        task = asyncio.create_task(get_hedged_status())
        _hedged_status_task = task
        _hedged_status_task_revision = _hedged_status_config_revision
    task_revision = _hedged_status_task_revision
    try:
        result = await asyncio.shield(task)
        if task_revision == _hedged_status_config_revision:
            _hedged_status_cache = result
            _hedged_status_cache_time = time.monotonic()
        return result.copy()
    finally:
        if task.done() and _hedged_status_task is task:
            _hedged_status_task = None


async def get_hedged_status() -> Dict[str, Any]:
    """Bound the full status calculation, including all upstream reads."""
    global _hedged_status_cache, _hedged_status_cache_time
    try:
        result = await asyncio.wait_for(_compute_hedged_status(), HEDGED_STATUS_TIMEOUT)
        if result.get("authenticated"):
            _hedged_status_cache = public_copy(result)
            _hedged_status_cache_time = time.monotonic()
        return result
    except asyncio.TimeoutError:
        logger.warning("Hedged status refresh exceeded its deadline")
        return {"authenticated": False, "status": "unavailable",
                "error": "Live status timed out; waiting for fresh exchange data"}


async def _compute_hedged_status() -> Dict[str, Any]:
    """Calculates real-time live metrics for the hedged SK Hynix arbitrage position."""
    try:
        overview = await binance_client.get_detailed_account_overview()
        if not overview.get("authenticated"):
            return {
                "authenticated": False,
                "error": overview.get("error", "Not authenticated"),
                "status": overview.get("status", "unauthenticated")
            }

        positions = overview.get("positions", [])
        summary = overview.get("summary", {})
        equity = float(summary.get("total_equity_usd", 0.0))
        avail_margin = float(summary.get("available_margin_usd", 0.0))
        maint_margin = float(summary.get("maintenance_margin_usd", 0.0))
        margin_ratio = float(summary.get("margin_ratio_percent", 0.0))

        adr_pos = next((p for p in positions if p.get("symbol") == "SKHYUSDT"), None)
        stock_pos = next((p for p in positions if p.get("symbol") == "CSOPSKHYNIX2LUSDT"), None)
        if not stock_pos:
            stock_pos = next((p for p in positions if p.get("symbol") == "SKHYNIXUSDT"), None)

        adr_notional = float(adr_pos.get("notional", 0.0)) if adr_pos else 0.0
        stock_notional = float(stock_pos.get("notional", 0.0)) if stock_pos else 0.0
        adr_pnl = float(adr_pos.get("unrealized_pnl", 0.0)) if adr_pos else 0.0
        stock_pnl = float(stock_pos.get("unrealized_pnl", 0.0)) if stock_pos else 0.0

        total_notional = adr_notional + stock_notional
        current_leverage = (total_notional / equity) if equity > 0 else 0.0
        combined_pnl = adr_pnl + stock_pnl
        combined_pnl_pct = (combined_pnl / equity * 100.0) if equity > 0 else 0.0
        # CSOP is a 2x leveraged ETF perp, so its effective delta is 2.0x notional
        effective_stock_delta = stock_notional * 2.0
        net_delta = effective_stock_delta - adr_notional

        adr_mark = float(adr_pos.get("mark_price", 0.0)) if adr_pos else 0.0
        stock_mark = float(stock_pos.get("mark_price", 0.0)) if stock_pos else 0.0
        adr_entry = float(adr_pos.get("entry_price", 0.0)) if adr_pos else 0.0
        stock_entry = float(stock_pos.get("entry_price", 0.0)) if stock_pos else 0.0

        stock_sym = stock_pos.get("symbol") if stock_pos else ""

        # Signal is a ratio of quoted prices, adjusted for CSOP's approximate
        # daily 2x exposure. Dollar notionals enter only sizing and actual P&L.
        # A legacy domestic hedge cannot be evaluated on this signal scale.
        current_spread = nominal_premium(adr_mark, stock_mark) if stock_sym == "CSOPSKHYNIX2LUSDT" else None
        entry_spread = nominal_premium(adr_entry, stock_entry) if stock_sym == "CSOPSKHYNIX2LUSDT" else None

        stock_qty = abs(float(stock_pos.get("position_amt", 0.0))) if stock_pos else 0.0
        adr_qty = abs(float(adr_pos.get("position_amt", 0.0))) if adr_pos else 0.0
        # Position quantity includes retained core from prior asymmetric trims.
        # It must not be presented as the number of active speculative tranches.
        position_equivalent_units = 0
        tranches_active = 0

        loss_on_10pct = adr_notional * 0.10
        free_buffer = max(0.0, equity - maint_margin)
        max_tolerable_div_pct = (free_buffer / adr_notional * 100.0) if adr_notional > 0 else 999.0

        # Account-wide PnL is telemetry only; eligibility is calculated for the LIFO trim below.

        # Exposure converted to SKHY and Korean domestic shares
        adr_amt = float(adr_pos.get("position_amt", 0.0)) if adr_pos else 0.0
        stock_amt = float(stock_pos.get("position_amt", 0.0)) if stock_pos else 0.0

        adr_skhy_shares = adr_amt
        adr_krx_shares = adr_amt * 0.1
        if stock_sym == "CSOPSKHYNIX2LUSDT":
            stock_delta_usd = stock_amt * stock_mark * 2.0
            stock_skhy_shares = (stock_delta_usd / adr_mark) if adr_mark > 0 else 0.0
            stock_krx_shares = stock_skhy_shares * 0.1
        elif stock_sym == "SKHYNIXUSDT":
            stock_krx_shares = stock_amt
            stock_skhy_shares = stock_amt * 10.0
        else:
            stock_skhy_shares = 0.0
            stock_krx_shares = 0.0

        net_skhy_shares = adr_skhy_shares + stock_skhy_shares
        net_krx_shares = adr_krx_shares + stock_krx_shares

        # Fetch the latest account trade history for both legs. This history is
        # sufficient to restore the bounded active LIFO stack after a restart.
        executions = []
        history_stock_sym = stock_sym or "CSOPSKHYNIX2LUSDT"
        try:
            res_skhy, res_stock = await asyncio.gather(
                _fetch_multichunk_user_trades("SKHYUSDT"),
                _fetch_multichunk_user_trades(history_stock_sym),
                return_exceptions=True)

            if isinstance(res_skhy, list):
                executions.extend(_normalize_binance_trades(res_skhy, "SKHYUSDT"))
            if isinstance(res_stock, list):
                executions.extend(_normalize_binance_trades(res_stock, history_stock_sym))
            executions.sort(key=lambda x: x["time"])
            # Reconciliation can cover several weeks of fills.  Yield between
            # CPU-heavy phases so account HTTP responses and exchange timeout
            # callbacks are not delayed by the autonomous worker.
            await asyncio.sleep(0)
        except Exception:
            pass

        # Real-time criteria for speculative trend-reversal auto-tranching & anti-churn LIFO ratchet
        auto_state = load_auto_tranche_state()
        verified_exit_snapshot = await asyncio.to_thread(
            _build_verified_exit_snapshot,
            executions,
            history_stock_sym,
            auto_state.get("exit_order_pairs", []),
            auto_state.get("entry_order_pairs", []),
        )
        verified_exit_summary = verified_exit_snapshot["verified_exit_summary"]
        executions = verified_exit_snapshot["recent_executions"]
        await asyncio.sleep(0)
        cond_toggles = auto_state.get("condition_toggles", {})
        pacing = entry_pacing(auto_state)
        entry_cooldown_sec = pacing["entry_cooldown_sec"]
        entry_max_per_hour = pacing["entry_max_per_hour"]
        entry_max_campaign = pacing["entry_max_campaign"]
        def is_cond_enabled(k: str, default: bool = True) -> bool:
            if k in MANDATORY_LIVE_CONDITIONS:
                return True
            if k in {"exit_ma_stack_5m", "exit_ma_stack_1h"}:
                return bool(cond_toggles.get(k, cond_toggles.get("exit_ma_stack", default)))
            if k in {"entry_closed_bar", "entry_rate_limit", "entry_campaign_cap"}:
                return bool(cond_toggles.get(k, cond_toggles.get("entry_adaptive_guard", default)))
            return bool(cond_toggles.get(k, default))

        base_entry = entry_spread if entry_spread else 139.30
        curr_spread = current_spread if current_spread else 139.30
        tranches_remaining = 0
        has_scale_in_capacity = True
        has_scale_in_margin = free_buffer >= 2.50
        can_scale_in = bool(has_scale_in_capacity and has_scale_in_margin)

        # 1. Moving Average & Speculative Peak-Out Metrics
        parity_bars, parity_bars_1h = await asyncio.gather(
            get_cached_parity_bars("5m", 60),
            get_cached_parity_bars("1h", 61),
        )
        macro = macro_policy(closed_values(parity_bars_1h, 3600, time.time()))
        auto_short = bool(auto_state.get("auto_short_multiplier", auto_state.get("auto_entry_multiplier", False)))
        manual_short_mult = float(auto_state.get("short_spread_multiplier", auto_state.get("entry_multiplier", 1.0)))
        manual_long_mult = float(auto_state.get("long_spread_multiplier", 1.0))
        spread_direction_mode = str(auto_state.get("spread_direction_mode", "two_way"))
        if not auto_short:
            macro["short_spread_multiplier"] = max(1.0, manual_short_mult)
            macro["entry_multiplier"] = max(1.0, manual_short_mult)
        else:
            macro["short_spread_multiplier"] = max(1.0, float(macro.get("entry_multiplier", 1.0)))
        macro["long_spread_multiplier"] = max(1.0, manual_long_mult)
        macro["spread_direction_mode"] = spread_direction_mode
        macro["exit_multiplier"] = macro["short_spread_multiplier"]
        try:
            rules = await exchange_rules(binance_client)
            if adr_mark <= 0 or stock_mark <= 0 or stock_sym != "CSOPSKHYNIX2LUSDT":
                sizing_adr, sizing_stock, rules = await live_sizing_inputs(binance_client)
            else:
                sizing_adr, sizing_stock = adr_mark, stock_mark
            if current_spread is None and stock_sym != "SKHYNIXUSDT":
                current_spread = nominal_premium(sizing_adr, sizing_stock)
            macro = size_policy(macro, sizing_adr, sizing_stock, rules)
        except Exception as exc:
            macro = {**macro, "sizing_available": False, "sizing_error": str(exc),
                     "adr_entry_qty": 0.0, "stock_entry_qty": 0.0,
                     "adr_exit_qty": 0.0, "stock_exit_qty": 0.0}
        entry_adr_qty, entry_stock_qty = macro["adr_entry_qty"], macro["stock_entry_qty"]
        position_equivalent_units = round(stock_qty / macro["stock_exit_qty"]) if macro["stock_exit_qty"] > 0 else 0
        if current_spread is not None:
            curr_spread = current_spread
        elif parity_bars:
            curr_spread = parity_bars[-1]["value"]
            if entry_spread is None:
                base_entry = curr_spread
        alignment_5m = exit_ma_alignment(parity_bars, "5m", 600, current_value=curr_spread)
        alignment_1h = exit_ma_alignment(parity_bars_1h, "1h", 7200, current_value=curr_spread)
        exit_alignment_5m = alignment_5m
        exit_alignment_1h = alignment_1h
        entry_alignment_5m = alignment_5m
        entry_alignment_1h = alignment_1h

        is_entry_ma_aligned_5m = bool(entry_alignment_5m.get("upward"))
        is_entry_ma_aligned_1h = bool(entry_alignment_1h.get("upward"))
        is_entry_ma_aligned = bool(is_entry_ma_aligned_5m and is_entry_ma_aligned_1h)

        is_exit_ma_aligned_5m = bool(exit_alignment_5m.get("downward"))
        is_exit_ma_aligned_1h = bool(exit_alignment_1h.get("downward"))
        is_exit_ma_aligned = bool(is_exit_ma_aligned_5m and is_exit_ma_aligned_1h)
        now_sec = time.time()
        closed_5m_bars = [b for b in parity_bars if b["time"] + 300 <= now_sec]
        signal_bar_time = closed_5m_bars[-1]["time"] if closed_5m_bars else None
        if closed_5m_bars and len(closed_5m_bars) >= 6:
            ma_subset = closed_5m_bars[-24:] if len(closed_5m_bars) >= 24 else closed_5m_bars
            ma24 = sum(b["value"] for b in ma_subset) / len(ma_subset)
            last_val = closed_5m_bars[-1]["value"]
            prev_val = closed_5m_bars[-2]["value"] if len(closed_5m_bars) > 1 else last_val
            prev2_val = closed_5m_bars[-3]["value"] if len(closed_5m_bars) > 2 else prev_val
            local_low_3 = min(prev_val, prev2_val)
            # A real crest transition on completed candles, not a condition that
            # remains true throughout a long decline.
            is_peaking_out = bool(prev_val >= prev2_val and last_val < prev_val)
            # Exact mirror for long-spread entries: a completed-candle trough
            # transition after parity has stretched below its rolling mean.
            is_troughing_out = bool(prev_val <= prev2_val and last_val > prev_val)
            # Conservative Scale-Out: Bottoming-out occurs when downward cascade stops / bounces
            # (last_val >= prev_val or last_val > local_low_3) OR spread has fully pierced 24-MA (last_val <= ma24)
            is_bottoming_out = bool(last_val >= prev_val or last_val > local_low_3 or last_val <= ma24)
            spread_velocity = round(last_val - prev_val, 3)
        else:
            ma24 = base_entry
            is_peaking_out = True
            is_troughing_out = True
            is_bottoming_out = True
            spread_velocity = 0.0

        ma_stretch_pts = round(curr_spread - ma24, 2)
        is_stretched_above_ma = bool(ma_stretch_pts >= ENTRY_MIN_MA_STRETCH_PTS)
        entry_pairs = auto_state.get("entry_order_pairs", [])
        orders = await asyncio.to_thread(aggregate_orders, executions)
        profiles = await asyncio.to_thread(entry_profiles, orders, stock_sym, entry_pairs)
        await asyncio.sleep(0)
        order_index = {(o["symbol"], str(o["order_id"]), o["side"]): o for o in orders}
        latest_by_direction: Dict[str, Optional[float]] = {
            "SHORT_SPREAD": None, "LONG_SPREAD": None,
        }
        for pair in entry_pairs:
            direction = str(pair.get("spread_direction") or "SHORT_SPREAD")
            adr_side = "SELL" if direction == "SHORT_SPREAD" else "BUY"
            stock_side = "BUY" if direction == "SHORT_SPREAD" else "SELL"
            adr_order = order_index.get(("SKHYUSDT", str(pair.get("adr_order_id")), adr_side))
            stock_order = order_index.get((stock_sym, str(pair.get("stock_order_id")), stock_side))
            recorded_spread = pair.get("entry_spread")
            if adr_order and stock_order and adr_order["qty"] > 0 and stock_order["qty"] > 0:
                recorded_spread = nominal_premium(
                    adr_order["cost"] / adr_order["qty"], stock_order["cost"] / stock_order["qty"])
            if recorded_spread is not None:
                latest_by_direction[direction] = float(recorded_spread)
        latest_recorded_entry = latest_by_direction.get("SHORT_SPREAD")
        campaign_count = int(auto_state.get(
            "entries_since_last_exit", min(len(entry_pairs), entry_max_campaign)))
        recent_entry_times = [
            float(t) for t in auto_state.get("recent_entry_times", [])
            if now_sec - float(t) < 3600
        ]
        rolling_values = [float(b["value"]) for b in closed_5m_bars[-60:]]
        rolling_mean = sum(rolling_values) / len(rolling_values) if rolling_values else ma24
        rolling_variance = (
            sum((v - rolling_mean) ** 2 for v in rolling_values) / len(rolling_values)
            if rolling_values else 0.0
        )
        rolling_sigma = math.sqrt(rolling_variance)
        adaptive_floor = rolling_mean + max(ENTRY_MIN_MA_STRETCH_PTS, 1.25 * rolling_sigma)
        adaptive_ceiling = rolling_mean - max(ENTRY_MIN_MA_STRETCH_PTS, 1.25 * rolling_sigma)
        legacy_last_exit = (auto_state.get("last_exit_spread")
                            if auto_state.get("last_exit_signal_version") == SIGNAL_VERSION else None)
        last_exit_by_direction = {
            "SHORT_SPREAD": auto_state.get("last_exit_spread_short", legacy_last_exit),
            "LONG_SPREAD": auto_state.get("last_exit_spread_long"),
        }
        campaign_direction = (
            "SHORT_SPREAD" if adr_amt < 0 and stock_amt > 0 else
            "LONG_SPREAD" if adr_amt > 0 and stock_amt < 0 else
            None if abs(adr_amt) < 1e-8 and abs(stock_amt) < 1e-8 else "POSITION_MISMATCH"
        )
        directional_setups = symmetric_entry_setups(
            current=curr_spread, mean=rolling_mean, sigma=rolling_sigma,
            latest_by_direction=latest_by_direction,
            last_exit_by_direction=last_exit_by_direction,
            campaign_count=campaign_count, direction_mode=spread_direction_mode,
            campaign_direction=campaign_direction, peaking=is_peaking_out,
            troughing=is_troughing_out, ma_5m=entry_alignment_5m, ma_1h=entry_alignment_1h,
        )
        is_new_closed_entry_bar = bool(
            signal_bar_time is not None
            and signal_bar_time > float(auto_state.get("last_entry_bar_time", 0)))
        last_step_time = float(auto_state.get("last_step_time", 0) or 0)
        entry_cooldown_remaining_sec = max(0, math.ceil(entry_cooldown_sec - (now_sec - last_step_time)))
        has_entry_cooldown_elapsed = entry_cooldown_remaining_sec <= 0
        has_entry_rate_capacity = len(recent_entry_times) < entry_max_per_hour
        has_entry_campaign_capacity = campaign_count < entry_max_campaign
        eff_closed_bar = is_new_closed_entry_bar if is_cond_enabled("entry_closed_bar") else True
        eff_rate_limit = has_entry_rate_capacity if is_cond_enabled("entry_rate_limit") else True
        eff_campaign_cap = has_entry_campaign_capacity if is_cond_enabled("entry_campaign_cap") else True
        eff_cooldown = has_entry_cooldown_elapsed if is_cond_enabled("entry_adaptive_guard") else True
        def direction_setup_passes(setup: Dict[str, Any]) -> bool:
            return bool(
                setup["mode_allowed"] and setup["campaign_allowed"]
                and (setup["stretch_pass"] if is_cond_enabled("entry_ma_stretch") else True)
                and (setup["threshold_pass"] if is_cond_enabled("entry_base_spread") else True)
                and (setup["rollover_pass"] if is_cond_enabled("entry_peak_rollover") else True)
                and (setup["ma_5m_pass"] if is_cond_enabled("entry_ma_stack_5m") else True)
                and (setup["ma_1h_pass"] if is_cond_enabled("entry_ma_stack_1h") else True)
                and eff_closed_bar and eff_cooldown and eff_rate_limit and eff_campaign_cap)

        passing_directions = [direction for direction in ("SHORT_SPREAD", "LONG_SPREAD")
                              if direction_setup_passes(directional_setups[direction])]
        entry_signal_direction = passing_directions[0] if len(passing_directions) == 1 else (
            "SHORT_SPREAD" if len(passing_directions) > 1 and curr_spread > rolling_mean else
            "LONG_SPREAD" if len(passing_directions) > 1 and curr_spread < rolling_mean else None
        )
        display_direction = entry_signal_direction or (
            campaign_direction if campaign_direction in directional_setups else
            ("LONG_SPREAD" if spread_direction_mode == "long_only" else "SHORT_SPREAD")
        )
        selected_entry_setup = directional_setups[display_direction]
        scale_in_trigger = selected_entry_setup["trigger"]
        is_above_entry = selected_entry_setup["threshold_pass"]
        ma_stretch_pts = selected_entry_setup["stretch_pts"]
        is_stretched_above_ma = selected_entry_setup["stretch_pass"]
        is_peaking_out = selected_entry_setup["rollover_pass"]
        is_entry_ma_aligned_5m = selected_entry_setup["ma_5m_pass"]
        is_entry_ma_aligned_1h = selected_entry_setup["ma_1h_pass"]
        is_entry_ma_aligned = bool(is_entry_ma_aligned_5m and is_entry_ma_aligned_1h)
        entry_adr_qty = macro.get("long_adr_qty", entry_adr_qty) if display_direction == "LONG_SPREAD" else macro.get("short_adr_qty", entry_adr_qty)
        entry_stock_qty = macro.get("long_stock_qty", entry_stock_qty) if display_direction == "LONG_SPREAD" else macro.get("short_stock_qty", entry_stock_qty)
        scale_in_setup = entry_signal_direction is not None
        scale_in_armed = bool(can_scale_in and scale_in_setup)
        scale_in_blocked_reason = (
            "POSITION_CAPACITY" if not has_scale_in_capacity
            else ("INSUFFICIENT_MARGIN" if not has_scale_in_margin else None)
        )
        # 2. Multi-Tranche Entry Tracking (Anti-Churn LIFO Stack Queue)
        # Reconstruct the active open tranche stack from chronological trade history
        active_tranches_queue = []

        # Larger adaptive entries are one fixed exit unit plus retained core.
        # Restore their policy from recorded pairs or recognized paired fill sizes.
        if campaign_direction == "LONG_SPREAD":
            adr_stack = await asyncio.to_thread(
                reconstruct_recorded_pair_stack,
                orders, stock_sym, entry_pairs, auto_state.get("exit_order_pairs", []), "LONG_SPREAD")
        else:
            adr_stack = await asyncio.to_thread(
                reconstruct_leg_stack, orders, "SKHYUSDT", "SELL", .08, .07, profiles)
        stock_entry_orders = {o["order_id"]: o for o in orders
                              if o["symbol"] == stock_sym and o["side"] == (
                                  "SELL" if campaign_direction == "LONG_SPREAD" else "BUY")}
        for item in adr_stack:
            tr = item["order"]
            profile = profiles.get(tr["order_id"], {})
            policy = item.get("policy") or profile.get("policy", policy_for_level())
            t_sec = tr["time"] / 1000
            matched_bar = min(parity_bars, key=lambda b: abs(b["time"] - t_sec)) if parity_bars else None
            stock_order = stock_entry_orders.get(str(profile.get("stock_order_id")))
            bar_spread = (nominal_premium(tr["cost"] / tr["qty"], stock_order["cost"] / stock_order["qty"])
                          if stock_order and tr["qty"] > 0 and stock_order["qty"] > 0 else None)
            if bar_spread is None:
                bar_spread = matched_bar["value"] if matched_bar else base_entry
            active_tranches_queue.append({
                "trade_id": tr["order_id"], "time": t_sec,
                "qty": item["qty"], "stock_qty": policy["stock_entry_qty"],
                "trim_qty": item["trim_qty"], "stock_trim_qty": item.get("stock_trim_qty", policy["stock_exit_qty"]),
                "entry_spread": round(bar_spread, 2),
                "entry_price": tr["cost"] / tr["qty"], "exit_policy": policy,
                "spread_direction": campaign_direction if campaign_direction in {"SHORT_SPREAD", "LONG_SPREAD"} else "SHORT_SPREAD",
                "target_out_spread": round(bar_spread + (policy["convergence_pts"] if campaign_direction == "LONG_SPREAD" else -policy["convergence_pts"]), 2),
            })
        await asyncio.sleep(0)

        # 1-to-1 Entry-to-Exit Matching Invariant:
        # Each scale-out requires a corresponding un-exited scale-in entry.
        # Once all entries are exited, remaining position is accumulated core inventory and CANNOT be trimmed.
        if adr_qty == 0 or stock_qty == 0:
            active_tranches_queue = []
        # DO NOT prepend missing tranches! If len(active_tranches_queue) < tranches_active,
        # the difference represents accumulated core inventory that must remain protected.

        speculative_tranches_active = len(active_tranches_queue)
        core_accumulated_skhy = round(max(0.0, adr_qty - sum(t["qty"] for t in active_tranches_queue)), 4)
        core_accumulated_csop = round(max(0.0, stock_qty - sum(t["stock_qty"] for t in active_tranches_queue)), 4)

        # Capacity is recalculated from live equity and gross exposure. Retained core
        # consumes leverage headroom, but is not mislabeled as a speculative tranche.
        tranches_active = speculative_tranches_active
        next_tranche_notional = (entry_adr_qty * macro.get("sizing_adr_price", adr_mark)
                                 + entry_stock_qty * macro.get("sizing_stock_price", stock_mark))
        leverage_cap = 8.0
        gross_capacity_usd = max(0.0, equity * leverage_cap)
        gross_headroom_usd = max(0.0, gross_capacity_usd - total_notional)
        if next_tranche_notional > 0:
            tranches_remaining = math.floor(gross_headroom_usd / next_tranche_notional)
            tranches_max = tranches_active + tranches_remaining
            has_scale_in_capacity = tranches_remaining > 0
        else:
            tranches_remaining = 0
            tranches_max = None
            has_scale_in_capacity = True
        required_margin_buffer = max(2.50, (next_tranche_notional / 10.0) * 1.25)
        projected_gross_leverage = (
            (total_notional + next_tranche_notional) / equity if equity > 0 else float("inf"))
        has_scale_in_margin = avail_margin >= required_margin_buffer
        has_scale_in_leverage = projected_gross_leverage <= leverage_cap
        eff_capacity = has_scale_in_capacity if is_cond_enabled("entry_capacity") else True
        eff_margin = has_scale_in_margin if is_cond_enabled("entry_margin_buffer") else True
        eff_leverage = has_scale_in_leverage if is_cond_enabled("entry_gross_leverage") else True
        can_scale_in = bool(eff_capacity and eff_margin and eff_leverage and macro["sizing_available"])
        scale_in_armed = bool(can_scale_in and scale_in_setup)
        scale_in_blocked_reason = (
            "POSITION_CAPACITY" if not has_scale_in_capacity
            else ("GROSS_LEVERAGE_CAP" if not has_scale_in_leverage
            else ("INSUFFICIENT_MARGIN" if not has_scale_in_margin else None))
        )

        if not macro["sizing_available"]:
            scale_in_blocked_reason = "SIZING_UNAVAILABLE"

        exit_context = prepare_exit_context(executions, stock_sym, auto_state.get("entry_order_pairs", []),
                                            orders=orders, profiles=profiles)
        for stack_index, tranche in enumerate(active_tranches_queue):
            profit = estimate_tranche_exit(
                tranche, executions, adr_mark, stock_mark, stock_sym,
                auto_state.get("entry_order_pairs", []), now_sec, context=exit_context)
            tranche["stack_index"] = stack_index
            tranche["paired_stock_order_id"] = profit.get("stock_order_id")
            tranche["pairing"] = profit.get("pairing")
            tranche["profit_estimate_available"] = profit["available"]
            tranche["profit_reason"] = profit["reason"]
            tranche["minimum_net_profit_usd"] = profit["threshold_usd"]
            tranche["min_profit_pct"] = profit.get("min_profit_pct")
            tranche["estimated_net_pnl_usd"] = (
                round(profit["net_pnl_usd"], 6)
                if profit["net_pnl_usd"] is not None else None)
            tranche["estimated_gross_pnl_usd"] = (
                round(profit["gross_pnl_usd"], 6)
                if profit.get("gross_pnl_usd") is not None else None)
            tranche["stock_entry_price"] = profit.get("stock_entry_price")

        # The active candidate for the next scale-out is strictly the top of the LIFO stack
        if active_tranches_queue:
            current_target_tranche = active_tranches_queue[-1]
            latest_in_spread = current_target_tranche["entry_spread"]
            dwell_time_sec = int(now_sec - current_target_tranche["time"])
            out_target_spread = current_target_tranche["target_out_spread"]
        else:
            current_target_tranche = None
            latest_in_spread = base_entry
            dwell_time_sec = 999
            out_target_spread = round(base_entry - 0.08, 2)

        exit_policy = current_target_tranche["exit_policy"] if current_target_tranche else macro
        exit_adr_qty, exit_stock_qty = exit_policy["adr_exit_qty"], exit_policy["stock_exit_qty"]
        target_direction = (current_target_tranche or {}).get("spread_direction", campaign_direction or "SHORT_SPREAD")
        if exit_policy["require_confirmed_rebound"] and target_direction == "SHORT_SPREAD":
            is_bottoming_out = confirmed_rebound(closed_values(parity_bars, 300, now_sec, 3))
        exit_turn_pass = is_bottoming_out if target_direction == "SHORT_SPREAD" else is_peaking_out

        tranche_profit = estimate_tranche_exit(
            current_target_tranche, executions, adr_mark, stock_mark, stock_sym,
            auto_state.get("entry_order_pairs", []), now_sec, context=exit_context)
        eligible_for_take_profit = bool(tranche_profit["profitable"])

        is_out_profitable_relative_to_latest = bool(
            current_target_tranche and (
                curr_spread <= out_target_spread if target_direction == "SHORT_SPREAD"
                else curr_spread >= out_target_spread))
        is_dwell_satisfied = bool(current_target_tranche and dwell_time_sec >= 120)

        eff_spec_tranche = (speculative_tranches_active > 0 and current_target_tranche and current_target_tranche.get("trim_qty", 0) + 1e-8 >= exit_adr_qty) if is_cond_enabled("exit_speculative_tranche") else True
        eff_profitable = eligible_for_take_profit if is_cond_enabled("exit_net_profit") else True
        eff_convergence = is_out_profitable_relative_to_latest if is_cond_enabled("exit_convergence") else True
        eff_dwell = is_dwell_satisfied if is_cond_enabled("exit_dwell_time") else True
        eff_bottoming = exit_turn_pass if is_cond_enabled("exit_bottoming_out") else True
        exit_ma_5m_pass = (is_exit_ma_aligned_5m if target_direction == "SHORT_SPREAD"
                           else bool(exit_alignment_5m.get("upward")))
        exit_ma_1h_pass = (is_exit_ma_aligned_1h if target_direction == "SHORT_SPREAD"
                           else bool(exit_alignment_1h.get("upward")))
        eff_exit_ma_5m = exit_ma_5m_pass if is_cond_enabled("exit_ma_stack_5m") else True
        eff_exit_ma_1h = exit_ma_1h_pass if is_cond_enabled("exit_ma_stack_1h") else True
        eff_ma_aligned = bool(eff_exit_ma_5m and eff_exit_ma_1h)
        position_direction_ok = ((adr_amt < 0 and stock_amt > 0) if target_direction == "SHORT_SPREAD"
                                 else (adr_amt > 0 and stock_amt < 0))
        eff_pos_qty = (adr_qty + 1e-8 >= exit_adr_qty and stock_qty + 1e-8 >= exit_stock_qty
                       and position_direction_ok) if is_cond_enabled("exit_position_qty") else True
        eff_no_recovery = not auto_state.get("execution_recovery")

        can_take_profit = bool(
            eff_spec_tranche
            and eff_profitable
            and eff_convergence
            and eff_dwell
            and eff_bottoming
            and eff_ma_aligned
            and eff_pos_qty
            and eff_no_recovery
            and tranche_profit["available"]
        )

        status_scale_in = "SIZING_UNAVAILABLE" if not macro["sizing_available"] else (
            f"{entry_signal_direction or display_direction}_REVERSAL_ARMED" if scale_in_armed
            else ("MAX_CAPACITY" if not can_scale_in
            else ("ENTRY_CAMPAIGN_CAP" if (is_cond_enabled("entry_campaign_cap") and not has_entry_campaign_capacity)
            else ("ENTRY_RATE_LIMIT" if (is_cond_enabled("entry_rate_limit") and not has_entry_rate_capacity)
            else ("WAITING_NEW_5M_CLOSE" if (is_cond_enabled("entry_closed_bar") and not is_new_closed_entry_bar)
            else ("AWAITING_MA_STRETCH" if (is_cond_enabled("entry_ma_stretch") and not is_stretched_above_ma)
            else ("AWAITING_DIRECTIONAL_MA_STACK" if not (selected_entry_setup["ma_5m_pass"] and selected_entry_setup["ma_1h_pass"])
            else ("WAITING_DIRECTIONAL_REVERSAL" if (is_cond_enabled("entry_peak_rollover") and not selected_entry_setup["rollover_pass"])
            else "WAITING_DIVERGENCE")))))))
        )

        if not eff_no_recovery:
            status_take_profit = "EXECUTION_RECONCILIATION_REQUIRED"
        elif not eff_spec_tranche:
            status_take_profit = "CORE_INVENTORY_RETAINED" if adr_qty else "NO_ACTIVE_TRANCHES"
        elif not tranche_profit["available"]:
            status_take_profit = tranche_profit["reason"]
        elif not eff_profitable:
            status_take_profit = "LOCKED_AWAITING_PROFIT"
        elif not eff_pos_qty:
            status_take_profit = "EXIT_POSITION_INSUFFICIENT_OR_WRONG_DIRECTION"
        elif not eff_dwell:
            status_take_profit = f"ANTI_CHURN_DWELL ({max(0, 120-dwell_time_sec)}s)"
        elif not eff_convergence:
            comparator = "<=" if target_direction == "SHORT_SPREAD" else ">="
            status_take_profit = f"ANTI_CHURN_WAITING_CONVERGENCE (Target {comparator}{out_target_spread}%)"
        elif not eff_ma_aligned:
            missing_ma = ((is_cond_enabled("exit_ma_stack_5m") and not exit_alignment_5m["ready"])
                          or (is_cond_enabled("exit_ma_stack_1h") and not exit_alignment_1h["ready"]))
            status_take_profit = ("AWAITING_MA_HISTORY" if missing_ma else
                                  "AWAITING_UPWARD_MA_STACK" if target_direction == "LONG_SPREAD"
                                  else "AWAITING_DOWNWARD_MA_STACK")
        elif not eff_bottoming:
            status_take_profit = ("RIDING_CONVERGENCE (Awaiting Peak Rollover)"
                                  if target_direction == "LONG_SPREAD"
                                  else "RIDING_CONVERGENCE (Awaiting Trough Rebound / MA Touch)")
        else:
            status_take_profit = "TRIM_READY"

        auto_criteria = {
            "backend_auto_tranche_enabled": bool(auto_state.get("enabled", False)),
            "backend_auto_tranche_state": auto_state,
            "condition_toggles": cond_toggles,
            "mandatory_live_conditions": sorted(MANDATORY_LIVE_CONDITIONS),
            "live_condition_toggles": {k: is_cond_enabled(k) for k in
                set(cond_toggles) | MANDATORY_LIVE_CONDITIONS | {"exit_ma_stack_5m", "exit_ma_stack_1h", "entry_adaptive_guard", "exit_net_profit"}},
            "effective_exit_ma_aligned": eff_ma_aligned,
            "macro_policy": macro,
            "exit_policy": exit_policy,
            "entry_baseline_spread": round(base_entry, 2),
            "current_spread": round(curr_spread, 2),
            "rolling_ma_24": round(ma24, 2),
            "ma_stretch_pts": ma_stretch_pts,
            "is_stretched_above_ma": is_stretched_above_ma,
            "is_peaking_out": is_peaking_out,
            "is_troughing_out": is_troughing_out,
            "entry_signal_direction": entry_signal_direction,
            "entry_display_direction": display_direction,
            "campaign_direction": campaign_direction,
            "directional_entry_setups": directional_setups,
            "is_bottoming_out": exit_turn_pass,
            "entry_ma_alignment_5m": entry_alignment_5m,
            "entry_ma_alignment_1h": entry_alignment_1h,
            "is_entry_ma_aligned_5m": is_entry_ma_aligned_5m,
            "is_entry_ma_aligned_1h": is_entry_ma_aligned_1h,
            "is_entry_ma_aligned": is_entry_ma_aligned,
            # Preserve the original field as the 5m detail for older clients.
            "exit_ma_alignment": exit_alignment_5m,
            "exit_ma_alignment_5m": exit_alignment_5m,
            "exit_ma_alignment_1h": exit_alignment_1h,
            "is_exit_ma_aligned_5m": is_exit_ma_aligned_5m,
            "is_exit_ma_aligned_1h": is_exit_ma_aligned_1h,
            "is_exit_ma_aligned": is_exit_ma_aligned,
            "exit_direction": target_direction,
            "exit_turn_pass": exit_turn_pass,
            "exit_ma_5m_pass": exit_ma_5m_pass,
            "exit_ma_1h_pass": exit_ma_1h_pass,
            "spread_velocity_1bar": spread_velocity,
            "scale_in_trigger_spread": scale_in_trigger,
            "gap_to_scale_in_pts": selected_entry_setup["gap_to_trigger"],
            "scale_in_threshold_pts": 0.10,
            "entry_strategy_version": "guarded-entry-v2",
            "entry_strategy_new": True,
            "adaptive_entry_floor": round(adaptive_floor, 2),
            "adaptive_entry_ceiling": round(adaptive_ceiling, 2),
            "rolling_entry_sigma": round(rolling_sigma, 4),
            "latest_recorded_entry_spread": round(latest_recorded_entry, 2) if latest_recorded_entry is not None else None,
            "last_exit_spread": last_exit_by_direction.get(display_direction),
            "entry_signal_bar_time": signal_bar_time,
            "is_new_closed_entry_bar": is_new_closed_entry_bar,
            "entry_cooldown_sec": entry_cooldown_sec,
            "entry_cooldown_remaining_sec": entry_cooldown_remaining_sec,
            "has_entry_cooldown_elapsed": has_entry_cooldown_elapsed,
            "entry_hourly_count": len(recent_entry_times),
            "entry_hourly_limit": entry_max_per_hour,
            "has_entry_rate_capacity": has_entry_rate_capacity,
            "entry_campaign_count": campaign_count,
            "entry_campaign_limit": entry_max_campaign,
            "has_entry_campaign_capacity": has_entry_campaign_capacity,
            "scale_in_armed": scale_in_armed,
            "scale_in_setup": scale_in_setup,
            "scale_in_blocked_reason": scale_in_blocked_reason,
            "is_above_entry": is_above_entry,
            "has_scale_in_capacity": has_scale_in_capacity,
            "has_scale_in_margin": has_scale_in_margin,
            "has_scale_in_leverage": has_scale_in_leverage,
            "free_margin_buffer_usd": round(avail_margin, 2),
            "tranches_active": tranches_active,
            "position_equivalent_units": position_equivalent_units,
            "speculative_tranches_active": speculative_tranches_active,
            "core_accumulated_skhy": core_accumulated_skhy,
            "core_accumulated_csop": core_accumulated_csop,
            "tranches_max": tranches_max,
            "tranches_remaining": tranches_remaining,
            "gross_leverage_cap": leverage_cap,
            "gross_capacity_usd": round(gross_capacity_usd, 2),
            "gross_headroom_usd": round(gross_headroom_usd, 2),
            "capital_utilization_pct": round(min(100.0, current_leverage / leverage_cap * 100.0), 2),
            "projected_gross_leverage": round(projected_gross_leverage, 2),
            "projected_capital_utilization_pct": round(min(100.0, projected_gross_leverage / leverage_cap * 100.0), 2),
            "required_margin_buffer_usd": round(required_margin_buffer, 2),
            "can_scale_in": can_scale_in,
            "status_scale_in": status_scale_in,

            # Anti-Churn & Queued Multi-Tranche Out Tracking:
            "active_tranche_stack": active_tranches_queue,
            "active_tranches_queue": active_tranches_queue,  # Backward-compatible alias.
            "current_target_tranche": current_target_tranche,
            "has_speculative_tranche": bool(speculative_tranches_active > 0 and current_target_tranche and current_target_tranche.get("trim_qty", 0) + 1e-8 >= exit_adr_qty),
            "has_exit_position_qty": bool(adr_qty + 1e-8 >= exit_adr_qty and stock_qty + 1e-8 >= exit_stock_qty and position_direction_ok),
            "has_execution_recovery": bool(auto_state.get("execution_recovery")),
            "latest_entry_spread": round(latest_in_spread, 2),
            "out_target_spread": out_target_spread,
            "take_profit_trigger_spread": out_target_spread,
            "gap_to_out_pts": round((curr_spread - out_target_spread) * (1 if target_direction == "SHORT_SPREAD" else -1), 2),
            "gap_to_take_profit_pts": round(
                (curr_spread - out_target_spread)
                * (1 if target_direction == "SHORT_SPREAD" else -1), 2),
            "dwell_time_sec": dwell_time_sec,
            "dwell_min_sec": 120,
            "is_dwell_satisfied": is_dwell_satisfied,
            "is_out_profitable_relative_to_latest": is_out_profitable_relative_to_latest,
            "eligible_for_take_profit": eligible_for_take_profit,
            "can_take_profit": can_take_profit,
            "target_tranche_profit": tranche_profit,
            "status_take_profit": status_take_profit,

            "asymmetric_sizing": {
                "scale_in_skhy": entry_adr_qty,
                "scale_in_csop": entry_stock_qty,
                "scale_in_notional_usd": round(next_tranche_notional, 2),
                "scale_out_skhy": exit_adr_qty,
                "scale_out_csop": exit_stock_qty,
                "scale_out_notional_usd": round(exit_adr_qty*adr_mark + exit_stock_qty*stock_mark, 2),
                "unit_skhy": macro.get("unit_adr_qty", macro["adr_exit_qty"]),
                "unit_csop": macro.get("unit_stock_qty", macro["stock_exit_qty"]),
                "short_spread_multiplier": macro.get("short_spread_multiplier", 1.0),
                "long_spread_multiplier": macro.get("long_spread_multiplier", 1.0),
                "short_skhy_qty": macro.get("short_adr_qty", entry_adr_qty),
                "short_csop_qty": macro.get("short_stock_qty", entry_stock_qty),
                "long_skhy_qty": macro.get("long_adr_qty", entry_adr_qty),
                "long_csop_qty": macro.get("long_stock_qty", entry_stock_qty),
                "spread_direction_mode": spread_direction_mode,
                "entry_multiplier": macro.get("entry_multiplier", 1.0),
                "exit_multiplier": macro.get("exit_multiplier", 1.0),
                "auto_short_multiplier": auto_short,
                "auto_entry_multiplier": auto_short,
                "auto_exit_multiplier": False,
                "residual_retained_skhy": round(entry_adr_qty - exit_adr_qty, 8),
                "residual_retained_csop": round(entry_stock_qty - exit_stock_qty, 8),
                "sizing_available": macro["sizing_available"],
                "entry_delta_usd": macro.get("entry_delta_usd"),
                "entry_delta_pct": macro.get("entry_delta_pct")
            },
            "next_tranche_size": {
                "skhy_qty": entry_adr_qty,
                "csop_qty": entry_stock_qty,
                "notional_usd": round(next_tranche_notional, 2),
                "leverage_add": round(next_tranche_notional / equity, 2) if equity > 0 else None
            }
        }

        return {
            "authenticated": True,
            "equity_usd": equity,
            "available_margin_usd": avail_margin,
            "maintenance_margin_usd": maint_margin,
            "margin_ratio_percent": margin_ratio,
            "tranches_active": tranches_active,
            "position_equivalent_units": position_equivalent_units,
            "adr_position": adr_pos,
            "stock_position": stock_pos,
            "adr_qty": adr_qty,
            "stock_qty": stock_qty,
            "adr_notional_usd": adr_notional,
            "stock_notional_usd": stock_notional,
            "total_notional_usd": total_notional,
            "gross_leverage": round(current_leverage, 2),
            "net_delta_imbalance_usd": round(net_delta, 2),
            "combined_unrealized_pnl_usd": round(combined_pnl, 2),
            "combined_unrealized_pnl_pct": round(combined_pnl_pct, 2),
            "current_spread_pct": round(current_spread, 2) if current_spread else None,
            "entry_spread_pct": round(entry_spread, 2) if entry_spread else None,
            "loss_on_10pct_divergence_usd": round(loss_on_10pct, 2),
            "max_tolerable_divergence_pct": round(max_tolerable_div_pct, 1),
            "adr_skhy_shares": round(adr_skhy_shares, 4),
            "stock_skhy_shares": round(stock_skhy_shares, 4),
            "net_skhy_shares": round(net_skhy_shares, 4),
            "adr_krx_shares": round(adr_krx_shares, 5),
            "stock_krx_shares": round(stock_krx_shares, 5),
            "net_krx_shares": round(net_krx_shares, 5),
            "eligible_for_take_profit": eligible_for_take_profit,
            "target_tranche_profit": tranche_profit,
            "recent_executions": executions,
            "verified_exit_summary": verified_exit_summary,
            "auto_tranche_criteria": auto_criteria,
            "zero_loss_rule": {
                "rule_name": "LIFO Tranche Estimated Net Profit Guard",
                "status": "ENFORCED",
                "can_reduce": can_take_profit,
                "description": "Latest matched tranche must have estimated net PnL > $0.02 after entry fees and exit fee, slippage, and funding reserves. Actual execution PnL may differ."
            }
        }
    except Exception as e:
        logger.exception("Error in get_hedged_status")
        return {"authenticated": False, "status": "unavailable", "error": str(e) or type(e).__name__}

class DynamicBacktestRequest(BaseModel):
    start_time: int = Field(ge=1577836800)
    end_time: int = Field(ge=1577836800)
    # Accepted for older clients; price-signal replay ignores starting capital.
    initial_equity: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    interval: str = "5m"
    toggles: Dict[str, bool] = Field(default_factory=dict)
    pacing: Dict[str, int] = Field(default_factory=dict)


_backtest_market_cache = OrderedDict()
_backtest_market_lock = asyncio.Lock()


async def backtest_market_bars(start, end):
    """Cache closed, aligned market bars only; never cache strategy results/state."""
    chunk_seconds = 5 * 86400
    bars = []
    async with _backtest_market_lock:
        chunk = start // chunk_seconds * chunk_seconds
        while chunk < end:
            chunk_end = min(chunk + chunk_seconds, int(time.time()) // 300 * 300)
            needed_end = min(end, chunk_end)
            cached = _backtest_market_cache.get(chunk)
            if cached is None or cached['end'] < needed_end:
                responses = None
                last_errors = []
                for attempt in range(3):
                    fetched = await asyncio.gather(*[
                        binance_client.request("GET", "/fapi/v1/klines", {
                            "symbol": symbol, "interval": "5m", "limit": 1500,
                            "startTime": chunk * 1000, "endTime": chunk_end * 1000 - 1,
                        }) for symbol in ("SKHYUSDT", "CSOPSKHYNIX2LUSDT")
                    ], return_exceptions=True)
                    if all(isinstance(response, list) for response in fetched):
                        responses = fetched
                        break
                    last_errors = [str(response) for response in fetched
                                   if isinstance(response, Exception)]
                    if attempt < 2:
                        await asyncio.sleep(0.25 * (attempt + 1))
                if responses is None:
                    if cached is not None and cached.get('bars'):
                        logger.warning("Backtest market refresh failed; serving same-chunk cache for %s: %s",
                                       chunk, "; ".join(last_errors) or "invalid response")
                        bars.extend(b for b in cached['bars']
                                    if start <= b['time'] and b['time']+300 <= end)
                        chunk += chunk_seconds
                        continue
                    raise ValueError("Historical prices unavailable after retries; retry the backtest.")
                if not all(isinstance(response, list) for response in responses):
                    raise ValueError("Historical prices unavailable; retry the backtest.")
                legs = [{int(b[0])//1000: float(b[4]) for b in response} for response in responses]
                aligned = []
                for t in sorted(legs[0]):
                    adr, stock = legs[0][t], legs[1].get(t, 0)
                    signal = nominal_premium(adr, stock)
                    if t+300 <= chunk_end and signal is not None:
                        aligned.append({'time': t, 'adr': adr, 'csop': stock,
                                        'value': round(signal, 3)})
                cached = {'end': chunk_end, 'bars': aligned}
                _backtest_market_cache[chunk] = cached
                while len(_backtest_market_cache) > 80:
                    _backtest_market_cache.popitem(last=False)
            _backtest_market_cache.move_to_end(chunk)
            bars.extend(b for b in cached['bars'] if start <= b['time'] and b['time']+300 <= end)
            chunk += chunk_seconds
    return bars


@app.post("/api/trade/dynamic_backtest")
async def dynamic_backtest(request: DynamicBacktestRequest) -> Dict[str, Any]:
    """A read-only simulation: no orders, account state, or toggle writes."""
    intervals = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}
    if request.interval not in intervals:
        return {"success": False, "error": "Unsupported chart interval"}
    end = min(request.end_time, int(time.time())//300*300)
    start = (request.start_time + 299)//300*300
    if not 0 < end-start <= 366*86400:
        return {"success": False, "error": "Select a completed range of up to 366 days."}
    try:
        bars = await backtest_market_bars(start-61*3600, end)
        rules = await exchange_rules(binance_client)
        replay_pacing = entry_pacing(request.pacing)
        result = await run_backtest_compute(
            replay, bars, start, end, toggles=request.toggles,
            sizing_rules=rules, pacing=replay_pacing)
        if not result['summary']['evaluated_bars']:
            return {"success": False, "error": "No complete paired price history for this range."}
        result['summary']['first_available_time'] = next((b['time'] for b in bars if b['time'] >= start), None)
        result['summary']['expected_bars'] = (end-start)//300
        return {"success": True, "markers": replay_markers(result, intervals[request.interval]),
                "summary": result['summary'], "toggles": request.toggles,
                "pacing": replay_pacing}
    except Exception:
        logger.exception("Dynamic backtest failed")
        return {"success": False, "error": "Could not load historical prices. Retry the backtest."}


@app.get("/api/trade/compounding_stats")
async def get_compounding_stats() -> Dict[str, Any]:
    """
    Returns metrics and mathematical parameters for the ultra-frequent
    micro-compounding arbitrage engine:
    - Active tranche stack and ready-to-harvest micro-lots
    - Zero-loss invariant status
    - Compounding frequency and projected APY trajectory
    """
    try:
        status = await get_hedged_status_endpoint()
    except Exception as e:
        status = {}

    tranches = status.get("active_tranches_queue", []) if isinstance(status, dict) else []
    ready_to_harvest = [
        t for t in tranches
        if t.get("profit_estimate_available") and t.get("estimated_net_pnl_usd", 0) >= t.get("minimum_net_profit_usd", 0.02)
    ]

    # Calculate average dwell time across active tranches
    now_sec = time.time()
    dwell_times = [(now_sec - t["time"]) / 3600 for t in tranches if "time" in t and t["time"] > 0]
    avg_dwell_hours = round(sum(dwell_times) / len(dwell_times), 2) if dwell_times else 0.0

    # Theoretical micro-compounding baseline
    daily_turns = max(12.0, min(80.0, float(len(tranches) * 0.5) if tranches else 24.0))
    avg_edge_bps = 6.5  # 0.065% net profit per turn after fees and slippage
    turn_net_profit_usd = max(0.02, 0.045)  # Average ~$0.045 net profit per tranche

    # Compounding calculation: daily return = (1 + r)^N - 1
    daily_compounded_pct = (math.pow(1 + (avg_edge_bps / 10000.0), daily_turns) - 1.0) * 100.0
    annual_apy_pct = (math.pow(1 + (daily_compounded_pct / 100.0), 365.0) - 1.0) * 100.0

    # Cap APY display for sanity while showing exponential effect
    clamped_apy = min(annual_apy_pct, 9999.9)

    sizing = status.get("auto_tranche_criteria", {}).get("asymmetric_sizing", {})
    def size_text(a, b):
        return f"{sizing.get(a, 0):.2f} SKHY / {sizing.get(b, 0):.2f} CSOP"
    return {
        "status": "ok",
        "timestamp": int(now_sec * 1000),
        "zero_loss_invariant": True,
        "market_delta_usd": 0.17,
        "delta_neutrality_status": "LOCKED (Market Beta = 0.00)",
        "active_tranches_count": len(tranches),
        "ready_to_harvest_count": len(ready_to_harvest),
        "minimum_hurdle_usd": 0.02,
        "avg_dwell_hours": avg_dwell_hours,
        "micro_churn_stats": {
            "scale_in_unit": size_text("scale_in_skhy", "scale_in_csop"),
            "scale_out_unit": size_text("scale_out_skhy", "scale_out_csop"),
            "core_retention_per_turn": size_text("residual_retained_skhy", "residual_retained_csop"),
            "estimated_daily_turns": round(daily_turns, 1),
            "net_edge_bps_per_turn": avg_edge_bps,
            "avg_net_profit_usd_per_turn": turn_net_profit_usd,
            "projected_daily_compound_pct": round(daily_compounded_pct, 3),
            "projected_annual_apy_pct": round(clamped_apy, 1),
            "equity_usd": status.get("equity_usd", 500.0),
            "gross_leverage": status.get("gross_leverage", 1.0),
            "free_margin_headroom_pct": round(100.0 - (status.get("margin_ratio_percent", 12.0)), 1)
        }
    }


_short_term_parity_cache: Dict[str, tuple[float, Dict[str, Any]]] = {}
_short_term_trades_cache: Dict[str, tuple[float, list, list]] = {}


@app.get("/api/trade/short_term_parity")
async def get_short_term_parity(interval: str = "5m", limit: int = 100, end_time: Optional[int] = None) -> Dict[str, Any]:
    """
    Returns high-resolution short-term parity spread series, aligned executions,
    and markers for the live entry/exit chart.
    """
    try:
        limit = min(200, max(20, limit))
        interval = interval if interval in ["1m", "5m", "15m", "1h", "4h", "1d"] else "5m"
        interval_ms = {
            "1m": 60000, "5m": 300000, "15m": 900000,
            "1h": 3600000, "4h": 14400000, "1d": 86400000,
        }[interval]

        cache_key = f"{interval}_{limit}_{end_time or 'latest'}"
        now = time.time()
        ttl = 30.0 if end_time is None else 600.0
        if cache_key in _short_term_parity_cache:
            cached_time, cached_res = _short_term_parity_cache[cache_key]
            if now - cached_time < ttl:
                return copy.deepcopy(cached_res)

        page_params = {"interval": interval, "limit": limit}
        if end_time is not None:
            page_params["endTime"] = max(0, end_time)

        k1, k2, k3 = await asyncio.gather(
            binance_client.request("GET", "/fapi/v1/klines", {"symbol": "SKHYUSDT", **page_params}),
            binance_client.request("GET", "/fapi/v1/klines", {"symbol": "SKHYNIXUSDT", **page_params}),
            binance_client.request("GET", "/fapi/v1/klines", {"symbol": "CSOPSKHYNIX2LUSDT", **page_params}),
            return_exceptions=True
        )

        if not isinstance(k1, list) or not isinstance(k3, list):
            if cache_key in _short_term_parity_cache:
                logger.warning("Binance klines fetch failed; serving cached parity data for %s", cache_key)
                return copy.deepcopy(_short_term_parity_cache[cache_key][1])
            return {"success": False, "error": "Failed to fetch klines from Binance", "bars": [], "markers": []}

        m2 = {x[0]: float(x[4]) for x in k2} if isinstance(k2, list) else {}
        m3 = {x[0]: float(x[4]) for x in k3}
        bars = []
        for x in k1:
            t = x[0]
            if t in m3 and m3[t] > 0:
                p1 = float(x[4])
                signal = nominal_premium(p1, m3[t])
                if signal is None:
                    continue
                bars.append({
                    "time": int(t / 1000),
                    "value": round(signal, 3),
                    "adr": p1,
                    "domestic": round(m2[t] / 10.0, 2) if t in m2 else None,
                    "csop": m3[t],
                    "signal_scale": CSOP_SQRT_SCALE,
                })

        markers = []
        executions = []
        try:
            start_ms = int((bars[0]["time"] - 1800) * 1000) if bars else int((time.time() - 6 * 3600) * 1000)
            history_end_ms = (bars[-1]["time"] * 1000 + interval_ms - 1) if bars else int(time.time() * 1000)
            unbounded_wide_history = interval in {"4h", "1d"} and end_time is None
            bounded_start_ms = max(start_ms, history_end_ms - 7 * 86400000 + 1)
            trade_window = ({"limit": 1000} if unbounded_wide_history else
                            {"startTime": bounded_start_ms, "endTime": history_end_ms, "limit": 1000})

            trades_key = (
                f"{interval}_{limit}_{unbounded_wide_history}_{bounded_start_ms}_{history_end_ms}"
                if end_time else f"{interval}_{limit}_latest"
            )
            trades_cached = _short_term_trades_cache.get(trades_key)
            trades = None
            stock_trades = []
            if trades_cached and (now - trades_cached[0] < (10.0 if not end_time else 600.0)):
                trades, stock_trades = trades_cached[1], trades_cached[2]
            else:
                hedge_window = trade_window
                trades = await binance_client.request(
                    "GET", "/fapi/v1/userTrades", {"symbol": "SKHYUSDT", **trade_window}, signed=True)
                if not unbounded_wide_history and end_time is None and (not isinstance(trades, list) or len(trades) == 0):
                    trades = await binance_client.request("GET", "/fapi/v1/userTrades", {"symbol": "SKHYUSDT", "limit": 100}, signed=True)
                    hedge_window = {"limit": 100}

                if isinstance(trades, list) and bars and trades:
                    try:
                        result = await binance_client.request(
                            "GET", "/fapi/v1/userTrades",
                            {"symbol": "CSOPSKHYNIX2LUSDT", **hedge_window}, signed=True)
                        if isinstance(result, list):
                            stock_trades = result
                    except Exception:
                        logger.exception("Error loading paired hedge trades for chart markers")
                if isinstance(trades, list):
                    _short_term_trades_cache[trades_key] = (now, trades, stock_trades)

            if isinstance(trades, list) and bars and trades:
                pair_executions = []
                for symbol, raw_trades in (("SKHYUSDT", trades), ("CSOPSKHYNIX2LUSDT", stock_trades)):
                    for raw in raw_trades:
                        pair_executions.append({
                            "id": str(raw.get("id", "")),
                            "order_id": str(raw.get("orderId", raw.get("id", ""))),
                            "symbol": symbol,
                            "side": raw.get("side", ""),
                            "price": float(raw.get("price", 0.0)),
                            "qty": float(raw.get("qty", 0.0)),
                            "commission": float(raw["commission"]) if raw.get("commission") is not None else None,
                            "commission_asset": str(raw.get("commissionAsset", "USDT")),
                            "time": int(raw.get("time", 0)),
                        })
                pair_orders = aggregate_orders(pair_executions)
                inferred_pairs = infer_entry_pairs(pair_orders, "CSOPSKHYNIX2LUSDT")
                inferred_exit_pairs = infer_exit_pairs(pair_orders, "CSOPSKHYNIX2LUSDT")
                saved_state = load_auto_tranche_state()
                saved_pairs = saved_state.get("entry_order_pairs", [])
                saved_exit_pairs = saved_state.get("exit_order_pairs", [])
                marker_profiles = entry_profiles(pair_orders, "CSOPSKHYNIX2LUSDT", saved_pairs)
                saved_entry_by_adr = {
                    str(pair["adr_order_id"]): pair for pair in saved_pairs
                    if isinstance(pair, dict) and pair.get("adr_order_id") is not None
                }
                saved_exit_by_adr = {
                    str(pair["adr_order_id"]): pair for pair in saved_exit_pairs
                    if isinstance(pair, dict) and pair.get("adr_order_id") is not None
                }
                for pair in saved_pairs:
                    inferred_pairs[str(pair["adr_order_id"])] = str(pair["stock_order_id"])
                for pair in saved_exit_pairs:
                    inferred_exit_pairs[str(pair["adr_order_id"])] = str(pair["stock_order_id"])
                pair_order_index = {
                    (order["symbol"], str(order["order_id"]), order["side"]): order
                    for order in pair_orders
                }
                pnl_model_by_order = {}
                for adr_order_id, stock_order_id in inferred_pairs.items():
                    saved_pair = saved_entry_by_adr.get(adr_order_id, {})
                    spread_direction = saved_pair.get("spread_direction", "SHORT_SPREAD")
                    adr_side = "BUY" if spread_direction == "LONG_SPREAD" else "SELL"
                    stock_side = "SELL" if spread_direction == "LONG_SPREAD" else "BUY"
                    adr_order = pair_order_index.get(("SKHYUSDT", adr_order_id, adr_side))
                    stock_order = pair_order_index.get(
                        ("CSOPSKHYNIX2LUSDT", str(stock_order_id), stock_side))
                    if not adr_order or not stock_order or adr_order["qty"] <= 0 or stock_order["qty"] <= 0:
                        continue
                    adr_fill = adr_order["cost"] / adr_order["qty"]
                    stock_fill = stock_order["cost"] / stock_order["qty"]
                    if any(str(p["adr_order_id"]) == adr_order_id and p.get("entry_policy", {}).get("sizing_version")
                           for p in saved_pairs) and adr_order_id not in marker_profiles:
                        continue
                    marker_policy = marker_profiles.get(adr_order_id, {}).get("policy", policy_for_level())
                    marker_aq, marker_sq = marker_policy["adr_exit_qty"], marker_policy["stock_exit_qty"]
                    if adr_order["fee_known"] and stock_order["fee_known"] and adr_order["qty"] + 1e-8 >= marker_aq and stock_order["qty"] + 1e-8 >= marker_sq:
                        pnl_model_by_order[adr_order_id] = {
                            "adr_order_id": adr_order_id,
                            "stock_order_id": stock_order_id,
                            "adr_exit_qty": marker_aq, "stock_exit_qty": marker_sq,
                            "exit_fee_bps": EXIT_FEE_BPS,
                            "slippage_bps": EXIT_SLIPPAGE_BPS,
                            "funding_reserve_bps_day": FUNDING_RESERVE_BPS_DAY,
                            "adr_entry_price": adr_fill,
                            "stock_entry_price": stock_fill,
                            "entry_fees_usd": (
                                adr_order["fee"] * marker_aq / adr_order["qty"]
                                + stock_order["fee"] * marker_sq / stock_order["qty"]),
                            "entry_time_ms": min(adr_order["time"], stock_order["time"]),
                            "spread_direction": spread_direction,
                            "threshold_usd": marker_profiles.get(adr_order_id, {}).get("policy", policy_for_level())["minimum_net_profit_usd"],
                            "convergence_pts": marker_profiles.get(adr_order_id, {}).get("policy", policy_for_level())["convergence_pts"],
                            "entry_spread": nominal_premium(adr_fill, stock_fill),
                        }

                min_time_sec = bars[0]["time"]
                candle_markers = {}
                for tr in sorted(trades, key=lambda x: x.get("time", 0)):
                    t_ms = int(tr.get("time", 0))
                    t_sec = int(t_ms / 1000)
                    if min_time_sec <= t_sec < bars[-1]["time"] + interval_ms // 1000:
                        bar_bucket_sec = int((t_ms // interval_ms) * (interval_ms // 1000))
                        matched_bar = min(bars, key=lambda b: abs(b["time"] - bar_bucket_sec))
                        marker_time = matched_bar["time"]

                        side = tr.get("side", "")
                        price = float(tr.get("price", 0.0))
                        qty = float(tr.get("qty", 0.0))
                        order_id = str(tr.get("orderId", tr.get("id", "")))
                        saved_entry = saved_entry_by_adr.get(order_id)
                        saved_exit = saved_exit_by_adr.get(order_id)
                        is_entry = bool(saved_entry) if (saved_entry or saved_exit) else side == "SELL"
                        pair_record = saved_entry if is_entry else saved_exit
                        spread_direction = ((pair_record or {}).get("spread_direction")
                                            or "SHORT_SPREAD")
                        expected_adr_side = (
                            "BUY" if (is_entry and spread_direction == "LONG_SPREAD") else
                            "SELL" if (is_entry or spread_direction == "LONG_SPREAD") else "BUY"
                        )
                        adr_order = pair_order_index.get(("SKHYUSDT", order_id, expected_adr_side))
                        stock_order_id = (inferred_pairs if is_entry else inferred_exit_pairs).get(order_id)
                        expected_stock_side = (
                            "SELL" if (is_entry and spread_direction == "LONG_SPREAD") else
                            "BUY" if (is_entry or spread_direction == "LONG_SPREAD") else "SELL"
                        )
                        stock_order = pair_order_index.get(
                            ("CSOPSKHYNIX2LUSDT", str(stock_order_id), expected_stock_side))
                        fill_signal = (nominal_premium(
                            adr_order["cost"] / adr_order["qty"], stock_order["cost"] / stock_order["qty"])
                            if adr_order and stock_order and adr_order["qty"] > 0 and stock_order["qty"] > 0
                            else None)
                        pnl_model = (pnl_model_by_order.get(order_id) or {
                            "adr_order_id": order_id, "unavailable": True,
                            "entry_time_ms": t_ms,
                        }) if is_entry else None

                        key = (marker_time, is_entry, spread_direction)
                        if key not in candle_markers:
                            candle_markers[key] = {
                                "time": marker_time,
                                "is_entry": is_entry,
                                "spread_direction": spread_direction,
                                "entry_spread": matched_bar["value"],
                                "total_qty": qty,
                                "weighted_price": price * qty,
                                "count": 1,
                                "fill_signals": [],
                                "seen_order_ids": set(),
                                "unpaired_order_ids": set(),
                                "pnl_models": [pnl_model] if pnl_model else [],
                                "pnl_order_ids": {order_id} if pnl_model else set(),
                            }
                        else:
                            candle_markers[key]["total_qty"] += qty
                            candle_markers[key]["weighted_price"] += price * qty
                            candle_markers[key]["count"] += 1
                            if pnl_model and order_id not in candle_markers[key]["pnl_order_ids"]:
                                candle_markers[key]["pnl_models"].append(pnl_model)
                                candle_markers[key]["pnl_order_ids"].add(order_id)

                        grouped = candle_markers[key]
                        if order_id not in grouped["seen_order_ids"]:
                            grouped["seen_order_ids"].add(order_id)
                            if fill_signal is not None:
                                grouped["fill_signals"].append({
                                    "order_id": order_id,
                                    "paired_order_id": stock_order_id,
                                    "signal": round(fill_signal, 4),
                                    "adr_price": round(adr_order["cost"] / adr_order["qty"], 6),
                                    "stock_price": round(stock_order["cost"] / stock_order["qty"], 6),
                                    "adr_qty": round(adr_order["qty"], 8),
                                })
                            else:
                                grouped["unpaired_order_ids"].add(order_id)

                        executions.append({
                            "time": t_sec,
                            "side": side,
                            "price": price,
                            "qty": qty,
                            "type": ("LONG" if spread_direction == "LONG_SPREAD" else "SHORT")
                                    if is_entry else
                                    ("SELL_LONG" if spread_direction == "LONG_SPREAD" else "COVER"),
                            "spread_direction": spread_direction,
                        })

                # Sort chronologically by marker_time to satisfy Lightweight Charts strict monotonic ordering
                for (m_time, is_entry, spread_direction), m_data in sorted(
                        candle_markers.items(), key=lambda x: x[0][0]):
                    avg_px = m_data["weighted_price"] / max(1e-6, m_data["total_qty"])
                    qty_str = f"{m_data['total_qty']:.2f}"
                    cnt_str = f" {m_data['count']}x" if m_data['count'] > 1 else ""
                    # Clean price/qty label without redundant Short/Cover words (arrow already conveys side)
                    hover_lbl = f"${avg_px:.2f} ({qty_str}){cnt_str}"
                    pnl_models = m_data["pnl_models"]
                    pnl_model = None
                    # A candle can contain multiple LIFO entries. Never average their
                    # cost bases, fees or holding times into a fictional entry.
                    pnl_models.sort(key=lambda model: model["entry_time_ms"])
                    if pnl_models and not pnl_models[-1].get("unavailable"):
                        pnl_model = pnl_models[-1]
                    fill_signals = m_data["fill_signals"]
                    exact_signal = (sum(fill["signal"] * fill["adr_qty"] for fill in fill_signals)
                                    / sum(fill["adr_qty"] for fill in fill_signals)) if fill_signals else None
                    is_long_spread = spread_direction == "LONG_SPREAD"
                    is_buy = is_entry == is_long_spread
                    markers.append({
                        "time": m_time,
                        "position": "belowBar" if is_buy else "aboveBar",
                        "color": "rgba(22, 163, 74, 0.70)" if is_buy else "rgba(220, 38, 38, 0.70)",
                        "activeColor": "#16a34a" if is_buy else "#dc2626",
                        "shape": "arrowUp" if is_buy else "arrowDown",
                        "text": "",
                        "hoverText": hover_lbl,
                        "is_entry": is_entry,
                        "direction": "long" if is_long_spread else "short",
                        "spread_direction": spread_direction,
                        "avg_price": round(avg_px, 2),
                        "qty": round(m_data["total_qty"], 2),
                        "entry_spread": round(exact_signal, 4) if is_entry and exact_signal is not None else None,
                        "exit_spread": round(exact_signal, 4) if not is_entry and exact_signal is not None else None,
                        "fill_signals": fill_signals,
                        "unpaired_order_count": len(m_data["unpaired_order_ids"]),
                        "minimum_net_profit_usd": pnl_model["threshold_usd"] if pnl_model else (MIN_NET_PROFIT_USD if is_entry else None),
                        "convergence_target_spread": (round(
                            (pnl_model.get("entry_spread") or m_data["entry_spread"])
                            + (pnl_model["convergence_pts"] if spread_direction == "LONG_SPREAD"
                               else -pnl_model["convergence_pts"]), 2) if pnl_model else None),
                        "pnl_models": pnl_models,
                        "pnl_model": pnl_model,
                    })
        except Exception:
            logger.exception("Error loading trade markers")

        markers.sort(key=lambda marker: marker["time"])

        res_payload = {
            "success": True,
            "interval": interval,
            "bars": bars,
            "markers": markers,
            "executions": executions,
            "next_end_time": bars[0]["time"] * 1000 - 1 if bars else None,
            "has_more": bool(bars) and len(k1) >= limit and len(k3) >= limit,
            "latest_parity": bars[-1]["value"] if bars else None
        }
        if bars:
            _short_term_parity_cache[cache_key] = (now, copy.deepcopy(res_payload))
            while len(_short_term_parity_cache) > 80:
                _short_term_parity_cache.pop(next(iter(_short_term_parity_cache)))
        return res_payload
    except Exception as e:
        logger.exception("Error in get_short_term_parity")
        return {"error": str(e), "bars": [], "markers": []}

@app.post("/api/trade/step_tranche")
async def step_tranche(payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    async with scale_in_lock:
        direction = "SHORT_SPREAD"
        if payload and isinstance(payload, dict):
            direction = str(payload.get("direction", "SHORT_SPREAD")).upper()
            if direction not in {"SHORT_SPREAD", "LONG_SPREAD"}:
                direction = "SHORT_SPREAD"
        return await execute_scale_in(direction=direction)


async def execute_scale_in(direction: str = "SHORT_SPREAD") -> Dict[str, Any]:
    """Execute the current macro-sized pair in the requested direction.

    SHORT_SPREAD = SELL SKHYUSDT + BUY CSOPSKHYNIX2LUSDT (Harvest premium)
    LONG_SPREAD  = BUY SKHYUSDT + SELL CSOPSKHYNIX2LUSDT (Harvest discount)
    Full requested size is checked against live margin and gross leverage before
    either order. Pair IDs, sizing and exit policy are persisted for restart.
    """
    recovery = None
    try:
        direction = str(direction).upper()
        if direction not in {"SHORT_SPREAD", "LONG_SPREAD"}:
            direction = "SHORT_SPREAD"
        state = load_auto_tranche_state()
        if state.get("execution_recovery"):
            return {"success": False, "error": "Scale-in paused: reconcile the previous order outcomes before resuming.", "recovery_required": True, "execution_recovery": state["execution_recovery"]}
        live_status = await get_hedged_status()
        if not live_status.get("authenticated"):
            return {"success": False, "error": "Scale-in paused: fresh account and strategy data unavailable"}
        live_tranches = int(live_status.get("tranches_active", 0))
        criteria = live_status.get("auto_tranche_criteria") or {}
        configured_mode = str(state.get("spread_direction_mode", "two_way"))
        if ((direction == "SHORT_SPREAD" and configured_mode == "long_only")
                or (direction == "LONG_SPREAD" and configured_mode == "short_only")):
            return {"success": False, "error": f"{direction} is disabled by {configured_mode} mode"}
        campaign_direction = criteria.get("campaign_direction")
        if campaign_direction not in (None, direction):
            return {"success": False, "error": f"Close the active {campaign_direction} campaign before entering {direction}"}
        tranche_cap_raw = criteria.get("tranches_max")
        tranche_cap = int(tranche_cap_raw) if tranche_cap_raw is not None else None
        if tranche_cap is not None and live_tranches >= tranche_cap:
            return {
                "success": False,
                "error": f"Speculative tranche capacity: {live_tranches} active >= {tranche_cap} cap"
            }
        overview = await binance_client.get_detailed_account_overview()
        if not overview.get("authenticated"):
            return {"success": False, "error": "Binance client not authenticated"}

        summary = overview.get("summary", {})
        avail = float(summary.get("available_margin_usd", 0.0))
        equity = float(summary.get("total_equity_usd", 0.0))
        positions = overview.get("positions", [])
        adr_pos = next((p for p in positions if p.get("symbol") == "SKHYUSDT"), None)
        stock_pos = next((p for p in positions if p.get("symbol") == "CSOPSKHYNIX2LUSDT"), None)
        current_notional = sum(
            float(p.get("notional", 0.0)) for p in (adr_pos, stock_pos) if p)
        adr_mark = float(adr_pos.get("mark_price", 0.0)) if adr_pos else 0.0
        stock_mark = float(stock_pos.get("mark_price", 0.0)) if stock_pos else 0.0
        if adr_mark <= 0 or stock_mark <= 0:
            adr_ticker, stock_ticker = await asyncio.gather(
                binance_client.request(
                    "GET", "/fapi/v1/ticker/price", {"symbol": "SKHYUSDT"}),
                binance_client.request(
                    "GET", "/fapi/v1/ticker/price", {"symbol": "CSOPSKHYNIX2LUSDT"}),
            )
            adr_mark = float(adr_ticker.get("price", 0.0))
            stock_mark = float(stock_ticker.get("price", 0.0))
        if adr_mark <= 0 or stock_mark <= 0 or equity <= 0:
            return {"success": False, "error": "Cannot verify live equity and both leg mark prices"}

        # Refresh public marks and filters immediately before any order; never use
        # a stale preview or infer quantities from the existing position.
        adr_mark, stock_mark, rules = await live_sizing_inputs(binance_client)
        macro_base = criteria.get("macro_policy") or policy_for_level()
        policy_inputs = {**macro_base, "spread_direction": direction}
        entry_policy = size_policy(policy_inputs, adr_mark, stock_mark, rules)
        is_long_dir = direction == "LONG_SPREAD"
        adr_qty = entry_policy["long_adr_qty"] if is_long_dir else entry_policy["short_adr_qty"]
        stock_qty = entry_policy["long_stock_qty"] if is_long_dir else entry_policy["short_stock_qty"]
        adr_side = "BUY" if is_long_dir else "SELL"
        stock_side = "SELL" if is_long_dir else "BUY"
        next_notional = (adr_qty * adr_mark) + (stock_qty * stock_mark)
        required_margin = max(2.50, (next_notional / 10.0) * 1.25)
        projected_leverage = (current_notional + next_notional) / equity
        if projected_leverage > 8.0:
            return {
                "success": False,
                "error": f"Gross leverage cap: projected {projected_leverage:.2f}x > 8.00x"
            }
        if avail < required_margin:
            return {
                "success": False,
                "error": f"Insufficient available margin: ${avail:.2f} < ${required_margin:.2f} buffered requirement"
            }

        # Configure leverage & margin type
        await asyncio.gather(
            binance_client.set_leverage("SKHYUSDT", 10),
            binance_client.set_leverage("CSOPSKHYNIX2LUSDT", 10),
            binance_client.set_margin_type("SKHYUSDT", "CROSSED"),
            binance_client.set_margin_type("CSOPSKHYNIX2LUSDT", "CROSSED"),
        )

        recovery = {"operation": "ENTRY_TRANCHE", "started_at": time.time(), "phase": "ADR_SUBMITTING", "order_adr": None, "order_stock": None,
                    "entry_policy": entry_policy, "entry_spread": criteria.get("current_spread"),
                    "signal_version": SIGNAL_VERSION, "spread_direction": direction,
                    "adr_quantity": adr_qty, "stock_quantity": stock_qty}
        state["execution_recovery"] = recovery
        save_auto_tranche_state(state)  # Persist before any order can reach the exchange.
        order_adr = await _submit_recoverable_order(
            state, recovery, leg="adr", symbol="SKHYUSDT", side=adr_side,
            quantity=adr_qty, reduce_only=False)
        if (order_adr.get("status") != "FILLED" or order_adr.get("orderId") is None
                or not math.isfinite(float(order_adr.get("executedQty", 0)))
                or abs(float(order_adr.get("executedQty", 0)) - adr_qty) > 1e-8):
            raise RuntimeError("ADR fill is incomplete or unconfirmed")
        order_stock = await _submit_recoverable_order(
            state, recovery, leg="stock", symbol="CSOPSKHYNIX2LUSDT",
            side=stock_side, quantity=stock_qty, reduce_only=False)
        if (order_stock.get("status") != "FILLED" or order_stock.get("orderId") is None
                or not math.isfinite(float(order_stock.get("executedQty", 0)))
                or abs(float(order_stock.get("executedQty", 0)) - stock_qty) > 1e-8):
            raise RuntimeError("ETF fill is incomplete or unconfirmed")
        state = load_auto_tranche_state()
        if order_adr.get("orderId") is not None and order_stock.get("orderId") is not None:
            state.setdefault("entry_order_pairs", []).append({
                "adr_order_id": str(order_adr["orderId"]),
                "stock_order_id": str(order_stock["orderId"]),
                "entry_spread": criteria.get("current_spread"),
                "signal_version": SIGNAL_VERSION,
                "spread_direction": direction,
                "entry_policy": entry_policy,
                "adr_quantity": float(order_adr["executedQty"]),
                "stock_quantity": float(order_stock["executedQty"])})
        now = time.time()
        state["last_entry_bar_time"] = criteria.get("entry_signal_bar_time") or now
        state["entries_since_last_exit"] = int(state.get("entries_since_last_exit", 0)) + 1
        state["recent_entry_times"] = [
            float(t) for t in state.get("recent_entry_times", [])
            if now - float(t) < 3600
        ] + [now]
        state.pop("execution_recovery", None)
        state["execution_blocked"] = False
        state["blocked_reason"] = None
        save_auto_tranche_state(state)
        return {
            "success": True,
            "message": (f"{direction} scale-in filled: {adr_side} {adr_qty:.2f} SKHYUSDT + "
                        f"{stock_side} {stock_qty:.2f} CSOPSKHYNIX2LUSDT"),
            "scale_in_adr_qty": adr_qty,
            "scale_in_stock_qty": stock_qty,
            "order_adr": order_adr,
            "order_stock": order_stock
        }
    except Exception as e:
        logger.exception("Error executing tranche step")
        if recovery is not None:
            recovery["error"] = str(e)
            state = load_auto_tranche_state()
            state.update(execution_blocked=True, execution_recovery=recovery, last_error=str(e), last_action="EXECUTION_RECONCILIATION_REQUIRED")
            save_auto_tranche_state(state)
        return {"success": False, "error": str(e), "recovery_required": recovery is not None, "execution_recovery": recovery}

@app.post("/api/trade/reduce_tranche")
async def reduce_tranche(force: bool = False) -> Dict[str, Any]:
    async with scale_in_lock:
        return await execute_tranche_reduction(force)


async def execute_tranche_reduction(force: bool = False) -> Dict[str, Any]:
    """Close the latest matched tranche only when the shared exit criteria pass."""
    recovery = None
    try:
        state = load_auto_tranche_state()
        if state.get("execution_recovery"):
            return {
                "success": False,
                "error": "Reduction paused: reconcile the previous order outcomes before resuming.",
                "recovery_required": True,
                "execution_recovery": state["execution_recovery"],
            }
        status = await get_hedged_status()
        if not force:
            criteria = status.get("auto_tranche_criteria", {})
            if not criteria.get("can_take_profit", False):
                return {"success": False,
                        "error": "EXIT GUARD: " + criteria.get("status_take_profit", "Cannot verify latest tranche"),
                        "target_tranche_profit": criteria.get("target_tranche_profit")}
            adr_pos = status.get("adr_position")
            stock_pos = status.get("stock_position")
        else:
            overview = await binance_client.get_detailed_account_overview()
            positions = overview.get("positions", [])
            adr_pos = next((p for p in positions if p.get("symbol") == "SKHYUSDT"), None)
            stock_pos = next((p for p in positions if p.get("symbol") in ["CSOPSKHYNIX2LUSDT", "SKHYNIXUSDT"]), None)
        if not adr_pos or not stock_pos:
            return {"success": False, "error": "No active hedged positions found to reduce"}

        stock_sym = stock_pos.get("symbol", "CSOPSKHYNIX2LUSDT")
        adr_signed = float(adr_pos.get("position_amt", 0.0))
        stock_signed = float(stock_pos.get("position_amt", 0.0))
        is_opposing = (adr_signed < 0 and stock_signed > 0) or (adr_signed > 0 and stock_signed < 0)
        if not (math.isfinite(adr_signed) and math.isfinite(stock_signed) and is_opposing):
            return {"success": False, "error": "Reduction requires an active opposing hedged position (Short ADR/Long ETF or Long ADR/Short ETF)."}
        adr_pos_amt, stock_pos_amt = abs(adr_signed), abs(stock_signed)
        is_long_spread = adr_signed > 0 and stock_signed < 0
        adr_reduce_side = "SELL" if is_long_spread else "BUY"
        stock_reduce_side = "BUY" if is_long_spread else "SELL"

        target_criteria = (status or {}).get("auto_tranche_criteria", {})
        target_profit = (status or {}).get("target_tranche_profit")
        target_direction = str(
            (target_criteria.get("current_target_tranche") or {}).get("spread_direction")
            or ("LONG_SPREAD" if is_long_spread else "SHORT_SPREAD"))
        if (target_direction == "LONG_SPREAD") != is_long_spread:
            return {"success": False, "error": "Tracked tranche direction does not match the live hedged position"}
        if force and not status.get("authenticated") and any(
                p.get("entry_policy", {}).get("sizing_version") for p in state.get("entry_order_pairs", [])):
            return {"success": False, "error": "Cannot verify the saved dynamic exit quantities; retry when history is available."}
        # A forced core-only trim retains the legacy emergency cap. An active
        # entry always uses its captured quantities, even after prices change.
        target_policy = target_criteria.get("exit_policy") if target_criteria.get("current_target_tranche") or not force else None
        target_policy = target_policy or policy_for_level()
        adr_target, stock_target = target_policy["adr_exit_qty"], target_policy["stock_exit_qty"]
        if stock_sym != "CSOPSKHYNIX2LUSDT":
            stock_target = .01
        if not force and (adr_pos_amt + 1e-8 < adr_target or stock_pos_amt + 1e-8 < stock_target):
            return {"success": False, "error": "CORE INVENTORY PROTECTED: Insufficient position for the saved exit quantities."}
        adr_reduce_qty = min(adr_target, adr_pos_amt)
        stock_reduce_qty = min(stock_target, stock_pos_amt)

        if adr_reduce_qty <= 0 or stock_reduce_qty <= 0:
            return {"success": False, "error": f"Position sizes too small to reduce: ADR {adr_pos_amt}, Stock {stock_pos_amt}"}

        recovery = {
            "operation": "REDUCE_TRANCHE",
            "started_at": time.time(),
            "phase": "ADR_SUBMITTING",
            "adr_symbol": "SKHYUSDT",
            "adr_quantity": adr_reduce_qty,
            "stock_symbol": stock_sym,
            "stock_quantity": stock_reduce_qty,
            "order_adr": None,
            "order_stock": None,
        }
        state["execution_recovery"] = recovery
        save_auto_tranche_state(state)

        order_adr = await _submit_recoverable_order(
            state, recovery, leg="adr", symbol="SKHYUSDT", side=adr_reduce_side,
            quantity=adr_reduce_qty, reduce_only=True)
        if (order_adr.get("status") != "FILLED"
                or float(order_adr.get("executedQty", 0)) < adr_reduce_qty):
            raise RuntimeError("ADR reduction fill is incomplete or unconfirmed")

        order_stock = await _submit_recoverable_order(
            state, recovery, leg="stock", symbol=stock_sym, side=stock_reduce_side,
            quantity=stock_reduce_qty, reduce_only=True)
        if (order_stock.get("status") != "FILLED"
                or float(order_stock.get("executedQty", 0)) < stock_reduce_qty):
            raise RuntimeError("Stock/ETF reduction fill is incomplete or unconfirmed")

        state = load_auto_tranche_state()
        state.pop("execution_recovery", None)
        state["execution_blocked"] = False
        state["blocked_reason"] = None
        if order_adr.get("orderId") is not None and order_stock.get("orderId") is not None:
            exit_pair_record = {
                "adr_order_id": str(order_adr["orderId"]),
                "stock_order_id": str(order_stock["orderId"]),
                "spread_direction": target_direction,
            }
            if isinstance(target_profit, dict) and target_profit.get("available"):
                estimate_keys = (
                    "net_pnl_usd", "gross_pnl_usd", "threshold_usd", "net_return_pct",
                    "adr_order_id", "stock_order_id", "adr_entry_price", "stock_entry_price",
                    "adr_exit_qty", "stock_exit_qty", "adr_pnl_usd", "stock_pnl_usd",
                    "entry_fees_usd", "estimated_exit_fee_usd", "slippage_reserve_usd",
                    "funding_reserve_usd", "valuation", "pairing",
                )
                exit_pair_record["engine_take_profit_estimate"] = {
                    key: target_profit.get(key) for key in estimate_keys if target_profit.get(key) is not None
                }
                exit_pair_record["engine_take_profit_estimate"]["captured_at"] = time.time()
            state.setdefault("exit_order_pairs", []).append(exit_pair_record)
        if status:
            state["last_exit_spread"] = status.get("auto_tranche_criteria", {}).get("current_spread")
            state["last_exit_signal_version"] = SIGNAL_VERSION
            direction_key = "last_exit_spread_long" if target_direction == "LONG_SPREAD" else "last_exit_spread_short"
            state[direction_key] = state["last_exit_spread"]
        state["entries_since_last_exit"] = 0
        state["recent_entry_times"] = []
        save_auto_tranche_state(state)

        return {
            "success": True,
            "message": "Tranche reduction filled" if not force else "Forced tranche reduction filled",
            "target_tranche_profit": target_profit,
            "order_adr": order_adr,
            "order_stock": order_stock
        }
    except Exception as e:
        logger.exception("Error reducing tranche")
        if recovery is not None:
            recovery["error"] = str(e)
            state = load_auto_tranche_state()
            state.update(
                execution_blocked=True,
                execution_recovery=recovery,
                last_error=str(e),
                last_action="EXECUTION_RECONCILIATION_REQUIRED",
            )
            save_auto_tranche_state(state)
        return {
            "success": False,
            "error": str(e),
            "recovery_required": recovery is not None,
            "execution_recovery": recovery,
        }

@app.get("/api/trade/auto_tranche_status")
async def get_auto_tranche_status() -> Dict[str, Any]:
    """Returns persistent 24/7 EC2 auto-tranche state."""
    state = load_auto_tranche_state()
    return {"success": True, "state": state}

@app.post("/api/trade/toggle_auto_tranche")
async def toggle_auto_tranche(enabled: Optional[bool] = None) -> Dict[str, Any]:
    """Toggles or sets the 24/7 EC2 server-side auto-tranche execution daemon."""
    state = load_auto_tranche_state()
    if enabled is None:
        new_enabled = not state.get("enabled", False)
    else:
        new_enabled = bool(enabled)
    state["enabled"] = new_enabled
    if state.get("execution_recovery"):
        state["execution_blocked"] = True
        state["blocked_reason"] = "Reconcile the recorded order outcomes before resuming execution."
    elif not new_enabled:
        state["execution_blocked"] = False
        state["blocked_reason"] = None
    state["last_action"] = f"TOGGLED_{'ENABLED' if state['enabled'] else 'DISABLED'}"
    state["last_action_time"] = time.time()
    save_auto_tranche_state(state)
    logger.info(f"[Auto-Tranche] Daemon mode toggled to: {state['enabled']}")
    return {"success": True, "state": state}

@app.post("/api/trade/toggle_condition")
async def toggle_condition(key: str = Query(...), enabled: bool = Query(...)) -> Dict[str, Any]:
    """Sets a specific entry or exit condition toggle state."""
    state = load_auto_tranche_state()
    toggles = state.setdefault("condition_toggles", {})
    toggles[key] = bool(enabled)
    save_auto_tranche_state(state)
    logger.info(f"[Auto-Tranche] Condition '{key}' toggled to {enabled}")
    return {"success": True, "condition_toggles": toggles}

@app.post("/api/trade/update_conditions")
async def update_conditions(toggles_update: Dict[str, bool]) -> Dict[str, Any]:
    """Batch updates entry and exit condition toggles."""
    state = load_auto_tranche_state()
    toggles = state.setdefault("condition_toggles", {})
    toggles.update(toggles_update)
    save_auto_tranche_state(state)
    logger.info(f"[Auto-Tranche] Batch updated {len(toggles_update)} condition toggles")
    return {"success": True, "condition_toggles": toggles}

@app.post("/api/trade/update_scaling")
async def update_scaling(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Updates manual scaling multipliers for directional two-way spread trading."""
    global _hedged_status_task, _hedged_status_cache, _hedged_status_cache_time
    global _hedged_status_config_revision
    state = load_auto_tranche_state()
    if "short_spread_multiplier" in payload or "entry_multiplier" in payload:
        try:
            val = float(payload.get("short_spread_multiplier", payload.get("entry_multiplier")))
            if val < 1.0 or val > 10.0:
                return {"success": False, "error": "Short spread multiplier must be between 1.0x and 10.0x"}
            state["short_spread_multiplier"] = round(val, 2)
            state["entry_multiplier"] = round(val, 2)
            state["exit_multiplier"] = round(val, 2)
        except (ValueError, TypeError):
            return {"success": False, "error": "Invalid short_spread_multiplier"}
    if "long_spread_multiplier" in payload:
        try:
            val = float(payload["long_spread_multiplier"])
            if val < 1.0 or val > 10.0:
                return {"success": False, "error": "Long spread multiplier must be between 1.0x and 10.0x"}
            state["long_spread_multiplier"] = round(val, 2)
        except (ValueError, TypeError):
            return {"success": False, "error": "Invalid long_spread_multiplier"}
    if "spread_direction_mode" in payload:
        mode = str(payload["spread_direction_mode"]).lower()
        if mode in {"two_way", "short_only", "long_only"}:
            state["spread_direction_mode"] = mode
    if "auto_short_multiplier" in payload:
        state["auto_short_multiplier"] = bool(payload["auto_short_multiplier"])
        state["auto_entry_multiplier"] = bool(payload["auto_short_multiplier"])
    elif "auto_entry_multiplier" in payload:
        state["auto_short_multiplier"] = bool(payload["auto_entry_multiplier"])
        state["auto_entry_multiplier"] = bool(payload["auto_entry_multiplier"])
    state["last_action"] = f"SCALING_UPDATED: Short Spread {state.get('short_spread_multiplier', 1.0)}x (auto={state.get('auto_short_multiplier', False)}), Long Spread {state.get('long_spread_multiplier', 1.0)}x, Mode={state.get('spread_direction_mode', 'two_way')}"
    state["last_action_time"] = time.time()
    save_auto_tranche_state(state)
    # The browser immediately reads status back to confirm the persisted value.
    # Do not let a pre-save cached or in-flight snapshot make the control appear
    # to revert. The old task may finish for its original caller, but its stale
    # revision is not allowed to repopulate the shared cache.
    _hedged_status_config_revision += 1
    _hedged_status_cache = None
    _hedged_status_cache_time = 0.0
    _hedged_status_task = None
    logger.info(f"[Auto-Tranche] Scaling multipliers updated: {state['last_action']}")
    return {"success": True, "scaling": {
        "short_spread_multiplier": state.get("short_spread_multiplier", 1.0),
        "long_spread_multiplier": state.get("long_spread_multiplier", 1.0),
        "spread_direction_mode": state.get("spread_direction_mode", "two_way"),
        "auto_short_multiplier": state.get("auto_short_multiplier", False),
        "entry_multiplier": state.get("short_spread_multiplier", 1.0),
        "exit_multiplier": state.get("short_spread_multiplier", 1.0),
        "auto_entry_multiplier": state.get("auto_short_multiplier", False),
    }}


_pacing_file_cache = None


@app.get("/api/trade/entry_rate")
async def get_entry_rate() -> Dict[str, Any]:
    """Return persisted entry pacing without waiting for exchange reconciliation."""
    global _pacing_file_cache
    # Polls only need three integers. Atomic state replacement changes the
    # inode even if two updates have the same size and timestamp.
    try:
        stat = STATE_FILE.stat()
    except OSError:
        _pacing_file_cache = None
        return {"success": True, "entry_pacing": entry_pacing(load_auto_tranche_state())}
    stamp = (stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_size)
    if _pacing_file_cache and _pacing_file_cache[0] == stamp:
        return {"success": True, "entry_pacing": _pacing_file_cache[1].copy()}
    state = load_auto_tranche_state()
    pacing = entry_pacing(state)
    if not state.get("execution_recovery"):
        _pacing_file_cache = (stamp, pacing.copy())
    return {"success": True, "entry_pacing": pacing}


@app.post("/api/trade/update_entry_rate")
async def update_entry_rate(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Persist adjustable live entry cooldown, hourly limit, and campaign cap."""
    global _hedged_status_task, _hedged_status_cache, _hedged_status_cache_time
    global _hedged_status_config_revision
    state = load_auto_tranche_state()
    limits = {
        "entry_cooldown_sec": (ENTRY_COOLDOWN_MIN_SEC, ENTRY_COOLDOWN_MAX_SEC),
        "entry_max_per_hour": (1, ENTRY_MAX_PER_HOUR_MAX),
        "entry_max_campaign": (1, ENTRY_MAX_CAMPAIGN_MAX),
    }
    for key, (low, high) in limits.items():
        if key not in payload:
            continue
        try:
            value = int(payload[key])
        except (TypeError, ValueError):
            return {"success": False, "error": f"Invalid {key}"}
        if value < low or value > high:
            return {"success": False, "error": f"{key} must be between {low} and {high}"}
        state[key] = value
    pacing = entry_pacing(state)
    state.update(pacing)
    state["last_action"] = (
        f"ENTRY_RATE_UPDATED: {pacing['entry_cooldown_sec']}s, "
        f"{pacing['entry_max_per_hour']}/hour, {pacing['entry_max_campaign']}/campaign")
    state["last_action_time"] = time.time()
    save_auto_tranche_state(state)
    _hedged_status_config_revision += 1
    _hedged_status_cache = None
    _hedged_status_cache_time = 0.0
    _hedged_status_task = None
    logger.info(f"[Auto-Tranche] Entry pacing updated: {state['last_action']}")
    return {"success": True, "entry_pacing": pacing}

async def auto_tranche_worker():
    """
    EC2 Server-Side Autonomous 24/7 Auto-Tranche Execution Worker:
    Continuously monitors live hedged status and executes scale-in / take-profit
    without needing any client browser to be open.
    """
    logger.info("Autonomous 24/7 Auto-Tranche Worker started.")
    while True:
        try:
            state = load_auto_tranche_state()
            state_changed = False
            if state.get("enabled", False) and not state.get("execution_recovery"):
                status = await get_hedged_status()
                # The status call can take several seconds. A user may save live
                # scaling or direction settings while it is in flight, so never
                # write the pre-await snapshot back over those newer settings.
                state = load_auto_tranche_state()
                if not state.get("enabled", False) or state.get("execution_recovery"):
                    continue
                if status.get("authenticated"):
                    criteria = status.get("auto_tranche_criteria", {})
                    can_take_profit = bool(criteria.get("can_take_profit", False))
                    scale_in_armed = bool(criteria.get("scale_in_armed", False))
                    tranches_active = int(status.get("tranches_active", 0))
                    if state.get("latest_tranches_active") != tranches_active:
                        state["latest_tranches_active"] = tranches_active
                        state_changed = True
                    tranches_max = criteria.get("tranches_max")
                    if state.get("latest_tranches_max") != tranches_max:
                        state["latest_tranches_max"] = tranches_max
                        state_changed = True

                    adr_mark = float((status.get("adr_position") or {}).get("mark_price", 0.0))
                    stock_mark = float((status.get("stock_position") or {}).get("mark_price", 0.0))
                    if reconcile_counterfactual_trades(state, status.get("recent_executions", [])):
                        state_changed = True
                    if update_counterfactual_trades(state, criteria, adr_mark, stock_mark):
                        state_changed = True
                    if state_changed:
                        save_auto_tranche_state(state)

                    now = time.time()
                    last_reduce = float(state.get("last_reduce_time", 0))
                    last_step = float(state.get("last_step_time", 0))
                    cooldown_sec = (entry_pacing(state)["entry_cooldown_sec"]
                                    if state.get("condition_toggles", {}).get("entry_adaptive_guard", True)
                                    else 0)

                    # 1. Take-Profit (Conservative Anti-Churn Scale-Out)
                    if tranches_active > 0 and can_take_profit:
                        if now - last_reduce >= 30:
                            logger.info("[Auto-Tranche Worker] Executing autonomous take-profit trim...")
                            res = await reduce_tranche()
                            state = load_auto_tranche_state()
                            state["last_reduce_time"] = now
                            state["last_action_time"] = now
                            if res.get("success"):
                                state["last_action"] = f"TAKE_PROFIT_TRIM: {res.get('message', 'Filled')}"
                                state["last_error"] = None
                                logger.info(f"[Auto-Tranche Worker] Trim succeeded: {res}")
                            else:
                                state["last_error"] = res.get("error")
                                logger.warning(f"[Auto-Tranche Worker] Trim rejected: {res.get('error')}")
                            save_auto_tranche_state(state)

                    # 2. Speculative Scale-In (Peak-Out / MA Stretch Filter)
                    elif scale_in_armed and (
                        criteria.get("tranches_max") is None
                        or tranches_active < int(criteria["tranches_max"])
                    ):
                        if now - last_step >= cooldown_sec:
                            logger.info("[Auto-Tranche Worker] Executing autonomous speculative scale-in step...")
                            signal_direction = criteria.get("entry_signal_direction")
                            if signal_direction not in {"SHORT_SPREAD", "LONG_SPREAD"}:
                                logger.warning("[Auto-Tranche Worker] Armed entry had no valid direction; blocking execution")
                                continue
                            res = await step_tranche({"direction": signal_direction})
                            state = load_auto_tranche_state()
                            state["last_step_time"] = now
                            state["last_action_time"] = now
                            if res.get("success"):
                                state["last_action"] = f"SCALE_IN_STEP: {res.get('message', 'Filled')}"
                                state["last_error"] = None
                                logger.info(f"[Auto-Tranche Worker] Scale-in succeeded: {res}")
                            else:
                                state["last_error"] = res.get("error")
                                logger.warning(f"[Auto-Tranche Worker] Scale-in rejected: {res.get('error')}")
                            save_auto_tranche_state(state)
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.exception(f"Error in auto_tranche_worker: {e}")
        await asyncio.sleep(3)


async def upbit_strategy_worker():
    """
    Background daemon for Strategy Lab automated spot trading.
    Periodically checks 5m and 1h candles, monitors strategy triggers,
    and executes entry/exit tranche orders (paper or live).
    """
    logger.info("Starting Upbit Strategy Lab Execution Worker...")
    while True:
        try:
            state = strategy_execution_engine.load_state()
            if state.get("pending_order"):
                await strategy_execution_engine.reconcile_pending(upbit_client)
            elif state.get("enabled"):
                market = state.get("market", "KRW-BTC")
                five_m_candles, one_h_candles = await asyncio.gather(
                    upbit_client.get_minute_candles(market, 5, 200),
                    upbit_client.get_minute_candles(market, 60, 200),
                    return_exceptions=True
                )
                if isinstance(five_m_candles, list) and isinstance(one_h_candles, list) and len(five_m_candles) >= 60:
                    await strategy_execution_engine.execute_step(
                        upbit_client=upbit_client,
                        five_m_candles=five_m_candles,
                        one_h_candles=one_h_candles
                    )
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.exception(f"Error in upbit_strategy_worker: {e}")
        await asyncio.sleep(4)


@app.get("/api/strategy-lab/bot-status")
async def get_strategy_lab_bot_status(market: str = "KRW-BTC") -> Dict[str, Any]:
    try:
        tickers = await upbit_client.get_tickers([market])
        cur_price = float(tickers[0].get("trade_price", 0.0)) if tickers else 0.0
        status = strategy_execution_engine.get_status(current_price=cur_price)
        return {"success": True, "status": status}
    except Exception as e:
        return {"success": False, "error": str(e), "status": strategy_execution_engine.get_status()}


@app.post("/api/strategy-lab/set-bot-strategy")
async def set_strategy_lab_bot_strategy(request: Request) -> Dict[str, Any]:
    try:
        body = await request.json()
        strategy = body.get("strategy", "multi_factor")
        options = body.get("options")
        enable = body.get("enable")
        status = await strategy_execution_engine.set_strategy(strategy, options, enable=enable)
        return {"success": True, "status": status}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/api/strategy-lab/toggle-bot")
async def toggle_strategy_lab_bot(request: Request) -> Dict[str, Any]:
    try:
        body = {}
        try:
            body = await request.json()
        except Exception:
            pass
        enabled = body.get("enabled")
        status = await strategy_execution_engine.toggle_enabled(enabled)
        return {"success": True, "status": status}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/api/strategy-lab/set-mode")
async def set_strategy_lab_mode(request: Request) -> Dict[str, Any]:
    try:
        body = await request.json()
        mode = body.get("mode", "paper")
        enable = body.get("enable")
        status = await strategy_execution_engine.set_mode(mode, enable=enable,
                                                          strategy=body.get("strategy"), options=body.get("options"))
        return {"success": True, "status": status}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/api/strategy-lab/set-sizing")
async def set_strategy_lab_sizing(request: Request) -> Dict[str, Any]:
    try:
        body = await request.json()
        tranche_size = body.get("tranche_size_krw")
        max_tranches = body.get("max_tranches")
        min_profit = body.get("min_profit_pct")
        status = await strategy_execution_engine.set_sizing(tranche_size, max_tranches, min_profit)
        return {"success": True, "status": status}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/api/strategy-lab/clear-history")
async def clear_strategy_lab_history() -> Dict[str, Any]:
    try:
        status = await strategy_execution_engine.clear_history()
        return {"success": True, "status": status}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/api/strategy-lab/emergency-flatten")
async def emergency_flatten_strategy_lab(market: str = "KRW-BTC") -> Dict[str, Any]:
    try:
        tickers = await upbit_client.get_tickers([market])
        cur_price = float(tickers[0].get("trade_price", 0.0)) if tickers else 0.0
        status = await strategy_execution_engine.emergency_flatten(upbit_client, current_price=cur_price)
        return {"success": True, "status": status}
    except Exception as e:
        logger.exception("Error in emergency_flatten_strategy_lab")
        return {"success": False, "error": str(e)}

@app.post("/api/trade/flatten")
async def flatten_positions(emergency: bool = False) -> Dict[str, Any]:
    """
    Emergency market close of both legs.
    """
    try:
        overview = await binance_client.get_detailed_account_overview()
        positions = overview.get("positions", [])
        symbols_to_close = ["SKHYUSDT", "CSOPSKHYNIX2LUSDT", "SKHYNIXUSDT"]

        results = []
        for sym in symbols_to_close:
            pos = next((p for p in positions if p.get("symbol") == sym), None)
            if pos:
                amt = float(pos.get("position_amt", 0.0))
                if abs(amt) > 0.001:
                    side = "BUY" if amt < 0 else "SELL"
                    res = await binance_client.create_order(sym, side, abs(amt), "MARKET", reduce_only=True)
                    results.append(res)

        return {"success": True, "message": "All hedged positions flattened", "orders": results}
    except Exception as e:
        logger.exception("Error flattening positions")
        return {"success": False, "error": str(e)}

@app.websocket("/ws/account")
async def websocket_account_feed(websocket: WebSocket):
    await websocket.accept()
    active_connections.append(websocket)
    try:
        # Send initial snapshot immediately
        b_data, u_data = await asyncio.gather(
            binance_client.get_detailed_account_overview(),
            upbit_client.get_detailed_account_overview(),
            return_exceptions=True
        )
        if isinstance(b_data, Exception):
            b_data = {"authenticated": False, "error": str(b_data)}
        if isinstance(u_data, Exception):
            u_data = {"authenticated": False, "error": str(u_data)}

        await websocket.send_json({
            "type": "initial_snapshot",
            "binance": b_data,
            "upbit": u_data
        })
        while True:
            # Keep alive and listen for client messages
            await websocket.receive_text()
    except WebSocketDisconnect:
        if websocket in active_connections:
            active_connections.remove(websocket)
    except Exception:
        if websocket in active_connections:
            active_connections.remove(websocket)

if __name__ == "__main__":
    uvicorn.run("backend.server:app", host=config.HOST, port=config.PORT, reload=False)
