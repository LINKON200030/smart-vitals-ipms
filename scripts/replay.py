# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""Feed simulated readings straight into the pipeline (no MQTT), one simulated minute per second.

Used by scripts/run_local.sh so the dashboard has live data without Docker. Patient P001 deteriorates at minute 5; every 4th phone (P003, P007, P011) is on "app 2.0"; P006's phone (one of Dr Patel's patients) goes silent at minute 35.
"""
import os
import time
from datetime import datetime, timedelta, timezone

from smartvitals import config, contract, model, pipeline, rules, seed
from smartvitals.db import make_session_factory
from smartvitals.simulate import PatientStream, make_patients

Session = make_session_factory()
patients = make_patients(config.DEMO_PATIENTS, config.DEMO_SEED)
streams = [PatientStream(p, seed=300 + i) for i, p in enumerate(patients)]
start = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
speed = float(os.getenv("SECONDS_PER_MINUTE", "1"))
with Session() as s:
    seed.seed(s)
minute = 0
while True:
    if minute == 5:
        streams[0].force_episode("infection", peak=1.0, ramp=8, hold=25, recover=15)
    with Session() as s:
        for p, st in zip(patients, streams):
            row = st.step()
            i = patients.index(p)
            if row["dropped"] or (i == 5 and minute >= 35):      # P006's phone goes silent at minute 35
                continue
            msg = {"msg_id": f"{p.patient_id}-{start:%H%M%S}-{minute}", "patient_id": p.patient_id,
                   "sensor_time": (start + timedelta(minutes=minute)).isoformat(), **{v: row[v] for v in rules.VITALS}}
            if i % 4 == 2:                                      # every 4th phone (P003, P007, P011) is on "app 2.0"
                msg = contract.as_app_2(msg)
            pipeline.process(s, msg, model.predict)
        pipeline.escalate_overdue(s)
        pipeline.check_silence(s)
    minute += 1
    time.sleep(speed)
