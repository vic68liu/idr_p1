from __future__ import annotations

from typing import Any

from .loader import REQUIRED_WEIGHT_KEYS

COMPONENT_KEYS = REQUIRED_WEIGHT_KEYS
CLASSIFICATIONS = (
    "STRONGLY_ATTRACTIVE",
    "ATTRACTIVE",
    "NEUTRAL",
    "UNATTRACTIVE",
    "STRONGLY_UNATTRACTIVE",
)


def normalized_weights(config: dict[str, Any]) -> dict[str, float]:
    scoring = config.get("scoring") or {}
    raw = scoring.get("weights") or {}
    weights: dict[str, float] = {}
    for key in COMPONENT_KEYS:
        weights[key] = float(raw.get(key, 0.0))
    total = sum(weights.values())
    if total <= 0:
        raise ValueError("Total scoring weight must be positive")
    return {key: value / total for key, value in weights.items()}


def classify_score(score: float, config: dict[str, Any]) -> str:
    bands = (config.get("scoring") or {}).get("attractiveness_bands") or {}
    strongly_attractive = float(bands.get("strongly_attractive_min", 60))
    attractive = float(bands.get("attractive_min", 30))
    unattractive = float(bands.get("unattractive_max", -30))
    strongly_unattractive = float(bands.get("strongly_unattractive_max", -60))

    if score >= strongly_attractive:
        return "STRONGLY_ATTRACTIVE"
    if score >= attractive:
        return "ATTRACTIVE"
    if score <= strongly_unattractive:
        return "STRONGLY_UNATTRACTIVE"
    if score <= unattractive:
        return "UNATTRACTIVE"
    return "NEUTRAL"


def compute_attractiveness(
    components: dict[str, float],
    config: dict[str, Any],
) -> tuple[float, dict[str, float]]:
    weights = normalized_weights(config)
    contributions = {
        key: round(weights[key] * float(components[key]), 6) for key in COMPONENT_KEYS
    }
    score = round(sum(weights[key] * float(components[key]) for key in COMPONENT_KEYS), 2)
    return score, contributions


def position_size_factor(classification: str, config: dict[str, Any]) -> float:
    scoring = config.get("scoring") or {}
    factors = scoring.get("position_size_factors") or {}
    value = factors.get(classification, 0.0)
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return 0.0
