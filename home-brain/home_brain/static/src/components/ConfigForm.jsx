import { h } from "preact";
import { useState, useEffect } from "preact/hooks";

/**
 * Configuration form with sections: General, Offset Bounds, Thermal Parameters, Rooms.
 * Thermal params are disabled (estimated from data).
 */

// Lucide icon paths
const SETTINGS = "M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z";
const SLIDERS = "M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6";
const FLAME = "M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.072-2.143-.224-4.054 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.153.433-2.294 1-3a2.5 2.5 0 0 0 2.5 2.5z";
const HOME = "M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z M9 22V12h6v10";

function Icon({ d, size = 16 }) {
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
      style="vertical-align: -3px; margin-right: 6px"
    >
      <path d={d} />
    </svg>
  );
}

const WEEKDAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function describeSlots(slots) {
  if (!slots || slots.length === 0) return "No schedule";
  return slots
    .map((s) => {
      const days =
        s.days && s.days.length < 7
          ? s.days.map((d) => WEEKDAY_NAMES[d]).join(", ")
          : "Daily";
      return `${s.start_hour}:00–${s.end_hour}:00 (${days})`;
    })
    .join("; ");
}

export function ConfigForm() {
  const [config, setConfig] = useState(null);
  const [rooms, setRooms] = useState([]);
  const [status, setStatus] = useState("");
  const [form, setForm] = useState({
    dry_run: true,
    offset_min: -4,
    offset_max: 4,
    max_change: 1,
    hold_min: 30,
    heat_loss: 150,
    thermal_mass: 2,
  });

  useEffect(() => {
    Promise.all([
      fetch("api/config").then((r) => r.json()),
      fetch("api/rooms").then((r) => r.json()),
    ])
      .then(([cfg, rm]) => {
        setConfig(cfg);
        setRooms(Array.isArray(rm) ? rm : []);
        const ob = cfg.offset_bounds || {};
        const tp = cfg.thermal_params || {};
        setForm({
          dry_run: !!cfg.dry_run,
          offset_min: ob.min ?? -4,
          offset_max: ob.max ?? 4,
          max_change: ob.max_change_per_cycle ?? 1,
          hold_min: ob.min_hold_minutes ?? 30,
          heat_loss: tp.heat_loss_w_per_c ?? 150,
          thermal_mass: tp.thermal_mass_kwh_per_c ?? 2,
        });
      })
      .catch(() => {});
  }, []);

  const onSubmit = async (e) => {
    e.preventDefault();
    const patch = {
      dry_run: form.dry_run,
      offset_bounds: {
        min: parseFloat(form.offset_min),
        max: parseFloat(form.offset_max),
        max_change_per_cycle: parseFloat(form.max_change),
        min_hold_minutes: parseFloat(form.hold_min),
      },
    };
    try {
      const resp = await fetch("api/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patch),
      });
      setStatus(resp.ok ? "saved" : "error");
    } catch {
      setStatus("error");
    }
    setTimeout(() => setStatus(""), 3000);
  };

  const update = (key, val) => setForm((f) => ({ ...f, [key]: val }));

  if (!config) {
    return (
      <main>
        <div class="card empty-msg">Loading configuration...</div>
      </main>
    );
  }

  return (
    <main>
      <form onSubmit={onSubmit}>
        {/* General */}
        <section class="card config-section">
          <h2>
            <Icon d={SETTINGS} />
            General
          </h2>
          <div class="config-grid">
            <label class="checkbox-label">
              <input
                type="checkbox"
                checked={form.dry_run}
                onChange={(e) => update("dry_run", e.target.checked)}
              />
              Simulation Mode
            </label>
            <label>
              Cycle interval
              <input
                type="text"
                value={`${config.cycle_interval_minutes || 10} min`}
                disabled
              />
            </label>
          </div>
        </section>

        {/* Offset Bounds */}
        <section class="card config-section">
          <h2>
            <Icon d={SLIDERS} />
            Offset Bounds
          </h2>
          <div class="config-grid">
            <label>
              Min offset (°C)
              <input
                type="number"
                step="0.5"
                min="-10"
                max="0"
                value={form.offset_min}
                onInput={(e) => update("offset_min", e.target.value)}
              />
            </label>
            <label>
              Max offset (°C)
              <input
                type="number"
                step="0.5"
                min="0"
                max="10"
                value={form.offset_max}
                onInput={(e) => update("offset_max", e.target.value)}
              />
            </label>
            <label>
              Max change/cycle (°C)
              <input
                type="number"
                step="0.1"
                min="0.1"
                max="4"
                value={form.max_change}
                onInput={(e) => update("max_change", e.target.value)}
              />
            </label>
            <label>
              Hold minimum (min)
              <input
                type="number"
                step="5"
                min="0"
                max="120"
                value={form.hold_min}
                onInput={(e) => update("hold_min", e.target.value)}
              />
            </label>
          </div>
        </section>

        {/* Thermal Parameters */}
        <section class="card config-section">
          <h2>
            <Icon d={FLAME} />
            Thermal Parameters
          </h2>
          <p class="config-help">
            Estimated from sensor data. Run{" "}
            <code>make estimate-thermal</code> to recalculate.
          </p>
          <div class="config-grid">
            <label>
              Heat loss (W/°C)
              <input type="number" value={form.heat_loss} disabled />
            </label>
            <label>
              Thermal mass (kWh/°C)
              <input type="number" value={form.thermal_mass} disabled />
            </label>
          </div>
        </section>

        {/* Save button */}
        <div class="config-actions">
          <button type="submit" class="btn">
            Save
          </button>
          {status && (
            <span
              class={`config-status ${status === "saved" ? "status-ok" : "status-err"}`}
            >
              {status === "saved" ? "Saved" : "Error saving"}
            </span>
          )}
        </div>
      </form>

      {/* Rooms (read-only) */}
      <section class="card config-section">
        <h2>
          <Icon d={HOME} />
          Rooms
        </h2>
        {rooms.length === 0 ? (
          <div class="empty-msg">No rooms configured</div>
        ) : (
          <div class="rooms-table-wrap">
            <table class="rooms-table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Floor</th>
                  <th>Temp sensor</th>
                  <th>Comfort</th>
                  <th>Setback</th>
                  <th>Schedule</th>
                </tr>
              </thead>
              <tbody>
                {rooms.map((r) => (
                  <tr key={r.id}>
                    <td>{r.name}</td>
                    <td>
                      <span class="floor-badge">{r.floor}</span>
                    </td>
                    <td class="mono">{r.temp_entity}</td>
                    <td>{r.comfort_temp} °C</td>
                    <td>{r.setback_temp} °C</td>
                    <td class="schedule-cell">{describeSlots(r.comfort_slots)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </main>
  );
}
