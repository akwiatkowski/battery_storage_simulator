import { h } from "preact";
import { useState } from "preact/hooks";
import { factorLabel } from "../lib/factors.js";
import { FactorHelpModal } from "./FactorHelpModal.jsx";

/**
 * Impact factors with bar chart visualization and help modal.
 * Bars: positive = warm coral, negative = cool blue.
 */
export function FactorList({ factors = [] }) {
  const [helpOpen, setHelpOpen] = useState(false);
  const maxAbs = Math.max(1, ...factors.map((f) => Math.abs(f.offset_contribution)));

  return (
    <section class="card card-factors">
      <div class="card-header-row">
        <h2>Impact Factors</h2>
        <button
          class="help-btn"
          onClick={() => setHelpOpen(true)}
          title="What do these factors mean?"
        >
          ?
        </button>
      </div>
      <div class="factors-list">
        {factors.map((f, i) => {
          const pct = (Math.abs(f.offset_contribution) / maxAbs) * 100;
          const cls = f.offset_contribution >= 0 ? "positive" : "negative";
          return (
            <div class="factor-row" key={i}>
              <span class="factor-name">{factorLabel(f.name)}</span>
              <div class="factor-bar-wrap">
                <div
                  class={`factor-bar ${cls}`}
                  style={{ width: `${pct}%` }}
                />
              </div>
              <span class="factor-value">
                {f.offset_contribution >= 0 ? "+" : ""}
                {f.offset_contribution.toFixed(2)}
              </span>
            </div>
          );
        })}
        {factors.length === 0 && (
          <div class="empty-msg">No factors yet</div>
        )}
      </div>
      <FactorHelpModal open={helpOpen} onClose={() => setHelpOpen(false)} />
    </section>
  );
}
