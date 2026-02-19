import { h } from "preact";

/**
 * Header bar with title, simulation badge, cycle count, elapsed time, WS connection.
 * Lucide icons inlined as SVG paths for zero-dependency.
 */

function Icon({ d, size = 14, className = "" }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      stroke-width="2"
      stroke-linecap="round"
      stroke-linejoin="round"
      class={className}
      style="vertical-align: -2px; margin-right: 3px"
    >
      <path d={d} />
    </svg>
  );
}

// Lucide icon paths
const EYE = "M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z";
const TIMER = "M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83";
const WIFI = "M5 12.55a11 11 0 0 1 14.08 0M1.42 9a16 16 0 0 1 21.16 0M8.53 16.11a6 6 0 0 1 6.95 0M12 20h.01";
const WIFI_OFF = "M1 1l22 22M16.72 11.06A10.94 10.94 0 0 1 19 12.55M5 12.55a10.94 10.94 0 0 1 5.17-2.39M10.71 5.05A16 16 0 0 1 22.56 9M1.42 9a15.91 15.91 0 0 1 4.7-2.88M8.53 16.11a6 6 0 0 1 6.95 0M12 20h.01";
const HASH = "M4 9h16M4 15h16M10 3L8 21M16 3l-2 18";
const PLAY = "M5 3l14 9-14 9V3z";

function formatNumber(n) {
  return n != null ? n.toLocaleString() : "—";
}

export function Header({ dryRun, cycleCount, elapsedS, connected }) {
  const triggerCycle = () => {
    fetch("api/trigger-cycle", { method: "POST" })
      .catch(() => {});
  };

  return (
    <header>
      <div class="header-left">
        <h1>Home Brain</h1>
        <a href="thermal" class="header-link">Thermal</a>
      </div>
      <div class="header-right">
        {dryRun && (
          <span class="badge badge-warn">
            <Icon d={EYE} size={12} />
            Simulation
          </span>
        )}
        {!dryRun && (
          <button class="badge badge-btn" onClick={triggerCycle} title="Run cycle now">
            <Icon d={PLAY} size={12} />
            Run Cycle
          </button>
        )}
        <span class="badge">
          <Icon d={HASH} size={12} />
          {formatNumber(cycleCount)}
        </span>
        <span class="badge">
          <Icon d={TIMER} size={12} />
          {elapsedS != null ? `${elapsedS.toFixed(1)}s` : "—"}
        </span>
        <span class={`badge ${connected ? "badge-ok" : "badge-err"}`}>
          <Icon d={connected ? WIFI : WIFI_OFF} size={12} />
          {connected ? "connected" : "disconnected"}
        </span>
      </div>
    </header>
  );
}
