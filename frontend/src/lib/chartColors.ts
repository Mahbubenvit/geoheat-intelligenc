/** Colours of single-series charts and of the sensor series (Okabe–Ito, validated as a set). */
export const SERIES = {
  lst: "#D55E00",          // land surface temperature
  ndvi: "#1a9850",         // vegetation
  population: "#7b3294",   // people
};
/** Sensor series (Okabe–Ito): validated as a categorical set. */
export const SENSOR_COLORS: Record<string, string> = {
  "Landsat day": "#D55E00",
  "MODIS day": "#E69F00",
  "MODIS night": "#0072B2",
};
