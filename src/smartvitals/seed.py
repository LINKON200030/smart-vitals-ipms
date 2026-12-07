# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""Create the demo clinicians and simulated patients (run once; safe to run again).

    python -m smartvitals.seed
"""
from __future__ import annotations

import os

import bcrypt
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import config, pipeline
from .db import Clinician, Patient, Threshold, make_session_factory
from .simulate import make_patients

# Demo accounts only. Passwords come from the environment; the defaults are for the classroom demo.
DEMO_USERS = [("dr.patel", "clinician", "DEMO_PW_PATEL", "patel-demo-1"), ("dr.jones", "clinician", "DEMO_PW_JONES", "jones-demo-1"),
              ("oncall", "oncall", "DEMO_PW_ONCALL", "oncall-demo-1"), ("admin", "admin", "DEMO_PW_ADMIN", "admin-demo-1")]


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def check_password(pw: str, hashed: str) -> bool:
    return bcrypt.checkpw(pw.encode(), hashed.encode())


def seed(s: Session, n_patients: int | None = None) -> None:
    if s.scalars(select(Clinician)).first():
        return
    users = {}
    for name, role, env, default in DEMO_USERS:
        users[name] = Clinician(username=name, role=role, password_hash=hash_password(os.getenv(env, default)))
        s.add(users[name])
    s.flush()
    doctors = [users["dr.patel"], users["dr.jones"]]
    n = n_patients or config.DEMO_PATIENTS
    half = (n + 1) // 2          # dr.patel looks after the first half (P001-P006), dr.jones the rest (P007-P012)
    for i, p in enumerate(make_patients(n, config.DEMO_SEED)):
        s.add(Patient(id=p.patient_id, age=p.age, hypertension=p.hypertension, diabetes=p.diabetes,
                      arrhythmia=p.arrhythmia, copd=p.copd, prior_admission=p.prior_admission,
                      risk_group=p.risk_group, spo2_scale=p.spo2_scale, clinician_id=doctors[0 if i < half else 1].id))
        for vital, lim in pipeline.default_limits(p.spo2_scale).items():
            s.add(Threshold(patient_id=p.patient_id, vital=vital, **lim))
    try:
        s.commit()
    except IntegrityError:      # another service seeded at the same moment: nothing to do
        s.rollback()


if __name__ == "__main__":
    with make_session_factory()() as session:
        seed(session)
    print("seeded")
