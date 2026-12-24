# Deployment Runbook — Simulation and API Service

## Scope

This runbook deploys the current BARI PI API and PostgreSQL database as a local/private reference stack. The API exposes observation, twin-state, decision, audit and simulation endpoints, including a persistent simulation-only ROS 2 mission queue. The API itself is not an OT gateway. The separate ROS 2 worker can dispatch Nav2 goals, so run it only against the isolated Gazebo simulation described in [ROS2_NAV2_SIMULATION.md](ROS2_NAV2_SIMULATION.md).

## Prerequisites

- Docker Engine and the Docker Compose plugin.
- A host with patching, access control, backup and monitoring responsibilities assigned.
- A reverse proxy and TLS termination before any authorized remote access.
- High-entropy API and database credentials stored outside source control.

## Configure and start

```bash
cp .env.example .env
# Edit .env: replace every placeholder; keep the PostgreSQL password URL-safe
docker compose config --quiet
docker compose up --build -d
docker compose ps
docker compose logs --tail=100 api
```

The API is published on host loopback only at `127.0.0.1:8000`. PostgreSQL is not published on a host port. Do not expose the API directly to the public internet. For remote access, use a managed ingress/reverse proxy with TLS, network policy, authentication controls and rate limiting.

## Verify

```bash
set -a
. ./.env
set +a
curl --fail http://127.0.0.1:8000/health
curl --fail \
  -H "X-API-Key: $BARI_PI_API_KEY" \
  http://127.0.0.1:8000/v1/observations
```

The health endpoint checks database connectivity. The authenticated API endpoints require the configured shared API key.

## Operations

- Review container health and logs; alert on repeated restarts and database connection failures.
- Back up the PostgreSQL volume using an approved consistent backup process and test restore procedures.
- Rotate the database credential and API key through a controlled change; restart services after updating secrets.
- Pin container image versions/digests and scan the application and base images before controlled deployment.
- The container entrypoint applies Alembic migrations before starting the API. Review new migration scripts and back up the database before every upgrade.
- Preserve audit exports in a separately controlled system before relying on them for regulated or contractual evidence.

## Asset registry bootstrap

Create assets through the authenticated `POST /v1/assets` API using a controlled catalogue import process. Asset tags are unique by domain and site; parent assets must be active and in the same domain/site. Link incoming telemetry and inspection records by supplying both the canonical `asset_id` and the registered `asset_tag` as `source_id`. Use `GET /v1/assets/{asset_id}/observations` for linked telemetry review and `GET /v1/assets/{asset_id}/history` for the descriptive lifecycle change log.

The registry is not a site authorization system. Until identity-aware site permissions are implemented, keep the API private and restrict API keys to trusted operators and integration services. Use synthetic/reference catalogue data in the lab and do not put secrets or personal data in asset metadata. Review [ASSET_REGISTRY.md](ASSET_REGISTRY.md) before importing site catalogues.

## Live MQTT subscriber service

Install the optional runtime dependency using `python -m pip install -e ".[api,edge-mqtt]"` and follow [EDGE_MQTT_RUNBOOK.md](EDGE_MQTT_RUNBOOK.md). Configure a TLS broker endpoint, CA file, stable client ID, topic ACL, API key and protected outbox path through a secret manager or service environment. Add the client certificate and key only when mTLS is required by the broker.

Run `bari-pi-edge-mqtt` under a dedicated non-root service account and a supervisor such as systemd or the approved container orchestrator. The service uses manual acknowledgement for QoS 1/2, persists each accepted event in SQLite, and flushes from a separate thread. Do not use an unencrypted broker or public test broker for customer/site telemetry. CI uses a mock Paho client; live broker acceptance is a separate site prerequisite.

## Edge gateway outbox

The optional edge outbox is a separate local SQLite component; it is not part of the API/PostgreSQL Compose service. Install the package on the edge host, create a protected persistent directory for the SQLite database, and run the callback and flusher from a supervised gateway process. Follow [EDGE_OUTBOX_RUNBOOK.md](EDGE_OUTBOX_RUNBOOK.md) and [MQTT_EDGE_CONTRACT.md](MQTT_EDGE_CONTRACT.md).

The edge host owns MQTT client lifecycle, broker TLS/mTLS, topic ACLs, reconnect behavior, a separate scheduled flush loop and queue monitoring. Restrict the database directory to the gateway service account and protect the database plus WAL/SHM files. The outbox enforces a configurable maximum row count (default 100,000; hard maximum 1,000,000) but has no automatic TTL or byte-level quota. Monitor SQLite, WAL and SHM file sizes and define retention/cleanup before production use.

## ROS 2 simulation worker

The ROS 2/Nav2 worker is not part of the API Compose stack. It must be installed and launched separately on a ROS 2 Lyrical + Gazebo Jetty host, following [ROS2_NAV2_SIMULATION.md](ROS2_NAV2_SIMULATION.md). Before launch, explicitly set `BARI_PI_SIMULATION_ONLY=1`, assign a dedicated `ROS_DOMAIN_ID`, and run `scripts/preflight_bari_pi_nav2_simulation.sh`. The launcher will not set these guards on the operator's behalf. A unique domain ID alone does not provide network isolation; do not attach it to a domain or network containing physical robots or production Nav2 action servers.

## Known limitations

- Local development/test mode uses SQLAlchemy metadata creation by default; Compose disables it and relies on the versioned Alembic migration.
- Shared API-key authentication is not user identity, enterprise RBAC or device identity.
- Supplied approval envelopes are not cryptographically signed or verified against an enterprise approval authority.
- Audit rows are not tamper-proof or immutable storage.
- Single-instance service; high availability, horizontal scaling, distributed event streaming and disaster-recovery targets are not implemented.
- The sample thresholds in the digital-twin projector are illustrative, not approved operating limits.
- The ROS 2 package and Nav2/Gazebo launch profile are included, but the full Gazebo runtime has not been executed by hosted CI or verified on a local simulation host. Complete the local runtime acceptance steps in [ROS2_NAV2_SIMULATION.md](ROS2_NAV2_SIMULATION.md) before treating the simulation integration as runtime-verified.
- No physical hardware, live MQTT broker, OPC UA or Isaac Sim integration is connected.

Do not promote this stack to production OT or safety-critical use until the architecture, identity, authorization, audit, resilience, migrations, performance, threat model and domain-specific safety case have passed independent review.
