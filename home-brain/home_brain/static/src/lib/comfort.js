/**
 * WHO / ASHRAE 55 / EN 16798-1 comfort temperature references.
 */

export const COMFORT_REFS = {
  living: { comfort: [20, 22], best: 21, label: "Living/Office" },
  office: { comfort: [20, 22], best: 21, label: "Living/Office" },
  bedroom: { comfort: [16, 19], best: 18, label: "Bedroom (sleep)" },
  bathroom: { comfort: [22, 24], best: 23, label: "Bathroom" },
  kitchen: { comfort: [18, 20], best: 19, label: "Kitchen" },
};

/** Default comfort band for temperature chart overlay */
export const COMFORT_BAND = { min: 20, max: 22, label: "Comfort zone" };
