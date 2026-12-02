const state = {
  apiBase: localStorage.getItem("nexus_api_base") || "http://127.0.0.1:8000",
  tenantId: localStorage.getItem("nexus_tenant_id") || "11111111-1111-4111-8111-111111111111",
  apiKey: localStorage.getItem("nexus_api_key") || "",
  warehouseId: "",
  autoRefresh: false,
  autoMs: 10000,
  syncing: false,
  warehouses: [],
  zones: [],
  products: [],
  items: [],
  tags: [],
  alerts: [],
  sessions: [],
  audits: [],
  readiness: null
};

let pollTimer = null;

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => el.classList.remove("show"), 2500);
}

function setView(viewName) {
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === viewName));
  document.querySelectorAll(".view-panel").forEach((p) => p.classList.toggle("hidden", p.id !== `view-${viewName}`));
}

function headers(withTenant = true) {
  const h = { "Content-Type": "application/json" };
  if (withTenant && state.tenantId.trim()) h["X-Tenant-Id"] = state.tenantId.trim();
  if (state.apiKey.trim()) h["X-API-Key"] = state.apiKey.trim();
  return h;
}

async function reqApi(path, { method = "GET", body = null, withTenant = true } = {}) {
  const base = state.apiBase.replace(/\/+$/, "");
  const res = await fetch(`${base}${path}`, {
    method,
    headers: headers(withTenant),
    body: body ? JSON.stringify(body) : null
  });
  const raw = await res.text();
  let parsed = null;
  try { parsed = raw ? JSON.parse(raw) : null; } catch { parsed = raw; }
  if (!res.ok) {
    const detail = parsed && parsed.detail ? parsed.detail : `HTTP ${res.status}`;
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return parsed;
}

function arr(v) {
  if (Array.isArray(v)) return v;
  if (v && Array.isArray(v.items)) return v.items;
  return [];
}

function fmt(ts) {
  if (!ts) return "-";
  return String(ts).replace("T", " ").slice(0, 19);
}

function escCsv(val) {
  const s = val === null || val === undefined ? "" : String(val);
  const safe = /^[=+\-@]/.test(s) ? "'" + s : s;
  return '"' + safe.replace(/"/g, '""') + '"';
}

function exportCsv(filename, cols, rows) {
  const lines = [cols.map(escCsv).join(","), ...rows.map((r) => r.map(escCsv).join(","))];
  const blob = new Blob(["\uFEFF" + lines.join("\r\n")], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
  toast(`Exported ${filename}`);
}

async function loadTenants() {
  const sel = document.getElementById("tenantSelect");
  try {
    const list = arr(await reqApi("/tenants", { withTenant: false }));
    sel.innerHTML = "";
    list.forEach((t) => {
      const opt = document.createElement("option");
      opt.value = t.id;
      opt.textContent = `${t.name} (${t.plan_type || "enterprise"})`;
      if (String(t.id).toLowerCase() === state.tenantId.toLowerCase()) opt.selected = true;
      sel.appendChild(opt);
    });
    if (list.length && !list.some((t) => String(t.id).toLowerCase() === state.tenantId.toLowerCase())) {
      state.tenantId = String(list[0].id);
      sel.value = state.tenantId;
      localStorage.setItem("nexus_tenant_id", state.tenantId);
    }
  } catch {}
}

async function syncAll(isAuto = false) {
  if (state.syncing) return;
  if (isAuto) {
    const active = document.activeElement ? document.activeElement.tagName : "";
    const drawerOpen = !document.getElementById("drawerBg").classList.contains("hidden");
    if (active === "INPUT" || active === "SELECT" || drawerOpen) return;
  }
  state.syncing = true;
  try {
    state.apiBase = document.getElementById("apiBaseInput").value.trim() || "http://127.0.0.1:8000";
    state.apiKey = document.getElementById("apiKeyInput").value.trim();
    state.warehouseId = document.getElementById("warehouseSelect").value;
    localStorage.setItem("nexus_api_base", state.apiBase);
    localStorage.setItem("nexus_api_key", state.apiKey);

    try {
      await reqApi("/health", { withTenant: false });
      let ready = null;
      try { ready = await reqApi("/readiness", { withTenant: false }); } catch {}
      state.readiness = ready;
      document.getElementById("apiStatusText").textContent = ready ? `Ready v${ready.version || "1.0.0"}` : "Online";
      document.getElementById("readinessBox").textContent = JSON.stringify(ready || { status: "ok" }, null, 2);
    } catch (e) {
      document.getElementById("apiStatusText").textContent = "Offline";
      toast(e.message);
    }

    if (!state.tenantId) return;

    const results = await Promise.allSettled([
      reqApi("/warehouses"),
      reqApi("/zones"),
      reqApi("/products"),
      reqApi("/items"),
      reqApi("/tags"),
      reqApi("/alerts"),
      reqApi("/inventory/sessions"),
      reqApi("/audit-logs")
    ]);

    state.warehouses = results[0].status === "fulfilled" ? arr(results[0].value) : [];
    state.zones = results[1].status === "fulfilled" ? arr(results[1].value) : [];
    state.products = results[2].status === "fulfilled" ? arr(results[2].value) : [];
    state.items = results[3].status === "fulfilled" ? arr(results[3].value) : [];
    state.tags = results[4].status === "fulfilled" ? arr(results[4].value) : [];
    state.alerts = results[5].status === "fulfilled" ? arr(results[5].value) : [];
    state.sessions = results[6].status === "fulfilled" ? arr(results[6].value) : [];
    state.audits = results[7].status === "fulfilled" ? arr(results[7].value) : [];

    populateControls();
    render();
    document.getElementById("syncMeta").textContent =
      `${state.autoRefresh ? "Auto (" + (state.autoMs / 1000) + "s) ? " : ""}Synced ${new Date().toLocaleTimeString()}`;
  } finally {
    state.syncing = false;
  }
}

function scopedItems() {
  return state.warehouseId ? state.items.filter((i) => i.warehouse_id === state.warehouseId) : state.items;
}
function scopedAlerts() {
  return state.warehouseId ? state.alerts.filter((a) => !a.warehouse_id || a.warehouse_id === state.warehouseId) : state.alerts;
}
function scopedSessions() {
  return state.warehouseId ? state.sessions.filter((s) => !s.warehouse_id || s.warehouse_id === state.warehouseId) : state.sessions;
}

function populateControls() {
  const whSel = document.getElementById("warehouseSelect");
  const curWh = state.warehouseId;
  whSel.innerHTML = `<option value="">All Warehouses (${state.warehouses.length})</option>` +
    state.warehouses.map((w) => `<option value="${w.id}">${w.name}</option>`).join("");
  whSel.value = curWh;

  const sWh = document.getElementById("sessWarehouse");
  sWh.innerHTML = state.warehouses.map((w) => `<option value="${w.id}">${w.name}</option>`).join("");
  if (curWh) sWh.value = curWh;

  const iZone = document.getElementById("itemZone");
  const curZone = iZone.value;
  iZone.innerHTML = `<option value="">All Zones</option>` +
    state.zones.map((z) => `<option value="${z.id}">${z.name} (${z.code || z.zone_type || ""})</option>`).join("");
  iZone.value = curZone;

  const sZone = document.getElementById("sessZone");
  sZone.innerHTML = `<option value="">Entire Warehouse</option>` +
    state.zones.map((z) => `<option value="${z.id}">${z.name} (${z.code || ""})</option>`).join("");

  const aType = document.getElementById("alertType");
  const curType = aType.value;
  const types = [...new Set(state.alerts.map((a) => a.alert_type).filter(Boolean))];
  aType.innerHTML = `<option value="">All Types</option>` + types.map((t) => `<option value="${t}">${t}</option>`).join("");
  aType.value = curType;
}

function render() {
  const items = scopedItems();
  const alerts = scopedAlerts();
  const sessions = scopedSessions();
  const openAlerts = alerts.filter((a) => a.status === "open");

  document.getElementById("navItemsCount").textContent = items.length;
  document.getElementById("navAlertsCount").textContent = openAlerts.length;
  document.getElementById("navSessionsCount").textContent = sessions.length;

  document.getElementById("kpiItems").textContent = items.length;
  document.getElementById("kpiItemsSub").textContent = `${state.products.length} products ? ${state.tags.length} tags`;
  document.getElementById("kpiOpenAlerts").textContent = openAlerts.length;
  document.getElementById("kpiAlertsSub").textContent = `${alerts.length} total exceptions`;

  const exp = sessions.reduce((s, x) => s + Number(x.expected_count || 0), 0);
  const mat = sessions.reduce((s, x) => s + Number(x.matched_count || 0), 0);
  document.getElementById("kpiMatchRate").textContent = exp > 0 ? `${Math.min(100, Math.round((mat / exp) * 100))}%` : "-";
  document.getElementById("kpiSessionsSub").textContent = `${mat} / ${exp} matched across ${sessions.length} sessions`;

  document.getElementById("kpiZones").textContent = state.zones.length;
  document.getElementById("kpiZonesSub").textContent = `${state.warehouses.length} facilities ? ${state.audits.length} audit logs`;

  const zoneMap = Object.fromEntries(state.zones.map((z) => [z.id, z]));
  const prodMap = Object.fromEntries(state.products.map((p) => [p.id, p]));
  const tagByItem = Object.fromEntries(state.tags.filter((t) => t.item_id).map((t) => [t.item_id, t.epc]));

  // Overview tables
  document.getElementById("cmdAlertsBody").innerHTML = openAlerts.slice(0, 6).map((a) => `
    <tr>
      <td class="mono">${a.epc || "-"}</td>
      <td><strong>${a.title || a.alert_type}</strong></td>
      <td><span class="badge ${a.severity || ""}">${a.severity || "-"}</span></td>
      <td><span class="badge ${a.status || ""}">${a.status || "-"}</span></td>
    </tr>
  `).join("") || `<tr><td colspan="4" class="muted">No open alerts</td></tr>`;

  document.getElementById("cmdActivityBody").innerHTML = state.audits.slice(0, 6).map((log) => `
    <tr>
      <td><span class="badge">${log.action || "-"}</span></td>
      <td>${log.entity_type || "-"}</td>
      <td class="mono">${fmt(log.created_at)}</td>
    </tr>
  `).join("") || `<tr><td colspan="3" class="muted">No recent activity</td></tr>`;

  // Topology view
  document.getElementById("zonesGrid").innerHTML = state.zones.map((z) => {
    const zItems = items.filter((i) => i.current_zone_id === z.id).length;
    const zAlerts = openAlerts.filter((a) => (a.zone_id || a.evidence?.zone_id) === z.id).length;
    const wh = state.warehouses.find((w) => w.id === z.warehouse_id);
    return `
      <div class="zone-card">
        <div class="panel-head" style="margin-bottom:6px">
          <strong>${z.name}</strong>
          <span class="badge">${z.code || z.zone_type || "zone"}</span>
        </div>
        <div class="muted" style="margin-bottom:10px">${wh ? wh.name : "Facility"} ? Type: ${z.zone_type || "-"}</div>
        <div class="kv"><span class="muted">Items in Zone</span><strong class="mono">${zItems}</strong></div>
        <div class="kv" style="border-bottom:none"><span class="muted">Open Alerts</span><strong class="mono">${zAlerts}</strong></div>
      </div>
    `;
  }).join("") || `<div class="muted">No zones configured</div>`;

  // Items table
  const q = document.getElementById("itemSearch").value.trim().toLowerCase();
  const stF = document.getElementById("itemStatus").value;
  const zF = document.getElementById("itemZone").value;
  const filteredItems = items.filter((it) => {
    if (stF && it.status !== stF) return false;
    if (zF && it.current_zone_id !== zF) return false;
    if (!q) return true;
    const epc = tagByItem[it.id] || "";
    const p = prodMap[it.product_id] || {};
    return `${epc} ${it.serial_number || ""} ${p.name || ""} ${p.sku || ""} ${it.status || ""}`.toLowerCase().includes(q);
  });

  document.getElementById("itemsBody").innerHTML = filteredItems.map((it) => {
    const p = prodMap[it.product_id] || {};
    const z = zoneMap[it.current_zone_id] || {};
    return `
      <tr style="cursor:pointer" onclick="openInspector('${it.id}')">
        <td class="mono">${tagByItem[it.id] || "-"}</td>
        <td><strong>${p.name || "Item"}</strong> <span class="muted mono">${p.sku || ""}</span></td>
        <td class="mono">${it.serial_number || "-"}</td>
        <td>${it.packaging_level || "-"}</td>
        <td><span class="badge ${it.status || ""}">${it.status || "-"}</span></td>
        <td>${z.name || "-"}</td>
        <td class="mono">${fmt(it.last_seen_at)}</td>
      </tr>
    `;
  }).join("") || `<tr><td colspan="7" class="muted">No matching items</td></tr>`;

  // Alerts table
  const aSt = document.getElementById("alertStatus").value;
  const aTp = document.getElementById("alertType").value;
  const aEpc = document.getElementById("alertEpc").value.trim().toLowerCase();
  const filteredAlerts = alerts.filter((a) => {
    if (aSt && a.status !== aSt) return false;
    if (aTp && a.alert_type !== aTp) return false;
    if (aEpc && !(a.epc || "").toLowerCase().includes(aEpc)) return false;
    return true;
  });

  document.getElementById("alertsBody").innerHTML = filteredAlerts.map((a) => {
    const rssi = a.evidence?.rssi !== undefined ? `RSSI ${a.evidence.rssi}` : "";
    const obs = a.evidence?.observed_at ? fmt(a.evidence.observed_at) : "";
    return `
      <tr>
        <td><strong>${a.title || a.alert_type}</strong><div class="muted">${a.description || a.alert_type}</div></td>
        <td class="mono">${a.epc || "-"}</td>
        <td><span class="badge ${a.severity || ""}">${a.severity || "-"}</span></td>
        <td><span class="badge ${a.status || ""}">${a.status || "-"}</span></td>
        <td class="mono">${[rssi, obs].filter(Boolean).join(" ? ") || "-"}</td>
        <td>
          <div class="actions">
            <button class="warn" onclick="patchAlert('${a.id}','acknowledged')">Ack</button>
            <button class="ok" onclick="patchAlert('${a.id}','resolved')">Resolve</button>
          </div>
        </td>
      </tr>
    `;
  }).join("") || `<tr><td colspan="6" class="muted">No matching alerts</td></tr>`;

  // Sessions table
  document.getElementById("sessionsBody").innerHTML = sessions.map((s) => {
    const eCnt = Number(s.expected_count || 0);
    const mCnt = Number(s.matched_count || 0);
    const rate = eCnt > 0 ? `${Math.min(100, Math.round((mCnt / eCnt) * 100))}%` : "-";
    const closed = (s.status || "").toLowerCase() === "closed";
    return `
      <tr>
        <td class="mono">${String(s.id).slice(0, 8)}</td>
        <td><span class="badge ${s.status || ""}">${s.status || "-"}</span></td>
        <td class="mono">${eCnt}</td>
        <td class="mono">${mCnt}</td>
        <td class="mono">${rate}</td>
        <td class="mono">${fmt(s.started_at)}</td>
        <td>${closed ? `<span class="muted">Closed</span>` : `<button class="ok" onclick="closeSess('${s.id}')">Close</button>`}</td>
      </tr>
    `;
  }).join("") || `<tr><td colspan="7" class="muted">No stocktake sessions</td></tr>`;

  // Audit table
  document.getElementById("auditBody").innerHTML = state.audits.slice(0, 30).map((log) => `
    <tr>
      <td><span class="badge">${log.action || "-"}</span></td>
      <td>${log.entity_type || "-"}</td>
      <td class="mono">${fmt(log.created_at)}</td>
    </tr>
  `).join("") || `<tr><td colspan="3" class="muted">No audit logs</td></tr>`;
}

function openInspector(itemId) {
  const it = state.items.find((x) => x.id === itemId);
  if (!it) return;
  const prod = state.products.find((p) => p.id === it.product_id) || {};
  const zone = state.zones.find((z) => z.id === it.current_zone_id) || {};
  const wh = state.warehouses.find((w) => w.id === it.warehouse_id) || {};
  const tag = state.tags.find((t) => t.item_id === it.id);
  const rows = [
    ["EPC", tag ? tag.epc : "-"],
    ["Product", `${prod.name || "-"} (${prod.sku || "-"})`],
    ["Serial", it.serial_number || "-"],
    ["Packaging", it.packaging_level || "-"],
    ["Status", it.status || "-"],
    ["Warehouse", wh.name || "-"],
    ["Zone", zone.name ? `${zone.name} (${zone.code || ""})` : "-"],
    ["Last Seen", fmt(it.last_seen_at)],
    ["Item ID", it.id]
  ];
  document.getElementById("drawerBody").innerHTML = rows.map(([k, v]) => `
    <div class="kv"><span class="muted">${k}</span><span class="mono">${v}</span></div>
  `).join("");
  document.getElementById("drawerBg").classList.remove("hidden");
}

async function patchAlert(id, status) {
  const payload = (status === "acknowledged" || status === "resolved")
    ? { status, actor_user_id: "33333333-3333-4333-8333-333333333301" }
    : { status };
  try {
    await reqApi(`/alerts/${id}`, { method: "PATCH", body: payload });
    toast(`Alert -> ${status}`);
    await syncAll(false);
  } catch (e) {
    toast(e.message);
  }
}

async function closeSess(id) {
  try {
    await reqApi(`/inventory/sessions/${id}/close`, { method: "POST" });
    toast("Session closed");
    await syncAll();
  } catch (e) {
    toast(e.message);
  }
}

function applyPolling() {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  const btn = document.getElementById("autoBtn");
  btn.textContent = state.autoRefresh ? `Auto: ON (${state.autoMs / 1000}s)` : "Auto: OFF";
  btn.classList.toggle("ok", state.autoRefresh);
  if (state.autoRefresh) pollTimer = setInterval(() => syncAll(true), state.autoMs);
}

// Events
document.querySelectorAll(".nav-item").forEach((b) => b.addEventListener("click", () => setView(b.dataset.view)));
document.getElementById("refreshBtn").addEventListener("click", () => syncAll(false));
document.getElementById("autoBtn").addEventListener("click", () => { state.autoRefresh = !state.autoRefresh; applyPolling(); });
document.getElementById("intervalSelect").addEventListener("change", (e) => { state.autoMs = Number(e.target.value) || 10000; if (state.autoRefresh) applyPolling(); });
document.getElementById("tenantSelect").addEventListener("change", (e) => { state.tenantId = e.target.value; localStorage.setItem("nexus_tenant_id", state.tenantId); syncAll(false); });
document.getElementById("warehouseSelect").addEventListener("change", () => { state.warehouseId = document.getElementById("warehouseSelect").value; render(); });

["itemSearch", "itemStatus", "itemZone", "alertStatus", "alertType", "alertEpc"].forEach((id) =>
  document.getElementById(id).addEventListener("input", render)
);

document.getElementById("knownEpcBtn").addEventListener("click", () => {
  const t = state.tags.find((x) => x.item_id);
  document.getElementById("readEpc").value = t ? t.epc : "E28011606000020474";
});

document.getElementById("unknownEpcBtn").addEventListener("click", () => {
  const hex = Math.floor(Math.random() * 0xffff).toString(16).padStart(4, "0").toUpperCase();
  document.getElementById("readEpc").value = `E28011606000020${hex}`;
});

document.getElementById("submitReadBtn").addEventListener("click", async () => {
  const payload = {
    epc: document.getElementById("readEpc").value.trim(),
    reader_id: document.getElementById("readReader").value.trim(),
    antenna_port: Number(document.getElementById("readAntenna").value || 1),
    rssi: Number(document.getElementById("readRssi").value || -48),
    observed_at: new Date().toISOString()
  };
  try {
    const res = await reqApi("/reads", { method: "POST", body: payload });
    document.getElementById("readLog").textContent = JSON.stringify(res, null, 2);
    toast("Read ingested");
    await syncAll(false);
  } catch (e) {
    document.getElementById("readLog").textContent = `Error: ${e.message}`;
    toast(e.message);
  }
});

document.getElementById("startSessBtn").addEventListener("click", async () => {
  const warehouse_id = document.getElementById("sessWarehouse").value;
  const zone_id = document.getElementById("sessZone").value;
  const body = zone_id ? { warehouse_id, zone_id } : { warehouse_id };
  try {
    const res = await reqApi("/inventory/sessions", { method: "POST", body });
    toast(`Session started (${String(res.id || "").slice(0, 8)})`);
    await syncAll(false);
  } catch (e) {
    toast(e.message);
  }
});

document.getElementById("exportItemsCsv").addEventListener("click", () => {
  const zoneMap = Object.fromEntries(state.zones.map((z) => [z.id, z]));
  const prodMap = Object.fromEntries(state.products.map((p) => [p.id, p]));
  const tagByItem = Object.fromEntries(state.tags.filter((t) => t.item_id).map((t) => [t.item_id, t.epc]));
  const rows = scopedItems().map((it) => {
    const p = prodMap[it.product_id] || {};
    const z = zoneMap[it.current_zone_id] || {};
    return [tagByItem[it.id] || "", p.sku || "", p.name || "", it.serial_number || "", it.packaging_level || "", it.status || "", z.name || "", it.last_seen_at || ""];
  });
  exportCsv(`nexus-items-${new Date().toISOString().slice(0, 10)}.csv`, ["EPC", "SKU", "Product", "Serial", "Packaging", "Status", "Zone", "Last Seen"], rows);
});

document.getElementById("exportAlertsCsv").addEventListener("click", () => {
  const rows = scopedAlerts().map((a) => [a.id || "", a.epc || "", a.alert_type || "", a.title || "", a.severity || "", a.status || "", a.evidence?.rssi ?? "", a.evidence?.observed_at || ""]);
  exportCsv(`nexus-alerts-${new Date().toISOString().slice(0, 10)}.csv`, ["ID", "EPC", "Type", "Title", "Severity", "Status", "RSSI", "Observed At"], rows);
});

document.getElementById("exportSessionsCsv").addEventListener("click", () => {
  const rows = scopedSessions().map((s) => {
    const eCnt = Number(s.expected_count || 0);
    const mCnt = Number(s.matched_count || 0);
    return [s.id || "", s.status || "", eCnt, mCnt, eCnt > 0 ? `${Math.min(100, Math.round((mCnt / eCnt) * 100))}%` : "0%", s.started_at || "", s.closed_at || ""];
  });
  exportCsv(`nexus-sessions-${new Date().toISOString().slice(0, 10)}.csv`, ["ID", "Status", "Expected", "Matched", "Match Rate", "Started", "Closed"], rows);
});

document.getElementById("closeDrawer").addEventListener("click", () => document.getElementById("drawerBg").classList.add("hidden"));
document.getElementById("drawerBg").addEventListener("click", (e) => { if (e.target.id === "drawerBg") e.currentTarget.classList.add("hidden"); });

document.getElementById("apiBaseInput").value = state.apiBase;
document.getElementById("apiKeyInput").value = state.apiKey;
loadTenants().then(() => syncAll(false));
function renderReconciliation(sessions) {
  const box = document.getElementById("reconDetails");
  const sel = document.getElementById("reconSessionSelect");
  if (!box || !sel) return;
  if (!sessions || !sessions.length) {
    box.innerHTML = `<span class="muted">No stocktake sessions available for reconciliation.</span>`;
    return;
  }
  const active = sessions.find((s) => String(s.id) === String(sel.value)) || sessions[0];
  const eCnt = Number(active.expected_count || 0);
  const mCnt = Number(active.matched_count || 0);
  const miss = Math.max(0, eCnt - mCnt);
  const pct = eCnt > 0 ? Math.min(100, Math.round((mCnt / eCnt) * 100)) : 0;
  const zone = state.zones.find((z) => z.id === active.zone_id);
  box.innerHTML = `
    <div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap">
      <span>Session <strong class="mono">${String(active.id).slice(0, 8)}</strong> · Zone: <strong>${zone ? zone.name : "Entire Warehouse"}</strong></span>
      <span class="badge ${active.status || ""}">${active.status || "-"}</span>
    </div>
    <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
    <div style="display:flex;gap:18px;flex-wrap:wrap" class="mono">
      <span>Expected: <strong>${eCnt}</strong></span>
      <span>Matched: <strong style="color:var(--ok)">${mCnt}</strong></span>
      <span>Missing / Unscanned: <strong style="color:${miss > 0 ? "var(--bad)" : "var(--muted)"}">${miss}</strong></span>
      <span>Accuracy: <strong>${pct}%</strong></span>
    </div>
  `;
}

const _origOpenInspector = typeof openInspector === "function" ? openInspector : null;
openInspector = function(itemId) {
  if (_origOpenInspector) _origOpenInspector(itemId);
  const it = state.items.find((x) => x.id === itemId);
  if (!it) return;
  const tag = state.tags.find((t) => t.item_id === it.id);
  const epc = tag ? tag.epc : null;
  const zone = state.zones.find((z) => z.id === it.current_zone_id) || {};
  const events = [];
  if (it.last_seen_at) {
    events.push({
      ts: it.last_seen_at,
      kind: "seen",
      title: `Last Observed in ${zone.name || "Facility"}`,
      meta: `Status: ${it.status || "-"}`
    });
  }
  state.alerts
    .filter((a) => a.item_id === it.id || (epc && a.epc === epc))
    .forEach((a) => {
      const rssi = a.evidence?.rssi !== undefined ? ` · RSSI ${a.evidence.rssi}` : "";
      events.push({
        ts: a.evidence?.observed_at || a.created_at || "",
        kind: "alert",
        title: `Exception: ${a.title || a.alert_type}`,
        meta: `Severity: ${a.severity || "-"} · Status: ${a.status || "-"}${rssi}`
      });
    });
  state.audits
    .filter((log) => String(log.entity_id || "") === String(it.id) || (epc && JSON.stringify(log).includes(epc)))
    .forEach((log) => {
      events.push({
        ts: log.created_at || "",
        kind: "audit",
        title: `Audit: ${log.action || "event"}`,
        meta: `Entity: ${log.entity_type || "-"}`
      });
    });
  events.sort((a, b) => String(b.ts).localeCompare(String(a.ts)));
  reqApi(`/items/${itemId}/history?limit=25`).then((hist) => {
    const rList = (hist && Array.isArray(hist.reads)) ? hist.reads : [];
    const drawerEl = document.getElementById("drawerBody");
    if (!drawerEl || !rList.length) return;
    const readCards = rList.map((rd) => {
      const zLbl = rd.zone_name ? `${rd.zone_name} (${rd.zone_code || ""})` : "Unmapped Zone";
      const dir = rd.direction_role ? ` · ${rd.direction_role}` : "";
      return `<div class="tl-item"><div class="tl-head"><span>Raw Read · ${zLbl}${dir}</span><span class="mono muted">${fmt(rd.observed_at)}</span></div><div class="muted" style="margin-top:4px">EPC <span class="mono">${rd.epc}</span> · Ant ${rd.antenna_port} · RSSI ${rd.rssi} dBm</div></div>`;
    }).join("");
    drawerEl.insertAdjacentHTML("beforeend", `<div style="margin-top:16px"><strong>Raw RFID Reads (${rList.length})</strong><div class="timeline-list">${readCards}</div></div>`);
  }).catch(() => {});

  const drawer = document.getElementById("drawerBody");
  if (drawer) {
    const tlHtml = events.length
      ? events.map((ev) => `<div class="tl-item ${ev.kind}"><div class="tl-head"><span>${ev.title}</span><span class="mono muted">${fmt(ev.ts)}</span></div><div class="muted" style="margin-top:4px">${ev.meta}</div></div>`).join("")
      : `<div class="muted">No movement or exception events recorded yet.</div>`;
    drawer.insertAdjacentHTML("beforeend", `<div style="margin-top:16px"><strong>Movement &amp; Event Timeline</strong><div class="timeline-list">${tlHtml}</div></div>`);
  }
};

let cmdActiveIdx = 0;
let cmdItems = [];

function buildCommandList(query = "") {
  const q = query.trim().toLowerCase();
  const list = [
    { label: "Go to Command Center", meta: "View", action: () => setView("command") },
    { label: "Go to Facility Topology", meta: "View", action: () => setView("topology") },
    { label: "Go to Assets & EPCs", meta: "View", action: () => setView("assets") },
    { label: "Go to Live Ingestion", meta: "View", action: () => setView("ingest") },
    { label: "Go to Exceptions", meta: "View", action: () => setView("exceptions") },
    { label: "Go to Stocktake & Reconciliation", meta: "View", action: () => setView("stocktake") },
    { label: "Sync All Telemetry Now", meta: "Action", action: () => syncAll(false) },
    { label: "Export Inventory CSV", meta: "CSV", action: () => document.getElementById("exportItemsCsv")?.click() },
    { label: "Export Alerts CSV", meta: "CSV", action: () => document.getElementById("exportAlertsCsv")?.click() }
  ];
  const tagByItem = Object.fromEntries(state.tags.filter((t) => t.item_id).map((t) => [t.item_id, t.epc]));
  state.items.forEach((it) => {
    list.push({
      label: `Inspect Asset: ${it.serial_number || String(it.id).slice(0, 8)}`,
      meta: tagByItem[it.id] || it.status || "Asset",
      action: () => { setView("assets"); openInspector(it.id); }
    });
  });
  state.alerts.filter((a) => a.status === "open").slice(0, 15).forEach((a) => {
    list.push({
      label: `Alert: ${a.title || a.alert_type}`,
      meta: a.epc || a.severity || "Open",
      action: () => setView("exceptions")
    });
  });
  return q ? list.filter((x) => `${x.label} ${x.meta}`.toLowerCase().includes(q)).slice(0, 14) : list.slice(0, 14);
}

function openCmdPalette() {
  const bg = document.getElementById("cmdBackdrop");
  const inp = document.getElementById("cmdInput");
  if (!bg || !inp) return;
  bg.classList.remove("hidden");
  inp.value = "";
  cmdActiveIdx = 0;
  renderCmdResults("");
  setTimeout(() => inp.focus(), 10);
}

function closeCmdPalette() {
  document.getElementById("cmdBackdrop")?.classList.add("hidden");
}

function renderCmdResults(q) {
  cmdItems = buildCommandList(q);
  const box = document.getElementById("cmdResults");
  if (!box) return;
  box.innerHTML = cmdItems.length
    ? cmdItems.map((item, i) => `<div class="cmd-row ${i === cmdActiveIdx ? "active" : ""}" onclick="runCmdIndex(${i})"><span><strong>${item.label}</strong></span><span class="mono muted">${item.meta}</span></div>`).join("")
    : `<div class="muted" style="padding:12px">No matching command or record.</div>`;
}

function runCmdIndex(idx) {
  const chosen = cmdItems[idx];
  closeCmdPalette();
  if (chosen && typeof chosen.action === "function") chosen.action();
}

const _origRender = typeof render === "function" ? render : null;
render = function() {
  if (_origRender) _origRender();
  const sList = typeof scopedSessions === "function" ? scopedSessions() : state.sessions;
  const rSel = document.getElementById("reconSessionSelect");
  if (rSel && sList.length) {
    const prev = rSel.value;
    rSel.innerHTML = sList.map((s) => `<option value="${s.id}">${String(s.id).slice(0, 8)} (${s.status})</option>`).join("");
    if (prev && sList.some((s) => String(s.id) === prev)) rSel.value = prev;
  }
  renderReconciliation(sList);
};

document.getElementById("cmdPaletteBtn")?.addEventListener("click", openCmdPalette);
document.getElementById("reconSessionSelect")?.addEventListener("change", () => renderReconciliation(scopedSessions()));
document.getElementById("cmdInput")?.addEventListener("input", (e) => { cmdActiveIdx = 0; renderCmdResults(e.target.value); });
document.getElementById("cmdInput")?.addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown") { e.preventDefault(); cmdActiveIdx = Math.min(cmdItems.length - 1, cmdActiveIdx + 1); renderCmdResults(e.target.value); }
  else if (e.key === "ArrowUp") { e.preventDefault(); cmdActiveIdx = Math.max(0, cmdActiveIdx - 1); renderCmdResults(e.target.value); }
  else if (e.key === "Enter") { e.preventDefault(); runCmdIndex(cmdActiveIdx); }
  else if (e.key === "Escape") { closeCmdPalette(); }
});
document.getElementById("cmdBackdrop")?.addEventListener("click", (e) => { if (e.target.id === "cmdBackdrop") closeCmdPalette(); });
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    const open = !document.getElementById("cmdBackdrop")?.classList.contains("hidden");
    if (open) closeCmdPalette(); else openCmdPalette();
  }
});
document.getElementById("runExitBurstBtn")?.addEventListener("click", async () => {
  const baseEpc = (document.getElementById("readEpc")?.value || "E28011606000020474").trim();
  const readerId = (document.getElementById("readReader")?.value || "55555555-5555-4555-8555-555555555501").trim();
  const ant = Number(document.getElementById("readAntenna")?.value || 1);
  const rssi = Number(document.getElementById("readRssi")?.value || -48);
  const logBox = document.getElementById("readLog");
  const outputs = [];
  for (let i = 1; i <= 3; i++) {
    const payload = {
      epc: baseEpc,
      reader_id: readerId,
      antenna_port: ant,
      rssi: rssi + (i - 2) * 2,
      observed_at: new Date().toISOString()
    };
    try {
      const res = await reqApi("/reads", { method: "POST", body: payload });
      outputs.push({ step: i, ok: true, response: res });
    } catch (e) {
      outputs.push({ step: i, ok: false, error: e.message });
    }
  }
  if (logBox) logBox.textContent = JSON.stringify(outputs, null, 2);
  toast("Burst sequence (3 reads) completed");
  await syncAll(false);
});
function renderFilteredAudits() {
  const tbody = document.querySelector("#auditTable tbody");
  const actionSel = document.getElementById("auditActionFilter");
  const qInput = document.getElementById("auditSearchInput");
  if (!tbody) return;

  const logs = Array.isArray(state.audits) ? state.audits : [];
  if (actionSel) {
    const prev = actionSel.value;
    const actions = Array.from(new Set(logs.map((l) => l.action).filter(Boolean))).sort();
    actionSel.innerHTML = `<option value="">All Actions (${logs.length})</option>` +
      actions.map((a) => `<option value="${a}">${a}</option>`).join("");
    if (prev && actions.includes(prev)) actionSel.value = prev;
  }

  const q = (qInput?.value || "").trim().toLowerCase();
  const act = actionSel?.value || "";
  const filtered = logs.filter((log) => {
    if (act && log.action !== act) return false;
    if (!q) return true;
    const blob = `${log.action || ""} ${log.entity_type || ""} ${log.entity_id || ""} ${log.actor_user_id || ""} ${JSON.stringify(log.details || log.metadata || {})}`.toLowerCase();
    return blob.includes(q);
  });

  tbody.innerHTML = filtered.length
    ? filtered.map((log) => {
        const meta = log.details || log.metadata || {};
        const metaStr = typeof meta === "string" ? meta : JSON.stringify(meta);
        return `<tr>
          <td class="mono">${fmt(log.created_at)}</td>
          <td><span class="badge">${log.action || "-"}</span></td>
          <td class="mono">${log.entity_type || "-"} · ${String(log.entity_id || "-").slice(0, 8)}</td>
          <td class="mono">${String(log.actor_user_id || "system").slice(0, 8)}</td>
          <td class="mono muted" style="max-width:340px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title='${metaStr.replace(/'/g, "&apos;")}'>${metaStr}</td>
        </tr>`;
      }).join("")
    : `<tr><td colspan="5" class="muted">No audit logs match the current filter.</td></tr>`;
}

