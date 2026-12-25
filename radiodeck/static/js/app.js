/* RadioDeck front end. Plain JavaScript, no build step.
   All decoded radio text is inserted with textContent (never innerHTML). */
"use strict";

const S = { info: null, modes: {}, devices: [], views: {}, maps: {}, rows: {}, markers: {}, current: null, sel: {} };
const MAX_ROWS = 500;

// ---------- helpers ----------
function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v);
  }
  for (const k of kids) if (k != null) e.append(k);
  return e;
}
async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  const ct = r.headers.get("content-type") || "";
  const body = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error(body.error || r.statusText);
  return body;
}
const post = (path, data) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data || {}) });
const fmt = v => (v === null || v === undefined) ? "" : (typeof v === "number" ? String(Math.round(v * 10000) / 10000) : String(v));
const ago = ts => { const s = Math.round(Date.now() / 1000 - ts); return s < 60 ? `${s}s` : `${Math.round(s / 60)}m`; };

// ---------- navigation ----------
function addNav(id, label, withDot = false) {
  const a = el("a", { "data-view": id, onclick: () => show(id) }, el("span", { text: label }));
  if (withDot) a.append(el("span", { class: "dot", id: `dot-${id}` }));
  document.getElementById("nav").append(a);
}
function show(id) {
  S.current = id;
  for (const [k, v] of Object.entries(S.views)) v.classList.toggle("hidden", k !== id);
  document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("active", a.dataset.view === id));
  if (S.maps[id]) setTimeout(() => S.maps[id].invalidateSize(), 50);
  if (id === "dashboard") renderDashboard();
  if (id === "sensors") loadSensors();
  if (id === "weather") loadWeather();
  if (id === "space") loadSpace();
  if (id === "tools") loadTools();
  location.hash = id;
}
function addView(id, node) {
  node.classList.add("hidden");
  document.getElementById("views").append(node);
  S.views[id] = node;
}

// ---------- mode views ----------
function deviceSelect(def) {
  const sel = el("select", { name: "device" });
  const list = S.devices.length ? S.devices : [{ index: 0, name: "(no SDR plugged into this PC)" }];
  for (const d of list) sel.append(el("option", { value: d.index, text: `#${d.index} ${d.name}${d.serial ? " SN " + d.serial : ""}${d.in_use_by ? " (in use by " + d.in_use_by + ")" : ""}` }));
  sel.value = def;
  return sel;
}
function buildField(f) {
  let input;
  if (f.name === "device") input = deviceSelect(f.default);
  else if (f.type === "select") {
    input = el("select", { name: f.name });
    for (const o of f.options) input.append(el("option", { value: o, text: o }));
    input.value = f.default;
  } else {
    input = el("input", { name: f.name, type: f.type === "number" ? "number" : "text", value: f.default });
    if (f.name === "freqs") input.style.minWidth = "330px";
  }
  if (f.name === "gain") input.value = S.info.settings.default_gain;
  if (f.name === "ppm") input.value = S.info.settings.default_ppm;
  const lab = el("label", {}, f.label, input);
  if (f.show_if) lab._showIf = f.show_if;
  return lab;
}
// Show/hide fields that only apply to some choices (e.g. SDR device only for local Aircraft)
function applyShowIf(form) {
  const vals = formValues(form);
  form.querySelectorAll("label").forEach(l => {
    if (!l._showIf) return;
    const ok = Object.entries(l._showIf).every(([k, v]) => v === "__hop__" ? String(vals[k] || "").includes("(hop)") : vals[k] === v);
    l.classList.toggle("hidden", !ok);
  });
}
function formValues(form) {
  const out = {};
  form.querySelectorAll("input,select").forEach(i => { if (i.name) out[i.name] = i.value; });
  return out;
}

function buildModeView(m) {
  const v = el("section");
  v.append(el("h2", { text: m.title }), el("p", { class: "desc", text: m.description }));
  if (m.missing_tools.length && !S.info.demo)
    v.append(el("div", { class: "warnbox", text: `Not installed: ${m.missing_tools.join(", ")} - see the Tools page.` }));

  const form = el("div", { class: "form" });
  m.fields.forEach(f => form.append(buildField(f)));
  form.addEventListener("change", () => applyShowIf(form));
  applyShowIf(form);
  const startBtn = el("button", { class: "primary", text: m.name === "listen" ? "▶ Listen" : "▶ Start" });
  const stopBtn = el("button", { class: "danger", text: "■ Stop", disabled: "" });
  form.append(startBtn, stopBtn);
  const status = el("div", { class: "statusline", id: `status-${m.name}`, text: "Stopped" });
  const card = el("div", { class: "card" }, form, status);
  v.append(card);

  if (m.name === "listen") {
    setupListen(m, form, startBtn, stopBtn);
  } else {
    startBtn.onclick = async () => {
      startBtn.disabled = true;
      try { await post(`/api/modes/${m.name}/start`, formValues(form)); }
      catch (e) { setStatusErr(m.name, e.message); startBtn.disabled = false; }
    };
    stopBtn.onclick = () => post(`/api/modes/${m.name}/stop`);
    const tools = el("div", { class: "form", style: "margin-top:10px" },
      el("button", { text: "Export CSV", onclick: () => location.href = `/api/modes/${m.name}/export.csv` }),
      el("button", { text: "Clear", onclick: async () => { await post(`/api/modes/${m.name}/clear`); clearRows(m.name); } }));
    card.append(tools);
  }

  if (m.name === "sensors") buildSensorDashboard(v);
  let tableHost = v;
  if (m.has_map) {
    // tall map on the left, list on the right (stacks on narrow screens)
    const right = el("div", { class: "split-right" },
      el("div", { class: "selinfo hidden", id: `sel-${m.name}` }));
    v.append(el("div", { class: "split" }, el("div", { class: "map", id: `map-${m.name}` }), right));
    tableHost = right;
  }
  if (m.columns.length) {
    const thead = el("tr", {}, el("th", { text: "Time" }), ...m.columns.map(c => el("th", { text: c[1] })));
    const tbody = el("tbody", { id: `tbody-${m.name}` });
    const wrap = el("div", { class: "tablewrap" }, el("table", {}, el("thead", {}, thead), tbody));
    if (m.name === "sensors") tableHost.append(el("details", {}, el("summary", { text: "All decodes (raw)" }), wrap));
    else tableHost.append(wrap);
  }
  const log = el("div", { class: "log", id: `log-${m.name}` });
  v.append(el("details", {}, el("summary", { text: "Decoder log" }), log));
  m._start = startBtn; m._stop = stopBtn;
  addView(m.name, v);
  if (m.has_map) initMap(m.name);
}

function setStatusErr(name, msg) {
  const s = document.getElementById(`status-${name}`);
  s.textContent = "";
  s.append(el("span", { class: "err", text: "⚠ " + msg }));
}
function updateStatus(name, st) {
  const m = S.modes[name];
  if (!m) return;
  m.status = st;
  m._start.disabled = st.running;
  m._stop.disabled = !st.running;
  const dot = document.getElementById(`dot-${name}`);
  if (dot) dot.classList.toggle("on", st.running);
  const s = document.getElementById(`status-${name}`);
  const p = st.params || {};
  const where = p.source === "remote" ? `from remote feed ${p.host}:${p.port} (no local SDR needed)` : `on SDR #${st.device ?? "-"}`;
  if (st.running) s.textContent = `Running${st.demo ? " (demo)" : ""} ${where} · ${st.count} decoded`;
  else if (st.last_error) setStatusErr(name, st.last_error);
  else s.textContent = "Stopped";
}

