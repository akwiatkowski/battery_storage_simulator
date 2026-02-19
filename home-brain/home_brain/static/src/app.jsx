import { h, render } from "preact";
import { useState, useEffect } from "preact/hooks";
import { useWebSocket } from "./hooks/useWebSocket.js";
import { useHistory } from "./hooks/useHistory.js";
import { Header } from "./components/Header.jsx";
import { OffsetCard } from "./components/OffsetCard.jsx";
import { FactorList } from "./components/FactorList.jsx";
import { RoomGrid } from "./components/RoomGrid.jsx";
import { OffsetChart } from "./components/OffsetChart.jsx";
import { TempChart } from "./components/TempChart.jsx";
import { ThermalGauge } from "./components/ThermalGauge.jsx";
import { Suggestions } from "./components/Suggestions.jsx";
import { DecisionLog } from "./components/DecisionLog.jsx";

function App() {
  const { message, connected } = useWebSocket();
  const { history, latest } = useHistory(message);
  const [dryRun, setDryRun] = useState(false);

  // Load config on mount to get dry_run state and room names
  useEffect(() => {
    fetch("api/config")
      .then((r) => r.json())
      .then((cfg) => {
        setDryRun(!!cfg.dry_run);
      })
      .catch(() => {});
  }, []);

  // Handle config_changed messages
  useEffect(() => {
    if (message?.type === "config_changed") {
      fetch("api/config")
        .then((r) => r.json())
        .then((cfg) => setDryRun(!!cfg.dry_run))
        .catch(() => {});
    }
  }, [message]);

  const roomInfo = latest?.room_info || {};

  return (
    <div>
      <Header
        dryRun={dryRun}
        cycleCount={latest?.cycle_count}
        elapsedS={latest?.elapsed_s}
        connected={connected}
      />
      <main>
        <div class="row row-top">
          <OffsetCard
            offset={latest?.offset}
            targetOffset={latest?.target_offset}
            action={latest?.action}
          />
          <FactorList factors={latest?.factors} />
        </div>

        <RoomGrid
          roomTemps={latest?.room_temps || {}}
          roomHumidities={latest?.room_humidities || {}}
          roomInfo={roomInfo}
        />

        <OffsetChart history={history} />
        <TempChart history={history} roomInfo={roomInfo} />

        <div class="row">
          <ThermalGauge
            chargePct={latest?.thermal_charge_pct}
            hoursTo16c={latest?.hours_to_16c}
            inletTempC={latest?.inlet_temp_c}
            inletTrendCPerH={latest?.inlet_trend_c_per_h}
          />
          <Suggestions suggestions={latest?.suggestions} />
        </div>

        <DecisionLog latest={latest} history={history} />
      </main>
    </div>
  );
}

render(<App />, document.getElementById("app"));
