# ADR 5: An adapter, then a strict contract, at the phone-to-cloud seam

**Status:** accepted
**Date:** 2026-11-16

## Context
Phones and the cloud are built separately. If a phone app renames a field or changes a unit and nobody tells the cloud team, each side still passes its own tests. My first version read vitals with `msg.get(...)`, so a renamed `SpO2` simply looked like a missing value, which R9 allows.

## Options considered
- **E, tolerant:** ignore what is not known
- **F, strict:** reject anything outside the contract
- **G, adapter + strict:** translate the changes we know about, then check strictly

## Decision
G. The contract is written in `docs/api.md` and enforced in `contract.py`. Rejected messages are stored and shown, so a rejection is loud. Units are converted only from the unit the phone states.

## Evidence
`docs/results/seam_test.md` (20 patients, 60 minutes, 5 phones on app 2.0): Critical readings not paged: E 36, F 62, G 3. E stored 326 readings with SpO2 missing and paged one patient's low glucose as *high* glucose (wrong reason). F rejected 300 messages and left 5 patients with nothing stored. G stored everything.

## Consequences
- **Better:** patients on a drifted app stay monitored; unknown changes fail loudly instead of silently.
- **Worse:** the adapter is a patch that must be maintained until the app is fixed; a strict contract will reject a harmless new field until the contract is updated.