// ---------- tables ----------
function rowFor(m, data, ts) {
  const tr = el("tr", { class: "new" });
  tr.append(el("td", { text: new Date(ts * 1000).toLocaleTimeString() }));
  for (const [k] of m.columns) tr.append(el("td", { class: (k === "message" || k === "text" || k === "comment" || k === "summary") ? "msg" : "", text: fmt(data[k]) }));
  tr._ts = ts;
  return tr;
}
function addEvent(name, msg, live = true) {
  const m = S.modes[name];
  if (!m || !m.columns.length) return;
  const tbody = document.getElementById(`tbody-${name}`);
  const rows = S.rows[name] = S.rows[name] || new Map();
  const tr = rowFor(m, msg.data, msg.ts);
  if (m.key) {
    const id = msg.data[m.key];
    const old = rows.get(id);
    if (old) old.replaceWith(tr); else tbody.prepend(tr);
    rows.set(id, tr);
    tr._data = msg.data;
    tr.style.cursor = "pointer";
    tr.onclick = () => selectItem(name, id, true);
    if (S.sel[name] === id) { tr.classList.add("selected"); tr.classList.remove("new"); showSelInfo(name, msg.data); }
    updateMarker(name, id, msg.data);
  } else {
    tbody.prepend(tr);
    while (tbody.children.length > MAX_ROWS) tbody.lastChild.remove();
  }
  if (live && m.status) { m.status.count = (m.status.count || 0) + 1; updateStatus(name, m.status); }
}
function clearRows(name) {
  document.getElementById(`tbody-${name}`).textContent = "";
  if (S.rows[name]) S.rows[name].clear();
  const mk = S.markers[name];
  if (mk) { for (const x of mk.values()) x.remove(); mk.clear(); }
}
// aircraft disappear from the table/map after 60 s without updates
setInterval(() => {
  const rows = S.rows.adsb; if (!rows) return;
  const now = Date.now() / 1000;
  for (const [id, tr] of rows) if (now - tr._ts > 60) {
    tr.remove(); rows.delete(id);
    if (S.sel.adsb === id) selectItem("adsb", null);
    const mk = S.markers.adsb && S.markers.adsb.get(id); if (mk) { mk.remove(); S.markers.adsb.delete(id); }
  }
}, 5000);

// ---------- maps ----------
function initMap(name) {
  if (typeof L === "undefined") {
    document.getElementById(`map-${name}`).textContent = "Map library failed to load.";
    return;
  }
  const st = S.info.settings;
  const map = L.map(`map-${name}`).setView([st.station_lat, st.station_lon], 8);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
    { maxZoom: 18, attribution: "© OpenStreetMap contributors" }).addTo(map);
  L.marker([st.station_lat, st.station_lon], { icon: L.divIcon({ className: "", html: '<div class="home-pin"></div>', iconSize: [12, 12] }) })
    .addTo(map).bindTooltip("My station");
  S.maps[name] = map;
  S.markers[name] = new Map();
}
function updateMarker(name, id, d) {
  const map = S.maps[name];
  if (!map || d.lat == null || d.lon == null) return;
  const markers = S.markers[name];
  let html, label;
  if (name === "adsb") {
    html = `<div class="plane" style="transform:rotate(${(d.track || 0) - 45}deg)">✈</div>`;
    label = `${d.callsign || d.icao} ${d.altitude ?? ""} ft`;
  } else if (name === "ais") {
    html = `<div class="ship" style="transform:rotate(${d.course || 0}deg)">▲</div>`;
    label = d.name || d.mmsi;
  } else {
    html = '<div class="aprs-pin"></div>';
    label = d.callsign;
  }
  const selected = S.sel[name] === id;
  if (selected) html = html.replace('class="', 'class="sel ');
  const icon = L.divIcon({ className: "", html, iconSize: selected ? [30, 30] : [18, 18], iconAnchor: selected ? [15, 15] : [9, 9] });
  let mk = markers.get(id);
  if (!mk) {
    mk = L.marker([d.lat, d.lon], { icon }).addTo(map);
    mk.on("click", () => selectItem(name, id, false));
    markers.set(id, mk);
  } else {
    mk.setLatLng([d.lat, d.lon]); mk.setIcon(icon);
  }
  mk._data = d;
  mk.setZIndexOffset(selected ? 1000 : 0);
  mk.unbindTooltip(); mk.bindTooltip(el("span", { text: String(label) }));   // element, so radio text is never parsed as HTML
}

// ---------- selection (click a row or a map marker) ----------
function selectItem(name, id, fromList) {
  const prev = S.sel[name];
  if (prev === id && fromList) id = null;           // click the same row again to clear
  S.sel[name] = id;
  const rows = S.rows[name] || new Map();
  if (prev != null && rows.get(prev)) rows.get(prev).classList.remove("selected");
  const markers = S.markers[name] || new Map();
  for (const key of [prev, id]) {
    const mk = markers.get(key);
    if (mk && mk._data) updateMarker(name, key, mk._data);
  }
  const box = document.getElementById(`sel-${name}`);
  if (id == null) { if (box) box.classList.add("hidden"); return; }
  const tr = rows.get(id);
  if (tr) {
    tr.classList.remove("new"); tr.classList.add("selected");
    if (!fromList) tr.scrollIntoView({ block: "nearest", behavior: "smooth" });
    showSelInfo(name, tr._data);
  }
  const mk = markers.get(id);
  if (mk && fromList && S.maps[name]) S.maps[name].panTo(mk.getLatLng());
}
function showSelInfo(name, d) {
  const box = document.getElementById(`sel-${name}`);
  const m = S.modes[name];
  if (!box || !d) return;
  box.textContent = "";
  box.classList.remove("hidden");
  box.append(el("div", { class: "seltitle", text: "Selected: " + (d.callsign || d.name || d[m.key] || "") }),
    el("button", { class: "selclear", text: "✕", title: "Clear selection", onclick: () => selectItem(name, null) }));
  const grid = el("div", { class: "selgrid" });
  for (const [k, label] of m.columns) {
    if (d[k] === null || d[k] === undefined || d[k] === "") continue;
    grid.append(el("span", { class: "small", text: label }), el("span", { text: fmt(d[k]) }));
  }
  box.append(grid);
}

