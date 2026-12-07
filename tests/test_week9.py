# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""Week 9 (system integration): the seams, per-patient limits and a dashboard that tells the truth.

5 unit tests, 6 API and contract tests, 2 through the dashboard, 1 for Compose. Run with:  pytest -q
"""
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import requests
from sqlalchemy import select

from conftest import T0, demo_patient, feed, login, message
from smartvitals import config, contract, features, model, pipeline, rules
from smartvitals.db import Alert, Notification, Reading, RejectedMessage

ROOT = Path(__file__).resolve().parents[1]
NORMAL = {"heart_rate": 72, "spo2": 98, "systolic_bp": 122, "diastolic_bp": 78, "temperature": 36.8, "glucose": None}


# ================================================================ unit: one function each
def test_u1_schema_problems_lists_what_is_outside_the_contract():
    good = {"msg_id": "a", "patient_id": "P001", "sensor_time": "2026-11-16T09:00:00", "spo2": 97}
    assert contract.schema_problems(good) == []
    assert contract.schema_problems({**good, "SpO2": 96.4}) == ["SpO2 is not in the contract"]
    assert "glucose_unit 'mg/dL': the contract is mmol/L" in contract.schema_problems({**good, "glucose_unit": "mg/dL"})
    assert "msg_id is required" in contract.schema_problems({"patient_id": "P001", "sensor_time": "x"})
    assert "heart_rate must be a number or empty" in contract.schema_problems({**good, "heart_rate": "fast"})


def test_u2_adapter_renames_and_converts_using_the_stated_unit():
    v2 = {"msg_id": "a", "patient_id": "P007", "sensor_time": "2026-11-16T09:20:00", "heart_rate": 74, "SpO2": 96.4,
          "glucose": 50, "glucose_unit": "mg/dL", "app_version": "2.0"}
    fixed, changed = contract.adapt(v2)
    assert contract.schema_problems(v2) and contract.schema_problems(fixed) == []
    assert fixed["spo2"] == 96.4 and fixed["glucose"] == 2.8 and len(changed) == 2      # 50 mg/dL is a hypo
    assert contract.to_mmol_l(367, "mg/dL") == 20.4 and contract.to_mmol_l(5.5, "mmol/L") == 5.5
    with pytest.raises(ValueError):
        contract.to_mmol_l(5, "stone")
    assert contract.adapt(contract.as_app_2({**v2, "spo2": 91, "glucose": 6.0}))[0]["glucose"] == 6.0   # round trip


def test_u3_alert_level_page_review_or_none():
    copd, heart = {"spo2": (85, None)}, {"heart_rate": (50, 100)}
    r = lambda spo2, hr: {**NORMAL, "spo2": spo2, "heart_rate": hr}  # noqa: E731
    assert rules.alert_level("Critical", "Normal", r(89, 72), copd) == "review"      # unusual, but normal FOR THEM
    assert rules.alert_level("Critical", "Critical", r(83, 72), copd) == "page"      # own limit broken
    assert rules.alert_level("Critical", "Normal", r(89, 130), copd) == "page"       # heart rate is not covered
    assert rules.alert_level("Warning", "Critical", r(97, 108), heart) == "page"     # the model only said Warning
    assert rules.alert_level("Critical", "Normal", r(89, 72), {}) == "page"          # no personal limits: as before
    assert rules.alert_level("Warning", "Normal", r(93, 72), copd) == "none"


def test_u4_chart_gap_rule_never_joins_the_dots():
    t = [T0 + timedelta(minutes=m) for m in (0, 1, 2, 12, 13)]
    times, values = features.with_gaps(t, [97, 96, None, 95, 94])
    assert len(times) == 6 and values[3] is None and values[2] is None           # a break where 10 minutes are missing
    assert features.with_gaps(t[:3], [97, 96, 95]) == (t[:3], [97, 96, 95])


def test_u5_missing_vital_detector():
    gone = [{**NORMAL, "spo2": None}] * 10
    assert features.absent(gone, "spo2") and not features.absent(gone, "heart_rate")
    assert not features.absent(gone[:9] + [NORMAL], "spo2")


# ================================================================ API and contract: each seam
def app2(pid, minute, row):
    return contract.as_app_2(message(pid, minute, row))


def test_c1_app_2_reading_is_adapted_and_stored(session):
    """End to end at the phone -> cloud seam: SpO2 86.7 sent by app 2.0 must be 86.7 in the history."""
    p = demo_patient(0)
    out = pipeline.process(session, app2(p.patient_id, 0, {**NORMAL, "spo2": 86.7, "glucose": 6.0}), model.predict, seam="adapter")
    stored = session.scalars(select(Reading)).one()
    assert out["result"] == "stored" and stored.spo2 == 86.7 and stored.glucose == 6.0 and len(out["adapted"]) == 2


def test_c2_three_seam_designs_tolerant_is_silent_strict_is_loud(session):
    p = demo_patient(0)
    tolerant = pipeline.process(session, app2(p.patient_id, 0, {**NORMAL, "spo2": 86.7}), model.predict, seam="tolerant")
    assert tolerant["result"] == "stored" and session.scalars(select(Reading)).one().spo2 is None      # SILENT: oxygen lost
    strict = pipeline.process(session, app2(p.patient_id, 1, {**NORMAL, "spo2": 86.7}), model.predict, seam="strict")
    assert strict["result"] == "rejected" and any("SpO2" in x for x in strict["problems"])              # LOUD
    kept = session.scalars(select(RejectedMessage)).one()
    assert kept.patient_id == p.patient_id and kept.msg_id.endswith("-1")


def test_c3_unknown_field_is_rejected_even_with_the_adapter(session, client):
    p = demo_patient(0)
    msg = {**message(p.patient_id, 0, NORMAL), "oxygen": 97}
    assert pipeline.process(session, msg, model.predict)["result"] == "rejected"
    assert pipeline.process(session, {"patient_id": p.patient_id}, model.predict)["result"] == "rejected"
    assert pipeline.process(session, {**message("P999", 0, NORMAL)}, model.predict)["problems"] == ["unknown patient_id"]
    admin = login(client, "admin", "admin-demo-1")
    assert len(client.get("/rejected", headers=admin).json()) == 3


def test_c4_personal_range_turns_a_page_into_a_review_but_never_silences_a_breach(session, client):
    patients = [demo_patient(i) for i in range((config.DEMO_PATIENTS + 1) // 2)]     # dr.patel's patients (first half)
    p = next(x for x in patients if x.spo2_scale == 1 and not x.diabetes)
    patel = login(client, "dr.patel", "patel-demo-1")
    body = {"crit_low": 84, "reason": "long-standing low saturation, agreed with respiratory team"}
    assert client.put(f"/patients/{p.patient_id}/thresholds/spo2", json=body, headers=patel).status_code == 200
    low = {**NORMAL, "spo2": 88}                                                     # Critical for most people
    for m in range(8):
        out = pipeline.process(session, message(p.patient_id, m, low), model.predict)
    assert out["status"] == "Critical" and out["level"] == "review"
    a = session.scalars(select(Alert).where(Alert.kind == "clinical")).one()
    assert a.level == "review" and session.scalars(select(Notification)).first() is None       # nobody is paged
    assert pipeline.escalate_overdue(session, a.opened_at + timedelta(hours=1)) == []           # reviews never escalate
    for m in range(8, 16):
        out = pipeline.process(session, message(p.patient_id, m, {**NORMAL, "spo2": 81}), model.predict)
    session.refresh(a)
    assert out["level"] == "page" and a.level == "page"                                         # the breach still pages
    assert session.scalars(select(Notification).where(Notification.alert_id == a.id)).first() is not None
    shown = client.get(f"/patients/{p.patient_id}", headers=patel).json()
    assert shown["personal_limits"] == ["spo2"] and shown["open_alerts"] == 1
    assert client.get(f"/patients/{p.patient_id}/changes", headers=patel).json()[0]["who"] == "dr.patel"


def test_c5_silence_and_missing_oxygen_are_shown_not_hidden(session, client, patel):
    quiet, talking, no_oxygen = demo_patient(0), demo_patient(2), demo_patient(4)
    for m in range(5):
        pipeline.process(session, message(quiet.patient_id, m, NORMAL), model.predict)
    for m in range(40):
        beat = {**NORMAL, "heart_rate": 70 + m % 5, "spo2": 96 + m % 3}          # a live sensor never repeats exactly
        pipeline.process(session, message(talking.patient_id, m, beat), model.predict)
        pipeline.process(session, message(no_oxygen.patient_id, m, {**beat, "spo2": None}), model.predict)
    flagged = pipeline.check_silence(session)        # also flags patients who have never sent anything
    assert quiet.patient_id in flagged and talking.patient_id not in flagged and no_oxygen.patient_id not in flagged
    assert pipeline.check_silence(session) == []                                     # one notice, not one per check
    rows = {p["id"]: p for p in client.get("/patients", headers=patel).json()}
    assert rows[quiet.patient_id]["status"] == "No data"                             # not "Normal"
    assert any("No data for" in f for f in rows[quiet.patient_id]["data_quality"]["flags"])
    assert rows[no_oxygen.patient_id]["data_quality"]["missing_spo2_pct"] == 100
    assert any("SpO2 missing" in f for f in rows[no_oxygen.patient_id]["data_quality"]["flags"])
    assert rows[talking.patient_id]["status"] == "Normal" and rows[talking.patient_id]["data_quality"]["flags"] == []
    notices = [a for a in client.get("/alerts", headers=patel).json() if a["kind"] == "sensor"]
    assert {quiet.patient_id, no_oxygen.patient_id} <= {a["patient_id"] for a in notices}
    assert talking.patient_id not in {a["patient_id"] for a in notices}
    pipeline.process(session, message(quiet.patient_id, 41, NORMAL), model.predict)   # the phone comes back
    assert session.scalars(select(Alert).where(Alert.patient_id == quiet.patient_id)).one().state == "acknowledged"


def test_c6_dashboard_contract_and_trace(session, client, patel):
    """Consumer-driven contract: every field the dashboard says it needs is still sent by the API."""
    import dashboard_needs
    p = demo_patient(0)
    feed(session, p, 70, episode_at=40)
    board = client.get("/board", headers=patel).json()
    row = next(r for r in board["patients"] if r["id"] == p.patient_id)
    assert not [f for f in dashboard_needs.NEEDS_FROM_PATIENTS if f not in row]
    assert len(row["strip"]) == 60 and row["strip"][-1]["spo2"] is not None and {"spo2", "hr", "status"} <= set(row["strip"][-1])
    alert = board["alerts"][0]
    assert not [f for f in ("id", "patient_id", "kind", "level", "state", "vitals", "reasons", "first_sensor_time",
                            "ended_at", "readings", "confidence", "escalated_at", "seen_on_phone") if f not in alert]
    assert {"feed_time", "refresh_seconds"} <= set(client.get("/meta", headers=patel).json())
    admin = login(client, "admin", "admin-demo-1")
    trace = client.get(f"/trace/{alert['trigger_msg_id']}", headers=admin).json()     # one ID, followed end to end
    assert trace["stored"]["status"] == "Critical" and trace["alerts_opened"][0]["id"] == alert["id"] and trace["notifications"]
    assert client.get(f"/trace/{alert['trigger_msg_id']}", headers=patel).status_code == 403


# ================================================================ through the dashboard
@pytest.fixture()
def dashboard(client, monkeypatch):
    """The real dashboard script, wired straight to the API's test client (no network)."""
    from streamlit.testing.v1 import AppTest

    def call(method, url, **kw):
        kw.pop("timeout", None)
        return client.request(method, url.replace("http://localhost:8000", ""), **kw)

    monkeypatch.setattr(requests, "request", call)
    monkeypatch.setattr(requests.Session, "request", lambda self, method, url, **kw: call(method, url, **kw))
    monkeypatch.setattr(requests, "post", lambda url, **kw: call("POST", url, **kw))
    at = AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=30).run()
    at.text_input[0].set_value("dr.patel")
    at.text_input[1].set_value("patel-demo-1")
    at.button[0].click().run()
    return at


