"""Empirical insight extractor & adaptive strategy classifier for 1A Upbit Open-Wallet Arb.

Continuously analyzes recorded open-wallet spikes (`upbit_arb_spikes.jsonl`) to extract:
1. Transfer-time survivability by Binance Futures basis regime & 8h funding regime.
2. KST hour-of-day clustering (e.g., 09:00 KST Upbit daily candle/ranking reset).
3. Per-symbol empirical playbooks (`TRANSFER_SQUEEZE` vs `INVENTORY_BURST`).
4. Data-driven optimal squeeze thresholds (`max_fut_basis_pct`, `max_funding_8h_pct`)
   maximizing rejection of short `<45s` micro-bursts while retaining `>=90%` of
   transfer-survivable (`>=120s`) spikes.
5. Periodic insight journal persistence (`upbit_arb_insights_log.jsonl`) so regime
   drift across 2-hour / multi-day windows is auditable.

Strictly read-only / analytical; contains no order-execution path.
"""

from __future__ import annotations

import json
import logging
import math
import os
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger("skhynix-daemon")

KST = timezone(timedelta(hours=9))
DEFAULT_INSIGHTS_LOG_PATH = Path(__file__).with_name("upbit_arb_insights_log.jsonl")
MAX_INSIGHT_SNAPSHOTS = 200
TRANSFER_SURVIVAL_TARGET_SEC = 120
FAST_BURST_MAX_SEC = 45
DEFAULT_MAX_FUT_BASIS_PCT = -1.0
DEFAULT_MAX_FUNDING_8H_PCT = -0.05


def _finite(val: Any) -> Optional[float]:
    try:
        n = float(val)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def _kst_hour(ev: Mapping[str, Any]) -> Optional[int]:
    started_kst = str(ev.get("started_at_kst") or "")
    if len(started_kst) >= 13 and started_kst[11:13].isdigit():
        hr = int(started_kst[11:13])
        if 0 <= hr <= 23:
            return hr
    ts_ms = _finite(ev.get("started_at_ms"))
    if ts_ms is not None and ts_ms > 0:
        return datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).astimezone(KST).hour
    return None


def _format_kst_iso(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).astimezone(KST).strftime("%Y-%m-%d %H:%M:%S KST")


def _summarize_bucket(
    key: str,
    label: str,
    rows: Sequence[Mapping[str, Any]],
    transfer_target_sec: int,
) -> Dict[str, Any]:
    n = len(rows)
    if n == 0:
        return {
            "key": key,
            "label": label,
            "count": 0,
            "avg_duration_sec": 0.0,
            "max_duration_sec": 0,
            "survivable_count": 0,
            "survival_pct": 0.0,
            "fast_burst_count": 0,
            "avg_peak_net_pct": 0.0,
            "max_peak_net_pct": 0.0,
        }
    durs = [int(round(float(r.get("duration_sec") or 0))) for r in rows]
    peaks = [float(r.get("peak_net_pct") or 0.0) for r in rows]
    surv = sum(1 for d in durs if d >= transfer_target_sec)
    fast = sum(1 for d in durs if d < FAST_BURST_MAX_SEC)
    return {
        "key": key,
        "label": label,
        "count": n,
        "avg_duration_sec": round(sum(durs) / n, 1),
        "max_duration_sec": max(durs),
        "survivable_count": surv,
        "survival_pct": round(surv / n * 100.0, 1),
        "fast_burst_count": fast,
        "avg_peak_net_pct": round(sum(peaks) / n, 2),
        "max_peak_net_pct": round(max(peaks), 2),
    }


