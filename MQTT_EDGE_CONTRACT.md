# MQTT Edge Observation Contract

## Scope

This contract defines the MQTT message shape and delivery boundary for BARI PI edge telemetry. The broker-independent `MQTTObservationGateway` validates topic/payload content. An optional `PahoMQTTEdgeSubscriber` provides a TLS-only MQTT 3.1.1 client, persistent session, resubscription on reconnect and manual acknowledgement after durable local outbox commit. Broker provisioning, trust roots, ACLs and device identity remain operator responsibilities.

## Topic format

```text
bari/v1/observations/{domain}/{source_id}
```

Supported domain path segments:

- `robotics`
- `telecom`
- `facilities`

The `domain` and `source_id` in the payload must exactly match the topic. Wildcard topic segments are not accepted by the gateway.

## Payload schema v1

```json
{
  "schema_version": 1,
  "event_id": "site-01-telemetry-000001",
  "domain": "telecom",
  "source_id": "site-01",
  "metric": "cabinet_temperature",
  "value": 43.5,
  "unit": "celsius",
  "observed_at": "2026-12-23T14:00:00+03:00",
  "quality": 0.98
}
```

Required fields: `schema_version`, `event_id`, `domain`, `source_id`, `metric`, `value`, `unit`, `observed_at`.

Optional fields: `quality` (defaults to 1.0 and must be within 0..1) and `asset_id` (canonical BARI asset UUID). `asset_id` is required when the HTTPS sink uses `BARI_PI_DEVICE_TOKEN`.

Unknown fields, non-finite numbers, naive timestamps, invalid units/identifiers, oversized messages and topic/payload mismatches are rejected. The event is converted into the shared typed `Observation` contract before it reaches the sink.

## Callback integration example

```python
from bari_pi.mqtt_gateway import HttpObservationSink, MQTTObservationGateway
from bari_pi.outbox import DurableObservationOutbox

outbox = DurableObservationOutbox("/var/lib/bari-pi/edge-outbox.sqlite")
gateway = MQTTObservationGateway(outbox.enqueue)
sink = HttpObservationSink(
    base_url="https://bari-pi-api.example.internal",
    device_token=load_secret("BARI_PI_DEVICE_TOKEN"),
)

def on_message(client, userdata, message):
    # Parse without a volatile dedupe cache; SQLite provides durable idempotency.
    observation = gateway.parse(message.topic, message.payload)
    outbox.enqueue(observation)

# A separate supervised scheduler performs the authenticated HTTPS flush.
report = outbox.flush(sink, batch_size=10)
```

The callback example shows only the parsing/outbox hand-off. The actual Paho implementation is started with `bari-pi-edge-mqtt` after configuring TLS and credentials. The default subscription is `bari/v1/observations/+/+`; configure `BARI_PI_MQTT_TOPIC_FILTER` to narrow ingestion. Device-token mode requires an exact domain/source filter and rejects wildcards. See [EDGE_MQTT_RUNBOOK.md](EDGE_MQTT_RUNBOOK.md) for the complete service and manual-ACK behavior.

## Delivery and duplicate handling

- The generic `MQTTObservationGateway.ingest()` path maintains a bounded process-local deduplication window. The Paho subscriber calls the side-effect-free `parse()` method and relies on the durable SQLite outbox for exact-content retry handling.
- The API persists observations with a unique `event_id`; database uniqueness is the durable duplicate guard across process restarts.
- `POST /v1/observations` returns HTTP 201 for a new event, HTTP 200 when an existing event ID is retried with identical normalized content, and HTTP 409 when that ID is reused with changed content.
- `POST /v1/observations/batch` accepts 1–250 unique event IDs atomically. Identical replays do not create duplicate rows; any changed-content conflict rejects the complete batch.
- The HTTP sink accepts 200 and 201 as successful acknowledgements. A changed-content 409 is surfaced as `DuplicateEventError` and must be investigated.
- A sink failure does not mark the event as accepted in the process-local gateway.
- The optional SQLite outbox persists validated events, retries with bounded exponential backoff and retains dead-letter metadata after the configured attempt limit. It is at-least-once delivery, not exactly-once transport.
- The Paho subscriber uses MQTT QoS 1/2 manual acknowledgements and commits to SQLite before sending an acknowledgement. QoS 0 has no broker acknowledgement or redelivery guarantee.
- The outbox library has no internal scheduler, automatic retention/TTL or byte-level disk quota. The optional edge runner supplies a supervised flusher, applies bounded request timeouts and has a hardened systemd reference unit. Operators must monitor queue age and actual disk/WAL capacity.
- The edge client resubscribes on Paho reconnect; broker QoS, retained-message policy, session expiry, publisher-side QoS, per-device back-pressure, broker-side dead-letter storage and ordering guarantees must be selected for each environment.

## Required security controls before live broker use

1. TLS with per-device mutual TLS certificates or an approved device identity provider.
2. Broker-side topic ACLs restricting each device to its own domain/source topic.
3. Credential and certificate rotation, revocation and inventory ownership.
4. Network segmentation between device/OT networks, gateway and platform services.
5. Explicit QoS, retry, rate and payload-size limits; reject retained command topics.
6. HTTPS between gateway and BARI PI API. The legacy API key is transmitted in `X-API-Key`; per-device mode uses `X-Device-Token` and `POST /v1/device-observations`. Credentials are never placed in the payload or URL.
7. Structured audit of connection identity, delivery outcome and rejection reason, with sensitive payload data minimized.

The current sink requires HTTPS except for loopback development. Prefer the one-asset `BARI_PI_DEVICE_TOKEN` mode for edge gateways and use canonical `asset_id` values in their payloads. The administrative API-key mode remains a shared broad-scope compatibility option, not enterprise IAM or production site RBAC.

## Implementation status

Implemented: strict topic/payload validation, event normalization, bounded message size, exact-content API idempotency, atomic batch ingestion, durable SQLite outbox with retry/dead-letter controls, authenticated HTTPS forwarding, and optional Paho TLS subscriber with persistent sessions, QoS 1/2 manual ACK-after-commit, reconnect resubscription and a supervised outbox flusher.

Not implemented: site-specific broker provisioning/acceptance, ACL and credential lifecycle management, broker-side QoS/session policies, production secret-manager integration, byte-level storage quota/retention and OT network deployment. The Paho client supports optional mTLS certificate/key inputs, but these have not been validated against a site broker.
