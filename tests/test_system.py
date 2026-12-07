# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""Tests T1-T12 from docs/test-plan.md. Run with:  pytest -q"""
from datetime import timedelta

import numpy as np
import pandas as pd
from sqlalchemy import select

from conftest import T0, demo_patient, feed, login, message
from smartvitals import config, features, model, pipeline, rules
from smartvitals.db import Alert, Notification, Reading
from smartvitals.simulate import PatientStream, make_dataset, make_patients

NORMAL = {"heart_rate": 72, "spo2": 98, "systolic_bp": 122, "diastolic_bp": 78, "temperature": 36.8, "glucose": None}


# ---------------------------------------------------------------- data and rule (R1, R2)
def test_t1_simulator_is_repeatable_and_has_all_three_classes():
    a, _ = make_dataset(6, 12, seed=3)
    b, _ = make_dataset(6, 12, seed=3)
    assert a.equals(b)
    big, _ = make_dataset(20, 24, seed=3)
    assert set(big["status"]) == {"Normal", "Warning", "Critical"}


def test_t2_risk_groups_follow_the_points_rule():
    assert rules.risk_group(45, False, False, False, False, False)[0] == "Low"
    assert rules.risk_group(70, True, False, False, False, False)[0] == "Medium"
    assert rules.risk_group(82, True, True, False, True, False)[0] == "High"
    assert {p.risk_group for p in make_patients(60)} == {"Low", "Medium", "High"}


def test_t3_rule_and_copd_scale():
    assert rules.classify(NORMAL) == "Normal"
    assert rules.classify({**NORMAL, "spo2": 90}) == "Critical"
    assert rules.classify({**NORMAL, "spo2": 90}, spo2_scale=2) == "Normal"      # usual for a COPD patient
    assert rules.classify({**NORMAL, "glucose": 2.5}) == "Critical"


# ---------------------------------------------------------------- model (R3)
def test_t4_model_meets_its_target_on_unseen_patients():
    import json
    card = json.loads((model.MODELS / "model_card.json").read_text())
    assert card["test_unseen_patients"]["critical_recall"] >= 0.90
    assert card["test_unseen_patients"]["critical_precision"] >= 0.70


def test_t5_model_copes_with_missing_values():
    p = {"risk_group": "Low", "diabetes": False, "spo2_scale": 1}
    empty = {v: None for v in rules.VITALS}
    assert model.predict([NORMAL, empty], p)["status"] in rules.LABELS
    assert model.predict([NORMAL] * 20, p)["status"] == "Normal"


def test_t6_training_and_serving_features_match():
    data, _ = make_dataset(2, 4, seed=1)
    data = data[~data["dropped"]].reset_index(drop=True)
    g = data[data["patient_id"] == "P001"]
    full = features.build_dataset(data).loc[g.index[150]]
    one = features.latest(g[rules.VITALS].head(151).to_dict("records"), g.iloc[0]["risk_group"],
                          bool(g.iloc[0]["diabetes"]), int(g.iloc[0]["spo2_scale"]))
    assert np.allclose(one.to_numpy()[0], full.to_numpy(dtype=float), equal_nan=True)


# ---------------------------------------------------------------- alerts (R4, R9)
def test_t7_critical_episode_raises_exactly_one_alert_with_details(session):
    p = demo_patient(0)
    results, _ = feed(session, p, 110, episode_at=40)
    assert any(r["status"] == "Critical" for r in results)
    alerts = session.scalars(select(Alert).where(Alert.kind == "clinical")).all()
    assert len(alerts) == 1                                   # many Critical readings, one alert
    a = alerts[0]
    assert a.patient_id == p.patient_id and a.readings > 5 and a.reasons and a.vitals["temperature"] > 38
    assert T0 + timedelta(minutes=40) <= a.first_sensor_time <= T0 + timedelta(minutes=75)
    assert a.ended_at is not None                             # episode closed after 15 quiet minutes
    assert session.scalars(select(Notification).where(Notification.alert_id == a.id)).first().to in ("dr.patel", "dr.jones")


