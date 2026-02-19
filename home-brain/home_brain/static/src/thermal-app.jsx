import { h, Fragment, render } from "preact";
import { useState, useEffect, useRef } from "preact/hooks";
import { tempColor } from "./lib/colors.js";

/**
 * Thermal model page — cooling curves and building resilience.
 * Shows per-room and building-level "power outage" simulation.
 */

// Lucide icon paths
const ARROW_LEFT = "M19 12H5M12 19l-7-7 7-7";
const REFRESH = "M1 4v6h6M23 20v-6h-6M20.49 9A9 9 0 0 0 5.64 5.64L1 10m22 4l-4.64 4.36A9 9 0 0 1 3.51 15";
const THERMOMETER = "M14 14.76V3.5a2.5 2.5 0 0 0-5 0v11.26a4.5 4.5 0 1 0 5 0z";

function Icon({ d, size = 14 }) {
  return (
    <svg
      width={size} height={size} viewBox="0 0 24 24"
      fill="none" stroke="currentColor" stroke-width="2"
      stroke-linecap="round" stroke-linejoin="round"
      style="vertical-align: -2px; margin-right: 4px"
    >
      <path d={d} />
    </svg>
  );
}

// Room-specific colors for chart series
const ROOM_COLORS = [
  "#e87c6c", "#5bb88a", "#64b5f6", "#f0a050",
  "#e8b830", "#e8884c", "#9b8fd8", "#4db6ac",
];

