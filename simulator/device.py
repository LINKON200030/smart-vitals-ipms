# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""The `patient-device` container: simulated wearables + the edge gateway on each patient's phone (R2, R9).

For every patient, once per simulated minute:
  sensor reading -> range check -> de-duplicate -> (online) publish over MQTT, QoS 1
                                                -> (offline) keep in an encrypted buffer, run the
                                                   tiny safety-net model and alert locally if Critical
When the connection returns, the buffer is uploaded oldest-first and wiped.

Run:  PYTHONPATH=src python simulator/device.py         (settings: see .env.example)
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import random
import ssl
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import paho.mqtt.client as mqtt
from cryptography.fernet import Fernet

from smartvitals import config, contract, model, rules
from smartvitals.simulate import PatientStream, make_patients

log = logging.getLogger("device")
SECONDS_PER_MINUTE = float(os.getenv("SECONDS_PER_MINUTE", "1"))   # 60 = real time; 1 = fast demo
OUTAGE_AT = int(os.getenv("OUTAGE_AT", "-1"))                      # simulated minute a network cut starts (-1 = never)
OUTAGE_MINUTES = int(os.getenv("OUTAGE_MINUTES", "10"))
EPISODE_AT = int(os.getenv("EPISODE_AT", "-1"))                    # force a Critical episode for the first patient
EPISODE_KIND = os.getenv("EPISODE_KIND", "infection")
BUFFER_DIR = Path(os.getenv("BUFFER_DIR", "/tmp/smartvitals-buffer"))
RUN_MINUTES = int(os.getenv("RUN_MINUTES", "0"))                   # 0 = run for ever
APP2_EVERY = int(os.getenv("APP2_EVERY", "4"))                     # every 4th phone runs "app 2.0" (0 = none)
SILENT_PATIENT = os.getenv("SILENT_PATIENT", "")                   # this phone stops sending at SILENT_AT
SILENT_AT = int(os.getenv("SILENT_AT", "-1"))


def device_password(name: str) -> str:
    """Each device has its own MQTT password, derived from a secret that never leaves the server side."""
    return hmac.new(config.MQTT_SECRET.encode(), name.encode(), hashlib.sha256).hexdigest()[:32]


class Buffer:
    """Store-and-forward queue on the phone. Encrypted at rest and wiped after upload."""

    def __init__(self, path: Path, key: bytes):
        self.path, self.box = path, Fernet(key)
        path.parent.mkdir(parents=True, exist_ok=True)

    def add(self, msg: dict):
        with self.path.open("ab") as f:
            f.write(self.box.encrypt(json.dumps(msg).encode()) + b"\n")

    def drain(self) -> list[dict]:
        if not self.path.exists():
            return []
        msgs = [json.loads(self.box.decrypt(line)) for line in self.path.read_bytes().splitlines() if line]
        self.path.unlink()
        return msgs

    def __len__(self):
        return len(self.path.read_bytes().splitlines()) if self.path.exists() else 0


class Gateway:
    """The edge gateway for one patient."""

    def __init__(self, patient, stream: PatientStream, publish, key: bytes, start: datetime, app2: bool = False):
        self.p, self.stream, self.publish, self.start, self.app2 = patient, stream, publish, start, app2
        self.info = {"risk_group": patient.risk_group, "diabetes": patient.diabetes, "spo2_scale": patient.spo2_scale}
        self.buffer = Buffer(BUFFER_DIR / f"{patient.patient_id}.buf", key)
        self.sent_minutes: set[int] = set()
        self.critical_run = 0
        self.local_alerts = 0
        self.late_queue: list[tuple[int, dict]] = []

    def tick(self, online: bool, rng: random.Random):
        row = self.stream.step()
        if row["dropped"]:                          # sensor gap: nothing to send this minute
            return
        minute = row["minute"]
        if minute in self.sent_minutes:             # the sensor repeated itself: drop the copy
            return
        self.sent_minutes.add(minute)
        vitals = {v: row[v] for v in rules.VITALS}
        msg = {"msg_id": f"{self.p.patient_id}-{self.start:%Y%m%d%H%M%S}-{minute}", "patient_id": self.p.patient_id,
               "sensor_time": (self.start + timedelta(minutes=minute)).isoformat(), **vitals}
        cleaned, faults = rules.clean(vitals)
        if self.app2:                               # this phone's app drifted from the contract (Week 9 seam fault)
            msg = contract.as_app_2(msg)
        if faults:
            log.info("%s sensor fault on %s (sent on, flagged in the cloud)", self.p.patient_id, faults)

        if not online:
            # Safety net: the cloud model is unreachable, so the phone decides on its own.
            self.critical_run = self.critical_run + 1 if model.edge_critical(cleaned, self.info) else 0
            if self.critical_run == 2:              # two in a row, so one noisy reading does not alarm
                self.local_alerts += 1
                msg["edge_alert"] = True
                log.warning("%s LOCAL ALERT on phone (offline): %s", self.p.patient_id, cleaned)
            self.buffer.add(msg)
            return
        self.critical_run = 0
        for old in self.buffer.drain():             # back online: upload the backlog first, oldest first
            self.publish(self.p.patient_id, old)
        for due, late in [x for x in self.late_queue if x[0] <= minute]:
            self.publish(self.p.patient_id, late)   # a delayed message arrives out of order (R9)
            self.late_queue.remove((due, late))
        if rng.random() < 0.01:
            self.late_queue.append((minute + 3, msg))
            return
        self.publish(self.p.patient_id, msg)
        if rng.random() < 0.02:                     # the network re-sends a message (QoS 1 = at least once)
            self.publish(self.p.patient_id, msg)