// ---------- sensors dashboard ----------
const U = {
  imperial: () => (S.info.settings.units || "imperial") === "imperial",
  temp(c) { return c == null ? "–" : (U.imperial() ? (c * 9 / 5 + 32).toFixed(1) + "°F" : c.toFixed(1) + "°C"); },
  tempVal(c) { return c == null ? null : (U.imperial() ? c * 9 / 5 + 32 : c); },
  tempDelta(d) { return U.imperial() ? d * 9 / 5 : d; },
  speed(ms) { return ms == null ? "–" : (U.imperial() ? (ms * 2.23694).toFixed(0) + " mph" : (ms * 3.6).toFixed(0) + " km/h"); },
  rain(mm) { return mm == null ? "–" : (U.imperial() ? (mm / 25.4).toFixed(2) + " in" : mm.toFixed(1) + " mm"); },
  press(h) { return h == null ? "–" : (U.imperial() ? (h * 0.02953).toFixed(2) + " inHg" : h.toFixed(1) + " hPa"); },
};
const COMPASS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];
const OFFLINE_SECS = 15 * 60;
S.sensorRange = {};   // key -> hours shown in chart

const BAND_COLORS = { "315": "#f0883e", "345": "#c678dd", "433.92": "#36c2ff", "868": "#3fb950", "915": "#e3b341" };
const bandColor = b => BAND_COLORS[b] || "#8b96a5";
S.bandFilter = null;
S.showOld = false;
const OLD_SECS = 24 * 3600;

function buildSensorDashboard(v) {
  const oldChk = el("input", { type: "checkbox", onchange: e => { S.showOld = e.target.checked; loadSensors(); } });
  const bar = el("div", { class: "form sbar" },
    el("button", { text: "Clear list", title: "Empty the All decodes table", onclick: async () => {
      await post("/api/modes/sensors/clear"); clearRows("sensors"); loadSensors(); } }),
    el("button", { text: "Forget other sensors", title: "Delete every sensor you haven't starred, and its history", onclick: async () => {
      if (!window.confirm("Forget every sensor you haven't starred (neighbours, car tyre sensors…) and its history? Starred sensors are kept.")) return;
      try { const r = await post("/api/sensors/forget_others"); alertBox(`Forgot ${r.forgotten} sensor${r.forgotten === 1 ? "" : "s"}.`); }
      catch (e) { alertBox(e.message); }
      loadSensors(); } }),
    el("label", { class: "inline" }, oldChk, "Show sensors not heard for 24 h"),
    el("span", { class: "small", id: "sensor-hint", text: "" }));
  const main = el("div", { class: "smain" }, bar, el("div", { class: "small", id: "sensor-msg", style: "margin:-4px 0 8px;color:var(--ok)" }), el("div", { class: "sgrid", id: "sensor-cards" }),
    el("details", { id: "sensor-others", class: "hidden" }, el("summary", { id: "sensor-others-sum" }),
      el("div", { id: "sensor-others-list" })));
  const legend = el("aside", { class: "slegend card" }, el("h3", { text: "Frequencies" }),
    el("div", { class: "small", text: "Click a band to show only its sensors." }),
    el("div", { id: "sensor-legend" }));
  v.append(el("div", { class: "swrap" }, main, legend));
}
let sensorTimer = null;
function scheduleSensorRefresh(delay = 1500) {
  if (sensorTimer) return;
  sensorTimer = setTimeout(() => { sensorTimer = null; loadSensors(); }, delay);
}
async function loadSensors() {
  if (!document.getElementById("sensor-cards")) return;
  let data;
  try { data = await api("/api/sensors"); } catch { return; }
  S.info.settings.units = data.units;
  const now = Date.now() / 1000;
  const all = data.sensors;
  const recent = all.filter(s => S.showOld || s.starred || now - s.last_seen < OLD_SECS);
  const hiddenOld = all.length - recent.length;
  const list = S.bandFilter ? recent.filter(s => s.band === S.bandFilter) : recent;
  renderLegend(data, recent);
  const starred = list.filter(s => s.starred);
  const cards = document.getElementById("sensor-cards");
  const shown = starred.length ? starred : list;
  const others = starred.length ? list.filter(s => !s.starred) : [];
  const parts = [];
  if (!all.length) parts.push("No sensors heard yet. Press Start and give it a few minutes.");
  else if (!starred.length) parts.push("Tip: click ☆ on your own sensors to keep them on top and fold the neighbours' away.");
  if (S.bandFilter) parts.push(`Showing ${S.bandFilter} MHz only.`);
  if (hiddenOld) parts.push(`${hiddenOld} not heard for 24 h hidden.`);
  document.getElementById("sensor-hint").textContent = parts.join(" ");
  cards.textContent = "";
  for (const s of shown) cards.append(sensorCard(s));
  const od = document.getElementById("sensor-others");
  od.classList.toggle("hidden", !others.length);
  document.getElementById("sensor-others-sum").textContent = `${others.length} other sensors nearby (neighbours, car tyre sensors…)`;
  const ol = document.getElementById("sensor-others-list"); ol.textContent = "";
  for (const s of others) {
    ol.append(el("div", { class: "orow" },
      el("button", { class: "star", text: "☆", title: "Star this sensor", onclick: () => setSensorMeta(s.key, { starred: true }) }),
      bandTag(s.band),
      el("span", { text: `${s.name || s.model}  · ch ${s.channel || "-"} · id ${s.id}` }),
      el("span", { class: "small", text: `${U.temp(s.latest.temp_c)}${s.latest.humidity != null ? " · " + Math.round(s.latest.humidity) + "%" : ""} · ${ago(s.last_seen)} ago` })));
  }
}
function bandTag(band) {
  if (!band) return el("span", {});
  return el("span", { class: "btag", style: `border-color:${bandColor(band)};color:${bandColor(band)}`, text: band + " MHz" });
}
function renderLegend(data, sensors) {
  const box = document.getElementById("sensor-legend");
  if (!box) return;
  box.textContent = "";
  const st = data.status || {};
  const counts = {};
  for (const s of sensors) counts[s.band || "?"] = (counts[s.band || "?"] || 0) + 1;
  const rows = data.bands.map(b => b.band);
  for (const b of Object.keys(counts)) if (!rows.includes(b) && b !== "?") rows.push(b);
  for (const b of rows) {
    const info = data.bands.find(x => x.band === b);
    const listening = st.running && st.tuned === b;
    const inHop = st.running && (st.bands || []).includes(b) && !listening;
    const row = el("div", { class: "lrow" + (S.bandFilter === b ? " on" : "") + (counts[b] ? "" : " empty"),
      onclick: () => { S.bandFilter = S.bandFilter === b ? null : b; loadSensors(); } },
      el("span", { class: "ldot", style: `background:${bandColor(b)}` }),
      el("div", { class: "ltext" },
        el("div", {}, el("b", { text: b + " MHz" }), el("span", { class: "lcount", text: String(counts[b] || 0) })),
        el("div", { class: "small", text: info ? info.about : "Other frequency" }),
        listening ? el("div", { class: "llisten", text: "● listening now" }) : null,
        inHop ? el("div", { class: "small", text: "○ in the hop rotation" }) : null));
    box.append(row);
  }
  if (S.bandFilter) box.append(el("button", { text: "Show all bands", style: "margin-top:8px", onclick: () => { S.bandFilter = null; loadSensors(); } }));
  if (!st.running) box.append(el("div", { class: "small", style: "margin-top:8px", text: "Sensors is stopped: press Start to listen." }));
}
async function setSensorMeta(key, meta) {
  try { await post("/api/sensors/meta", Object.assign({ key }, meta)); } catch (e) { alertBox(e.message); }
  loadSensors();
}
function alertBox(msg) {
  const h = document.getElementById("sensor-msg");
  if (!h) return;
  h.textContent = msg;
  clearTimeout(alertBox.t); alertBox.t = setTimeout(() => { h.textContent = ""; }, 8000);
}

