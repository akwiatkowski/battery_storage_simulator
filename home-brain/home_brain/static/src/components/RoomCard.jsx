import { h } from "preact";
import { tempColor, humidityColor, tempBgTint } from "../lib/colors.js";

/**
 * Single room card: name, temperature (gradient-colored), humidity, comfort indicator.
 */

// Lucide Check (simplified)
const CHECK = "M20 6L9 17l-5-5";
// Lucide Moon (simplified)
const MOON = "M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z";

function SmallIcon({ d, color, size = 14 }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={color}
      stroke-width="2.5"
      stroke-linecap="round"
      stroke-linejoin="round"
      style="vertical-align: -2px"
    >
      <path d={d} />
    </svg>
  );
}

export function RoomCard({ id, temp, humidity, info = {} }) {
  const { name, floor, comfort_temp, in_comfort } = info;
  const displayName = name || id;
  const comfortTarget = comfort_temp || 21;
  const tColor = temp != null ? tempColor(temp, comfortTarget) : "var(--color-muted)";
  const bgTint = temp != null ? tempBgTint(temp, comfortTarget) : "transparent";
  const hColor = humidity != null ? humidityColor(humidity) : "var(--color-muted)";

  return (
    <div class="room-card" style={{ background: bgTint }}>
      <div class="room-name">{displayName}</div>
      <div class="room-temp" style={{ color: tColor }}>
        {temp != null ? temp.toFixed(1) : "—"}
        <span class="room-temp-unit">°C</span>
      </div>
      <div class="room-meta">
        {humidity != null && (
          <span style={{ color: hColor }}>{humidity.toFixed(0)}%</span>
        )}
        <span class="room-comfort-icon">
          {in_comfort ? (
            <SmallIcon d={CHECK} color="#5bb88a" />
          ) : (
            <SmallIcon d={MOON} color="#9e9e9e" />
          )}
        </span>
      </div>
      {floor && <div class="room-floor">{floor}</div>}
    </div>
  );
}
