import { describe, expect, it } from 'vitest';
import { errorMessage } from './client';

const failed = (data) => ({ response: { data } });

describe('errorMessage', () => {
  it('prefers the field-qualified validation message', () => {
    expect(errorMessage(failed({
      detail: [{ loc: ['body', 'job_name'], msg: 'String should have at least 1 character' }],
      code: 'validation_error',
      message: 'job_name: String should have at least 1 character',
    }))).toBe('job_name: String should have at least 1 character');
  });

  it('uses a plain detail string, such as the rate limit notice', () => {
    expect(errorMessage(failed({ detail: 'Too many requests; try again in 12 s', code: 'rate_limited' })))
      .toBe('Too many requests; try again in 12 s');
  });

  it('falls back to the first validation error, then the network error, then the fallback', () => {
    expect(errorMessage(failed({ detail: [{ msg: 'Field required' }] }))).toBe('Field required');
    expect(errorMessage(new Error('Network down'))).toBe('Network down');
    expect(errorMessage(undefined, 'Upload failed.')).toBe('Upload failed.');
  });
});
