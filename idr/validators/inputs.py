from __future__ import annotations

from datetime import datetime
from typing import Any

from ..findings import Finding
from ..scoring import COMPONENT_KEYS, classify_score, compute_attractiveness
from ..timeutil import age_days, parse_datetime
from .base import fmt_number, is_number, is_missing, make_finding

DEFAULT_SPECIALISTS = ("macro", "liquidity", "bond", "equity", "technical", "risk")
DEFAULT_REQUIRED_FIELDS = (
    "analysis_id",
    "market_regime",
    "specialist_agents",
    "assets",
    "data_quality",
)


def _specialist_ages(
    agent: str,
    raw: dict[str, Any],
    decision_ts: datetime,
    max_age: float,
    findings: list[Finding],
) -> bool:
    stale = False
    as_of = raw.get("as_of")
    if as_of in (None, ""):
        return stale
    try:
        as_of_dt = parse_datetime(as_of, default_tz=decision_ts.tzinfo)
    except (TypeError, ValueError):
        findings.append(
            make_finding(
                "DATA_QUALITY",
                "MAJOR",
                "INVALID_TIMESTAMP",
                f"Specialist '{agent}' has an invalid as_of timestamp.",
                f"as_of={as_of!r} is not a parseable ISO-8601 timestamp.",
                "Freshness of this specialist output cannot be verified.",
                f"Provide a valid ISO-8601 as_of timestamp for '{agent}'.",
                requires_human_approval=False,
            )
        )
        return stale
    age = age_days(as_of_dt, decision_ts)
    if age > max_age:
        stale = True
        findings.append(
            make_finding(
                "DATA_QUALITY",
                "MAJOR",
                "STALE_CRITICAL_DATA",
                f"Specialist '{agent}' output is stale.",
                f"Data age {age:.1f} days for specialist '{agent}'; configured maximum {max_age:g} days.",
                "Decisions depending on stale specialist intelligence are unreliable.",
                f"Refresh the '{agent}' specialist output and rerun the decision engine.",
                rule_id="DR002",
                requires_human_approval=True,
            )
        )
    return stale


