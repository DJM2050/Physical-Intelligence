"""Configurable, fail-closed quality gates for offline detector reports."""
from __future__ import annotations

import math
from typing import Any

from .vision_eval import VisionEvaluationReport


_GLOBAL_METRICS = {
    "minimum_micro_precision": ("micro_precision", "micro_precision"),
    "minimum_micro_recall": ("micro_recall", "micro_recall"),
    "minimum_macro_average_precision": ("macro_average_precision", "macro_average_precision"),
}
_CLASS_METRICS = {
    "minimum_precision": "precision",
    "minimum_recall": "recall",
    "minimum_f1": "f1",
    "minimum_average_precision": "average_precision",
}


def _threshold(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"{field} must be a finite number")
    number = float(value)
    if not 0.0 <= number <= 1.0:
        raise ValueError(f"{field} must be between 0 and 1")
    return number


def validate_gate_config(config: Any) -> dict[str, Any]:
    if not isinstance(config, dict):
        raise ValueError("gate config must be a JSON object")
    allowed = {
        "schema_version",
        "minimum_micro_precision",
        "minimum_micro_recall",
        "minimum_macro_average_precision",
        "minimum_support_per_class",
        "per_class",
    }
    unknown = set(config) - allowed
    if unknown:
        raise ValueError(f"gate config contains unknown keys: {sorted(unknown)}")
    if config.get("schema_version") != 1 or type(config.get("schema_version")) is not int:
        raise ValueError("gate schema_version must be integer 1")
    normalized: dict[str, Any] = {"schema_version": 1}
    constraints = 0
    for field in _GLOBAL_METRICS:
        if field in config:
            normalized[field] = _threshold(config[field], field)
            constraints += 1
    if "minimum_support_per_class" in config:
        value = config["minimum_support_per_class"]
        if type(value) is not int or not 1 <= value <= 100_000:
            raise ValueError("minimum_support_per_class must be an integer from 1 to 100000")
        normalized["minimum_support_per_class"] = value
        constraints += 1
    if "per_class" in config:
        per_class = config["per_class"]
        if not isinstance(per_class, dict) or not 1 <= len(per_class) <= 50:
            raise ValueError("per_class must contain between 1 and 50 class requirements")
        normalized_classes: dict[str, dict[str, Any]] = {}
        for label, rules in per_class.items():
            if not isinstance(label, str) or not label.strip() or len(label) > 96:
                raise ValueError("per_class labels must be non-empty strings up to 96 characters")
            if not isinstance(rules, dict) or not rules:
                raise ValueError(f"per_class[{label}] must contain at least one metric requirement")
            unknown_rules = set(rules) - set(_CLASS_METRICS) - {"minimum_support"}
            if unknown_rules:
                raise ValueError(f"per_class[{label}] contains unknown keys: {sorted(unknown_rules)}")
            normalized_label = label.strip()
            if normalized_label in normalized_classes:
                raise ValueError("per_class labels must be unique after whitespace normalization")
            normalized_rules: dict[str, Any] = {}
            for field in _CLASS_METRICS:
                if field in rules:
                    normalized_rules[field] = _threshold(rules[field], f"per_class[{label}].{field}")
                    constraints += 1
            if "minimum_support" in rules:
                support = rules["minimum_support"]
                if type(support) is not int or not 1 <= support <= 100_000:
                    raise ValueError(f"per_class[{label}].minimum_support must be from 1 to 100000")
                normalized_rules["minimum_support"] = support
                constraints += 1
            normalized_classes[normalized_label] = normalized_rules
        normalized["per_class"] = normalized_classes
    if constraints == 0:
        raise ValueError("gate config must specify at least one measurable constraint")
    return normalized


def apply_evaluation_gate(report: VisionEvaluationReport, config: Any) -> dict[str, Any]:
    """Evaluate all configured minimums; absent/unavailable metrics fail closed."""
    normalized = validate_gate_config(config)
    results: list[dict[str, Any]] = []

    def check(scope: str, metric: str, minimum: float | int, observed: float | int | None) -> None:
        passed = observed is not None and observed >= minimum
        results.append({
            "scope": scope,
            "metric": metric,
            "minimum": minimum,
            "observed": observed,
            "passed": passed,
        })

    for field, (metric, attr) in _GLOBAL_METRICS.items():
        if field in normalized:
            check("global", metric, normalized[field], getattr(report, attr))

    if "minimum_support_per_class" in normalized:
        if not report.per_class:
            check("dataset", "class_support", normalized["minimum_support_per_class"], 0)
        else:
            for item in report.per_class:
                check(item.label, "support", normalized["minimum_support_per_class"], item.support)

    classes = {item.label: item for item in report.per_class}
    for label, rules in normalized.get("per_class", {}).items():
        item = classes.get(label)
        for field, metric in _CLASS_METRICS.items():
            if field in rules:
                check(label, metric, rules[field], getattr(item, metric) if item else None)
        if "minimum_support" in rules:
            check(label, "support", rules["minimum_support"], item.support if item else None)

    failures = [result for result in results if not result["passed"]]
    return {
        "schema_version": 1,
        "gate_passed": not failures,
        "constraints_checked": len(results),
        "failure_count": len(failures),
        "results": results,
        "interpretation": (
            "This gate evaluates configured numerical thresholds only. A pass does not authorize "
            "model deployment or establish field generalization, safety or regulatory acceptance."
        ),
    }
