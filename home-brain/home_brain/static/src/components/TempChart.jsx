import { h } from "preact";
import { useRef, useEffect } from "preact/hooks";
import { COMFORT_BAND } from "../lib/comfort.js";

/**
 * uPlot multiline chart with one series per room + comfort reference band.
 */

const ROOM_COLORS = [
  "#e87c6c", "#64b5f6", "#5bb88a", "#f0a050",
  "#e8b830", "#e8884c", "#9b8fd8", "#78909c",
];

export function TempChart({ history = [], roomInfo = {} }) {
  const containerRef = useRef(null);
  const chartRef = useRef(null);

  useEffect(() => {
    if (!containerRef.current || history.length < 2 || typeof uPlot === "undefined") return;

    const { data, ids } = buildData(history);
    const width = containerRef.current.clientWidth || 600;

    // Rebuild chart if room count changed
    const prevSeries = chartRef.current?.series?.length || 0;
    if (chartRef.current && prevSeries === data.length) {
      chartRef.current.setData(data);
      return;
    }

    if (chartRef.current) {
      chartRef.current.destroy();
      chartRef.current = null;
    }

    const seriesOpts = [{}];
    ids.forEach((id, i) => {
      const name = roomInfo[id]?.name || id;
      seriesOpts.push({
        label: name,
        stroke: ROOM_COLORS[i % ROOM_COLORS.length],
        width: 1.5,
      });
    });

    const opts = {
      width,
      height: 240,
      cursor: { show: true },
      scales: { x: { time: true }, y: { auto: true } },
      axes: [
        {
          stroke: "#7f8c9b",
          font: "11px system-ui",
          grid: { stroke: "#e8ecf1", width: 1 },
        },
        {
          stroke: "#7f8c9b",
          font: "11px system-ui",
          grid: { stroke: "#e8ecf1", width: 1 },
          label: "°C",
          size: 50,
        },
      ],
      series: seriesOpts,
      hooks: {
        drawClear: [
          (u) => {
            const ctx = u.ctx;
            const { min, max } = COMFORT_BAND;
            const yMin = u.valToPos(max, "y", true);
            const yMax = u.valToPos(min, "y", true);
            const xLeft = u.valToPos(u.scales.x.min, "x", true);
            const xRight = u.valToPos(u.scales.x.max, "x", true);
            ctx.save();
            ctx.fillStyle = "rgba(91, 184, 138, 0.08)";
            ctx.fillRect(xLeft, yMin, xRight - xLeft, yMax - yMin);
            ctx.restore();
          },
        ],
      },
    };

    containerRef.current.innerHTML = "";
    chartRef.current = new uPlot(opts, data, containerRef.current);
  }, [history, roomInfo]);

  useEffect(() => {
    const onResize = () => {
      if (chartRef.current && containerRef.current) {
        const w = containerRef.current.clientWidth;
        if (w > 0) chartRef.current.setSize({ width: w, height: 240 });
      }
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  return (
    <section class="card">
      <h2>Room Temperatures (24h)</h2>
      <div ref={containerRef} class="chart-container" />
    </section>
  );
}

function buildData(history) {
  const ts = history.map((h) => h.timestamp);
  const allIds = new Set();
  for (const h of history) {
    for (const id of Object.keys(h.room_temps || {})) allIds.add(id);
  }
  const ids = [...allIds].sort();
  const series = ids.map((id) =>
    history.map((h) => (h.room_temps || {})[id] ?? null)
  );
  return { data: [ts, ...series], ids };
}