def page_text(at) -> str:
    return " ".join(str(m.value) for m in list(at.markdown) + list(at.caption) + list(at.error) + list(at.success))


def test_d1_app_2_reading_reaches_the_screen_with_reasons_and_data_problems(session, client, dashboard):
    assert not dashboard.exception
    text = page_text(dashboard)
    assert "Triage board" in text and "No pages waiting." in text and "NO DATA" in text and "NORMAL" not in text   # nothing has arrived yet: it does not pretend
    p, quiet = demo_patient(0), demo_patient(2)
    from smartvitals.simulate import PatientStream
    s = PatientStream(p, seed=5, faults=False, episode_rate=0)
    pipeline.process(session, message(quiet.patient_id, 0, NORMAL), model.predict)
    for m in range(60):
        if m == 30:
            s.force_episode("respiratory", peak=1.0, ramp=6, hold=40, recover=10)
        pipeline.process(session, app2(p.patient_id, m, s.step()), model.predict)      # sent by app 2.0
    pipeline.check_silence(session)
    dashboard.run()
    text = page_text(dashboard)
    assert not dashboard.exception
    assert f"PAGE · {p.patient_id}" in text and "SpO2" in text and "Why:" in text       # the drop reached the screen
    assert f"CHECK DATA · {quiet.patient_id}" in text and "No readings for" in text      # silence is as loud as a page
    assert "NO DATA" in text
    [b for b in dashboard.button if b.label == "Acknowledge"][0].click().run()
    assert session.scalars(select(Alert).where(Alert.kind == "clinical")).one().acknowledged_by == "dr.patel"


def test_d2_dashboard_says_so_when_the_api_is_unreachable(client, dashboard, monkeypatch):
    def down(*a, **k):
        raise requests.ConnectionError("api down")
    monkeypatch.setattr(requests, "request", down)
    monkeypatch.setattr(requests.Session, "request", down)
    dashboard.run()
    assert any("Cannot reach the Smart Vitals API" in e.value and "Nothing on this screen is live" in e.value
               for e in dashboard.error)


# ================================================================ Compose
def test_k1_compose_has_six_services_and_hides_api_and_db():
    yaml = pytest.importorskip("yaml")
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
    assert set(compose) == {"db", "broker", "api", "ingest", "dashboard", "patient-device"}
    assert "ports" not in compose["api"] and "ports" not in compose["db"]             # only reachable inside
    assert "DATABASE_URL" not in str(compose["dashboard"])                             # the dashboard never reads the db
    assert compose["dashboard"]["environment"]["API_URL"] == "http://api:8000"
