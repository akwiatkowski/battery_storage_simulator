/* Home Brain Dashboard — WebSocket client + uPlot charts */

(function () {
  "use strict";

  // ── State ──
  let ws = null;
  let reconnectTimer = null;
  let history = [];       // cycle snapshots from /api/history
  let roomNames = {};     // {id: name}
  let offsetChart = null;
  let tempsChart = null;

  // ── Colors ──
  const ROOM_COLORS = [
    "#e87c6c", "#64b5f6", "#5bb88a", "#f0a050",
    "#e8b830", "#e8884c", "#9b8fd8", "#78909c",
  ];

  // ── Init ──
  document.addEventListener("DOMContentLoaded", async () => {
    await loadHistory();
    connectWS();
    loadConfig();
    document.getElementById("config-form").addEventListener("submit", saveConfig);
  });

  // ── REST: load history ──
  async function loadHistory() {
    try {
      const resp = await fetch("/api/history");
      history = await resp.json();
      if (history.length > 0) {
        // Build room name map from first snapshot
        const snap = history[history.length - 1];
        updateUI(snap);
        buildCharts();
      }
    } catch (e) {
      console.warn("Failed to load history:", e);
    }
  }

  // ── WebSocket ──
  function connectWS() {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    ws = new WebSocket(proto + "//" + location.host + "/ws");

    ws.onopen = () => {
      document.getElementById("badge-connection").textContent = "connected";
      document.getElementById("badge-connection").className = "badge badge-ok";
      if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }
    };

    ws.onclose = () => {
      document.getElementById("badge-connection").textContent = "disconnected";
      document.getElementById("badge-connection").className = "badge badge-err";
      scheduleReconnect();
    };

    ws.onerror = () => { ws.close(); };

    ws.onmessage = (evt) => {
      const msg = JSON.parse(evt.data);
      if (msg.type === "cycle") {
        delete msg.type;
        history.push(msg);
        // Trim to 144 entries
        if (history.length > 144) history = history.slice(-144);
        updateUI(msg);
        updateCharts();
      } else if (msg.type === "config_changed") {
        loadConfig();
      }
    };
  }

  function scheduleReconnect() {
    if (!reconnectTimer) {
      reconnectTimer = setTimeout(() => { reconnectTimer = null; connectWS(); }, 5000);
    }
  }

  // ── UI Update ──
  function updateUI(snap) {
    // Header badges
    const dryEl = document.getElementById("badge-dry-run");
    // We show dry_run badge always for now (config-driven, updated on config load)

    document.getElementById("badge-elapsed").textContent = snap.elapsed_s != null
      ? snap.elapsed_s.toFixed(1) + "s" : "—";

    // Offset card
    const offsetVal = document.getElementById("offset-value");
    offsetVal.textContent = snap.offset != null ? (snap.offset >= 0 ? "+" : "") + snap.offset.toFixed(1) + " C" : "—";
    offsetVal.style.color = snap.offset > 0 ? "#e87c6c" : snap.offset < 0 ? "#64b5f6" : "";

    document.getElementById("offset-action").textContent = snap.action || "—";
    document.getElementById("offset-target").textContent =
      snap.target_offset != null ? "target " + snap.target_offset.toFixed(1) : "";

    // Factors
    updateFactors(snap.factors || []);

    // Rooms
    updateRooms(snap);

    // Thermal
    updateThermal(snap);

    // Suggestions
    updateSuggestions(snap.suggestions || []);

    // Decision log
    appendLog(snap);
  }

  // ── Factors ──
  function updateFactors(factors) {
    const el = document.getElementById("factors-list");
    el.innerHTML = "";
    const maxAbs = Math.max(1, ...factors.map(f => Math.abs(f.offset_contribution)));

    for (const f of factors) {
      const pct = Math.abs(f.offset_contribution) / maxAbs * 100;
      const cls = f.offset_contribution >= 0 ? "positive" : "negative";

      const row = document.createElement("div");
      row.className = "factor-row";
      row.innerHTML =
        '<span class="factor-name">' + esc(f.name) + '</span>' +
        '<div class="factor-bar-wrap"><div class="factor-bar ' + cls + '" style="width:' + pct + '%"></div></div>' +
        '<span class="factor-value">' + (f.offset_contribution >= 0 ? "+" : "") + f.offset_contribution.toFixed(1) + '</span>';
      el.appendChild(row);

      const desc = document.createElement("div");
      desc.className = "factor-desc";
      desc.textContent = f.description || "";
      el.appendChild(desc);
    }
  }

  // ── Rooms ──
  function updateRooms(snap) {
    const grid = document.getElementById("rooms-grid");
    grid.innerHTML = "";
    const temps = snap.room_temps || {};
    const hums = snap.room_humidities || {};

    // Get room order from factors or history
    const ids = Object.keys(temps);
    ids.sort();

    for (const id of ids) {
      const temp = temps[id];
      const hum = hums[id];
      const name = roomNames[id] || id;

      const card = document.createElement("div");
      card.className = "room-card";
      // We don't have per-room comfort info in snapshot, use temp coloring
      const tempColor = temp > 22 ? "#e87c6c" : temp < 18 ? "#64b5f6" : "#5bb88a";

      card.innerHTML =
        '<div class="room-name">' + esc(name) + '</div>' +
        '<div class="room-temp" style="color:' + tempColor + '">' + temp.toFixed(1) + '</div>' +
        '<div class="room-meta">' + (hum != null ? hum.toFixed(0) + "%" : "") + '</div>';
      grid.appendChild(card);
    }
  }

  // ── Thermal ──
  function updateThermal(snap) {
    const pct = snap.thermal_charge_pct != null ? snap.thermal_charge_pct : 50;
    document.getElementById("gauge-fill").style.width = Math.min(100, Math.max(0, pct)) + "%";
    document.getElementById("gauge-label").textContent = pct.toFixed(0) + "%";
    document.getElementById("hours-to-16").textContent =
      snap.hours_to_16c != null ? snap.hours_to_16c.toFixed(1) + "h" : "—";
    document.getElementById("inlet-temp").textContent =
      snap.inlet_temp_c != null ? snap.inlet_temp_c.toFixed(1) + " C" : "—";
    document.getElementById("inlet-trend").textContent =
      snap.inlet_trend_c_per_h != null ? snap.inlet_trend_c_per_h.toFixed(2) + " C/h" : "—";
  }

  // ── Suggestions ──
  function updateSuggestions(suggestions) {
    const ul = document.getElementById("suggestions-list");
    const empty = document.getElementById("suggestions-empty");
    ul.innerHTML = "";
    if (suggestions.length === 0) {
      empty.hidden = false;
      return;
    }
    empty.hidden = true;
    for (const s of suggestions) {
      const li = document.createElement("li");
      li.textContent = s;
      ul.appendChild(li);
    }
  }

  // ── Decision Log ──
  const LOG_MAX = 20;
  let logEntries = [];

  function appendLog(snap) {
    const ts = snap.timestamp ? new Date(snap.timestamp * 1000) : new Date();
    const time = ts.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
    const reasons = (snap.reasons || []).slice(0, 3).join("; ");

    logEntries.unshift({ time, action: snap.action, offset: snap.offset, reasons });
    if (logEntries.length > LOG_MAX) logEntries = logEntries.slice(0, LOG_MAX);

    const el = document.getElementById("log-entries");
    el.innerHTML = "";
    for (const e of logEntries) {
      const row = document.createElement("div");
      row.className = "log-entry";
      row.innerHTML =
        '<span class="log-time">' + e.time + '</span>' +
        '<span class="log-action">' + esc(e.action || "") + '</span>' +
        '<span class="log-offset">' + (e.offset != null ? (e.offset >= 0 ? "+" : "") + e.offset.toFixed(1) : "—") + '</span>' +
        '<span>' + esc(e.reasons) + '</span>';
      el.appendChild(row);
    }

    // Update cycle count badge
    document.getElementById("badge-cycle").textContent = "Cycle #" + logEntries.length;
  }

  // ── Charts ──
  function buildCharts() {
    if (history.length < 2) return;
    buildOffsetChart();
    buildTempsChart();
  }

  function updateCharts() {
    if (history.length < 2) {
      if (!offsetChart && !tempsChart) buildCharts();
      return;
    }
    if (offsetChart) {
      const d = offsetChartData();
      offsetChart.setData(d);
    } else {
      buildOffsetChart();
    }
    if (tempsChart) {
      const d = tempsChartData();
      tempsChart.setData(d);
    } else {
      buildTempsChart();
    }
  }

  function offsetChartData() {
    const ts = history.map(h => h.timestamp);
    const offsets = history.map(h => h.offset);
    const prices = history.map(h => h.spot_price);
    return [ts, offsets, prices];
  }

  function buildOffsetChart() {
    const container = document.getElementById("chart-offset");
    container.innerHTML = "";
    const width = container.clientWidth || 600;

    const opts = {
      width,
      height: 180,
      cursor: { show: true },
      scales: {
        x: { time: true },
        y: { auto: true },
        price: { auto: true, side: 1 },
      },
      axes: [
        { stroke: "#7f8c9b", font: "11px system-ui", grid: { stroke: "#e8ecf1" } },
        { stroke: "#7f8c9b", font: "11px system-ui", grid: { stroke: "#e8ecf1" }, label: "Offset (C)" },
        { stroke: "#7f8c9b", font: "11px system-ui", side: 1, scale: "price", label: "PLN/kWh", grid: { show: false } },
      ],
      series: [
        {},
        {
          label: "Offset",
          stroke: "#64b5f6",
          width: 2,
          paths: uPlot.paths.stepped({ align: 1 }),
        },
        {
          label: "Spot Price",
          stroke: "#e8b830",
          width: 1,
          dash: [4, 4],
          scale: "price",
        },
      ],
    };

    offsetChart = new uPlot(opts, offsetChartData(), container);
  }

  function tempsChartData() {
    const ts = history.map(h => h.timestamp);
    // Collect all room IDs
    const allIds = new Set();
    for (const h of history) {
      for (const id of Object.keys(h.room_temps || {})) allIds.add(id);
    }
    const ids = [...allIds].sort();

    // Store names
    if (history.length > 0) {
      for (const id of ids) {
        if (!roomNames[id]) roomNames[id] = id;
      }
    }

    const series = ids.map(id => history.map(h => (h.room_temps || {})[id] ?? null));
    return [ts, ...series];
  }

  function buildTempsChart() {
    const container = document.getElementById("chart-temps");
    container.innerHTML = "";
    const width = container.clientWidth || 600;

    // Get room IDs
    const allIds = new Set();
    for (const h of history) {
      for (const id of Object.keys(h.room_temps || {})) allIds.add(id);
    }
    const ids = [...allIds].sort();

    const seriesOpts = [{}];
    ids.forEach((id, i) => {
      seriesOpts.push({
        label: roomNames[id] || id,
        stroke: ROOM_COLORS[i % ROOM_COLORS.length],
        width: 1.5,
      });
    });

    const opts = {
      width,
      height: 220,
      cursor: { show: true },
      scales: { x: { time: true }, y: { auto: true } },
      axes: [
        { stroke: "#7f8c9b", font: "11px system-ui", grid: { stroke: "#e8ecf1" } },
        { stroke: "#7f8c9b", font: "11px system-ui", grid: { stroke: "#e8ecf1" }, label: "Temp (C)" },
      ],
      series: seriesOpts,
    };

    tempsChart = new uPlot(opts, tempsChartData(), container);
  }

  // Resize charts on window resize
  window.addEventListener("resize", () => {
    const ow = document.getElementById("chart-offset").clientWidth;
    const tw = document.getElementById("chart-temps").clientWidth;
    if (offsetChart && ow > 0) offsetChart.setSize({ width: ow, height: 180 });
    if (tempsChart && tw > 0) tempsChart.setSize({ width: tw, height: 220 });
  });

  // ── Config form ──
  async function loadConfig() {
    try {
      const resp = await fetch("/api/config");
      const cfg = await resp.json();

      document.getElementById("cfg-dry-run").checked = !!cfg.dry_run;
      const dryBadge = document.getElementById("badge-dry-run");
      dryBadge.hidden = !cfg.dry_run;

      const ob = cfg.offset_bounds || {};
      document.getElementById("cfg-offset-min").value = ob.min ?? -4;
      document.getElementById("cfg-offset-max").value = ob.max ?? 4;
      document.getElementById("cfg-max-change").value = ob.max_change_per_cycle ?? 1;
      document.getElementById("cfg-hold-min").value = ob.min_hold_minutes ?? 30;

      const tp = cfg.thermal_params || {};
      document.getElementById("cfg-heat-loss").value = tp.heat_loss_w_per_c ?? 150;
      document.getElementById("cfg-thermal-mass").value = tp.thermal_mass_kwh_per_c ?? 2;

      // Populate room names from config
      for (const r of (cfg.rooms || [])) {
        roomNames[r.id] = r.name;
      }
    } catch (e) {
      console.warn("Failed to load config:", e);
    }
  }

  async function saveConfig(evt) {
    evt.preventDefault();
    const patch = {
      dry_run: document.getElementById("cfg-dry-run").checked,
      offset_bounds: {
        min: parseFloat(document.getElementById("cfg-offset-min").value),
        max: parseFloat(document.getElementById("cfg-offset-max").value),
        max_change_per_cycle: parseFloat(document.getElementById("cfg-max-change").value),
        min_hold_minutes: parseFloat(document.getElementById("cfg-hold-min").value),
      },
      thermal_params: {
        heat_loss_w_per_c: parseFloat(document.getElementById("cfg-heat-loss").value),
        thermal_mass_kwh_per_c: parseFloat(document.getElementById("cfg-thermal-mass").value),
      },
    };

    const status = document.getElementById("config-status");
    try {
      const resp = await fetch("/api/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patch),
      });
      if (resp.ok) {
        status.textContent = "Saved";
        status.style.color = "#5bb88a";
      } else {
        status.textContent = "Error";
        status.style.color = "#e87c6c";
      }
    } catch (e) {
      status.textContent = "Failed";
      status.style.color = "#e87c6c";
    }
    setTimeout(() => { status.textContent = ""; }, 3000);
  }

  // ── Util ──
  function esc(s) {
    const d = document.createElement("div");
    d.textContent = s;
    return d.innerHTML;
  }
})();
