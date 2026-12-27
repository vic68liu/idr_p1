from __future__ import annotations

from datetime import datetime
from typing import Any

from . import AGENT_VERSION, ENGINE_PHASE, __version__
from .errors import InputError
from .findings import Finding, assign_finding_ids
from .scoring import COMPONENT_KEYS, normalized_weights
from .timeutil import format_timestamp, parse_datetime
from .validators import consistency, inputs, risk
from .validators.base import fmt_number, make_finding


def resolve_decision_timestamp(
    data: dict[str, Any],
    override: str | None = None,
) -> datetime:
    context = data.get("decision_context")
    if not isinstance(context, dict):
        context = {}

    candidates: list[Any] = []
    for value in (
        context.get("decision_timestamp"),
        data.get("decision_timestamp"),
        data.get("timestamp"),
        data.get("analysis_timestamp"),
        override,
    ):
        if value not in (None, ""):
            candidates.append(value)

    for candidate in candidates:
        try:
            return parse_datetime(candidate)
        except (TypeError, ValueError):
            continue
    raise InputError("No parseable decision timestamp or analysis timestamp available")


def resolve_decision_id(data: dict[str, Any], decision_ts: datetime) -> str:
    context = data.get("decision_context")
    if not isinstance(context, dict):
        context = {}
    explicit = context.get("decision_id")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    sequence = context.get("sequence", 1)
    if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
        sequence = 1
    return f"DEC-{decision_ts.strftime('%Y%m%d')}-{sequence:03d}"


def _resolve_verification(
    data: dict[str, Any],
    config: dict[str, Any],
    findings: list[Finding],
) -> tuple[dict[str, Any], bool, bool]:
    raw = data.get("verification")
    tava_status = "PENDING"
    verification_id: str | None = None
    if isinstance(raw, dict):
        status_raw = raw.get("tava_status", raw.get("status"))
        if isinstance(status_raw, str) and status_raw.strip():
            tava_status = status_raw.strip().upper()
        identifier = raw.get("verification_id")
        if isinstance(identifier, str) and identifier.strip():
            verification_id = identifier.strip()

    accepted = {
        str(item).upper()
        for item in (
            ((config.get("rules") or {}).get("verification") or {}).get(
                "accepted_statuses"
            )
            or ["PASS", "CONDITIONAL", "FAIL", "PENDING"]
        )
    }
    if tava_status not in accepted:
        findings.append(
            make_finding(
                "VERIFICATION",
                "MAJOR",
                "INVALID_VERIFICATION_STATUS",
                "TAVA verification status is not recognized.",
                f"Received tava_status='{tava_status}'; accepted values are {sorted(accepted)}.",
                "The verification status cannot be trusted for release gating.",
                "Provide a valid TAVA verification status or rerun TAVA verification.",
                rule_id="DR009",
                requires_human_approval=True,
            )
        )
        tava_status = "PENDING"

    rules_block = bool(
        ((config.get("rules") or {}).get("verification") or {}).get("block_on_fail", True)
    )
    portfolio_block = bool(
        ((config.get("portfolio") or {}).get("verification") or {}).get(
            "block_on_critical_failure", True
        )
    )
    block_on_fail = rules_block and portfolio_block

    tava_blocked = False
    tava_conditional = False
    if tava_status == "FAIL":
        tava_blocked = block_on_fail
        findings.append(
            make_finding(
                "VERIFICATION",
                "CRITICAL",
                "TAVA_VERIFICATION_FAILED",
                "TAVA verification returned FAIL.",
                f"verification.tava_status='FAIL'"
                + (f"; verification_id='{verification_id}'" if verification_id else ""),
                "The proposed decision cannot be released as a verified recommendation.",
                "Resolve the TAVA findings and obtain a new verification before release.",
                rule_id="DR009",
                requires_human_approval=True,
            )
        )
    elif tava_status == "CONDITIONAL":
        tava_conditional = True
        findings.append(
            make_finding(
                "VERIFICATION",
                "MAJOR",
                "TAVA_VERIFICATION_CONDITIONAL",
                "TAVA verification returned CONDITIONAL.",
                f"verification.tava_status='CONDITIONAL'"
                + (f"; verification_id='{verification_id}'" if verification_id else ""),
                "Outstanding verification issues require disclosure and human review.",
                "Disclose the unresolved verification issues and require human approval.",
                rule_id="DR009",
                requires_human_approval=True,
            )
        )

    return (
        {"tava_status": tava_status, "verification_id": verification_id},
        tava_blocked,
        tava_conditional,
    )


