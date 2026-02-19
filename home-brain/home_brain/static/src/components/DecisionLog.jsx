import { h } from "preact";
import { useState, useEffect, useRef } from "preact/hooks";

/**
 * Decision log showing only "adjust" entries with from→to display.
 * Max 20 entries. Format: "14:20  -2.0 → -1.5 °C  \n  reason text"
 */

const MAX_ENTRIES = 20;
// Lucide ArrowRight
const ARROW_RIGHT = "M5 12h14M12 5l7 7-7 7";

function Icon({ d, size = 12 }) {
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
      style="vertical-align: -1px; margin: 0 3px"
    >
      <path d={d} />
    </svg>
  );
}

export function DecisionLog({ latest }) {
  const [entries, setEntries] = useState([]);
  const prevOffsetRef = useRef(null);

  useEffect(() => {
    if (!latest || latest.action !== "adjust") {
      // Track offset even for hold actions
      if (latest?.offset != null) prevOffsetRef.current = latest.offset;
      return;
    }

    const ts = latest.timestamp
      ? new Date(latest.timestamp * 1000)
      : new Date();
    const time = ts.toLocaleTimeString("en-GB", {
      hour: "2-digit",
      minute: "2-digit",
    });

    const fromOffset = prevOffsetRef.current;
    const toOffset = latest.offset;
    const reasons = (latest.reasons || []).slice(0, 3).join("; ");

    prevOffsetRef.current = toOffset;

    setEntries((prev) => {
      const next = [{ time, fromOffset, toOffset, reasons }, ...prev];
      return next.slice(0, MAX_ENTRIES);
    });
  }, [latest]);

  return (
    <section class="card">
      <h2>Decision Log</h2>
      <div class="log-entries">
        {entries.length === 0 ? (
          <div class="empty-msg">No adjustments yet</div>
        ) : (
          entries.map((e, i) => (
            <div class="log-entry" key={i}>
              <div class="log-main">
                <span class="log-time">{e.time}</span>
                <span class="log-offset">
                  {e.fromOffset != null
                    ? `${e.fromOffset >= 0 ? "+" : ""}${e.fromOffset.toFixed(1)}`
                    : "?"}
                  <Icon d={ARROW_RIGHT} />
                  {e.toOffset != null
                    ? `${e.toOffset >= 0 ? "+" : ""}${e.toOffset.toFixed(1)} °C`
                    : "?"}
                </span>
              </div>
              {e.reasons && (
                <div class="log-reasons">{e.reasons}</div>
              )}
            </div>
          ))
        )}
      </div>
    </section>
  );
}