function sensorCard(s) {
  const L_ = s.latest;
  const offline = Date.now() / 1000 - s.last_seen > OFFLINE_SECS;
  const card = el("div", { class: "scard" + (offline ? " offline" : "") });
  const nameEl = el("span", { class: "sname", text: s.name || s.model, title: "Click to rename" });
  nameEl.onclick = () => {
    const inp = el("input", { value: s.name || "", placeholder: s.model, style: "min-width:0;width:160px" });
    const save = () => setSensorMeta(s.key, { name: inp.value.trim() });
    inp.onkeydown = e => { if (e.key === "Enter") save(); if (e.key === "Escape") loadSensors(); };
    inp.onblur = save;
    nameEl.replaceWith(inp); inp.focus();
  };
  card.append(el("div", { class: "shead" },
    el("button", { class: "star" + (s.starred ? " on" : ""), text: s.starred ? "★" : "☆",
      title: s.starred ? "Unstar" : "Star", onclick: () => setSensorMeta(s.key, { starred: !s.starred }) }),
    nameEl,
    el("span", { class: "small", style: "margin-left:auto", text: `${ago(s.last_seen)} ago` })));
  card.append(el("div", { class: "small smeta" }, bandTag(s.band), el("span", { text: `${s.model} · ch ${s.channel || "-"} · id ${s.id}` })));
  const badges = el("div", { class: "badges" });
  if (offline) badges.append(el("span", { class: "badge bad", text: "not heard for " + ago(s.last_seen) }));
  if (s.battery_ok === 0) badges.append(el("span", { class: "badge bad", text: "battery low" }));
  else if (s.battery_ok === 1) badges.append(el("span", { class: "badge ok", text: "battery OK" }));
  if (L_.temp_c != null && L_.temp_c <= 0) badges.append(el("span", { class: "badge warn", text: "freezing" }));
  card.append(badges);

  if (L_.temp_c != null || L_.humidity != null) {
    const tr = s.temp_trend_1h;
    const arrow = tr == null ? "" : (Math.abs(tr) < 0.15 ? "→ steady" : (tr > 0 ? "▲ " : "▼ ") + Math.abs(U.tempDelta(tr)).toFixed(1) + "°/hr");
    card.append(el("div", { class: "big" },
      el("span", { text: U.temp(L_.temp_c) }),
      el("span", { class: "small", style: "margin-left:8px", text: arrow })));
    const parts = [];
    if (L_.humidity != null) parts.push(`Humidity ${Math.round(L_.humidity)}%`);
    if (s.temp_min_24h != null) parts.push(`24 h low ${U.temp(s.temp_min_24h)} · high ${U.temp(s.temp_max_24h)}`);
    card.append(el("div", { class: "small", text: parts.join(" · ") }));
  }
  if (L_.wind_ms != null) card.append(windBlock(s));
  if (L_.pressure_hpa != null) {
    const t = s.pressure_trend_3h;
    card.append(el("div", { class: "small", style: "margin-top:6px",
      text: `Pressure ${U.press(L_.pressure_hpa)} ${t == null ? "" : (Math.abs(t) < 1 ? "→ steady" : (t > 0 ? "▲ rising" : "▼ falling"))}` }));
  }
  if (s.rain_days) card.append(rainBlock(s));

  // chart
  const hasChart = s.has.includes("temp_c") || s.has.includes("humidity") || s.has.includes("wind_ms");
  if (hasChart) {
    const range = S.sensorRange[s.key] || 24;
    const chartBox = el("div", { class: "chart" });
    const btns = el("div", { class: "rangebtns" });
    for (const [h, lab] of [[24, "24 h"], [168, "7 days"]])
      btns.append(el("button", { class: h === range ? "on" : "", text: lab, onclick: () => { S.sensorRange[s.key] = h; loadSensors(); } }));
    card.append(btns, chartBox);
    api(`/api/sensors/history?key=${encodeURIComponent(s.key)}&hours=${range}`).then(pts => drawChart(chartBox, pts, s, range)).catch(() => {});
  }
  return card;
}

function windBlock(s) {
  const L_ = s.latest, deg = L_.wind_dir;
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 80 80"); svg.setAttribute("width", "80"); svg.setAttribute("height", "80");
  const add = (tag, attrs, text) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (text) e.textContent = text; svg.append(e); return e; };
  add("circle", { cx: 40, cy: 40, r: 32, fill: "none", stroke: "#4b5563", "stroke-width": 1.5 });
  [["N", 40, 14], ["E", 69, 44], ["S", 40, 74], ["W", 11, 44]].forEach(([t, x, y]) => add("text", { x, y, "text-anchor": "middle", "font-size": 9, fill: "#8b96a5" }, t));
  if (deg != null) {
    const g = add("g", { transform: `rotate(${deg} 40 40)` });
    const a = document.createElementNS(NS, "polygon"); a.setAttribute("points", "40,12 35,40 45,40"); a.setAttribute("fill", "#f0883e"); g.append(a);
    const b = document.createElementNS(NS, "polygon"); b.setAttribute("points", "40,68 35,40 45,40"); b.setAttribute("fill", "#4b5563"); g.append(b);
  }
  const dirTxt = deg == null ? "" : `from ${COMPASS[Math.round(deg / 22.5) % 16]} (${Math.round(deg)}°)`;
  return el("div", { class: "wind" }, svg, el("div", {},
    el("div", { class: "big2", text: U.speed(L_.wind_ms) }),
    el("div", { class: "small", text: dirTxt }),
    el("div", { class: "small", text: `Gust ${U.speed(L_.gust_ms)} · max today ${U.speed(s.gust_max_today)}` })));
}

function rainBlock(s) {
  const days = s.rain_days, max = Math.max(1, ...days.map(d => d.mm));
  const bars = el("div", { class: "rainbars" });
  for (const d of days) bars.append(el("div", { class: "rb", title: `${d.date}: ${U.rain(d.mm)}` },
    el("div", { class: "rbfill", style: `height:${Math.max(2, d.mm / max * 100)}%` }), el("span", { text: d.date[0] })));
  return el("div", { style: "margin-top:8px" },
    el("div", { class: "small", text: `Rain today ${U.rain(days[days.length - 1].mm)} · 7 days ${U.rain(days.reduce((a, d) => a + d.mm, 0))}` }), bars);
}

