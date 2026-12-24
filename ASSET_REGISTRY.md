# BARI PI — Asset Registry

## Purpose

The asset registry introduces canonical identity for robotics, telecom and facilities/data-center assets. An asset record binds a stable UUID to a site-scoped asset tag, domain, asset type, parent relationship and bounded descriptive metadata. Observation and inspection records can optionally reference the canonical asset UUID.

The registry is descriptive and governance-oriented. It does not register credentials, establish device identity, authenticate sensors, authorize control actions, issue work orders or expose hardware interfaces. The current API uses one shared prototype API key and does not provide per-site RBAC or multi-tenant isolation.

## Asset identity

Each asset has:

- A server-generated UUID (`asset_id`) used by APIs and event references.
- A site-scoped `asset_tag`, unique within `(domain, site_id)`.
- Immutable `domain` and `site_id` identity after creation.
- Editable `name`, `asset_type`, `location` and descriptive `metadata`.
- An optional `parent_asset_id` for a same-domain, same-site hierarchy.
- A lifecycle status of `active` or `retired`.

`location` is a JSON object limited to 4 KiB. `metadata` is a JSON object limited to 16 KiB. Both must be finite JSON-compatible values. Do not put credentials, private keys, tokens, employee information or production secrets in these fields.

An optional `location.spatial_pose` describes an absolute pose in a declared site coordinate frame:

```json
{
  "spatial_pose": {
    "frame_id": "site-map",
    "position": {"x": 10.0, "y": 20.0, "z": 1.5},
    "orientation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0}
  }
}
```

XYZ values are meters in the declared frame. Orientation is an XYZW unit quaternion. The API rejects non-finite values, unreasonable coordinate magnitudes, unknown pose fields and non-normalized quaternions. The scene endpoint returns only poses whose declared `frame_id` matches the requested frame. It does not infer transforms from parent assets or convert frames. See [README](README.md#site-spatial-scene-and-coordinate-frame-contract).

An optional `location.spatial_geometry` describes a bounded primitive footprint in meters without external model files:

```json
{
  "spatial_geometry": {
    "primitive": "box",
    "dimensions": {"x": 2.0, "y": 1.0, "z": 2.5}
  }
}
```

Supported primitives are `box` (positive XYZ dimensions), `cylinder` (positive radius and height) and `sphere` (positive radius). Unsupported mesh URIs, arbitrary geometry keys, non-finite values, zero/negative dimensions and dimensions above the configured bound are rejected. The scene API returns these dimensions as descriptive rendering hints; they are not measured equipment dimensions or collision-certified geometry.



Parent assets must exist and be active when a child is created or re-parented. A parent must share the child’s domain and site. The hierarchy is limited to 50 levels and cycles are rejected. A parent cannot be retired while it has active children.

## API

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/v1/assets` | Create a canonical asset record |
| GET | `/v1/assets` | Filter assets by domain, site, type, status and parent; bounded pagination |
| GET | `/v1/assets/{asset_id}` | Retrieve one asset |
| GET | `/v1/assets/{asset_id}/children` | List direct descendants |
| PATCH | `/v1/assets/{asset_id}` | Update name, type, parent, location or metadata |
| POST | `/v1/assets/{asset_id}/retire` | Soft-retire an asset with an operator reason |

All routes require `X-API-Key`. Asset identity fields (`domain`, `site_id`, `asset_tag`) cannot be edited after creation. Hard deletion is not provided.

## Linking telemetry and inspection records

`POST /v1/observations`, `POST /v1/observations/batch` and `POST /v1/inspections/evaluate` accept an optional `asset_id`. When supplied, the API verifies that:

1. The asset exists and is active.
2. Its registered domain matches the event/frame domain.
3. The supplied `source_id` matches its registered `asset_tag`.

On acceptance, `asset_id` is stored on the observation or inspection row. Legacy records without an asset ID remain valid and queryable. The asset-scoped observation history endpoint returns linked records in descending observation-time order with bounded pagination and an optional metric filter. This allows phased adoption without inventing asset identity for historical events.

Exact-content event retries remain idempotent even after the referenced asset is subsequently retired; only new observations against retired assets are rejected. This preserves delivery guarantees while preventing new telemetry from being associated with retired equipment.

Asset counts are also exposed through fixed-cardinality Prometheus gauges by domain and lifecycle status. Asset tags, names, site IDs and UUIDs are not exported as metric labels.

## Lifecycle and history

Retirement is a soft lifecycle transition, not deletion. The record, its relationships and historical observation/inspection links remain queryable. A reason and UTC retirement timestamp are stored. Retired assets cannot be edited, re-parented, or used for new linked observations/inspections. Active children must be retired before their parent.

The registry does not yet implement asset transfer between sites, replacement/supersession graph, ownership approval, physical-device identity binding, configuration baselines, maintenance work orders or a versioned asset-change event ledger.

## Lifecycle change history

Every asset creation, effective descriptive update and retirement writes an append-only `asset_change_events` row in the same database transaction. The history endpoint is read-only and supports a bounded result limit. Events include before/after values for changed fields and the initial descriptive snapshot on creation. No actor identity is recorded because the current API authenticates a shared prototype key rather than an individual operator identity.

This is an application-level append-only pattern, not an immutable or tamper-proof ledger. A database administrator can alter or delete rows; production evidence retention requires separate database permissions, external audit export and integrity controls.

## Data and security limitations

- Site IDs and tags are catalogue fields, not authorization boundaries. An authenticated API caller can currently query multiple sites if they know the IDs.
- A shared API key is not a device credential or identity-aware access control.
- Asset metadata is ordinary application data in the same database as observations. Apply database encryption, backup, retention, access and change controls at deployment.
- A matching `source_id` tag does not authenticate the sensor that sent an event.
- Legacy events may remain unlinked; completeness of catalogue-to-telemetry mapping requires an operational reconciliation process.
- The registry has no physical control, safety function or claim of production CMDB certification.

## Acceptance

Automated tests cover API-key enforcement, uniqueness by domain/site/tag, parent-domain/site constraints, cycle and depth checks, metadata-size and JSON validation, bounded pagination, soft retirement, active-child retirement guards, observation and inspection linking, and preservation of exact-content retries after asset retirement.

Production use still requires an approved asset ownership model, site-level authorization, trustworthy device identity, catalogue reconciliation, change governance and target database operational acceptance.
