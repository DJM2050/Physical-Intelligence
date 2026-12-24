# BARI PI — Read-Only OPC UA Edge Collector

## Scope and trust boundary

The optional BARI PI OPC UA collector reads only an explicit allowlist of OPC UA Variable NodeIds. It does not browse the server address space, call server methods, write node values, change configuration, acknowledge alarms or issue commands. It converts numeric values into the shared BARI observation contract, validates the server's source timestamp and engineering range, commits observations to the local SQLite outbox, then forwards them through the authenticated HTTPS observation API using either the legacy management API key or a per-device scoped token.

The collector configures the client application's URI explicitly before setting the secure channel. The client certificate must include this exact URI in its URI SAN and the local hostname in its DNS SAN; the target server certificate must match the configured endpoint and be pinned through the trusted-server-certificate field. The OPC UA client library validates application-certificate identity when loading the secure channel. See the upstream [encrypted client example](https://github.com/FreeOpcUa/opcua-asyncio/blob/master/examples/client-with-encryption.py) and [client certificate implementation](https://github.com/FreeOpcUa/opcua-asyncio/blob/master/asyncua/client/client.py).

The collector requires:

- A configured `opc.tcp://host:port` endpoint.
- A client application certificate and private key.
- A separately provisioned, trusted server certificate pinned by file path.
- An explicit OPC UA client application URI (`urn:`) that exactly matches the URI Subject Alternative Name in the client certificate.
- `Basic256Sha256` with `SignAndEncrypt`.
- A bounded, reviewed node mapping file with at most 100 entries.
- A persistent local outbox and an authenticated BARI PI API sink.

There is no anonymous, plaintext, trust-on-first-use or automatic certificate-enrollment mode. Certificates and private keys are provisioned by the site administrator; the application does not generate or enroll production trust material.

