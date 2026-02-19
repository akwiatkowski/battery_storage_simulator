import { h } from "preact";
import { FACTOR_META, factorLabel } from "../lib/factors.js";

/**
 * Modal showing all factor descriptions with icons.
 */
export function FactorHelpModal({ open, onClose }) {
  if (!open) return null;

  return (
    <div class="modal-overlay" onClick={onClose}>
      <div class="modal-card" onClick={(e) => e.stopPropagation()}>
        <div class="modal-header">
          <h3>Impact Factors</h3>
          <button class="modal-close" onClick={onClose}>
            &times;
          </button>
        </div>
        <div class="modal-body">
          {Object.entries(FACTOR_META).map(([key, meta]) => (
            <div class="help-factor" key={key}>
              <div class="help-factor-name">{meta.label}</div>
              <div class="help-factor-text">{meta.help}</div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
