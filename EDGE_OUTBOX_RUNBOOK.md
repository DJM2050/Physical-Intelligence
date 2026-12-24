# Edge Outbox Operations

## Purpose and delivery semantics

The optional `DurableObservationOutbox` stores validated observation events in a local SQLite file before a gateway forwards them to the BARI PI API. It is intended for intermittent connectivity and controlled edge buffering, not as a replacement for a broker or a distributed streaming platform.

Delivery is **at least once**. A successful HTTP acknowledgement removes the local row. A transient failure schedules an exponential retry. After the configured attempt limit, the row is moved to a dead-letter state and retained for investigation. The API's exact-content idempotency prevents an ambiguous HTTP retry from creating a second observation.

## Minimal callback and flusher integration

```python
from bari_pi.mqtt_gateway import HttpObservationSink, MQTTObservationGateway
from bari_pi.outbox import DurableObservationOutbox

# Use a protected persistent filesystem path with restrictive permissions.
outbox = DurableObservationOutbox("/var/lib/bari-pi/edge-outbox.sqlite", max_events=100_000)
gateway = MQTTObservationGateway(outbox.enqueue)

# Resolve the credential from a secret manager or protected environment.
api_sink = HttpObservationSink(
    base_url="https://bari-pi-api.example.internal",
    api_key=load_secret("BARI_PI_API_KEY"),
)

def on_message(client, userdata, message):
    # Validate topic and payload, then durably enqueue locally.
    gateway.ingest(message.topic, message.payload)

# Invoke from a controlled scheduler/reconnect loop, not from the MQTT callback.
report = outbox.flush(
    api_sink,
    batch_size=50,
    max_attempts=8,
    base_backoff_seconds=5,
    max_backoff_seconds=300,
)
print(report)
```

The sample deliberately does not create or connect an MQTT client, start a background thread, or schedule a flush loop. Integrators must select and supervise those lifecycle responsibilities in their own service. Keep callback execution short: enqueue the event and let a separate supervised scheduler flush it.

## Retry and dead-letter handling

```python
status = outbox.status()
dead_letters = outbox.list_dead_letters(limit=100)
metrics_text = outbox.prometheus_metrics()

# After an operator has resolved the cause, requeue one event:
outbox.retry_dead_letter("edge-event-id")

# Only after exporting/retaining evidence and explicit operator review:
outbox.discard_dead_letter("edge-event-id")
```

Flush reports include attempted, delivered, retried, dead-lettered, pending and total dead-letter counts. The queue has a configurable total-row cap (`max_events`, default 100,000, hard maximum 1,000,000); it rejects new events when full instead of growing without bound. Queue status exposes the configured capacity and whether it has been reached. A manual dead-letter discard is available only for an explicitly reviewed and externally archived record. Only the exception class is retained as the last error type; exception messages and telemetry payloads are not written into the dead-letter metadata. Application logging should also redact credentials and payload content.

## API delivery contract

- `POST /v1/observations` returns HTTP 201 for a new observation.
- Repeating the same event ID with identical normalized content returns HTTP 200 and the stored observation.
- Reusing the event ID with changed content returns HTTP 409.
- `POST /v1/observations/batch` accepts 1–250 unique event IDs atomically. Identical replays return a new response with zero newly created rows; any changed-content conflict rejects the entire batch.
- A batch conflict must not be retried forever without investigation. The single-event outbox currently forwards one row per sink call, which isolates conflicting event IDs.

## Persistence, security and operations

- Create the parent directory before starting the gateway and ensure only the service account can read or write it.
- Keep the SQLite file on durable local storage. WAL mode may create companion `-wal` and `-shm` files; protect the entire directory.
- Apply host disk encryption where required by the data classification. Back up the outbox using a SQLite-consistent backup method and test restoration.
- Monitor pending count, oldest pending age and dead-letter count from the library's `status()` and `list_dead_letters()` interfaces. Export these to the gateway's own monitoring system.
- Bound disk use operationally. The prototype enforces a configurable maximum total row count but has no automatic TTL, retention cleanup or byte-level disk quota manager. Monitor actual file/WAL size as well as row count.
- Use synthetic/reference telemetry in this lab. Do not queue customer or production OT data without an approved data-handling design.
- Rotate API credentials through the approved secret process. The API key remains a shared prototype credential, not per-device identity.
- MQTT broker TLS/mTLS, topic ACLs, QoS, retained-message policy, broker reconnects and device identity remain external integration responsibilities.

## Explicit limitations

The outbox is a durable local queue with at-least-once retries, fixed aggregate Prometheus gauges for queue depth/age/dead letters/capacity, and a fail-closed row capacity; it is not exactly-once distributed delivery. It has no built-in scheduler, MQTT subscriber, broker session, tenant routing, batch network flush, queue compaction or automatic dead-letter replay. The HTTP API idempotency protects the event identity at the destination; it does not establish trusted device identity or prove source authenticity.
