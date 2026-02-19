import { h } from "preact";

/**
 * Suggestions list with warning icons. Empty state shows "All good".
 */

// Lucide AlertTriangle path
const ALERT = "M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0zM12 9v4M12 17h.01";
// Lucide CheckCircle path
const CHECK_CIRCLE = "M22 11.08V12a10 10 0 1 1-5.93-9.14M22 4L12 14.01l-3-3";

function Icon({ d, color, size = 16 }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={color}
      stroke-width="2"
      stroke-linecap="round"
      stroke-linejoin="round"
      style="vertical-align: -3px; margin-right: 6px; flex-shrink: 0"
    >
      <path d={d} />
    </svg>
  );
}

export function Suggestions({ suggestions = [] }) {
  return (
    <section class="card card-suggestions">
      <h2>Suggestions</h2>
      {suggestions.length === 0 ? (
        <div class="empty-msg">
          <Icon d={CHECK_CIRCLE} color="#5bb88a" />
          All good
        </div>
      ) : (
        <ul>
          {suggestions.map((s, i) => (
            <li key={i}>
              <Icon d={ALERT} color="#f0a050" />
              {s}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
