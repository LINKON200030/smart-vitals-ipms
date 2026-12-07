# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""What happens to every reading that reaches the cloud (R4, R6, R9, R10).

check the contract (adapter) -> store once -> clean -> classify -> apply the patient's own limits
-> decide page / review / nothing -> open or update ONE alert per episode.
Every step logs the msg_id, so one reading can be traced from the phone to the alert.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Callable

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import config, contract, features, rules
from .db import Alert, AuditLog, Clinician, Notification, Patient, Reading, RejectedMessage, Threshold, now

log = logging.getLogger("smartvitals")

# Safety-net limits every patient starts with (ADR 6): the single-vital Critical bands of the points rule,
# checked on the 5-reading average. They cover what the model never saw in training (for example a slow
# heart rate on its own). A clinician can tailor them per patient (R10).
DEFAULT_LIMITS = {
    "heart_rate": {"crit_low": 40, "crit_high": 131},
    "spo2": {"crit_low": 91},
    "systolic_bp": {"crit_low": 90, "crit_high": 220},
    "temperature": {"crit_low": 35.0},
    "glucose": {"crit_low": 2.9, "crit_high": 20.1},
}
# A clinician may not set limits outside these safe bounds.
SAFE_BOUNDS = {"heart_rate": (30, 200), "spo2": (75, 100), "systolic_bp": (60, 250), "diastolic_bp": (30, 150),
               "temperature": (33.0, 42.0), "glucose": (2.0, 30.0)}


def default_limits(spo2_scale: int) -> dict:
    lim = {k: dict(v) for k, v in DEFAULT_LIMITS.items()}
    if spo2_scale == 2:
        lim["spo2"] = {"crit_low": 83}
    return lim


def parse_time(value) -> datetime:
    if isinstance(value, datetime):
        t = value
    else:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return t.astimezone(timezone.utc).replace(tzinfo=None) if t.tzinfo else t


def patient_dict(p: Patient) -> dict:
    return {"risk_group": p.risk_group, "diabetes": p.diabetes, "spo2_scale": p.spo2_scale}


def limits_for(s: Session, patient_id: str) -> dict:
    rows = s.scalars(select(Threshold).where(Threshold.patient_id == patient_id)).all()
    return {t.vital: {"warn_low": t.warn_low, "warn_high": t.warn_high, "crit_low": t.crit_low, "crit_high": t.crit_high}
            for t in rows}


def personal_ranges(s: Session, patient_id: str) -> dict:
    """Limits a clinician set for this patient (not the system defaults): {vital: (crit_low, crit_high)}."""
    rows = s.scalars(select(Threshold).where(Threshold.patient_id == patient_id, Threshold.updated_by != "system")).all()
    return {t.vital: (t.crit_low, t.crit_high) for t in rows}


def reject(s: Session, msg, problems: list[str]) -> dict:
    """A message that breaks the contract is refused LOUDLY: stored, counted and shown on the dashboard."""
    m = msg if isinstance(msg, dict) else {}
    try:
        t = parse_time(m["sensor_time"])
    except Exception:
        t = None
    pid = m.get("patient_id") if isinstance(m.get("patient_id"), str) else None
    s.add(RejectedMessage(patient_id=pid[:10] if pid else None, msg_id=str(m.get("msg_id", ""))[:64] or None,
                          sensor_time=t, problems=problems[:10]))
    s.commit()
    log.warning("msg=%s patient=%s REJECTED: %s", m.get("msg_id"), pid, "; ".join(problems))
    return {"result": "rejected", "problems": problems}


def _vitals(r) -> dict:
    return {v: getattr(r, v) for v in rules.VITALS}


def _smoothed(window: list[dict]) -> dict:
    """Average of the last 5 readings: limits are checked on this, so one noisy reading cannot trip them."""
    out = {}
    for v in rules.VITALS:
        vals = [r[v] for r in window[-5:] if not rules.missing(r.get(v))]
        out[v] = round(sum(vals) / len(vals), 1) if len(vals) >= 3 else None
    return out


def _notify(s: Session, alert: Alert, to: str, channel: str, text: str):
    s.add(Notification(alert_id=alert.id, to=to, channel=channel, text=text))
    log.warning("NOTIFY %s via %s: %s", to, channel, text)


def _open_alert(s: Session, patient_id: str, kind: str) -> Alert | None:
    return s.scalars(select(Alert).where(Alert.patient_id == patient_id, Alert.kind == kind, Alert.ended_at.is_(None))
                     .order_by(Alert.id.desc())).first()