const _prevRenderBeforeAudit = typeof render === "function" ? render : null;
render = function() {
  if (_prevRenderBeforeAudit) _prevRenderBeforeAudit();
  renderFilteredAudits();
};

document.getElementById("auditSearchInput")?.addEventListener("input", renderFilteredAudits);
document.getElementById("auditActionFilter")?.addEventListener("change", renderFilteredAudits);
function renderFilteredCatalogAndItems() {
  const itemsTbody = document.querySelector("#itemsTable tbody");
  const itemQ = (document.getElementById("itemSearchInput")?.value || "").trim().toLowerCase();
  const itemStSel = document.getElementById("itemStatusFilter");
  const items = Array.isArray(state.items) ? state.items : [];

  if (itemStSel && itemsTbody) {
    const prevSt = itemStSel.value;
    const statuses = Array.from(new Set(items.map((x) => x.status).filter(Boolean))).sort();
    itemStSel.innerHTML = `<option value="">All Statuses (${items.length})</option>` +
      statuses.map((s) => `<option value="${s}">${s}</option>`).join("");
    if (prevSt && statuses.includes(prevSt)) itemStSel.value = prevSt;

    const stVal = itemStSel.value || "";
    const filteredItems = items.filter((it) => {
      if (stVal && it.status !== stVal) return false;
      if (!itemQ) return true;
      const zoneName = state.zones?.find((z) => z.id === it.current_zone_id)?.name || "";
      const blob = `${it.name || ""} ${it.sku || ""} ${it.epc || ""} ${it.status || ""} ${zoneName} ${it.id || ""}`.toLowerCase();
      return blob.includes(itemQ);
    });

    itemsTbody.innerHTML = filteredItems.length
      ? filteredItems.map((it) => {
          const zoneName = state.zones?.find((z) => z.id === it.current_zone_id)?.name || it.current_zone_id || "-";
          return `<tr style="cursor:pointer" onclick="openInspector('${it.id}')">
            <td><strong>${it.name || "-"}</strong><div class="muted mono" style="font-size:12px">${it.sku || ""}</div></td>
            <td class="mono">${it.epc || "-"}</td>
            <td><span class="badge">${it.status || "-"}</span></td>
            <td>${zoneName}</td>
            <td class="mono">${fmt(it.last_seen_at)}</td>
          </tr>`;
        }).join("")
      : `<tr><td colspan="5" class="muted">No matching items found.</td></tr>`;
  }

  const tagsTbody = document.querySelector("#tagsTable tbody");
  const tagQ = (document.getElementById("tagSearchInput")?.value || "").trim().toLowerCase();
  const tagStSel = document.getElementById("tagStatusFilter");
  const tags = Array.isArray(state.tags) ? state.tags : [];

  if (tagStSel && tagsTbody) {
    const prevTSt = tagStSel.value;
    const tStatuses = Array.from(new Set(tags.map((t) => t.tag_status).filter(Boolean))).sort();
    tagStSel.innerHTML = `<option value="">All Tag Statuses (${tags.length})</option>` +
      tStatuses.map((s) => `<option value="${s}">${s}</option>`).join("");
    if (prevTSt && tStatuses.includes(prevTSt)) tagStSel.value = prevTSt;

    const tStVal = tagStSel.value || "";
    const filteredTags = tags.filter((t) => {
      if (tStVal && t.tag_status !== tStVal) return false;
      if (!tagQ) return true;
      const blob = `${t.epc || ""} ${t.tag_status || ""} ${t.item_id || ""} ${t.id || ""}`.toLowerCase();
      return blob.includes(tagQ);
    });

    tagsTbody.innerHTML = filteredTags.length
      ? filteredTags.map((t) => `<tr>
          <td class="mono">${t.epc || "-"}</td>
          <td><span class="badge">${t.tag_status || "-"}</span></td>
          <td class="mono">${t.item_id ? String(t.item_id).slice(0, 8) : "Unassigned"}</td>
          <td class="mono">${fmt(t.assigned_at)}</td>
        </tr>`).join("")
      : `<tr><td colspan="4" class="muted">No matching RFID tags found.</td></tr>`;
  }
}

