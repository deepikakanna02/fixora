import { describe, expect, it } from 'vitest';
import { evidenceView } from './FailureDetailModal';
import { parseRepo } from './GitHubDialog';
import { fileProblem, formatBytes } from './AnalyzeDialog';

describe('evidenceView', () => {
  const log = Array.from({ length: 20 }, (_, i) => `line ${i + 1}`).join('\n');

  it('shows cited lines with two lines of context and marks skipped runs', () => {
    const out = evidenceView(log, [{ line: 5, text: 'line 5' }, { line: 15, text: 'line 15' }]);
    const nums = out.filter((l) => !l.gap).map((l) => l.line);
    expect(nums).toEqual([3, 4, 5, 6, 7, 13, 14, 15, 16, 17]);
    expect(out[0]).toEqual({ gap: 2 });
    expect(out.find((l) => l.line === 5).hit).toBe(true);
    expect(out.find((l) => l.line === 4).hit).toBe(false);
    expect(out[out.length - 1]).toEqual({ gap: 3 });
  });

  it('merges overlapping windows', () => {
    const out = evidenceView(log, [{ line: 5 }, { line: 7 }]);
    expect(out.filter((l) => l.gap)).toHaveLength(2);
    expect(out.filter((l) => !l.gap).map((l) => l.line)).toEqual([3, 4, 5, 6, 7, 8, 9]);
  });

  it('falls back to keyword lines without evidence, and to evidence alone without a log', () => {
    const out = evidenceView('ok\nok\nERROR: boom\nok', null);
    expect(out.find((l) => l.line === 3).hit).toBe(true);
    expect(evidenceView(null, [{ line: 9, text: 'x' }])).toEqual([{ line: 9, text: 'x', hit: true }]);
  });

  it('returns every line in full mode', () => {
    expect(evidenceView(log, [{ line: 2 }], true)).toHaveLength(20);
  });
});

describe('parseRepo', () => {
  it.each([
    ['octo/shop', 'octo/shop'],
    ['  https://github.com/octo/shop  ', 'octo/shop'],
    ['https://github.com/octo/shop/actions/runs/1', 'octo/shop'],
    ['git@github.com:octo/shop.git', 'octo/shop'],
    ['octo/shop.js/', 'octo/shop.js'],
  ])('%s -> %s', (input, expected) => expect(parseRepo(input)).toBe(expected));

  it.each(['', 'octo', 'not a repo', 'https://gitlab.com/x'])('rejects %j', (input) => expect(parseRepo(input)).toBeNull());
});

describe('upload checks', () => {
  it('formats sizes', () => {
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(2048)).toBe('2.0 KB');
    expect(formatBytes(5.5 * 1024 * 1024)).toBe('5.5 MB');
  });

  it('rejects missing, empty and oversized files', () => {
    expect(fileProblem(null)).toMatch(/Choose/);
    expect(fileProblem({ size: 0 })).toMatch(/empty/);
    expect(fileProblem({ size: 6 * 1024 * 1024 })).toMatch(/limit is 5 MB/);
    expect(fileProblem({ size: 100 })).toBe('');
  });
});