function drawChart(box, pts, s, hours) {
  box.textContent = "";
  const series = [];
  if (s.has.includes("temp_c")) series.push({ key: "temp_c", color: "#36c2ff", conv: U.tempVal, label: U.imperial() ? "°F" : "°C" });
  if (s.has.includes("humidity")) series.push({ key: "humidity", color: "#3fb950", conv: v => v, label: "%", dash: "4 3" });
  if (!series.length && s.has.includes("wind_ms")) series.push({ key: "wind_ms", color: "#f0883e", conv: v => U.imperial() ? v * 2.23694 : v * 3.6, label: U.imperial() ? "mph" : "km/h" });
  if (pts.length < 2) { box.append(el("div", { class: "small", text: "Chart appears after a few readings." })); return; }
  const W = 320, H = 120, P = { l: 34, r: 30, t: 8, b: 18 };
  const t0 = pts[0].ts, t1 = pts[pts.length - 1].ts;
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("width", "100%");
  const add = (tag, attrs, text) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (text != null) e.textContent = text; svg.append(e); return e; };
  const x = t => P.l + (t - t0) / Math.max(1, t1 - t0) * (W - P.l - P.r);
  series.forEach((sr, i) => {
    const vals = pts.map(p => p[sr.key] == null ? null : sr.conv(p[sr.key]));
    const ok = vals.filter(v => v != null);
    if (!ok.length) return;
    let lo = Math.min(...ok), hi = Math.max(...ok);
    if (hi - lo < 2) { lo -= 1; hi += 1; }
    sr.y = v => P.t + (1 - (v - lo) / (hi - lo)) * (H - P.t - P.b);
    sr.vals = vals;
    let d = "";
    vals.forEach((v, j) => { if (v != null) d += (d && vals[j - 1] != null ? "L" : "M") + x(pts[j].ts).toFixed(1) + "," + sr.y(v).toFixed(1); });
    add("path", { d, fill: "none", stroke: sr.color, "stroke-width": 1.6, "stroke-dasharray": sr.dash || "" });
    const ax = i === 0 ? 2 : W - P.r + 2, anchor = "start";
    add("text", { x: ax, y: P.t + 8, "font-size": 9, fill: sr.color, "text-anchor": anchor }, hi.toFixed(0) + sr.label);
    add("text", { x: ax, y: H - P.b, "font-size": 9, fill: sr.color, "text-anchor": anchor }, lo.toFixed(0) + sr.label);
  });
  const tfmt = t => hours > 48 ? new Date(t * 1000).toLocaleDateString([], { weekday: "short" }) : new Date(t * 1000).toLocaleTimeString([], { hour: "numeric" });
  add("text", { x: P.l, y: H - 4, "font-size": 9, fill: "#8b96a5" }, tfmt(t0));
  add("text", { x: W - P.r, y: H - 4, "font-size": 9, fill: "#8b96a5", "text-anchor": "end" }, tfmt(t1));
  const cursor = add("line", { y1: P.t, y2: H - P.b, stroke: "#8b96a5", "stroke-width": 0.6, visibility: "hidden" });
  const tip = el("div", { class: "small tip", text: "" });
  svg.addEventListener("mousemove", ev => {
    const r = svg.getBoundingClientRect();
    const tx = t0 + ((ev.clientX - r.left) / r.width * W - P.l) / (W - P.l - P.r) * (t1 - t0);
    let j = 0; for (let k = 0; k < pts.length; k++) if (Math.abs(pts[k].ts - tx) < Math.abs(pts[j].ts - tx)) j = k;
    cursor.setAttribute("x1", x(pts[j].ts)); cursor.setAttribute("x2", x(pts[j].ts)); cursor.setAttribute("visibility", "visible");
    tip.textContent = new Date(pts[j].ts * 1000).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" }) + "  " +
      series.filter(sr => sr.vals && sr.vals[j] != null).map(sr => sr.vals[j].toFixed(1) + sr.label).join("  ");
  });
  svg.addEventListener("mouseleave", () => { cursor.setAttribute("visibility", "hidden"); tip.textContent = ""; });
  box.append(svg, tip);
}
setInterval(() => { if (S.current === "sensors") loadSensors(); }, 30000);

// ---------- listen ----------
function setupListen(m, form, startBtn, stopBtn) {
  let ctx = null, ctrl = null;
  const vol = el("input", { type: "range", min: "0", max: "2", step: "0.05", value: "1" });
  form.append(el("label", {}, "Volume", vol));
  let gainNode = null;
  vol.oninput = () => { if (gainNode) gainNode.gain.value = vol.value; };
  const stop = () => {
    if (ctrl) ctrl.abort();
    if (ctx) ctx.close();
    ctx = ctrl = gainNode = null;
    updateStatus("listen", { running: false, count: 0 });
  };
  stopBtn.onclick = stop;
  startBtn.onclick = async () => {
    stop();
    const p = new URLSearchParams(formValues(form));
    ctrl = new AbortController();
    try {
      ctx = new AudioContext({ sampleRate: 24000 });
      gainNode = ctx.createGain(); gainNode.gain.value = vol.value; gainNode.connect(ctx.destination);
      const r = await fetch(`/api/listen/audio?${p}`, { signal: ctrl.signal });
      if (!r.ok) throw new Error((await r.json()).error);
      updateStatus("listen", { running: true, device: p.get("device"), count: 0, demo: S.info.demo });
      document.getElementById("status-listen").textContent = `Listening to ${p.get("freq")} MHz ${p.get("mod").toUpperCase()}`;
      const reader = r.body.getReader();
      let t = ctx.currentTime + 0.3, left = new Uint8Array(0);
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        const buf = new Uint8Array(left.length + value.length); buf.set(left); buf.set(value, left.length);
        const n = Math.floor(buf.length / 2);
        left = buf.slice(n * 2);
        if (!n) continue;
        const dv = new DataView(buf.buffer, 0, n * 2);
        const ab = ctx.createBuffer(1, n, 24000), ch = ab.getChannelData(0);
        for (let i = 0; i < n; i++) ch[i] = dv.getInt16(i * 2, true) / 32768;
        const src = ctx.createBufferSource(); src.buffer = ab; src.connect(gainNode);
        if (t < ctx.currentTime) t = ctx.currentTime + 0.15;      // recover after squelch gaps
        if (t - ctx.currentTime > 1.5) t = ctx.currentTime + 0.3; // don't drift behind
        src.start(t); t += ab.duration;
      }
    } catch (e) {
      if (e.name !== "AbortError") setStatusErr("listen", e.message);
    }
  };
}

// ---------- dashboard ----------
function buildDashboard() {
  const v = el("section", {}, el("h2", { text: "Dashboard" }),
    el("p", { class: "desc", text: "Choose a mode on the left. One SDR can run one mode at a time." }),
    el("div", { class: "card" }, el("h3", { text: "SDR devices" }), el("div", { id: "dash-devices" }),
      el("button", { text: "Re-scan devices", onclick: async () => { S.devices = await api("/api/devices?refresh=1"); renderDashboard(); } })),
    el("div", { class: "grid", id: "dash-modes" }));
  addView("dashboard", v);
}
function renderDashboard() {
  const dv = document.getElementById("dash-devices"); dv.textContent = "";
  if (!S.devices.length) dv.append(el("p", { class: "small", text: "No RTL-SDR is plugged into this computer. That's fine for Aircraft in remote mode (it reads dump1090 on another PC). For other modes, plug a dongle in here; on Windows it needs the WinUSB driver (Zadig)." }));
  for (const d of S.devices) dv.append(el("p", { text: `#${d.index}  ${d.name}  ${d.serial ? "SN " + d.serial : ""}  ${d.in_use_by ? "- in use by " + d.in_use_by : "- free"}` }));
  const g = document.getElementById("dash-modes"); g.textContent = "";
  for (const m of Object.values(S.modes)) {
    const st = m.status || {};
    g.append(el("div", { class: "card", style: "cursor:pointer", onclick: () => show(m.name) },
      el("div", { class: "small", text: m.title }),
      el("div", { class: "stat", text: st.running ? `${st.count}` : "-" }),
      el("div", { class: "small", text: st.running ? "running · decoded" : (m.missing_tools.length && !S.info.demo ? "tools missing" : "stopped") })));
  }
}

