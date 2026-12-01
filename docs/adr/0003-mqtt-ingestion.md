# ADR 3: MQTT with QoS 1 and idempotent storage

**Status:** accepted
**Date:** 2026-11-10

## Context
Readings must flow continuously from many devices over unreliable mobile networks (R2, R9).

## Options considered
- Devices POST to the REST API
- MQTT QoS 0 (at most once)
- MQTT QoS 1 (at least once)
- MQTT QoS 2 (exactly once)

## Decision
MQTT QoS 1 over TLS with one login per device and a topic ACL. Because QoS 1 can deliver a message twice, every message has a `msg_id` with a unique constraint in the database.

## Evidence
T8 and T15: 12 duplicated messages were delivered and stored once; one alert per episode.

## Consequences
- **Better:** light on battery and data; the broker decouples devices from the cloud services; duplicates are harmless.
- **Worse:** one more service to run and secure; ordering is not guaranteed, so the cloud orders by sensor time.