function ThermalApp() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const chartRef = useRef(null);
  const uplotRef = useRef(null);

  const fetchData = () => {
    setLoading(true);
    setError(null);
    fetch("api/thermal")
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then((d) => { setData(d); setLoading(false); })
      .catch((e) => { setError(e.message); setLoading(false); });
  };

  useEffect(fetchData, []);

  // Render uPlot chart when data changes
  useEffect(() => {
    if (!data || !chartRef.current || typeof uPlot === "undefined") return;

    // Destroy previous chart
    if (uplotRef.current) {
      uplotRef.current.destroy();
      uplotRef.current = null;
    }

    const hours = data.building.cooling_curve.length;
    const xs = Array.from({ length: hours }, (_, i) => i);

    // Build series: outdoor forecast, building avg, then each room
    const seriesData = [xs];
    const seriesDefs = [{}]; // x-axis

    // Outdoor forecast
    if (data.outdoor_forecast.length > 0) {
      const padded = Array.from({ length: hours }, (_, i) =>
        i < data.outdoor_forecast.length ? data.outdoor_forecast[i] : null
      );
      seriesData.push(padded);
      seriesDefs.push({
        label: "Outdoor",
        stroke: "#7f8c9b",
        width: 1.5,
        dash: [6, 4],
      });
    }

    // Building average
    if (data.building.cooling_curve.length > 0) {
      seriesData.push(data.building.cooling_curve);
      seriesDefs.push({
        label: "Building avg",
        stroke: "#2c3e50",
        width: 2.5,
      });
    }

    // Per-room curves
    data.rooms.forEach((room, i) => {
      // Pad if room curve is shorter than building
      const padded = Array.from({ length: hours }, (_, j) =>
        j < room.cooling_curve.length ? room.cooling_curve[j] : null
      );
      seriesData.push(padded);
      seriesDefs.push({
        label: room.name,
        stroke: ROOM_COLORS[i % ROOM_COLORS.length],
        width: 1.5,
      });
    });

    const opts = {
      width: chartRef.current.clientWidth,
      height: 380,
      cursor: { drag: { x: false, y: false } },
      legend: { show: true },
      scales: {
        x: { time: false },
        y: {},
      },
      axes: [
        {
          label: "Hours from now",
          values: (u, vals) => vals.map((v) => v + "h"),
          gap: 8,
        },
        {
          label: "Temperature (°C)",
          gap: 8,
        },
      ],
      series: seriesDefs,
      hooks: {
        drawClear: [
          (u) => {
            // Draw comfort band (20-22°C) and 16°C threshold
            const ctx = u.ctx;
            const yScale = u.scales.y;
            const left = u.bbox.left;
            const width = u.bbox.width;

            // Comfort band
            const y22 = u.valToPos(22, "y", true);
            const y20 = u.valToPos(20, "y", true);
            if (y22 != null && y20 != null) {
              ctx.fillStyle = "rgba(91, 184, 138, 0.08)";
              ctx.fillRect(left, y22, width, y20 - y22);
            }

            // 16°C threshold line
            const y16 = u.valToPos(16, "y", true);
            if (y16 != null) {
              ctx.strokeStyle = "rgba(232, 124, 108, 0.4)";
              ctx.lineWidth = 1;
              ctx.setLineDash([4, 4]);
              ctx.beginPath();
              ctx.moveTo(left, y16);
              ctx.lineTo(left + width, y16);
              ctx.stroke();
              ctx.setLineDash([]);

              ctx.fillStyle = "rgba(232, 124, 108, 0.6)";
              ctx.font = "10px -apple-system, sans-serif";
              ctx.fillText("16°C freeze risk", left + 4, y16 - 4);
            }
          },
        ],
      },
    };

    uplotRef.current = new uPlot(opts, seriesData, chartRef.current);

    const onResize = () => {
      if (uplotRef.current && chartRef.current) {
        uplotRef.current.setSize({
          width: chartRef.current.clientWidth,
          height: 380,
        });
      }
    };
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
      if (uplotRef.current) {
        uplotRef.current.destroy();
        uplotRef.current = null;
      }
    };
  }, [data]);

  return (
    <div>
      <header>
        <div class="header-left">
          <a href="./" class="header-link" style="padding-left: 0">
            <Icon d={ARROW_LEFT} size={16} /> Home
          </a>
          <h1>Thermal Model</h1>
        </div>
        <div class="header-right">
          <button class="badge badge-btn" onClick={fetchData} title="Refresh simulation">
            <Icon d={REFRESH} size={12} />
            Refresh
          </button>
        </div>
      </header>

      <main>
        {loading && <div class="card"><p style="text-align: center; color: var(--color-muted)">Loading thermal simulation...</p></div>}
        {error && <div class="card"><p style="text-align: center; color: var(--color-import)">Error: {error}</p></div>}

        {data && (
          <>
            {/* Building summary */}
            <div class="card">
              <h2>Building Resilience</h2>
              <div class="thermal-stats-grid">
                <div class="thermal-stat">
                  <span class="thermal-stat-value">{data.building.avg_temp != null ? data.building.avg_temp + "°C" : "—"}</span>
                  <span class="thermal-stat-label">Current avg</span>
                </div>
                <div class="thermal-stat">
                  <span class="thermal-stat-value">{data.building.hours_to_16c}h</span>
                  <span class="thermal-stat-label">Until 16°C</span>
                </div>
                <div class="thermal-stat">
                  <span class="thermal-stat-value">{data.building.tau_h}h</span>
                  <span class="thermal-stat-label">Time constant</span>
                </div>
                <div class="thermal-stat">
                  <span class="thermal-stat-value">{data.building.heat_loss_w_per_c} W/°C</span>
                  <span class="thermal-stat-label">Heat loss</span>
                </div>
              </div>
            </div>

            {/* Cooling curves chart */}
            <div class="card">
              <h2>Power Outage Simulation (48h)</h2>
              <p style="font-size: 0.82rem; color: var(--color-muted); margin-bottom: 12px">
                Predicted indoor temperatures if heating stops now. Uses real weather forecast.
              </p>
              <div class="chart-container" ref={chartRef}></div>
            </div>

            {/* Per-room resilience cards */}
            <div class="card">
              <h2>Room Resilience</h2>
              <div class="rooms-grid">
                {data.rooms.map((room, i) => (
                  <div
                    class="room-card"
                    key={room.id}
                    style={{
                      borderLeftColor: ROOM_COLORS[i % ROOM_COLORS.length],
                      borderLeftWidth: "3px",
                    }}
                  >
                    <div class="room-name">{room.name}</div>
                    <div class="room-temp" style={{ color: tempColor(room.current_temp, room.comfort_temp) }}>
                      {room.current_temp}<span class="room-temp-unit">°C</span>
                    </div>
                    <div class="room-meta">
                      <span>{room.hours_to_setback}h to {room.setback_temp}°C</span>
                    </div>
                    <div class="room-floor">{room.floor}</div>
                  </div>
                ))}
              </div>
            </div>
          </>
        )}
      </main>
    </div>
  );
}

render(<ThermalApp />, document.getElementById("app"));