def _raise(s: Session, p: Patient, kind: str, t: datetime, vitals: dict, reasons: list, confidence, edge: bool,
           level: str = "page", msg_id: str | None = None) -> Alert:
    """Open a new alert, or update the open one: never a second alert for the same episode.

    The alert keeps the vitals and reasons that first triggered it. A "review" alert is upgraded to a
    "page" if a later reading needs one; only pages notify the clinician.
    """
    who = s.get(Clinician, p.clinician_id).username
    alert = _open_alert(s, p.id, kind)
    if alert:
        alert.readings += 1
        alert.last_sensor_time = max(alert.last_sensor_time, t)
        alert.seen_on_phone = alert.seen_on_phone or edge
        if alert.level == "review" and level == "page":
            alert.level, alert.reasons, alert.vitals, alert.opened_at = "page", reasons, vitals, now()
            _notify(s, alert, who, "dashboard+email-stub", f"CRITICAL patient {p.id} at {t:%H:%M} UTC: " + "; ".join(reasons[:3]))
        return alert
    alert = Alert(patient_id=p.id, kind=kind, level=level, first_sensor_time=t, last_sensor_time=t, vitals=vitals,
                  reasons=reasons, confidence=confidence, seen_on_phone=edge, trigger_msg_id=msg_id)
    s.add(alert)
    s.flush()
    log.warning("msg=%s patient=%s ALERT %s opened: kind=%s level=%s", msg_id, p.id, alert.id, kind, level)
    if level == "page":
        what = "CRITICAL" if kind == "clinical" else "CHECK SENSOR"
        _notify(s, alert, who, "dashboard+email-stub", f"{what} patient {p.id} at {t:%H:%M} UTC: " + "; ".join(reasons[:3]))
    return alert


def _maybe_end(s: Session, patient_id: str, kind: str, t: datetime):
    alert = _open_alert(s, patient_id, kind)
    if alert and t - alert.last_sensor_time >= timedelta(minutes=config.EPISODE_GAP_MIN):
        alert.ended_at = t
        if kind == "sensor" and alert.state == "open":      # the data is good again: clear the notice by itself
            alert.state, alert.acknowledged_by, alert.acknowledged_at = "acknowledged", "auto: data recovered", now()


def process(s: Session, msg: dict, predict: Callable[[list, dict], dict], seam: str | None = None) -> dict:
    """Handle one reading. `predict(window, patient)` returns the model's answer (the API's /predict)."""
    original = msg
    msg, problems, adapted = contract.receive(msg, seam or config.SEAM)
    if msg is None:
        return reject(s, original, problems)
    p = s.get(Patient, msg.get("patient_id"))
    if p is None:
        return reject(s, msg, ["unknown patient_id"])
    if s.scalars(select(Reading.id).where(Reading.msg_id == msg["msg_id"])).first():
        return {"result": "duplicate"}
    try:
        t = parse_time(msg["sensor_time"])
    except (ValueError, TypeError):
        return reject(s, msg, ["sensor_time is not a valid time"])
    raw = {v: msg.get(v) if isinstance(msg.get(v), (int, float)) and not isinstance(msg.get(v), bool) else None
           for v in rules.VITALS}
    vitals, faults = rules.clean(raw)
    newest = s.scalars(select(Reading.sensor_time).where(Reading.patient_id == p.id)
                       .order_by(Reading.sensor_time.desc())).first()
    late = newest is not None and t < newest
    reading = Reading(msg_id=msg["msg_id"], patient_id=p.id, sensor_time=t, sensor_faults=faults, late=late,
                      edge_flag=bool(msg.get("edge_alert")), **vitals)
    # Read the recent readings and ask the model BEFORE writing anything. Nothing is locked while the model runs,
    # so the API is never kept waiting behind it (SQLite, used by the quick local demo, allows one writer at a time).
    earlier = s.scalars(select(Reading).where(Reading.patient_id == p.id, Reading.sensor_time <= t,
                                              Reading.sensor_time >= t - timedelta(minutes=90))
                        .order_by(Reading.sensor_time.desc(), Reading.id.desc()).limit(features.WINDOW - 1)).all()
    window = [_vitals(r) for r in reversed(earlier)] + [_vitals(reading)]
    answer = predict(window, patient_dict(p))
    limit_status, limit_why = rules.threshold_status(_smoothed(window), limits_for(s, p.id))
    ranges = personal_ranges(s, p.id)

    s.add(reading)
    try:
        s.flush()
    except IntegrityError:          # two copies arrived at the same moment
        s.rollback()
        return {"result": "duplicate"}
    reading.model_status, reading.confidence = answer["status"], answer["confidence"]
    reading.status = rules.more_severe(answer["status"], limit_status)
    reasons = (limit_why if limit_status == "Critical" else []) + answer.get("reasons", [])
    level = rules.alert_level(reading.status, limit_status, vitals, ranges)
    if level == "review":
        reasons = ["Unusual, but inside the range set for this patient: review, no page"] + reasons

    alert_id = None
    recent_enough = newest is None or t >= newest - timedelta(minutes=30)   # very old late readings never alert
    if recent_enough:
        if level != "none":
            alert_id = _raise(s, p, "clinical", t, vitals, reasons, answer["confidence"], reading.edge_flag,
                              level, msg["msg_id"]).id
        else:
            _maybe_end(s, p.id, "clinical", t)
        stuck = [v for v in ("heart_rate", "spo2") if features.stuck(window, v)]
        gone = [v for v in ("heart_rate", "spo2") if features.absent(window, v)]
        if faults or stuck or gone:
            why = [f"{rules.NAMES[v]} sent an impossible value ({raw[v]:g})" for v in faults]
            why += [f"{rules.NAMES[v]} has not changed for 10 readings" for v in stuck]
            why += [f"{rules.NAMES[v]} has been missing for 10 readings in a row" for v in gone]
            _raise(s, p, "sensor", t, raw, why, None, False, "page", msg["msg_id"])
        else:
            _maybe_end(s, p.id, "sensor", t)
    s.commit()
    log.info("msg=%s patient=%s stored status=%s model=%s level=%s adapted=%s", msg["msg_id"], p.id, reading.status,
             reading.model_status, level, adapted or "-")
    return {"result": "stored", "status": reading.status, "model_status": reading.model_status, "level": level,
            "alert_id": alert_id, "late": late, "faults": faults, "adapted": adapted}


