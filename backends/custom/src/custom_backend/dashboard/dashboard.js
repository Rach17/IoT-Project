// The Custom Backend's dashboard: live Readings per Station over WebSocket, with their history,
// and the Alarms the Backend raised. It only shows what the Backend says: Severities come from
// its Alarms, never from rules computed here.
"use strict";

const PARAMETERS = [
  { key: "temperature", label: "Temperature", unit: "°C", digits: 1, minSpan: 1 },
  { key: "ph", label: "pH", unit: "", digits: 2, minSpan: 0.2 },
  { key: "turbidity", label: "Turbidity", unit: "NTU", digits: 1, minSpan: 2 },
];
const ALARM_POLL_MS = 1000;
const THRESHOLD_POLL_MS = 10_000;
const RENDER_MS = 250;
const STALE_MS = 10_000;
const MAX_HISTORY = 100_000; // the read API's limit
const CLEARED_FETCHED = 200;
const CLEARED_SHOWN = 20;
const SEVERITY_RANK = { compliant: 0, warning: 1, critical: 2 };

const state = {
  thresholds: null,
  latest: new Map(), // station_id -> its latest Telemetry Message
  selected: null,
  history: [], // the selected Station's Telemetry Messages in the span, in time order
  pending: null, // while its history loads, what the WebSocket brought for it
  loadGeneration: 0,
  spanMs: 5 * 60_000,
  active: [],
  cleared: [],
  dirty: true,
};

const $ = (id) => document.getElementById(id);

async function getJson(path) {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  return response.json();
}

// --- Telemetry -------------------------------------------------------------------------------

function key(message) {
  return `${message.ts}:${message.seq}`;
}

function byTime(a, b) {
  return a.ts - b.ts || a.seq - b.seq;
}

function receive(message) {
  const previous = state.latest.get(message.station_id);
  if (!previous || byTime(previous, message) <= 0) state.latest.set(message.station_id, message);
  if (state.selected === null) select(message.station_id);
  if (message.station_id !== state.selected) return;
  if (state.pending) {
    state.pending.push(message);
    return;
  }
  const last = state.history[state.history.length - 1];
  state.history.push(message);
  if (last && byTime(last, message) > 0) state.history.sort(byTime);
  state.dirty = true;
}

function trimHistory() {
  const from = Date.now() - state.spanMs;
  let drop = 0;
  while (drop < state.history.length && state.history[drop].ts < from) drop++;
  if (drop) state.history.splice(0, drop);
}

async function loadHistory() {
  const station = state.selected;
  if (station === null) return;
  const generation = ++state.loadGeneration;
  state.pending = [];
  const since = Date.now() - state.spanMs;
  try {
    const fetched = await getJson(
      `/api/stations/${encodeURIComponent(station)}/telemetry?since=${since}&limit=${MAX_HISTORY}`,
    );
    if (generation !== state.loadGeneration) return;
    const seen = new Set();
    state.history = [...fetched, ...state.pending].sort(byTime).filter((message) => {
      const k = key(message);
      if (seen.has(k)) return false;
      seen.add(k);
      return true;
    });
  } catch (error) {
    console.error(error);
    // Keep at least what arrived live meanwhile.
    if (generation === state.loadGeneration) state.history = state.pending.sort(byTime);
  } finally {
    if (generation === state.loadGeneration) state.pending = null;
    state.dirty = true;
  }
}

function select(station) {
  if (station === state.selected) return;
  state.selected = station;
  state.history = [];
  if (location.hash.slice(1) !== station) history.replaceState(null, "", `#${station}`);
  renderStations();
  loadHistory();
}

async function loadStations() {
  for (const message of await getJson("/api/stations")) receive(message);
}

