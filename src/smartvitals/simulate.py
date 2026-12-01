# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""Synthetic patients and their vital signs (R1, R2, R7, R9). No real patient data is used.

Each patient has a hidden TRUE state per minute. Labels come from the true state; the system only
ever sees the noisy OBSERVED readings, with sensor faults injected on purpose.

Make the training dataset:
    python -m smartvitals.simulate --patients 120 --hours 48 --out data/vitals.csv
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from . import rules

NOISE = {"heart_rate": 2.5, "spo2": 0.9, "systolic_bp": 5.0, "diastolic_bp": 4.0, "temperature": 0.15, "glucose": 0.35}
IMPOSSIBLE = {"heart_rate": 250.0, "spo2": 0.0, "systolic_bp": 300.0, "diastolic_bp": 0.0, "temperature": 0.0, "glucose": 60.0}
EPISODES = ["infection", "hypoglycaemia", "hypertensive_crisis", "arrhythmia", "respiratory"]


@dataclass
class Patient:
    patient_id: str
    age: int
    hypertension: bool
    diabetes: bool
    arrhythmia: bool
    copd: bool
    prior_admission: bool
    risk_group: str
    risk_points: int
    spo2_scale: int
    base: dict

    def public(self) -> dict:
        d = asdict(self)
        d.pop("base")
        return d


def make_patients(n: int, seed: int = 7) -> list[Patient]:
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        age = int(np.clip(rng.normal(66, 13), 30, 95))
        hyp, dia = rng.random() < 0.45, rng.random() < 0.35
        arr, copd = rng.random() < 0.18, rng.random() < 0.18
        prior = rng.random() < 0.25
        group, pts = rules.risk_group(age, hyp, dia, arr, copd, prior)
        base = {
            "heart_rate": float(np.clip(rng.normal(72, 7), 55, 88)),
            "spo2": float(np.clip(rng.normal(91.0, 0.8), 89.5, 92.5) if copd else np.clip(rng.normal(97.3, 0.7), 96.3, 99)),
            "systolic_bp": float(np.clip(rng.normal(140 if hyp else 122, 7), 112, 160)),
            "diastolic_bp": float(np.clip(rng.normal(86 if hyp else 77, 5), 62, 98)),
            "temperature": float(np.clip(rng.normal(36.8, 0.2), 36.3, 37.3)),
            "glucose": float(np.clip(rng.normal(7.4, 0.8), 5.5, 9.2) if dia else 5.4),
        }
        out.append(Patient(f"P{i + 1:03d}", age, bool(hyp), bool(dia), bool(arr), bool(copd), bool(prior),
                           group, pts, 2 if copd else 1, base))
    return out


def _episode_effect(kind: str, s: float, p: Patient) -> dict:
    """How far each true vital moves at severity s (0..1)."""
    if kind == "infection":
        return {"temperature": 2.6 * s, "heart_rate": 42 * s, "spo2": -6.5 * s, "systolic_bp": -30 * s, "diastolic_bp": -14 * s}
    if kind == "hypoglycaemia":
        return {"glucose": -(p.base["glucose"] - 2.0) * s, "heart_rate": 24 * s}
    if kind == "hypertensive_crisis":
        return {"systolic_bp": 88 * s, "diastolic_bp": 40 * s, "heart_rate": 12 * s}
    if kind == "arrhythmia":
        return {"heart_rate": 78 * s, "spo2": -3.5 * s, "systolic_bp": -16 * s}
    return {"spo2": -10.5 * s, "heart_rate": 26 * s}  # respiratory


def _pick_episode(p: Patient, rng) -> str:
    w = np.array([1.0, 2.2 if p.diabetes else 0.0, 1.6 if p.hypertension else 0.5,
                  2.2 if p.arrhythmia else 0.4, 2.2 if p.copd else 0.5])
    return str(rng.choice(EPISODES, p=w / w.sum()))


