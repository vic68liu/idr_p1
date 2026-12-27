from __future__ import annotations

from typing import Any

from ..findings import Finding
from .base import fmt_number, make_finding

DIRECTIONAL_AGENTS = ("macro", "liquidity", "bond", "equity", "technical")


def _is_gold(record: dict[str, Any]) -> bool:
    asset_class = str(record.get("asset_class") or "").lower()
    if asset_class in {"gold", "precious_metals", "precious_metals_gold"}:
        return True
    haystack = " ".join(
        str(record.get(key) or "").lower() for key in ("asset", "symbol", "name")
    )
    return any(token in haystack for token in ("gold", "gld", "xau"))


def analyze_reconciliation(
    specialists: dict[str, dict[str, Any]],
    asset_records: list[dict[str, Any]],
    market_conditions: dict[str, str | None],
    regime: dict[str, Any],
    config: dict[str, Any],
) -> dict[str, Any]:
    findings: list[Finding] = []
    disagreements: list[dict[str, Any]] = []
    conflict_cfg = (config.get("rules") or {}).get("conflicts") or {}
    threshold = float(conflict_cfg.get("direction_threshold", 30))
    liquidity_equity_threshold = float(
        conflict_cfg.get("liquidity_equity_opposition_score", threshold)
    )
    gold_threshold = float(conflict_cfg.get("gold_attractiveness_threshold", 30))
    penalty_per_conflict = float(conflict_cfg.get("confidence_penalty_per_conflict", 0.05))

    pairs_seen: set[tuple[str, str]] = set()
    tension_count = 0

    directional = [agent for agent in DIRECTIONAL_AGENTS if agent in specialists]
    for index, agent_a in enumerate(directional):
        for agent_b in directional[index + 1 :]:
            info_a = specialists[agent_a]
            info_b = specialists[agent_b]
            score_a = float(info_a["score"])
            score_b = float(info_b["score"])
            opposite = (score_a >= threshold and score_b <= -threshold) or (
                score_a <= -threshold and score_b >= threshold
            )
            if not opposite:
                continue
            pair = (agent_a, agent_b)
            pairs_seen.add(pair)
            horizon_a = info_a["horizon"]
            horizon_b = info_b["horizon"]
            horizon_mismatch = horizon_a != horizon_b
            horizon_note = (
                f" Horizons differ ({agent_a}: {horizon_a}; {agent_b}: {horizon_b}), "
                "which may explain part of the divergence."
                if horizon_mismatch
                else f" Both agents report horizon {horizon_a}."
            )
            explanation = (
                f"{agent_a} ({info_a['direction']}, score {fmt_number(score_a)}, horizon {horizon_a}) "
                f"and {agent_b} ({info_b['direction']}, score {fmt_number(score_b)}, horizon {horizon_b}) "
                f"point in opposite directions."
                + horizon_note
            )
            disagreements.append(
                {
                    "agents": [agent_a, agent_b],
                    "scores": {agent_a: score_a, agent_b: score_b},
                    "directions": {
                        agent_a: info_a["direction"],
                        agent_b: info_b["direction"],
                    },
                    "horizons": {agent_a: horizon_a, agent_b: horizon_b},
                    "horizon_mismatch": horizon_mismatch,
                    "explanation": explanation,
                }
            )
            evidence = (
                f"{agent_a} score={fmt_number(score_a)} horizon={horizon_a}; "
                f"{agent_b} score={fmt_number(score_b)} horizon={horizon_b}."
                + horizon_note
            )
            if pair == ("macro", "technical"):
                findings.append(
                    make_finding(
                        "SIGNAL_CONFLICT",
                        "MAJOR",
                        "MACRO_TECHNICAL_CONFLICT",
                        "Macro and technical signals conflict.",
                        evidence,
                        "Decision confidence is reduced and the investment horizon may be ambiguous.",
                        "Investigate the macro-technical conflict, state the horizon, and reduce confidence until resolved.",
                        rule_id="DR004",
                        requires_human_approval=True,
                    )
                )
            elif pair == ("liquidity", "equity"):
                findings.append(
                    make_finding(
                        "SIGNAL_CONFLICT",
                        "MAJOR",
                        "LIQUIDITY_EQUITY_CONTRADICTION",
                        "Liquidity conditions contradict the equity signal.",
                        evidence,
                        "Equity attractiveness may be fragile if liquidity is genuinely contracting.",
                        "Investigate the liquidity-equity contradiction before increasing equity exposure.",
                        rule_id="DR004",
                        requires_human_approval=True,
                    )
                )
            else:
                findings.append(
                    make_finding(
                        "SIGNAL_CONFLICT",
                        "MAJOR",
                        "SPECIALIST_DISAGREEMENT",
                        f"Specialist '{agent_a}' and '{agent_b}' disagree.",
                        evidence,
                        "Conflicting specialist conclusions reduce decision reliability.",
                        "Report the disagreement explicitly; do not average conflicting conclusions without reconciliation.",
                        rule_id="DR011",
                        requires_human_approval=True,
                    )
                )

    liquidity = specialists.get("liquidity")
    equity = specialists.get("equity")
    equity_bullish = equity is not None and float(equity["score"]) >= liquidity_equity_threshold
    liquidity_contracting = market_conditions.get("liquidity_direction") == "contracting"
    liquidity_bearish = (
        liquidity is not None
        and float(liquidity["score"]) <= -liquidity_equity_threshold
    )
    if (
        ("liquidity", "equity") not in pairs_seen
        and equity_bullish
        and (liquidity_contracting or liquidity_bearish)
    ):
        tension_count += 1
        score_text = (
            f"liquidity score={fmt_number(liquidity['score'])}; " if liquidity else ""
        )
        condition_text = (
            "Market conditions report liquidity_direction='contracting'; "
            if liquidity_contracting
            else ""
        )
        findings.append(
            make_finding(
                "SIGNAL_CONFLICT",
                "MAJOR",
                "LIQUIDITY_EQUITY_CONTRADICTION",
                "Liquidity conditions contradict the equity signal.",
                f"{condition_text}{score_text}equity score={fmt_number(equity['score'])}.",
                "Equity attractiveness may be fragile if liquidity is genuinely contracting.",
                "Investigate the liquidity-equity contradiction before increasing equity exposure.",
                rule_id="DR004",
                requires_human_approval=True,
            )
        )

    real_yields = market_conditions.get("real_yields_direction")
    if real_yields == "rising":
        for record in asset_records:
            if not _is_gold(record):
                continue
            if record["classification"] in ("STRONGLY_ATTRACTIVE", "ATTRACTIVE") and (
                record["attractiveness_score"] >= gold_threshold
            ):
                tension_count += 1
                findings.append(
                    make_finding(
                        "SIGNAL_CONFLICT",
                        "MAJOR",
                        "GOLD_REAL_YIELD_TENSION",
                        "Gold is attractive while real yields are rising.",
                        f"Gold asset '{record['asset']}' attractiveness={fmt_number(record['attractiveness_score'])} "
                        f"({record['classification']}); real_yields_direction='rising'.",
                        "Rising real yields are a headwind for gold; the gold thesis may be fragile.",
                        "Examine the gold thesis, verify the real-yield assumption, and document the evidence.",
                        rule_id="DR004",
                        requires_human_approval=True,
                    )
                )

    confidences = [float(info["confidence"]) for info in specialists.values()]
    consensus = sum(confidences) / len(confidences) if confidences else 0.0
    conflict_count = len(disagreements) + tension_count
    penalty = min(0.5, penalty_per_conflict * conflict_count)
    decision_confidence = round(max(0.0, consensus - penalty), 4)

    confidence_info = {
        "specialist_consensus": round(consensus, 4),
        "disagreement_count": len(disagreements),
        "conflict_count": conflict_count,
        "confidence_penalty": round(penalty, 4),
        "decision_confidence": decision_confidence,
        "regime_confidence": round(float(regime.get("confidence", 0.0)), 4),
    }

    return {
        "findings": findings,
        "disagreements": disagreements,
        "confidence": confidence_info,
        "investigation_required": conflict_count > 0,
    }