// ---------- weather page ----------
const NWR = [
  ["162.550", "Cuesta Peak KIH-31 (SLO County)"],
  ["162.400", "KIH-34 (Santa Barbara County)"],
  ["162.450", "Santa Maria (Spanish)"],
  ["162.425", ""], ["162.475", ""], ["162.500", ""], ["162.525", ""],
];
function buildWeather() {
  const v = el("section", {}, el("h2", { text: "Weather" }),
    el("p", { class: "desc", text: "Your own sensor, worked-out values, the National Weather Service forecast and alerts, and NOAA Weather Radio." }),
    el("div", { id: "wx-alerts" }),
    el("div", { class: "wxgrid" },
      el("div", { class: "card", id: "wx-mine" }, "Loading…"),
      el("div", { class: "card", id: "wx-official" }, "Loading…"),
      el("div", { class: "card", id: "wx-radio" })),
    el("div", { class: "card" }, el("h3", { text: "Forecast" }), el("div", { id: "wx-frost" }), el("div", { class: "fcrow", id: "wx-forecast" }, "Loading…")),
    el("div", { class: "card", id: "wx-history" }),
    el("div", { class: "form" },
      el("button", { text: "Refresh", onclick: () => loadWeather(true) }),
      el("span", { class: "small", id: "wx-source" })));
  addView("weather", v);
  buildRadioCard();
}
function buildRadioCard() {
  const c = document.getElementById("wx-radio");
  c.append(el("h3", { text: "NOAA Weather Radio" }),
    el("p", { class: "small", text: "Click a channel to open it on the Listen page (then press Listen). The labels come from an older (2008) NWS list for this area, so they aren't verified: try each and keep the clearest." }));
  const list = el("div", { class: "nwr" });
  for (const [f, label] of NWR) list.append(el("button", { onclick: () => tuneListen(f) },
    el("span", { class: "nwrf", text: f }), el("span", { class: "small", text: label || "" })));
  c.append(list,
    el("p", { class: "small", style: "margin-top:10px", text: "Want warnings even when the internet is down? The NOAA alerts page decodes the digital alert tones (SAME) these stations send." }),
    el("button", { text: "Open NOAA alerts", onclick: () => show("noaa") }));
}
function tuneListen(freq) {
  const view = S.views.listen;
  if (!view) return;
  const f = view.querySelector("input[name=freq]"); if (f) f.value = freq;
  const m = view.querySelector("select[name=mod]"); if (m) m.value = "fm";
  show("listen");
  document.getElementById("status-listen").textContent = `Tuned to ${freq} MHz NFM. Press Listen to start.`;
}
async function loadWeather(force) {
  loadWeatherLocal();
  loadWeatherNws(force);
}
async function loadWeatherLocal() {
  const box = document.getElementById("wx-mine"), hist = document.getElementById("wx-history");
  let d;
  try { d = await api(`/api/weather/local${S.wxKey ? "?key=" + encodeURIComponent(S.wxKey) : ""}`); }
  catch (e) { box.textContent = "Could not load: " + e.message; return; }
  S.info.settings.units = d.units;
  box.textContent = ""; hist.textContent = "";
  box.append(el("h3", { text: "Your sensor" }));
  if (!d.selected) {
    box.append(el("p", { class: "small", text: "No temperature sensor heard yet. Start the Sensors page with a dongle plugged in, then star your sensor there." }));
    return;
  }
  const s = d.selected, L_ = s.latest, dv = s.derived;
  S.wxMine = s;
  if (d.sensors.length > 1) {
    const sel = el("select", { onchange: e => {
      S.wxKey = e.target.value;
      post("/api/settings", { weather_sensor: S.wxKey }).catch(() => {});   // remember the choice
      loadWeatherLocal();
    } });
    for (const o of d.sensors) sel.append(el("option", { value: o.key, text: (o.starred ? "★ " : "") + o.label }));
    sel.value = s.key;
    box.append(sel);
  } else box.append(el("div", { class: "small", text: s.label }));
  const tr = s.temp_trend_1h;
  box.append(el("div", { class: "big" }, el("span", { text: U.temp(L_.temp_c) }),
    el("span", { class: "small", style: "margin-left:8px", text: tr == null ? "" : (Math.abs(tr) < 0.15 ? "→ steady" : (tr > 0 ? "▲ " : "▼ ") + Math.abs(U.tempDelta(tr)).toFixed(1) + "°/hr") })));
  const rows = [
    ["Feels like", `${U.temp(dv.feels_like_c)} (${dv.feels_like_why})`],
    ["Humidity", L_.humidity == null ? "–" : Math.round(L_.humidity) + "%"],
    ["Dew point", `${U.temp(dv.dew_point_c)}${dv.comfort ? " · " + dv.comfort : ""}`],
    ["24 h low / high", `${U.temp(s.temp_min_24h)} / ${U.temp(s.temp_max_24h)}`],
  ];
  const y = s.stats.yesterday;
  if (y && L_.temp_c != null) {
    const diff = U.tempDelta(L_.temp_c - y.temp_c);
    rows.push(["Vs this time yesterday", Math.abs(diff) < 0.5 ? "about the same" : `${Math.abs(diff).toFixed(1)}° ${diff > 0 ? "warmer" : "cooler"}`]);
  }
  if (L_.wind_ms != null) rows.push(["Wind", `${U.speed(L_.wind_ms)} · gust ${U.speed(L_.gust_ms)}`]);
  if (L_.pressure_hpa != null) rows.push(["Pressure", U.press(L_.pressure_hpa)]);
  rows.push(["Last heard", ago(s.last_seen) + " ago"]);
  box.append(kvTable(rows));
  const badges = el("div", { class: "badges" });
  for (const f of dv.flags) badges.append(el("span", { class: "badge " + (f.level === "warn" ? "warn" : "ok"), text: f.text }));
  if (s.battery_ok === 0) badges.append(el("span", { class: "badge bad", text: "sensor battery low" }));
  box.append(badges);
  if (S.wxOfficial) renderOfficialDiff();

  // records + daily table
  const st = s.stats;
  hist.append(el("h3", { text: `History for ${s.label}` }));
  const rec = st.records || {};
  const recRows = [];
  const day = ts => new Date(ts * 1000).toLocaleString([], { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  if (rec.temp) { recRows.push(["Highest temperature", `${U.temp(rec.temp.high)} · ${day(rec.temp.high_ts)}`]); recRows.push(["Lowest temperature", `${U.temp(rec.temp.low)} · ${day(rec.temp.low_ts)}`]); }
  if (rec.humidity) recRows.push(["Humidity range", `${Math.round(rec.humidity.low)}% to ${Math.round(rec.humidity.high)}%`]);
  hist.append(el("div", { class: "small", text: `Records from the ${st.history_days || 0} days of saved history (kept up to 30 days)` }), kvTable(recRows));
  if (st.daily.length) {
    const tb = el("tbody");
    for (const r of st.daily) tb.append(el("tr", {}, el("td", { text: r.date }), el("td", { text: U.temp(r.high_c) }),
      el("td", { text: U.temp(r.low_c) }), el("td", { text: r.hum_avg == null ? "–" : Math.round(r.hum_avg) + "%" }), el("td", { text: r.readings })));
    hist.append(el("div", { class: "tablewrap", style: "margin-top:10px;max-height:360px" }, el("table", {},
      el("thead", {}, el("tr", {}, ...["Day", "High", "Low", "Avg humidity", "Readings"].map(h => el("th", { text: h })))), tb)));
  }
}
function kvTable(rows) {
  const t = el("div", { class: "kv" });
  for (const [k, v] of rows) t.append(el("span", { class: "small", text: k }), el("span", { text: v }));
  return t;
}
async function loadWeatherNws(force) {
  const off = document.getElementById("wx-official"), fc = document.getElementById("wx-forecast"),
    al = document.getElementById("wx-alerts"), src = document.getElementById("wx-source"), fr = document.getElementById("wx-frost");
  let d;
  try { d = await api(`/api/weather/nws${force ? "?refresh=1" : ""}`); }
  catch (e) { off.textContent = "Could not load: " + e.message; return; }
  off.textContent = ""; fc.textContent = ""; al.textContent = ""; fr.textContent = "";
  if (d.disabled) {
    off.append(el("h3", { text: "Official conditions" }), el("p", { class: "small", text: "National Weather Service data is turned off under Tools & settings." }));
    fc.textContent = "Turned off.";
    src.textContent = "";
    return;
  }
  for (const e of d.errors || []) al.append(el("div", { class: "warnbox", text: e }));
  for (const a of d.alerts || []) {
    const card = el("details", { class: "alertbox" },
      el("summary", { text: `⚠ ${a.event}${a.expires ? " · until " + new Date(a.expires).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" }) : ""}` }),
      el("div", { class: "small", text: a.headline || "" }),
      el("div", { class: "msg", style: "margin-top:6px", text: a.description }),
      a.instruction ? el("div", { class: "msg", style: "margin-top:6px", text: "What to do: " + a.instruction }) : null);
    al.append(card);
  }
  if (!(d.alerts || []).length && !(d.errors || []).length)
    al.append(el("div", { class: "okbox", text: `No active NWS alerts for ${d.place || "your location"}.` }));
  loadSameAlerts(al);

  const o = d.observation;
  off.append(el("h3", { text: "Official conditions" }));
  if (o) {
    S.wxOfficial = o;
    off.append(el("div", { class: "small", text: `${o.station_name} (${o.station})` }),
      el("div", { class: "big" }, el("span", { text: U.temp(o.temp_c) }), el("span", { class: "small", style: "margin-left:8px", text: o.text })));
    off.append(kvTable([
      ["Humidity", o.humidity == null ? "–" : Math.round(o.humidity) + "%"],
      ["Dew point", U.temp(o.dew_point_c)],
      ["Wind", o.wind_ms == null ? "–" : `${U.speed(o.wind_ms)}${o.wind_dir != null ? " from " + COMPASS[Math.round(o.wind_dir / 22.5) % 16] : ""}${o.gust_ms ? " · gust " + U.speed(o.gust_ms) : ""}`],
      ["Pressure", U.press(o.pressure_hpa)],
      ["Visibility", o.visibility_m == null ? "–" : (U.imperial() ? (o.visibility_m / 1609.34).toFixed(1) + " mi" : (o.visibility_m / 1000).toFixed(1) + " km")],
      ["Observed", o.time ? new Date(o.time).toLocaleString([], { hour: "numeric", minute: "2-digit" }) : "–"],
    ]), el("div", { id: "wx-diff", class: "small", style: "margin-top:6px" }));
    renderOfficialDiff();
  } else off.append(el("p", { class: "small", text: "No observation available." }));

  for (const p of d.forecast || []) {
    fc.append(el("div", { class: "fc" + (p.is_day ? "" : " night"), title: p.detail },
      el("div", { class: "fcname", text: p.name }),
      el("div", { class: "fctemp", text: U.temp(p.temp_c).replace(".0", "") }),
      el("div", { class: "small", text: p.short }),
      el("div", { class: "small", text: p.wind }),
      el("div", { class: "small", text: p.pop != null ? `Rain ${p.pop}%` : "" })));
  }
  if (!(d.forecast || []).length) fc.textContent = "No forecast available.";
  if ((d.frost || []).length) fr.append(el("div", { class: "warnbox", text: "Frost possible: forecast lows of " +
    d.frost.map(f => `${U.temp(f.low_c).replace(".0", "")} ${f.name}`).join(", ") + "." }));
  src.textContent = `Source: ${d.source}${d.office ? ", office " + d.office : ""} · updated ${new Date(d.fetched * 1000).toLocaleTimeString()}`;
}
function renderOfficialDiff() {
  const box = document.getElementById("wx-diff");
  const mine = S.wxMine, o = S.wxOfficial;
  if (!box || !mine || !o || mine.latest.temp_c == null || o.temp_c == null) return;
  const d = U.tempDelta(mine.latest.temp_c - o.temp_c);
  box.textContent = `Your sensor reads ${Math.abs(d).toFixed(1)}° ${d >= 0 ? "warmer" : "cooler"} than the official station.`;
}
async function loadSameAlerts(al) {
  let rec = [];
  try { rec = await api("/api/modes/noaa/recent?limit=50"); } catch { return; }
  // only alerts that are still in force, newest first, one line per event type
  const now = Date.now(), seen = new Set();
  const real = rec.filter(r => !r.data.is_test && r.data.expires && Date.parse(r.data.expires) > now).reverse()
    .filter(r => !seen.has(r.data.event) && seen.add(r.data.event)).slice(0, 3);
  for (const r of real) al.append(el("div", { class: "warnbox", text: `📻 Weather radio alert: ${r.data.event} for ${r.data.areas} (until ${r.data.expires_local})` }));
}
setInterval(() => { if (S.current === "weather") loadWeatherLocal(); }, 60000);
setInterval(() => { if (S.current === "weather") loadWeatherNws(); }, 300000);

// ---------- space weather ----------
function buildSpace() {
  addView("space", el("section", {}, el("h2", { text: "Space weather / HF propagation" }),
    el("p", { class: "desc", text: "Live from NOAA Space Weather Prediction Center. Needs internet." }),
    el("div", { id: "space-body" }, "Loading…"),
    el("button", { text: "Refresh", onclick: () => loadSpace(true) })));
}
async function loadSpace(force) {
  const b = document.getElementById("space-body");
  try {
    const d = await api(`/api/spaceweather${force ? "?refresh=1" : ""}`);
    b.textContent = "";
    const kp = d.kp || [];
    const last = kp.length ? kp[kp.length - 1] : null;
    const scales = d.scales || {};
    const names = { R: "Radio blackouts", S: "Solar radiation", G: "Geomagnetic storms" };
    const grid = el("div", { class: "grid" },
      el("div", { class: "card" }, el("div", { class: "small", text: "Planetary Kp (latest)" }),
        el("div", { class: "stat", text: last ? last.kp.toFixed(2) : "n/a" }),
        el("div", { class: "small", text: last ? last.time + " UTC" : "" })),
      el("div", { class: "card" }, el("div", { class: "small", text: "10.7 cm solar flux" }),
        el("div", { class: "stat", text: d.flux ? fmt(d.flux.flux) : "n/a" }),
        el("div", { class: "small", text: d.flux ? String(d.flux.time) : "" })));
    for (const k of ["R", "S", "G"]) if (scales[k])
      grid.append(el("div", { class: "card" }, el("div", { class: "small", text: names[k] }),
        el("div", { class: "stat", text: `${k}${scales[k].scale ?? "?"}` }), el("div", { class: "small", text: scales[k].text || "" })));
    b.append(grid);
    if (kp.length) {
      const bars = el("div", { class: "kpbars" });
      for (const r of kp) bars.append(el("div", { class: "kpbar" + (r.kp >= 7 ? " k7" : r.kp >= 5 ? " k5" : ""), title: `${r.time}: Kp ${r.kp}`, style: `height:${Math.max(3, r.kp / 9 * 100)}%` }));
      b.append(el("div", { class: "card" }, el("div", { class: "small", text: "Kp, last 24 readings (3-hour steps). Kp 5+ = storm, HF often degraded." }), bars));
    }
    for (const e of d.errors || []) b.append(el("div", { class: "warnbox", text: e }));
  } catch (e) { b.textContent = "Could not load: " + e.message; }
}

// ---------- tools & settings ----------
function buildTools() {
  const st = S.info.settings;
  const f = (name, label, value, type = "text") => el("label", {}, label, el("input", { name, value, type }));
  const form = el("div", { class: "form" },
    f("default_gain", "Default gain", st.default_gain), f("default_ppm", "Default PPM", st.default_ppm, "number"),
    f("station_lat", "Station latitude", st.station_lat, "number"), f("station_lon", "Station longitude", st.station_lon, "number"),
    f("port", "Web port (restart needed)", st.port, "number"), f("acars_template", "ACARS command template", st.acars_template));
  form.querySelector("[name=acars_template]").style.minWidth = "380px";
  const unitSel = el("select", { name: "units" }, el("option", { value: "imperial", text: "US (°F, mph, in, inHg)" }), el("option", { value: "metric", text: "Metric (°C, km/h, mm, hPa)" }));
  unitSel.value = st.units || "imperial";
  form.append(el("label", {}, "Units", unitSel));
  if (S.info.desktop) {
    const trayChk = el("input", { type: "checkbox", name: "close_to_tray" });
    trayChk.checked = st.close_to_tray == null ? /windows/i.test(S.info.platform) : st.close_to_tray;
    form.append(el("label", {}, "Closing the window keeps RadioDeck running in the tray", trayChk));
  }
  const nwsChk = el("input", { type: "checkbox", name: "nws_enabled" });
  nwsChk.checked = st.nws_enabled !== false;
  form.append(el("label", {}, "Use NWS forecast and alerts (internet)", nwsChk));
  const logChk = el("input", { type: "checkbox", name: "log_to_disk" });
  logChk.checked = st.log_to_disk;
  form.append(el("label", {}, "Save decodes to data/logs", logChk));
  const msg = el("span", { class: "small" });
  form.append(el("button", { class: "primary", text: "Save settings", onclick: async () => {
    const data = {};
    form.querySelectorAll("input,select").forEach(i => data[i.name] = i.type === "checkbox" ? i.checked : i.value);
    try { const r = await post("/api/settings", data); S.info.settings = r.settings; msg.textContent = "Saved. Reload the page for map/default changes."; }
    catch (e) { msg.textContent = "Error: " + e.message; }
  } }), msg);
  addView("tools", el("section", {}, el("h2", { text: "Tools & settings" }),
    el("p", { class: "desc", text: `${S.info.platform} · Python ${S.info.python}` }),
    el("div", { class: "card" }, el("h3", { text: "Settings" }), form),
    el("div", { class: "card" }, el("h3", { text: "External decoder programs" }), el("div", { id: "tools-body" }))));
}
async function loadTools() {
  const b = document.getElementById("tools-body");
  const list = await api("/api/tools");
  const tb = el("tbody");
  for (const t of list) tb.append(el("tr", {}, el("td", { text: t.found ? "✅" : "❌" }), el("td", { text: t.tool }),
    el("td", { text: t.used_by }), el("td", { class: "msg", text: t.found ? t.path : t.install })));
  b.textContent = "";
  b.append(el("div", { class: "tablewrap" }, el("table", {}, el("thead", {}, el("tr", {},
    el("th", { text: "" }), el("th", { text: "Program" }), el("th", { text: "Used by" }), el("th", { text: "Path / how to install" }))), tb)));
}

// ---------- live stream ----------
function connect() {
  const conn = document.getElementById("conn");
  const es = new EventSource("/api/stream");
  es.onopen = () => { conn.textContent = "live"; conn.className = "badge ok"; };
  es.onerror = () => { conn.textContent = "reconnecting…"; conn.className = "badge bad"; };
  es.onmessage = ev => {
    const msg = JSON.parse(ev.data);
    if (msg.kind === "event") { addEvent(msg.mode, msg); if (msg.mode === "sensors" && S.current === "sensors") scheduleSensorRefresh(); }
    else if (msg.kind === "status") { updateStatus(msg.mode, msg.data); if (msg.mode === "sensors" && S.current === "sensors") scheduleSensorRefresh(300); }
    else if (msg.kind === "log") {
      const lg = document.getElementById(`log-${msg.mode}`);
      if (lg) { lg.append(msg.data + "\n"); if (lg.childNodes.length > 300) lg.firstChild.remove(); lg.scrollTop = lg.scrollHeight; }
    }
  };
}

// ---------- boot ----------
async function boot() {
  S.info = await api("/api/info");
  if (S.info.demo) document.getElementById("demo-badge").classList.remove("hidden");
  try { S.devices = await api("/api/devices"); } catch { S.devices = []; }
  const modes = await api("/api/modes");
  addNav("dashboard", "Dashboard");
  buildDashboard();
  document.getElementById("nav").append(el("div", { class: "sep" }));
  for (const m of modes) {
    S.modes[m.name] = m;
    addNav(m.name, m.title, true);
    buildModeView(m);
    updateStatus(m.name, m.status);
    for (const msg of await api(`/api/modes/${m.name}/recent?limit=200`)) addEvent(m.name, msg, false);
  }
  document.getElementById("nav").append(el("div", { class: "sep" }));
  addNav("weather", "Weather"); buildWeather();
  addNav("space", "Space weather"); buildSpace();
  addNav("tools", "Tools & settings"); buildTools();
  connect();
  const start = location.hash.slice(1);
  show(S.views[start] ? start : "dashboard");
}
boot().catch(e => { document.getElementById("views").textContent = "Failed to start UI: " + e.message; });
