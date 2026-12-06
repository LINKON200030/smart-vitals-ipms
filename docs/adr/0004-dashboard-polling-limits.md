# ADR 4: The dashboard, how often it asks, and who may change a patient's limits

**Status:** accepted
**Date:** 2026-11-16

## Context
Output 2 needs a clinician dashboard (R8) that shows who needs attention, the trend behind it and how far the data can be trusted. A status of Normal with no data behind it is a lie by omission. R10 lets clinicians set limits per patient, which also makes it possible to silence a real emergency.

## Options considered
- **Where the dashboard gets data:** read the database directly, or only through the API
- **Freshness:** poll every 2, 5, 10, 30 or 60 s, or push (Server-Sent Events)
- **Model vs personal range:** the model always wins; the clinician's range always wins; a range can turn a page into a review
- **Who may change limits:** anyone logged in; the patient's own clinician; two-person sign-off

## Decision
The dashboard is a separate service that only calls the API. It is a **triage board**: every patient sits in exactly one lane (Act now, Review, Check data, Stable), so the clinician reads left to right by urgency, and each tile shows the last 60 minutes as a vital strip with one tick per minute (received, no SpO2, Critical, or nothing arrived). The board loads in one request (`GET /board`) and polls every 10 seconds (`REFRESH_SECONDS`). It shows `No data` instead of the last status after 15 silent minutes, flags missing SpO2 and rejected messages, never joins chart lines across a gap, and shows a banner if no phone at all is getting through or the API is unreachable. A broken limit always pages; a Critical from the model becomes a *review* only when every unusual vital is inside a range the clinician set for that patient. Only the patient's own clinician or an admin may change limits, within safe bounds, with a reason, and the change is audited and shown on the patient's page.

## Evidence
`docs/results/polling_cost.md`: at 10 s the median wait is 5 s and the worst 10 s, for about 35,000 requests a day on my two demo screens (one refresh is two requests: `/meta` and `/board`); at 2 s it is five times the requests to save 4 seconds, and more than 99.9% of refreshes find nothing new. Tests: `test_c4` (page → review, and a breach still pages), `test_c5` (silence and missing oxygen are shown), `test_d1` (an app 2.0 reading reaches the screen), `test_d2` (API down is stated), T13 (out-of-range limit refused, change audited).

## Consequences
- **Better:** clinicians see data problems as loudly as alerts; one place (the API) enforces access; fewer pointless pages for patients whose normal is unusual.
- **Worse:** polling wastes almost every request and would not scale to thousands of screens (push is the next step); a wrongly set range can downgrade a real page to a review, and the API cannot check that a reason is clinically true (mitigation: audit trail; a review date and second sign-off are not built).

## Update (30 November 2026): the look
The board moved from a dark theme to a light "glass" theme to make it brighter and easier to scan: white frosted
panels, a floating menu bar (Board, Alerts, and Audit for admins) and a page that lists every open alert. Motion is
kept to live signals only: a sweep across each patient's last hour, a pulsing dot on a reading less than three minutes
old, and a heart that beats at the patient's real, latest heart rate. Nothing animates on stale data, no waveform is
invented, every colour still comes with a word, and all motion stops when the operating system asks for reduced
motion. A dark mode for night shifts remains a possible future option.

## Update (December 2026): calmer look, dark mode
After reviewing several design options, the board now uses a black-and-white ("Grey") design with a sidebar (Triage
board, Patients, Alerts, Audit for admins) and a top bar (search, Live, alerts bell, Light/Dark, log out). Colour is used
for one thing only, the patient's status (red act now, amber review or check data, green stable), and only on the edge of
a card, so the eye goes straight to the patients who need help. Each card is a short summary; the full description (all
reasons, the vitals at the alert, confidence, trends and history) is on the patient page behind Open. Dark mode is for
night shifts. The last hour on each card is drawn from real readings only.

An earlier version added a chat-style "Ask AI" helper and a pop-up alert. Both were removed to keep the dashboard
simple and predictable: the machine learning model's statuses, its SHAP reasons and the alert lanes already answer
"who needs me and why", and a clinician should not have to wonder where an answer came from.
