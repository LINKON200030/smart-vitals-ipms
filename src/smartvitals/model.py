# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""Load the trained model and classify the newest reading, with the top reasons (SHAP)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np

from . import features, rules

MODELS = Path(__file__).resolve().parents[2] / "models"


@lru_cache(maxsize=1)
def _bundle():
    b = joblib.load(MODELS / "model.joblib")
    try:
        import shap
        b["explainer"] = shap.TreeExplainer(b["model"])
    except Exception:           # SHAP missing or incompatible: fall back to rule-based reasons
        b["explainer"] = None
    return b


def _reasons(b, f, window: list[dict], spo2_scale: int) -> list[str]:
    """Top 3 vitals pushing this reading towards Critical, in plain English."""
    latest = window[-1]
    weight = {}
    if b["explainer"] is not None:
        sv = np.asarray(b["explainer"].shap_values(f))
        contrib = sv[0, :, 2] if sv.ndim == 3 else sv[2][0]
        for name, c in zip(b["features"], contrib):
            vital = next((v for v in rules.VITALS if name == v or name.startswith(v + "_")), None)
            if vital and c > 0:
                weight[vital] = weight.get(vital, 0.0) + float(c)
    else:
        weight = {v: float(p) for v, p in rules.score(latest, spo2_scale).items() if p > 0}
    out = []
    for vital in sorted(weight, key=weight.get, reverse=True)[:3]:
        now, avg = latest.get(vital), f[f"{vital}_mean15"].iloc[0]
        base_gap = f[f"{vital}_vs_base"].iloc[0]
        trend = "" if np.isnan(base_gap) or abs(base_gap) < 1e-9 else (" and rising" if base_gap > 0 else " and falling")
        value = "no reading" if rules.missing(now) else f"{now:g} {rules.UNITS[vital]}"
        out.append(f"{rules.NAMES[vital]} {value} (15-min average {avg:.1f}{trend})")
    return out


def predict(window: list[dict], patient: dict) -> dict:
    """window = the patient's recent readings, oldest first; the last one is classified."""
    b = _bundle()
    f = features.latest(window, patient["risk_group"], bool(patient["diabetes"]), int(patient["spo2_scale"]))
    proba = b["model"].predict_proba(f[b["features"]])[0]
    if proba[2] >= b["threshold"]:
        status = "Critical"
    else:
        status = "Warning" if proba[1] >= proba[0] else "Normal"
    reasons = _reasons(b, f, window, int(patient["spo2_scale"])) if status != "Normal" else []
    return {"status": status, "confidence": round(float(proba[rules.LABELS.index(status)]), 3),
            "probabilities": {l: round(float(p), 3) for l, p in zip(rules.LABELS, proba)}, "reasons": reasons}


@lru_cache(maxsize=1)
def _edge():
    return joblib.load(MODELS / "edge_tree.joblib")


def edge_critical(reading: dict, patient: dict) -> bool:
    """The tiny tree that runs on the phone: is this single reading Critical?"""
    e = _edge()
    row = {"risk_level": features.RISK_LEVEL[patient["risk_group"]], "diabetes": int(patient["diabetes"]),
           "spo2_scale": int(patient["spo2_scale"]), "has_glucose": int(not rules.missing(reading.get("glucose")))}
    row.update({v: (np.nan if rules.missing(reading.get(v)) else float(reading[v])) for v in rules.VITALS})
    import pandas as pd
    return bool(e["model"].predict(pd.DataFrame([row])[e["features"]])[0])
