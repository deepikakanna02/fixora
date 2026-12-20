/**
 * Shared category metadata and small pure helpers used across the dashboard.
 * Kept in one place so every component agrees on names and colours.
 */
import { formatDistance } from 'date-fns';

export const CATEGORIES = [
  'BUILD_ERROR', 'TEST_FAILURE', 'DEPENDENCY_ERROR', 'NETWORK_TIMEOUT', 'OOM_KILL',
  'DOCKER_ERROR', 'CONFIG_ERROR', 'LINT_ERROR', 'DEPLOY_ERROR', 'UNKNOWN',
];

/**
 * Each category keeps the same colour everywhere (chips, charts, map pulses),
 * so a filter never repaints the survivors. These are the eight dark-mode
 * categorical slots, checked for colour-blind separation and 3:1 contrast
 * against the glass surface (#161a2e). The two rarest categories share the
 * neutral "other" grey instead of a ninth hue.
 */
export const CATEGORY_COLORS = {
  BUILD_ERROR: '#338ced',
  TEST_FAILURE: '#e76624',
  DEPENDENCY_ERROR: '#00a888',
  NETWORK_TIMEOUT: '#d28e05',
  DEPLOY_ERROR: '#e24d8b',
  OOM_KILL: '#0aac23',
  DOCKER_ERROR: '#9887ef',
  CONFIG_ERROR: '#eb6263',
  LINT_ERROR: '#7d84a3',
  UNKNOWN: '#7d84a3',
};

export const OTHER_COLOR = '#7d84a3';

export const CATEGORY_LABELS = {
  BUILD_ERROR: 'Build error',
  TEST_FAILURE: 'Test failure',
  DEPENDENCY_ERROR: 'Dependency',
  NETWORK_TIMEOUT: 'Network timeout',
  OOM_KILL: 'Out of memory',
  DOCKER_ERROR: 'Docker',
  CONFIG_ERROR: 'Config',
  LINT_ERROR: 'Lint',
  DEPLOY_ERROR: 'Deploy',
  UNKNOWN: 'Unknown',
};

/** 'network timeout' / 'Network-Timeout' -> 'NETWORK_TIMEOUT'; unknown values -> 'UNKNOWN'. */
export function normalizeCategory(value) {
  const key = String(value ?? 'UNKNOWN').trim().toUpperCase().replace(/[\s-]+/g, '_');
  return CATEGORIES.includes(key) ? key : 'UNKNOWN';
}

export const categoryLabel = (value) => CATEGORY_LABELS[normalizeCategory(value)];
export const categoryColor = (value) => CATEGORY_COLORS[normalizeCategory(value)];

/** Highest-count entry from /failures/stats/categories, or null. */
export function pickMostCommon(stats) {
  if (!Array.isArray(stats) || stats.length === 0) return null;
  return stats.reduce((a, b) => (b.count > a.count ? b : a));
}

/**
 * Merges /failures/stats/categories rows into [{ category, count }] sorted by
 * count, normalising names and dropping invalid counts.
 */
export function rankCategories(stats) {
  const counts = new Map();
  for (const row of Array.isArray(stats) ? stats : []) {
    if (!row || typeof row !== 'object') continue;
    const count = Number(row.count ?? 0);
    if (!Number.isFinite(count) || count < 0) continue;
    const category = normalizeCategory(row.category ?? row.name);
    counts.set(category, (counts.get(category) || 0) + count);
  }
  return [...counts].map(([category, count]) => ({ category, count })).sort((a, b) => b.count - a.count);
}

/** '3 hours ago'. Returns '' for missing or invalid dates instead of throwing. */
export function timeAgo(timestamp, now = new Date()) {
  const date = new Date(timestamp);
  if (!timestamp || Number.isNaN(date.getTime())) return '';
  return formatDistance(date, now, { addSuffix: true });
}

let toastSeq = 0;
/** Unique toast id; Date.now() collided when two events arrived in the same ms. */
export function nextToastId() {
  toastSeq += 1;
  return `${Date.now()}-${toastSeq}`;
}