class PatientStream:
    """Generates one patient's readings minute by minute (used for the dataset AND the live device)."""

    def __init__(self, patient: Patient, seed: int, faults: bool = True, episode_rate: float | None = None):
        self.p, self.rng, self.faults = patient, np.random.default_rng(seed), faults
        per_day = {"Low": 1.2, "Medium": 2.0, "High": 3.0}[patient.risk_group]
        self.rate = (per_day if episode_rate is None else episode_rate) / 1440.0
        self.t = 0
        self.wander = {v: 0.0 for v in rules.VITALS}
        self.episode = None          # (kind, start, ramp, hold, recover, peak)
        self.frozen = None           # (vital, value, minutes left)
        self.gap_left = 0
        self.artefact_left = 0

    def force_episode(self, kind: str, peak: float = 1.0, ramp: int = 12, hold: int = 25, recover: int = 20):
        self.episode = (kind, self.t, ramp, hold, recover, peak)

    def _severity(self) -> tuple[str | None, float]:
        if self.episode is None:
            if self.rng.random() < self.rate:
                self.episode = (_pick_episode(self.p, self.rng), self.t, int(self.rng.integers(15, 60)),
                                int(self.rng.integers(15, 75)), int(self.rng.integers(20, 60)),
                                float(self.rng.uniform(0.45, 1.1)))
            else:
                return None, 0.0
        kind, start, ramp, hold, rec, peak = self.episode
        dt = self.t - start
        if dt < ramp:
            return kind, peak * dt / ramp
        if dt < ramp + hold:
            return kind, peak
        if dt < ramp + hold + rec:
            return kind, peak * (1 - (dt - ramp - hold) / rec)
        self.episode = None
        return None, 0.0

    def step(self) -> dict:
        """One simulated minute. Returns true values, the label and the observed (noisy) reading."""
        p, rng = self.p, self.rng
        kind, s = self._severity()
        effect = _episode_effect(kind, s, p) if kind else {}
        circadian = np.sin(2 * np.pi * (self.t % 1440) / 1440)
        true = {}
        for v in rules.VITALS:
            self.wander[v] = 0.97 * self.wander[v] + rng.normal(0, NOISE[v] * 0.22)
            day = {"heart_rate": 3.0, "systolic_bp": 4.0, "temperature": 0.15}.get(v, 0.0) * circadian
            true[v] = p.base[v] + self.wander[v] + day + effect.get(v, 0.0)
        true["spo2"] = min(true["spo2"], 100.0)
        label = rules.classify(true if p.diabetes else {**true, "glucose": None}, p.spo2_scale)

        obs = {v: true[v] + rng.normal(0, NOISE[v]) for v in rules.VITALS}
        obs["spo2"] = min(obs["spo2"], 100.0)
        if not p.diabetes:
            obs["glucose"] = None  # only diabetic patients wear a glucose monitor
        fault = ""
        if self.faults:
            fault = self._inject(obs)
        for v in rules.VITALS:
            if obs[v] is not None:
                obs[v] = round(float(obs[v]), 0 if v != "temperature" and v != "glucose" else 1)
        row = {"minute": self.t, "status": label, "episode": kind or "", "severity": round(s, 3), "fault": fault,
               "dropped": fault == "gap", **obs, **{f"true_{v}": round(true[v], 2) for v in rules.VITALS}}
        self.t += 1
        return row

    def _inject(self, obs: dict) -> str:
        """R9: dropouts, gaps, impossible values, frozen sensors and motion artefacts."""
        rng, fault = self.rng, ""
        if self.gap_left > 0:                       # whole message lost (5-30 minutes)
            self.gap_left -= 1
            return "gap"
        if rng.random() < 0.0012:
            self.gap_left = int(rng.integers(5, 31))
            return "gap"
        for v in rules.VITALS:                      # single value missing
            if obs[v] is not None and rng.random() < 0.02:
                obs[v] = None
                fault = "dropout"
        if rng.random() < 0.003:                    # impossible value
            v = str(rng.choice(["heart_rate", "spo2", "temperature", "systolic_bp"]))
            obs[v] = IMPOSSIBLE[v]
            fault = "impossible"
        if self.artefact_left > 0 or rng.random() < 0.006:   # movement: SpO2 dips, heart rate spikes briefly
            self.artefact_left = int(rng.integers(1, 3)) if self.artefact_left == 0 else self.artefact_left - 1
            if obs["spo2"] is not None:
                obs["spo2"] -= float(rng.uniform(4, 9))
            if obs["heart_rate"] is not None:
                obs["heart_rate"] += float(rng.uniform(8, 25))
            fault = "artefact"
        if self.frozen:                             # frozen sensor repeats one value
            v, val, left = self.frozen
            obs[v] = val
            self.frozen = (v, val, left - 1) if left > 1 else None
            fault = "frozen"
        elif rng.random() < 0.0008:
            v = str(rng.choice(["heart_rate", "spo2", "temperature"]))
            if obs[v] is not None:
                self.frozen = (v, obs[v], int(rng.integers(10, 40)))
        return fault


def make_dataset(n_patients: int, hours: int, seed: int = 7) -> tuple[pd.DataFrame, pd.DataFrame]:
    patients = make_patients(n_patients, seed)
    frames = []
    for i, p in enumerate(patients):
        stream = PatientStream(p, seed=seed * 1000 + i)
        rows = [stream.step() for _ in range(hours * 60)]
        df = pd.DataFrame(rows)
        df.insert(0, "patient_id", p.patient_id)
        frames.append(df)
    data = pd.concat(frames, ignore_index=True)
    info = pd.DataFrame([p.public() for p in patients])
    data = data.merge(info[["patient_id", "risk_group", "diabetes", "copd", "spo2_scale"]], on="patient_id")
    return data, info


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--patients", type=int, default=120)
    ap.add_argument("--hours", type=int, default=48)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default="data/vitals.csv")
    a = ap.parse_args()
    data, info = make_dataset(a.patients, a.hours, a.seed)
    data.to_csv(a.out, index=False)
    info.to_csv(a.out.replace(".csv", "_patients.csv"), index=False)
    kept = data[~data["dropped"]]
    print(f"{len(data):,} minutes, {len(kept):,} readings sent, {a.patients} patients")
    print((kept["status"].value_counts(normalize=True) * 100).round(2).to_string())
    print(kept["fault"].replace("", "none").value_counts().to_string())
