# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""The `ingest` container: MQTT -> database -> model -> alerts (R2, R4, R6, R9).

Subscribes to every patient's topic, stores each message exactly once, asks the API for a prediction and
opens or updates alerts. A background loop escalates alerts nobody has acknowledged.

Run:  PYTHONPATH=src python ingest/worker.py
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import ssl
import threading
import time

import paho.mqtt.client as mqtt
import requests

from smartvitals import config, model, pipeline
from smartvitals.db import make_session_factory

log = logging.getLogger("ingest")
PREDICT = os.getenv("PREDICT", "api")      # "api" = call the api container; "local" = load the model here (tests)
SessionFactory = make_session_factory()
lock = threading.Lock()
stats = {"stored": 0, "duplicate": 0, "rejected": 0, "page_readings": 0}


def api_predict(window: list, patient: dict) -> dict:
    for attempt in range(5):
        try:
            r = requests.post(f"{config.API_URL}/predict", json={"patient": patient, "readings": window},
                              headers={"X-Service-Key": config.SERVICE_KEY}, timeout=5)
            r.raise_for_status()
            return r.json()
        except requests.RequestException as e:
            log.warning("predict failed (%s), retry %d", e, attempt + 1)
            time.sleep(1 + attempt)
    raise RuntimeError("API unreachable")


def handle(topic: str, payload: bytes):
    predict = model.predict if PREDICT == "local" else api_predict
    with lock, SessionFactory() as s:
        try:
            msg = json.loads(payload)
        except ValueError:
            out = pipeline.reject(s, {}, [f"not valid JSON (topic {topic})"])
        else:
            topic_patient = topic.split("/")[1] if topic.count("/") >= 2 else None
            if not isinstance(msg, dict) or msg.get("patient_id") != topic_patient:
                out = pipeline.reject(s, msg, ["patient_id does not match the topic it was sent on"])
            else:
                out = pipeline.process(s, msg, predict)
    stats[out["result"]] = stats.get(out["result"], 0) + 1
    if out.get("alert_id") and out.get("level") == "page":
        stats["page_readings"] += 1


def escalation_loop():
    while True:
        time.sleep(float(os.getenv("ESCALATION_CHECK_S", "10")))
        try:
            with lock, SessionFactory() as s:
                done = pipeline.escalate_overdue(s)
                quiet = pipeline.check_silence(s)
            if quiet:
                log.warning("no readings from %s", quiet)
            if done:
                log.warning("escalated alerts %s to on-call", done)
        except Exception:
            log.exception("escalation check failed")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="ingest-worker", clean_session=False)
    password = hmac.new(config.MQTT_SECRET.encode(), b"ingest", hashlib.sha256).hexdigest()[:32]
    c.username_pw_set("ingest", password)
    if config.MQTT_TLS_CA:
        c.tls_set(ca_certs=config.MQTT_TLS_CA, tls_version=ssl.PROTOCOL_TLS_CLIENT)

    def on_connect(client, _userdata, _flags, reason, _props):
        log.info("connected to broker: %s", reason)
        client.subscribe("smartvitals/+/vitals", qos=1)

    def on_message(_client, _userdata, m):
        try:
            handle(m.topic, m.payload)
        except Exception:
            log.exception("failed to process a message")

    c.on_connect, c.on_message = on_connect, on_message
    c.reconnect_delay_set(1, 10)
    while True:
        try:
            c.connect(config.MQTT_HOST, config.MQTT_PORT, keepalive=30)
            break
        except OSError as e:
            log.warning("broker not ready (%s), retrying", e)
            time.sleep(2)
    threading.Thread(target=escalation_loop, daemon=True).start()
    threading.Thread(target=lambda: [(time.sleep(30), log.info("totals %s", stats)) for _ in iter(int, 1)], daemon=True).start()
    c.loop_forever()


if __name__ == "__main__":
    main()
