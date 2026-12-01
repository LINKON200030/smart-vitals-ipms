# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""The contract at the phone -> cloud seam, and the adapter for known changes (Week 9).

Contract (docs/api.md): field names, types and UNITS of one reading. Glucose is in mmol/L.
"App 2.0" drifted from it: it sends "SpO2" instead of "spo2", and glucose in mg/dL with a glucose_unit field.

Three ways to meet a message (config.SEAM):
  tolerant  ignore what is not known           -> silent failures (a renamed vital looks "missing")
  strict    reject anything outside the contract -> loud, but the patient goes unmonitored
  adapter   translate the changes we know about, THEN check strictly   (the default)
"""
from __future__ import annotations

from . import rules

REQUIRED = ("msg_id", "patient_id", "sensor_time")
OPTIONAL = ("glucose_unit", "app_version", "edge_alert")
KNOWN = set(REQUIRED) | set(OPTIONAL) | set(rules.VITALS)
MG_DL_PER_MMOL_L = 18.0
RENAMED = {"SpO2": "spo2"}          # app 2.0 "tidied" the label


def schema_problems(msg: dict) -> list[str]:
    """Everything about this message that breaks the contract (empty list = it fits)."""
    if not isinstance(msg, dict):
        return ["the message is not a JSON object"]
    problems = [f"{k} is not in the contract" for k in msg if k not in KNOWN]
    problems += [f"{k} is required" for k in REQUIRED if not msg.get(k)]
    for v in rules.VITALS:
        x = msg.get(v)
        if x is not None and (isinstance(x, bool) or not isinstance(x, (int, float))):
            problems.append(f"{v} must be a number or empty")
    unit = msg.get("glucose_unit", "mmol/L")
    if unit != "mmol/L":
        problems.append(f"glucose_unit {unit!r}: the contract is mmol/L")
    return problems


def to_mmol_l(value, unit: str):
    """Convert glucose using the unit the phone STATED. Never guess a unit from the size of a number."""
    if value is None or unit == "mmol/L":
        return value
    if unit == "mg/dL":
        return round(value / MG_DL_PER_MMOL_L, 1)
    raise ValueError(f"unknown glucose unit {unit!r}")


def adapt(msg: dict) -> tuple[dict, list[str]]:
    """Translate the changes we know about. Returns (message in contract shape, what was changed)."""
    out, changed = dict(msg), []
    for new, old in RENAMED.items():
        if new in out and old not in out:
            out[old] = out.pop(new)
            changed.append(f"{new} renamed to {old}")
    unit = out.get("glucose_unit", "mmol/L")
    if unit == "mg/dL":
        out["glucose"] = to_mmol_l(out.get("glucose"), unit)
        out["glucose_unit"] = "mmol/L"
        changed.append("glucose converted from mg/dL to mmol/L")
    return out, changed


def receive(msg: dict, mode: str) -> tuple[dict | None, list[str], list[str]]:
    """Apply one seam design. Returns (message to process or None if rejected, problems, adaptations)."""
    if mode == "tolerant":
        missing = [f"{k} is required" for k in REQUIRED if not (isinstance(msg, dict) and msg.get(k))]
        return (None, missing, []) if missing else (msg, [], [])
    changed: list[str] = []
    if mode == "adapter" and isinstance(msg, dict):
        msg, changed = adapt(msg)
    problems = schema_problems(msg)
    return (None, problems, changed) if problems else (msg, [], changed)


def as_app_2(msg: dict) -> dict:
    """What a phone on "app 2.0" sends (used by the simulator to create the seam fault on purpose)."""
    out = dict(msg)
    out["SpO2"] = out.pop("spo2", None)
    if out.get("glucose") is not None:
        out["glucose"] = round(out["glucose"] * MG_DL_PER_MMOL_L)
    out["glucose_unit"] = "mg/dL"
    out["app_version"] = "2.0"
    return out