def _validate_data_quality(
    data: dict[str, Any],
    config: dict[str, Any],
    decision_ts: datetime,
    findings: list[Finding],
) -> tuple[bool, bool, bool]:
    critical_missing = False
    stale = False
    degraded = False
    dq_cfg = (config.get("rules") or {}).get("data_quality") or {}
    max_age = float(dq_cfg.get("max_age_days", 5))
    invalid_statuses = {str(item).lower() for item in (dq_cfg.get("invalid_statuses") or [])}
    degraded_statuses = {str(item).lower() for item in (dq_cfg.get("degraded_statuses") or [])}
    allow_missing = bool(dq_cfg.get("allow_missing_critical_fields", False))

    dq = data.get("data_quality")
    if not isinstance(dq, dict):
        findings.append(
            make_finding(
                "DATA_QUALITY",
                "CRITICAL",
                "MISSING_CRITICAL_DATA",
                "Data quality metadata is missing or invalid.",
                "data_quality is absent or not an object; missing data is not treated as validated.",
                "No verified investment decision can be produced without data quality metadata.",
                "Provide data_quality with status, critical_missing_fields, and last_updated.",
                rule_id="DR001",
                requires_human_approval=True,
            )
        )
        return True, False, False

    status = dq.get("status")
    if not isinstance(status, str) or not status.strip():
        critical_missing = True
        findings.append(
            make_finding(
                "DATA_QUALITY",
                "CRITICAL",
                "MISSING_CRITICAL_DATA",
                "Data quality status is missing.",
                "data_quality.status is absent or empty.",
                "Input data validation status cannot be established.",
                "Populate data_quality.status and rerun the decision engine.",
                rule_id="DR001",
                requires_human_approval=True,
            )
        )
    else:
        normalized_status = status.strip().lower()
        if normalized_status in invalid_statuses:
            critical_missing = True
            findings.append(
                make_finding(
                    "DATA_QUALITY",
                    "CRITICAL",
                    "INVALID_DATA_QUALITY_STATUS",
                    "Input data is marked as invalid.",
                    f"data_quality.status='{status}'.",
                    "No verified investment decision can be produced from invalid data.",
                    "Resolve the data quality failures and rerun the decision engine.",
                    rule_id="DR001",
                    requires_human_approval=True,
                )
            )
        elif normalized_status in degraded_statuses or normalized_status != "validated":
            degraded = True
            findings.append(
                make_finding(
                    "DATA_QUALITY",
                    "MAJOR",
                    "DATA_QUALITY_DEGRADED",
                    "Input data quality is not fully validated.",
                    f"data_quality.status='{status}' (expected 'validated').",
                    "Decision reliability is reduced because input validation is incomplete.",
                    "Complete data validation or complete human review before acting.",
                    requires_human_approval=True,
                )
            )

    missing_fields = dq.get("critical_missing_fields")
    if missing_fields is None:
        missing_fields = []
    if not isinstance(missing_fields, list):
        findings.append(
            make_finding(
                "DATA_QUALITY",
                "MAJOR",
                "INVALID_DATA_QUALITY_FIELD",
                "data_quality.critical_missing_fields must be a list.",
                f"Received {missing_fields!r}.",
                "Missing critical fields cannot be reliably enumerated.",
                "Provide critical_missing_fields as a list of field names.",
            )
        )
        missing_fields = []
    if missing_fields and not allow_missing:
        critical_missing = True
        findings.append(
            make_finding(
                "DATA_QUALITY",
                "CRITICAL",
                "MISSING_CRITICAL_DATA",
                "Critical input data is missing.",
                "data_quality.critical_missing_fields lists: "
                + ", ".join(str(item) for item in missing_fields),
                "No verified investment decision can be produced while critical data is missing.",
                "Obtain the missing critical data and rerun the decision engine.",
                rule_id="DR001",
                requires_human_approval=True,
            )
        )

    last_updated = dq.get("last_updated")
    if last_updated in (None, ""):
        findings.append(
            make_finding(
                "DATA_QUALITY",
                "MINOR",
                "FRESHNESS_UNVERIFIED",
                "Data freshness could not be verified.",
                "data_quality.last_updated is absent.",
                "Staleness of critical data cannot be established.",
                "Provide data_quality.last_updated for freshness monitoring.",
                rule_id="DR002",
            )
        )
    else:
        try:
            updated_dt = parse_datetime(last_updated, default_tz=decision_ts.tzinfo)
        except (TypeError, ValueError):
            findings.append(
                make_finding(
                    "DATA_QUALITY",
                    "MAJOR",
                    "INVALID_TIMESTAMP",
                    "data_quality.last_updated is not a valid timestamp.",
                    f"Received last_updated={last_updated!r}.",
                    "Data freshness cannot be verified.",
                    "Provide last_updated in ISO-8601 format.",
                    rule_id="DR002",
                )
            )
        else:
            age = age_days(updated_dt, decision_ts)
            if age > max_age:
                stale = True
                findings.append(
                    make_finding(
                        "DATA_QUALITY",
                        "MAJOR",
                        "STALE_CRITICAL_DATA",
                        "Critical input data is stale.",
                        f"Data age {age:.1f} days; configured maximum {max_age:g} days.",
                        "Decision reliability is reduced by stale inputs.",
                        "Refresh critical data before using this decision package.",
                        rule_id="DR002",
                        requires_human_approval=True,
                    )
                )
    return critical_missing, stale, degraded


