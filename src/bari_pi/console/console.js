(() => {
  "use strict";

  let apiKey = "";
  let selectedAssetId = "";
  let twinRequest = 0;
  let inventory = [];
  let inventoryOffset = 0;
  const pageSize = 100;
  let inventorySummary = { total: 0, active: 0, retired: 0 };
  let spatialRequest = 0;

  const el = (id) => document.getElementById(id);
  const status = (message, connected = false) => {
    el("connection-status").textContent = message;
    el("connection-status").classList.toggle("is-connected", connected);
  };

  function setControls(enabled) {
    for (const id of [
      "disconnect-button", "refresh-button", "domain-filter", "status-filter",
      "lookback-hours", "stale-minutes", "baseline-hours", "anomaly-threshold",
      "spatial-site", "spatial-frame", "spatial-refresh-button",
    ]) el(id).disabled = !enabled;
    el("connect-button").disabled = enabled;
  }

  function showError(message) {
    const node = el("connection-error");
    node.textContent = message;
    node.hidden = !message;
  }

  async function api(path) {
    const response = await fetch(path, {
      method: "GET",
      headers: { "X-API-Key": apiKey, "Accept": "application/json" },
      credentials: "same-origin",
      cache: "no-store",
    });
    if (response.status === 401) throw new Error("API key rejected. Verify the key and reconnect.");
    if (!response.ok) {
      let detail = "API request failed (" + response.status + ").";
      try {
        const payload = await response.json();
        if (typeof payload.detail === "string") detail = payload.detail;
      } catch (_) { /* Keep the generic error. */ }
      throw new Error(detail);
    }
    return response.json();
  }

  function cell(text) {
    const node = document.createElement("span");
    node.textContent = text == null || text === "" ? "—" : String(text);
    return node;
  }

  function renderAssets(rows, total) {
    const target = el("asset-rows");
    target.replaceChildren();
    inventory = rows;
    if (!rows.length) {
      const row = document.createElement("tr");
      const col = document.createElement("td");
      col.colSpan = 4;
      col.className = "empty-state";
      col.textContent = "No assets match these filters.";
      row.append(col);
      target.append(row);
    }
    for (const asset of rows) {
      const row = document.createElement("tr");
      row.className = "asset-row" + (asset.asset_id === selectedAssetId ? " selected" : "");
      row.tabIndex = 0;
      row.setAttribute("role", "button");
      row.setAttribute("aria-label", "Open " + asset.name);
      const name = document.createElement("td");
      const strong = document.createElement("strong");
      strong.textContent = asset.name;
      const tag = document.createElement("small");
      tag.textContent = asset.asset_tag;
      name.append(strong, tag);
      const domain = document.createElement("td");
      domain.append(cell(asset.domain));
      const site = document.createElement("td");
      site.append(cell(asset.site_id));
      const lifecycle = document.createElement("td");
      const badge = document.createElement("span");
      badge.className = "lifecycle " + asset.status;
      badge.textContent = asset.status;
      lifecycle.append(badge);
      row.append(name, domain, site, lifecycle);
      const selectAsset = () => loadTwin(asset.asset_id);
      row.addEventListener("click", selectAsset);
      row.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          selectAsset();
        }
      });
      target.append(row);
    }
    el("summary-total").textContent = String(inventorySummary.total);
    el("summary-active").textContent = String(inventorySummary.active);
    el("summary-retired").textContent = String(inventorySummary.retired);
    el("inventory-foot").textContent = "Showing " + rows.length + " of " + total + " assets matching the current filters.";
    const page = Math.floor(inventoryOffset / pageSize) + 1;
    const pages = Math.max(1, Math.ceil(total / pageSize));
    el("page-info").textContent = "Page " + page + " of " + pages;
    el("previous-page").disabled = !apiKey || inventoryOffset <= 0;
    el("next-page").disabled = !apiKey || inventoryOffset + rows.length >= total;
  }

  async function loadAssets() {
    const domain = el("domain-filter").value;
    const lifecycle = el("status-filter").value;
    const params = new URLSearchParams({ limit: String(pageSize), offset: String(inventoryOffset) });
    const activeParams = new URLSearchParams({ limit: "1", offset: "0", status: "active" });
    const retiredParams = new URLSearchParams({ limit: "1", offset: "0", status: "retired" });
    for (const query of [params, activeParams, retiredParams]) {
      if (domain) query.set("domain", domain);
    }
    if (lifecycle) params.set("status", lifecycle);
    const [result, activeCount, retiredCount] = await Promise.all([
      api("/v1/assets?" + params.toString()),
      api("/v1/assets?" + activeParams.toString()),
      api("/v1/assets?" + retiredParams.toString()),
    ]);
    inventorySummary = {
      total: Number(activeCount.total || 0) + Number(retiredCount.total || 0),
      active: Number(activeCount.total || 0),
      retired: Number(retiredCount.total || 0),
    };
    renderAssets(result.assets || [], result.total || 0);
    if (selectedAssetId && !inventory.some((asset) => asset.asset_id === selectedAssetId)) {
      clearTwin();
    }
  }

  function clearTwin() {
    twinRequest += 1;
    selectedAssetId = "";
    el("detail-status").textContent = "No asset selected";
    el("asset-identity").replaceChildren(cell("Select an asset from the inventory."));
    el("metric-grid").replaceChildren(cell("No telemetry summary available."));
    el("anomaly-count").textContent = "— candidates";
    el("anomaly-results").textContent = "Select an asset to compare recent readings with its historical baseline.";
    el("inspection-summary").replaceChildren(cell("Inspection evidence"), cell("—"));
    el("child-assets").textContent = "Select an asset to view its hierarchy.";
    el("asset-history").textContent = "Select an asset to view its change history.";
    el("recent-observations").replaceChildren();
    el("observations-count").textContent = "";
    el("summary-risk").textContent = "—";
    renderAssets(inventory, Number(el("summary-total").textContent || 0));
  }

  function riskClass(risk) {
    return ["normal", "warning", "critical", "unknown"].includes(risk) ? risk : "unknown";
  }

  function renderTwin(report) {
    selectedAssetId = report.asset.asset_id;
    const asset = report.asset;
    el("detail-status").textContent = asset.status;
    el("detail-status").className = "status-pill " + asset.status;
    const identity = el("asset-identity");
    identity.replaceChildren();
    const heading = document.createElement("h3");
    heading.textContent = asset.name;
    const detail = document.createElement("p");
    detail.textContent = asset.asset_tag + " · " + asset.domain + " · " + asset.site_id;
    const idText = document.createElement("small");
    idText.textContent = "Asset ID: " + asset.asset_id;
    identity.append(heading, detail, idText);

    const metrics = el("metric-grid");
    metrics.replaceChildren();
    if (!(report.metrics || []).length) {
      const empty = document.createElement("p");
      empty.className = "empty-state";
      empty.textContent = "No qualifying telemetry in this time window.";
      metrics.append(empty);
    }
    for (const metric of report.metrics || []) {
      const card = document.createElement("article");
      card.className = "metric-card";
      const top = document.createElement("div");
      top.className = "metric-top";
      const title = document.createElement("strong");
      title.textContent = metric.metric;
      const pill = document.createElement("span");
      pill.className = "risk " + riskClass(metric.risk_level);
      pill.textContent = metric.risk_level;
      top.append(title, pill);
      const current = document.createElement("div");
      current.className = "metric-current";
      current.textContent = Number(metric.latest_value).toLocaleString(undefined, { maximumFractionDigits: 3 }) + " " + metric.unit;
      const range = document.createElement("p");
      range.className = "metric-range";
      range.textContent = "Min " + metric.minimum + " · Max " + metric.maximum + " · Mean " + Number(metric.mean).toFixed(2);
      const samples = document.createElement("p");
      samples.className = "metric-range";
      samples.textContent = metric.sample_count + " samples · " + metric.freshness.replace("_", " ");
      const recommendation = document.createElement("p");
      recommendation.className = "metric-recommendation";
      recommendation.textContent = metric.recommendation;
      card.append(top, current, range, samples, recommendation);
      metrics.append(card);
    }

    const critical = Number(report.risk_counts?.critical || 0);
    const warning = Number(report.risk_counts?.warning || 0);
    const unknown = Number(report.risk_counts?.unknown || 0);
    const normal = Number(report.risk_counts?.normal || 0);
    const risk = critical ? "critical" : warning ? "warning" : unknown ? "unknown" : "normal";
    el("summary-risk").textContent = risk;
    el("summary-risk").className = "risk-value " + risk;

    const inspection = el("inspection-summary");
    inspection.replaceChildren();
    const label = document.createElement("span");
    label.className = "summary-label";
    label.textContent = "Inspection evidence";
    const value = document.createElement("strong");
    value.textContent = String(report.inspection_count) + " evaluations";
    const last = document.createElement("span");
    last.className = "muted";
    last.textContent = report.latest_inspection_risk ? "Latest result: " + report.latest_inspection_risk : "No inspections recorded";
    inspection.append(label, value, last);

    el("twin-interpretation").textContent =
      report.interpretation + " Metric groups: " + report.metric_count +
      "; observations considered: " + report.observations_considered +
      "; invalid timestamps: " + report.invalid_timestamp_count + ".";
    el("snapshot-meta").textContent = "Snapshot " + new Date(report.generated_at).toLocaleString() +
      " · " + report.lookback_hours + "h lookback · " + report.stale_after_minutes + "m stale threshold";
    renderAssets(inventory, Number(el("summary-total").textContent || 0));
  }

  function renderChildren(rows) {
    const target = el("child-assets");
    target.replaceChildren();
    if (!rows.length) {
      const empty = document.createElement("p");
      empty.className = "empty-state";
      empty.textContent = "No direct child assets are registered.";
      target.append(empty);
      return;
    }
    for (const asset of rows) {
      const item = document.createElement("div");
      item.className = "related-item";
      const details = document.createElement("div");
      const name = document.createElement("strong");
      name.textContent = asset.name;
      const tag = document.createElement("small");
      tag.textContent = asset.asset_tag + " · " + asset.asset_type + " · " + asset.status;
      details.append(name, tag);
      const open = document.createElement("button");
      open.type = "button";
      open.className = "button-secondary";
      open.textContent = "Open";
      open.addEventListener("click", () => loadTwin(asset.asset_id));
      item.append(details, open);
      target.append(item);
    }
  }

  function renderHistory(rows) {
    const target = el("asset-history");
    target.replaceChildren();
    if (!rows.length) {
      const empty = document.createElement("p");
      empty.className = "empty-state";
      empty.textContent = "No lifecycle events have been recorded.";
      target.append(empty);
      return;
    }
    for (const event of rows) {
      const item = document.createElement("div");
      item.className = "history-item";
      const heading = document.createElement("strong");
      heading.textContent = event.event_type;
      const occurred = document.createElement("small");
      occurred.textContent = new Date(event.occurred_at).toLocaleString();
      const changes = document.createElement("p");
      changes.textContent = JSON.stringify(event.changes || {});
      item.append(heading, occurred, changes);
      target.append(item);
    }
  }

  function renderRecentObservations(rows, total) {
    const target = el("recent-observations");
    target.replaceChildren();
    if (!rows.length) {
      const row = document.createElement("tr");
      const empty = document.createElement("td");
      empty.colSpan = 4;
      empty.className = "empty-state";
      empty.textContent = "No linked telemetry observations are available.";
      row.append(empty);
      target.append(row);
      el("observations-count").textContent = "0 linked observations.";
      return;
    }
    for (const observation of rows) {
      const row = document.createElement("tr");
      const observed = document.createElement("td");
      observed.textContent = new Date(observation.observed_at).toLocaleString();
      const metric = document.createElement("td");
      metric.textContent = observation.metric;
      const value = document.createElement("td");
      value.textContent = String(observation.value) + " " + observation.unit;
      const quality = document.createElement("td");
      quality.textContent = Number(observation.quality).toFixed(2);
      row.append(observed, metric, value, quality);
      target.append(row);
    }
    el("observations-count").textContent = "Showing " + rows.length + " of " + total + " linked observations.";
  }

  function renderAnomalies(report) {
    const target = el("anomaly-results");
    target.replaceChildren();
    const count = Number(report.anomaly_count || 0);
    el("anomaly-count").textContent = count + " candidates";
    if (!(report.metrics || []).length) {
      const empty = document.createElement("p");
      empty.className = "empty-state";
      empty.textContent = "No qualifying telemetry is available in the selected baseline and current windows.";
      target.append(empty);
      return;
    }
    let insufficient = 0;
    for (const metric of report.metrics) {
      const card = document.createElement("article");
      card.className = "anomaly-metric";
      const heading = document.createElement("div");
      heading.className = "anomaly-metric-heading";
      const title = document.createElement("strong");
      title.textContent = metric.metric + " (" + metric.unit + ")";
      const state = document.createElement("span");
      state.className = "risk " + (metric.baseline_status === "ready" ? (metric.anomaly_count ? "warning" : "normal") : "unknown");
      state.textContent = metric.baseline_status === "ready" ? (metric.anomaly_count + " deviations") : "insufficient baseline";
      heading.append(title, state);
      const summary = document.createElement("p");
      summary.className = "metric-range";
      summary.textContent = metric.baseline_status === "ready"
        ? metric.baseline_count + " baseline samples · median " + Number(metric.baseline_median).toFixed(3) +
          " · " + metric.scale_method + " scale · " + metric.current_count + " current samples"
        : metric.baseline_count + " baseline samples; " + metric.minimum_baseline_samples + " required.";
      card.append(heading, summary);
      if (metric.baseline_status !== "ready") insufficient += 1;
      for (const anomaly of metric.anomalies || []) {
        const item = document.createElement("div");
        item.className = "anomaly-item";
        const left = document.createElement("span");
        left.textContent = new Date(anomaly.observed_at).toLocaleString() + " · " + anomaly.direction;
        const right = document.createElement("strong");
        right.textContent = Number(anomaly.value).toLocaleString(undefined, { maximumFractionDigits: 4 }) +
          " " + metric.unit + (anomaly.score == null ? " · zero-variance deviation" : " · score " + Number(anomaly.score).toFixed(2));
        item.append(left, right);
        card.append(item);
      }
      target.append(card);
    }
    const footer = document.createElement("p");
    footer.className = "table-foot";
    footer.textContent = "Baseline " + report.baseline_hours + "h · current " + report.lookback_hours +
      "h · threshold " + report.threshold + " · " + insufficient +
      " metrics without sufficient baseline. Statistical screening only—not prediction, diagnosis or a safety alarm.";
    target.append(footer);
  }

  async function loadRelated(assetId, requestId) {
    const encoded = encodeURIComponent(assetId);
    const baselineHours = el("baseline-hours").value;
    const threshold = el("anomaly-threshold").value;
    const lookback = el("lookback-hours").value;
    const results = await Promise.allSettled([
      api("/v1/assets/" + encoded + "/children?limit=100&offset=0"),
      api("/v1/assets/" + encoded + "/history?limit=100"),
      api("/v1/assets/" + encoded + "/observations?limit=20&offset=0"),
      api("/v1/assets/" + encoded + "/anomalies?lookback_hours=" + lookback +
        "&baseline_hours=" + baselineHours + "&minimum_baseline_samples=10&threshold=" +
        threshold + "&min_quality=0.5"),
    ]);
    if (requestId !== twinRequest) return;
    const [children, history, observations, anomalies] = results;
    renderChildren(children.status === "fulfilled" ? children.value.assets || [] : []);
    renderHistory(history.status === "fulfilled" ? history.value : []);
    const observationResult = observations.status === "fulfilled" ? observations.value : { observations: [], total: 0 };
    renderRecentObservations(observationResult.observations || [], observationResult.total || 0);
    if (anomalies.status === "fulfilled") {
      renderAnomalies(anomalies.value);
    } else {
      el("anomaly-count").textContent = "unavailable";
      el("anomaly-results").textContent = "Anomaly screening is unavailable: " + (anomalies.reason?.message || "request failed");
    }
  }

  async function loadTwin(assetId = selectedAssetId) {
    if (!assetId || !apiKey) return;
    const requestId = ++twinRequest;
    const query = new URLSearchParams({
      lookback_hours: el("lookback-hours").value,
      stale_after_minutes: el("stale-minutes").value,
    });
    try {
      status("Loading asset twin…", true);
      const report = await api("/v1/assets/" + encodeURIComponent(assetId) + "/digital-twin?" + query.toString());
      if (requestId !== twinRequest) return;
      renderTwin(report);
      await loadRelated(assetId, requestId);
      if (requestId === twinRequest) status("Connected", true);
    } catch (error) {
      if (requestId !== twinRequest) return;
      showError(error.message || "Unable to load asset digital twin.");
      status("Request failed", false);
    }
  }

  function clearSpatialScene() {
    spatialRequest += 1;
    el("spatial-status").textContent = "No scene loaded";
    el("spatial-summary").textContent = "Connect to load spatial assets.";
    el("spatial-assets").replaceChildren(cell("No site scene loaded."));
    const canvas = el("spatial-canvas");
    const ctx = canvas.getContext("2d");
    if (ctx) {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = "#0d1829";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = "#8295ac";
      ctx.font = "18px system-ui";
      ctx.fillText("Spatial scene not loaded", 28, 52);
    }
  }
  function renderSpatialScene(scene) {
    const canvas = el("spatial-canvas");
    const ctx = canvas.getContext("2d");
    const assets = scene.assets || [];
    const points = assets.filter((asset) => asset.placement_status === "placed" && asset.spatial_pose).map((asset) => {
      const p = asset.spatial_pose.position;
      return { asset, x: (Number(p.x) - Number(p.y)) * 0.8660254038, y: (Number(p.x) + Number(p.y)) * 0.5 - Number(p.z) };
    });
    if (ctx) {
      const width = canvas.width;
      const height = canvas.height;
      const pad = 72;
      ctx.clearRect(0, 0, width, height);
      ctx.fillStyle = "#0d1829";
      ctx.fillRect(0, 0, width, height);
      ctx.fillStyle = "#93a7bf";
      ctx.font = "13px system-ui";
      ctx.fillText("FRAME: " + scene.frame_id, 22, 26);
      if (!points.length) {
        ctx.fillText("No placed assets in this frame", 22, 58);
      } else {
        const minX = Math.min(...points.map((p) => p.x));
        const maxX = Math.max(...points.map((p) => p.x));
        const minY = Math.min(...points.map((p) => p.y));
        const maxY = Math.max(...points.map((p) => p.y));
        const spanX = Math.max(1, maxX - minX);
        const spanY = Math.max(1, maxY - minY);
        const scale = Math.min((width - 2 * pad) / spanX, (height - 2 * pad) / spanY);
        for (let i = 0; i <= 10; i += 1) {
          const x = pad + (width - 2 * pad) * i / 10;
          const y = pad + (height - 2 * pad) * i / 10;
          ctx.strokeStyle = "#253b55";
          ctx.lineWidth = 1;
          ctx.beginPath(); ctx.moveTo(x, pad); ctx.lineTo(x, height - pad); ctx.stroke();
          ctx.beginPath(); ctx.moveTo(pad, y); ctx.lineTo(width - pad, y); ctx.stroke();
        }
        for (const point of points) {
          const sx = pad + (width - 2 * pad - spanX * scale) / 2 + (point.x - minX) * scale;
          const sy = height - pad - (height - 2 * pad - spanY * scale) / 2 - (point.y - minY) * scale;
          const geometry = point.asset.spatial_geometry;
          if (geometry) {
            const dimensions = geometry.dimensions || {};
            ctx.strokeStyle = "#78a9c7";
            ctx.fillStyle = "#183c50";
            ctx.lineWidth = 2;
            if (geometry.primitive === "box") {
              const footprint = Math.min(145, Math.max(18, (Number(dimensions.x) + Number(dimensions.y)) * scale * 0.42));
              const rise = Math.min(120, Math.max(8, Number(dimensions.z) * scale * 0.45));
              const rx = footprint * 0.5;
              const ry = footprint * 0.25;
              const top = [[sx, sy - rise], [sx + rx, sy - rise + ry], [sx, sy - rise + 2 * ry], [sx - rx, sy - rise + ry]];
              const bottom = top.map((corner) => [corner[0], corner[1] + rise]);
              const drawPath = (vertices, close) => {
                ctx.beginPath(); ctx.moveTo(vertices[0][0], vertices[0][1]);
                for (const vertex of vertices.slice(1)) ctx.lineTo(vertex[0], vertex[1]);
                if (close) ctx.closePath(); ctx.stroke();
              };
              drawPath(top, true); drawPath(bottom, true);
              for (let edge = 0; edge < 4; edge += 1) {
                ctx.beginPath(); ctx.moveTo(top[edge][0], top[edge][1]);
                ctx.lineTo(bottom[edge][0], bottom[edge][1]); ctx.stroke();
              }
            } else if (geometry.primitive === "cylinder") {
              const radius = Math.min(65, Math.max(8, Number(dimensions.radius) * scale * 0.5));
              const rise = Math.min(120, Math.max(8, Number(dimensions.height) * scale * 0.45));
              ctx.beginPath(); ctx.ellipse(sx, sy - rise, radius, radius * 0.42, 0, 0, Math.PI * 2); ctx.stroke();
              ctx.beginPath(); ctx.ellipse(sx, sy, radius, radius * 0.42, 0, 0, Math.PI); ctx.stroke();
              ctx.beginPath(); ctx.moveTo(sx - radius, sy - rise); ctx.lineTo(sx - radius, sy); ctx.stroke();
              ctx.beginPath(); ctx.moveTo(sx + radius, sy - rise); ctx.lineTo(sx + radius, sy); ctx.stroke();
            } else if (geometry.primitive === "sphere") {
              const radius = Math.min(65, Math.max(8, Number(dimensions.radius) * scale * 0.5));
              ctx.beginPath(); ctx.ellipse(sx, sy - radius, radius, radius, 0, 0, Math.PI * 2); ctx.stroke();
              ctx.beginPath(); ctx.ellipse(sx, sy - radius, radius, radius * 0.3, 0, 0, Math.PI * 2); ctx.stroke();
            }
          }
          ctx.fillStyle = "#63d5e6";
          ctx.beginPath(); ctx.arc(sx, sy, 4, 0, Math.PI * 2); ctx.fill();
          const q = point.asset.spatial_pose.orientation;
          const yaw = Math.atan2(
            2 * (Number(q.w) * Number(q.z) + Number(q.x) * Number(q.y)),
            1 - 2 * (Number(q.y) * Number(q.y) + Number(q.z) * Number(q.z))
          );
          const vx = (Math.cos(yaw) - Math.sin(yaw)) * 0.8660254038;
          const vy = (Math.cos(yaw) + Math.sin(yaw)) * 0.5;
          const endX = sx + vx * 24;
          const endY = sy - vy * 24;
          ctx.strokeStyle = "#63d5e6";
          ctx.lineWidth = 2;
          ctx.beginPath(); ctx.moveTo(sx, sy); ctx.lineTo(endX, endY); ctx.stroke();
          ctx.fillStyle = "#e8eef7";
          ctx.font = "12px system-ui";
          ctx.fillText(point.asset.asset_tag, sx + 11, sy - 8);
          ctx.fillStyle = "#9aabc0";
          ctx.font = "10px system-ui";
          const p = point.asset.spatial_pose.position;
          ctx.fillText("XYZ " + Number(p.x).toFixed(1) + ", " + Number(p.y).toFixed(1) + ", " + Number(p.z).toFixed(1) + " m", sx + 11, sy + 9);
        }
      }
    }
    el("spatial-status").textContent = points.length + " placed · " + assets.length + " returned";
    el("spatial-status").className = "status-pill" + (points.length ? " active" : "");
    el("spatial-summary").textContent = scene.total + " assets in site · " + scene.placed_count + " placed in frame · " + scene.unplaced_count + " unplaced · " + scene.different_frame_count + " in other frames · " + scene.invalid_pose_count + " invalid poses.";
    const list = el("spatial-assets");
    list.replaceChildren();
    if (!assets.length) { list.append(cell("No assets in this site match the current lifecycle filter.")); return; }
    for (const asset of assets) {
      const item = document.createElement("div"); item.className = "spatial-asset-item";
      const details = document.createElement("div");
      const name = document.createElement("strong"); name.textContent = asset.name;
      const meta = document.createElement("small");
      const poseQuality = asset.pose_quality === null || asset.pose_quality === undefined
        ? ""
        : " · quality " + Number(asset.pose_quality).toFixed(2);
      const poseTime = asset.pose_observed_at
        ? " · " + new Date(asset.pose_observed_at).toLocaleTimeString()
        : "";
      meta.textContent = asset.asset_tag + " · " + asset.placement_status +
        (asset.declared_frame_id ? " · " + asset.declared_frame_id : "") +
        " · " + asset.pose_source + poseQuality + poseTime;
      details.append(name, meta);
      const state = document.createElement("span"); state.className = "spatial-placement " + asset.placement_status; state.textContent = asset.placement_status.replace("_", " ");
      const inspect = document.createElement("button");
      inspect.type = "button";
      inspect.className = "button-secondary spatial-inspect-button";
      inspect.textContent = "Inspect pose stream";
      inspect.addEventListener("click", () => inspectSpatialAsset(asset));
      item.append(details, state, inspect); list.append(item);
    }
  }

  async function inspectSpatialAsset(asset) {
    if (!apiKey) return;
    const inspector = el("spatial-inspector");
    inspector.replaceChildren(cell("Loading pose quality and recent history for " + asset.asset_tag + "…"));
    const qualityPath = "/v1/assets/" + encodeURIComponent(asset.asset_id) + "/pose-quality?lookback_hours=24&min_quality=0.5&max_speed_mps=2.0&limit=500";
    const trailFrame = asset.declared_frame_id || el("spatial-frame").value.trim();
    const historyParams = new URLSearchParams({limit: "100", offset: "0"});
    if (trailFrame) historyParams.set("frame_id", trailFrame);
    const historyPath = "/v1/assets/" + encodeURIComponent(asset.asset_id) + "/pose-history?" + historyParams.toString();
    try {
      const [quality, history] = await Promise.all([api(qualityPath), api(historyPath)]);
      inspector.replaceChildren();
      const heading = document.createElement("h3");
      heading.textContent = asset.name + " · Pose stream review";
      inspector.append(heading);
      const summary = document.createElement("p");
      summary.className = "muted";
      summary.textContent = quality.sample_count + " samples in " + quality.lookback_hours + " hours · " +
        quality.valid_timestamp_count + " valid timestamps · " + quality.frame_transition_count + " frame transitions";
      inspector.append(summary);
      const stats = document.createElement("div");
      stats.className = "spatial-quality-grid";
      const metric = (label, value) => {
        const card = document.createElement("div"); card.className = "spatial-quality-card";
        const strong = document.createElement("strong"); strong.textContent = value;
        const small = document.createElement("small"); small.textContent = label;
        card.append(strong, small); stats.append(card);
      };
      const number = (value, digits = 2) => value === null || value === undefined ? "—" : Number(value).toFixed(digits);
      metric("Mean speed (m/s)", number(quality.mean_speed_mps));
      metric("Maximum speed (m/s)", number(quality.max_speed_mps));
      metric("Mean sample interval (s)", number(quality.mean_interval_seconds));
      metric("Maximum angular rate (rad/s)", number(quality.max_angular_rate_rad_s));
      metric("Mean sample quality", number(quality.mean_quality, 3));
      metric("Below quality threshold", String(quality.below_quality_threshold_count));
      inspector.append(stats);
      const frames = document.createElement("p");
      frames.className = "muted";
      frames.textContent = "Frames: " + Object.entries(quality.frame_counts || {}).map(([key, value]) => key + " (" + value + ")").join(" · ");
      inspector.append(frames);
      const interpretation = document.createElement("p");
      interpretation.className = "spatial-quality-note";
      interpretation.textContent = quality.interpretation;
      inspector.append(interpretation);
      const trailTitle = document.createElement("h4");
      trailTitle.textContent = "Recent trajectory · " + (history.frame_id || trailFrame || "unfiltered");
      inspector.append(trailTitle);
      const trailCanvas = document.createElement("canvas");
      trailCanvas.width = 760;
      trailCanvas.height = 180;
      trailCanvas.className = "spatial-trail-canvas";
      trailCanvas.setAttribute("role", "img");
      trailCanvas.setAttribute("aria-label", "Recent XY trajectory in one declared coordinate frame");
      inspector.append(trailCanvas);
      const trailContext = trailCanvas.getContext("2d");
      const frameForTrail = history.frame_id || trailFrame;
      const trailPoints = (history.poses || [])
        .filter((sample) => sample.spatial_pose && sample.spatial_pose.frame_id === frameForTrail)
        .map((sample) => sample.spatial_pose.position);
      if (trailContext) {
        const width = trailCanvas.width;
        const height = trailCanvas.height;
        const padding = 28;
        trailContext.fillStyle = "#0d1829";
        trailContext.fillRect(0, 0, width, height);
        trailContext.strokeStyle = "#29415a";
        trailContext.lineWidth = 1;
        trailContext.beginPath();
        trailContext.moveTo(padding, height - padding);
        trailContext.lineTo(width - padding, height - padding);
        trailContext.stroke();
        trailContext.beginPath();
        trailContext.moveTo(padding, padding);
        trailContext.lineTo(padding, height - padding);
        trailContext.stroke();
        if (trailPoints.length) {
          const xs = trailPoints.map((point) => Number(point.x));
          const ys = trailPoints.map((point) => Number(point.y));
          const minX = Math.min(...xs);
          const maxX = Math.max(...xs);
          const minY = Math.min(...ys);
          const maxY = Math.max(...ys);
          const spanX = Math.max(0.25, maxX - minX);
          const spanY = Math.max(0.25, maxY - minY);
          const screenPoint = (point) => ({
            x: padding + (Number(point.x) - minX) / spanX * (width - 2 * padding),
            y: height - padding - (Number(point.y) - minY) / spanY * (height - 2 * padding),
          });
          trailContext.strokeStyle = "#63d5e6";
          trailContext.lineWidth = 3;
          trailContext.beginPath();
          trailPoints.forEach((point, index) => {
            const screen = screenPoint(point);
            if (index === 0) trailContext.moveTo(screen.x, screen.y);
            else trailContext.lineTo(screen.x, screen.y);
          });
          trailContext.stroke();
          trailPoints.forEach((point, index) => {
            const screen = screenPoint(point);
            trailContext.fillStyle = index === trailPoints.length - 1 ? "#6ee7b7" : "#e8eef7";
            trailContext.beginPath();
            trailContext.arc(screen.x, screen.y, index === trailPoints.length - 1 ? 5 : 3, 0, Math.PI * 2);
            trailContext.fill();
          });
          trailContext.fillStyle = "#93a7bf";
          trailContext.font = "11px system-ui";
          trailContext.fillText("X " + minX.toFixed(2) + " to " + maxX.toFixed(2) + " m · Y " + minY.toFixed(2) + " to " + maxY.toFixed(2) + " m", padding, 16);
        } else {
          trailContext.fillStyle = "#93a7bf";
          trailContext.font = "13px system-ui";
          trailContext.fillText("No samples in this declared frame", padding, 48);
        }
      }
      const historyTitle = document.createElement("h4"); historyTitle.textContent = "Recent pose samples"; inspector.append(historyTitle);
      const samples = document.createElement("div"); samples.className = "spatial-history-list";
      const recent = (history.poses || []).slice().reverse().slice(0, 10);
      if (!recent.length) samples.append(cell("No pose telemetry has been stored for this asset."));
      for (const pose of recent) {
        const row = document.createElement("div"); row.className = "spatial-history-row";
        const left = document.createElement("span");
        left.textContent = new Date(pose.observed_at).toLocaleString() + " · " + pose.spatial_pose.frame_id;
        const p = pose.spatial_pose.position;
        const right = document.createElement("strong");
        right.textContent = "XYZ " + Number(p.x).toFixed(2) + ", " + Number(p.y).toFixed(2) + ", " + Number(p.z).toFixed(2) + " m";
        row.append(left, right); samples.append(row);
      }
      inspector.append(samples);
    } catch (error) {
      inspector.replaceChildren(cell(error.message || "Unable to load pose stream."));
    }
  }
  async function loadSpatialScene() {
    if (!apiKey) return;
    const siteInput = el("spatial-site");
    const siteId = siteInput.value.trim() || (inventory[0] ? inventory[0].site_id : "");
    const frameId = el("spatial-frame").value.trim();
    if (!siteId || !frameId) { el("spatial-status").textContent = "Site and frame required"; return; }
    siteInput.value = siteId;
    const requestId = ++spatialRequest;
    const params = new URLSearchParams({
      frame_id: frameId,
      include_retired: el("status-filter").value === "retired" ? "true" : "false",
      limit: "500",
      offset: "0",
    });
    el("spatial-status").textContent = "Loading…";
    try {
      const scene = await api("/v1/sites/" + encodeURIComponent(siteId) + "/spatial-scene?" + params.toString());
      if (requestId !== spatialRequest) return;
      renderSpatialScene(scene);
    } catch (error) {
      if (requestId !== spatialRequest) return;
      el("spatial-status").textContent = "Scene unavailable";
      el("spatial-summary").textContent = error.message || "Unable to load spatial scene.";
      el("spatial-assets").replaceChildren(cell("Spatial scene request failed."));
    }
  }
  async function refresh() {
    if (!apiKey) return;
    try {
      showError("");
      await loadAssets();
      if (selectedAssetId) await loadTwin(selectedAssetId);
      await loadSpatialScene();
      status("Connected", true);
      el("snapshot-meta").textContent = "Inventory refreshed " + new Date().toLocaleString();
    } catch (error) {
      showError(error.message || "Unable to refresh the asset inventory.");
      status("Request failed", false);
    }
  }

  el("connect-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    apiKey = el("api-key").value.trim();
    if (!apiKey) return;
    showError("");
    try {
      const result = await api("/v1/assets?limit=500&offset=0");
      renderAssets(result.assets || [], result.total || 0);
      setControls(true);
      el("api-key").value = "";
      el("api-key").placeholder = "Key held in memory until disconnect or page close";
      status("Connected", true);
      el("snapshot-meta").textContent = "Inventory loaded " + new Date().toLocaleString();
      if (inventory.length) {
        el("spatial-site").value = inventory[0].site_id;
        await loadTwin(inventory[0].asset_id);
        await loadSpatialScene();
      }
    } catch (error) {
      apiKey = "";
      el("api-key").value = "";
      setControls(false);
      showError(error.message || "Unable to connect to the BARI PI API.");
      status("Disconnected", false);
    }
  });

  el("disconnect-button").addEventListener("click", () => {
    apiKey = "";
    selectedAssetId = "";
    twinRequest += 1;
    inventory = [];
    el("api-key").value = "";
    el("api-key").placeholder = "Enter the BARI PI API key";
    inventoryOffset = 0;
    inventorySummary = { total: 0, active: 0, retired: 0 };
    renderAssets([], 0);
    clearTwin();
    clearSpatialScene();
    el("previous-page").disabled = true;
    el("next-page").disabled = true;
    el("page-info").textContent = "Page 1";
    setControls(false);
    showError("");
    status("Disconnected", false);
    el("snapshot-meta").textContent = "No snapshot loaded";
  });

  el("refresh-button").addEventListener("click", refresh);
  el("spatial-refresh-button").addEventListener("click", loadSpatialScene);
  el("domain-filter").addEventListener("change", () => { inventoryOffset = 0; refresh(); });
  el("status-filter").addEventListener("change", () => { inventoryOffset = 0; refresh(); });
  el("previous-page").addEventListener("click", () => {
    inventoryOffset = Math.max(0, inventoryOffset - pageSize);
    refresh();
  });
  el("next-page").addEventListener("click", () => {
    inventoryOffset += pageSize;
    refresh();
  });
  el("lookback-hours").addEventListener("change", () => loadTwin());
  el("stale-minutes").addEventListener("change", () => loadTwin());
  el("baseline-hours").addEventListener("change", () => loadTwin());
  el("anomaly-threshold").addEventListener("change", () => loadTwin());
  setControls(false);
})();
