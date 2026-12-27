from __future__ import annotations

from typing import Any

from ..findings import Finding
from ..scoring import position_size_factor
from .base import fmt_number, is_number, make_finding

CLASS_ALIASES = {
    "equity": "equity",
    "equities": "equity",
    "stock": "equity",
    "stocks": "equity",
}

ATTRACTIVE_CLASSES = ("STRONGLY_ATTRACTIVE", "ATTRACTIVE")
UNATTRACTIVE_CLASSES = ("UNATTRACTIVE", "STRONGLY_UNATTRACTIVE")


def _num(value: Any) -> float | None:
    if is_number(value):
        return float(value)
    return None


def _normalize_class(value: Any) -> str:
    text = str(value or "").strip().lower()
    return CLASS_ALIASES.get(text, text)


def _resolve_limits(config: dict[str, Any], data: dict[str, Any]) -> dict[str, float | None]:
    controls = (config.get("portfolio") or {}).get("risk_controls") or {}
    limits: dict[str, float | None] = {
        "max_single_asset_exposure_pct": _num(controls.get("max_single_asset_exposure_pct")),
        "max_single_sector_exposure_pct": _num(controls.get("max_single_sector_exposure_pct")),
        "max_equity_exposure_pct": _num(controls.get("max_equity_exposure_pct")),
        "max_currency_exposure_pct": _num(controls.get("max_currency_exposure_pct")),
        "max_portfolio_drawdown_pct": _num(controls.get("max_portfolio_drawdown_pct")),
        "max_portfolio_correlation": _num(controls.get("max_portfolio_correlation")),
        "max_gross_exposure_pct": _num(controls.get("max_gross_exposure_pct")),
    }

    constraints = data.get("constraints")
    if isinstance(constraints, dict):
        for constraint_key, limit_key in (
            ("max_single_asset_exposure_pct", "max_single_asset_exposure_pct"),
            ("max_drawdown_pct", "max_portfolio_drawdown_pct"),
        ):
            override = _num(constraints.get(constraint_key))
            if override is None:
                continue
            current = limits.get(limit_key)
            limits[limit_key] = min(current, override) if current is not None else override
    return limits


def _parse_positions(
    portfolio: dict[str, Any],
    allow_short: bool,
    findings: list[Finding],
) -> tuple[list[dict[str, Any]], bool, float | None]:
    total_value = _num(portfolio.get("total_value"))
    if total_value is not None and total_value <= 0:
        total_value = None

    raw_positions = portfolio.get("positions")
    if not isinstance(raw_positions, list) or not raw_positions:
        findings.append(
            make_finding(
                "RISK",
                "CRITICAL",
                "MISSING_PORTFOLIO_HOLDINGS",
                "Portfolio holdings are missing or empty.",
                "portfolio.positions is absent, empty, or not a list.",
                "No portfolio-specific risk approval can be granted.",
                "Provide portfolio holdings with symbols, asset classes, weights, and risk metrics.",
                rule_id="DR012",
                requires_human_approval=True,
            )
        )
        return [], False, total_value

    complete = True
    positions: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_positions, start=1):
        if not isinstance(raw, dict):
            complete = False
            findings.append(
                make_finding(
                    "RISK",
                    "MAJOR",
                    "RISK_DATA_MISSING",
                    f"Portfolio position #{index} is not an object.",
                    f"portfolio.positions[{index}] has type {type(raw).__name__}.",
                    "The position cannot be included in portfolio risk analysis.",
                    "Provide portfolio positions as JSON objects.",
                    rule_id="DR012",
                    requires_human_approval=True,
                )
            )
            continue

        symbol = raw.get("symbol")
        if not isinstance(symbol, str) or not symbol.strip():
            complete = False
            symbol = f"position#{index}"
            findings.append(
                make_finding(
                    "RISK",
                    "MAJOR",
                    "RISK_DATA_MISSING",
                    f"Portfolio position #{index} is missing a symbol.",
                    "symbol is absent or empty; the position is identified by index only.",
                    "Concentration checks for this holding are incomplete.",
                    "Provide a symbol for every portfolio position.",
                    rule_id="DR012",
                    requires_human_approval=True,
                )
            )
        else:
            symbol = symbol.strip()

        asset_class = raw.get("asset_class")
        if not isinstance(asset_class, str) or not asset_class.strip():
            complete = False
            asset_class = "unknown"
            findings.append(
                make_finding(
                    "RISK",
                    "MAJOR",
                    "RISK_DATA_MISSING",
                    f"Portfolio position '{symbol}' is missing an asset class.",
                    "asset_class is absent or empty.",
                    "Asset-class exposure limits cannot be verified reliably.",
                    f"Provide an asset_class for position '{symbol}'.",
                    rule_id="DR012",
                    requires_human_approval=True,
                )
            )
        else:
            asset_class = asset_class.strip()

        weight = raw.get("weight")
        if is_number(weight):
            weight_value = float(weight)
        else:
            market_value = _num(raw.get("market_value"))
            if market_value is not None and total_value is not None:
                weight_value = market_value / total_value
            else:
                complete = False
                findings.append(
                    make_finding(
                        "RISK",
                        "MAJOR",
                        "RISK_DATA_MISSING",
                        f"Portfolio position '{symbol}' has no usable weight.",
                        "weight is absent and market_value/total_value cannot derive it; missing data is not treated as zero.",
                        "Portfolio exposure limits cannot be verified.",
                        f"Provide a numeric weight (or market_value and total_value) for '{symbol}'.",
                        rule_id="DR012",
                        requires_human_approval=True,
                    )
                )
                continue

        if weight_value < 0 and not allow_short:
            complete = False

        sector = raw.get("sector")
        currency = raw.get("currency")
        region = raw.get("region")
        positions.append(
            {
                "symbol": symbol,
                "asset_class": asset_class,
                "asset_class_norm": _normalize_class(asset_class),
                "sector": sector.strip().lower()
                if isinstance(sector, str) and sector.strip()
                else None,
                "currency": currency.strip().upper()
                if isinstance(currency, str) and currency.strip()
                else None,
                "region": region.strip().lower()
                if isinstance(region, str) and region.strip()
                else None,
                "weight": weight_value,
                "weight_pct": weight_value * 100.0,
            }
        )

    if not positions:
        findings.append(
            make_finding(
                "RISK",
                "CRITICAL",
                "MISSING_PORTFOLIO_HOLDINGS",
                "No valid portfolio holdings are available.",
                "All portfolio.positions entries were invalid or missing usable weights.",
                "No portfolio-specific risk approval can be granted.",
                "Provide valid portfolio holdings and rerun the decision engine.",
                rule_id="DR012",
                requires_human_approval=True,
            )
        )
        return [], False, total_value

    return positions, complete, total_value