def _validate_regime(
    data: dict[str, Any],
    config: dict[str, Any],
    findings: list[Finding],
) -> tuple[dict[str, Any], bool]:
    critical_missing = False
    regime_cfg = (config.get("rules") or {}).get("regime") or {}
    known_regimes = {str(item).lower() for item in (regime_cfg.get("known_regimes") or [])}
    unclear_regimes = {str(item).lower() for item in (regime_cfg.get("unclear_regimes") or [])}
    min_confidence = float(regime_cfg.get("min_confidence", 0.6))

    raw = data.get("market_regime")
    parsed: dict[str, Any] = {
        "classification": "unknown",
        "confidence": 0.0,
        "evidence": [],
        "is_unclear": True,
        "known": False,
    }
    if not isinstance(raw, dict):
        findings.append(
            make_finding(
                "DATA_QUALITY",
                "CRITICAL",
                "MISSING_CRITICAL_DATA",
                "Market regime assessment is missing or invalid.",
                "market_regime is absent or not an object.",
                "Market regime cannot be established for the decision.",
                "Provide market_regime with classification and confidence.",
                rule_id="DR001",
                requires_human_approval=True,
            )
        )
        return parsed, True

    classification = raw.get("classification")
    if not isinstance(classification, str) or not classification.strip():
        critical_missing = True
        findings.append(
            make_finding(
                "DATA_QUALITY",
                "CRITICAL",
                "MISSING_CRITICAL_DATA",
                "Market regime classification is missing.",
                "market_regime.classification is absent or empty.",
                "Market regime cannot be established for the decision.",
                "Provide market_regime.classification.",
                rule_id="DR001",
                requires_human_approval=True,
            )
        )
    else:
        parsed["classification"] = classification.strip()

    confidence = raw.get("confidence")
    if not is_number(confidence) or not 0.0 <= float(confidence) <= 1.0:
        critical_missing = True
        findings.append(
            make_finding(
                "DATA_QUALITY",
                "CRITICAL",
                "MISSING_CRITICAL_DATA",
                "Market regime confidence is missing or invalid.",
                f"market_regime.confidence={confidence!r}; expected a number in [0, 1].",
                "Regime confidence cannot be used to scale decision conservatism.",
                "Provide a valid market_regime.confidence in [0, 1].",
                rule_id="DR001",
                requires_human_approval=True,
            )
        )
    else:
        parsed["confidence"] = float(confidence)

    evidence = raw.get("evidence")
    if isinstance(evidence, list):
        parsed["evidence"] = [str(item) for item in evidence]
    elif evidence not in (None, ""):
        findings.append(
            make_finding(
                "INPUT_SCHEMA",
                "MINOR",
                "SCHEMA_INVALID_FIELD",
                "market_regime.evidence should be a list.",
                f"Received {type(evidence).__name__}.",
                "Regime evidence cannot be displayed consistently.",
                "Provide market_regime.evidence as a list of strings.",
            )
        )

    classification_key = str(parsed["classification"]).lower()
    if known_regimes and classification_key not in known_regimes:
        parsed["known"] = False
        parsed["is_unclear"] = True
        findings.append(
            make_finding(
                "DECISION_LOGIC",
                "MINOR",
                "UNKNOWN_MARKET_REGIME",
                f"Market regime '{parsed['classification']}' is not a recognized regime.",
                f"classification='{parsed['classification']}' is not in the configured known_regimes.",
                "Regime-dependent decisions may be less reliable.",
                "Use a supported regime classification or review the regime assessment.",
                rule_id="DR007",
            )
        )
    else:
        parsed["known"] = classification_key in known_regimes if known_regimes else True

    if not critical_missing:
        confidence_value = float(parsed["confidence"])
        if classification_key in unclear_regimes or confidence_value < min_confidence:
            parsed["is_unclear"] = True
            findings.append(
                make_finding(
                    "DECISION_LOGIC",
                    "MINOR",
                    "UNCLEAR_MARKET_REGIME",
                    "Market regime is unclear.",
                    f"classification='{parsed['classification']}'; confidence={fmt_number(confidence_value)}; minimum confident threshold {fmt_number(min_confidence)}.",
                    "Decision confidence is limited and conservative sizing should be preferred.",
                    "Prefer the conservative scenario and reduce proposed position sizes.",
                    rule_id="DR007",
                )
            )
        elif parsed["known"]:
            parsed["is_unclear"] = False

    return parsed, critical_missing