def feed_now(s: Session) -> datetime | None:
    """The feed's own clock: the newest sensor time seen (the demo runs faster than the wall clock)."""
    return s.scalar(select(func.max(Reading.sensor_time)))


def check_silence(s: Session) -> list[str]:
    """Silence is a signal: a patient with no readings for SILENCE_MIN minutes gets a notice."""
    at = feed_now(s)
    flagged = []
    if at is None:
        return flagged
    started = s.scalar(select(func.min(Reading.sensor_time)))
    warming_up = (at - started).total_seconds() / 60 < config.SILENCE_MIN       # the feed has only just started
    for p in s.scalars(select(Patient)).all():
        last = s.scalar(select(func.max(Reading.sensor_time)).where(Reading.patient_id == p.id))
        quiet = None if last is None else (at - last).total_seconds() / 60
        if (last is not None and quiet < config.SILENCE_MIN) or (last is None and warming_up):
            continue
        open_notice = _open_alert(s, p.id, "sensor")
        if open_notice and any(r.startswith("No readings") for r in open_notice.reasons):
            continue
        rejected = s.scalar(select(func.count(RejectedMessage.id)).where(RejectedMessage.patient_id == p.id)) or 0
        why = "No readings stored for this patient" if last is None else f"No readings for {quiet:.0f} minutes"
        if rejected:
            why += f"; {rejected} message(s) from their phone were rejected (see Data quality)"
        if open_notice:
            open_notice.reasons = [why] + list(open_notice.reasons)
        else:
            _raise(s, p, "sensor", last or at, {}, [why], None, False, "page", None)
        flagged.append(p.id)
    s.commit()
    return flagged


def escalate_overdue(s: Session, at: datetime | None = None) -> list[int]:
    """Unacknowledged Critical alerts go to the on-call clinician (5 min High risk, 15 min others)."""
    at = at or now()
    done = []
    for alert in s.scalars(select(Alert).where(Alert.kind == "clinical", Alert.level == "page", Alert.state == "open",
                                               Alert.escalated_at.is_(None))).all():
        p = s.get(Patient, alert.patient_id)
        wait = config.ESCALATE_HIGH_S if p.risk_group == "High" else config.ESCALATE_OTHER_S
        if (at - alert.opened_at).total_seconds() >= wait:
            alert.escalated_at = at
            for oncall in s.scalars(select(Clinician).where(Clinician.role == "oncall")).all():
                _notify(s, alert, oncall.username, "pager-stub",
                        f"ESCALATED: Critical alert for {p.id} not acknowledged after {wait // 60} min")
            done.append(alert.id)
    s.commit()
    return done


def audit(s: Session, who: str, action: str, patient_id: str | None = None, detail: str = ""):
    s.add(AuditLog(who=who, action=action, patient_id=patient_id, detail=detail[:300]))
