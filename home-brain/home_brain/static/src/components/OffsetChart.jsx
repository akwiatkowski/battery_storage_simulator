import { h } from "preact";
import { useRef, useEffect } from "preact/hooks";

/**
 * uPlot step chart for offset history (single y-axis, °C).
 * Series: offset (step, blue) + avg deviation from comfort (dashed, coral).
 */
export function OffsetChart({ history = [] }) {
  const containerRef = useRef(null);
  const chartRef = useRef(null);

  useEffect(() => {
    if (!containerRef.current || history.length < 2 || typeof uPlot === "undefined") return;

    const data = buildData(history);
    const width = containerRef.current.clientWidth || 600;

    if (chartRef.current) {
      chartRef.current.setData(data);
      return;
    }

    const opts = {
      width,
      height: 200,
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
      series: [
        {},
        {
          label: "Offset",
          stroke: "#64b5f6",
          width: 2,
          paths: uPlot.paths.stepped({ align: 1 }),
        },
        {
          label: "Comfort deviation",
          stroke: "#e87c6c",
          width: 1.5,
          dash: [5, 3],
        },
      ],
    };

    containerRef.current.innerHTML = "";
    chartRef.current = new uPlot(opts, data, containerRef.current);
  }, [history]);

  // Resize handler
  useEffect(() => {
    const onResize = () => {
      if (chartRef.current && containerRef.current) {
        const w = containerRef.current.clientWidth;
        if (w > 0) chartRef.current.setSize({ width: w, height: 200 });
      }
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  return (
    <section class="card">
      <h2>Offset History (24h)</h2>
      <div ref={containerRef} class="chart-container" />
    </section>
  );
}

function buildData(history) {
  const ts = history.map((h) => h.timestamp);
  const offsets = history.map((h) => h.offset);

  // Avg room temp minus avg comfort target (deviation from ideal)
  const deviations = history.map((h) => {
    const ri = h.room_info || {};
    const temps = h.room_temps || {};
    const ids = Object.keys(temps);
    if (ids.length === 0) return null;
    let sumDev = 0;
    let count = 0;
    for (const id of ids) {
      const t = temps[id];
      const comfort = ri[id]?.comfort_temp || 21;
      if (t != null) {
        sumDev += t - comfort;
        count++;
      }
    }
    return count > 0 ? sumDev / count : null;
  });

  return [ts, offsets, deviations];
}