def _validate_specialists(
    data: dict[str, Any],
    config: dict[str, Any],
    decision_ts: datetime,
    findings: list[Finding],
) -> tuple[dict[str, dict[str, Any]], bool, bool]:
    critical_missing = False
    stale = False
    schema_cfg = (config.get("rules") or {}).get("schema") or {}
    required_agents = schema_cfg.get("required_specialist_agents") or list(DEFAULT_SPECIALISTS)
    dq_cfg = (config.get("rules") or {}).get("data_quality") or {}
    max_age = float(dq_cfg.get("max_age_days", 5))
    invalid_statuses = {str(item).lower() for item in (dq_cfg.get("invalid_statuses") or [])}

    raw_agents = data.get("specialist_agents")
    if not isinstance(raw_agents, dict):
        findings.append(
            make_finding(
                "DATA_QUALITY",
                "CRITICAL",
                "MISSING_CRITICAL_DATA",
                "Specialist agent outputs are missing or invalid.",
                "specialist_agents is absent or not an object.",
                "The decision engine has no upstream intelligence to reconcile.",
                "Provide outputs for macro, liquidity, bond, equity, technical, and risk agents.",
                rule_id="DR001",
                requires_human_approval=True,
            )
        )
        return {}, True, False

    parsed: dict[str, dict[str, Any]] = {}
    for agent in required_agents:
        agent_name = str(agent)
        raw = raw_agents.get(agent_name)
        if not isinstance(raw, dict):
            critical_missing = True
            findings.append(
                make_finding(
                    "DATA_QUALITY",
                    "CRITICAL",
                    "MISSING_CRITICAL_DATA",
                    f"Specialist '{agent_name}' output is missing.",
                    f"specialist_agents.{agent_name} is absent or not an object.",
                    "The decision engine cannot reconcile all required specialist intelligence.",
                    f"Provide the '{agent_name}' specialist output and rerun the decision engine.",
                    rule_id="DR001",
                    requires_human_approval=True,
                )
            )
            continue

        agent_ok = True
        direction = raw.get("direction")
        if not isinstance(direction, str) or not direction.strip():
            agent_ok = False
            critical_missing = True
            findings.append(
                make_finding(
                    "DATA_QUALITY",
                    "CRITICAL",
                    "MISSING_CRITICAL_DATA",
                    f"Specialist '{agent_name}' has no direction.",
                    f"specialist_agents.{agent_name}.direction is absent or empty.",
                    "Specialist conclusion cannot be reconciled.",
                    f"Provide direction for specialist '{agent_name}'.",
                    rule_id="DR001",
                    requires_human_approval=True,
                )
            )

        score = raw.get("score")
        if not is_number(score) or not -100.0 <= float(score) <= 100.0:
            agent_ok = False
            critical_missing = True
            findings.append(
                make_finding(
                    "DATA_QUALITY",
                    "CRITICAL",
                    "INVALID_SPECIALIST_OUTPUT",
                    f"Specialist '{agent_name}' has an invalid score.",
                    f"score={score!r}; expected a number in [-100, 100].",
                    "Specialist score cannot be used in reconciliation.",
                    f"Provide a valid score in [-100, 100] for specialist '{agent_name}'.",
                    rule_id="DR001",
                    requires_human_approval=True,
                )
            )

        confidence = raw.get("confidence")
        if not is_number(confidence) or not 0.0 <= float(confidence) <= 1.0:
            agent_ok = False
            critical_missing = True
            findings.append(
                make_finding(
                    "DATA_QUALITY",
                    "CRITICAL",
                    "INVALID_SPECIALIST_OUTPUT",
                    f"Specialist '{agent_name}' has an invalid confidence.",
                    f"confidence={confidence!r}; expected a number in [0, 1].",
                    "Specialist confidence cannot be used to reconcile the decision.",
                    f"Provide a valid confidence in [0, 1] for specialist '{agent_name}'.",
                    rule_id="DR001",
                    requires_human_approval=True,
                )
            )

        if not agent_ok:
            continue

        horizon = raw.get("horizon")
        horizon_text = horizon.strip() if isinstance(horizon, str) and horizon.strip() else "unspecified"
        evidence = raw.get("evidence")
        if evidence is None:
            evidence_list: list[str] = []
        elif isinstance(evidence, list):
            evidence_list = [str(item) for item in evidence]
        else:
            evidence_list = [str(evidence)]
            findings.append(
                make_finding(
                    "INPUT_SCHEMA",
                    "MINOR",
                    "SCHEMA_INVALID_FIELD",
                    f"Specialist '{agent_name}' evidence should be a list.",
                    f"Received {type(evidence).__name__}.",
                    "Evidence cannot be displayed consistently.",
                    f"Provide evidence as a list of strings for '{agent_name}'.",
                )
            )

        data_quality = raw.get("data_quality")
        if isinstance(data_quality, str) and data_quality.strip().lower() in invalid_statuses:
            stale = True
            findings.append(
                make_finding(
                    "DATA_QUALITY",
                    "MAJOR",
                    "STALE_CRITICAL_DATA",
                    f"Specialist '{agent_name}' data is marked invalid.",
                    f"specialist_agents.{agent_name}.data_quality='{data_quality}'.",
                    "Conclusions depending on this specialist output are unreliable.",
                    f"Resolve the data quality issue for specialist '{agent_name}' and rerun.",
                    rule_id="DR002",
                    requires_human_approval=True,
                )
            )

        if _specialist_ages(agent_name, raw, decision_ts, max_age, findings):
            stale = True

        assumptions = raw.get("key_assumptions")
        parsed[agent_name] = {
            "direction": direction.strip(),
            "score": float(score),
            "confidence": float(confidence),
            "horizon": horizon_text,
            "evidence": evidence_list,
            "data_quality": data_quality if isinstance(data_quality, str) else "unknown",
            "key_assumptions": [str(item) for item in assumptions] if isinstance(assumptions, list) else [],
        }

    return parsed, critical_missing, stale