def _derive_optimal_thresholds(
    spikes: Sequence[Mapping[str, Any]],
    transfer_target_sec: int = TRANSFER_SURVIVAL_TARGET_SEC,
) -> Dict[str, Any]:
    """Derive tightest basis & funding cutoffs retaining >=90% of transfer-survivable spikes."""
    survivable = [r for r in spikes if int(r.get("duration_sec") or 0) >= transfer_target_sec]
    fast_bursts = [r for r in spikes if int(r.get("duration_sec") or 0) < FAST_BURST_MAX_SEC]

    # Candidate cutoffs ordered from strictest (most selective) to loosest
    basis_candidates = [-2.0, -1.5, -1.0, -0.5, -0.3]
    fr_candidates = [-0.15, -0.10, -0.05, -0.02, 0.0]

    best_basis = DEFAULT_MAX_FUT_BASIS_PCT
    basis_surv = [r for r in survivable if _finite(r.get("bn_fut_basis_pct")) is not None]
    if basis_surv:
        for cand in basis_candidates:
            retained = sum(1 for r in basis_surv if float(r["bn_fut_basis_pct"]) <= cand)
            if retained / len(basis_surv) >= 0.90:
                best_basis = cand
                break

    best_fr = DEFAULT_MAX_FUNDING_8H_PCT
    fr_surv = [r for r in survivable if _finite(r.get("bn_funding_8h_pct")) is not None]
    if fr_surv:
        for cand in fr_candidates:
            retained = sum(1 for r in fr_surv if float(r["bn_funding_8h_pct"]) <= cand)
            if retained / len(fr_surv) >= 0.90:
                best_fr = cand
                break

    def _matches_squeeze(ev: Mapping[str, Any]) -> bool:
        b = _finite(ev.get("bn_fut_basis_pct"))
        f = _finite(ev.get("bn_funding_8h_pct"))
        return (b is not None and b <= best_basis) or (f is not None and f <= best_fr)

    surv_retained = sum(1 for r in survivable if _matches_squeeze(r))
    surv_retention_pct = round(surv_retained / len(survivable) * 100.0, 1) if survivable else 0.0

    # Clean bursts rejected (neither backwardated nor deeply negative funding)
    bursts_rejected = sum(1 for r in fast_bursts if not _matches_squeeze(r))
    burst_rejection_pct = round(bursts_rejected / len(fast_bursts) * 100.0, 1) if fast_bursts else 0.0

    clean_all = [r for r in spikes if not _matches_squeeze(r)]
    clean_surv = sum(1 for r in clean_all if int(r.get("duration_sec") or 0) >= transfer_target_sec)
    clean_survival_pct = round(clean_surv / len(clean_all) * 100.0, 1) if clean_all else 0.0
    clean_avg_dur = round(sum(int(r.get("duration_sec") or 0) for r in clean_all) / len(clean_all), 1) if clean_all else 0.0

    squeeze_all = [r for r in spikes if _matches_squeeze(r)]
    squeeze_surv = sum(1 for r in squeeze_all if int(r.get("duration_sec") or 0) >= transfer_target_sec)
    squeeze_survival_pct = round(squeeze_surv / len(squeeze_all) * 100.0, 1) if squeeze_all else 0.0
    squeeze_avg_dur = round(sum(int(r.get("duration_sec") or 0) for r in squeeze_all) / len(squeeze_all), 1) if squeeze_all else 0.0

    return {
        "recommended_playbook_filter": "TRANSFER_SQUEEZE",
        "max_fut_basis_pct": best_basis,
        "max_funding_8h_pct": best_fr,
        "survivable_retained_count": surv_retained,
        "survivable_total_count": len(survivable),
        "survivable_retention_pct": surv_retention_pct,
        "fast_bursts_rejected_count": bursts_rejected,
        "fast_bursts_total_count": len(fast_bursts),
        "fast_burst_rejection_pct": burst_rejection_pct,
        "squeeze_regime_count": len(squeeze_all),
        "squeeze_regime_survival_pct": squeeze_survival_pct,
        "squeeze_regime_avg_dur_sec": squeeze_avg_dur,
        "clean_regime_count": len(clean_all),
        "clean_regime_survival_pct": clean_survival_pct,
        "clean_regime_avg_dur_sec": clean_avg_dur,
    }