function connect(delayMs = 1000) {
  const socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/telemetry`);
  setConnection("connecting");
  socket.onopen = () => {
    setConnection("live");
    delayMs = 1000;
    // Fill whatever was missed while the connection was down.
    loadStations().catch(console.error);
    loadHistory();
  };
  socket.onmessage = (event) => receive(JSON.parse(event.data));
  socket.onclose = () => {
    setConnection("down");
    setTimeout(() => connect(Math.min(delayMs * 2, 10_000)), delayMs);
  };
}

function setConnection(connectionState) {
  const element = $("connection");
  element.dataset.state = connectionState;
  element.textContent = connectionState;
}

// --- Alarms and thresholds -------------------------------------------------------------------

async function pollAlarms() {
  if (!document.hidden) {
    try {
      const [active, cleared] = await Promise.all([
        getJson("/api/alarms?active=true"),
        getJson(`/api/alarms?active=false&limit=${CLEARED_FETCHED}`),
      ]);
      state.active = active;
      // The API lists the most recently opened first; show the most recently cleared.
      state.cleared = cleared.sort((a, b) => b.cleared_at - a.cleared_at).slice(0, CLEARED_SHOWN);
      renderAlarms();
      renderStations();
      state.dirty = true;
    } catch (error) {
      console.error(error);
    }
  }
  setTimeout(pollAlarms, ALARM_POLL_MS);
}

async function pollThresholds() {
  try {
    state.thresholds = await getJson("/api/thresholds");
    state.dirty = true;
  } catch (error) {
    console.error(error);
  }
  setTimeout(pollThresholds, THRESHOLD_POLL_MS);
}

function activeAlarm(station, parameter, kind) {
  return state.active.find(
    (alarm) => alarm.station_id === station && alarm.parameter === parameter && alarm.kind === kind,
  );
}

function worstSeverity(station) {
  let worst = "compliant";
  for (const alarm of state.active) {
    if (alarm.station_id === station && SEVERITY_RANK[alarm.severity] > SEVERITY_RANK[worst]) {
      worst = alarm.severity;
    }
  }
  return worst;
}

// --- Rendering -------------------------------------------------------------------------------

function clock(ts) {
  return new Date(ts).toLocaleTimeString([], { hour12: false });
}

function age(ms) {
  if (ms < 60_000) return `${Math.max(0, Math.round(ms / 1000))} s`;
  if (ms < 3_600_000) return `${Math.round(ms / 60_000)} min`;
  return `${Math.round(ms / 3_600_000)} h`;
}

function element(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  Object.assign(node, props);
  node.append(...children);
  return node;
}

const stationItems = new Map(); // station_id -> its list item, kept so clicks and focus survive

function stationItem(station) {
  let item = stationItems.get(station);
  if (!item) {
    item = element(
      "li",
      {},
      element(
        "button",
        { type: "button", onclick: () => select(station) },
        element("span", { className: "station-name" }, element("span", { className: "dot" }), station),
        element("span", { className: "station-age" }),
      ),
    );
    stationItems.set(station, item);
  }
  return item;
}

function renderStations() {
  const stations = [...state.latest.keys()].sort();
  if (!stations.length) return;
  const now = Date.now();
  const items = stations.map((station) => {
    const item = stationItem(station);
    const since = now - state.latest.get(station).ts;
    item.querySelector(".dot").dataset.severity = worstSeverity(station);
    const ageElement = item.querySelector(".station-age");
    ageElement.textContent = age(since);
    ageElement.classList.toggle("stale", since > STALE_MS);
    item.firstElementChild.setAttribute("aria-current", String(station === state.selected));
    return item;
  });
  const list = $("stations");
  // Rebuilt only when a Station appears, so a click is never lost to a rebuild.
  if (items.some((item, i) => list.children[i] !== item) || list.children.length !== items.length) {
    list.replaceChildren(...items);
  }
}

function renderTiles() {
  const station = state.selected;
  $("station-title").textContent = station ?? "No Station selected";
  const latest = station && state.latest.get(station);
  const tiles = $("tiles");
  if (tiles.children.length !== PARAMETERS.length) {
    tiles.replaceChildren(
      ...PARAMETERS.map(() => $("tile-template").content.firstElementChild.cloneNode(true)),
    );
  }
  PARAMETERS.forEach((parameter, i) => {
    const tile = tiles.children[i];
    const threshold = station && activeAlarm(station, parameter.key, "threshold");
    const trend = station && activeAlarm(station, parameter.key, "trend");
    tile.dataset.severity = threshold ? threshold.severity : "compliant";
    tile.querySelector(".tile-label").textContent = parameter.label;
    const value = tile.querySelector(".tile-value");
    value.replaceChildren(latest ? latest[parameter.key].toFixed(parameter.digits) : "–");
    if (parameter.unit) value.append(element("small", {}, parameter.unit));
    const badges = [];
    if (threshold) badges.push(element("span", { className: `badge ${threshold.severity}` }, threshold.severity));
    if (trend) badges.push(element("span", { className: "badge warning" }, "Trend"));
    tile.querySelector(".tile-badges").replaceChildren(...badges);
  });
}

function alarmRow(alarm, lastColumn) {
  const parameter = PARAMETERS.find((p) => p.key === alarm.parameter);
  return element(
    "tr",
    {},
    element("td", {}, alarm.station_id),
    element("td", {}, parameter ? parameter.label : alarm.parameter),
    element("td", {}, alarm.kind === "trend" ? "Trend" : "Threshold"),
    element("td", {}, element("span", { className: `badge ${alarm.severity}` }, alarm.severity)),
    element("td", {}, clock(alarm.opened_at)),
    element("td", {}, clock(lastColumn(alarm))),
  );
}

function fillTable(body, alarms, lastColumn, emptyText) {
  if (!alarms.length) {
    body.replaceChildren(element("tr", { className: "empty" }, element("td", { colSpan: 6 }, emptyText)));
    return;
  }
  body.replaceChildren(...alarms.map((alarm) => alarmRow(alarm, lastColumn)));
}

function renderAlarms() {
  const active = [...state.active].sort(
    (a, b) => SEVERITY_RANK[b.severity] - SEVERITY_RANK[a.severity] || b.opened_at - a.opened_at,
  );
  fillTable($("active-alarms"), active, (alarm) => alarm.updated_at, "No active Alarm.");
  fillTable($("cleared-alarms"), state.cleared, (alarm) => alarm.cleared_at, "None yet.");
  const count = $("alarm-count");
  count.textContent = String(active.length);
  count.classList.toggle("nonzero", active.length > 0);
}

// --- Charts ----------------------------------------------------------------------------------

function niceStep(span, count) {
  const raw = span / count;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  for (const factor of [1, 2, 2.5, 5, 10]) {
    if (raw <= factor * magnitude) return factor * magnitude;
  }
  return 10 * magnitude;
}

const TIME_STEPS = [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800].map((s) => s * 1000);

function setupCharts() {
  $("charts").replaceChildren(
    ...PARAMETERS.map((parameter) =>
      element(
        "div",
        { className: "chart" },
        element("h3", {}, parameter.unit ? `${parameter.label} (${parameter.unit})` : parameter.label),
        element("canvas", { id: `chart-${parameter.key}` }),
      ),
    ),
  );
}

function bandsOf(parameter) {
  // Shaded value ranges, from the thresholds: [from, to, severity].
  const thresholds = state.thresholds && state.thresholds[parameter.key];
  if (!thresholds) return [];
  const { warning, critical } = thresholds;
  const has = (value) => value !== null && value !== undefined;
  const bands = [];
  if (has(critical.below)) bands.push([-Infinity, critical.below, "critical"]);
  if (has(warning.below)) bands.push([critical.below ?? -Infinity, warning.below, "warning"]);
  if (has(warning.above)) bands.push([warning.above, critical.above ?? Infinity, "warning"]);
  if (has(critical.above)) bands.push([critical.above, Infinity, "critical"]);
  return bands;
}

function drawChart(parameter, now) {
  const canvas = $(`chart-${parameter.key}`);
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, width, height);
  const css = getComputedStyle(document.documentElement);
  const color = (name) => css.getPropertyValue(name).trim();

  const plot = { left: 48, right: width - 10, top: 8, bottom: height - 22 };
  const from = now - state.spanMs;
  const points = state.history.filter((m) => m.ts >= from);
  ctx.font = "11px system-ui, sans-serif";
  ctx.fillStyle = color("--muted");

  if (!points.length) {
    ctx.textAlign = "center";
    ctx.fillText("No Readings in this span", width / 2, height / 2);
    return;
  }

  let min = Infinity;
  let max = -Infinity;
  for (const m of points) {
    min = Math.min(min, m[parameter.key]);
    max = Math.max(max, m[parameter.key]);
  }
  if (max - min < parameter.minSpan) {
    const middle = (max + min) / 2;
    min = middle - parameter.minSpan / 2;
    max = middle + parameter.minSpan / 2;
  }
  const pad = (max - min) * 0.1;
  min -= pad;
  max += pad;

  const x = (ts) => plot.left + ((ts - from) / state.spanMs) * (plot.right - plot.left);
  const y = (v) => plot.bottom - ((v - min) / (max - min)) * (plot.bottom - plot.top);
  const clampY = (v) => Math.min(plot.bottom, Math.max(plot.top, y(v)));

  // Severity bands and threshold lines inside the visible range.
  for (const [low, high, severity] of bandsOf(parameter)) {
    if (high <= min || low >= max) continue;
    ctx.fillStyle = color(`--${severity}-bg`);
    ctx.fillRect(plot.left, clampY(high), plot.right - plot.left, clampY(low) - clampY(high));
    ctx.strokeStyle = color(`--${severity}`);
    ctx.setLineDash([4, 3]);
    ctx.lineWidth = 1;
    for (const edge of [low, high]) {
      if (edge > min && edge < max) {
        ctx.beginPath();
        ctx.moveTo(plot.left, y(edge));
        ctx.lineTo(plot.right, y(edge));
        ctx.stroke();
      }
    }
    ctx.setLineDash([]);
  }

  // Axes.
  ctx.strokeStyle = color("--line");
  ctx.fillStyle = color("--muted");
  ctx.lineWidth = 1;
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  const valueStep = niceStep(max - min, 4);
  for (let v = Math.ceil(min / valueStep) * valueStep; v <= max; v += valueStep) {
    ctx.beginPath();
    ctx.moveTo(plot.left, y(v));
    ctx.lineTo(plot.right, y(v));
    ctx.stroke();
    ctx.fillText(v.toFixed(valueStep < 1 ? (valueStep < 0.1 ? 2 : 1) : 0), plot.left - 6, y(v));
  }
  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  const timeStep = TIME_STEPS.find((step) => state.spanMs / step <= 6) ?? TIME_STEPS[TIME_STEPS.length - 1];
  for (let t = Math.ceil(from / timeStep) * timeStep; t <= now; t += timeStep) {
    ctx.fillText(clock(t), x(t), plot.bottom + 6);
  }

  // The Readings, with a break where they stop for much longer than usual.
  const gaps = [];
  for (let i = 1; i < points.length && gaps.length < 200; i++) gaps.push(points[i].ts - points[i - 1].ts);
  gaps.sort((a, b) => a - b);
  const breakAfter = Math.max(10_000, 5 * (gaps[Math.floor(gaps.length / 2)] ?? 0));
  ctx.save();
  ctx.beginPath();
  ctx.rect(plot.left, plot.top, plot.right - plot.left, plot.bottom - plot.top);
  ctx.clip();
  ctx.strokeStyle = color("--accent");
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  points.forEach((m, i) => {
    const px = x(m.ts);
    const py = y(m[parameter.key]);
    if (i === 0 || m.ts - points[i - 1].ts > breakAfter) ctx.moveTo(px, py);
    else ctx.lineTo(px, py);
  });
  ctx.stroke();
  const last = points[points.length - 1];
  ctx.fillStyle = color("--accent");
  ctx.beginPath();
  ctx.arc(x(last.ts), y(last[parameter.key]), 3, 0, 2 * Math.PI);
  ctx.fill();
  ctx.restore();
}

let lastFullRender = 0;

function render() {
  const now = Date.now();
  // The time axis moves on, and Station ages grow, even when nothing arrives.
  const tick = now - lastFullRender >= 1000;
  if (state.dirty || tick) {
    trimHistory();
    renderTiles();
    for (const parameter of PARAMETERS) drawChart(parameter, now);
    state.dirty = false;
  }
  if (tick) {
    renderStations();
    lastFullRender = now;
  }
}

// --- Start -----------------------------------------------------------------------------------

function start() {
  setupCharts();
  renderAlarms();
  $("span").addEventListener("change", (event) => {
    state.spanMs = Number(event.target.value) * 60_000;
    loadHistory();
  });
  window.addEventListener("resize", () => (state.dirty = true));
  let wanted = "";
  try {
    wanted = decodeURIComponent(location.hash.slice(1));
  } catch {
    // A malformed hash: the first Station to send is shown instead.
  }
  if (wanted) select(wanted);
  pollThresholds();
  pollAlarms();
  connect();
  setInterval(render, RENDER_MS);
}

start();
