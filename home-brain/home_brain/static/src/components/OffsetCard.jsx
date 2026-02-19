import { h } from "preact";
import { lerpColor } from "../lib/colors.js";

/**
 * Large offset display with gradient color (blue→red) and action label.
 */

function offsetColor(val) {
  if (val == null || val === 0) return "var(--color-muted)";
  const BLUE = "#64b5f6";
  const GREEN = "#5bb88a";
  const RED = "#e87c6c";
  if (val < 0) {
    const t = Math.min(1, Math.abs(val) / 4);
    return lerpColor(GREEN, BLUE, t);
  }
  const t = Math.min(1, val / 4);
  return lerpColor(GREEN, RED, t);
}

export function OffsetCard({ offset, targetOffset, action }) {
  const display =
    offset != null ? `${offset >= 0 ? "+" : ""}${offset.toFixed(1)}` : "—";

  const color = offsetColor(offset);

  return (
    <section class="card card-offset">
      <h2>Offset</h2>
      <div class="offset-value" style={{ color }}>
        {display}
        <span class="offset-unit">°C</span>
      </div>
      <div class={`offset-action ${action === "adjust" ? "action-adjust" : ""}`}>
        {action || "—"}
      </div>
      {targetOffset != null && (
        <div class="offset-target">
          target {targetOffset >= 0 ? "+" : ""}
          {targetOffset.toFixed(1)} °C
        </div>
      )}
    </section>
  );
}
