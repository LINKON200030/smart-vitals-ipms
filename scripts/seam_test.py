# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""Seam fault test (Week 9, Task C): the same hour of traffic through three designs of the phone -> cloud seam.

20 patients for 60 minutes; 5 phones run "app 2.0" (sends "SpO2" not "spo2", and glucose in mg/dL).
  E tolerant: ignore what is not known      F strict: reject anything outside the contract
  G adapter : translate known changes, then check strictly (my design)

    PYTHONPATH=src python scripts/seam_test.py      -> docs/results/seam_test.md
"""
import logging
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select

from smartvitals import contract, model, pipeline, rules
from smartvitals.db import Alert, Clinician, Patient, Reading, RejectedMessage, Threshold, make_session_factory
from smartvitals.simulate import PatientStream, make_patients

ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 11, 16, 9, 0)
MINUTES = 60
logging.disable(logging.WARNING)


def run(mode: str):
    patients = make_patients(20, seed=44)
    Session = make_session_factory("sqlite:///:memory:")
    app2 = {p.patient_id for i, p in enumerate(patients) if i % 4 == 3}
    with Session() as s:
        s.add(Clinician(username="c1", password_hash="-", role="clinician"))
        s.flush()
        for p in patients:
            s.add(Patient(id=p.patient_id, age=p.age, hypertension=p.hypertension, diabetes=p.diabetes, arrhythmia=p.arrhythmia,
                          copd=p.copd, prior_admission=p.prior_admission, risk_group=p.risk_group, spo2_scale=p.spo2_scale,
                          clinician_id=1))
            for vital, lim in pipeline.default_limits(p.spo2_scale).items():
                s.add(Threshold(patient_id=p.patient_id, vital=vital, **lim))
        s.commit()
        streams = {p.patient_id: PatientStream(p, seed=900 + i, faults=True, episode_rate=0) for i, p in enumerate(patients)}
        on2 = [p for p in patients if p.patient_id in app2]
        plan = {}                                    # who deteriorates, and how
        plan[next(p for p in on2 if not p.diabetes).patient_id] = "respiratory"        # oxygen drop on an app 2.0 phone
        dia2 = [p for p in on2 if p.diabetes]
        if dia2:
            plan[dia2[0].patient_id] = "hypoglycaemia"                                 # glucose in mg/dL
        others = [p for p in patients if p.patient_id not in app2]
        plan[others[0].patient_id], plan[others[3].patient_id] = "infection", "arrhythmia"
        sent = critical = missed = false_page = 0
        missed_by = {}
        for minute in range(MINUTES):
            for p in patients:
                st = streams[p.patient_id]
                if minute == 15 and p.patient_id in plan:
                    st.force_episode(plan[p.patient_id], peak=1.0, ramp=8, hold=25, recover=10)
                row = st.step()
                if row["dropped"]:
                    continue
                msg = {"msg_id": f"{p.patient_id}-{minute:03d}", "patient_id": p.patient_id,
                       "sensor_time": (T0 + timedelta(minutes=minute)).isoformat(), **{v: row[v] for v in rules.VITALS}}
                if p.patient_id in app2:
                    msg = contract.as_app_2(msg)
                sent += 1
                out = pipeline.process(s, msg, model.predict, seam=mode)
                paged = out.get("level") == "page"
                if row["status"] == "Critical":
                    critical += 1
                    if not paged:
                        missed += 1
                        missed_by[p.patient_id] = missed_by.get(p.patient_id, 0) + 1
                elif paged:
                    false_page += 1
        pipeline.check_silence(s)
        stored = s.scalar(select(func.count(Reading.id)))
        return {"sent": sent, "stored": stored, "rejected": s.scalar(select(func.count(RejectedMessage.id))),
                "no_spo2": s.scalar(select(func.count(Reading.id)).where(Reading.spo2.is_(None))),
                "unmonitored": len(patients) - s.scalar(select(func.count(func.distinct(Reading.patient_id)))),
                "critical": critical, "missed": missed, "false_page": false_page,
                "pages": s.scalar(select(func.count(Alert.id)).where(Alert.kind == "clinical", Alert.level == "page")),
                "notices": s.scalar(select(func.count(Alert.id)).where(Alert.kind == "sensor")),
                "missed_by": missed_by, "app2": sorted(app2), "plan": plan,
                "why": {a.patient_id: (a.reasons or ["-"])[0] for a in s.scalars(select(Alert).where(
                    Alert.kind == "clinical", Alert.patient_id.in_(app2))).all()}}


def main():
    res = {m: run(m) for m in ("tolerant", "strict", "adapter")}
    e, f, g = res["tolerant"], res["strict"], res["adapter"]
    rows = [("Messages sent", "sent"), ("Stored", "stored"), ("Rejected (loud)", "rejected"),
            ("Stored with SpO2 missing", "no_spo2"), ("Patients with nothing stored", "unmonitored"),
            ("Truly Critical readings", "critical"), ("...of which NOT paged", "missed"),
            ("Readings paged that were not Critical", "false_page"), ("Clinical alerts opened (one per episode)", "pages"),
            ("Data-problem notices raised", "notices")]
    md = ["# Seam fault test: three ways to meet app 2.0 (measured)", "",
          f"20 simulated patients, {MINUTES} minutes. Phones on app 2.0: {', '.join(g['app2'])}. "
          f"Forced episodes from minute 15: {', '.join(f'{k} ({v})' for k, v in g['plan'].items())}. "
          "Generated by `scripts/seam_test.py`.", "",
          "| Result | E · tolerant (before) | F · strict contract | G · adapter + contract (my design) |", "| --- | --- | --- | --- |"]
    md += [f"| {label} | {e[k]} | {f[k]} | {g[k]} |" for label, k in rows]
    md += ["", "Critical readings not paged, by patient:", ""]
    md += [f"- **{name}**: " + (", ".join(f"{p} {n}" for p, n in sorted(r["missed_by"].items())) or "none")
           for name, r in (("E", e), ("F", f), ("G", g))]
    md += ["", "First reason shown to the clinician for alerts on app 2.0 phones:", ""]
    md += [f"- **{name}**: " + ("; ".join(f"{p}: {w}" for p, w in sorted(r["why"].items())) or "no alert")
           for name, r in (("E", e), ("F", f), ("G", g))]
    md.append("")
    (ROOT / "docs" / "results" / "seam_test.md").write_text("\n".join(md))
    print("\n".join(md))


if __name__ == "__main__":
    main()
