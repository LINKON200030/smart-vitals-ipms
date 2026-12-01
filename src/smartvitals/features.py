# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""Turn a patient's recent readings into model inputs. The SAME code runs in training and in the API."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import rules

WINDOW = 60          # readings kept as context (about one hour)
RISK_LEVEL = {"Low": 0, "Medium": 1, "High": 2}
STATIC = ["risk_level", "diabetes", "spo2_scale", "has_glucose"]
NOW = STATIC + rules.VITALS
TREND = NOW + [f"{v}_{k}" for v in rules.VITALS for k in ("mean5", "mean15", "std15", "vs_base")] + ["missing15"]


def clean_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Impossible values become missing (same ranges as rules.clean)."""
    out = df.copy()
    for v in rules.VITALS:
        x = pd.to_numeric(out[v], errors="coerce")
        lo, hi = rules.PLAUSIBLE[v]
        out[v] = x.where((x >= lo) & (x <= hi))
    return out


def build(df: pd.DataFrame, risk_group: str, diabetes: bool, spo2_scale: int) -> pd.DataFrame:
    """Features for ONE patient's readings, oldest first. Returns one row per reading."""
    df = clean_frame(df)
    f = pd.DataFrame(index=df.index)
    f["risk_level"] = RISK_LEVEL[risk_group]
    f["diabetes"] = int(diabetes)
    f["spo2_scale"] = spo2_scale
    f["has_glucose"] = df["glucose"].notna().astype(int)
    for v in rules.VITALS:
        x = df[v].astype(float)
        f[v] = x
        f[f"{v}_mean5"] = x.rolling(5, min_periods=1).mean()
        f[f"{v}_mean15"] = x.rolling(15, min_periods=1).mean()
        f[f"{v}_std15"] = x.rolling(15, min_periods=3).std()
        f[f"{v}_vs_base"] = f[f"{v}_mean5"] - x.rolling(WINDOW, min_periods=1).median()
    core = [v for v in rules.VITALS if v != "glucose"]
    f["missing15"] = df[core].isna().sum(axis=1).rolling(15, min_periods=1).sum()
    return f[TREND]


def build_dataset(data: pd.DataFrame) -> pd.DataFrame:
    """Features for the whole simulated dataset (one patient at a time)."""
    parts = []
    for _, g in data.groupby("patient_id", sort=False):
        g = g.sort_values("minute")
        first = g.iloc[0]
        parts.append(build(g, first["risk_group"], bool(first["diabetes"]), int(first["spo2_scale"])))
    return pd.concat(parts).loc[data.index]


def latest(readings: list[dict], risk_group: str, diabetes: bool, spo2_scale: int) -> pd.DataFrame:
    """Features for the newest reading, given the patient's last WINDOW readings (oldest first)."""
    df = pd.DataFrame(readings, columns=rules.VITALS).astype(float)
    return build(df.tail(WINDOW).reset_index(drop=True), risk_group, diabetes, spo2_scale).tail(1)


def stuck(readings: list[dict], vital: str, n: int = 10) -> bool:
    """True when a sensor has sent exactly the same value n times in a row (frozen sensor, R9)."""
    vals = [r.get(vital) for r in readings[-n:]]
    return len(vals) == n and all(not rules.missing(v) for v in vals) and len(set(vals)) == 1 and vital != "temperature"


def absent(readings: list[dict], vital: str, n: int = 10) -> bool:
    """True when a vital has been missing from the last n readings in a row (silent failure made loud)."""
    vals = [r.get(vital) for r in readings[-n:]]
    return len(vals) == n and all(rules.missing(v) for v in vals)


def with_gaps(times: list, values: list, max_gap_s: float = 150.0) -> tuple[list, list]:
    """Chart rule: never join the dots across missing data. Inserts a break where readings are far apart."""
    t_out, v_out = [], []
    for i, (t, v) in enumerate(zip(times, values)):
        if i and (t - times[i - 1]).total_seconds() > max_gap_s:
            t_out.append(times[i - 1] + (t - times[i - 1]) / 2)
            v_out.append(None)
        t_out.append(t)
        v_out.append(v)
    return t_out, v_out


def as_array(f: pd.DataFrame, cols: list[str]) -> np.ndarray:
    return f[cols].to_numpy(dtype=float)
