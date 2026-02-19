/**
 * Gradient color functions for temperature, humidity, and charge visualization.
 * Colors are relative to each room's comfort target, not absolute values.
 */

/** Linearly interpolate between two hex colors. t in [0, 1]. */
export function lerpColor(a, b, t) {
  const ar = parseInt(a.slice(1, 3), 16),
    ag = parseInt(a.slice(3, 5), 16),
    ab = parseInt(a.slice(5, 7), 16);
  const br = parseInt(b.slice(1, 3), 16),
    bg = parseInt(b.slice(3, 5), 16),
    bb = parseInt(b.slice(5, 7), 16);
  const r = Math.round(ar + (br - ar) * t);
  const g = Math.round(ag + (bg - ag) * t);
  const bl = Math.round(ab + (bb - ab) * t);
  return `#${r.toString(16).padStart(2, "0")}${g.toString(16).padStart(2, "0")}${bl.toString(16).padStart(2, "0")}`;
}

/** Temperature color relative to room's comfort target.
 *  Below comfort-2: blue, at comfort: green, above comfort+2: red */
export function tempColor(temp, comfortTemp = 21) {
  const BLUE = "#64b5f6";
  const GREEN = "#5bb88a";
  const RED = "#e87c6c";
  const diff = temp - comfortTemp;
  if (diff <= -2) return BLUE;
  if (diff >= 2) return RED;
  if (diff < 0) return lerpColor(BLUE, GREEN, (diff + 2) / 2);
  return lerpColor(GREEN, RED, diff / 2);
}

/** Humidity color: 40-60% green, edges amber/red */
export function humidityColor(hum) {
  const GREEN = "#5bb88a";
  const AMBER = "#f0a050";
  const RED = "#e87c6c";
  if (hum >= 40 && hum <= 60) return GREEN;
  if (hum < 40) {
    const t = Math.max(0, (40 - hum) / 20);
    return lerpColor(GREEN, AMBER, t);
  }
  // hum > 60
  const t = Math.min(1, (hum - 60) / 20);
  return lerpColor(GREEN, RED, t);
}

/** Thermal charge color: blue (low) → green (good) → red (overcharged) */
export function chargeColor(pct) {
  const BLUE = "#64b5f6";
  const GREEN = "#5bb88a";
  const RED = "#e87c6c";
  if (pct <= 30) return lerpColor(BLUE, GREEN, pct / 30);
  if (pct <= 80) return GREEN;
  return lerpColor(GREEN, RED, (pct - 80) / 20);
}

/** Subtle background tint for room cards based on temp vs comfort */
export function tempBgTint(temp, comfortTemp = 21) {
  const c = tempColor(temp, comfortTemp);
  // Return with low opacity for subtle background
  const r = parseInt(c.slice(1, 3), 16);
  const g = parseInt(c.slice(3, 5), 16);
  const b = parseInt(c.slice(5, 7), 16);
  return `rgba(${r}, ${g}, ${b}, 0.08)`;
}