def extract_spike_insights(
    spikes: Sequence[Mapping[str, Any]],
    *,
    transfer_target_sec: int = TRANSFER_SURVIVAL_TARGET_SEC,
    now_ms: Optional[int] = None,
) -> Dict[str, Any]:
    """Compute structured empirical insights from accumulated verified open-wallet spikes."""
    ts_now = int(now_ms if now_ms is not None else datetime.now(timezone.utc).timestamp() * 1000)
    now_kst_dt = datetime.fromtimestamp(ts_now / 1000.0, tz=timezone.utc).astimezone(KST)
    current_kst_hour = now_kst_dt.hour

    clean_spikes = [dict(s) for s in spikes if isinstance(s, Mapping) and s.get("symbol")]
    total = len(clean_spikes)
    confidence = "HIGH" if total >= 100 else ("MODERATE" if total >= 20 else "LOW")

    durs = [int(round(float(s.get("duration_sec") or 0))) for s in clean_spikes]
    survivable_count = sum(1 for d in durs if d >= transfer_target_sec)
    fast_burst_count = sum(1 for d in durs if d < FAST_BURST_MAX_SEC)
    mid_count = total - survivable_count - fast_burst_count

    starts = [int(s["started_at_ms"]) for s in clean_spikes if _finite(s.get("started_at_ms"))]
    span_hours = round((max(starts) - min(starts)) / 3_600_000.0, 1) if len(starts) >= 2 else 0.0

    # 1. Basis regime breakdown
    with_basis = [s for s in clean_spikes if _finite(s.get("bn_fut_basis_pct")) is not None]
    basis_regimes = [
        _summarize_bucket(
            "DEEP_BACKWARDATION",
            "Backwardation (<= -1.0%)",
            [s for s in with_basis if float(s["bn_fut_basis_pct"]) <= -1.0],
            transfer_target_sec,
        ),
        _summarize_bucket(
            "MILD_BACKWARDATION",
            "Mild (-1.0% to -0.3%)",
            [s for s in with_basis if -1.0 < float(s["bn_fut_basis_pct"]) < -0.3],
            transfer_target_sec,
        ),
        _summarize_bucket(
            "CLEAN_OR_CONTANGO",
            "Clean / Contango (>= -0.3%)",
            [s for s in with_basis if float(s["bn_fut_basis_pct"]) >= -0.3],
            transfer_target_sec,
        ),
    ]

    # 2. Funding regime breakdown
    with_fr = [s for s in clean_spikes if _finite(s.get("bn_funding_8h_pct")) is not None]
    funding_regimes = [
        _summarize_bucket(
            "DEEP_NEG_FUNDING",
            "Neg Funding (<= -0.05%/8h)",
            [s for s in with_fr if float(s["bn_funding_8h_pct"]) <= -0.05],
            transfer_target_sec,
        ),
        _summarize_bucket(
            "MILD_NEG_FUNDING",
            "Mild Neg (-0.05% to 0%)",
            [s for s in with_fr if -0.05 < float(s["bn_funding_8h_pct"]) < 0.0],
            transfer_target_sec,
        ),
        _summarize_bucket(
            "NEUTRAL_OR_POS",
            "Neutral / Pos (>= 0%/8h)",
            [s for s in with_fr if float(s["bn_funding_8h_pct"]) >= 0.0],
            transfer_target_sec,
        ),
    ]

    # 3. KST hour-of-day clustering
    hr_total: Counter[int] = Counter()
    hr_surv: Counter[int] = Counter()
    for s in clean_spikes:
        hr = _kst_hour(s)
        if hr is None:
            continue
        hr_total[hr] += 1
        if int(round(float(s.get("duration_sec") or 0))) >= transfer_target_sec:
            hr_surv[hr] += 1

    kst_hours = [
        {
            "hour_kst": f"{hr:02d}:00",
            "hour_int": hr,
            "count": hr_total[hr],
            "survivable_count": hr_surv[hr],
            "share_pct": round(hr_total[hr] / total * 100.0, 1) if total else 0.0,
        }
        for hr in range(24)
        if hr_total[hr] > 0
    ]
    kst_hours_ranked = sorted(kst_hours, key=lambda x: (-x["count"], -x["survivable_count"], x["hour_int"]))
    peak_kst_hours = [x["hour_int"] for x in kst_hours_ranked[:3] if x["share_pct"] >= 8.0]

    # 4. Per-symbol empirical profiles
    by_sym: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for s in clean_spikes:
        by_sym[str(s["symbol"]).upper()].append(s)

    derived = _derive_optimal_thresholds(clean_spikes, transfer_target_sec)
    opt_basis = float(derived["max_fut_basis_pct"])
    opt_fr = float(derived["max_funding_8h_pct"])

    symbol_profiles: List[Dict[str, Any]] = []
    for sym, rows in by_sym.items():
        sdurs = [int(round(float(r.get("duration_sec") or 0))) for r in rows]
        speaks = [float(r.get("peak_net_pct") or 0.0) for r in rows]
        sbases = [float(r["bn_fut_basis_pct"]) for r in rows if _finite(r.get("bn_fut_basis_pct")) is not None]
        sfrs = [float(r["bn_funding_8h_pct"]) for r in rows if _finite(r.get("bn_funding_8h_pct")) is not None]
        srails = sorted({str(r.get("cheapest_network")) for r in rows if r.get("cheapest_network")})
        sfees = [float(r["withdraw_fee_usd"]) for r in rows if _finite(r.get("withdraw_fee_usd")) is not None]
        ssurv = sum(1 for d in sdurs if d >= transfer_target_sec)
        avg_basis = round(sum(sbases) / len(sbases), 2) if sbases else None
        avg_fr = round(sum(sfrs) / len(sfrs), 3) if sfrs else None

        is_squeeze_sym = (
            ssurv >= 1
            or (avg_basis is not None and avg_basis <= opt_basis)
            or (avg_fr is not None and avg_fr <= opt_fr)
        )
        symbol_profiles.append({
            "symbol": sym,
            "count": len(rows),
            "survivable_count": ssurv,
            "survival_pct": round(ssurv / len(rows) * 100.0, 1),
            "avg_duration_sec": round(sum(sdurs) / len(rows), 1),
            "max_duration_sec": max(sdurs),
            "peak_net_pct": round(max(speaks), 2),
            "avg_peak_net_pct": round(sum(speaks) / len(rows), 2),
            "avg_basis_pct": avg_basis,
            "avg_funding_8h_pct": avg_fr,
            "avg_withdraw_fee_usd": round(sum(sfees) / len(sfees), 2) if sfees else None,
            "rails": srails,
            "empirical_playbook": "TRANSFER_SQUEEZE" if is_squeeze_sym else "INVENTORY_BURST",
        })
    symbol_profiles.sort(key=lambda p: (-p["survivable_count"], -p["max_duration_sec"], -p["count"], p["symbol"]))

    # 5. Human-readable extracted insights
    insights: List[Dict[str, Any]] = []
    if total == 0:
        insights.append({
            "key": "WARMING_UP",
            "severity": "info",
            "title": "Collecting empirical spike baseline",
            "detail": "No closed >= +0.50% open-wallet spikes logged yet. Insights auto-populate as spikes complete.",
            "evidence": "n=0",
        })
    else:
        if derived["survivable_total_count"] > 0:
            insights.append({
                "key": "SQUEEZE_SURVIVAL_EDGE",
                "severity": "edge",
                "title": (
                    f"{derived['survivable_retention_pct']:.0f}% of transfer-survivable (>={transfer_target_sec}s) "
                    f"spikes match Backwardation <= {opt_basis:.1f}% or 8h FR <= {opt_fr:.2f}%"
                ),
                "detail": (
                    f"Squeeze regime averages {derived['squeeze_regime_avg_dur_sec']:.0f}s "
                    f"({derived['squeeze_regime_survival_pct']:.1f}% >={transfer_target_sec}s, n={derived['squeeze_regime_count']}), "
                    f"vs clean/mild basis averaging {derived['clean_regime_avg_dur_sec']:.0f}s "
                    f"({derived['clean_regime_survival_pct']:.1f}% >={transfer_target_sec}s, n={derived['clean_regime_count']})."
                ),
                "evidence": (
                    f"{derived['survivable_retained_count']}/{derived['survivable_total_count']} survivable retained · "
                    f"{derived['fast_bursts_rejected_count']}/{derived['fast_bursts_total_count']} short bursts filtered"
                ),
            })

        if derived["clean_regime_count"] >= 3 and derived["clean_regime_survival_pct"] < 5.0:
            burst_syms = [p["symbol"] for p in symbol_profiles if p["empirical_playbook"] == "INVENTORY_BURST"][:4]
            insights.append({
                "key": "DO_NOT_CHASE_CLEAN_BURSTS",
                "severity": "warning",
                "title": f"Do NOT transfer-chase clean-basis bursts ({derived['clean_regime_survival_pct']:.0f}% >={transfer_target_sec}s survival)",
                "detail": (
                    f"Clean/contango spikes ({', '.join(burst_syms) or 'various'}) lasted only ~{derived['clean_regime_avg_dur_sec']:.0f}s on average — "
                    "closing before on-chain deposits arrive. Only capture these with pre-positioned Upbit inventory."
                ),
                "evidence": f"n={derived['clean_regime_count']} clean-regime spikes",
            })

        if kst_hours_ranked:
            top_hr = kst_hours_ranked[0]
            if top_hr["share_pct"] >= 20.0:
                is_now = current_kst_hour in peak_kst_hours
                insights.append({
                    "key": "KST_PEAK_WINDOW",
                    "severity": "edge" if is_now else "info",
                    "title": f"Peak KST spike cluster: {top_hr['hour_kst']} KST ({top_hr['share_pct']:.0f}% of all spikes)",
                    "detail": (
                        f"{top_hr['count']}/{total} verified spikes occurred in the {top_hr['hour_kst']} KST hour "
                        f"({top_hr['survivable_count']} lasted >={transfer_target_sec}s). "
                        f"Active peak hours: {', '.join(f'{h:02d}:00' for h in peak_kst_hours) or top_hr['hour_kst']} KST."
                    ),
                    "evidence": f"Current KST hour: {current_kst_hour:02d}:00 ({'IN PEAK WINDOW' if is_now else 'off-peak'})",
                })

        squeeze_syms = [p for p in symbol_profiles if p["survivable_count"] >= 1][:4]
        if squeeze_syms:
            summary_txt = ", ".join(
                f"{p['symbol']} (max {p['max_duration_sec']}s, +{p['peak_net_pct']:.2f}%)"
                for p in squeeze_syms
            )
            insights.append({
                "key": "TOP_SQUEEZE_SYMBOLS",
                "severity": "info",
                "title": f"Proven transfer-survivable symbols ({len(squeeze_syms)})",
                "detail": summary_txt,
                "evidence": f"Tracked across {span_hours:.1f}h ({total} spikes)",
            })

    return {
        "generated_at_ms": ts_now,
        "generated_at_kst": _format_kst_iso(ts_now),
        "transfer_target_sec": transfer_target_sec,
        "total_spikes": total,
        "survivable_count": survivable_count,
        "overall_survival_pct": round(survivable_count / total * 100.0, 1) if total else 0.0,
        "fast_burst_count": fast_burst_count,
        "mid_duration_count": mid_count,
        "data_span_hours": span_hours,
        "sample_confidence": confidence,
        "current_kst_hour": current_kst_hour,
        "peak_kst_hours": peak_kst_hours,
        "is_peak_kst_hour_now": current_kst_hour in peak_kst_hours,
        "basis_regimes": basis_regimes,
        "funding_regimes": funding_regimes,
        "kst_hours": kst_hours_ranked[:8],
        "symbol_profiles": symbol_profiles[:20],
        "derived_strategy_rules": derived,
        "insights": insights,
    }


