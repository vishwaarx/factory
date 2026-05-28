"use strict";

/* =====================================================================
   Factory · TML Supply Chain — multi-page SPA
   Hash-router + per-page renderers + auto-follow-VIN navigation.
   ===================================================================== */

const REFRESH_MS_IDLE = 4000;
const REFRESH_MS_ACTIVE = 1500;

const PRESETS = {
  fast:    { model: "NEXON-XZP-D",   color: "Daytona Grey",    dealer: "BLR-042", customer: "Rahul Sharma" },
  wip:     { model: "NEXON-XZP-D",   color: "Flame Red",       dealer: "HYD-018", customer: "Priya Iyer"   },
  build:   { model: "NEXON-XZP-D",   color: "Fearless Purple", dealer: "MUM-091", customer: "Amit Patel"   },
  blocked: { model: "TIAGO-XZP-CNG", color: "Flame Red",       dealer: "DEL-055", customer: "Neha Singh"   },
};

// ───── Stage → page mapping (for auto-follow + counts) ─────────────────────
const STAGE_TO_PAGE = {
  inventory_check:        "routing",
  wip_check:              "routing",
  supply_chain_check:     "routing",
  demand_intake:          "production",
  factory_bom:            "production",
  factory_calloff:        "production",
  factory_tier1_ack:      "production",
  factory_schedule:       "production",
  factory_production:     "production",
  subassembly_trim:       "subassembly",
  subassembly_chassis:    "subassembly",
  subassembly_final:      "subassembly",
  subassembly_testing:    "subassembly",
  dispatch_allocate:      "dispatch",
  dispatch_logistics:     "dispatch",
  dispatch_transit:       "dispatch",
  dealer_received:        "dealer",
  blocked_supply_shortage:"home",
};

// Per-page sub-stage lists (for the phase-lanes row at the top of each page)
const PAGE_SUBSTAGES = {
  routing: [
    { stage: "inventory_check",     label: "Inventory check",   blurb: "Match finished stock" },
    { stage: "wip_check",           label: "WIP check",         blurb: "Attach to in-flight build" },
    { stage: "supply_chain_check",  label: "Supply chain",      blurb: "Tier 1 / 2 / 3 depth" },
  ],
  production: [
    { stage: "factory_bom",         label: "BOM",         blurb: "Explode bill of materials" },
    { stage: "factory_calloff",     label: "Call-offs",   blurb: "Tier 1 supplier orders" },
    { stage: "factory_tier1_ack",   label: "T1 ACK",      blurb: "Confirm / escalate" },
    { stage: "factory_schedule",    label: "Schedule",    blurb: "Lock plant ETA" },
    { stage: "factory_production",  label: "Shop floor",  blurb: "Press → weld → paint" },
  ],
  subassembly: [
    { stage: "subassembly_trim",    label: "Trim line",   blurb: "Interior + harness" },
    { stage: "subassembly_chassis", label: "Chassis",     blurb: "Marry engine + suspension" },
    { stage: "subassembly_final",   label: "Final line",  blurb: "Fluids + calibration" },
    { stage: "subassembly_testing", label: "Quality gate",blurb: "Pass / rework / fail" },
  ],
  dispatch: [
    { stage: "dispatch_allocate",   label: "Allocate",    blurb: "Pick dealer + priority" },
    { stage: "dispatch_logistics",  label: "Logistics",   blurb: "Transporter + route" },
    { stage: "dispatch_transit",    label: "Transit",     blurb: "Track + ETA updates" },
    { stage: "dealer_received",     label: "Received",    blurb: "Terminal — handoff" },
  ],
};

const STAGE_GROUP_FOR_ICON = {
  factory:     ["factory_bom", "factory_calloff", "factory_tier1_ack", "factory_schedule", "factory_production"],
  sub:         ["subassembly_trim", "subassembly_chassis", "subassembly_final", "subassembly_testing"],
  dispatch:    ["dispatch_allocate", "dispatch_logistics", "dispatch_transit", "dealer_received"],
  inventory:   ["inventory_check"],
  wip:         ["wip_check"],
  blocked:     ["blocked_supply_shortage", "supply_chain_check"],
};

const STAGE_ICONS = { factory: "F", sub: "S", dispatch: "D", inventory: "I", wip: "W", blocked: "!" };

const SUB_STAGE_LABELS = {
  demand_intake: "intake",
  inventory_check: "stock", wip_check: "wip", supply_chain_check: "supply",
  factory_bom: "bom", factory_calloff: "calloff", factory_tier1_ack: "ack",
  factory_schedule: "schedule", factory_production: "production",
  subassembly_trim: "trim", subassembly_chassis: "chassis",
  subassembly_final: "final", subassembly_testing: "QC",
  dispatch_allocate: "allocate", dispatch_logistics: "logistics",
  dispatch_transit: "transit", dealer_received: "received",
  blocked_supply_shortage: "blocked",
};

function stageGroupOf(stage) {
  for (const [group, list] of Object.entries(STAGE_GROUP_FOR_ICON)) {
    if (list.includes(stage)) return group;
  }
  return "factory";
}

// ───── Fetch helpers ────────────────────────────────────────────────────────
async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`${res.status} ${res.statusText}: ${text}`);
  }
  return res.json();
}

function escapeHtml(s) {
  if (s == null) return "";
  return String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]));
}

function setText(id, value) {
  const el = document.getElementById(id);
  if (el != null) el.textContent = value;
}

function setConn(ok) {
  const el = document.getElementById("conn-pill");
  if (!el) return;
  el.innerHTML = `<span class="pill-dot ${ok ? "live" : ""}"></span>${ok ? "connected" : "offline"}`;
  el.className = "pill " + (ok ? "pill-ok" : "pill-err");
}

// ───── Router ───────────────────────────────────────────────────────────────
const VALID_ROUTES = new Set([
  "home", "submit", "routing", "production", "subassembly", "dispatch",
  "dealer", "suppliers", "inventory", "forecast", "alerts",
]);

