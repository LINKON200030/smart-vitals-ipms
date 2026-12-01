# Data card

**No real patient data is used anywhere in this project** (brief, requirement 7): every patient, reading and label is simulated.

| | |
|---|---|
| **Type** | Simulated by my own code: `src/smartvitals/simulate.py`, seed 7 (training) and seed 99 (live demo patients) |
| **Licence** | My own code and data |
| **How readings are made** | One reading per patient per minute: heart rate, SpO2, systolic and diastolic BP, temperature; glucose for diabetic patients only. Each patient has their own baseline, a slow random drift and a day/night rhythm. Sensor noise is added on top. |
| **How labels are made** | Deterioration episodes (infection, hypoglycaemia, hypertensive crisis, arrhythmia, respiratory) move the patient's **true** vitals. Each minute is labelled from the true values with a points rule inspired by NEWS2 (Royal College of Physicians, 2017): Critical = 5+ points or any single 3; Warning = 2–4 points. Glucose bands and the SBP ≥ 180 band are my own. COPD patients use NEWS2 SpO2 Scale 2. The model only sees the noisy readings. |
| **Patients and risk groups** | 120 patients, 48 hours each. Risk group from a points rule (conditions, age, prior admission): 49 Low, 49 Medium, 22 High. Higher risk means more episodes. |
| **Problems built in to test R9** | Single missing values (2% per vital); whole messages lost for 5–30 minutes; impossible values (0.3%: e.g. SpO2 0, heart rate 250); frozen sensors (10–40 minutes); movement artefacts (SpO2 dips 4–9 points for 1–3 minutes). Duplicates (2%), late messages (1%, 3 minutes) and network cuts are added by the live device, not stored in the CSV. |
| **Rows and columns** | 345,600 patient-minutes, 337,536 readings sent. Normal 92.2%, Warning 4.4%, Critical 3.4%. |
| **Where it is stored** | `data/vitals.csv` (39 MB, git-ignored; re-create it with the command in the README) and `data/vitals_patients.csv` |

## How the NEWS2 bands are used
Each simulated reading gets points per vital from the NEWS2 chart (Royal College of Physicians, 2017), then a label.

| Vital | 3 points | 2 points | 1 point | 0 points | 1 point | 2 points | 3 points | Source |
|---|---|---|---|---|---|---|---|---|
| Heart rate (bpm) | ≤ 40 | | 41–50 | 51–90 | 91–110 | 111–130 | ≥ 131 | NEWS2 |
| SpO2 Scale 1 (%) | ≤ 91 | 92–93 | 94–95 | ≥ 96 | | | | NEWS2 |
| SpO2 Scale 2, COPD (%) | ≤ 83 | 84–85 | 86–87 | ≥ 88 | | | | NEWS2 (on air) |
| Systolic BP (mmHg) | ≤ 90 | 91–100 | 101–110 | 111–179 | | 180–219 | ≥ 220 | NEWS2; 180–219 band is mine |
| Temperature (°C) | ≤ 35.0 | | 35.1–36.0 | 36.1–38.0 | 38.1–39.0 | ≥ 39.1 | | NEWS2 |
| Glucose (mmol/L) | < 3.0 | 3.0–3.9 | | 4.0–10.0 | 10.1–15.0 | 15.1–20.0 | > 20.0 | my own bands |

**Label:** Critical = 5 or more points, or 3 points on any one vital. Warning = 2 to 4 points. Normal = 0 to 1.
NEWS2 also scores breathing rate, consciousness and extra oxygen; a home wearable does not measure these, so they are left out.

## Columns
| Column | Meaning | Units | Notes |
|---|---|---|---|
| `patient_id` | Made-up ID | | P001… |
| `minute` | Minutes since the start | min | |
| `status` | Label | | Normal / Warning / Critical, from the true values |
| `episode`, `severity` | Hidden episode type and how far along it is (0–1) | | for analysis only, never a model input |
| `fault`, `dropped` | Which sensor problem was injected; `dropped` = message never sent | | for analysis only |
| `heart_rate`, `spo2`, `systolic_bp`, `diastolic_bp`, `temperature`, `glucose` | What the sensor reported | bpm, %, mmHg, mmHg, °C, mmol/L | may be empty or impossible |
| `true_*` | The hidden true value | | used only to make labels |
| `risk_group`, `diabetes`, `copd`, `spo2_scale` | Patient details | | |

## Known limitations
The simulator is my own idea of illness, not real physiology: episodes have simple shapes, vitals move together in fixed ways, and there are only five episode types. Respiration rate and consciousness (part of NEWS2) are missing. Children, pregnancy and medication effects are not represented. A model trained on this learns my simulator: its scores show the pipeline works and that it copes with noise, not that it would be safe on real patients.
