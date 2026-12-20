import { describe, expect, it } from 'vitest';
import { decodeWorldDots, LINKS, regionIndexForJob, REGIONS } from './regions';
import { WORLD_GRID } from './worldDots';

describe('decodeWorldDots', () => {
  const dots = decodeWorldDots(WORLD_GRID);

  it('decodes every land dot from the run-length grid', () => {
    expect(dots).toHaveLength(6540);
  });

  it('keeps dots inside the sampled bounds', () => {
    // One assertion over all 6,540 dots (an expect per dot took seconds).
    const outside = dots.filter(([lon, lat]) => lon < -180 || lon >= 180 || lat > WORLD_GRID.latMax || lat < -56);
    expect(outside).toEqual([]);
  });
});

describe('regions', () => {
  it('links only regions that exist, and never a region to itself', () => {
    for (const [a, b] of LINKS) {
      expect(REGIONS[a]).toBeDefined();
      expect(REGIONS[b]).toBeDefined();
      expect(a).not.toBe(b);
    }
  });

  it('maps a job to the same region every time', () => {
    const i = regionIndexForJob('api/payments');
    expect(regionIndexForJob('api/payments')).toBe(i);
    expect(i).toBeGreaterThanOrEqual(0);
    expect(i).toBeLessThan(REGIONS.length);
  });
});
