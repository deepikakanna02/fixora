import { describe, expect, it } from 'vitest';
import {
  CATEGORIES, CATEGORY_COLORS, nextToastId, normalizeCategory, pickMostCommon, timeAgo,
} from './categories';

describe('normalizeCategory', () => {
  it('keeps every backend category instead of collapsing to UNKNOWN', () => {
    // Regression: the chart only knew 5 categories, so OOM_KILL etc. showed as UNKNOWN.
    for (const c of CATEGORIES) expect(normalizeCategory(c)).toBe(c);
  });
  it('normalizes spacing and case', () => {
    expect(normalizeCategory('network timeout')).toBe('NETWORK_TIMEOUT');
    expect(normalizeCategory('oom-kill')).toBe('OOM_KILL');
  });
  it('maps junk to UNKNOWN', () => {
    expect(normalizeCategory(null)).toBe('UNKNOWN');
    expect(normalizeCategory('nope')).toBe('UNKNOWN');
  });
  it('has a colour for every category', () => {
    for (const c of CATEGORIES) expect(CATEGORY_COLORS[c]).toMatch(/^#/);
  });
});

describe('pickMostCommon', () => {
  it('returns the API entry with its category field', () => {
    // Regression: StatsCards read `.name`, which the API never sends.
    const top = pickMostCommon([{ category: 'TEST_FAILURE', count: 2 }, { category: 'BUILD_ERROR', count: 5 }]);
    expect(top).toEqual({ category: 'BUILD_ERROR', count: 5 });
  });
  it('handles empty input', () => {
    expect(pickMostCommon([])).toBeNull();
    expect(pickMostCommon(undefined)).toBeNull();
  });
});

describe('timeAgo', () => {
  it('reads UTC timestamps correctly', () => {
    const now = new Date('2026-12-20T12:00:00Z');
    expect(timeAgo('2026-12-20T11:00:00+00:00', now)).toBe('about 1 hour ago');
  });
  it('returns empty string for bad input', () => {
    expect(timeAgo(undefined)).toBe('');
    expect(timeAgo('not a date')).toBe('');
  });
});

describe('nextToastId', () => {
  it('is unique even within the same millisecond', () => {
    const ids = new Set(Array.from({ length: 100 }, nextToastId));
    expect(ids.size).toBe(100);
  });
});