def classify_opportunity_empirically(
    row: Mapping[str, Any],
    insights: Mapping[str, Any],
    *,
    max_fut_basis_pct: float = DEFAULT_MAX_FUT_BASIS_PCT,
    max_funding_8h_pct: float = DEFAULT_MAX_FUNDING_8H_PCT,
) -> Dict[str, Any]:
    """Classify one live open-wallet opportunity using live empirical spike statistics."""
    basis = _finite(row.get("bn_fut_basis_pct"))
    fr = _finite(row.get("bn_funding_8h_pct"))
    sym = str(row.get("symbol") or "").upper()

    basis_pass = (basis <= max_fut_basis_pct) if basis is not None else None
    funding_pass = (fr <= max_funding_8h_pct) if fr is not None else None
    is_squeeze = bool(basis_pass) or bool(funding_pass)

    # Pull empirical survival rate from the matched regime (prefer basis when present, else funding)
    matched_bucket: Optional[Mapping[str, Any]] = None
    basis_map = {b["key"]: b for b in (insights.get("basis_regimes") or [])}
    fr_map = {b["key"]: b for b in (insights.get("funding_regimes") or [])}

    if basis is not None:
        if basis <= -1.0:
            matched_bucket = basis_map.get("DEEP_BACKWARDATION")
        elif basis < -0.3:
            matched_bucket = basis_map.get("MILD_BACKWARDATION")
        else:
            matched_bucket = basis_map.get("CLEAN_OR_CONTANGO")
    elif fr is not None:
        if fr <= -0.05:
            matched_bucket = fr_map.get("DEEP_NEG_FUNDING")
        elif fr < 0.0:
            matched_bucket = fr_map.get("MILD_NEG_FUNDING")
        else:
            matched_bucket = fr_map.get("NEUTRAL_OR_POS")

    # If funding is deep negative even when basis is mild/unavailable, credit funding regime if stronger
    if is_squeeze and fr is not None and fr <= max_funding_8h_pct:
        fr_bucket = fr_map.get("DEEP_NEG_FUNDING")
        if fr_bucket and int(fr_bucket.get("count") or 0) > 0:
            if matched_bucket is None or float(fr_bucket.get("survival_pct") or 0.0) > float(matched_bucket.get("survival_pct") or 0.0):
                matched_bucket = fr_bucket

    emp_n = int(matched_bucket.get("count") or 0) if matched_bucket else 0
    emp_surv_pct = float(matched_bucket.get("survival_pct") or 0.0) if matched_bucket else None
    emp_avg_dur = float(matched_bucket.get("avg_duration_sec") or 0.0) if matched_bucket else None

    sym_prof = next(
        (p for p in (insights.get("symbol_profiles") or []) if str(p.get("symbol")).upper() == sym),
        None,
    )

    if basis is None and fr is None:
        playbook = "UNCLASSIFIED"
        rationale = "No Binance Futures basis/funding telemetry; cannot score transfer survivability."
    elif is_squeeze:
        playbook = "TRANSFER_SQUEEZE"
        parts = []
        if basis_pass and basis is not None:
            parts.append(f"basis {basis:+.2f}% <= {max_fut_basis_pct:.1f}%")
        if funding_pass and fr is not None:
            parts.append(f"8h FR {fr:+.3f}% <= {max_funding_8h_pct:.2f}%")
        stat_str = (
            f"empirical {emp_surv_pct:.0f}% >=120s survival, avg {emp_avg_dur:.0f}s (n={emp_n})"
            if emp_n > 0 and emp_surv_pct is not None and emp_avg_dur is not None
            else "awaiting regime sample"
        )
        rationale = f"Squeeze regime ({' & '.join(parts)}) -> {stat_str}"
    else:
        playbook = "INVENTORY_BURST"
        stat_str = (
            f"empirical {emp_surv_pct:.0f}% >=120s survival, avg {emp_avg_dur:.0f}s (n={emp_n})"
            if emp_n > 0 and emp_surv_pct is not None and emp_avg_dur is not None
            else "clean basis regime"
        )
        rationale = f"Clean/mild basis -> {stat_str}; pre-positioned Upbit inventory only (avoid transfer chase)"

    return {
        "playbook": playbook,
        "squeeze_signal": is_squeeze,
        "basis_pass": basis_pass,
        "funding_pass": funding_pass,
        "empirical_survival_120s_pct": emp_surv_pct,
        "empirical_avg_dur_sec": emp_avg_dur,
        "empirical_sample_n": emp_n,
        "symbol_history": (
            {
                "count": sym_prof["count"],
                "survivable_count": sym_prof["survivable_count"],
                "max_duration_sec": sym_prof["max_duration_sec"],
                "peak_net_pct": sym_prof["peak_net_pct"],
            }
            if sym_prof
            else None
        ),
        "rationale": rationale,
    }