def _compute_exposures(positions: list[dict[str, Any]]) -> dict[str, Any]:
    single_asset: dict[str, float] = {}
    sector: dict[str, float] = {}
    asset_class: dict[str, float] = {}
    currency: dict[str, float] = {}
    gross = 0.0
    equity = 0.0
    for position in positions:
        weight_pct = position["weight_pct"]
        gross += abs(weight_pct)
        single_asset[position["symbol"]] = single_asset.get(position["symbol"], 0.0) + weight_pct
        if position["sector"]:
            sector[position["sector"]] = sector.get(position["sector"], 0.0) + weight_pct
        class_key = position["asset_class_norm"]
        asset_class[class_key] = asset_class.get(class_key, 0.0) + weight_pct
        if class_key == "equity":
            equity += weight_pct
        if position["currency"]:
            code = position["currency"]
            currency[code] = currency.get(code, 0.0) + weight_pct
    return {
        "single_asset_pct": single_asset,
        "sector_pct": sector,
        "asset_class_pct": asset_class,
        "currency_pct": currency,
        "gross_pct": gross,
        "equity_pct": equity,
    }


def _hard_breach_finding(
    check: str,
    description: str,
    evidence: str,
    recommendation: str,
    severity: str,
) -> Finding:
    return make_finding(
        "RISK",
        severity,
        "HARD_RISK_LIMIT_BREACH",
        description,
        evidence,
        "Portfolio risk exceeds configured hard limits; the risk engine vetoes proposed increases.",
        recommendation,
        rule_id="DR003",
        requires_human_approval=True,
    )


