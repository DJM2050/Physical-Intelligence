# BARI PI — Live MQTT Edge Gateway

## Scope

The optional Paho MQTT subscriber connects a broker to the local durable SQLite outbox. It uses MQTT 3.1.1, Paho callback API VERSION2, a persistent client session and TLS certificate verification. QoS 1/2 messages are acknowledged only after the validated observation has been committed to SQLite. The service starts only when an operator installs the optional extra and explicitly runs `bari-pi-edge-mqtt`.

Official implementation references: [Eclipse Paho Python client documentation](https://eclipse.dev/paho/clients/python/docs/), [manual acknowledgement and Client API](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html), [Paho callback API versions](https://eclipse.dev/paho/files/paho.mqtt.python/html/types.html).

## Install

```bash
python -m pip install -e ".[api,edge-mqtt]"
```

## Hardened systemd installation

The repository includes a hardened reference unit at `deploy/systemd/bari-pi-edge-mqtt.service` and a secret-free environment template at `deploy/systemd/bari-pi-edge-mqtt.env.example`.

Install the package into a dedicated virtual environment, then prepare the service account and protected directories:

```bash
sudo useradd --system --home /nonexistent --shell /usr/sbin/nologin bari-pi-edge
sudo install -d -o root -g root -m 0750 /etc/bari-pi
sudo install -d -o root -g root -m 0750 /etc/bari-pi/certs
sudo install -d -o bari-pi-edge -g bari-pi-edge -m 0700 /var/lib/bari-pi-edge
sudo install -m 0640 -o root -g bari-pi-edge \
  deploy/systemd/bari-pi-edge-mqtt.env.example \
  /etc/bari-pi/bari-pi-edge-mqtt.env
```

Replace all example values using the approved secret process. Protect the CA/client certificate and key files, and ensure the service account can read only the necessary trust material and can write only its state directory.

Install the unit and start it only after the broker endpoint, ACLs, CA, API credential mode and egress policy have been approved:

```bash
sudo install -m 0644 deploy/systemd/bari-pi-edge-mqtt.service \
  /etc/systemd/system/bari-pi-edge-mqtt.service
sudo systemctl daemon-reload
sudo systemctl enable --now bari-pi-edge-mqtt.service
sudo systemctl status bari-pi-edge-mqtt.service
sudo journalctl -u bari-pi-edge-mqtt.service -f
```

Validate the systemd sandbox against the target distribution before production deployment. The unit is a hardened starting point, not a substitute for host hardening, egress allowlists, broker ACLs, secrets management, monitoring or disaster-recovery procedures.

## Configure

Set the following values in a protected service environment or secret manager. The service-level flush batch and API timeout are deliberately capped so systemd shutdown has a bounded completion window. Do not commit `.env` files containing credentials.

| Variable | Required | Meaning |
|---|---|---|
| `BARI_PI_MQTT_HOST` | Yes | Broker DNS name or IP; hostname only, not a URL |
| `BARI_PI_MQTT_PORT` | No | TLS listener port; default 8883 |
| `BARI_PI_MQTT_CLIENT_ID` | Yes | Unique stable client ID for the persistent broker session |
| `BARI_PI_MQTT_TOPIC_FILTER` | No | BARI observation topic filter; default `bari/v1/observations/+/+`; device-token mode requires one exact domain/source topic |
| `BARI_PI_MQTT_CA_CERTS` | Yes | CA file used to validate the broker certificate |
| `BARI_PI_MQTT_CLIENT_CERT` | mTLS only | Client certificate path; must be paired with key |
| `BARI_PI_MQTT_CLIENT_KEY` | mTLS only | Client private-key path; must be paired with certificate |
| `BARI_PI_MQTT_USERNAME` | No | Broker username; must be paired with password |
| `BARI_PI_MQTT_PASSWORD` | No | Broker password; must be paired with username |
| `BARI_PI_MQTT_QOS` | No | Subscription QoS 1 or 2; default 1 |
| `BARI_PI_MQTT_KEEPALIVE` | No | Keepalive seconds, 10–3600; default 60 |
| `BARI_PI_API_BASE_URL` | Yes | BARI PI API origin; HTTPS except local loopback development |
| `BARI_PI_API_KEY` | One of two | Shared administrative API key (legacy/broad scope); use only when authorized for the gateway's asset set |
| `BARI_PI_DEVICE_TOKEN` | One of two | One-time asset-scoped device token; preferred for a single-asset gateway. Configure exactly one of this variable or `BARI_PI_API_KEY`. |
| `BARI_PI_EDGE_OUTBOX_PATH` | Yes | Persistent writable SQLite file path |
| `BARI_PI_EDGE_OUTBOX_MAX_EVENTS` | No | Total queue row cap; default 100,000 |
| `BARI_PI_EDGE_FLUSH_INTERVAL_SECONDS` | No | Background flush interval, 0.5–3600 seconds; default 5 |
| `BARI_PI_EDGE_FLUSH_BATCH_SIZE` | No | Service flush size 1–10; default 10 |
| `BARI_PI_EDGE_FLUSH_MAX_ATTEMPTS` | No | Retry attempts 1–20; default 8 |
| `BARI_PI_API_TIMEOUT_SECONDS` | No | HTTPS request timeout 1–10 seconds; default 5 |

## Run

```bash
bari-pi-edge-mqtt
```

The process starts one Paho network loop and a separate supervised outbox flusher. Paho resubscribes in `on_connect` after reconnect. Press Ctrl+C or send SIGTERM for a graceful stop. The runner bounds each HTTPS request to at most 10 seconds, limits each flusher pass to ten records and waits for the in-flight flush before closing SQLite. The systemd unit allows 120 seconds for shutdown. The runner logs counts and error types only; it does not log raw message payloads, passwords, API keys or private keys.

## Per-device API identity

The HTTPS sink supports two mutually exclusive authentication modes. The administrative `BARI_PI_API_KEY` mode forwards to `POST /v1/observations`. The least-privilege `BARI_PI_DEVICE_TOKEN` mode forwards to `POST /v1/device-observations` with `X-Device-Token`; it does not send the management API key.

For device-token mode, each MQTT payload must include the canonical `asset_id` registered to the credential. The payload `domain` and `source_id` must match that credential's asset. Missing asset IDs fail closed at the edge sink instead of being sent to an administrative endpoint. Provision one credential per canonical asset/gateway scope, store the token in the host secret manager, and configure exactly one auth variable. The token is a bearer secret; MQTT broker TLS/mTLS and topic ACLs remain separately required.

## Delivery semantics

- The default subscription is `bari/v1/observations/+/+`; `BARI_PI_MQTT_TOPIC_FILTER` can narrow it to a domain/source topic. Device-token mode rejects wildcard subscriptions and requires one exact topic matching the credential's asset domain/source.
- On QoS 1 or 2, `manual_ack=True` is used. The callback validates the observation, commits it to SQLite, then sends the broker acknowledgement.
- If parsing or local persistence fails, the QoS 1/2 message remains unacknowledged. A persistent broker session may redeliver it after reconnection; investigate poison messages and outbox capacity alarms rather than silently acknowledging invalid data.
- Exact-content redeliveries already in the outbox are idempotently treated as accepted and can be acknowledged. Reusing an event ID with changed content raises a conflict and withholds acknowledgement.
- QoS 0 messages may be persisted after receipt but have no protocol acknowledgement or broker redelivery guarantee. Publishers should use QoS 1 or 2 for telemetry that must survive transport interruptions.
- After local persistence, the separate flusher forwards observations through the authenticated HTTPS API. The API's exact-content idempotency protects ambiguous remote retries. A rejected/conflicting event is retried to the configured limit and then dead-lettered.
- Delivery is at-least-once, not a distributed exactly-once guarantee.

## Broker and host hardening

- Use a dedicated broker listener protected by TLS. Trust only the intended CA and keep certificate hostname verification enabled; the code does not enable insecure TLS mode.
- Prefer mTLS or broker-managed per-device identities and least-privilege ACLs. Restrict the subscriber to the BARI topic subtree and its own client ID/session.
- Configure broker-side persistent-session expiry, queue limits, message-size limits, rate limits, retained-message policy and audit logs. Those are broker responsibilities.
- Set QoS 1/2 on publishers, not only the subscriber. A subscription QoS cannot upgrade a QoS 0 publish into a broker-confirmed delivery.
- Protect the SQLite directory and WAL/SHM files, apply host encryption where required, and monitor database/WAL byte size in addition to the row cap. The package does not impose a disk-byte quota or retention expiry.
- Restrict outbound traffic to the approved broker and BARI API endpoints. Protect API keys or device tokens and client private keys through the host secret manager.
- Run under a dedicated non-root service account. Define restart policy, log rotation, disk monitoring and a documented dead-letter operator process.

## Verification

CI uses a fake Paho client and fake certificates to check TLS setup, manual-ack configuration, persistent sessions, resubscription after reconnect, ack-after-commit ordering, duplicate idempotency, changed-content rejection, withheld acknowledgements on persistence failure and the QoS 0 boundary. Hosted CI does not connect to a real broker.

A local broker acceptance run still requires a customer/site-approved broker, CA/trust material, authorized topic ACLs, client credentials, a defined session expiry and test publishers. Do not use a public broker for operational or sensitive telemetry. The live broker integration is implemented but not runtime-certified by repository CI.
