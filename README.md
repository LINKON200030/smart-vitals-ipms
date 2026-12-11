# Smart Vitals: Intelligent Patient Monitoring System

> A prototype that streams simulated patient vital signs, classifies each reading as Normal, Warning or Critical, alerts the assigned clinician, and shows trends on a clinician dashboard.

**Student:** Shahadat Hossain · **Student ID:** 98165624 · **Course:** BSc Computer Science · **Module:** CMS22301 Intelligent Systems and Emerging Technologies · Ravensbourne University London

## What it does
MedLink's patients wear sensors at home. Every minute their phone sends heart rate, SpO2, blood pressure, temperature and (for diabetic patients) glucose to the cloud. Each message is checked against a written contract (an adapter translates known changes from newer phone apps; anything else is rejected loudly). A machine learning model, backed by per-patient limits, labels each reading Normal, Warning or Critical. A Critical reading pages the patient's assigned clinician once per episode, with the patient ID, the vitals, the time and the reasons; if nobody acknowledges it, it escalates to the on-call clinician. If the unusual vitals are inside a range the clinician set for that patient, it becomes a review instead of a page. Clinicians log in to a triage board (a calm black-and-white design with light and dark mode, a sidebar for Triage board, Alerts and Audit for admins, and a top bar with search, alerts and a light/dark switch) and see only their own patients, sorted into four lanes by urgency (Act now, Review, Check data, Stable). Each card shows a short summary (heart rate, the real last hour, three numbers and one line of why), with the full description behind Open; silence, missing oxygen readings and rejected messages are shown as loudly as alerts. A Patients page shows every patient as a card: dr.patel looks after P001–P006 and dr.jones P007–P012, so the other clinician's patients appear locked; clicking one asks the API, which refuses with 403 and writes the attempt to the audit log, and a pop-up says the patient is not assigned to you. A Records page lists all your patients with their 1, 2, 6, 12, 24 and 48-hour summaries side by side (overview or one vital at a time, with a CSV download). A patient page adds smooth live trend charts (with the patient's limits drawn as dashed lines), the patient's medical history (profile and why they are in their risk group, day-by-day summaries, past episodes with response times, limit changes, clinical notes), alerts and per-patient limits.

It is an educational prototype on simulated patients. It is not a medical device.

## Architecture
![Architecture](docs/architecture.png)

![Dashboard](docs/results/screenshots/dashboard_home.png)

Six containers (`docker-compose.yml`):

| Container | What it does | Code |
|---|---|---|
| `patient-device` | Simulated wearables + the edge gateway on each phone: range check, de-duplication, encrypted offline buffer, tiny safety-net model | `simulator/device.py` |
| `broker` | Mosquitto MQTT, TLS only, one login per device, each device may publish only to its own topic | `broker/` |
| `ingest` | Checks the contract (adapter), stores each message once, asks the API for a prediction, decides page / review, opens/updates alerts, escalates, flags silent phones | `ingest/worker.py`, `src/smartvitals/pipeline.py`, `contract.py` |
| `api` | FastAPI: login (JWT), own-patients access control, history, alerts, thresholds, the model's `/predict` | `app/main.py` |
| `db` | PostgreSQL: readings, alerts, thresholds, notifications, audit log | `src/smartvitals/db.py` |
| `dashboard` | Clinician triage board (Streamlit with custom HTML/SVG tiles); talks only to the API | `dashboard/app.py` |

Shared logic lives in `src/smartvitals/` (simulator, rule, contract, features, training, pipeline). The contract at each seam: [`docs/api.md`](docs/api.md). Decisions and their evidence: [`docs/adr/`](docs/adr/) (7 records).

## How the requirements are met
[`docs/requirements-checklist.md`](docs/requirements-checklist.md) maps R1–R11 to code and tests.

## Data
Simulated by `src/smartvitals/simulate.py` (fixed seed, so it is repeatable): [`data/DATA_CARD.md`](data/DATA_CARD.md). No real patient data is used.

