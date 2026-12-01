# ADR 1: Gradient boosting on 15-minute trends, judged on Critical recall

**Status:** accepted
**Date:** 2026-11-10

## Context
The model must label each reading Normal, Warning or Critical (R3). A missed Critical means no alert (R4); too many false Criticals cause alarm fatigue (R9).

## Options considered
- Most-frequent baseline
- NEWS2-style points rule on each raw reading (no ML)
- Logistic regression
- Random forest
- Gradient boosting (HistGradientBoosting)

Each ML model with and without 15-minute trend features.

## Decision
Gradient boosting with trend features; Critical cut-off 0.43, chosen by 5-fold cross-validation grouped by patient, never on the test set.

## Evidence
See `docs/results/model_comparison.md`. On 24 unseen patients: recall 0.927, precision 0.939 (rule: 0.911 / 0.639; baseline: 0 / 0 at 94% accuracy). 131 of 1,784 Critical readings were called Warning; none were called Normal.

## Consequences
- **Better:** far fewer false alarms than the rule at slightly higher recall; copes with missing values.
- **Worse:** harder to explain than a points rule (mitigated with SHAP reasons on each alert); the labels come from my own rule, so real-world performance is unknown.