def evaluate_risk(
    data: dict[str, Any],
    config: dict[str, Any],
    asset_records: list[dict[str, Any]],
    market_conditions: dict[str, str | None],
    context: dict[str, Any],
) -> dict[str, Any]:
    findings: list[Finding] = []
    checks: list[dict[str, Any]] = []
    breaches: list[dict[str, Any]] = []
    proposed_actions: list[dict[str, Any]] = []

    portfolio_cfg = config.get("portfolio") or {}
    risk_cfg = config.get("risk") or {}
    rules_cfg = config.get("rules") or {}
    controls = portfolio_cfg.get("risk_controls") or {}
    decision_cfg = portfolio_cfg.get("decision") or {}
    risk_rule_cfg = risk_cfg.get("risk") or {}
    sizing_cfg = risk_cfg.get("sizing") or {}

    allow_short = bool(decision_cfg.get("allow_short_positions", False))
    allow_leverage = bool(decision_cfg.get("allow_leverage", False))
    tolerance = float(risk_rule_cfg.get("tolerance", 1e-9))
    hard_violation_severity = (
        "CRITICAL" if bool(risk_rule_cfg.get("hard_limit_violation_is_critical", True)) else "MAJOR"
    )
    soft_ratio = float(risk_rule_cfg.get("drawdown_soft_ratio", 0.8))
    stale_blocks = bool(risk_rule_cfg.get("stale_data_blocks", False))
    em_currencies = {str(item).upper() for item in (risk_cfg.get("em_currencies") or [])}
    limits = _resolve_limits(config, data)
    attract_min = float((rules_cfg.get("decision") or {}).get("attractiveness_min", 30))

    portfolio_complete = True
    hard_breach = False
    requires_reassessment = False
    no_increase_allowed = False
    reduced_exposure = False

    portfolio_raw = data.get("portfolio")
    positions: list[dict[str, Any]] = []
    total_value: float | None = None
    drawdown_pct: float | None = None
    max_corr: float | None = None
    stress_results: list[Any] = []

    if not isinstance(portfolio_raw, dict):
        portfolio_complete = False
        findings.append(
            make_finding(
                "RISK",
                "CRITICAL",
                "MISSING_PORTFOLIO_HOLDINGS",
                "Portfolio holdings are missing or invalid.",
                "portfolio is absent or not an object; missing holdings are not treated as zero exposure.",
                "No portfolio-specific risk approval can be granted.",
                "Provide portfolio holdings with positions, weights, drawdown, and correlation metrics.",
                rule_id="DR012",
                requires_human_approval=True,
            )
        )
    else:
        positions, positions_complete, total_value = _parse_positions(
            portfolio_raw, allow_short, findings
        )
        if not positions_complete:
            portfolio_complete = False

        drawdown_raw = portfolio_raw.get("drawdown")
        if is_number(drawdown_raw) and float(drawdown_raw) >= 0:
            drawdown_pct = float(drawdown_raw) * 100.0
        else:
            portfolio_complete = False
            findings.append(
                make_finding(
                    "RISK",
                    "MAJOR",
                    "RISK_DATA_MISSING",
                    "Portfolio drawdown data is missing or invalid.",
                    f"portfolio.drawdown={drawdown_raw!r}; expected a non-negative fraction; missing data is not treated as zero.",
                    "The maximum drawdown limit cannot be verified.",
                    "Provide portfolio.drawdown as a fraction and rerun the decision engine.",
                    rule_id="DR012",
                    requires_human_approval=True,
                )
            )

        corr_raw = portfolio_raw.get("max_pairwise_correlation")
        if is_number(corr_raw) and 0.0 <= float(corr_raw) <= 1.0:
            max_corr = float(corr_raw)
        else:
            portfolio_complete = False
            findings.append(
                make_finding(
                    "RISK",
                    "MAJOR",
                    "RISK_DATA_MISSING",
                    "Portfolio correlation data is missing or invalid.",
                    f"portfolio.max_pairwise_correlation={corr_raw!r}; expected a number in [0, 1]; missing data is not treated as zero.",
                    "Holding correlation risk cannot be assessed.",
                    "Provide portfolio.max_pairwise_correlation and rerun the decision engine.",
                    rule_id="DR012",
                    requires_human_approval=True,
                )
            )

        raw_stress = portfolio_raw.get("stress_test_results")
        if isinstance(raw_stress, list):
            stress_results = raw_stress
        elif isinstance(raw_stress, dict):
            stress_results = [
                {"scenario": str(key), "result": value}
                for key, value in sorted(raw_stress.items())
            ]

    exposures = _compute_exposures(positions)

    def add_check(
        check: str,
        limit: float | None,
        actual: float | None,
        unit: str,
        status: str,
        severity: str | None = None,
    ) -> None:
        record: dict[str, Any] = {
            "check": check,
            "limit": round(limit, 6) if limit is not None else None,
            "actual": round(actual, 6) if actual is not None else None,
            "unit": unit,
            "status": status,
        }
        if severity is not None:
            record["severity"] = severity
        checks.append(record)

    single_limit = limits.get("max_single_asset_exposure_pct")
    if single_limit is not None:
        for symbol, actual in sorted(exposures["single_asset_pct"].items()):
            check = f"single_asset_exposure:{symbol}"
            if actual > single_limit + tolerance:
                hard_breach = True
                add_check(check, single_limit, actual, "pct", "FAIL", hard_violation_severity)
                breaches.append(
                    {"check": check, "limit": single_limit, "actual": round(actual, 6), "rule_id": "DR003"}
                )
                findings.append(
                    _hard_breach_finding(
                        check,
                        f"Single-asset exposure to '{symbol}' exceeds the configured limit.",
                        f"Exposure {fmt_number(actual)}% exceeds limit {fmt_number(single_limit)}%.",
                        "Reduce the position or obtain an approved risk-limit exception.",
                        hard_violation_severity,
                    )
                )
            else:
                add_check(check, single_limit, actual, "pct", "PASS")

    sector_limit = limits.get("max_single_sector_exposure_pct")
    if sector_limit is not None:
        for sector, actual in sorted(exposures["sector_pct"].items()):
            check = f"sector_exposure:{sector}"
            if actual > sector_limit + tolerance:
                hard_breach = True
                add_check(check, sector_limit, actual, "pct", "FAIL", hard_violation_severity)
                breaches.append(
                    {"check": check, "limit": sector_limit, "actual": round(actual, 6), "rule_id": "DR003"}
                )
                findings.append(
                    _hard_breach_finding(
                        check,
                        f"Sector exposure to '{sector}' exceeds the configured limit.",
                        f"Exposure {fmt_number(actual)}% exceeds limit {fmt_number(sector_limit)}%.",
                        "Reduce sector exposure or obtain an approved risk-limit exception.",
                        hard_violation_severity,
                    )
                )
            else:
                add_check(check, sector_limit, actual, "pct", "PASS")

    equity_limit = limits.get("max_equity_exposure_pct")
    if equity_limit is not None and portfolio_complete:
        actual = exposures["equity_pct"]
        check = "equity_exposure"
        if actual > equity_limit + tolerance:
            hard_breach = True
            add_check(check, equity_limit, actual, "pct", "FAIL", hard_violation_severity)
            breaches.append(
                {"check": check, "limit": equity_limit, "actual": round(actual, 6), "rule_id": "DR003"}
            )
            findings.append(
                _hard_breach_finding(
                    check,
                    "Total equity exposure exceeds the configured limit.",
                    f"Equity exposure {fmt_number(actual)}% exceeds limit {fmt_number(equity_limit)}%.",
                    "Reduce equity exposure or obtain an approved risk-limit exception.",
                    hard_violation_severity,
                )
            )
        else:
            add_check(check, equity_limit, actual, "pct", "PASS")

    currency_limit = limits.get("max_currency_exposure_pct")
    if currency_limit is not None:
        for currency, actual in sorted(exposures["currency_pct"].items()):
            check = f"currency_exposure:{currency}"
            if actual > currency_limit + tolerance:
                hard_breach = True
                add_check(check, currency_limit, actual, "pct", "FAIL", hard_violation_severity)
                breaches.append(
                    {"check": check, "limit": currency_limit, "actual": round(actual, 6), "rule_id": "DR003"}
                )
                findings.append(
                    _hard_breach_finding(
                        check,
                        f"Currency exposure to '{currency}' exceeds the configured limit.",
                        f"Exposure {fmt_number(actual)}% exceeds limit {fmt_number(currency_limit)}%.",
                        "Reduce or hedge currency exposure or obtain an approved risk-limit exception.",
                        hard_violation_severity,
                    )
                )
            else:
                add_check(check, currency_limit, actual, "pct", "PASS")

    drawdown_limit = limits.get("max_portfolio_drawdown_pct")
    if drawdown_limit is not None and drawdown_pct is not None:
        check = "portfolio_drawdown"
        if drawdown_pct > drawdown_limit + tolerance:
            hard_breach = True
            add_check(check, drawdown_limit, drawdown_pct, "pct", "FAIL", hard_violation_severity)
            breaches.append(
                {"check": check, "limit": drawdown_limit, "actual": round(drawdown_pct, 6), "rule_id": "DR003"}
            )
            findings.append(
                _hard_breach_finding(
                    check,
                    "Portfolio drawdown exceeds the configured maximum.",
                    f"Drawdown {fmt_number(drawdown_pct)}% exceeds limit {fmt_number(drawdown_limit)}%.",
                    "Apply the risk veto, review the portfolio, and obtain human approval before any new exposure.",
                    hard_violation_severity,
                )
            )
        else:
            add_check(check, drawdown_limit, drawdown_pct, "pct", "PASS")
            soft_threshold = soft_ratio * drawdown_limit
            if drawdown_pct >= soft_threshold - tolerance and drawdown_pct > 0:
                no_increase_allowed = True
                requires_reassessment = True
                findings.append(
                    make_finding(
                        "RISK",
                        "MAJOR",
                        "INSUFFICIENT_RISK_BUDGET",
                        "Portfolio drawdown is close to the maximum drawdown limit.",
                        f"Drawdown {fmt_number(drawdown_pct)}% is at or above the soft threshold {fmt_number(soft_threshold)}% (hard limit {fmt_number(drawdown_limit)}%).",
                        "Remaining risk budget is insufficient to justify increasing exposure.",
                        "Do not increase exposure until drawdown recovers or the risk budget is reviewed.",
                        rule_id="DR008",
                        requires_human_approval=True,
                    )
                )

    max_gross = limits.get("max_gross_exposure_pct")
    if max_gross is None and not allow_leverage:
        max_gross = 100.0
    if max_gross is not None and positions:
        actual = exposures["gross_pct"]
        check = "gross_exposure"
        if actual > max_gross + tolerance:
            hard_breach = True
            add_check(check, max_gross, actual, "pct", "FAIL", hard_violation_severity)
            breaches.append(
                {"check": check, "limit": max_gross, "actual": round(actual, 6), "rule_id": "DR003"}
            )
            findings.append(
                _hard_breach_finding(
                    check,
                    "Gross exposure exceeds the configured limit.",
                    f"Gross exposure {fmt_number(actual)}% exceeds limit {fmt_number(max_gross)}%.",
                    "Reduce gross exposure or obtain an approved risk-limit exception.",
                    hard_violation_severity,
                )
            )
        else:
            add_check(check, max_gross, actual, "pct", "PASS")

    if not allow_short:
        for position in positions:
            if position["weight"] < -tolerance:
                hard_breach = True
                check = f"short_position:{position['symbol']}"
                add_check(check, 0.0, position["weight_pct"], "pct", "FAIL", hard_violation_severity)
                breaches.append(
                    {
                        "check": check,
                        "limit": 0.0,
                        "actual": round(position["weight_pct"], 6),
                        "rule_id": "DR003",
                    }
                )
                findings.append(
                    _hard_breach_finding(
                        check,
                        f"Short position '{position['symbol']}' is not allowed.",
                        f"Position weight {fmt_number(position['weight_pct'])}% is negative; short positions are disabled.",
                        "Remove the short position or enable short positions through approved configuration.",
                        hard_violation_severity,
                    )
                )

    corr_limit = limits.get("max_portfolio_correlation")
    if corr_limit is not None and max_corr is not None:
        check = "max_pairwise_correlation"
        if max_corr > corr_limit + tolerance:
            requires_reassessment = True
            add_check(check, corr_limit, max_corr, "ratio", "FAIL", "MAJOR")
            findings.append(
                make_finding(
                    "RISK",
                    "MAJOR",
                    "HIGH_HOLDING_CORRELATION",
                    "Portfolio holdings are highly correlated.",
                    f"Maximum pairwise correlation {fmt_number(max_corr)} exceeds limit {fmt_number(corr_limit)}.",
                    "Diversification is limited and aggregate exposure may be larger than position weights suggest.",
                    "Assess aggregate exposure and reduce correlated holdings if needed.",
                    rule_id="DR005",
                    requires_human_approval=True,
                )
            )
        else:
            add_check(check, corr_limit, max_corr, "ratio", "PASS")

    em_positions: list[dict[str, Any]] = []
    for position in positions:
        region = position.get("region") or ""
        currency = position.get("currency") or ""
        is_em = (
            "emerging" in region
            or region == "em"
            or region.startswith("em_")
            or currency in em_currencies
        )
        if is_em:
            em_positions.append(
                {
                    "symbol": position["symbol"],
                    "weight_pct": round(position["weight_pct"], 4),
                    "currency": currency or None,
                    "region": region or None,
                }
            )
    em_exposure_pct = sum(float(item["weight_pct"]) for item in em_positions)
    if market_conditions.get("usd_direction") == "strengthening" and em_positions:
        requires_reassessment = True
        detail = "; ".join(
            f"{item['symbol']} {fmt_number(item['weight_pct'])}% "
            f"(currency={item['currency'] or 'unknown'}, region={item['region'] or 'unknown'})"
            for item in em_positions
        )
        findings.append(
            make_finding(
                "RISK",
                "MAJOR",
                "USD_EM_CURRENCY_RISK",
                "Emerging-market exposure faces a strengthening USD.",
                f"USD direction is strengthening; EM exposure: {detail}.",
                "Emerging-market and local-currency positions may face currency and capital-flow pressure.",
                "Assess currency risk, review EM exposure, and consider hedging or reducing exposure.",
                rule_id="DR004",
                requires_human_approval=True,
            )
        )

    stale_rejected = bool(context.get("stale") and stale_blocks)
    if context.get("stale") or context.get("data_degraded"):
        requires_reassessment = True
    insufficient_data = bool(context.get("critical_missing")) or not portfolio_complete

    risk_budget_pct = float(sizing_cfg.get("risk_budget_per_position_pct", 1.0))
    default_stop_pct = float(sizing_cfg.get("default_stop_loss_pct", 8.0))
    target_vol = float(sizing_cfg.get("target_volatility", 0.15))
    high_vol_threshold = float(sizing_cfg.get("high_volatility_threshold", 0.25))
    conservative_mult = float(sizing_cfg.get("conservative_sizing_multiplier", 0.5))
    regime_unclear = bool(context.get("regime_unclear"))
    regime_factor = conservative_mult if regime_unclear else 1.0

    attractive_records = [
        record for record in asset_records if record["classification"] in ATTRACTIVE_CLASSES
    ]
    no_attractive = not attractive_records

    for record in asset_records:
        classification = record["classification"]
        if classification not in ATTRACTIVE_CLASSES:
            if classification in UNATTRACTIVE_CLASSES and portfolio_complete:
                existing = exposures["single_asset_pct"].get(record["symbol"], 0.0)
                if existing > tolerance:
                    proposed_actions.append(
                        {
                            "action": "REVIEW_REDUCTION",
                            "asset": record["asset"],
                            "symbol": record["symbol"],
                            "asset_class": record["asset_class"],
                            "attractiveness_score": record["attractiveness_score"],
                            "classification": classification,
                            "existing_exposure_pct": round(existing, 4),
                            "base_size_pct": 0.0,
                            "risk_adjusted_size_pct": 0.0,
                            "proposed_size_pct": 0.0,
                            "sizing_basis": {},
                            "applied_constraints": [],
                            "risk_status": "NOT_APPLICABLE",
                            "reason": "Existing exposure to an unattractive asset; review for reduction.",
                        }
                    )
            continue

        stop_loss_pct = (
            record["stop_loss_distance"] * 100.0
            if record["stop_loss_distance"] is not None
            else default_stop_pct
        )
        base_size_pct = risk_budget_pct / stop_loss_pct * 100.0
        attractiveness_factor = position_size_factor(classification, config)

        volatility_scalar = 1.0
        volatility = record["volatility"]
        if volatility is not None:
            if volatility > target_vol:
                volatility_scalar = min(1.0, target_vol / volatility)
            if volatility > high_vol_threshold:
                findings.append(
                    make_finding(
                        "POSITION_SIZING",
                        "INFO",
                        "HIGH_VOLATILITY_SIZING_REDUCED",
                        f"High volatility for '{record['asset']}' requires recalibrated position sizing.",
                        f"Volatility {fmt_number(volatility)} exceeds threshold {fmt_number(high_vol_threshold)}; "
                        f"target volatility {fmt_number(target_vol)}; sizing scalar {fmt_number(volatility_scalar)}.",
                        "Position size is recalculated to keep the volatility contribution within target.",
                        "Use the recalculated position size and re-run if volatility changes materially.",
                        rule_id="DR006",
                    )
                )

        risk_adjusted_size_pct = (
            base_size_pct * attractiveness_factor * volatility_scalar * regime_factor
        )

        available_constraints: list[tuple[str, float]] = []
        if portfolio_complete:
            if single_limit is not None:
                existing = exposures["single_asset_pct"].get(record["symbol"], 0.0)
                available_constraints.append(
                    (f"single_asset_capacity:{record['symbol']}", single_limit - existing)
                )
            if equity_limit is not None and _normalize_class(record["asset_class"]) == "equity":
                available_constraints.append(
                    ("equity_capacity", equity_limit - exposures["equity_pct"])
                )
            if sector_limit is not None and record["sector"]:
                sector_key = record["sector"].lower()
                existing = exposures["sector_pct"].get(sector_key, 0.0)
                available_constraints.append(
                    (f"sector_capacity:{sector_key}", sector_limit - existing)
                )
            if currency_limit is not None and record["currency"]:
                currency_key = record["currency"].upper()
                existing = exposures["currency_pct"].get(currency_key, 0.0)
                available_constraints.append(
                    (f"currency_capacity:{currency_key}", currency_limit - existing)
                )

        applied_constraints: list[str] = []
        if not portfolio_complete:
            risk_status = "INSUFFICIENT_DATA"
            final_size_pct = 0.0
            applied_constraints.append("portfolio_data_incomplete")
        elif hard_breach:
            risk_status = "REJECTED"
            final_size_pct = 0.0
            applied_constraints.append("hard_risk_limit_breach")
        elif no_increase_allowed:
            risk_status = "REJECTED"
            final_size_pct = 0.0
            applied_constraints.append("insufficient_risk_budget")
        else:
            zero_caps = [
                name for name, available in available_constraints if available <= tolerance
            ]
            if zero_caps:
                risk_status = "REJECTED"
                final_size_pct = 0.0
                applied_constraints.extend(zero_caps)
                requires_reassessment = True
                findings.append(
                    make_finding(
                        "POSITION_SIZING",
                        "MAJOR",
                        "INSUFFICIENT_RISK_BUDGET",
                        f"No exposure capacity remains to increase '{record['asset']}'.",
                        "Capacity exhausted for: "
                        + ", ".join(zero_caps)
                        + f"; risk-adjusted requested size {fmt_number(risk_adjusted_size_pct)}%.",
                        "Increasing exposure would breach or exhaust the configured risk budget.",
                        "Do not increase exposure; hold the current position or rebalance first.",
                        rule_id="DR008",
                        requires_human_approval=True,
                    )
                )
            else:
                final_size_pct = risk_adjusted_size_pct
                for name, available in available_constraints:
                    if available < final_size_pct - tolerance:
                        final_size_pct = available
                        applied_constraints.append(f"{name}={fmt_number(available)}%")
                if applied_constraints:
                    risk_status = "APPROVED_WITH_REDUCED_EXPOSURE"
                    reduced_exposure = True
                    findings.append(
                        make_finding(
                            "POSITION_SIZING",
                            "MINOR",
                            "POSITION_SIZE_REDUCED",
                            f"Proposed position size for '{record['asset']}' was reduced.",
                            f"Risk-adjusted size {fmt_number(risk_adjusted_size_pct)}% reduced to {fmt_number(final_size_pct)}% "
                            f"by constraints: {', '.join(applied_constraints)}.",
                            "The position is smaller than the risk-budget sizing to respect exposure limits.",
                            "Review concentration limits before requesting a larger position.",
                            rule_id="DR008",
                        )
                    )
                else:
                    risk_status = "APPROVED"
                    final_size_pct = risk_adjusted_size_pct

        proposed_actions.append(
            {
                "action": "PROPOSED_INCREASE",
                "asset": record["asset"],
                "symbol": record["symbol"],
                "asset_class": record["asset_class"],
                "attractiveness_score": record["attractiveness_score"],
                "classification": classification,
                "base_size_pct": round(base_size_pct, 4),
                "risk_adjusted_size_pct": round(risk_adjusted_size_pct, 4),
                "proposed_size_pct": round(final_size_pct, 4) if final_size_pct > 0 else 0.0,
                "sizing_basis": {
                    "risk_budget_per_position_pct": risk_budget_pct,
                    "stop_loss_pct": round(stop_loss_pct, 4),
                    "attractiveness_factor": round(attractiveness_factor, 4),
                    "volatility_scalar": round(volatility_scalar, 4),
                    "conservative_regime_factor": round(regime_factor, 4),
                },
                "applied_constraints": applied_constraints,
                "risk_status": risk_status,
            }
        )

    if no_attractive:
        highest = asset_records[0]["attractiveness_score"] if asset_records else None
        evidence = (
            f"Highest attractiveness score {fmt_number(highest)} is below +{fmt_number(attract_min)}."
            if highest is not None
            else "No complete asset attractiveness scores are available."
        )
        findings.append(
            make_finding(
                "DECISION_LOGIC",
                "INFO",
                "NO_ATTRACTIVE_OPPORTUNITY",
                "No asset meets the attractive threshold.",
                evidence,
                "No increase in exposure is justified by the available evidence.",
                "Hold existing positions or allocate to cash; no action is a legitimate decision.",
                rule_id="DR010",
            )
        )
        proposed_actions.append(
            {
                "action": "HOLD_OR_CASH",
                "asset": "CASH",
                "symbol": "CASH",
                "asset_class": "cash",
                "attractiveness_score": None,
                "classification": "NOT_APPLICABLE",
                "base_size_pct": 0.0,
                "risk_adjusted_size_pct": 0.0,
                "proposed_size_pct": 0.0,
                "sizing_basis": {},
                "applied_constraints": [],
                "risk_status": "NOT_APPLICABLE",
                "reason": "No asset meets the attractiveness threshold; holding or cash is a legitimate decision.",
            }
        )

    if insufficient_data:
        gate = "INSUFFICIENT_DATA"
    elif hard_breach or stale_rejected:
        gate = "REJECTED"
    elif requires_reassessment:
        gate = "REQUIRES_REASSESSMENT"
    elif reduced_exposure:
        gate = "APPROVED_WITH_REDUCED_EXPOSURE"
    else:
        gate = "APPROVED"

    portfolio_specific_approval = portfolio_complete and gate in (
        "APPROVED",
        "APPROVED_WITH_REDUCED_EXPOSURE",
    )
    require_human_approval = bool(controls.get("require_human_approval", True))

    portfolio_assessment = {
        "portfolio_specific_approval": portfolio_specific_approval,
        "currency": portfolio_raw.get("currency")
        if isinstance(portfolio_raw, dict) and isinstance(portfolio_raw.get("currency"), str)
        else None,
        "total_value": total_value,
        "position_count": len(positions),
        "exposures_pct": {
            "gross": round(exposures["gross_pct"], 4),
            "equity": round(exposures["equity_pct"], 4),
            "by_asset_class": {
                key: round(value, 4)
                for key, value in sorted(exposures["asset_class_pct"].items())
            },
            "single_asset": {
                key: round(value, 4)
                for key, value in sorted(exposures["single_asset_pct"].items())
            },
            "by_sector": {
                key: round(value, 4) for key, value in sorted(exposures["sector_pct"].items())
            },
            "by_currency": {
                key: round(value, 4)
                for key, value in sorted(exposures["currency_pct"].items())
            },
            "emerging_markets": round(em_exposure_pct, 4),
        },
        "risk_metrics": {
            "drawdown_pct": round(drawdown_pct, 4) if drawdown_pct is not None else None,
            "max_pairwise_correlation": round(max_corr, 4) if max_corr is not None else None,
        },
        "limits_effective": {
            "max_single_asset_exposure_pct": limits.get("max_single_asset_exposure_pct"),
            "max_single_sector_exposure_pct": limits.get("max_single_sector_exposure_pct"),
            "max_equity_exposure_pct": limits.get("max_equity_exposure_pct"),
            "max_currency_exposure_pct": limits.get("max_currency_exposure_pct"),
            "max_portfolio_drawdown_pct": limits.get("max_portfolio_drawdown_pct"),
            "max_portfolio_correlation": limits.get("max_portfolio_correlation"),
            "max_gross_exposure_pct": max_gross,
            "allow_short_positions": allow_short,
            "allow_leverage": allow_leverage,
        },
    }

    risk_assessment = {
        "status": gate,
        "hard_limit_breaches": breaches,
        "limit_checks": checks,
        "risk_budget": {
            "drawdown_soft_threshold_pct": round(soft_ratio * drawdown_limit, 4)
            if drawdown_limit is not None
            else None,
            "no_increase_allowed": no_increase_allowed,
        },
        "position_sizing_method": {
            "risk_budget_per_position_pct": risk_budget_pct,
            "default_stop_loss_pct": default_stop_pct,
            "target_volatility": target_vol,
            "high_volatility_threshold": high_vol_threshold,
            "conservative_sizing_multiplier": conservative_mult,
            "capacity_basis": "per-proposal capacity versus existing portfolio exposures",
        },
        "stress_test_results": stress_results,
        "stress_testing_status": "PROVIDED" if stress_results else "P3_NOT_IMPLEMENTED",
    }

    return {
        "findings": findings,
        "proposed_actions": proposed_actions,
        "portfolio_assessment": portfolio_assessment,
        "risk_assessment": risk_assessment,
        "gate": gate,
        "no_attractive": no_attractive,
        "require_human_approval": require_human_approval,
        "flags": {
            "portfolio_complete": portfolio_complete,
            "hard_limit_breach": hard_breach,
            "requires_reassessment": requires_reassessment,
            "no_increase_allowed": no_increase_allowed,
            "reduced_exposure": reduced_exposure,
            "insufficient_data": insufficient_data,
        },
    }