function currentRoute() {
  const hash = (location.hash || "#/home").replace(/^#\//, "");
  return VALID_ROUTES.has(hash) ? hash : "home";
}

function navigate(route, { manual = false } = {}) {
  if (manual) _followVin = null;   // user clicked a nav link — stop following
  if (currentRoute() === route) { renderRouteUI(); return; }
  location.hash = "#/" + route;    // triggers hashchange → renderRoute()
}

function renderRoute() {
  const route = currentRoute();
  document.querySelectorAll(".page").forEach(p => {
    p.classList.toggle("hidden", p.dataset.page !== route);
  });
  document.querySelectorAll(".nav-item").forEach(a => {
    a.classList.toggle("active", a.dataset.route === route);
  });
  // Forecast page is heavy — only fetch when visited
  if (route === "forecast") refreshForecast();
  // Trigger a refresh so the now-visible page has data right away
  refreshAll();
}

function renderRouteUI() { /* alias for clarity in some flows */ renderRoute(); }

// ───── Auto-follow VIN (dedicated fast-poll, decoupled from refreshAll) ────
let _followVin = null;
let _lastFollowStage = null;
let _followPollTimer = null;
let _followCleared = false;

const FOLLOW_POLL_MS = 500;   // tight loop so route advances near-instantly

function setFollowVin(vin) {
  _followVin = vin;
  _lastFollowStage = null;
  _followCleared = false;
  const banner = document.getElementById("follow-banner");
  const vinEl = document.getElementById("follow-vin");
  if (banner && vinEl) {
    banner.classList.toggle("hidden", !vin);
    vinEl.textContent = vin || "—";
    document.getElementById("follow-stage").textContent = vin ? "stage …" : "stage —";
    document.getElementById("follow-route").textContent = vin ? "navigating…" : "on —";
  }
  // (Re)start the fast-poll
  if (_followPollTimer) { clearInterval(_followPollTimer); _followPollTimer = null; }
  if (vin) {
    pollFollowOnce();   // fire immediately
    _followPollTimer = setInterval(pollFollowOnce, FOLLOW_POLL_MS);
  }
}

async function pollFollowOnce() {
  if (!_followVin || _followCleared) return;
  try {
    const s = await api(`/api/pipeline/status/${_followVin}`);
    if (!s || !s.vehicle) return;
    const stage = s.vehicle.stage;
    const targetPage = STAGE_TO_PAGE[stage];

    // Banner update
    const stageEl = document.getElementById("follow-stage");
    const routeEl = document.getElementById("follow-route");
    if (stageEl) stageEl.textContent = "stage " + stage;
    if (routeEl && targetPage) routeEl.textContent = "on /" + targetPage;

    if (!targetPage) return;
    if (stage === _lastFollowStage) return;
    _lastFollowStage = stage;

    if (currentRoute() !== targetPage) {
      location.hash = "#/" + targetPage;
    }

    // Terminal: navigate once, then drop follow after a short pause
    if (stage === "dealer_received" || stage === "blocked_supply_shortage") {
      _followCleared = true;
      setTimeout(() => setFollowVin(null), 5000);
    }
  } catch (e) {
    // tolerate transient errors — keep polling
  }
}

// Backward-compat shim: refreshAll used to call this. Kept as a no-op since
// the dedicated poll above handles navigation, and the broad refresh might
// be running on slightly stale data.
function maybeAutoNavigate(_vehicles) { /* no-op — see pollFollowOnce() */ }

// ───── Top-bar pills + stats ────────────────────────────────────────────────
function renderTopbarStats(kpis) {
  const inflight = (kpis.factory.in_progress || 0) + (kpis.subassembly.in_progress || 0) + (kpis.dispatch.in_progress || 0);
  setText("ts-orders", `${kpis.orders.fulfilled}/${kpis.orders.total}`);
  setText("ts-inflight", inflight);
  setText("ts-blocked", kpis.orders.blocked || 0);
}

function renderT1Status(status) {
  const el = document.getElementById("t1-pill");
  if (!el) return;
  if (status && status.online) {
    const builds = status.health?.builds_completed ?? 0;
    el.innerHTML = `<span class="pill-dot live"></span>T1: online · ${builds} builds`;
    el.className = "pill pill-ok";
    el.title = `Tier 1 modules agent at ${status.url}`;
  } else {
    el.innerHTML = `<span class="pill-dot"></span>T1: offline`;
    el.className = "pill pill-warn";
    el.title = "Tier 1 modules agent unreachable — the Factory will use simulated Tier 1";
  }
}

function renderDealerMarketStatus(status) {
  const pill = document.getElementById("dm-pill");
  if (!pill) return;
  if (status && status.online) {
    const total = status.sim?.stats?.customers_total ?? 0;
    pill.innerHTML = `<span class="pill-dot live"></span>Dealer: online · ${total} customers`;
    pill.className = "pill pill-ok";
    pill.title = `Marketplace at ${status.url}`;
  } else {
    pill.innerHTML = `<span class="pill-dot"></span>Dealer: offline`;
    pill.className = "pill pill-warn";
    pill.title = "Dealer marketplace unreachable — Factory still completes locally";
  }
}

// ───── KPIs ──────────────────────────────────────────────────────────────────
function renderKpis(kpis) {
  const wipCount = Object.values(kpis.inventory.wip_by_stage || {}).reduce((a,b)=>a+b,0);
  const cards = [
    { label: "Orders fulfilled", value: `${kpis.orders.fulfilled}/${kpis.orders.total}`, delta: `${kpis.orders.fill_rate_pct ?? 0}% fill · ${kpis.avg_cycle_time_days ?? 0}d cycle` },
    { label: "Blocked orders",   value: kpis.orders.blocked || 0, delta: "supply shortage",
      accent: (kpis.orders.blocked > 0) ? "accent-err" : "" },
    { label: "Finished stock",   value: kpis.inventory.finished.total_available, delta: "available for fast path", accent: "accent-ok" },
    { label: "WIP",              value: wipCount, delta: "vehicles in production" },
    { label: "Factory util.",    value: (kpis.factory.utilization_pct ?? 0) + "%", delta: `${kpis.factory.in_progress} on the line` },
    { label: "Quality holds",    value: kpis.subassembly.quality_holds, delta: "at QC gate",
      accent: kpis.subassembly.quality_holds > 0 ? "accent-warn" : "" },
    { label: "Supply health",    value: (kpis.supply_chain_health_pct ?? 0) + "%", delta: "fulfilable parts" },
    { label: "Tier 1 OTP",       value: (kpis.tier1_on_time_pct ?? 0) + "%", delta: "call-off confirmations" },
  ];
  const root = document.getElementById("kpis-home");
  if (root) {
    root.innerHTML = cards.map(c => `
      <div class="kpi ${c.accent || ""}">
        <div class="label">${c.label}</div>
        <div class="value">${c.value}</div>
        <div class="delta">${c.delta || ""}</div>
      </div>
    `).join("");
  }
}

// ───── Path mix bar ─────────────────────────────────────────────────────────
function renderPathMix(kpis) {
  const counts = kpis.path_mix.counts || { fast: 0, wip: 0, build: 0, blocked: 0 };
  const total = Object.values(counts).reduce((a,b)=>a+(b||0),0);
  const bar = document.getElementById("path-mix-bar");
  if (!bar) return;
  if (total === 0) {
    bar.innerHTML = `<div class="seg" style="flex:1; background: var(--surface-soft)"></div>`;
    document.getElementById("path-mix-legend").innerHTML = `<span class="faint">No orders routed yet.</span>`;
    document.getElementById("path-mix-counts").textContent = "0 orders routed";
    return;
  }
  const pct = (n) => Math.round(100 * (n / total));
  const segs = [
    { name: "fast",    count: counts.fast    || 0, color: "var(--path-fast)" },
    { name: "wip",     count: counts.wip     || 0, color: "var(--path-wip)" },
    { name: "build",   count: counts.build   || 0, color: "var(--path-build)" },
    { name: "blocked", count: counts.blocked || 0, color: "var(--path-blocked)" },
  ];
  bar.innerHTML = segs.map(s => s.count > 0
    ? `<div class="seg ${s.name}" style="flex:${s.count}" title="${s.name} · ${s.count}"></div>` : "").join("");
  document.getElementById("path-mix-legend").innerHTML = segs.map(s => `
    <span><span class="lg-dot" style="background:${s.color}"></span>
      <strong style="color:var(--text)">${s.name}</strong> · ${s.count} (${pct(s.count)}%)</span>
  `).join("");
  document.getElementById("path-mix-counts").textContent = `${total} orders routed`;
}

// ───── Global pipeline flow (Home page only) ────────────────────────────────
function renderPipelineFlow(vehicles) {
  const PIPELINE_LANES = [
    { key: "intake",      title: "Intake",      icon: "1", stages: ["demand_intake"] },
    { key: "routing",     title: "Routing",     icon: "2", stages: ["inventory_check", "wip_check", "supply_chain_check"] },
    { key: "factory",     title: "Production",  icon: "3", stages: ["factory_bom", "factory_calloff", "factory_tier1_ack", "factory_schedule", "factory_production"] },
    { key: "subassembly", title: "Subassembly", icon: "4", stages: ["subassembly_trim", "subassembly_chassis", "subassembly_final", "subassembly_testing"] },
    { key: "dispatch",    title: "Dispatch",    icon: "5", stages: ["dispatch_allocate", "dispatch_logistics", "dispatch_transit"] },
  ];

  const lanes = Object.fromEntries(PIPELINE_LANES.map(l => [l.key, []]));
  lanes.done = []; lanes.blocked = [];

  const now = Date.now();
  const RECENT_TERMINAL_MS = 5 * 60_000;

  for (const v of vehicles) {
    if (v.stage === "dealer_received") {
      const t = v.updated_at ? new Date(v.updated_at).getTime() : 0;
      if (now - t < RECENT_TERMINAL_MS) lanes.done.push(v);
      continue;
    }
    if (v.stage === "blocked_supply_shortage") {
      const t = v.updated_at ? new Date(v.updated_at).getTime() : 0;
      if (now - t < RECENT_TERMINAL_MS) lanes.blocked.push(v);
      continue;
    }
    for (const l of PIPELINE_LANES) {
      if (l.stages.includes(v.stage)) { lanes[l.key].push(v); break; }
    }
  }

  const inFlight = PIPELINE_LANES.reduce((s, l) => s + lanes[l.key].length, 0);
  setText("pipeline-flow-count",
    `${inFlight} in flight · ${lanes.done.length} delivered · ${lanes.blocked.length} blocked`);

  const root = document.getElementById("pipeline-lanes");
  if (!root) return;
  const html = [
    ...PIPELINE_LANES.map(l => renderGlobalLane(l, lanes[l.key])),
    renderTerminalLane("Delivered", "✓", lanes.done, "done-lane"),
    renderTerminalLane("Blocked",   "!", lanes.blocked, "blocked-lane"),
  ].join("");
  root.innerHTML = html;

  // Update sidebar counts
  setText("nav-count-routing",    counts(vehicles, "inventory_check","wip_check","supply_chain_check") || "");
  setText("nav-count-production", counts(vehicles, ...PAGE_SUBSTAGES.production.map(s=>s.stage)) || "");
  setText("nav-count-subassembly",counts(vehicles, ...PAGE_SUBSTAGES.subassembly.map(s=>s.stage)) || "");
  setText("nav-count-dispatch",   counts(vehicles, ...PAGE_SUBSTAGES.dispatch.map(s=>s.stage).filter(s => s !== "dealer_received")) || "");
}

function counts(vehicles, ...stages) {
  return vehicles.filter(v => stages.includes(v.stage)).length || "";
}

function renderGlobalLane(lane, vehicles) {
  const activeSubstages = new Set(vehicles.map(v => v.stage));
  const cls = vehicles.length > 0 ? "has-active" : "";
  return `
    <div class="pipeline-lane ${cls}">
      <div class="lane-head">
        <div class="lane-icon">${lane.icon}</div>
        <div class="lane-name">${lane.title}</div>
        <div class="lane-count">${vehicles.length}</div>
      </div>
      <div class="lane-substages">
        ${lane.stages.map(s => `
          <span class="lane-substage-dot ${activeSubstages.has(s) ? "active" : ""}">${SUB_STAGE_LABELS[s] || s}</span>
        `).join("")}
      </div>
      <div class="lane-vehicles">
        ${vehicles.length === 0 ? `<div class="lane-empty">no vehicles</div>` : vehicles.map(renderVinCard).join("")}
      </div>
    </div>
  `;
}

function renderTerminalLane(title, icon, vehicles, extraCls) {
  const cls = (vehicles.length > 0 ? "has-active " : "") + extraCls;
  return `
    <div class="pipeline-lane ${cls}">
      <div class="lane-head">
        <div class="lane-icon">${icon}</div>
        <div class="lane-name">${title}</div>
        <div class="lane-count">${vehicles.length}</div>
      </div>
      <div class="lane-vehicles">
        ${vehicles.length === 0 ? `<div class="lane-empty">—</div>` : vehicles.map(renderVinCard).join("")}
      </div>
    </div>
  `;
}

function renderVinCard(v) {
  return `
    <div class="vin-card ${v.path || ""}">
      <div class="vin-card-model">${escapeHtml(v.model_display || v.model_code)}</div>
      <div class="vin-card-meta">${escapeHtml(v.color)} · ${escapeHtml(v.dealer_id)}</div>
      <div class="vin-card-id">${escapeHtml(v.vin)}</div>
      <span class="vin-card-stage">${SUB_STAGE_LABELS[v.stage] || v.stage}</span>
    </div>
  `;
}

// ───── Per-page phase-lanes + per-page vehicle list ─────────────────────────
function renderPhaseLanes(pageKey, vehicles) {
  const stages = PAGE_SUBSTAGES[pageKey];
  if (!stages) return;
  const root = document.getElementById(`phase-lanes-${pageKey}`);
  if (!root) return;
  root.classList.remove("cols-3", "cols-4", "cols-5");
  root.classList.add(`cols-${stages.length}`);

  const inStage = new Map(stages.map(s => [s.stage, []]));
  for (const v of vehicles) {
    if (inStage.has(v.stage)) inStage.get(v.stage).push(v);
  }

  root.innerHTML = stages.map(s => {
    const list = inStage.get(s.stage) || [];
    const active = list.length > 0;
    return `
      <div class="pipeline-lane ${active ? "has-active" : ""}">
        <div class="lane-head">
          <div class="lane-icon">${stages.indexOf(s) + 1}</div>
          <div class="lane-name">${escapeHtml(s.label)}</div>
          <div class="lane-count">${list.length}</div>
        </div>
        <div class="lane-substages">
          <span class="lane-substage-dot ${active ? "active" : ""}">${SUB_STAGE_LABELS[s.stage] || s.stage}</span>
        </div>
        <div class="muted small" style="margin-bottom:8px">${escapeHtml(s.blurb)}</div>
        <div class="lane-vehicles">
          ${list.length === 0 ? `<div class="lane-empty">—</div>` : list.map(renderVinCard).join("")}
        </div>
      </div>
    `;
  }).join("");
}

function renderPagePhaseVehicles(pageKey, vehicles) {
  const root = document.getElementById(`phase-vehicles-${pageKey}`);
  if (!root) return;
  const stages = (PAGE_SUBSTAGES[pageKey] || []).map(s => s.stage);
  const list = vehicles.filter(v => stages.includes(v.stage));
  if (list.length === 0) {
    root.innerHTML = `<div class="lane-empty">No vehicles currently in this phase</div>`;
    return;
  }
  root.innerHTML = list.map(renderVinCard).join("");
}

// ───── Agent thoughts (per-page filtered) ───────────────────────────────────
function renderThoughtsForAgent(pageKey, rows, modeIsLLM) {
  const agentName = pageKey === "production" ? "factory"
                  : pageKey === "subassembly" ? "subassembly"
                  : pageKey === "dispatch" ? "dispatch" : null;
  if (!agentName) return;
  const root = document.getElementById(`thoughts-${pageKey}`);
  if (!root) return;
  const filtered = (rows || []).filter(t => t.agent === agentName);

  const subtitle = document.getElementById(`thoughts-mode-${pageKey}`);
  if (subtitle) subtitle.textContent = modeIsLLM ? "live LLM reasoning" : "scripted tool calls (simulation)";

  if (filtered.length === 0) {
    root.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">∴</div>
        <div class="empty-title">No ${agentName} activity yet</div>
        <div class="empty-sub">Submit a demand to see ${modeIsLLM ? "Claude's reasoning" : "scripted tool calls"}</div>
      </div>`;
    return;
  }
  root.innerHTML = filtered.slice(0, 50).map(t => {
    const time = new Date(t.timestamp).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    const body = t.kind === "tool_use"
      ? `<span class="thought-tool">${escapeHtml(t.content)}</span>`
      : `<span class="thought-text">${escapeHtml(t.content)}</span>`;
    return `
      <div class="thought kind-${t.kind}">
        <div class="thought-head">
          <span class="thought-agent ${t.agent}">${t.agent}</span>
          ${t.tool_name ? `<span class="thought-tool">${escapeHtml(t.tool_name)}</span>` : ""}
          <span class="thought-vin">${escapeHtml(t.vin)}</span>
          <span class="muted tiny" style="margin-left:auto">${time}</span>
        </div>
        ${body}
      </div>
    `;
  }).join("");
}

// ───── Dealer messages (per-page filtered) ──────────────────────────────────
function renderMessagesForPage(pageKey, messages, dealerFilter = "") {
  const root = document.getElementById(`messages-${pageKey}`);
  if (!root) return;

  const STAGE_FILTERS = {
    production: ["factory_bom","factory_calloff","factory_tier1_ack","factory_schedule","factory_production"],
    subassembly: ["subassembly_trim","subassembly_chassis","subassembly_final","subassembly_testing"],
    dispatch: ["inventory_check","wip_check","dispatch_allocate","dispatch_logistics","dispatch_transit","dealer_received","blocked_supply_shortage"],
  };
  const allowed = STAGE_FILTERS[pageKey];
  let list = (messages || []).filter(m => !allowed || allowed.includes(m.stage));
  if (dealerFilter) list = list.filter(m => m.dealer_id === dealerFilter);

  if (list.length === 0) {
    root.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">·</div>
        <div class="empty-title">No messages yet</div>
        <div class="empty-sub">Submit a demand to start.</div>
      </div>`;
    return;
  }
  root.innerHTML = list.slice(0, 80).map(m => {
    const group = stageGroupOf(m.stage);
    const icon = STAGE_ICONS[group] || "·";
    const time = new Date(m.timestamp).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    return `
      <div class="activity-item">
        <div class="activity-icon ${group}">${icon}</div>
        <div class="activity-body">
          <div class="activity-meta">
            <span class="dealer">${escapeHtml(m.dealer_id)}</span>
            <span class="stage-chip ${group}">${m.stage}</span>
            ${m.vin ? `<span class="vin">${escapeHtml(m.vin)}</span>` : ""}
          </div>
          <div class="activity-text">${escapeHtml(m.message)}</div>
        </div>
        <div class="activity-time">${time}</div>
      </div>
    `;
  }).join("");
}

// ───── Inventory / WIP / Components / Supply / Alerts / Suppliers ───────────
function renderInventory(data) {
  const s = data.summary || {};
  const summaryEl = document.getElementById("inventory-summary");
  if (summaryEl) {
    summaryEl.innerHTML = `
      <span><strong>${s.total_available || 0}</strong> available</span>
      <span>0–7d: <strong>${s.age_buckets_days?.["0-7"] || 0}</strong></span>
      <span>7–14d: <strong>${s.age_buckets_days?.["7-14"] || 0}</strong></span>
      <span>14–30d: <strong>${s.age_buckets_days?.["14-30"] || 0}</strong></span>
      <span>30+d: <strong>${s.age_buckets_days?.["30+"] || 0}</strong></span>
    `;
  }
  const body = document.getElementById("inventory-body");
  if (!body) return;
  if (!data.vehicles?.length) {
    body.innerHTML = `<tr><td colspan="7" class="muted">No finished vehicles.</td></tr>`;
    return;
  }
  body.innerHTML = data.vehicles.map(v => `
    <tr>
      <td class="mono">${v.vin}</td>
      <td>${v.model_code}</td>
      <td>${v.color}</td>
      <td>${v.stockyard}</td>
      <td class="num">${v.age_days}</td>
      <td>${v.available
        ? `<span class="pill pill-fast"><span class="pill-dot"></span>available</span>`
        : `<span class="pill pill-neutral">reserved</span>`}</td>
      <td class="mono">${v.order_id || "—"}</td>
    </tr>
  `).join("");
}

function renderWip(data) {
  const body = document.getElementById("wip-body");
  if (!body) return;
  if (!data.vehicles?.length) {
    body.innerHTML = `<tr><td colspan="6" class="muted">No WIP vehicles.</td></tr>`;
    return;
  }
  body.innerHTML = data.vehicles.map(v => {
    const group = stageGroupOf(v.current_stage);
    return `
      <tr>
        <td class="mono">${v.vin}</td>
        <td>${v.model_code}</td>
        <td>${v.color}</td>
        <td><span class="stage-chip ${group}" style="padding:1px 8px;border-radius:999px;font-size:11px">${v.current_stage}</span></td>
        <td class="mono">${v.attached_order_id || `<span class="muted">unattached</span>`}</td>
        <td>${v.eta ? new Date(v.eta).toLocaleDateString() : "—"}</td>
      </tr>
    `;
  }).join("");
}

function renderSupply(data) {
  const body = document.getElementById("supply-body");
  if (!body) return;
  if (!data.depth?.length) {
    body.innerHTML = `<tr><td colspan="9" class="muted">No supply chain data.</td></tr>`;
    return;
  }
  body.innerHTML = data.depth.map(d => `
    <tr>
      <td class="mono">${d.part_no}</td>
      <td class="num">${d.tier1_ready_qty}</td>
      <td class="num">${d.tier1_lead_days}</td>
      <td class="num">${d.tier2_in_pipeline_qty}</td>
      <td class="num">${d.tier2_lead_days}</td>
      <td class="num">${d.tier3_raw_material_qty}</td>
      <td class="num">${d.tier3_lead_days}</td>
      <td class="center">${d.can_fulfill ? `<span class="pill pill-ok">yes</span>` : `<span class="pill pill-err">no</span>`}</td>
      <td class="muted small">${escapeHtml(d.bottleneck_note || "")}</td>
    </tr>
  `).join("");
}

function renderComponents(data) {
  const body = document.getElementById("components-body");
  if (!body) return;
  if (!data.components?.length) {
    body.innerHTML = `<tr><td colspan="7" class="muted">No component stock.</td></tr>`;
    return;
  }
  body.innerHTML = data.components.map(c => `
    <tr>
      <td class="mono">${c.part_no}</td>
      <td>${c.supplier_id}</td>
      <td class="num">${c.qty_on_hand}</td>
      <td class="num">${c.qty_in_transit}</td>
      <td class="num">${c.qty_reserved}</td>
      <td class="num"><strong>${c.qty_available}</strong></td>
      <td class="muted small">${c.last_grn_date ? new Date(c.last_grn_date).toLocaleDateString() : "—"}</td>
    </tr>
  `).join("");
}

function renderAlerts(data) {
  const body = document.getElementById("alerts-body");
  if (!body) return;
  if (!data.alerts?.length) {
    body.innerHTML = `<li class="empty">No active alerts. ✓</li>`;
    setText("nav-count-alerts", "");
    return;
  }
  setText("nav-count-alerts", data.alerts.length);
  body.innerHTML = data.alerts.map(a => `
    <li class="sev-${a.severity}">
      <span class="sev-tag">${a.severity}</span>
      <span class="mono small">${a.type}</span>
      <span>${escapeHtml(a.message)}</span>
      ${a.vin ? `<span class="muted mono small" style="margin-left:auto">${a.vin}</span>` : ""}
    </li>
  `).join("");
}

function renderSuppliers(data) {
  const summaryEl = document.getElementById("suppliers-summary");
  const grid = document.getElementById("suppliers-grid");
  if (!grid || !summaryEl) return;
  const t = data.totals || {};
  summaryEl.innerHTML = `
    <span><strong>${data.suppliers.length}</strong> Tier 1 suppliers</span>
    <span>Total call-offs: <strong>${t.total || 0}</strong></span>
    <span>Open: <strong>${t.open || 0}</strong></span>
    <span>Confirmed: <strong>${t.confirmed || 0}</strong></span>
    <span>Partial: <strong>${t.partial || 0}</strong></span>
    <span>Cannot fulfil: <strong style="color:var(--err)">${t.cannot_fulfill || 0}</strong></span>
  `;
  grid.innerHTML = data.suppliers.map(s => `
    <div class="supplier-card">
      <div class="supplier-card-head">
        <div>
          <div class="supplier-name">${escapeHtml(s.name)}</div>
          <div class="supplier-id">${s.supplier_id} · ${escapeHtml(s.blanket_po)}</div>
          <div class="supplier-category">${escapeHtml(s.part_category)} · SLA ${s.sla_hours}h</div>
        </div>
        <div class="supplier-health-dot ${s.health === 'ok' ? '' : s.health}"></div>
      </div>
      <div class="supplier-stats">
        <div class="supplier-stat"><div class="supplier-stat-label">Open</div><div class="supplier-stat-value">${s.stats.open}</div></div>
        <div class="supplier-stat"><div class="supplier-stat-label">Confirmed</div><div class="supplier-stat-value ok">${s.stats.confirmed}</div></div>
        <div class="supplier-stat"><div class="supplier-stat-label">Partial / fail</div>
          <div class="supplier-stat-value ${s.stats.partial + s.stats.cannot_fulfill > 0 ? 'warn' : ''}">${s.stats.partial + s.stats.cannot_fulfill}</div></div>
        <div class="supplier-stat"><div class="supplier-stat-label">OTP</div>
          <div class="supplier-stat-value ${s.stats.otp_pct == null ? '' : (s.stats.otp_pct >= 90 ? 'ok' : s.stats.otp_pct >= 70 ? 'warn' : 'err')}">${s.stats.otp_pct == null ? '—' : s.stats.otp_pct + '%'}</div></div>
      </div>
      <div class="supplier-recent">
        <div class="supplier-recent-title">Recent call-offs</div>
        ${s.recent.length === 0 ? `<div class="muted small">No call-offs yet</div>` : s.recent.map(c => `
          <div class="supplier-recent-row">
            <span class="calloff-id">${c.calloff_id}</span>
            <span class="calloff-status ${c.status}">${c.status.replace('_',' ')}</span>
            <span class="calloff-vin">${c.vin}</span>
          </div>
        `).join("")}
      </div>
    </div>
  `).join("");
}

// ───── Dealer marketplace page ──────────────────────────────────────────────
const DEALER_FLOW_STATES = [
  { key: "arrive",             name: "Arrive",      agent: "Customer" },
  { key: "check_stock",        name: "Stock check", agent: "VSA / DMOA" },
  { key: "dispatcher_request", name: "Dispatcher",  agent: "Dispatcher" },
  { key: "quote_dealers",      name: "Quote",       agent: "DMOA + FIA" },
  { key: "compare_offers",     name: "Compare",     agent: "SUA" },
  { key: "present_deal",       name: "Present",     agent: "DMOA" },
  { key: "done",               name: "Sold",        agent: "—" },
];

function renderDealerMarketPage(status) {
  // 7-state reference cards
  const stateRoot = document.getElementById("dm-states");
  if (stateRoot) {
    const activeStates = new Set((status?.sim?.active_customers || []).map(c => c.state));
    stateRoot.innerHTML = DEALER_FLOW_STATES.map((s, idx) => `
      <div class="dm-state-card ${activeStates.has(s.key) ? "is-active" : ""}">
        <div class="dm-state-no">${String(idx + 1).padStart(2, "0")}</div>
        <div class="dm-state-name">${s.name}</div>
        <div class="dm-state-agent">${s.agent}</div>
      </div>
    `).join("");
  }
  // Summary
  const summary = document.getElementById("dm-summary");
  if (summary) {
    if (!status || !status.online) {
      summary.innerHTML = `<span class="muted">Marketplace offline · expecting <code>${status?.url || "http://localhost:8090"}</code></span>`;
    } else {
      const s = status.sim?.stats || {};
      summary.innerHTML = `
        <span>Status: <strong style="color:var(--ok)">online</strong></span>
        <span>Total customers: <strong>${s.customers_total ?? 0}</strong></span>
        <span>Won: <strong>${s.customers_won ?? 0}</strong></span>
        <span>Lost: <strong>${s.customers_lost ?? 0}</strong></span>
        <span>Quotes logged: <strong>${s.quotes_logged ?? 0}</strong></span>
      `;
    }
  }
  // Active customer journeys
  const list = document.getElementById("dm-active-list");
  if (!list) return;
  const active = status?.sim?.active_customers || [];
  setText("nav-count-dealer", active.length || "");
  if (active.length === 0) {
    list.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">·</div>
        <div class="empty-title">No active customers</div>
        <div class="empty-sub">${status?.online
          ? "Click <em>Spawn customer</em> or finish a Factory build to trigger one."
          : "Dealer marketplace offline. Start it on port 8090 to bring it up."}</div>
      </div>`;
    return;
  }
  list.innerHTML = active.map(c => renderJourneyCard(c)).join("");
}

function renderJourneyCard(c) {
  const currentIdx = DEALER_FLOW_STATES.findIndex(s => s.key === c.state);
  const trackHtml = DEALER_FLOW_STATES.map((s, i) => {
    let cls = "";
    if (i < currentIdx) cls = "done";
    else if (i === currentIdx) cls = "current";
    return `<span class="dm-track-step ${cls}">${s.key}</span>` +
           (i < DEALER_FLOW_STATES.length - 1 ? `<span class="dm-track-arrow">→</span>` : "");
  }).join("");
  return `
    <div class="dm-journey">
      <div class="dm-journey-head">
        <span class="dm-journey-name">${escapeHtml(c.name || "Customer")}</span>
        <span class="dm-journey-vehicle">${escapeHtml(c.vehicle || "")} · ${escapeHtml(c.region || "")}</span>
        <span class="dm-journey-id">${escapeHtml(c.id || "")}</span>
      </div>
      <div class="dm-journey-track">${trackHtml}</div>
    </div>
  `;
}

// ───── Forecast ─────────────────────────────────────────────────────────────
async function refreshForecast() {
  try {
    const [latest, recs] = await Promise.all([
      api("/api/forecast/latest"),
      api("/api/forecast/recommendations"),
    ]);
    const fbody = document.getElementById("forecast-body");
    if (fbody) {
      fbody.innerHTML = latest.forecast.length === 0
        ? `<tr><td colspan="6" class="muted">No forecast yet — click <strong>Run forecast cycle</strong>.</td></tr>`
        : latest.forecast.slice(0, 60).map(f => `
            <tr>
              <td class="mono">${f.model_code}</td><td>${f.color}</td>
              <td>${f.region}</td><td>${f.period}</td>
              <td class="num"><strong>${f.forecasted_qty}</strong></td>
              <td class="num">${(f.confidence * 100).toFixed(0)}%</td>
            </tr>
          `).join("");
    }
    const rbody = document.getElementById("recs-body");
    if (rbody) {
      rbody.innerHTML = recs.recommendations.length === 0
        ? `<tr><td colspan="6" class="muted">No recommendations.</td></tr>`
        : recs.recommendations.map(r => {
            const pillCls = r.priority === "high" ? "pill-err" : r.priority === "medium" ? "pill-warn" : "pill-neutral";
            return `<tr><td class="mono">${r.model_code}</td><td>${r.color}</td>
              <td class="num"><strong>${r.recommended_qty}</strong></td>
              <td><span class="pill ${pillCls}">${r.priority}</span></td>
              <td>${escapeHtml(r.reason)}</td><td>${r.for_period}</td></tr>`;
          }).join("");
    }
  } catch (e) { console.warn("forecast refresh failed:", e); }
}

// ───── Submit + burst ───────────────────────────────────────────────────────
const _activeVins = new Set();
let _refreshTimer = null;
let _lastResult = null;

function currentInterval() { return _activeVins.size > 0 ? REFRESH_MS_ACTIVE : REFRESH_MS_IDLE; }
function restartTimer() {
  if (_refreshTimer) clearInterval(_refreshTimer);
  _refreshTimer = setInterval(refreshAll, currentInterval());
}

function showResult(result, status) {
  const box = document.getElementById("last-result");
  if (!box) return;
  box.className = "result path-" + (result.path || "build");
  const pathLabel = `<span class="pill pill-${result.path}"><span class="pill-dot"></span>${result.path.toUpperCase()}</span>`;
  let title;
  if (result.path === "blocked") title = "Order parked";
  else if (status === "complete") title = "Pipeline complete";
  else title = `<span class="running-dot"></span>Pipeline running — follow the lanes via the sidebar`;

  let html = `
    <div class="result-head">${pathLabel}<strong>${title}</strong></div>
    <div class="result-vinline">VIN ${result.vin || "—"} · order ${result.order_id}</div>
  `;
  if (result.bottleneck) html += `<div class="result-bottleneck">${escapeHtml(result.bottleneck)}</div>`;
  if (result.logs?.length) {
    html += `<ul>${result.logs.slice(0, 4).map(l => `<li>${escapeHtml(l)}</li>`).join("")}</ul>`;
  }
  box.innerHTML = html;
  box.classList.remove("hidden");
}

async function pollForCompletion(vin) {
  const t0 = Date.now();
  while (_activeVins.has(vin) && (Date.now() - t0) < 180_000) {
    try {
      const s = await api(`/api/pipeline/status/${vin}`);
      if (s.is_terminal || s.vehicle?.stage === "dealer_received") {
        _activeVins.delete(vin);
        if (_lastResult && _lastResult.vin === vin) {
          _lastResult.agent2_complete = true;
          showResult(_lastResult, "complete");
        }
        restartTimer();
        refreshAll();
        return;
      }
    } catch { /* ignore */ }
    await new Promise(r => setTimeout(r, 1200));
  }
  _activeVins.delete(vin);
  restartTimer();
}

function applyPreset(name) {
  const p = PRESETS[name]; if (!p) return;
  document.getElementById("f-model").value = p.model;
  document.getElementById("f-color").value = p.color;
  document.getElementById("f-dealer").value = p.dealer;
  document.getElementById("f-customer").value = p.customer;
}

async function submitDemand(e) {
  e.preventDefault();
  const btn = document.getElementById("submit-btn");
  const status = document.getElementById("submit-status");
  btn.disabled = true;
  status.textContent = "submitting…";

  const payload = {
    model_code: document.getElementById("f-model").value,
    color: document.getElementById("f-color").value,
    dealer_id: document.getElementById("f-dealer").value,
    customer_name: document.getElementById("f-customer").value || null,
  };

  try {
    const result = await api("/api/dealer/demand/run", {
      method: "POST", body: JSON.stringify(payload),
    });
    const isTerminal = result.path === "blocked" || result.agent2_complete;
    showResult(result, isTerminal ? "complete" : "running");
    status.textContent = isTerminal
      ? `${result.path} path · ${result.path === "blocked" ? "parked" : "complete"}`
      : `${result.path} path · running… follow it via the sidebar`;
    if (!isTerminal && result.vin) {
      _activeVins.add(result.vin);
      _lastResult = result;
      setFollowVin(result.vin);              // ← turn on auto-follow (kicks off fast poll)

      // Immediate hop: jump to the initial page for this path right away
      // (the fast-poll will catch up from there as stages advance)
      const initialPage = (result.path === "fast")    ? "dispatch"
                        : (result.path === "wip")     ? "subassembly"
                        : (result.path === "blocked") ? "home"
                        : "production";
      if (currentRoute() !== initialPage) location.hash = "#/" + initialPage;

      restartTimer();
      pollForCompletion(result.vin);
    }
    await refreshAll();
  } catch (err) {
    status.textContent = "error";
    const box = document.getElementById("last-result");
    box.className = "result path-blocked";
    box.classList.remove("hidden");
    box.innerHTML = `<div class="result-head"><strong>Request failed</strong></div><div>${escapeHtml(err.message)}</div>`;
  } finally {
    btn.disabled = false;
  }
}

async function burstSubmit(n) {
  const btn = document.getElementById("burst-btn");
  const btn10 = document.getElementById("burst10-btn");
  btn.disabled = btn10.disabled = true;
  const status = document.getElementById("submit-status");
  status.textContent = `submitting ${n} demands…`;
  try {
    const r = await api("/api/dealer/demand/burst", { method: "POST", body: JSON.stringify({ count: n }) });
    status.textContent = `${r.started.length} pipelines started — watch the lanes via the sidebar`;
    for (const s of r.started) {
      if (s.vin && s.path !== "blocked") {
        _activeVins.add(s.vin);
        pollForCompletion(s.vin);
      }
    }
    restartTimer();
    await refreshAll();
  } catch (err) {
    status.textContent = "burst error: " + err.message;
  } finally {
    btn.disabled = btn10.disabled = false;
  }
}

// ───── Mode + speed ─────────────────────────────────────────────────────────
async function loadConfig() {
  try {
    const cfg = await api("/api/config");
    document.querySelectorAll(".mode-opt").forEach(b => {
      b.classList.toggle("active", b.dataset.mode === cfg.mode);
    });
    const slider = document.getElementById("speed-slider");
    slider.value = cfg.stage_delay_ms;
    document.getElementById("speed-readout").textContent = cfg.stage_delay_ms + "ms";
    updateSpeedSliderEnabled(cfg.mode);
  } catch (e) { console.warn("loadConfig failed", e); }
}
function updateSpeedSliderEnabled(mode) {
  const sc = document.getElementById("sim-controls");
  const slider = document.getElementById("speed-slider");
  slider.disabled = (mode === "llm");
  sc.style.opacity = (mode === "llm") ? "0.45" : "1";
}
function setupModeToggle() {
  document.querySelectorAll(".mode-opt").forEach(b => {
    b.addEventListener("click", async () => {
      const mode = b.dataset.mode;
      try {
        await api("/api/config/mode", { method: "POST", body: JSON.stringify({ mode }) });
        document.querySelectorAll(".mode-opt").forEach(x => x.classList.toggle("active", x === b));
        updateSpeedSliderEnabled(mode);
      } catch (err) { alert("Failed to switch mode: " + err.message); }
    });
  });
}
function setupSpeedSlider() {
  const slider = document.getElementById("speed-slider");
  const out = document.getElementById("speed-readout");
  let postTimer = null;
  slider.addEventListener("input", () => {
    out.textContent = slider.value + "ms";
    clearTimeout(postTimer);
    postTimer = setTimeout(async () => {
      try { await api("/api/config/speed", { method: "POST", body: JSON.stringify({ stage_delay_ms: Number(slider.value) }) }); }
      catch (err) { console.warn("speed update failed", err); }
    }, 250);
  });
}

// ───── Master refresh ───────────────────────────────────────────────────────
async function fetchAllMessages() {
  const dealers = ["BLR-042", "HYD-018", "MUM-091", "DEL-055", "CHN-033", "PUN-027"];
  const all = [];
  for (const d of dealers) {
    try {
      const r = await api(`/api/dealer/messages/${d}`);
      all.push(...r.messages);
    } catch {}
  }
  all.sort((a, b) => new Date(b.timestamp) - new Date(a.timestamp));
  return all;
}

async function refreshAll() {
  try {
    const [dash, inv, wip, supply, comps, alerts, msgs, live, suppliers, thoughts, cfg, t1status, dmstatus] = await Promise.all([
      api("/api/dashboard"),
      api("/api/inventory/finished"),
      api("/api/inventory/wip"),
      api("/api/inventory/supply-chain"),
      api("/api/inventory/components"),
      api("/api/dashboard/alerts"),
      fetchAllMessages(),
      api("/api/pipeline/live"),
      api("/api/suppliers/dashboard"),
      api("/api/pipeline/thoughts?limit=80"),
      api("/api/config"),
      api("/api/t1/status").catch(() => ({ online: false })),
      api("/api/dealer-market/status").catch(() => ({ online: false })),
    ]);

    setConn(true);
    renderTopbarStats(dash.kpis);
    renderT1Status(t1status);
    renderDealerMarketStatus(dmstatus);

    // Always-on renderers (used by their pages)
    renderKpis(dash.kpis);
    renderPathMix(dash.kpis);
    renderPipelineFlow(live.vehicles || []);
    renderInventory(inv);
    renderWip(wip);
    renderSupply(supply);
    renderComponents(comps);
    renderAlerts(alerts);
    renderSuppliers(suppliers);
    renderDealerMarketPage(dmstatus);

    // Per-page renderers (the relevant page might not be visible but DOM still updates)
    for (const key of ["routing", "production", "subassembly", "dispatch"]) {
      renderPhaseLanes(key, live.vehicles || []);
      renderPagePhaseVehicles(key, live.vehicles || []);
    }
    const dealerFilter = document.getElementById("msg-dealer-filter")?.value || "";
    renderMessagesForPage("production", msgs);
    renderMessagesForPage("subassembly", msgs);
    renderMessagesForPage("dispatch", msgs, dealerFilter);
    renderThoughtsForAgent("production", thoughts.thoughts, cfg.mode === "llm");
    renderThoughtsForAgent("subassembly", thoughts.thoughts, cfg.mode === "llm");
    renderThoughtsForAgent("dispatch", thoughts.thoughts, cfg.mode === "llm");

    // Auto-follow logic
    maybeAutoNavigate(live.vehicles || []);
  } catch (e) {
    console.warn("refresh failed:", e);
    setConn(false);
  }
}

// ───── Boot ─────────────────────────────────────────────────────────────────
function boot() {
  // Router
  window.addEventListener("hashchange", renderRoute);
  document.querySelectorAll(".nav-item").forEach(a => {
    a.addEventListener("click", () => {
      _followVin = null;                       // manual nav breaks follow
      document.getElementById("follow-banner")?.classList.add("hidden");
    });
  });
  document.getElementById("follow-stop")?.addEventListener("click", () => setFollowVin(null));

  // Submit + presets
  document.getElementById("demand-form")?.addEventListener("submit", submitDemand);
  document.querySelectorAll(".preset").forEach(b => b.addEventListener("click", () => applyPreset(b.dataset.preset)));
  document.getElementById("burst-btn")?.addEventListener("click", () => burstSubmit(5));
  document.getElementById("burst10-btn")?.addEventListener("click", () => burstSubmit(10));

  // Forecast button
  document.getElementById("run-forecast")?.addEventListener("click", async () => {
    const s = document.getElementById("forecast-status");
    s.textContent = "running…";
    try {
      const r = await api("/api/forecast/run", { method: "POST", body: JSON.stringify({ horizon_days: 90 }) });
      s.textContent = `${r.forecast_rows} forecast rows · ${r.recommendation_rows} recommendations`;
      await refreshForecast(); await refreshAll();
    } catch (err) { s.textContent = "error: " + err.message; }
  });

  // Dealer spawn
  document.getElementById("dm-spawn-btn")?.addEventListener("click", async () => {
    const status = document.getElementById("dm-spawn-status");
    const btn = document.getElementById("dm-spawn-btn");
    btn.disabled = true; status.textContent = "spawning…";
    try {
      const r = await api("/api/dealer-market/spawn", { method: "POST", body: "{}" });
      status.textContent = `spawned ${r.customer_id || ""} (${r.profile?.vehicle_model || ""})`;
      await refreshAll();
    } catch (err) {
      status.textContent = "error: " + (err.message.includes("503") ? "marketplace offline" : err.message);
    } finally { btn.disabled = false; }
  });

  // Message filter
  document.getElementById("msg-dealer-filter")?.addEventListener("change", refreshAll);

  // Mode + speed
  setupModeToggle();
  setupSpeedSlider();
  loadConfig();

  // Initial route + refresh
  if (!location.hash) location.hash = "#/home";
  renderRoute();
  restartTimer();
}

document.addEventListener("DOMContentLoaded", boot);
