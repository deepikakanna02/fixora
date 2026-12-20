import { describe, expect, it } from 'vitest';
import { boxFaces, clamp, hexToRgb, makeCamera, niceTicks, pointInPolygon, project, shadeRgb } from './projection3d';

const cam = (o = {}) => makeCamera({ width: 400, height: 300, distance: 10, ...o });

describe('project', () => {
  it('puts the world origin at the screen centre', () => {
    const p = project(cam({ yaw: 30, pitch: 20 }), 0, 0, 0);
    expect(p.x).toBeCloseTo(200);
    expect(p.y).toBeCloseTo(150);
    expect(p.depth).toBeCloseTo(10);
  });

  it('maps +x to the right and +y up when looking straight on', () => {
    const c = cam();
    expect(project(c, 1, 0, 0).x).toBeGreaterThan(200);
    expect(project(c, 0, 1, 0).y).toBeLessThan(150);
  });

  it('draws nearer points larger (perspective)', () => {
    const c = cam();
    const near = project(c, 1, 0, 2).x - 200;
    const far = project(c, 1, 0, -2).x - 200;
    expect(near).toBeGreaterThan(far);
  });

  it('honours the screen offset and zoom', () => {
    const c = cam({ offsetX: 10, offsetY: -5, zoom: 2 });
    const p = project(c, 0, 0, 0);
    expect(p.x).toBeCloseTo(210);
    expect(p.y).toBeCloseTo(145);
    expect(c.focal).toBeCloseTo(cam().focal * 2);
  });
});

describe('boxFaces', () => {
  const box = { x0: -0.5, x1: 0.5, y0: 0, y1: 1, z0: -0.5, z1: 0.5 };

  it('shows only the front face when looking straight on', () => {
    expect(boxFaces(cam(), box).map((f) => f.name)).toEqual(['front']);
  });

  it('shows the top, front and one side from above and to the side', () => {
    const names = boxFaces(cam({ yaw: -30, pitch: 25 }), box).map((f) => f.name).sort();
    expect(names).toEqual(['front', 'right', 'top']);
  });

  it('never returns more than three faces of a box', () => {
    for (const yaw of [-60, -20, 0, 20, 60]) {
      for (const pitch of [5, 30, 60]) {
        expect(boxFaces(cam({ yaw, pitch }), box).length).toBeLessThanOrEqual(3);
      }
    }
  });

  it('lights the top brighter than the sides', () => {
    const faces = boxFaces(cam({ yaw: -30, pitch: 25 }), box);
    const shade = Object.fromEntries(faces.map((f) => [f.name, f.shade]));
    expect(shade.top).toBeGreaterThan(shade.right);
    faces.forEach((f) => expect(f.shade).toBeGreaterThanOrEqual(0.55));
  });
});

describe('pointInPolygon', () => {
  const square = [{ x: 0, y: 0 }, { x: 10, y: 0 }, { x: 10, y: 10 }, { x: 0, y: 10 }];
  it('finds points inside and outside', () => {
    expect(pointInPolygon(5, 5, square)).toBe(true);
    expect(pointInPolygon(15, 5, square)).toBe(false);
    expect(pointInPolygon(-1, -1, square)).toBe(false);
  });
});

describe('niceTicks', () => {
  it('rounds up to friendly steps', () => {
    expect(niceTicks(41)).toEqual([0, 10, 20, 30, 40, 50]);
    expect(niceTicks(7, 3)).toEqual([0, 2.5, 5, 7.5]);
    expect(niceTicks(100)).toEqual([0, 25, 50, 75, 100]);
  });

  it('copes with empty data', () => {
    expect(niceTicks(0)).toEqual([0, 1]);
    expect(niceTicks(NaN)).toEqual([0, 1]);
  });
});

describe('colour helpers', () => {
  it('parses long and short hex', () => {
    expect(hexToRgb('#338ced')).toEqual([51, 140, 237]);
    expect(hexToRgb('#fff')).toEqual([255, 255, 255]);
  });

  it('shades and lifts towards white', () => {
    expect(shadeRgb([100, 100, 100], 0.5)).toBe('rgba(50, 50, 50, 1)');
    expect(shadeRgb([0, 0, 0], 1, 1, 0.5)).toBe('rgba(255, 255, 255, 0.5)');
  });

  it('clamps', () => {
    expect(clamp(5, 0, 3)).toBe(3);
    expect(clamp(-1, 0, 3)).toBe(0);
  });
});
