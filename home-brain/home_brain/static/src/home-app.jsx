import { h, render } from "preact";

/**
 * Landing page with big square navigation buttons.
 * Each button has a unique hover color accent.
 */

// Lucide icon SVG paths
const ICONS = {
  // Sliders icon — control panel
  control: "M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6",
  // Thermometer icon — thermal model
  thermal: "M14 14.76V3.5a2.5 2.5 0 0 0-5 0v11.26a4.5 4.5 0 1 0 5 0z",
  // Settings/gear icon
  config: "M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z",
};

function NavButton({ href, icon, label, description, colorClass }) {
  return (
    <a href={href} class={`nav-btn ${colorClass}`}>
      <div class="nav-btn-icon">
        <svg
          width="48"
          height="48"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.5"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <path d={icon} />
        </svg>
      </div>
      <div class="nav-btn-label">{label}</div>
      <div class="nav-btn-desc">{description}</div>
    </a>
  );
}

function HomeApp() {
  return (
    <div class="home-page">
      <div class="home-header">
        <h1>Home Brain</h1>
        <p class="home-subtitle">Intelligent heating curve controller</p>
      </div>
      <div class="nav-grid">
        <NavButton
          href="control"
          icon={ICONS.control}
          label="Control"
          description="Live offset, rooms, charts"
          colorClass="nav-btn-blue"
        />
        <NavButton
          href="thermal"
          icon={ICONS.thermal}
          label="Thermal"
          description="Cooling curves, resilience"
          colorClass="nav-btn-orange"
        />
        <NavButton
          href="config"
          icon={ICONS.config}
          label="Config"
          description="Rooms, bounds, parameters"
          colorClass="nav-btn-green"
        />
      </div>
    </div>
  );
}

render(<HomeApp />, document.getElementById("app"));