class InsightJournal:
    """Bounded periodic journal of extracted empirical insights (`upbit_arb_insights_log.jsonl`)."""

    def __init__(
        self,
        storage_path: Optional[Path] = DEFAULT_INSIGHTS_LOG_PATH,
        min_interval_seconds: float = 7200.0,
        min_new_spikes: int = 5,
    ) -> None:
        self.storage_path = storage_path
        self.min_interval_seconds = float(min_interval_seconds)
        self.min_new_spikes = int(min_new_spikes)
        self.entries: List[Dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        if not self.storage_path or not self.storage_path.exists():
            return
        rows: List[Dict[str, Any]] = []
        try:
            with self.storage_path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        parsed = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(parsed, dict) and parsed.get("generated_at_ms"):
                        rows.append(parsed)
        except OSError as exc:
            logger.warning("Failed to load Upbit arb insights journal %s: %s", self.storage_path, exc)
            return
        self.entries = rows[-MAX_INSIGHT_SNAPSHOTS:]

    def maybe_record(self, insights: Mapping[str, Any], *, force: bool = False) -> Optional[Dict[str, Any]]:
        """Persist a compact snapshot if >=min_interval_seconds or >=min_new_spikes elapsed."""
        total = int(insights.get("total_spikes") or 0)
        ts_ms = int(insights.get("generated_at_ms") or 0)
        if total == 0 and not force:
            return None

        prev = self.entries[-1] if self.entries else None
        if not force and prev is not None:
            dt_sec = (ts_ms - int(prev.get("generated_at_ms") or 0)) / 1000.0
            new_spikes = total - int(prev.get("total_spikes") or 0)
            if dt_sec < self.min_interval_seconds and new_spikes < self.min_new_spikes:
                return None

        derived = insights.get("derived_strategy_rules") or {}
        profiles = insights.get("symbol_profiles") or []
        entry = {
            "generated_at_ms": ts_ms,
            "generated_at_kst": insights.get("generated_at_kst"),
            "total_spikes": total,
            "delta_spikes": (total - int(prev.get("total_spikes") or 0)) if prev else total,
            "survivable_count": int(insights.get("survivable_count") or 0),
            "overall_survival_pct": float(insights.get("overall_survival_pct") or 0.0),
            "derived_max_fut_basis_pct": derived.get("max_fut_basis_pct"),
            "derived_max_funding_8h_pct": derived.get("max_funding_8h_pct"),
            "squeeze_survival_pct": derived.get("squeeze_regime_survival_pct"),
            "clean_survival_pct": derived.get("clean_regime_survival_pct"),
            "peak_kst_hours": list(insights.get("peak_kst_hours") or []),
            "top_squeeze_symbols": [p["symbol"] for p in profiles if p.get("empirical_playbook") == "TRANSFER_SQUEEZE"][:5],
            "top_burst_symbols": [p["symbol"] for p in profiles if p.get("empirical_playbook") == "INVENTORY_BURST"][:5],
        }
        self.entries.append(entry)
        if len(self.entries) > MAX_INSIGHT_SNAPSHOTS:
            self.entries = self.entries[-MAX_INSIGHT_SNAPSHOTS:]
        self._persist(entry)
        return entry

    def _persist(self, entry: Dict[str, Any]) -> None:
        if not self.storage_path:
            return
        try:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            with self.storage_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
            lines = self.storage_path.read_text(encoding="utf-8").splitlines()
            if len(lines) > MAX_INSIGHT_SNAPSHOTS * 2:
                trimmed = lines[-MAX_INSIGHT_SNAPSHOTS:]
                tmp = self.storage_path.with_suffix(".jsonl.tmp")
                tmp.write_text("\n".join(trimmed) + "\n", encoding="utf-8")
                os.replace(tmp, self.storage_path)
        except OSError as exc:
            logger.warning("Failed to persist Upbit arb insight snapshot: %s", exc)

    def recent(self, limit: int = 12) -> List[Dict[str, Any]]:
        return list(reversed(self.entries[-max(1, int(limit)):]))
