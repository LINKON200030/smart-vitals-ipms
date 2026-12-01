# Pitch feedback (Week 7)

## What I heard more than once
- The intelligent system must connect to the **cloud**, so a doctor can open a patient and see their **medical history**, not only the live numbers.

## Three actions
1. Add a medical history view for doctors, served from the cloud API. **Done:** `GET /patients/{id}/history` and the "Medical history" tab (profile, day-by-day summaries, past episodes, limit changes, clinical notes); test T15.
2. Show clearly in the architecture diagram which parts run in the cloud and which on the phone. **Done:** `docs/architecture.png`, ADR 0002.
3. ... (add anything else your tutor said, with a date)

## Decisions that changed
- The patient page is now a record of the patient over time (history, episodes, notes), not only a live monitor. See `docs/requirements-checklist.md`, R6.
