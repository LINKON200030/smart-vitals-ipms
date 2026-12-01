# Test plan (Output 4)

29 automatic tests (`pytest -q`, about 40 seconds, all passing on 16 Nov 2026) plus 4 manual ones. They follow the test pyramid: many unit tests, some for each seam, few end to end.

## Week 8 set: `tests/test_system.py`

| ID | Requirement | What the test does | Expected | Pass? |
|---|---|---|---|---|
| T1 | R2, R7 | Run the simulator twice with the same seed | Identical data; all three classes present | Yes |
| T2 | R1 | Risk-group rule on example and simulated patients | Low, Medium and High all appear | Yes |
| T3 | R3 | Points rule incl. COPD SpO2 Scale 2 | SpO2 90% is Critical on Scale 1, Normal on Scale 2 | Yes |
| T4 | R3 | Model on 24 unseen patients | Critical recall ≥ 0.90, precision ≥ 0.70 (0.927 / 0.939) | Yes |
| T5 | R9 | A reading with every vital missing | No crash; a label is returned | Yes |
| T6 | R3 | Features in training vs in the API for the same reading | Identical | Yes |
| T7 | R4, R6 | 110 minutes with an infection episode | Exactly one alert with patient, vitals, time, reasons; closes after 15 quiet minutes; clinician notified | Yes |
| T8 | R9 | The same message twice | Stored once | Yes |
| T9 | R9 | SpO2 0 and heart rate 250 arrive | Blanked, data notice, no clinical alert | Yes |
| T10 | R9, R6 | Minute 3 arrives after minute 5 | Marked late; history in sensor-time order | Yes |
| T11 | R4 | Alert left unanswered, then acknowledged | Escalates to on-call once; never after acknowledgement | Yes |
| T12 | R5 | No token; wrong password; another clinician's patient; audit log as non-admin; `/predict` without key | 401, 401, 403 on four routes, 403, 401; refusal audited | Yes |
| T13 | R10 | Lower one patient's heart-rate limit; same readings for two patients | Only that patient alerts; impossible limit refused; change and reason audited | Yes |
| T14 | R9, R11 | Phone's safety-net tree | Critical reading flagged, Normal not | Yes |
| T15 | R5, R6 | Medical history after a 110-minute stay with one infection; add a note; another clinician tries to read and write | Day summary shows the fever, exactly one past episode with reasons, note saved (too-short note refused), other clinician gets 403 | Yes |

## Week 9 set (integration): `tests/test_week9.py`

| ID | Kind | What the test does | Expected | Pass? |
|---|---|---|---|---|
| U1 | unit | `schema_problems` on good, renamed, wrong-unit, incomplete and non-numeric messages | Lists exactly what breaks the contract | Yes |
| U2 | unit | `adapt` on an app 2.0 message; `to_mmol_l` | `SpO2` → `spo2`; 50 mg/dL → 2.8 mmol/L; unknown unit raises | Yes |
| U3 | unit | `alert_level` on six cases | page / review / none as in ADR 4 | Yes |
| U4 | unit | Chart gap rule | A break is inserted where readings are 10 minutes apart | Yes |
| U5 | unit | Missing-vital detector | Fires after 10 readings in a row without SpO2 | Yes |
| C1 | contract | App 2.0 sends SpO2 86.7 and glucose in mg/dL (adapter on) | History says 86.7 and mmol/L | Yes |
| C2 | contract | Same message, tolerant then strict | Tolerant: stored with SpO2 lost (silent). Strict: rejected and recorded (loud) | Yes |
| C3 | contract | Unknown field; missing fields; unknown patient | All rejected; visible at `GET /rejected` | Yes |
| C4 | API | Clinician sets a personal SpO2 range; readings at 88%, then 81% | 88%: review, nobody paged, never escalates. 81%: page. Limit shown as personal; change in history | Yes |
| C5 | API | One patient goes silent; one sends no SpO2 | Status `No data`, flags and data notices; notice clears when the phone returns | Yes |
| C6 | contract | Fields the dashboard declares it needs vs what the API sends; trace by `msg_id` | Nothing missing; trace shows reading → alert → notification; admin only | Yes |
| D1 | end to end | App 2.0 phone → adapter → model → alert → API → real dashboard script | "PAGE · P001" with reasons on screen; silent patient shown as CHECK DATA and NO DATA; Acknowledge works | Yes |
| D2 | end to end | API unreachable | Dashboard says nothing on screen is live | Yes |
| K1 | compose | Read `docker-compose.yml` | Six services; `api` and `db` publish no ports; dashboard has no database URL | Yes |

## Manual

| ID | Requirement | What I do | Result and evidence | Pass? |
|---|---|---|---|---|
| M1 | R2, R9 | Full pipeline over MQTT (local test broker, no TLS): 12 patients, 60 minutes, 3 phones on app 2.0, forced episode, 10-minute network cut, one phone switched off | 653 readings stored once; 12 duplicates dropped; app 2.0 SpO2 present in 176 of 180 readings; one page for the episode (34 Critical readings), also raised on the phone while offline; silent phone flagged; 0 rejected | Yes |
| M2 | R9 | Seam fault test, before and after the adapter | `docs/results/seam_test.md`: Critical readings not paged 36 (tolerant) → 3 (adapter) | Yes |
| M3 | R8 | Run the system, log in as dr.patel, open patients | Screenshots in `docs/results/screenshots/` (triage board, a paged patient, a silent patient) | Yes |
| M4 | R11 | `python scripts/setup.py` then `docker compose up --build` on a machine with Docker | **Not run yet** (the file validates with `docker compose config`; TLS and MQTT logins untested) | To do |

Add a test each time you find a bug, so it cannot come back.
