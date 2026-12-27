from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from .errors import ConfigError, InputError

CONFIG_FILES = {
    "rules": "decision-rules.yaml",
    "scoring": "scoring-weights.yaml",
    "risk": "risk-rules.yaml",
    "portfolio": "portfolio-config.yaml",
}

REQUIRED_WEIGHT_KEYS = (
    "macro_fundamentals",
    "liquidity_conditions",
    "bond_market_signals",
    "equity_fundamentals",
    "technical_signals",
    "valuation_relative_attractiveness",
)

DEFAULT_CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ConfigError(f"Missing config file: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"Failed to read config file {path}: {exc}") from exc
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError(f"Config file must contain a mapping: {path}")
    return data


def _validate_scoring(scoring: dict[str, Any]) -> None:
    weights = scoring.get("weights")
    if not isinstance(weights, dict):
        raise ConfigError("scoring-weights.yaml must define a 'weights' mapping")
    missing = [key for key in REQUIRED_WEIGHT_KEYS if key not in weights]
    if missing:
        raise ConfigError(f"Missing scoring weights: {', '.join(missing)}")

    total = 0.0
    for key in REQUIRED_WEIGHT_KEYS:
        try:
            value = float(weights[key])
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"Scoring weight for '{key}' must be numeric") from exc
        if value < 0:
            raise ConfigError(f"Scoring weight for '{key}' must be non-negative")
        total += value
    if total <= 0:
        raise ConfigError("Scoring weights must sum to a positive value")

    bands = scoring.get("attractiveness_bands")
    if not isinstance(bands, dict):
        raise ConfigError("scoring-weights.yaml must define 'attractiveness_bands'")
    band_keys = (
        "strongly_attractive_min",
        "attractive_min",
        "unattractive_max",
        "strongly_unattractive_max",
    )
    for key in band_keys:
        if key not in bands:
            raise ConfigError(f"Missing attractiveness band threshold: {key}")
        try:
            float(bands[key])
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"Attractiveness band '{key}' must be numeric") from exc


def _validate_rules(rules: dict[str, Any]) -> None:
    schema = rules.get("schema")
    if not isinstance(schema, dict):
        raise ConfigError("decision-rules.yaml must define a 'schema' mapping")
    for key in ("required_fields", "required_specialist_agents", "required_asset_components"):
        value = schema.get(key)
        if not isinstance(value, list) or not value:
            raise ConfigError(f"decision-rules.yaml schema.{key} must be a non-empty list")
    unknown = [
        component
        for component in schema["required_asset_components"]
        if component not in REQUIRED_WEIGHT_KEYS
    ]
    if unknown:
        raise ConfigError(
            f"decision-rules.yaml references unknown asset components: {', '.join(unknown)}"
        )


def _validate_risk(risk: dict[str, Any]) -> None:
    sizing = risk.get("sizing")
    if not isinstance(sizing, dict):
        raise ConfigError("risk-rules.yaml must define a 'sizing' mapping")
    for key in (
        "risk_budget_per_position_pct",
        "default_stop_loss_pct",
        "target_volatility",
        "high_volatility_threshold",
        "conservative_sizing_multiplier",
    ):
        value = sizing.get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
            raise ConfigError(f"risk-rules.yaml sizing.{key} must be a positive number")


def _validate_portfolio(portfolio: dict[str, Any]) -> None:
    controls = portfolio.get("risk_controls")
    if not isinstance(controls, dict):
        raise ConfigError("portfolio-config.yaml must define a 'risk_controls' mapping")
    for key, value in controls.items():
        if not key.endswith("_pct") and key != "max_portfolio_correlation":
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(f"portfolio-config.yaml risk_controls.{key} must be numeric")
        if value < 0:
            raise ConfigError(f"portfolio-config.yaml risk_controls.{key} must be non-negative")


def load_config(config_dir: str | Path | None = None) -> dict[str, Any]:
    base = Path(config_dir) if config_dir is not None else DEFAULT_CONFIG_DIR
    config: dict[str, Any] = {}
    versions: dict[str, str] = {}
    for key, filename in CONFIG_FILES.items():
        data = _load_yaml(base / filename)
        config[key] = data
        versions[key] = str(data.get("version", "unknown"))

    _validate_scoring(config["scoring"])
    _validate_rules(config["rules"])
    _validate_risk(config["risk"])
    _validate_portfolio(config["portfolio"])

    config["versions"] = versions
    return config


def load_input(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as exc:
        raise InputError(f"Cannot read decision input file {source}: {exc}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise InputError(f"Decision input file is not valid JSON ({source}): {exc}") from exc
    if not isinstance(data, dict):
        raise InputError("Decision input must be a JSON object")
    return data
