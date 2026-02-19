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

function formatTime(timestamp) {
  const ts = timestamp ? new Date(timestamp * 1000) : new Date();
  return ts.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}

function buildEntriesFromHistory(history) {
  const result = [];
  let prevOffset = null;
  for (const snap of history) {
    if (snap.action === "adjust") {
      result.push({
        time: formatTime(snap.timestamp),
        fromOffset: prevOffset,
        toOffset: snap.offset,
        reasons: (snap.reasons || []).slice(0, 3).join("; "),
      });
    }
    if (snap.offset != null) prevOffset = snap.offset;
  }
  return result.slice(-MAX_ENTRIES).reverse();
}

export function DecisionLog({ latest, history = [] }) {
  const [entries, setEntries] = useState([]);
  const prevOffsetRef = useRef(null);
  const initializedRef = useRef(false);

  // Build initial entries from persisted history
  useEffect(() => {
    if (history.length > 0 && !initializedRef.current) {
      initializedRef.current = true;
      const initial = buildEntriesFromHistory(history);
      setEntries(initial);
      // Set prevOffset to latest history entry
      const last = history[history.length - 1];
      if (last?.offset != null) prevOffsetRef.current = last.offset;
    }
  }, [history]);

  // Append new live entries from WebSocket
  useEffect(() => {
    if (!latest || !initializedRef.current) {
      if (latest?.offset != null) prevOffsetRef.current = latest.offset;
      return;
    }
    if (latest.action !== "adjust") {
      if (latest?.offset != null) prevOffsetRef.current = latest.offset;
      return;
    }

    const fromOffset = prevOffsetRef.current;
    const toOffset = latest.offset;
    const reasons = (latest.reasons || []).slice(0, 3).join("; ");
    prevOffsetRef.current = toOffset;

    setEntries((prev) => {
      const next = [{ time: formatTime(latest.timestamp), fromOffset, toOffset, reasons }, ...prev];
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
