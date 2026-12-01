# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""Clinical rule, plausibility checks and risk grouping.

The scoring is INSPIRED BY NEWS2 (Royal College of Physicians, 2017) but is not NEWS2:
respiration rate, consciousness and supplemental oxygen are not measured, and the glucose and
high-blood-pressure bands are my own additions (see docs/assumptions.md, A2).
"""
from __future__ import annotations

import math

VITALS = ["heart_rate", "spo2", "systolic_bp", "diastolic_bp", "temperature", "glucose"]
LABELS = ["Normal", "Warning", "Critical"]
SEVERITY = {"Normal": 0, "Warning": 1, "Critical": 2}

# Values outside these ranges cannot come from a living patient: treat as a sensor fault (R9).
PLAUSIBLE = {
    "heart_rate": (25, 230),
    "spo2": (50, 100),
    "systolic_bp": (50, 260),
    "diastolic_bp": (25, 160),
    "temperature": (30.0, 43.0),
    "glucose": (1.0, 35.0),
}
UNITS = {"heart_rate": "bpm", "spo2": "%", "systolic_bp": "mmHg", "diastolic_bp": "mmHg",
         "temperature": "°C", "glucose": "mmol/L"}
NAMES = {"heart_rate": "Heart rate", "spo2": "SpO2", "systolic_bp": "Systolic BP",
         "diastolic_bp": "Diastolic BP", "temperature": "Temperature", "glucose": "Glucose"}


def missing(v) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v))


def points(vital: str, v, spo2_scale: int = 1) -> int:
    """Points for one vital (0 = fine, 3 = most worrying). Missing values score 0."""
    if missing(v):
        return 0
    if vital == "heart_rate":
        return 3 if v <= 40 else 1 if v <= 50 else 0 if v <= 90 else 1 if v <= 110 else 2 if v <= 130 else 3
    if vital == "spo2":
        if spo2_scale == 2:  # NEWS2 Scale 2: target 88-92% (e.g. COPD), patient on air
            return 3 if v <= 83 else 2 if v <= 85 else 1 if v <= 87 else 0
        return 3 if v <= 91 else 2 if v <= 93 else 1 if v <= 95 else 0
    if vital == "systolic_bp":
        if v >= 220:
            return 3
        if v >= 180:  # my addition: flags a hypertensive crisis earlier than NEWS2 does
            return 2
        return 3 if v <= 90 else 2 if v <= 100 else 1 if v <= 110 else 0
    if vital == "temperature":
        return 3 if v <= 35.0 else 1 if v <= 36.0 else 0 if v <= 38.0 else 1 if v <= 39.0 else 2
    if vital == "glucose":  # my own bands (mmol/L)
        return 3 if v < 3.0 else 2 if v < 4.0 else 0 if v <= 10.0 else 1 if v <= 15.0 else 2 if v <= 20.0 else 3
    return 0


def score(reading: dict, spo2_scale: int = 1) -> dict:
    """Points per vital for one reading."""
    return {v: points(v, reading.get(v), spo2_scale) for v in VITALS if v != "diastolic_bp"}


def classify(reading: dict, spo2_scale: int = 1) -> str:
    """Normal / Warning / Critical from the points rule."""
    pts = score(reading, spo2_scale)
    total = sum(pts.values())
    if total >= 5 or max(pts.values()) >= 3:
        return "Critical"
    if total >= 2:
        return "Warning"
    return "Normal"


def clean(reading: dict) -> tuple[dict, list[str]]:
    """Blank out impossible values. Returns (cleaned reading, list of faulty vitals)."""
    out, faults = dict(reading), []
    for v in VITALS:
        x = reading.get(v)
        if missing(x):
            out[v] = None
            continue
        lo, hi = PLAUSIBLE[v]
        if not lo <= x <= hi:
            out[v] = None
            faults.append(v)
    return out, faults


def risk_group(age: int, hypertension: bool, diabetes: bool, arrhythmia: bool, copd: bool,
               prior_admission: bool) -> tuple[str, int]:
    """R1: Low / Medium / High from a transparent points rule."""
    pts = int(hypertension) + int(diabetes) + int(arrhythmia) + int(copd) + int(prior_admission)
    pts += 2 if age >= 80 else 1 if age >= 65 else 0
    return ("High" if pts >= 4 else "Medium" if pts >= 2 else "Low"), pts


def threshold_status(reading: dict, limits: dict) -> tuple[str, list[str]]:
    """R10: status from this patient's own limits.

    limits = {vital: {"warn_low", "warn_high", "crit_low", "crit_high"}} (any may be None).
    """
    status, why = "Normal", []
    for v, lim in limits.items():
        x = reading.get(v)
        if missing(x):
            continue
        lo_c, hi_c, lo_w, hi_w = lim.get("crit_low"), lim.get("crit_high"), lim.get("warn_low"), lim.get("warn_high")
        if (lo_c is not None and x <= lo_c) or (hi_c is not None and x >= hi_c):
            status = "Critical"
            why.append(f"{NAMES[v]} {x:g} {UNITS[v]} is outside this patient's Critical limit")
        elif (lo_w is not None and x <= lo_w) or (hi_w is not None and x >= hi_w):
            if status == "Normal":
                status = "Warning"
            why.append(f"{NAMES[v]} {x:g} {UNITS[v]} is outside this patient's Warning limit")
    return status, why


def more_severe(a: str, b: str) -> str:
    return a if SEVERITY[a] >= SEVERITY[b] else b


def unusual(reading: dict) -> list[str]:
    """Vitals outside the textbook range (any points on the standard scale)."""
    return [v for v, pts in score(reading, spo2_scale=1).items() if pts > 0]


def alert_level(status: str, limit_status: str, reading: dict, personal: dict) -> str:
    """Hybrid of model and clinician (R10): "page" the clinician now, leave it for "review", or "none".

    personal = {vital: (low, high)} for the limits a clinician set for THIS patient (either end may be None).
      - a limit is broken                                         -> page (the clinician asked for it)
      - Critical, and every unusual vital is inside a personal range -> review (unusual, but normal FOR THEM)
      - Critical, anything else                                   -> page
    A personal range can turn a page into a review. It can never silence a broken limit.
    """
    if limit_status == "Critical":
        return "page"
    if status != "Critical":
        return "none"
    odd = [v for v in unusual(reading) if not missing(reading.get(v))]

    def inside(v):
        lo, hi = personal[v]
        return (lo is None or reading[v] > lo) and (hi is None or reading[v] < hi)

    if odd and all(v in personal and inside(v) for v in odd):
        return "review"
    return "page"