const _prevRenderBeforeCatalog = typeof render === "function" ? render : null;
render = function() {
  if (_prevRenderBeforeCatalog) _prevRenderBeforeCatalog();
  renderFilteredCatalogAndItems();
};

["itemSearchInput", "itemStatusFilter"].forEach((id) => {
  const el = document.getElementById(id);
  el?.addEventListener(id.endsWith("Input") ? "input" : "change", renderFilteredCatalogAndItems);
});
["tagSearchInput", "tagStatusFilter"].forEach((id) => {
  const el = document.getElementById(id);
  el?.addEventListener(id.endsWith("Input") ? "input" : "change", renderFilteredCatalogAndItems);
});
let _smartRulesCache = null;

async function refreshSmartRules() {
  try {
    const res = await reqApi("/rules/evaluate");
    if (res) {
      _smartRulesCache = res;
      renderSmartRulesCard();
    }
  } catch (_) {}
}

function getActiveUserRole() {
  return (localStorage.getItem("nexus_user_role") || "admin").toLowerCase();
}

function setActiveUserRole(role) {
  localStorage.setItem("nexus_user_role", (role || "admin").toLowerCase());
  toast(`Active RBAC role: ${getActiveUserRole()}`);
}

function getWebhookUrl() {
  return (localStorage.getItem("nexus_webhook_url") || "").trim();
}

