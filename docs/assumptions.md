# Assumptions log

| ID | Assumption | Why it is reasonable | What changes if it is wrong |
|---|---|---|---|
| A1 | Each wearable sends one reading a minute through the patient's phone; glucose only for diabetic patients (CGM) | Typical of consumer wearables; CGMs are worn by people with diabetes | Faster readings mean more messages and a longer feature window |
| A2 | Labels come from a NEWS2-inspired points rule applied to the simulator's true values. It is not NEWS2: respiration rate, consciousness and oxygen therapy are not measured; glucose bands and SBP ≥ 180 are mine | No real patient data is allowed, so labels must be simulated | The model may only re-learn my rule: stated as a limitation |
| A3 | Each patient has one assigned clinician; an on-call clinician receives escalations | Matches the brief's "assigned clinician" | Teams or shifts would need a many-to-many assignment table |
| A4 | Risk group is set at enrolment from conditions, age and prior admission | The brief asks for grouping by condition and history | A clinician would need a screen to change it |
| A5 | A phone may lose signal for up to about 30 minutes | Community patients, patchy mobile coverage | Longer cuts need a bigger buffer and a carer-facing alert |
| A6 | Limits set by a clinician are checked on the 5-reading average, not on single readings | One noisy reading should not raise an alert | A very short true spike could be missed by the limits (the model still sees it) |
| A7 | In the demo, one simulated minute lasts one second, so sensor times run ahead of the wall clock | Lets a 10-minute demo show an hour of monitoring | Set `SECONDS_PER_MINUTE=60` for real time |
| A8 | This is a prototype, not a medical device | Educational project | Real use: MHRA software-as-a-medical-device rules, DCB0129/DCB0160, DPIA, clinical validation |