def _asset_opportunities(
    asset_records: list[dict[str, Any]],
    proposed_actions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    actions_by_asset = {
        action["asset"]: action["action"]
        for action in proposed_actions
        if action["asset"] not in ("CASH",)
    }
    opportunities: list[dict[str, Any]] = []
    for record in asset_records:
        classification = record["classification"]
        if classification in ("STRONGLY_ATTRACTIVE", "ATTRACTIVE"):
            action = actions_by_asset.get(record["asset"], "PROPOSED_INCREASE")
        elif classification == "NEUTRAL":
            action = "HOLD"
        elif actions_by_asset.get(record["asset"]) == "REVIEW_REDUCTION":
            action = "REVIEW_REDUCTION"
        else:
            action = "AVOID"
        opportunities.append(
            {
                "asset": record["asset"],
                "symbol": record["symbol"],
                "name": record["name"],
                "asset_class": record["asset_class"],
                "sector": record["sector"],
                "region": record["region"],
                "currency": record["currency"],
                "attractiveness_score": record["attractiveness_score"],
                "classification": classification,
                "proposed_action": action,
                "component_scores": {key: record["components"][key] for key in COMPONENT_KEYS},
                "component_contributions": {
                    key: record["component_contributions"][key] for key in COMPONENT_KEYS
                },
            }
        )
    return opportunities


def _build_scenarios(
    regime: dict[str, Any],
    asset_records: list[dict[str, Any]],
    config: dict[str, Any],
) -> dict[str, Any]:
    regime_class = regime["classification"]
    confidence = regime["confidence"]
    bands = (config.get("scoring") or {}).get("attractiveness_bands") or {}
    attractive_min = bands.get("attractive_min", 30)
    top_asset = asset_records[0]["asset"] if asset_records else "the highest-ranked asset"
    top_class = asset_records[0]["classification"] if asset_records else "unknown"
    top_score = asset_records[0]["attractiveness_score"] if asset_records else None

    common_monitoring = [
        "Macro growth and inflation indicators",
        "Liquidity conditions and central bank policy",
        "Cross-asset volatility and correlation",
        "Real yields and USD direction",
    ]
    base_assumptions = [
        f"Market regime remains '{regime_class}' with confidence {fmt_number(confidence)}.",
        f"Top-ranked asset is '{top_asset}' ({top_class}, attractiveness {fmt_number(top_score) if top_score is not None else 'N/A'}).",
    ]
    return {
        "provisional": True,
        "bull": {
            "name": "bull",
            "assumptions": ["Growth and liquidity conditions improve beyond the current assessment."],
            "catalysts": ["Supportive macro surprises", "Easing financial conditions"],
            "expected_direction": "improves",
            "main_risks": ["Improvement is not confirmed by data", "Valuation becomes stretched"],
            "invalidation_conditions": [
                "Growth or liquidity data deteriorate",
                "Risk gate returns REJECTED or INSUFFICIENT_DATA",
            ],
            "monitoring_indicators": common_monitoring,
        },
        "base": {
            "name": "base",
            "assumptions": base_assumptions,
            "catalysts": ["Data releases consistent with the current regime"],
            "expected_direction": "stable",
            "main_risks": ["Regime is misclassified", "Signal conflicts persist"],
            "invalidation_conditions": [
                f"Regime classification changes from '{regime_class}'",
                "Critical data becomes stale or missing",
            ],
            "monitoring_indicators": common_monitoring,
        },
        "bear": {
            "name": "bear",
            "assumptions": ["Growth or liquidity conditions deteriorate."],
            "catalysts": ["Risk-off shock", "Liquidity contraction", "Sharp rise in real yields"],
            "expected_direction": "deteriorates",
            "main_risks": ["Drawdown accelerates", "Correlations rise across holdings"],
            "invalidation_conditions": [
                "Risk-off conditions stabilize",
                "Risk gate returns APPROVED",
            ],
            "monitoring_indicators": common_monitoring,
        },
        "attractiveness_threshold": attractive_min,
    }


def _build_invalidation_conditions(
    regime: dict[str, Any],
    asset_records: list[dict[str, Any]],
    config: dict[str, Any],
    investigation_required: bool,
    verification: dict[str, Any],
) -> list[str]:
    rules_cfg = config.get("rules") or {}
    max_age = ((rules_cfg.get("data_quality") or {}).get("max_age_days", 5))
    attractive_min = float((rules_cfg.get("decision") or {}).get("attractiveness_min", 30))
    conditions = [
        "Any configured hard risk limit is breached or the risk gate returns REJECTED or INSUFFICIENT_DATA.",
        f"Market regime changes materially from '{regime['classification']}'.",
        f"Critical data becomes stale beyond {max_age:g} days or critical data is missing.",
    ]
    if verification.get("tava_status") in ("PENDING", "CONDITIONAL", "FAIL"):
        conditions.append("TAVA verification returns FAIL or CONDITIONAL, or remains pending.")
    if investigation_required:
        conditions.append(
            "Identified signal conflicts are resolved against the proposed direction."
        )
    for record in asset_records:
        if record["classification"] in ("STRONGLY_ATTRACTIVE", "ATTRACTIVE"):
            conditions.append(
                f"Attractiveness score for '{record['asset']}' falls below +{fmt_number(attractive_min)}."
            )
    return conditions


def run_decision(
    data: dict[str, Any],
    config: dict[str, Any],
    decision_timestamp: str | None = None,
) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise InputError("Decision input must be a JSON object")

    decision_ts = resolve_decision_timestamp(data, decision_timestamp)
    decision_id = resolve_decision_id(data, decision_ts)

    validation = inputs.validate_inputs(data, config, decision_ts)
    findings: list[Finding] = list(validation["findings"])
    regime = validation["regime"]
    specialists = validation["specialists"]
    asset_records = validation["asset_records"]

    reconciliation = consistency.analyze_reconciliation(
        specialists,
        asset_records,
        validation["market_conditions"],
        regime,
        config,
    )
    findings.extend(reconciliation["findings"])

    risk_result = risk.evaluate_risk(
        data,
        config,
        asset_records,
        validation["market_conditions"],
        {
            "critical_missing": validation["critical_missing"],
            "stale": validation["stale"],
            "data_degraded": validation["data_degraded"],
            "regime_unclear": bool(regime.get("is_unclear")),
        },
    )
    findings.extend(risk_result["findings"])

    verification, tava_blocked, tava_conditional = _resolve_verification(
        data, config, findings
    )

    assign_finding_ids(findings)

    gate = risk_result["gate"]
    investigation_required = bool(reconciliation["investigation_required"])
    incomplete_assets = bool(validation["incomplete_assets"])

    if gate in ("INSUFFICIENT_DATA", "REJECTED") or tava_blocked:
        decision_status = "BLOCKED"
    elif (
        gate in ("REQUIRES_REASSESSMENT", "APPROVED_WITH_REDUCED_EXPOSURE")
        or investigation_required
        or incomplete_assets
        or tava_conditional
    ):
        decision_status = "CONDITIONAL"
    elif risk_result["no_attractive"]:
        decision_status = "NO_ACTION"
    else:
        decision_status = "READY_FOR_REVIEW"

    verification["verified"] = bool(
        verification["tava_status"] == "PASS" and decision_status != "BLOCKED"
    )

    counts = {"CRITICAL": 0, "MAJOR": 0, "MINOR": 0, "INFO": 0}
    for finding in findings:
        if finding.severity in counts:
            counts[finding.severity] += 1

    recommendations: list[str] = []
    for finding in findings:
        if finding.recommendation and finding.recommendation not in recommendations:
            recommendations.append(finding.recommendation)
    if not recommendations:
        recommendations = ["No corrective actions required."]

    human_approval_required = bool(
        risk_result["require_human_approval"]
        or decision_status != "READY_FOR_REVIEW"
        or counts["CRITICAL"] > 0
        or counts["MAJOR"] > 0
        or any(finding.requires_human_approval for finding in findings)
    )

    analysis_id = data.get("analysis_id")
    if analysis_id is None or (isinstance(analysis_id, str) and not analysis_id.strip()):
        analysis_id_value = "UNKNOWN"
    else:
        analysis_id_value = str(analysis_id)

    portfolio_cfg = config.get("portfolio") or {}
    agent_cfg = portfolio_cfg.get("agent") or {}
    raw_weights = (config.get("scoring") or {}).get("weights") or {}
    metadata = {
        "phase": ENGINE_PHASE,
        "engine_version": __version__,
        "agent_id": agent_cfg.get("id", "investment-decision-risk"),
        "agent_version": agent_cfg.get("version", AGENT_VERSION),
        "config_versions": dict(config.get("versions") or {}),
        "scoring_weights": {key: float(raw_weights[key]) for key in COMPONENT_KEYS},
        "normalized_scoring_weights": {
            key: round(value, 6) for key, value in normalized_weights(config).items()
        },
        "attractiveness_bands": dict(
            (config.get("scoring") or {}).get("attractiveness_bands") or {}
        ),
        "risk_gate_statuses": list(
            ((config.get("risk") or {}).get("risk_gate") or {}).get("statuses") or []
        ),
        "deterministic": True,
        "execution_mode": "recommendation_only",
        "provisional_features": [
            "scenario_generation",
            "invalidation_conditions",
            "stress_testing (P3)",
            "var_cvar (P3)",
            "correlation_analysis beyond max pairwise correlation threshold (P3)",
        ],
        "capacity_checks": "per-proposal capacity versus existing portfolio exposures",
        "implemented_rule_ids": [
            "DR001",
            "DR002",
            "DR003",
            "DR004",
            "DR005",
            "DR006",
            "DR007",
            "DR008",
            "DR009",
            "DR010",
            "DR011",
            "DR012",
        ],
    }

    scenarios = _build_scenarios(regime, asset_records, config)
    invalidation_conditions = _build_invalidation_conditions(
        regime,
        asset_records,
        config,
        investigation_required,
        verification,
    )

    market_regime_output = {
        "classification": regime["classification"],
        "confidence": round(float(regime["confidence"]), 4),
        "is_unclear": bool(regime.get("is_unclear")),
        "known_regime": bool(regime.get("known")),
        "evidence": list(regime.get("evidence") or []),
        "conservative_sizing_applied": bool(regime.get("is_unclear")),
    }

    confidence_output = dict(reconciliation["confidence"])
    confidence_output["regime_confidence"] = round(float(regime["confidence"]), 4)

    return {
        "decision_id": decision_id,
        "analysis_id": analysis_id_value,
        "agent_version": AGENT_VERSION,
        "decision_timestamp": format_timestamp(decision_ts),
        "decision_status": decision_status,
        "market_regime": market_regime_output,
        "confidence": confidence_output,
        "portfolio_assessment": risk_result["portfolio_assessment"],
        "asset_opportunities": _asset_opportunities(
            asset_records, risk_result["proposed_actions"]
        ),
        "proposed_actions": risk_result["proposed_actions"],
        "risk_assessment": risk_result["risk_assessment"],
        "scenarios": scenarios,
        "invalidation_conditions": invalidation_conditions,
        "disagreements": reconciliation["disagreements"],
        "verification": verification,
        "findings": [finding.to_dict() for finding in findings],
        "critical_issues": counts["CRITICAL"],
        "major_issues": counts["MAJOR"],
        "minor_issues": counts["MINOR"],
        "info_issues": counts["INFO"],
        "recommendations": recommendations,
        "human_approval_required": human_approval_required,
        "learning_candidates": [],
        "rule_change_proposals": [],
        "metadata": metadata,
    }
