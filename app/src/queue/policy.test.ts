import { classify, errorDetail, retryDelay, RETRY_MAX_MS } from './policy';

describe('classify (SPEC 2.2)', () => {
  it.each([200, 201])('%i confirms: the server has the clip', (status) => {
    expect(classify(status).kind).toBe('confirm');
  });

  it.each([400, 409, 413, 415, 422])('%i parks the clip', (status) => {
    expect(classify(status, 'nope')).toEqual({ kind: 'park', reason: 'nope' });
  });

  it.each([401, 403, 404])('%i retries and warns about the settings', (status) => {
    const outcome = classify(status);
    expect(outcome).toMatchObject({ kind: 'retry', settingsWarning: true });
  });

  it.each([429, 500, 502, 503, 504])('%i retries without a warning', (status) => {
    expect(classify(status)).toMatchObject({ kind: 'retry', settingsWarning: false });
  });

  it('retries when no answer came back', () => {
    expect(classify(null)).toMatchObject({ kind: 'retry', settingsWarning: false });
  });
});

describe('retryDelay', () => {
  it('doubles from 5 seconds up to 5 minutes, and never gives up', () => {
    expect([1, 2, 3, 4, 5, 6, 7].map(retryDelay)).toEqual(
      [5_000, 10_000, 20_000, 40_000, 80_000, 160_000, 300_000]);
    expect(retryDelay(1_000)).toBe(RETRY_MAX_MS);
  });
});

describe('errorDetail', () => {
  it('reads the server detail, and is empty for anything else', () => {
    expect(errorDetail('{"detail":"id must be a UUID"}')).toBe('id must be a UUID');
    expect(errorDetail('<html>')).toBe('');
    expect(errorDetail('{"detail":[{"loc":["id"]}]}')).toBe('');
  });
});
