import { h } from "preact";
import { RoomCard } from "./RoomCard.jsx";

/**
 * 4-column responsive grid of room cards.
 */
export function RoomGrid({ roomTemps = {}, roomHumidities = {}, roomInfo = {} }) {
  const ids = Object.keys(roomTemps).sort();

  if (ids.length === 0) {
    return (
      <section class="card">
        <h2>Rooms</h2>
        <div class="empty-msg">Waiting for room data...</div>
      </section>
    );
  }

  return (
    <section class="card">
      <h2>Rooms</h2>
      <div class="rooms-grid">
        {ids.map((id) => (
          <RoomCard
            key={id}
            id={id}
            temp={roomTemps[id]}
            humidity={roomHumidities[id]}
            info={roomInfo[id] || {}}
          />
        ))}
      </div>
    </section>
  );
}
