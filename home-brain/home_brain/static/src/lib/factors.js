/**
 * Factor metadata: human-readable labels, Lucide icon names, and help text.
 */

export const FACTOR_META = {
  solar_gain: {
    label: "Solar Gain",
    icon: "Sun",
    help: "Direct sunlight heating through windows. Strong radiation (>300 W/m²) can overshoot by 0.5–1.5 °C in 2h.",
  },
  wind_cooling: {
    label: "Wind Cooling",
    icon: "Wind",
    help: "Extra heat loss from wind chill. Wind >6 m/s in cold weather increases heat loss through the building envelope.",
  },
  thermal_decay: {
    label: "Thermal Decay",
    icon: "Thermometer",
    help: "Natural cooling from heat escaping through walls and roof. Based on indoor–outdoor temperature difference.",
  },
  occupancy_heat: {
    label: "Occupancy Heat",
    icon: "Users",
    help: "Internal heat from people, computers, appliances. Offices ~160W, living ~200W per person.",
  },
  pressure_front: {
    label: "Pressure Front",
    icon: "CloudRain",
    help: "Falling barometric pressure signals cold front. >2 hPa drop in 6h means cooling ahead.",
  },
  thermal_charge: {
    label: "Thermal Charge",
    icon: "Battery",
    help: "Building thermal mass state. Low charge means pre-heat needed; high charge allows coasting.",
  },
  room_comfort: {
    label: "Room Comfort",
    icon: "Home",
    help: "Proximity to comfort period. Pre-heats if comfort starts soon and rooms are below target.",
  },
};

/** Get human-readable label for a factor name, with fallback */
export function factorLabel(name) {
  const key = name.toLowerCase().replace(/\s+/g, "_");
  return FACTOR_META[key]?.label || name;
}

/** Get Lucide icon name for a factor */
export function factorIcon(name) {
  const key = name.toLowerCase().replace(/\s+/g, "_");
  return FACTOR_META[key]?.icon || "Activity";
}

/** Get help text for a factor */
export function factorHelp(name) {
  const key = name.toLowerCase().replace(/\s+/g, "_");
  return FACTOR_META[key]?.help || "";
}