The OPC UA security model and OPC Foundation guidance emphasize secure channels, signed/encrypted messages and explicit certificate trust. See [OPC UA Part 2 — Security Model](https://reference.opcfoundation.org/specs/OPC-10000-2/full) and [Security recommendations](https://opcconnect.opcfoundation.org/2018/06/practical-security-guidelines-for-building-opc-ua-applications/).

## Install

Requires Python 3.11 or later.

```bash
python -m pip install -e ".[api,edge-opcua]"
```

The optional dependency uses `asyncua` 3.x. Its 3.0 release includes breaking API changes; this adapter uses the current async Client API and is intentionally isolated behind the optional extra. See the [asyncua release information and migration notes](https://pypi.org/project/asyncua/).

## Configure the explicit node allowlist

Copy `deploy/systemd/bari-pi-edge-opcua.nodes.example.json` to a protected configuration directory and replace each synthetic node with a site-approved Variable NodeId:

```json
[
  {
    "node_id": "nsu=urn:bari:site01;s=Site01/Cabinet17/Temperature",
    "domain": "telecom",
    "source_id": "CABINET-17",
    "metric": "cabinet_temperature",
    "unit": "celsius",
    "quality": 0.99,
    "asset_id": "11111111-1111-4111-8111-111111111111",
    "minimum_value": -20,
    "maximum_value": 100
  }
]
```

Each mapping declares one numeric measurement and must include:

- `node_id`: an explicit OPC UA NodeId. Prefer a namespace-URI form such as `nsu=urn:vendor:site01;s=Cabinet/Temperature`; numeric `ns=2;...` NodeIds are also supported for servers that require them.
- `domain`: `robotics`, `telecom` or `facilities`.
- `source_id`: the canonical BARI asset tag/source identifier.
- Optional `asset_id`: canonical BARI asset UUID. When supplied, the target asset must already exist, be active, and match the mapping's domain and `source_id` tag. This allows the API to link the observation into that asset's history. Without it, the observation remains unlinked; a matching tag by itself does not authenticate a device. When `BARI_PI_DEVICE_TOKEN` is configured, `asset_id` is mandatory on every mapping and all mappings must share the same asset UUID, domain and source ID; the runner fails at startup if the file spans multiple asset scopes.
- `metric` and `unit`: the normalized BARI observation metric and engineering unit.
- Optional `quality`, `minimum_value` and `maximum_value` gates.

The file is limited to 64 KiB and 100 node mappings. Duplicate NodeIds and invalid values are rejected. The collector does not browse to discover additional nodes. Namespace-URI NodeIds are preferred because they avoid coupling the mapping to the server's numeric namespace index. When numeric `ns=` NodeIds are required, verify the namespace table after server upgrades and before restarting a site collector.

Readings without a timezone-aware OPC UA SourceTimestamp, without an OPC UA Good StatusCode, with non-numeric values, booleans, non-finite values or values outside the configured engineering range are rejected. Bad, Uncertain and missing status codes are not forwarded. The adapter does not substitute the collector's local clock for a missing source timestamp. The configured quality value is operator metadata, not an OPC UA sensor quality code.

## Configure the service

Copy `deploy/systemd/bari-pi-edge-opcua.env.example` to `/etc/bari-pi/bari-pi-edge-opcua.env`, replace all values in the protected copy, and configure:

| Variable | Purpose |
|---|---|
| `BARI_PI_OPCUA_ENDPOINT` | OPC UA TCP endpoint |
| `BARI_PI_OPCUA_CLIENT_CERTIFICATE` | Client application certificate |
| `BARI_PI_OPCUA_CLIENT_PRIVATE_KEY` | Client private key |
| `BARI_PI_OPCUA_TRUSTED_SERVER_CERTIFICATE` | Explicitly trusted server certificate |
| `BARI_PI_OPCUA_CLIENT_APPLICATION_URI` | Client application URI; must match the URI SAN in the client certificate |
| `BARI_PI_OPCUA_NODE_MAP_FILE` | Reviewed node mapping JSON |
| `BARI_PI_OPCUA_POLL_INTERVAL_SECONDS` | Polling interval, 1–3600 seconds |
| `BARI_PI_OPCUA_OUTBOX_PATH` | Durable local SQLite outbox |
| `BARI_PI_OPCUA_OUTBOX_MAX_EVENTS` | Outbox capacity, 1–1,000,000 |
| `BARI_PI_OPCUA_FLUSH_BATCH_SIZE` | HTTPS delivery batch, 1–10 |
| `BARI_PI_OPCUA_FLUSH_MAX_ATTEMPTS` | Bounded retry attempts, 1–20 |
| `BARI_PI_API_BASE_URL` | BARI PI HTTPS API origin |
| `BARI_PI_API_KEY` | One of two | Shared administrative API key; use only when authorized for the gateway scope |
| `BARI_PI_DEVICE_TOKEN` | One of two | Asset-scoped device token; configure exactly one of this variable or `BARI_PI_API_KEY` |

On POSIX hosts, the collector enforces owner-only permissions for the client private key: group/other permission bits must all be unset (`0600` or stricter). Provision the key so the dedicated service account owns it, for example `sudo install -m 0600 -o bari-pi-edge-opcua -g bari-pi-edge-opcua /approved/path/client-key.pem /etc/bari-pi/certs/opcua-client-key.pem`. Protect the environment file using root ownership and mode `0600`. Use the host's secret-management process and filesystem encryption where required. Do not place credentials in the node mapping JSON or source control. The outbox uses SQLite WAL and FULL synchronous commits, but it has no byte-level disk quota or cryptographic encryption; apply host controls and retention policies.

## Per-device API identity

The edge sink supports mutually exclusive authentication modes. With `BARI_PI_API_KEY`, observations are sent to `POST /v1/observations`. With `BARI_PI_DEVICE_TOKEN`, observations are sent to `POST /v1/device-observations` using `X-Device-Token`.

When device-token mode is selected, every node mapping must include the canonical `asset_id` associated with the credential. Its `domain` and `source_id` must match the registered asset's domain and asset tag. The sink rejects unlinked observations in device-token mode. Use one credential per asset/gateway scope and protect it in the host secret manager. The API key mode remains available for backward compatibility but grants broader ingestion access.

## Hardened systemd reference deployment

The repository includes:

- `deploy/systemd/bari-pi-edge-opcua.service`
- `deploy/systemd/bari-pi-edge-opcua.env.example`
- `deploy/systemd/bari-pi-edge-opcua.nodes.example.json`

Install the dedicated service account and protected state/configuration directories:

```bash
sudo useradd --system --home /nonexistent --shell /usr/sbin/nologin bari-pi-edge-opcua
sudo install -d -o root -g root -m 0750 /etc/bari-pi/certs /etc/bari-pi/opcua
sudo install -d -o bari-pi-edge-opcua -g bari-pi-edge-opcua -m 0700 /var/lib/bari-pi-edge-opcua
sudo install -m 0600 -o root -g root deploy/systemd/bari-pi-edge-opcua.env.example /etc/bari-pi/bari-pi-edge-opcua.env
sudo install -m 0640 -o root -g bari-pi-edge-opcua deploy/systemd/bari-pi-edge-opcua.nodes.example.json /etc/bari-pi/opcua/bari-pi-edge-opcua.nodes.json
sudo install -m 0644 deploy/systemd/bari-pi-edge-opcua.service /etc/systemd/system/bari-pi-edge-opcua.service
sudo systemctl daemon-reload
sudo systemctl enable --now bari-pi-edge-opcua.service
sudo systemctl status bari-pi-edge-opcua.service
sudo journalctl -u bari-pi-edge-opcua.service -f
```

Validate the systemd sandbox, private-key access, outbound allowlist and OPC UA endpoint reachability on the target distribution before service start. The unit is a hardened reference, not a substitute for host hardening or site approval.

## Delivery and failure behavior

- Every polling pass uses one OPC UA secure session and reads only the configured NodeIds.
- Stable event IDs derive from the domain, source, NodeId and OPC UA source timestamp. Repeated samples at the same source timestamp are idempotent.
- A repeated source timestamp with changed content raises an outbox conflict and is surfaced as a rejected sample; it is not silently overwritten.
- Successful reads are synchronously committed to the local outbox before any HTTPS delivery attempt.
- The outbox applies bounded retry and dead-letter handling. Delivery is at-least-once, not a distributed exactly-once guarantee.
- Logs include aggregate counts and exception types only; values, node identifiers, credentials and private-key material are not intentionally written to logs.

## Acceptance sequence

1. Obtain site authorization and confirm the collector account has read-only permissions on the approved nodes.
2. Verify the client certificate, private key, trusted server certificate, exact client application URI in the certificate URI SAN, endpoint hostname SAN, certificate expiry, issuer chain and revocation status through the site's PKI process.
3. Use a lab OPC UA server first. Verify that the server logs show the expected client application identity and only read operations on the approved nodes.
4. Confirm source timestamps, units, engineering ranges and asset tags with the instrumentation owner.
5. Start the collector against the lab server and confirm local outbox persistence, duplicate handling, HTTPS forwarding and dead-letter behavior.
6. Disconnect the lab API temporarily and verify that new observations remain buffered and are forwarded after recovery.
7. Validate restart behavior and inspect the sanitized service logs and outbox status.
8. Retain approved test evidence, certificate fingerprints, the node mapping version and software versions.

Hosted CI uses fake clients for adversarial input and failure-path coverage, and also starts a real loopback `asyncua` server using ephemeral self-signed test certificates. The integration test configures a trusted-client store and `Basic256Sha256_SignAndEncrypt`, resolves a namespace-URI NodeId, reads a deliberately assigned string NodeId with a Good source status and persists the measurement through the durable outbox. These are disposable CI identities and a local server only: this does not connect to a site server, validate a site's PKI, prove a production server's ACLs or certify an OT deployment. Do not connect to a production server until the site owner approves the client identity, read-only account, network path and exact node allowlist.

## Known limits

- The current adapter reads a fixed allowlist by polling; it does not create OPC UA subscriptions.
- Numeric namespace NodeIds must be verified when the server namespace table changes.
- No alarm/event subscriptions, historical-access service, method calls, writes, browse traversal or configuration writes are implemented.
- A read-only client is an application behavior, not a substitute for server-side read-only ACLs and network segmentation.
- The collector is not a safety function and cannot issue or approve physical control actions.
