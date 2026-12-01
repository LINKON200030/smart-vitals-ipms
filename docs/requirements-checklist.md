# Requirements checklist

Every requirement and required output from the assessment brief. The wording is a summary: **the brief is the authority.**

## The system (rules and requirements)

| ID | The brief requires | Where in my system | Test (`docs/test-plan.md`) | Done |
|---|---|---|---|---|
| R1 | Patients grouped into Low, Medium and High risk | `rules.risk_group` (points for conditions, age, prior admission); shown on the dashboard; used by the model and by escalation times | T2 | [x] |
| R2 | Readings ingested continuously through an IoT-style feed | `simulator/device.py` publishes over MQTT (QoS 1) → `broker` → `ingest/worker.py`; message contract in `docs/api.md` | M1 | [x] |
| R3 | ML model classifies readings as Normal, Warning or Critical | `smartvitals/train.py`, `model.py`; gradient boosting on the last 15 minutes of readings | T4, T5, T6 | [x] |
| R4 | A Critical reading alerts the assigned clinician with patient ID, vitals and timestamp | `pipeline._raise`: one alert per episode, notification row, dashboard card with reasons; `escalate_overdue` | T7, T11 | [x] |
| R5 | Stored securely; clinicians see only their own patients | bcrypt passwords, JWT, `own_patient()` check on every patient route, audit log, secrets in `.env`, MQTT TLS + per-device login | T12 | [x] no patient view built |
| R6 | History of readings and alerts per patient | PostgreSQL tables `readings`, `alerts`, `thresholds`, `notifications`, `notes`, `audit_log`; **Medical history** tab and `GET /patients/{id}/history` (profile, day-by-day summaries, past episodes, limit changes, clinical notes) | T7, T10, T15 | [x] |
| R7 | Data protection respected; no real patient data | Simulated patients with made-up IDs only; `docs/ethics-security-checklist.md` | T1 | [x] |
| R8 | Vital-sign trends over time | `dashboard/app.py`: chart per vital on a shared time axis, 1 h to 7 days; gaps are never joined; the patient's own range as a band; ▼ page and ○ review markers | D1, U4, M3 | [x] |
| R9 | Missing, delayed or anomalous readings handled without false or missing alerts | Contract + adapter at the phone seam (`contract.py`); rejected messages stored and shown; impossible values blanked → data notice; frozen-sensor and missing-vital notices; silence → `No data`; duplicates stored once; late messages ordered by sensor time; offline buffer + phone safety net | T5, T8–T10, U1, U2, U5, C1–C3, C5, M1, M2 | [x] |
| R10 | Admin or clinician can set alert thresholds per patient | `PUT /patients/{id}/thresholds/{vital}` and SpO2 scale: own clinician or admin only, safe bounds, reason required, audited, history on the patient page; page / review / none (`rules.alert_level`); rule-band safety-net defaults | T13, U3, C4 | [x] |
| R11 | Emerging-technology architecture, justified | Edge/cloud split, MQTT, REST API, six containers; `docs/adr/` (7 decisions), `docs/approaches.md` | K1, M4 | [x] compose not yet run |

## What you hand in (required outputs)

| ID | The brief requires | Outcome | Where | Done |
|---|---|---|---|---|
| Output 1 | Critical evaluation of at least two approaches | LO1 | `docs/approaches.md`, `docs/results/` | [x] evidence ready; write-up in report to do |
| Output 2 | A working IPMS | LO2 | repository, demo | [x] |
| Output 3 | Ethical, security, privacy, sustainability and societal implications | LO3 | `docs/ethics-security-checklist.md`, report | [ ] notes ready; report section to write |
| Output 4 | Thorough testing with model metrics, screenshots and test cases | | `docs/test-plan.md`, `docs/results/` | [x] 29 tests pass; screenshots in `docs/results/screenshots/`; write-up in report to do |
| Output 5 | Technical report with Harvard referencing | LO3, LO4 | `docs/report/` | [ ] |
| Output 6 | 10-minute presentation and demonstration | LO4 | `docs/report/presentation-plan.md` | [ ] |