def validate_assets(
    data: dict[str, Any],
    config: dict[str, Any],
    findings: list[Finding],
) -> tuple[list[dict[str, Any]], bool, bool]:
    incomplete_assets = False
    critical_missing = False
    schema_cfg = (config.get("rules") or {}).get("schema") or {}
    required_fields = schema_cfg.get("required_asset_fields") or ["asset", "asset_class", "components"]
    required_components = schema_cfg.get("required_asset_components") or list(COMPONENT_KEYS)

    raw_assets = data.get("assets")
    if not isinstance(raw_assets, list) or not raw_assets:
        findings.append(
            make_finding(
                "DATA_QUALITY",
                "CRITICAL",
                "MISSING_CRITICAL_DATA",
                "Asset intelligence is missing or empty.",
                "assets is absent, empty, or not a list.",
                "Asset attractiveness and opportunity identification cannot be performed.",
                "Provide asset component scores for the supported asset classes.",
                rule_id="DR001",
                requires_human_approval=True,
            )
        )
        return [], True, True

    records: list[dict[str, Any]] = []
    for index, item in enumerate(raw_assets, start=1):
        if not isinstance(item, dict):
            incomplete_assets = True
            findings.append(
                make_finding(
                    "DATA_QUALITY",
                    "MAJOR",
                    "ASSET_DATA_MISSING",
                    f"Asset entry #{index} is not an object.",
                    f"assets[{index}] has type {type(item).__name__}.",
                    "The asset cannot be scored and is excluded from the decision.",
                    "Provide asset entries as JSON objects with components.",
                )
            )
            continue

        asset_name = item.get("asset")
        asset_class = item.get("asset_class")
        components = item.get("components")
        missing_parts = []
        if not isinstance(asset_name, str) or not asset_name.strip():
            missing_parts.append("asset")
        if not isinstance(asset_class, str) or not asset_class.strip():
            missing_parts.append("asset_class")
        if not isinstance(components, dict):
            missing_parts.append("components")
        if missing_parts:
            incomplete_assets = True
            findings.append(
                make_finding(
                    "DATA_QUALITY",
                    "MAJOR",
                    "ASSET_DATA_MISSING",
                    f"Asset entry #{index} is missing required fields.",
                    "Missing or invalid: " + ", ".join(missing_parts) + ".",
                    "The asset cannot be scored and is excluded from the decision.",
                    "Provide asset, asset_class, and components for this asset entry.",
                )
            )
            continue

        asset_label = asset_name.strip()
        component_values: dict[str, float] = {}
        component_problem = False
        for component in required_components:
            raw_value = components.get(component)
            if raw_value is None:
                component_problem = True
                findings.append(
                    make_finding(
                        "DATA_QUALITY",
                        "MAJOR",
                        "ASSET_COMPONENT_MISSING",
                        f"Asset '{asset_label}' is missing component '{component}'.",
                        f"assets[{index}].components.{component} is absent; missing data is not treated as zero.",
                        "The asset attractiveness score cannot be computed reliably.",
                        f"Provide a score in [-100, 100] for '{component}' of '{asset_label}'.",
                    )
                )
            elif not is_number(raw_value) or not -100.0 <= float(raw_value) <= 100.0:
                component_problem = True
                findings.append(
                    make_finding(
                        "DATA_QUALITY",
                        "MAJOR",
                        "INVALID_COMPONENT_SCORE",
                        f"Asset '{asset_label}' has an invalid score for '{component}'.",
                        f"Received {raw_value!r}; expected a number in [-100, 100].",
                        "The asset attractiveness score cannot be computed reliably.",
                        f"Provide a valid score in [-100, 100] for '{component}' of '{asset_label}'.",
                    )
                )
            else:
                component_values[component] = float(raw_value)

        if component_problem:
            incomplete_assets = True
            continue

        score, contributions = compute_attractiveness(component_values, config)
        classification = classify_score(score, config)

        volatility = item.get("volatility")
        if volatility is not None and (not is_number(volatility) or float(volatility) <= 0):
            findings.append(
                make_finding(
                    "POSITION_SIZING",
                    "MINOR",
                    "INVALID_ASSET_VOLATILITY",
                    f"Asset '{asset_label}' has an invalid volatility.",
                    f"volatility={volatility!r}; expected a positive number.",
                    "Volatility-adjusted position sizing is skipped for this asset.",
                    f"Provide a positive volatility for '{asset_label}'.",
                    rule_id="DR006",
                )
            )
            volatility = None

        stop_loss = item.get("stop_loss_distance")
        if stop_loss is not None and (
            not is_number(stop_loss) or not 0.0 < float(stop_loss) < 1.0
        ):
            findings.append(
                make_finding(
                    "POSITION_SIZING",
                    "MINOR",
                    "INVALID_STOP_LOSS_DISTANCE",
                    f"Asset '{asset_label}' has an invalid stop-loss distance.",
                    f"stop_loss_distance={stop_loss!r}; expected a fraction in (0, 1).",
                    "The default stop-loss distance is used for sizing.",
                    f"Provide a stop_loss_distance fraction for '{asset_label}'.",
                )
            )
            stop_loss = None

        liquidity = item.get("liquidity")
        if liquidity is not None and (
            not is_number(liquidity) or not 0.0 <= float(liquidity) <= 1.0
        ):
            findings.append(
                make_finding(
                    "DATA_QUALITY",
                    "MINOR",
                    "INVALID_ASSET_LIQUIDITY",
                    f"Asset '{asset_label}' has an invalid liquidity score.",
                    f"liquidity={liquidity!r}; expected a number in [0, 1].",
                    "Liquidity cannot be considered in the assessment.",
                    f"Provide a liquidity score in [0, 1] for '{asset_label}'.",
                )
            )
            liquidity = None

        records.append(
            {
                "asset": asset_label,
                "symbol": item.get("symbol").strip()
                if isinstance(item.get("symbol"), str) and item.get("symbol").strip()
                else asset_label,
                "name": item.get("name").strip()
                if isinstance(item.get("name"), str) and item.get("name").strip()
                else asset_label,
                "asset_class": asset_class.strip(),
                "sector": item.get("sector").strip()
                if isinstance(item.get("sector"), str) and item.get("sector").strip()
                else None,
                "region": item.get("region").strip()
                if isinstance(item.get("region"), str) and item.get("region").strip()
                else None,
                "currency": item.get("currency").strip()
                if isinstance(item.get("currency"), str) and item.get("currency").strip()
                else None,
                "components": component_values,
                "component_contributions": contributions,
                "attractiveness_score": score,
                "classification": classification,
                "volatility": float(volatility) if volatility is not None else None,
                "stop_loss_distance": float(stop_loss) if stop_loss is not None else None,
                "liquidity": float(liquidity) if liquidity is not None else None,
            }
        )

    if not records:
        critical_missing = True
        findings.append(
            make_finding(
                "DATA_QUALITY",
                "CRITICAL",
                "MISSING_CRITICAL_DATA",
                "No complete asset data is available for scoring.",
                "All asset entries were missing required fields or valid component scores.",
                "No asset attractiveness assessment can be produced.",
                "Provide complete component scores for at least one asset.",
                rule_id="DR001",
                requires_human_approval=True,
            )
        )

    records.sort(key=lambda record: (-record["attractiveness_score"], record["asset"]))
    return records, incomplete_assets, critical_missing


