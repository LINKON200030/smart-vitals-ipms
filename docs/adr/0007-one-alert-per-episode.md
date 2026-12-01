# ADR 7: One alert per episode, escalation, and limits on the 5-reading average

**Status:** accepted
**Date:** 2026-11-10

## Context
A deteriorating patient produces dozens of Critical readings. One alert per reading would flood the clinician; a silent system is worse.

## Options considered
- Alert on every Critical reading
- One alert per episode, updated by later readings
- Fixed re-alert interval

## Decision
One open alert per patient; it closes after 15 minutes without a Critical reading. Unacknowledged alerts escalate to on-call after 5 minutes (High risk) or 15 minutes. Impossible or frozen values raise a separate 'check sensor' notice. Per-patient limits (R10) are checked on the 5-reading average and combined with the model by taking the more severe.

## Evidence
T7: 34 Critical readings produced one alert. T9: impossible values produced no clinical alert. T11: escalation fires once and never after acknowledgement. T13: a changed limit affects only that patient.

## Consequences
- **Better:** far fewer notifications; nothing is left unanswered.
- **Worse:** a second, different problem during an open episode does not raise a new alert; the 15-minute and 5/15-minute settings are my choices, not clinically validated.
