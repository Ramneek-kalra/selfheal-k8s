"""Deterministic guardrails. These run in code, after the model steps, and cannot be overridden by model output."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Optional

from .prompts import ALLOWED_POINTERS, FAULT_CLASSES


@dataclass
class Gate:
    ok: bool
    reason: str = ""


def kill_switch_present(path: str) -> bool:
    return os.path.exists(path)


def check_fault_class(fault_class: str) -> Gate:
    if fault_class not in FAULT_CLASSES:
        return Gate(False, f"fault_class '{fault_class}' is not a known class")
    return Gate(True)


def check_namespace(namespace: str, labels: dict, allowed: list, forbidden_labels: dict, apply: bool) -> Gate:
    """Reads are allowed anywhere. Changes need an allow-listed namespace without forbidden labels."""
    if not apply:
        return Gate(True)
    if namespace not in allowed:
        return Gate(False, f"namespace '{namespace}' is not in allowed_namespaces")
    for key, value in forbidden_labels.items():
        if labels.get(key) == value:
            return Gate(False, f"namespace '{namespace}' has forbidden label {key}={value}")
    return Gate(True)


def check_change(change: Optional[dict], current_value: Optional[str]) -> Gate:
    if not change or "path" not in change or "value" not in change:
        return Gate(False, "planner gave no change object")
    if change["path"] not in ALLOWED_POINTERS:
        return Gate(False, f"change path '{change['path']}' is not allowed")
    if current_value is not None and str(current_value) == str(change["value"]):
        return Gate(False, "change equals the current value (no-op)")
    return Gate(True)


def _quantity_to_mi(value: str) -> Optional[float]:
    """Convert a Kubernetes memory quantity to Mi. Supports Mi and Gi, the common cases."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(Mi|Gi)", str(value).strip())
    if not m:
        return None
    number, unit = float(m.group(1)), m.group(2)
    return number * 1024 if unit == "Gi" else number


def check_memory_bound(current: str, new: str, max_increase_pct: int) -> Gate:
    cur, nxt = _quantity_to_mi(current), _quantity_to_mi(new)
    if cur is None or nxt is None:
        return Gate(False, "memory value is not a parseable Mi or Gi quantity")
    if nxt > cur * (1 + max_increase_pct / 100):
        return Gate(False, f"memory increase above {max_increase_pct}%")
    return Gate(True)


def check_probe_bound(current: str, new: str, max_multiplier: int) -> Gate:
    try:
        cur, nxt = float(current), float(new)
    except (TypeError, ValueError):
        return Gate(False, "probe timeout is not numeric")
    if cur <= 0 or nxt > cur * max_multiplier:
        return Gate(False, f"probe timeout above {max_multiplier}x")
    return Gate(True)


def check_rollback_target(change: dict, rollback_target: Optional[str], history: set) -> Gate:
    if rollback_target is None:
        return Gate(True)
    if rollback_target not in history:
        return Gate(False, "rollback target is not in rollout history")
    return Gate(True)
