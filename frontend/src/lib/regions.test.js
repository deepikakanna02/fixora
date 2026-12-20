import { describe, expect, it } from 'vitest';
import { decodeWorldDots, LINKS, regionIndexForJob, REGIONS } from './regions';
import { WORLD_GRID } from './worldDots';

describe('decodeWorldDots', () => {
  const dots = decodeWorldDots(WORLD_GRID);

  it('decodes every land dot from the run-length grid', () => {
    expect(dots).toHaveLength(6540);
  });

  it('keeps dots inside the sampled bounds', () => {
    for (const [lon, lat] of dots) {
      expect(lon).toBeGreaterThanOrEqual(-180);
      expect(lon).toBeLessThan(180);
      expect(lat).toBeLessThanOrEqual(WORLD_GRID.latMax);
      expect(lat).toBeGreaterThanOrEqual(-56);
    }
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
