# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""Smart Vitals API (FastAPI): login, patients, history, alerts, thresholds and the model's /predict.

Run locally:  PYTHONPATH=src uvicorn app.main:app --reload
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import Integer, func, select
from sqlalchemy.orm import Session

from smartvitals import config, model, pipeline, rules, seed
from smartvitals.db import (Alert, AuditLog, Clinician, Note, Notification, Patient, Reading, RejectedMessage, Threshold,
                            make_session_factory, now)

SessionFactory = make_session_factory()
bearer = HTTPBearer(auto_error=False)


@asynccontextmanager
async def lifespan(_app):
    with SessionFactory() as s:
        seed.seed(s)          # demo clinicians and simulated patients, first run only
    yield


app = FastAPI(title="Smart Vitals API", version="1.0", lifespan=lifespan)


def db():
    with SessionFactory() as s:
        yield s


# ------------------------------------------------------------------ security (R5)
def current_user(cred: HTTPAuthorizationCredentials | None = Depends(bearer), s: Session = Depends(db)) -> Clinician:
    if cred is None:
        raise HTTPException(401, "Log in first")
    try:
        claims = jwt.decode(cred.credentials, config.JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Session expired or invalid: log in again")
    user = s.scalars(select(Clinician).where(Clinician.username == claims.get("sub"))).first()
    if user is None:
        raise HTTPException(401, "Unknown user")
    return user


def service(x_service_key: str = Header(default="")):
    if x_service_key != config.SERVICE_KEY:
        raise HTTPException(401, "Service key required")


def own_patient(patient_id: str, user: Clinician, s: Session, action: str) -> Patient:
    """Every patient request passes through here: clinicians reach ONLY their assigned patients."""
    p = s.get(Patient, patient_id)
    allowed = p is not None and (user.role == "admin" or p.clinician_id == user.id or
                                 (user.role == "oncall" and _escalated(s, patient_id)))
    if not allowed:
        pipeline.audit(s, user.username, "DENIED " + action, patient_id)
        s.commit()
        raise HTTPException(403, "This patient is not assigned to you")
    pipeline.audit(s, user.username, action, patient_id)
    return p


def _escalated(s: Session, patient_id: str) -> bool:
    return s.scalars(select(Alert.id).where(Alert.patient_id == patient_id, Alert.escalated_at.is_not(None),
                                            Alert.state == "open")).first() is not None


class Login(BaseModel):
    username: str
    password: str


@app.post("/auth/login")
def login(body: Login, s: Session = Depends(db)):
    user = s.scalars(select(Clinician).where(Clinician.username == body.username)).first()
    if user is None or not seed.check_password(body.password, user.password_hash):
        pipeline.audit(s, body.username[:50], "LOGIN FAILED")
        s.commit()
        raise HTTPException(401, "Wrong username or password")
    exp = datetime.now(timezone.utc) + timedelta(minutes=config.JWT_MINUTES)
    token = jwt.encode({"sub": user.username, "role": user.role, "exp": exp}, config.JWT_SECRET, algorithm="HS256")
    pipeline.audit(s, user.username, "LOGIN")
    s.commit()
    return {"access_token": token, "token_type": "bearer", "role": user.role, "username": user.username}


@app.get("/health")
def health():
    return {"ok": True}


# ------------------------------------------------------------------ patients and history (R6, R8)
def _reading(r: Reading) -> dict:
    return {"sensor_time": r.sensor_time.isoformat(), "received_at": r.received_at.isoformat(), "status": r.status,
            "model_status": r.model_status, "confidence": r.confidence, "late": r.late,
            "sensor_faults": r.sensor_faults, **{v: getattr(r, v) for v in rules.VITALS}}


def _alert(a: Alert) -> dict:
    return {"id": a.id, "patient_id": a.patient_id, "kind": a.kind, "level": a.level, "state": a.state,
            "trigger_msg_id": a.trigger_msg_id,
            "opened_at": a.opened_at.isoformat(), "first_sensor_time": a.first_sensor_time.isoformat(),
            "last_sensor_time": a.last_sensor_time.isoformat(), "ended_at": a.ended_at.isoformat() if a.ended_at else None,
            "readings": a.readings, "vitals": a.vitals, "reasons": a.reasons, "confidence": a.confidence,
            "seen_on_phone": a.seen_on_phone, "escalated_at": a.escalated_at.isoformat() if a.escalated_at else None,
            "acknowledged_by": a.acknowledged_by,
            "acknowledged_at": a.acknowledged_at.isoformat() if a.acknowledged_at else None}


def data_quality(p: Patient, s: Session, at: datetime | None) -> dict:
    """How far can this patient's status be trusted? Counted over the last hour of the feed (R9, Week 9)."""
    out = {"minutes_since_last": None, "readings_last_hour": 0, "missing_spo2_pct": None, "late_last_hour": 0,
           "faults_last_hour": 0, "rejected_last_hour": 0, "flags": []}
    if at is None:
        out["flags"].append("No readings yet")
        return out
    since = at - timedelta(hours=1)
    rows = s.execute(select(Reading.sensor_time, Reading.spo2, Reading.late, Reading.sensor_faults)
                     .where(Reading.patient_id == p.id, Reading.sensor_time > since)).all()
    last = s.scalar(select(func.max(Reading.sensor_time)).where(Reading.patient_id == p.id))
    out["rejected_last_hour"] = s.scalar(select(func.count(RejectedMessage.id)).where(
        RejectedMessage.patient_id == p.id, func.coalesce(RejectedMessage.sensor_time, RejectedMessage.at) >= since)) or 0
    out["readings_last_hour"] = len(rows)
    if rows:
        out["missing_spo2_pct"] = round(100 * sum(r.spo2 is None for r in rows) / len(rows))
        out["late_last_hour"] = sum(bool(r.late) for r in rows)
        out["faults_last_hour"] = sum(bool(r.sensor_faults) for r in rows)
    if last is None:
        out["flags"].append("No readings stored")
    else:
        out["minutes_since_last"] = round((at - last).total_seconds() / 60)
        if out["minutes_since_last"] >= config.SILENCE_MIN:
            out["flags"].append(f"No data for {out['minutes_since_last']} min")
    if out["missing_spo2_pct"] is not None and out["missing_spo2_pct"] >= 20:
        out["flags"].append(f"SpO2 missing in {out['missing_spo2_pct']}% of readings")
    if out["rejected_last_hour"]:
        out["flags"].append(f"{out['rejected_last_hour']} message(s) rejected")
    return out


def _patient(p: Patient, s: Session, at: datetime | None = None) -> dict:
    at = at or pipeline.feed_now(s)
    last = s.scalars(select(Reading).where(Reading.patient_id == p.id).order_by(Reading.sensor_time.desc())).first()
    count = lambda level: s.scalar(select(func.count(Alert.id)).where(  # noqa: E731
        Alert.patient_id == p.id, Alert.kind == "clinical", Alert.level == level, Alert.state == "open"))
    conditions = [c for c in ("hypertension", "diabetes", "arrhythmia", "copd") if getattr(p, c)]
    dq = data_quality(p, s, at)
    silent = last is None or dq["minutes_since_last"] >= config.SILENCE_MIN
    # A status of Normal with no data behind it is a lie by omission: say "No data" instead.
    status = "No data" if silent else last.status
    return {"id": p.id, "age": p.age, "risk_group": p.risk_group, "conditions": conditions,
            "prior_admission": p.prior_admission, "spo2_scale": p.spo2_scale, "status": status,
            "last_reading": _reading(last) if last else None, "open_alerts": count("page"),
            "open_reviews": count("review"), "personal_limits": sorted(pipeline.personal_ranges(s, p.id)),
            "data_quality": dq}


def _visible(user: Clinician):
    """Which patients this user may see at all (R5)."""
    q = select(Patient)
    if user.role == "clinician":
        q = q.where(Patient.clinician_id == user.id)
    elif user.role == "oncall":
        q = q.where(Patient.id.in_(select(Alert.patient_id).where(Alert.escalated_at.is_not(None), Alert.state == "open")))
    return q.order_by(Patient.id)


def _audit_once(s: Session, who: str, action: str, seconds: int = 60):
    """A screen that polls every few seconds would flood the audit log: record a repeated view once a minute."""
    last = s.scalar(select(func.max(AuditLog.at)).where(AuditLog.who == who, AuditLog.action == action))
    if last is None or (now() - last).total_seconds() >= seconds:
        pipeline.audit(s, who, action)


def _ranked(rows: list[dict]) -> list[dict]:
    order = {"Critical": 0, "Warning": 1, "No data": 2, "Normal": 3}
    return sorted(rows, key=lambda p: (order[p["status"]], -{"High": 2, "Medium": 1, "Low": 0}[p["risk_group"]], p["id"]))


@app.get("/patients")
def my_patients(user: Clinician = Depends(current_user), s: Session = Depends(db)):
    _audit_once(s, user.username, "LIST PATIENTS")
    at = pipeline.feed_now(s)
    out = [_patient(p, s, at) for p in s.scalars(_visible(user)).all()]
    s.commit()
    return _ranked(out)


def _strip(p: Patient, s: Session, at: datetime | None) -> list:
    """The last 60 minutes, one slot per minute: what arrived, or None where nothing did (never filled in)."""
    slots: list = [None] * 60
    if at is None:
        return slots
    rows = s.execute(select(Reading.sensor_time, Reading.spo2, Reading.heart_rate, Reading.status)
                     .where(Reading.patient_id == p.id, Reading.sensor_time > at - timedelta(minutes=60))).all()
    for r in rows:
        i = 59 - int((at - r.sensor_time).total_seconds() // 60)
        if 0 <= i < 60:
            slots[i] = {"spo2": r.spo2, "hr": r.heart_rate, "status": r.status}
    return slots


@app.get("/directory")
def directory(user: Clinician = Depends(current_user), s: Session = Depends(db)):
    """Every patient ID with one flag: is this patient yours? No health data, no names: just enough for the
    Patients page to show other clinicians' patients as locked. Opening one still goes through own_patient()."""
    _audit_once(s, user.username, "VIEW DIRECTORY")
    mine = {p.id for p in s.scalars(_visible(user)).all()}
    out = [{"id": pid, "mine": pid in mine} for pid in s.scalars(select(Patient.id).order_by(Patient.id)).all()]
    s.commit()
    return out


@app.get("/board")
def board(user: Clinician = Depends(current_user), s: Session = Depends(db)):
    """Everything the triage board needs in ONE request: patients, their last hour and the open alerts."""
    _audit_once(s, user.username, "VIEW BOARD")
    at = pipeline.feed_now(s)
    rows = []
    for p in s.scalars(_visible(user)).all():
        row = _patient(p, s, at)
        row["strip"] = _strip(p, s, at)
        rows.append(row)
    ids = [r["id"] for r in rows]
    q = select(Alert).where(Alert.state == "open", Alert.patient_id.in_(ids)).order_by(Alert.id.desc()).limit(200)
    if user.role == "oncall":
        q = q.where(Alert.escalated_at.is_not(None))
    out = {"feed_time": at.isoformat() if at else None, "patients": _ranked(rows),
           "alerts": [_alert(a) for a in s.scalars(q).all()]}
    s.commit()
    return out


RECORD_HOURS = (1, 2, 6, 12, 24, 48)


@app.get("/records")
def records(user: Clinician = Depends(current_user), s: Session = Depends(db)):
    """Every one of my patients summarised over the last 1, 2, 6, 12, 24 and 48 hours of the feed: readings,
    average/min/max per vital, how many readings were Warning or Critical, and how many alerts opened.
    Done in the database (one grouped query per window), so the page stays fast however long the history is."""
    _audit_once(s, user.username, "VIEW RECORDS")
    at = pipeline.feed_now(s)
    pats = s.scalars(_visible(user)).all()
    ids = [p.id for p in pats]
    first = dict(s.execute(select(Reading.patient_id, func.min(Reading.sensor_time))
                           .where(Reading.patient_id.in_(ids)).group_by(Reading.patient_id)).all()) if ids else {}
    out = {"feed_time": at.isoformat() if at else None, "hours": list(RECORD_HOURS), "patients": []}
    win: dict = {h: {} for h in RECORD_HOURS}
    if at is not None and ids:
        for h in RECORD_HOURS:
            since = at - timedelta(hours=h)
            cols = [Reading.patient_id, func.count(Reading.id),
                    func.sum((Reading.status == "Warning").cast(Integer)),
                    func.sum((Reading.status == "Critical").cast(Integer))]
            for v in rules.VITALS:
                c = getattr(Reading, v)
                cols += [func.avg(c), func.min(c), func.max(c)]
            for row in s.execute(select(*cols).where(Reading.patient_id.in_(ids), Reading.sensor_time > since)
                                 .group_by(Reading.patient_id)).all():
                pid, n, warn, crit, *agg = row
                vit = {}
                for i, v in enumerate(rules.VITALS):
                    a, lo, hi = agg[3 * i: 3 * i + 3]
                    vit[v] = None if a is None else {"avg": round(float(a), 1), "min": round(float(lo), 1),
                                                     "max": round(float(hi), 1)}
                win[h][pid] = {"readings": n, "warning": int(warn or 0), "critical": int(crit or 0), "vitals": vit}
            for pid, n in s.execute(select(Alert.patient_id, func.count(Alert.id)).where(
                    Alert.patient_id.in_(ids), Alert.kind == "clinical", Alert.first_sensor_time > since)
                    .group_by(Alert.patient_id)).all():
                win[h].setdefault(pid, {"readings": 0, "warning": 0, "critical": 0, "vitals": {}})["alerts"] = n
    for p in pats:
        row = {"id": p.id, "age": p.age, "risk_group": p.risk_group,
               "data_from": first[p.id].isoformat() if p.id in first else None, "windows": {}}
        for h in RECORD_HOURS:
            w = win[h].get(p.id) or {"readings": 0, "warning": 0, "critical": 0, "vitals": {}}
            w.setdefault("alerts", 0)
            row["windows"][str(h)] = w
        out["patients"].append(row)
    s.commit()
    return out


@app.get("/patients/{patient_id}")
def patient(patient_id: str, user: Clinician = Depends(current_user), s: Session = Depends(db)):
    out = _patient(own_patient(patient_id, user, s, "VIEW PATIENT"), s)
    s.commit()
    return out


@app.get("/patients/{patient_id}/readings")
def readings(patient_id: str, hours: float = 6, user: Clinician = Depends(current_user), s: Session = Depends(db)):
    own_patient(patient_id, user, s, f"VIEW HISTORY {hours:g}h")
    newest = s.scalar(select(func.max(Reading.sensor_time)).where(Reading.patient_id == patient_id))
    rows = []
    if newest:
        rows = s.scalars(select(Reading).where(Reading.patient_id == patient_id,
                                               Reading.sensor_time >= newest - timedelta(hours=min(hours, 24 * 7)))
                         .order_by(Reading.sensor_time)).all()      # always in sensor-time order (R9)
    s.commit()
    return [_reading(r) for r in rows]


@app.get("/patients/{patient_id}/alerts")
def patient_alerts(patient_id: str, user: Clinician = Depends(current_user), s: Session = Depends(db)):
    own_patient(patient_id, user, s, "VIEW ALERTS")
    rows = s.scalars(select(Alert).where(Alert.patient_id == patient_id).order_by(Alert.id.desc()).limit(200)).all()
    s.commit()
    return [_alert(a) for a in rows]


# ------------------------------------------------------------------ medical history (R6): the cloud record a doctor reads
def _risk_reasons(p: Patient) -> list[str]:
    """Why this patient is in their risk group, in plain words (the same points rule as rules.risk_group)."""
    why = [name for name, flag in (("hypertension", p.hypertension), ("diabetes", p.diabetes),
                                   ("arrhythmia", p.arrhythmia), ("COPD", p.copd)) if flag]
    if p.prior_admission:
        why.append("a previous hospital admission")
    if p.age >= 80:
        why.append("aged 80 or over (2 points)")
    elif p.age >= 65:
        why.append("aged 65 or over")
    return why


def _daily(rows: list[Reading]) -> list[dict]:
    """One line per day: how each vital ran and how much of the day was Warning or Critical."""
    days: dict[str, list[Reading]] = {}
    for r in rows:
        days.setdefault(r.sensor_time.date().isoformat(), []).append(r)
    out = []
    for day in sorted(days, reverse=True):
        rs = days[day]
        line = {"day": day, "readings": len(rs),
                "critical_minutes": sum(r.status == "Critical" for r in rs),
                "warning_minutes": sum(r.status == "Warning" for r in rs)}
        for v in rules.VITALS:
            xs = [getattr(r, v) for r in rs if getattr(r, v) is not None]
            line[v] = {"min": round(min(xs), 1), "mean": round(sum(xs) / len(xs), 1), "max": round(max(xs), 1)} if xs else None
        out.append(line)
    return out


def _episode(a: Alert) -> dict:
    """A past alert told as an event: what happened, for how long, and how fast someone responded."""
    end = a.ended_at or a.last_sensor_time
    response = None if a.acknowledged_at is None else round((a.acknowledged_at - a.opened_at).total_seconds())
    return {"alert_id": a.id, "level": a.level, "started": a.first_sensor_time.isoformat(), "ended": end.isoformat(),
            "ongoing": a.ended_at is None, "minutes": max(1, round((end - a.first_sensor_time).total_seconds() / 60) + 1),
            "vitals": a.vitals, "reasons": a.reasons, "confidence": a.confidence, "escalated": a.escalated_at is not None,
            "acknowledged_by": a.acknowledged_by, "response_seconds": response}


@app.get("/patients/{patient_id}/history")
def history(patient_id: str, days: int = 30, user: Clinician = Depends(current_user), s: Session = Depends(db)):
    """The patient's medical history in one request: profile, daily summaries, past episodes, limit changes, notes."""
    p = own_patient(patient_id, user, s, f"VIEW MEDICAL HISTORY {days}d")
    days = max(1, min(days, 90))
    newest = s.scalar(select(func.max(Reading.sensor_time)).where(Reading.patient_id == patient_id))
    first = s.scalar(select(func.min(Reading.sensor_time)).where(Reading.patient_id == patient_id))
    rows = []
    if newest:
        rows = s.scalars(select(Reading).where(Reading.patient_id == patient_id,
                                               Reading.sensor_time >= newest - timedelta(days=days))).all()
    episodes = s.scalars(select(Alert).where(Alert.patient_id == patient_id, Alert.kind == "clinical")
                         .order_by(Alert.first_sensor_time.desc()).limit(100)).all()
    changes = s.scalars(select(AuditLog).where(AuditLog.patient_id == patient_id,
                                               AuditLog.action.in_(["THRESHOLD CHANGED", "SPO2 SCALE CHANGED"]))
                        .order_by(AuditLog.id.desc()).limit(50)).all()
    notes = s.scalars(select(Note).where(Note.patient_id == patient_id).order_by(Note.id.desc()).limit(100)).all()
    _, points = rules.risk_group(p.age, p.hypertension, p.diabetes, p.arrhythmia, p.copd, p.prior_admission)
    out = {"profile": {"id": p.id, "age": p.age, "risk_group": p.risk_group, "risk_points": points,
                       "risk_reasons": _risk_reasons(p), "prior_admission": p.prior_admission, "spo2_scale": p.spo2_scale,
                       "conditions": [c for c in ("hypertension", "diabetes", "arrhythmia", "copd") if getattr(p, c)],
                       "monitored_since": first.isoformat() if first else None},
           "daily": _daily(rows), "episodes": [_episode(a) for a in episodes],
           "limit_changes": [{"at": a.at.isoformat(), "who": a.who, "action": a.action, "detail": a.detail} for a in changes],
           "notes": [{"id": n.id, "at": n.at.isoformat(), "author": n.author, "text": n.text} for n in notes]}
    s.commit()
    return out


class NoteIn(BaseModel):
    text: str = Field(min_length=3, max_length=500)


@app.post("/patients/{patient_id}/notes", status_code=201)
def add_note(patient_id: str, body: NoteIn, user: Clinician = Depends(current_user), s: Session = Depends(db)):
    """Add a clinical note. Notes are never edited or deleted: a correction is a new note (the record stays honest)."""
    own_patient(patient_id, user, s, "ADD NOTE")
    n = Note(patient_id=patient_id, author=user.username, text=body.text.strip())
    s.add(n)
    s.commit()
    return {"id": n.id, "at": n.at.isoformat(), "author": n.author, "text": n.text}


# ------------------------------------------------------------------ alerts (R4)
@app.get("/alerts")
def alerts(state: str = "open", user: Clinician = Depends(current_user), s: Session = Depends(db)):
    """Open alerts: level "page" (act now) or "review" (look when you can); kind "sensor" = data problem."""
    q = select(Alert).join(Patient, Patient.id == Alert.patient_id).where(Alert.state == state)
    if user.role == "clinician":
        q = q.where(Patient.clinician_id == user.id)
    elif user.role == "oncall":
        q = q.where(Alert.escalated_at.is_not(None))
    return [_alert(a) for a in s.scalars(q.order_by(Alert.id.desc()).limit(200)).all()]


@app.post("/alerts/{alert_id}/ack")
def acknowledge(alert_id: int, user: Clinician = Depends(current_user), s: Session = Depends(db)):
    a = s.get(Alert, alert_id)
    if a is None:
        raise HTTPException(404, "No such alert")
    own_patient(a.patient_id, user, s, f"ACK ALERT {alert_id}")
    if a.state == "open":
        a.state, a.acknowledged_by, a.acknowledged_at = "acknowledged", user.username, now()
    s.commit()
    return _alert(a)


@app.get("/notifications")
def notifications(user: Clinician = Depends(current_user), s: Session = Depends(db)):
    rows = s.scalars(select(Notification).where(Notification.to == user.username).order_by(Notification.id.desc()).limit(50)).all()
    return [{"at": n.at.isoformat(), "channel": n.channel, "text": n.text} for n in rows]


# ------------------------------------------------------------------ per-patient thresholds (R10)
class Limit(BaseModel):
    warn_low: float | None = None
    warn_high: float | None = None
    crit_low: float | None = None
    crit_high: float | None = None
    reason: str = Field(min_length=3, max_length=200)


@app.get("/patients/{patient_id}/thresholds")
def get_thresholds(patient_id: str, user: Clinician = Depends(current_user), s: Session = Depends(db)):
    own_patient(patient_id, user, s, "VIEW THRESHOLDS")
    rows = s.scalars(select(Threshold).where(Threshold.patient_id == patient_id)).all()
    s.commit()
    return {t.vital: {"warn_low": t.warn_low, "warn_high": t.warn_high, "crit_low": t.crit_low, "crit_high": t.crit_high,
                      "updated_by": t.updated_by, "updated_at": t.updated_at.isoformat()} for t in rows}


@app.put("/patients/{patient_id}/thresholds/{vital}")
def set_threshold(patient_id: str, vital: str, body: Limit, user: Clinician = Depends(current_user), s: Session = Depends(db)):
    if user.role == "oncall":
        raise HTTPException(403, "Only the assigned clinician or an admin can change limits")
    own_patient(patient_id, user, s, f"SET THRESHOLD {vital}")
    if vital not in pipeline.SAFE_BOUNDS:
        raise HTTPException(422, "Unknown vital")
    lo, hi = pipeline.SAFE_BOUNDS[vital]
    values = body.model_dump(exclude={"reason"})
    for name, x in values.items():
        if x is not None and not lo <= x <= hi:
            raise HTTPException(422, f"{name} must be between {lo} and {hi} for {vital}")
    order = [values[k] for k in ("crit_low", "warn_low", "warn_high", "crit_high") if values[k] is not None]
    if order != sorted(order):
        raise HTTPException(422, "Limits must be in order: crit_low <= warn_low <= warn_high <= crit_high")
    t = s.scalars(select(Threshold).where(Threshold.patient_id == patient_id, Threshold.vital == vital)).first()
    if t is None:
        t = Threshold(patient_id=patient_id, vital=vital)
        s.add(t)
    old = {k: getattr(t, k) for k in values}
    for k, x in values.items():
        setattr(t, k, x)
    t.updated_by, t.updated_at = user.username, now()
    pipeline.audit(s, user.username, "THRESHOLD CHANGED", patient_id, f"{vital}: {old} -> {values}; reason: {body.reason}")
    s.commit()
    return {"vital": vital, **values}


class Scale(BaseModel):
    spo2_scale: int = Field(ge=1, le=2)
    reason: str = Field(min_length=3, max_length=200)


@app.put("/patients/{patient_id}/spo2-scale")
def set_scale(patient_id: str, body: Scale, user: Clinician = Depends(current_user), s: Session = Depends(db)):
    if user.role == "oncall":
        raise HTTPException(403, "Only the assigned clinician or an admin can change this")
    p = own_patient(patient_id, user, s, "SET SPO2 SCALE")
    pipeline.audit(s, user.username, "SPO2 SCALE CHANGED", patient_id, f"{p.spo2_scale} -> {body.spo2_scale}; reason: {body.reason}")
    p.spo2_scale = body.spo2_scale
    s.commit()
    return {"spo2_scale": p.spo2_scale}


@app.get("/patients/{patient_id}/changes")
def patient_changes(patient_id: str, user: Clinician = Depends(current_user), s: Session = Depends(db)):
    """Who changed this patient's limits, when, from what to what, and why."""
    own_patient(patient_id, user, s, "VIEW LIMIT CHANGES")
    rows = s.scalars(select(AuditLog).where(AuditLog.patient_id == patient_id,
                                            AuditLog.action.in_(["THRESHOLD CHANGED", "SPO2 SCALE CHANGED"]))
                     .order_by(AuditLog.id.desc()).limit(50)).all()
    s.commit()
    return [{"at": a.at.isoformat(), "who": a.who, "action": a.action, "detail": a.detail} for a in rows]


@app.get("/rejected")
def rejected(user: Clinician = Depends(current_user), s: Session = Depends(db)):
    """Messages that broke the contract (loud failures). Clinicians see their own patients' only."""
    q = select(RejectedMessage).order_by(RejectedMessage.id.desc()).limit(200)
    if user.role != "admin":
        q = q.where(RejectedMessage.patient_id.in_(select(Patient.id).where(Patient.clinician_id == user.id)))
    return [{"at": r.at.isoformat(), "sensor_time": r.sensor_time.isoformat() if r.sensor_time else None,
             "patient_id": r.patient_id, "msg_id": r.msg_id, "problems": r.problems} for r in s.scalars(q).all()]


@app.get("/trace/{msg_id}")
def trace(msg_id: str, user: Clinician = Depends(current_user), s: Session = Depends(db)):
    """Follow one reading through the system by its msg_id (observability)."""
    if user.role != "admin":
        raise HTTPException(403, "Admins only")
    r = s.scalars(select(Reading).where(Reading.msg_id == msg_id)).first()
    rej = s.scalars(select(RejectedMessage).where(RejectedMessage.msg_id == msg_id)).all()
    alert = s.scalars(select(Alert).where(Alert.trigger_msg_id == msg_id)).all()
    notes = [n for a in alert for n in s.scalars(select(Notification).where(Notification.alert_id == a.id)).all()]
    return {"msg_id": msg_id, "stored": _reading(r) if r else None,
            "rejected": [{"at": x.at.isoformat(), "problems": x.problems} for x in rej],
            "alerts_opened": [_alert(a) for a in alert],
            "notifications": [{"at": n.at.isoformat(), "to": n.to, "channel": n.channel, "text": n.text} for n in notes]}


@app.get("/meta")
def meta(user: Clinician = Depends(current_user), s: Session = Depends(db)):
    at = pipeline.feed_now(s)
    newest = s.scalar(select(func.max(Reading.received_at)))
    idle = None if newest is None else round((now() - newest).total_seconds())      # wall clock: is ANY phone getting through?
    return {"feed_time": at.isoformat() if at else None, "seam": config.SEAM, "refresh_seconds": config.REFRESH_SECONDS,
            "silence_minutes": config.SILENCE_MIN, "seconds_since_any_reading": idle}


@app.get("/audit")
def audit_log(limit: int = 200, user: Clinician = Depends(current_user), s: Session = Depends(db)):
    if user.role != "admin":
        raise HTTPException(403, "Admins only")
    rows = s.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 1000))).all()
    return [{"at": a.at.isoformat(), "who": a.who, "action": a.action, "patient_id": a.patient_id, "detail": a.detail} for a in rows]


# ------------------------------------------------------------------ model (R3): called by the ingest worker
class PredictIn(BaseModel):
    patient: dict
    readings: list[dict] = Field(min_length=1, max_length=120)


@app.post("/predict", dependencies=[Depends(service)])
def predict(body: PredictIn):
    return model.predict(body.readings, body.patient)


@app.get("/model")
def model_card(user: Clinician = Depends(current_user)):
    import json
    return json.loads((model.MODELS / "model_card.json").read_text())