def test_t8_duplicate_message_is_stored_once(session):
    p = demo_patient(0)
    msg = message(p.patient_id, 0, NORMAL)
    assert pipeline.process(session, msg, model.predict)["result"] == "stored"
    assert pipeline.process(session, msg, model.predict)["result"] == "duplicate"
    assert len(session.scalars(select(Reading)).all()) == 1


def test_t9_impossible_value_is_a_sensor_notice_not_a_clinical_alert(session):
    p = demo_patient(0)
    feed(session, p, 20)
    r = pipeline.process(session, message(p.patient_id, 20, {**NORMAL, "spo2": 0, "heart_rate": 250}), model.predict)
    assert set(r["faults"]) == {"spo2", "heart_rate"} and r["status"] != "Critical"
    kinds = [a.kind for a in session.scalars(select(Alert)).all()]
    assert kinds == ["sensor"]
    stored = session.scalars(select(Reading).order_by(Reading.id.desc())).first()
    assert stored.spo2 is None and stored.heart_rate is None


def test_t10_late_message_is_kept_in_sensor_time_order(session, client, patel):
    p = demo_patient(0)       # index 0 is assigned to dr.patel
    for minute in (0, 1, 2, 4, 5):
        pipeline.process(session, message(p.patient_id, minute, NORMAL), model.predict)
    r = pipeline.process(session, message(p.patient_id, 3, NORMAL), model.predict)   # arrives late
    assert r["late"] is True
    times = [x["sensor_time"] for x in client.get(f"/patients/{p.patient_id}/readings", headers=patel).json()]
    assert times == sorted(times) and len(times) == 6


def test_t11_unanswered_alert_escalates_and_acknowledged_one_does_not(session, client, patel):
    p = demo_patient(0)
    feed(session, p, 70, episode_at=40)
    a = session.scalars(select(Alert).where(Alert.kind == "clinical")).one()
    assert pipeline.escalate_overdue(session, a.opened_at + timedelta(seconds=10)) == []
    assert pipeline.escalate_overdue(session, a.opened_at + timedelta(seconds=config.ESCALATE_OTHER_S + 1)) == [a.id]
    assert session.scalars(select(Notification).where(Notification.to == "oncall")).first() is not None
    assert client.post(f"/alerts/{a.id}/ack", headers=patel).json()["acknowledged_by"] == "dr.patel"
    assert pipeline.escalate_overdue(session, a.opened_at + timedelta(hours=2)) == []


# ---------------------------------------------------------------- security (R5)
def test_t12_login_and_access_control(client, patel, jones):
    assert client.get("/patients").status_code == 401
    assert client.post("/auth/login", json={"username": "dr.patel", "password": "wrong"}).status_code == 401
    mine = {p["id"] for p in client.get("/patients", headers=patel).json()}
    theirs = {p["id"] for p in client.get("/patients", headers=jones).json()}
    assert mine and theirs and not mine & theirs
    other = sorted(theirs)[0]
    for path in (f"/patients/{other}", f"/patients/{other}/readings", f"/patients/{other}/alerts", f"/patients/{other}/thresholds"):
        assert client.get(path, headers=patel).status_code == 403
    admin = login(client, "admin", "admin-demo-1")
    assert len(client.get("/patients", headers=admin).json()) == config.DEMO_PATIENTS
    assert any(a["action"].startswith("DENIED") for a in client.get("/audit", headers=admin).json())
    assert client.get("/audit", headers=patel).status_code == 403
    assert client.post("/predict", json={"patient": {}, "readings": [NORMAL]}).status_code == 401


