/**
 * Map nodes for the background: cloud regions where CI runners live, and the
 * links drawn between them. Jobs are pinned to a region by a stable hash so a
 * live failure always pulses from the same place.
 */
import { WORLD_GRID } from './worldDots';

export const REGIONS = [
  { id: 'us-west-2', lat: 45.6, lon: -121.2 },
  { id: 'us-east-1', lat: 38.9, lon: -77.0 },
  { id: 'ca-central-1', lat: 45.5, lon: -73.6 },
  { id: 'sa-east-1', lat: -23.5, lon: -46.6 },
  { id: 'eu-west-1', lat: 53.3, lon: -6.3 },
  { id: 'eu-central-1', lat: 50.1, lon: 8.7 },
  { id: 'eu-north-1', lat: 59.3, lon: 18.1 },
  { id: 'af-south-1', lat: -33.9, lon: 18.4 },
  { id: 'ap-south-1', lat: 19.1, lon: 72.9 },
  { id: 'ap-southeast-1', lat: 1.35, lon: 103.8 },
  { id: 'ap-northeast-1', lat: 35.7, lon: 139.7 },
  { id: 'ap-southeast-2', lat: -33.9, lon: 151.2 },
];

/** Pairs of region indexes joined by arcs. */
export const LINKS = [
  [0, 1], [1, 2], [1, 4], [1, 3], [4, 5], [5, 6], [5, 8], [3, 7], [7, 8],
  [8, 9], [9, 10], [9, 11], [10, 0], [5, 9], [2, 6], [11, 10],
];

export function regionIndexForJob(job) {
  let h = 2166136261;
  for (const ch of String(job)) h = Math.imul(h ^ ch.charCodeAt(0), 16777619);
  return Math.abs(h) % REGIONS.length;
}

/** Decodes the run-length rows into [lon, lat] pairs of land dots. */
export function decodeWorldDots(grid = WORLD_GRID) {
  const dots = [];
  grid.rows.split('|').forEach((row, r) => {
    const lat = grid.latMax - r * grid.step;
    let col = 0;
    let land = false;
    for (const token of row.split('.')) {
      const n = parseInt(token, 36);
      if (land) for (let i = 0; i < n; i++) dots.push([-180 + grid.step / 2 + (col + i) * grid.step, lat]);
      col += n;
      land = !land;
    }
  });
  return dots;
}

/** Sends a pulse to the map from anywhere in the app. */
export function pulseMap(job, color) {
  window.dispatchEvent(new CustomEvent('fixora:pulse', { detail: { job, color } }));
}
