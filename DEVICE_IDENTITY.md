# BARI PI device identity and telemetry authentication

## Scope

The device credential API provides a narrowly scoped bearer-token identity for controlled edge/lab telemetry. Each credential is bound to exactly one active canonical asset, site, domain and source tag. It does not grant access to asset management, analytics, mission APIs or physical control.

This is not enterprise IAM, mutual TLS, certificate-based device identity, site-level RBAC or a production PKI implementation. Use it only behind an approved private network boundary until those controls are supplied by the deployment environment.

## Inventory and status review

Administrators can list credential metadata with `GET /v1/device-credentials`. Optional filters are `device_id`, `site_id`, `asset_id` and `status` (`active`, `expired` or `revoked`). Pagination is bounded to 200 records per request. The endpoint never returns the raw token or its SHA-256 digest.

```bash
curl --fail-with-body "$BARI_PI_URL/v1/device-credentials?site_id=site-01&status=active&limit=50&offset=0" \
  -H "X-API-Key: $BARI_PI_API_KEY"
```

Use the inventory for an administrative status review, not as proof that a gateway has received a replacement secret or is currently online. `last_used_at` records the latest successful authenticated ingestion seen by the API.

## Issue a credential

An administrator authenticates with the management API key. The asset must already exist, be active, and match the supplied site, domain and source tag.

```bash
curl --fail-with-body -X POST "$BARI_PI_URL/v1/device-credentials" \
  -H "X-API-Key: $BARI_PI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "device_id": "edge-gateway-01",
    "site_id": "site-01",
    "domain": "facilities",
    "source_id": "DC-01-RACK-01",
    "asset_id": "00000000-0000-0000-0000-000000000000",
    "expires_at": "2027-01-01T00:00:00Z"
  }'
```

The example UUID and expiry are placeholders. The API returns the raw `device_token` once. Capture it directly into the site's approved secret manager or device provisioning channel. The database stores only the SHA-256 digest. A token cannot be retrieved later.

Expiry must be timezone-aware, in the future and no more than 365 days away.

## Submit telemetry

The device uses its credential only for `POST /v1/device-observations`:

```bash
curl --fail-with-body -X POST "$BARI_PI_URL/v1/device-observations" \
  -H "X-Device-Token: $BARI_PI_DEVICE_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "event_id": "edge-gateway-01-000001",
    "asset_id": "00000000-0000-0000-0000-000000000000",
    "domain": "facilities",
    "source_id": "DC-01-RACK-01",
    "metric": "temperature",
    "value": 23.5,
    "unit": "Cel",
    "observed_at": "2026-12-24T12:00:00Z",
    "quality": 1.0
  }'
```

Replace all example identifiers with the canonical values from the registered asset. The API rejects payloads outside the credential's exact asset/domain/source scope. Event IDs retain the platform's exact-content idempotency behavior: an identical retry returns the existing observation; changed content under the same ID returns HTTP 409.

## Submit a spatial pose

A device credential can append a canonical asset pose with a source timestamp and explicit coordinate frame:

```bash
curl --fail-with-body -X POST "$BARI_PI_URL/v1/device-poses" \
  -H "X-Device-Token: $BARI_PI_DEVICE_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "event_id": "edge-gateway-01-pose-000001",
    "observed_at": "2026-12-24T12:00:00Z",
    "quality": 1.0,
    "spatial_pose": {
      "frame_id": "site-map",
      "position": {"x": 10.0, "y": 20.0, "z": 1.5},
      "orientation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0}
    }
  }'
```

The token binds the sample to one registered active asset, site, domain and source; the payload cannot select another asset. Pose events are append-only and idempotent by event ID: an identical retry returns the stored sample, while changed content under the same ID returns HTTP 409. Each sample records the exact credential ID that authenticated it, so pose history remains attributable across token rotation without retaining the bearer secret. Position values are meters in the declared frame. The quaternion must be normalized; small rounding error is normalized on input.

Administrators can read the bounded chronological record at `GET /v1/assets/{asset_id}/pose-history`, optionally filtering by frame ID and timezone-aware start/end timestamps. The site spatial scene uses the latest persisted device pose for an asset where one exists. A latest pose in another frame is reported as `different_frame`; the API does not silently fall back to an older static registration pose or transform coordinates.

Pose telemetry is a state observation, not a motion command or a safety signal. It does not authenticate the sensor's physical truth, provide localization confidence calibration or authorize control of the asset.
## Batch telemetry

