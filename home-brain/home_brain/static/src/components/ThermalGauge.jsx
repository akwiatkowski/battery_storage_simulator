import { h } from "preact";
import { chargeColor } from "../lib/colors.js";

/**
 * Horizontal bar gauge for thermal charge with stats below.
 */
export function ThermalGauge({
  chargePct,
  hoursTo16c,
  inletTempC,
  inletTrendCPerH,
}) {
  const pct = chargePct != null ? Math.min(100, Math.max(0, chargePct)) : 50;
  const color = chargeColor(pct);

  return (
    <section class="card card-thermal">
      <h2>Thermal Charge</h2>
      <div class="thermal-gauge">
        <div class="gauge-bar">
          <div
            class="gauge-fill"
            style={{ width: `${pct}%`, background: color }}
          />
        </div>
        <div class="gauge-label">{pct.toFixed(0)}%</div>
      </div>
      <div class="thermal-stats">
        <div>
          <span class="label">Hours to 16 °C</span>
          <span>{hoursTo16c != null ? `${hoursTo16c.toFixed(1)} h` : "—"}</span>
        </div>
        <div>
          <span class="label">Inlet temp</span>
          <span>
            {inletTempC != null ? `${inletTempC.toFixed(1)} °C` : "—"}
          </span>
        </div>
        <div>
          <span class="label">Inlet trend</span>
          <span>
            {inletTrendCPerH != null
              ? `${inletTrendCPerH >= 0 ? "+" : ""}${inletTrendCPerH.toFixed(2)} °C/h`
              : "—"}
          </span>
        </div>
      </div>
    </section>
  );
}
