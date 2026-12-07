# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""Database tables (R6: every reading, alert, acknowledgement and threshold change is kept)."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint,
                        create_engine, event, inspect, text)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool

from . import config


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)   # stored as naive UTC


class Base(DeclarativeBase):
    pass


class Clinician(Base):
    __tablename__ = "clinicians"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    password_hash: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(20), default="clinician")   # clinician | oncall | admin


class Patient(Base):
    __tablename__ = "patients"
    id: Mapped[str] = mapped_column(String(10), primary_key=True)        # made-up ID such as P001: no names
    age: Mapped[int] = mapped_column(Integer)
    hypertension: Mapped[bool] = mapped_column(Boolean, default=False)
    diabetes: Mapped[bool] = mapped_column(Boolean, default=False)
    arrhythmia: Mapped[bool] = mapped_column(Boolean, default=False)
    copd: Mapped[bool] = mapped_column(Boolean, default=False)
    prior_admission: Mapped[bool] = mapped_column(Boolean, default=False)
    risk_group: Mapped[str] = mapped_column(String(10))
    spo2_scale: Mapped[int] = mapped_column(Integer, default=1)
    clinician_id: Mapped[int] = mapped_column(ForeignKey("clinicians.id"), index=True)


class Reading(Base):
    __tablename__ = "readings"
    __table_args__ = (UniqueConstraint("msg_id", name="uq_reading_msg"),)   # a duplicate message is stored once
    id: Mapped[int] = mapped_column(primary_key=True)
    msg_id: Mapped[str] = mapped_column(String(64))
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    sensor_time: Mapped[datetime] = mapped_column(DateTime, index=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    heart_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    spo2: Mapped[float | None] = mapped_column(Float, nullable=True)
    systolic_bp: Mapped[float | None] = mapped_column(Float, nullable=True)
    diastolic_bp: Mapped[float | None] = mapped_column(Float, nullable=True)
    temperature: Mapped[float | None] = mapped_column(Float, nullable=True)
    glucose: Mapped[float | None] = mapped_column(Float, nullable=True)
    model_status: Mapped[str] = mapped_column(String(10), default="Normal")
    status: Mapped[str] = mapped_column(String(10), default="Normal")        # final: model or patient limits
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    sensor_faults: Mapped[list] = mapped_column(JSON, default=list)
    late: Mapped[bool] = mapped_column(Boolean, default=False)
    edge_flag: Mapped[bool] = mapped_column(Boolean, default=False)          # the phone raised a local alert


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10), default="clinical")        # clinical | sensor
    level: Mapped[str] = mapped_column(String(10), default="page")           # page (call now) | review (dashboard)
    trigger_msg_id: Mapped[str | None] = mapped_column(String(64), nullable=True)   # trace: which reading opened it
    state: Mapped[str] = mapped_column(String(15), default="open")           # open | acknowledged
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=now)       # when the cloud raised it
    first_sensor_time: Mapped[datetime] = mapped_column(DateTime)
    last_sensor_time: Mapped[datetime] = mapped_column(DateTime)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    readings: Mapped[int] = mapped_column(Integer, default=1)
    vitals: Mapped[dict] = mapped_column(JSON, default=dict)
    reasons: Mapped[list] = mapped_column(JSON, default=list)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    seen_on_phone: Mapped[bool] = mapped_column(Boolean, default=False)
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    acknowledged_by: Mapped[str | None] = mapped_column(String(50), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Threshold(Base):
    __tablename__ = "thresholds"
    __table_args__ = (UniqueConstraint("patient_id", "vital", name="uq_threshold"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    vital: Mapped[str] = mapped_column(String(20))
    warn_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    warn_high: Mapped[float | None] = mapped_column(Float, nullable=True)
    crit_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    crit_high: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_by: Mapped[str] = mapped_column(String(50), default="system")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Notification(Base):
    """Stub for email/SMS/pager: in the prototype a notification is a row here and a log line."""
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("alerts.id"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=now)
    to: Mapped[str] = mapped_column(String(50))
    channel: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(String(300))


class Note(Base):
    """A clinician's note on a patient: part of the medical history the doctor reads before acting (R6)."""
    __tablename__ = "notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=now)
    author: Mapped[str] = mapped_column(String(50))
    text: Mapped[str] = mapped_column(String(500))


class RejectedMessage(Base):
    """A message that broke the contract. Kept so a rejection is LOUD: counted and shown, never lost."""
    __tablename__ = "rejected_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=now)
    sensor_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    patient_id: Mapped[str | None] = mapped_column(String(10), nullable=True, index=True)
    msg_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    problems: Mapped[list] = mapped_column(JSON, default=list)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=now)
    who: Mapped[str] = mapped_column(String(50))
    action: Mapped[str] = mapped_column(String(40))
    patient_id: Mapped[str | None] = mapped_column(String(10), nullable=True)
    detail: Mapped[str] = mapped_column(String(300), default="")


def make_engine(url: str | None = None):
    url = url or config.DATABASE_URL
    if url.startswith("sqlite") and ":memory:" in url:
        return create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    if url.startswith("sqlite"):
        # The quick local demo has two writers (the feed and the API) on one SQLite file. In WAL mode readers never
        # wait for a writer, so a page never stalls behind the feed; writers still wait their turn (up to 30 s)
        # instead of failing with "database is locked". Docker uses PostgreSQL and never needs this.
        engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

        @event.listens_for(engine, "connect")
        def _wal(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.close()
        return engine
    return create_engine(url, pool_pre_ping=True)


def migrate(engine) -> None:
    """Add columns that newer versions introduced to tables that already exist (a tiny migration)."""
    insp = inspect(engine)
    for table in Base.metadata.sorted_tables:
        if not insp.has_table(table.name):
            continue
        have = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name not in have:
                ddl = f"ALTER TABLE {table.name} ADD COLUMN {col.name} {col.type.compile(engine.dialect)}"
                if col.name == "level":
                    ddl += " DEFAULT 'page'"
                with engine.begin() as conn:
                    conn.execute(text(ddl))


def make_session_factory(url: str | None = None):
    engine = make_engine(url)
    Base.metadata.create_all(engine)
    migrate(engine)
    return sessionmaker(engine, expire_on_commit=False)