Gateways can submit 1–250 observations atomically to `POST /v1/device-observations/batch` with the same `X-Device-Token` header and an `events` array using the observation schema above. Every event must match the same credential-bound asset, domain and source tag. A scope violation or content conflict rejects the complete batch; identical retries are idempotent and return the stored observations.

```bash
curl --fail-with-body -X POST "$BARI_PI_URL/v1/device-observations/batch" \
  -H "X-Device-Token: $BARI_PI_DEVICE_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"events":[{"event_id":"edge-000001","asset_id":"00000000-0000-0000-0000-000000000000","domain":"facilities","source_id":"DC-01-RACK-01","metric":"temperature","value":23.5,"unit":"Cel","observed_at":"2026-12-24T12:00:00Z","quality":1.0}]}'
```

## Controlled credential rotation

Administrators can atomically revoke an unrevoked credential and issue a replacement with the same device and asset scope:

```bash
curl --fail-with-body -X POST "$BARI_PI_URL/v1/device-credentials/$BARI_PI_CREDENTIAL_ID/rotate" \
  -H "X-API-Key: $BARI_PI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"expires_at":"2027-01-01T00:00:00Z"}'
```

The replacement expiry must be timezone-aware, in the future and no more than 365 days away. The asset must still be active. The API commits revocation of the old credential, insertion of the replacement, and both lifecycle events in one database transaction. Only the new raw token is returned, once. The old token stops authenticating after the transaction commits. Provision the replacement through the approved secret channel and update the gateway immediately; the endpoint does not remotely configure a device or guarantee that a disconnected gateway receives the new token.

Concurrent rotation attempts are guarded by a conditional database update: only one request can revoke and replace a given active credential. A retry against the now-revoked credential receives HTTP 409; do not retry by assuming a second token was issued.

## Revoke

```bash
curl --fail-with-body -X POST "$BARI_PI_URL/v1/device-credentials/$BARI_PI_CREDENTIAL_ID/revoke" \
  -H "X-API-Key: $BARI_PI_API_KEY"
```

Revocation is immediate for subsequent authentication attempts. Repeating the revoke request is safe and returns the already-revoked state.

## Credential lifecycle history

Administrators can retrieve issuance and revocation history with `GET /v1/device-credentials/{credential_id}/history` using the management API key. The append-only application event table records the credential scope at issuance and device identity at revocation; it never stores the raw token or token digest in the event details.

This history is application-level evidence, not tamper-proof audit. Database administrators can still alter the database; export and retention to an independently controlled audit system are required for stronger assurance.

## MQTT and OPC UA edge forwarding

Both edge runners accept exactly one API credential mode:

- `BARI_PI_API_KEY`: compatibility mode; forwards to the administrative `POST /v1/observations` route.
- `BARI_PI_DEVICE_TOKEN`: per-device mode; forwards to `POST /v1/device-observations` with `X-Device-Token`.

For MQTT, include the registered asset UUID as `asset_id` in every telemetry payload and configure `BARI_PI_MQTT_TOPIC_FILTER` to the exact `domain/source_id` topic; wildcard filters are rejected in device-token mode, and the parser rejects payloads missing `asset_id` before outbox persistence. For OPC UA, include the UUID in each node mapping; startup fails unless every mapping shares the same asset UUID, domain and source ID. In both cases, `domain`, `source_id` and `asset_id` must match the device credential's registered active asset. The edge sink rejects missing asset identity in device-token mode. Broker TLS/mTLS, OPC UA certificate trust and server ACLs remain separate controls; an API device token does not authenticate the upstream sensor or broker publisher.

## Operational controls

- Provision tokens out of band through an approved secret manager or controlled device provisioning process.
- Never put tokens in source control, issue descriptions, dashboard JSON, query strings, telemetry payloads or logs.
- Use TLS and network allowlists for every non-loopback connection.
- Rotate by calling the atomic rotation endpoint, securely provisioning the one-time replacement token, validating ingestion, and confirming the old token is rejected. A disconnected gateway may lose ingestion until it receives the replacement.
- Monitor 401/403/409 responses and credential expiry; API rotation is administrator-triggered, not scheduled, and does not remotely provision gateway secrets. Per-device rate limiting, certificate binding and a device self-service lifecycle remain future work.
- Protect the management API key separately; it can issue and revoke credentials.
- Do not interpret successful telemetry authentication as proof of sensor integrity or physical safety.

## Automated evidence and remaining acceptance

The automated API suite verifies one-time disclosure, hashed storage, scope enforcement, idempotent event retry, expiry bounds, administrator-only issuance and immediate revocation. Real device provisioning, secret-manager integration, TLS termination, rate limiting, certificate identity and site PKI remain deployment acceptance work.