def validate_market_conditions(data: dict[str, Any]) -> dict[str, str | None]:
    raw = data.get("market_conditions")
    conditions: dict[str, str | None] = {
        "real_yields_direction": None,
        "usd_direction": None,
        "liquidity_direction": None,
    }
    if not isinstance(raw, dict):
        return conditions
    for key in conditions:
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            conditions[key] = value.strip().lower()
    return conditions


def validate_inputs(
    data: dict[str, Any],
    config: dict[str, Any],
    decision_ts: datetime,
) -> dict[str, Any]:
    findings: list[Finding] = []
    schema_cfg = (config.get("rules") or {}).get("schema") or {}
    required_fields = schema_cfg.get("required_fields") or list(DEFAULT_REQUIRED_FIELDS)

    critical_missing = False
    for field in required_fields:
        if field == "assets":
            continue
        if field not in data or is_missing(data.get(field)):
            critical_missing = True
            findings.append(
                make_finding(
                    "INPUT_SCHEMA",
                    "CRITICAL",
                    "MISSING_CRITICAL_DATA",
                    f"Required input field '{field}' is missing.",
                    f"Field '{field}' is absent or empty in the decision input.",
                    "No verified investment decision can be produced.",
                    f"Provide the required field '{field}' and rerun the decision engine.",
                    rule_id="DR001",
                    requires_human_approval=True,
                )
            )

    analysis_id = data.get("analysis_id")
    if analysis_id is not None and not isinstance(analysis_id, str):
        findings.append(
            make_finding(
                "INPUT_SCHEMA",
                "MAJOR",
                "SCHEMA_INVALID_FIELD",
                "Field 'analysis_id' has an invalid type.",
                f"Expected a string, received {type(analysis_id).__name__}.",
                "The decision package cannot be traced reliably.",
                "Provide analysis_id as a string.",
            )
        )

    dq_critical, stale, degraded = _validate_data_quality(data, config, decision_ts, findings)
    critical_missing = critical_missing or dq_critical

    regime, regime_critical = _validate_regime(data, config, findings)
    critical_missing = critical_missing or regime_critical

    specialists, specialists_critical, specialists_stale = _validate_specialists(
        data, config, decision_ts, findings
    )
    critical_missing = critical_missing or specialists_critical
    stale = stale or specialists_stale

    asset_records, incomplete_assets, assets_critical = validate_assets(data, config, findings)
    critical_missing = critical_missing or assets_critical

    return {
        "findings": findings,
        "regime": regime,
        "specialists": specialists,
        "market_conditions": validate_market_conditions(data),
        "asset_records": asset_records,
        "critical_missing": critical_missing,
        "stale": stale,
        "data_degraded": degraded,
        "incomplete_assets": incomplete_assets,
        "asset_critical": assets_critical,
    }
