# ADR 6: Rule-band limits as a safety net for the model's blind spots

**Status:** accepted
**Date:** 2026-11-16

## Context
The model learned from my simulator, where emergencies move several vitals together. Probing one vital at a time shows what it never learned.

## Options considered
- Leave the model alone
- Retrain with new episode types (slow heart rate, low temperature, high glucose)
- Wide backstop limits
- Limits at the points rule's single-vital Critical bands, on the 5-reading average

## Decision
Every patient starts with limits at the rule's single-vital Critical bands (heart rate ≤ 40 or ≥ 131, SpO2 ≤ 91 or ≤ 83 on Scale 2, systolic ≤ 90 or ≥ 220, temperature ≤ 35.0, glucose ≤ 2.9 or ≥ 20.1), checked on the 5-reading average. The final status is the more severe of model and limits. Clinicians can tailor them (R10).

## Evidence
`docs/results/model_probe.md`: the model alone has 11 blind spots (for example heart rate 30, temperature 34.5 and glucose 25 on their own are called Normal). My first, wider limits caught 6; the chosen limits catch all 11. Cost on 24 unseen patients: recall 0.927 → 0.955, precision 0.939 → 0.912.

## Consequences
- **Better:** no single-vital emergency in the rule is missed, including kinds the simulator never produced.
- **Worse:** slightly more false pages; the safety net is the same rule that made the labels, so it adds no new clinical knowledge. Retraining on wider data is the better long-term fix.