def connect(name: str) -> mqtt.Client:
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"device-{name}")
    c.username_pw_set(name, device_password(name))
    if config.MQTT_TLS_CA:
        c.tls_set(ca_certs=config.MQTT_TLS_CA, tls_version=ssl.PROTOCOL_TLS_CLIENT)
    c.reconnect_delay_set(1, 10)
    c.connect_async(config.MQTT_HOST, config.MQTT_PORT, keepalive=30)
    c.loop_start()
    return c


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    patients = make_patients(config.DEMO_PATIENTS, config.DEMO_SEED)
    key_file = BUFFER_DIR / "buffer.key"
    BUFFER_DIR.mkdir(parents=True, exist_ok=True)
    if not key_file.exists():
        key_file.write_bytes(Fernet.generate_key())
        key_file.chmod(0o600)
    key = key_file.read_bytes()
    clients = {p.patient_id: connect(p.patient_id) for p in patients}
    start = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    sent = {"n": 0}

    def publish(pid: str, msg: dict):
        clients[pid].publish(f"smartvitals/{pid}/vitals", json.dumps(msg), qos=1)
        sent["n"] += 1

    seed0 = int(os.getenv("DEVICE_SEED", str(int(time.time()) % 100000)))
    gateways = [Gateway(p, PatientStream(p, seed=seed0 + i), publish, key, start, app2=bool(APP2_EVERY) and i % APP2_EVERY == APP2_EVERY - 1)
                for i, p in enumerate(patients)]
    rng = random.Random(seed0)
    log.info("%d patients, 1 simulated minute every %.1fs, broker %s:%s", len(patients), SECONDS_PER_MINUTE,
             config.MQTT_HOST, config.MQTT_PORT)
    minute = 0
    while RUN_MINUTES == 0 or minute < RUN_MINUTES:
        tick_start = time.time()
        if minute == EPISODE_AT:
            gateways[0].stream.force_episode(EPISODE_KIND, peak=1.0, ramp=8, hold=25, recover=15)
            log.info("%s: forced %s episode starts", patients[0].patient_id, EPISODE_KIND)
        outage = OUTAGE_AT >= 0 and OUTAGE_AT <= minute < OUTAGE_AT + OUTAGE_MINUTES
        if minute == OUTAGE_AT:
            log.warning("NETWORK CUT for %d simulated minutes", OUTAGE_MINUTES)
        if OUTAGE_AT >= 0 and minute == OUTAGE_AT + OUTAGE_MINUTES:
            log.warning("NETWORK BACK: uploading %d buffered readings", sum(len(g.buffer) for g in gateways))
        for g in gateways:
            if g.p.patient_id == SILENT_PATIENT and 0 <= SILENT_AT <= minute:
                continue                            # phone switched off: the cloud must notice the silence
            g.tick(online=not outage and clients[g.p.patient_id].is_connected(), rng=rng)
        minute += 1
        if minute % 10 == 0:
            log.info("minute %d: %d messages sent, %d buffered, %d local alerts", minute, sent["n"],
                     sum(len(g.buffer) for g in gateways), sum(g.local_alerts for g in gateways))
        time.sleep(max(0.0, SECONDS_PER_MINUTE - (time.time() - tick_start)))
    time.sleep(2)
    for c in clients.values():
        c.loop_stop()
        c.disconnect()


if __name__ == "__main__":
    main()
