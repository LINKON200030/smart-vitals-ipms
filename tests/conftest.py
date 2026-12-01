# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""Shared test setup: an in-memory database, the demo users and helpers to feed readings in."""
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402
from smartvitals import config, model, pipeline, seed  # noqa: E402
from smartvitals.db import Base  # noqa: E402
from smartvitals.simulate import PatientStream, make_patients  # noqa: E402

T0 = datetime(2026, 11, 10, 9, 0, 0)


@pytest.fixture()
def session():
    """A fresh, seeded database for every test."""
    engine = main.SessionFactory.kw["bind"]
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with main.SessionFactory() as s:
        seed.seed(s)
        yield s


@pytest.fixture()
def client(session):
    return TestClient(main.app)


def login(client, user, password):
    r = client.post("/auth/login", json={"username": user, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


@pytest.fixture()
def patel(client):
    return login(client, "dr.patel", "patel-demo-1")


@pytest.fixture()
def jones(client):
    return login(client, "dr.jones", "jones-demo-1")


def demo_patient(index=0):
    return make_patients(config.DEMO_PATIENTS, config.DEMO_SEED)[index]


def message(pid, minute, row, suffix=""):
    return {"msg_id": f"{pid}-{minute}{suffix}", "patient_id": pid,
            "sensor_time": (T0 + timedelta(minutes=minute)).isoformat(),
            **{k: row[k] for k in ("heart_rate", "spo2", "systolic_bp", "diastolic_bp", "temperature", "glucose")}}


def feed(session, patient, minutes, episode_at=None, kind="infection", start=0, stream=None):
    """Send `minutes` clean readings for one patient through the real pipeline and model."""
    stream = stream or PatientStream(patient, seed=5, faults=False, episode_rate=0)
    results = []
    for m in range(start, start + minutes):
        if episode_at is not None and m == episode_at:
            stream.force_episode(kind, peak=1.0, ramp=10, hold=20, recover=10)
        row = stream.step()
        results.append(pipeline.process(session, message(patient.patient_id, m, row), model.predict))
    return results, stream
