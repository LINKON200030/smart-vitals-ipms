# Contracts: what each part hands to the next

A seam is where two parts hand data to each other. Each seam here has a written contract and a test.

## Seam 1: phone → cloud (MQTT message)

Topic `smartvitals/{patient_id}/vitals`, QoS 1, JSON. Checked by `src/smartvitals/contract.py`.

| Field | Type | Unit | Required | Notes |
|---|---|---|---|---|
| `msg_id` | string | | yes | unique per reading; a second copy is stored once; also the trace ID |
| `patient_id` | string | | yes | must equal the patient in the topic |
| `sensor_time` | ISO 8601 | UTC | yes | when the sensor took the reading |
| `heart_rate` | number or null | bpm | no | |
| `spo2` | number or null | % | no | |
| `systolic_bp`, `diastolic_bp` | number or null | mmHg | no | |
| `temperature` | number or null | °C | no | |
| `glucose` | number or null | **mmol/L** | no | diabetic patients only |
| `glucose_unit` | string | | no | must be `mmol/L` if present |
| `app_version`, `edge_alert` | string, bool | | no | |

**What a missing value means:** `null` or an absent vital means "the sensor gave no value". It is never treated as normal: the model receives it as missing, the chart shows a gap, and ten in a row raise a data notice.

**Anything else is rejected** (stored in `rejected_messages`, counted on the dashboard). Unknown fields are not ignored, because ignoring them is how a renamed vital silently disappears.

**Known drift, translated by the adapter before the check:** "app 2.0" sends `SpO2` instead of `spo2`, and glucose in mg/dL with `glucose_unit: "mg/dL"`. The adapter renames the field and divides by 18. A unit is only ever converted when the phone states it; it is never guessed from the size of the number.

`SEAM=tolerant | strict | adapter` switches the design, for the before/after test in `docs/results/seam_test.md`.

## Seam 2: ingest → API (model)

`POST /predict` with header `X-Service-Key`. Body: `{"patient": {"risk_group", "diabetes", "spo2_scale"}, "readings": [up to 120 readings, oldest first, contract units]}`. Reply: `{"status", "confidence", "probabilities", "reasons"}`. Training and serving build features with the same function (test T6).

## Seam 3: API → dashboard (REST, JSON, `Authorization: Bearer <JWT>`)

The dashboard never reads the database. The fields it relies on are listed in `dashboard/app.py` (`NEEDS_FROM_PATIENTS`) and checked against the API in `test_c6_dashboard_contract_and_trace` (a consumer-driven contract test).

| Method and path | Returns | Errors |
|---|---|---|
| `POST /auth/login` | token, role | 401 |
| `GET /meta` | `feed_time`, `refresh_seconds`, `seconds_since_any_reading` | 401 |
| `GET /board` | everything the triage board needs in one request: own patients (as below) each with `strip` (the last 60 minutes, one slot per minute, `null` where nothing arrived) and the open alerts | 401 |
| `GET /patients` | own patients: `status`, `last_reading`, `open_alerts`, `open_reviews`, `personal_limits`, `data_quality` | 401 |
| `GET /patients/{id}/history?days=` | the medical history in one request: `profile` (with `risk_reasons`), `daily` (lowest, average, highest of each vital and Critical/Warning minutes per day), `episodes` (past alerts with duration and response time), `limit_changes`, `notes` | 401, 403 not your patient |
| `POST /patients/{id}/notes` `{text}` | add a clinical note (3 to 500 characters); notes are never edited or deleted | 401, 403, 422 |
| `GET /patients/{id}` · `/readings?hours=` · `/alerts` · `/thresholds` · `/changes` | one patient's details, history in sensor-time order, alerts, limits, limit-change history | 401, 403 not your patient |
| `GET /alerts?state=open` | alerts with `kind` (clinical, sensor) and `level` (page, review) | 401 |
| `POST /alerts/{id}/ack` | the alert | 401, 403, 404 |
| `PUT /patients/{id}/thresholds/{vital}` · `PUT /patients/{id}/spo2-scale` | new limits | 403 not your patient / on-call; 422 no reason, impossible or out-of-order range |
| `GET /rejected` | contract failures for your patients | 401 |
| `GET /audit` · `GET /trace/{msg_id}` | admin only | 403 |

**What "status" means:** the final status of the newest reading, **or `No data`** when nothing has arrived for 15 minutes. `data_quality.flags` lists anything that makes the status less trustworthy (silence, SpO2 missing in 20%+ of the last hour, rejected messages).