# ---------------------------------------------------------------- per-patient thresholds (R10)
def test_t13_changing_one_patients_limits_changes_only_their_alerts(session, client, patel):
    a, b = demo_patient(0), demo_patient(2)          # both assigned to dr.patel
    body = {"warn_high": 85, "crit_high": 95, "reason": "beta-blocker: resting heart rate should stay low"}
    assert client.put(f"/patients/{a.patient_id}/thresholds/heart_rate", json=body, headers=patel).status_code == 200
    fast = {**NORMAL, "heart_rate": 102}
    for minute in range(6):
        ra = pipeline.process(session, message(a.patient_id, minute, fast), model.predict)
        rb = pipeline.process(session, message(b.patient_id, minute, fast), model.predict)
    assert ra["status"] == "Critical" and rb["status"] != "Critical"
    assert {x.patient_id for x in session.scalars(select(Alert).where(Alert.kind == "clinical")).all()} == {a.patient_id}
    bad = {"crit_high": 500, "reason": "typo"}
    assert client.put(f"/patients/{a.patient_id}/thresholds/heart_rate", json=bad, headers=patel).status_code == 422
    admin = login(client, "admin", "admin-demo-1")
    assert any(x["action"] == "THRESHOLD CHANGED" and "beta-blocker" in x["detail"] for x in client.get("/audit", headers=admin).json())


def test_t14_edge_tree_flags_an_obviously_critical_reading():
    p = {"risk_group": "Medium", "diabetes": False, "spo2_scale": 1}
    assert model.edge_critical({**NORMAL, "spo2": 84, "heart_rate": 128, "temperature": 39.6}, p) is True
    assert model.edge_critical(NORMAL, p) is False


# ---------------------------------------------------------------- medical history (R6): tutor feedback, Week 8
def test_t15_medical_history_tells_the_patients_story_to_their_own_clinician_only(session, client, patel, jones):
    p = demo_patient(0)
    feed(session, p, 110, episode_at=40)
    owner, other = (patel, jones) if client.get(f"/patients/{p.patient_id}", headers=patel).status_code == 200 else (jones, patel)
    h = client.get(f"/patients/{p.patient_id}/history", headers=owner).json()
    assert h["profile"]["risk_group"] == p.risk_group and h["profile"]["monitored_since"]
    assert sum(d["readings"] for d in h["daily"]) == 110 and h["daily"][0]["critical_minutes"] > 5
    assert h["daily"][0]["temperature"]["max"] > 38                       # the infection shows in the day's summary
    assert len(h["episodes"]) == 1 and h["episodes"][0]["reasons"] and not h["episodes"][0]["ongoing"]
    assert h["episodes"][0]["acknowledged_by"] is None
    assert client.post(f"/patients/{p.patient_id}/notes", headers=owner, json={"text": "Phoned patient: feeling better."}).status_code == 201
    assert client.post(f"/patients/{p.patient_id}/notes", headers=owner, json={"text": "x"}).status_code == 422
    notes = client.get(f"/patients/{p.patient_id}/history", headers=owner).json()["notes"]
    assert len(notes) == 1 and notes[0]["text"] == "Phoned patient: feeling better."
    assert client.get(f"/patients/{p.patient_id}/history", headers=other).status_code == 403       # R5
    assert client.post(f"/patients/{p.patient_id}/notes", headers=other, json={"text": "should not work"}).status_code == 403


# ---------------------------------------------------------------- records page (R8)
def test_t16_records_summarise_my_patients_over_each_time_window(session, client, patel, jones):
    p = demo_patient(0)                                   # dr.patel's patient
    feed(session, p, 150)                                 # two and a half hours of readings
    r = client.get("/records", headers=patel).json()
    assert r["hours"] == [1, 2, 6, 12, 24, 48]
    mine = {x["id"] for x in r["patients"]}
    assert p.patient_id in mine and mine.isdisjoint({x["id"] for x in client.get("/records", headers=jones).json()["patients"]})
    w = next(x for x in r["patients"] if x["id"] == p.patient_id)["windows"]
    assert 55 <= w["1"]["readings"] <= 60 and 115 <= w["2"]["readings"] <= 120 and w["6"]["readings"] == 150
    hr = w["2"]["vitals"]["heart_rate"]
    assert hr["min"] <= hr["avg"] <= hr["max"]
    assert client.get("/records").status_code == 401
