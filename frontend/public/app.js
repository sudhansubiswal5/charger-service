// Read-only operations UI. Everything comes from the API over HTTP; the
// page itself holds no data and does no business logic beyond adding up
// the session list for the dashboard totals.

// Where the API lives. serve.py sets this from $API_URL.
const API = (window.API_URL || "http://localhost:8000").replace(/\/$/, "");

// Chosen "at" as an ISO string, or "" for "latest event ingested".
let chosenAt = "";

// ---------- helpers ----------

async function getJSON(path) {
  const response = await fetch(API + path);
  if (!response.ok) throw new Error(`${path} returned HTTP ${response.status}`);
  return response.json();
}

// Escape text before putting it into HTML (IDs come from charger data).
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// "2026-11-02T08:26:54Z" -> "2026-11-02 08:26:54 UTC"
function fmtTime(iso) {
  return iso ? esc(iso.replace("T", " ").replace(/(\.\d+)?Z$/, "") + " UTC") : "—";
}

function fmtWh(wh) {
  return wh === null || wh === undefined ? "—" : wh.toLocaleString("en-IN") + " Wh";
}

function fmtKWh(wh) {
  return (wh / 1000).toLocaleString("en-IN", { maximumFractionDigits: 2 }) + " kWh";
}

// GET /chargers with or without ?at=. encodeURIComponent turns "+" into %2B.
function chargersPath() {
  return chosenAt ? `/chargers?at=${encodeURIComponent(chosenAt)}` : "/chargers";
}

function badge(status) {
  return `<span class="badge ${esc(status)}">${esc(status.replace("_", " "))}</span>`;
}

// ---------- pages ----------

async function renderDashboard() {
  const [chargerData, sessionData] = await Promise.all([getJSON(chargersPath()), getJSON("/sessions")]);
  showAt(chargerData.at);

  const chargers = chargerData.chargers;
  const offline = chargers.filter((c) => c.status === "offline");
  const sessions = sessionData.sessions;

  // Missing-start sessions are counted separately and left out of the totals.
  const sum = (status) => sessions.filter((s) => s.status === status).reduce((total, s) => total + s.energy_wh, 0);
  const count = (status) => sessions.filter((s) => s.status === status).length;

  return `
    <div class="cards">
      <div class="card"><div class="label">Online chargers</div><div class="value">${chargers.length - offline.length}</div></div>
      <div class="card ${offline.length ? "bad" : ""}"><div class="label">Offline chargers</div><div class="value">${offline.length}</div></div>
      <div class="card"><div class="label">Energy, completed sessions</div><div class="value">${fmtKWh(sum("completed"))}</div><div class="sub">${count("completed")} sessions</div></div>
      <div class="card"><div class="label">Energy, in-progress sessions</div><div class="value">${fmtKWh(sum("in_progress"))}</div><div class="sub">${count("in_progress")} sessions</div></div>
      <div class="card ${count("missing_start") ? "bad" : ""}"><div class="label">Sessions with missing start</div><div class="value">${count("missing_start")}</div><div class="sub">not included in totals</div></div>
    </div>
    <h2>Offline chargers at this time</h2>
    ${offline.length ? chargerTable(offline) : '<p class="muted">Every known charger is online.</p>'}
  `;
}

function chargerTable(chargers) {
  const rows = chargers
    .map(
      (c) => `<tr class="${esc(c.status)}">
        <td>${esc(c.charger_id)}</td><td>${badge(c.status)}</td>
        <td>${fmtTime(c.last_heartbeat)}</td><td>${fmtTime(c.first_seen)}</td></tr>`
    )
    .join("");
  return `<table><thead><tr><th>Charger</th><th>Status</th><th>Last heartbeat</th><th>First seen</th></tr></thead><tbody>${rows}</tbody></table>`;
}

async function renderChargers() {
  const data = await getJSON(chargersPath());
  showAt(data.at);
  const offline = data.chargers.filter((c) => c.status === "offline").length;
  const onlyOffline = document.getElementById("only-offline")?.checked ?? false;
  const shown = onlyOffline ? data.chargers.filter((c) => c.status === "offline") : data.chargers;
  return `
    <div class="filters">
      <span>${data.chargers.length} chargers, <strong>${offline} offline</strong></span>
      <label><input type="checkbox" id="only-offline" ${onlyOffline ? "checked" : ""}> Offline only</label>
    </div>
    ${shown.length ? chargerTable(shown) : '<p class="muted">No chargers.</p>'}
  `;
}

async function renderSessions() {
  const data = await getJSON("/sessions");
  showAt(null);
  const filter = document.getElementById("status-filter")?.value ?? "";
  const shown = filter ? data.sessions.filter((s) => s.status === filter) : data.sessions;
  const rows = shown
    .map(
      (s) => `<tr><td>${esc(s.session_id)}</td><td>${esc(s.charger_id)}</td>
        <td>${badge(s.status)}</td><td class="num">${fmtWh(s.energy_wh)}</td></tr>`
    )
    .join("");
  const option = (value, label) => `<option value="${value}" ${filter === value ? "selected" : ""}>${label}</option>`;
  return `
    <div class="filters">
      <span>${data.sessions.length} sessions</span>
      <label>Status
        <select id="status-filter">
          ${option("", "All")}${option("completed", "Completed")}${option("in_progress", "In progress")}${option("missing_start", "Missing start")}
        </select>
      </label>
    </div>
    <table><thead><tr><th>Session</th><th>Charger</th><th>Status</th><th class="num">Energy</th></tr></thead><tbody>${rows}</tbody></table>
  `;
}

// ---------- wiring ----------

const PAGES = { dashboard: renderDashboard, chargers: renderChargers, sessions: renderSessions };

function currentPage() {
  const name = location.hash.replace("#/", "");
  return PAGES[name] ? name : "dashboard";
}

// Show which instant the charger status is for (the API echoes it back).
function showAt(iso) {
  // The Sessions page has no "at", so hide the control there entirely.
  document.getElementById("at-toolbar").style.display = iso === null ? "none" : "flex";
  document.getElementById("at-shown").textContent = iso ? `Showing status at ${iso.replace("T", " ").replace("Z", " UTC")}${chosenAt ? "" : " (latest event)"}` : "";
}

async function render() {
  const page = currentPage();
  document.querySelectorAll("nav a").forEach((a) => a.classList.toggle("active", a.dataset.page === page));
  const errorBox = document.getElementById("error");
  try {
    document.getElementById("content").innerHTML = await PAGES[page]();
    errorBox.hidden = true;
  } catch (err) {
    errorBox.hidden = false;
    errorBox.textContent = `Can't load data from the API at ${API}: ${err.message}`;
  }
}

// The picker is read as UTC, to match every time shown on the page.
// datetime-local gives "YYYY-MM-DDTHH:MM" or "...:SS" with no offset, so we
// add the seconds if missing and a "Z" to say it's UTC.
document.getElementById("at-apply").addEventListener("click", () => {
  const value = document.getElementById("at-input").value;
  chosenAt = value ? (value.length === 16 ? value + ":00" : value) + "Z" : "";
  render();
});
document.getElementById("at-latest").addEventListener("click", () => {
  document.getElementById("at-input").value = "";
  chosenAt = "";
  render();
});
document.getElementById("refresh").addEventListener("click", render);
// Filters live inside the page content, so listen at the container.
document.getElementById("content").addEventListener("change", (e) => {
  if (e.target.id === "only-offline" || e.target.id === "status-filter") render();
});
window.addEventListener("hashchange", render);
render();
