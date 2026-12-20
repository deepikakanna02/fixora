/**
 * Shared category metadata and small pure helpers used across the dashboard.
 * Kept in one place so every component agrees on names and colours
 * (CategoryChart used to know only 5 of the 10 categories).
 */
import { formatDistance } from 'date-fns';

export const CATEGORIES = [
  'BUILD_ERROR', 'TEST_FAILURE', 'DEPENDENCY_ERROR', 'NETWORK_TIMEOUT', 'OOM_KILL',
  'DOCKER_ERROR', 'CONFIG_ERROR', 'LINT_ERROR', 'DEPLOY_ERROR', 'UNKNOWN',
];

export const CATEGORY_COLORS = {
  BUILD_ERROR: '#ef4444',
  TEST_FAILURE: '#f59e0b',
  DEPENDENCY_ERROR: '#8b5cf6',
  NETWORK_TIMEOUT: '#00d4ff',
  OOM_KILL: '#f97316',
  DOCKER_ERROR: '#06b6d4',
  CONFIG_ERROR: '#10b981',
  LINT_ERROR: '#6366f1',
  DEPLOY_ERROR: '#3b82f6',
  UNKNOWN: '#94a3b8',
};

/** 'network timeout' / 'Network-Timeout' -> 'NETWORK_TIMEOUT'; unknown values -> 'UNKNOWN'. */
export function normalizeCategory(value) {
  const key = String(value ?? 'UNKNOWN').trim().toUpperCase().replace(/[\s-]+/g, '_');
  return CATEGORIES.includes(key) ? key : 'UNKNOWN';
}

/** Highest-count entry from /failures/stats/categories, or null. */
export function pickMostCommon(stats) {
  if (!Array.isArray(stats) || stats.length === 0) return null;
  return stats.reduce((a, b) => (b.count > a.count ? b : a));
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