function saveWebhookUrl(url) {
  const clean = (url || "").trim();
  localStorage.setItem("nexus_webhook_url", clean);
  toast(clean ? "Webhook URL saved" : "Webhook URL cleared");
}

async function dispatchWebhookEvent(eventName, payload = {}) {
  const url = getWebhookUrl();
  if (!url) {
    toast("Set a Webhook URL first");
    return false;
  }
  try {
    const res = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Tenant-Id": TENANT_ID,
        "X-User-Role": getActiveUserRole(),
      },
      body: JSON.stringify({
        event: eventName,
        role: getActiveUserRole(),
        tenant_id: TENANT_ID,
        timestamp: new Date().toISOString(),
        ...payload,
      }),
    });
    toast(`Webhook ${eventName}: HTTP ${res.status}`);
    return res.ok;
  } catch (err) {
    toast(`Webhook dispatch failed: ${err.message}`);
    return false;
  }
}

async function downloadExecutiveExport(fmt) {
  try {
    const role = getActiveUserRole();
    const url = `${API_BASE}/analytics/export?fmt=${fmt}`;
    const resp = await fetch(url, {
      headers: {
        "X-Tenant-Id": TENANT_ID,
        "X-User-Role": role,
      },
    });
    if (!resp.ok) throw new Error(`Export failed (${resp.status}) for role '${role}'`);
    const blob = await resp.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `nexus-rfid-executive-report.${fmt}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    toast(`Exported ${fmt.toUpperCase()} as ${role}`);
    if (getWebhookUrl()) {
      await dispatchWebhookEvent("analytics.exported", { format: fmt });
    }
  } catch (e) {
    toast(e.message);
  }
}

function renderSmartRulesCard() {
  const panel = document.getElementById("enterpriseExecutivePanel");
  if (!panel || !_smartRulesCache) return;

  let box = document.getElementById("smartRulesBox");
  if (!box) {
    box = document.createElement("div");
    box.id = "smartRulesBox";
    box.style.cssText = "margin-top:14px;padding:12px;border-radius:10px;border:1px solid rgba(148,163,184,0.14);background:rgba(15,23,42,0.55);";
    panel.appendChild(box);
  }

  const findings = (_smartRulesCache.findings || []).slice(0, 6);
  const rows = findings.map((f) => `<tr>
    <td><span class="badge">${f.severity}</span></td>
    <td class="mono">${f.rule_code}</td>
    <td>${f.title}</td>
  </tr>`).join("") || `<tr><td colspan="3" class="muted">No active rule violations detected.</td></tr>`;

  const curRole = getActiveUserRole();
  const curWebhook = getWebhookUrl();
  box.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px">
      <div style="font-weight:600;font-size:13px">Smart Rules Engine (${_smartRulesCache.total_findings} findings)</div>
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
        <label style="font-size:12px" class="muted">Role:
          <select onchange="setActiveUserRole(this.value)" style="margin-left:4px;padding:3px 6px;border-radius:6px">
            <option value="admin" ${curRole === "admin" ? "selected" : ""}>admin</option>
            <option value="operator" ${curRole === "operator" ? "selected" : ""}>operator</option>
            <option value="auditor" ${curRole === "auditor" ? "selected" : ""}>auditor</option>
            <option value="viewer" ${curRole === "viewer" ? "selected" : ""}>viewer</option>
          </select>
        </label>
        <button class="btn" style="padding:4px 10px;font-size:12px" onclick="downloadExecutiveExport('csv')">Export CSV</button>
        <button class="btn" style="padding:4px 10px;font-size:12px" onclick="downloadExecutiveExport('json')">Export JSON</button>
      </div>
    </div>
    <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px">
      <input id="nexusWebhookInput" type="url" value="${curWebhook}" placeholder="https://example.com/webhook" style="flex:1;min-width:220px;padding:5px 8px;border-radius:6px;font-size:12px" />
      <button class="btn" style="padding:4px 10px;font-size:12px" onclick="saveWebhookUrl(document.getElementById('nexusWebhookInput').value)">Save Webhook</button>
      <button class="btn" style="padding:4px 10px;font-size:12px" onclick="saveWebhookUrl(document.getElementById('nexusWebhookInput').value); dispatchWebhookEvent('smart_rules.snapshot', { findings_count: ${_smartRulesCache.total_findings || 0} })">Send Webhook</button>
    </div>
    <div class="table-wrap"><table>
      <thead><tr><th>Severity</th><th>Rule</th><th>Finding</th></tr></thead>
      <tbody>${rows}</tbody>
    </table></div>
  `;
}

const _prevRenderBeforeRules = typeof render === "function" ? render : null;
render = function() {
  if (_prevRenderBeforeRules) _prevRenderBeforeRules();
  renderSmartRulesCard();
};

refreshSmartRules();
setInterval(refreshSmartRules, 20000);