## Model and results (24 test patients the model never saw)
| Measure | Most-frequent baseline | NEWS2-style rule (no ML) | My model | My target |
|---|---|---|---|---|
| Recall for Critical | 0.00 | 0.91 | **0.93** | ≥ 0.90 |
| Precision for Critical | 0.00 | 0.64 | **0.94** | ≥ 0.70 |
| F1 (macro) | 0.32 | 0.79 | **0.92** | |
| Accuracy | 0.94 | 0.96 | 0.99 | |

The baseline is 94% accurate and never raises an alert, which is why recall is the main measure. With the safety-net limits added (ADR 6) the whole system reaches recall 0.955 at precision 0.912.

| Evidence | File |
|---|---|
| Model comparison, confusion matrix, fairness, sensor faults | [`docs/results/model_comparison.md`](docs/results/model_comparison.md) |
| Edge vs cloud vs split | [`docs/results/edge_vs_cloud.md`](docs/results/edge_vs_cloud.md) |
| Seam fault test: tolerant vs strict vs adapter | [`docs/results/seam_test.md`](docs/results/seam_test.md) |
| Model probe: blind spots and the safety net | [`docs/results/model_probe.md`](docs/results/model_probe.md) |
| Polling cost | [`docs/results/polling_cost.md`](docs/results/polling_cost.md) |

## How to run it
```bash
pip install -r requirements.txt
pytest -q                                   # 29 tests, about 40 seconds

# Full system (needs Docker)
python scripts/setup.py                     # creates .env, TLS certificates and MQTT logins; prints the demo passwords
docker compose up --build                   # then open http://localhost:8501
# "password authentication failed" for the db? The database volume is from an older .env.
# Reset it with:  docker compose down -v   then   docker compose up --build

# Quick look without Docker or MQTT (SQLite, readings fed straight into the pipeline)
sh scripts/run_local.sh                     # logins: dr.patel / patel-demo-1, dr.jones / jones-demo-1,
                                            #         oncall / oncall-demo-1, admin / admin-demo-1

# Re-create the data and the model
PYTHONPATH=src python -m smartvitals.simulate --patients 120 --hours 48 --out data/vitals.csv
PYTHONPATH=src python -m smartvitals.train
PYTHONPATH=src python scripts/edge_vs_cloud.py
PYTHONPATH=src python scripts/seam_test.py
PYTHONPATH=src python scripts/probe_model.py
PYTHONPATH=src python scripts/polling_cost.py
```
In the Docker demo, patient P001 starts to deteriorate at simulated minute 5, P006's phone (one of Dr Patel's patients) goes silent at minute 30, the network is cut for 10 minutes at minute 40, and every 4th phone runs "app 2.0" (change these in `.env`). One simulated minute passes per second. Set `SEAM=tolerant` to see the silent failure the adapter prevents.

## Assumptions and limitations
[`docs/assumptions.md`](docs/assumptions.md). The main limits:
- Trained on simulated patients only; labels come from a NEWS2-inspired rule on the simulator's true values. It would need validation on approved real data before any real use.
- The full six-container Docker stack with TLS has been run end to end on a laptop (test M4), as well as the tests and the full MQTT pipeline.
- Silence is measured on the feed's own clock, so if every phone stops at once only the "no reading from any phone" banner shows it.
- A personal range has no review date or second sign-off; a wrongly set range could downgrade a real page to a review.
- No patient view; the dashboard is served over HTTP inside the demo (a real deployment needs HTTPS in front); login has no rate limit; the phone's buffer key is stored beside the buffer.
- Cloud deployment is planned (UK region) but the prototype runs on one machine.

## AI Use Case Declaration

I use Anthropic Claude (Claude.ai) mainly for research, clarifying complex information, understanding code when I'm stuck, and getting quick explanations or help with small technical research tasks.

## References
Harvard style: [`docs/report/references.md`](docs/report/references.md).
