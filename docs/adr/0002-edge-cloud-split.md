# ADR 2: Split the work between the phone and the cloud

**Status:** accepted
**Date:** 2026-11-10

## Context
Community patients lose signal. A cloud-only system is silent during a cut; an edge-only system has no history, no dashboard and a weak model.

## Options considered
- Edge only
- Cloud only
- Split: gateway and a tiny safety-net tree on the phone; full model, database and dashboard in the cloud

## Decision
Split. The phone range-checks, de-duplicates, buffers (encrypted) and runs a depth-5 tree only while offline; two Critical readings in a row raise a local alert.

## Evidence
`docs/results/edge_vs_cloud.md`: during a 10-minute cut the median delay to an alert is 0 minutes for edge and split, 6 minutes (worst 23) for cloud only. The tree's precision is only 0.48, so it is a fallback, not the main model.

## Consequences
- **Better:** alerts continue through network cuts; no reading is lost.
- **Worse:** two models to maintain; health data sits on the phone for a while (encrypted, wiped after upload); more parts to test.
