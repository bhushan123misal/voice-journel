/** What to do with the server's answer to an upload (SPEC section 2.2). */

export type Outcome =
  /** 201 or 200: the server has the clip. Only now may the local file go. */
  | { kind: 'confirm' }
  /** The server will never accept this clip as it is. Keep it, show it, move on. */
  | { kind: 'park'; reason: string }
  /** Try again later, without giving up. `settingsWarning` when 401, 403 or 404. */
  | { kind: 'retry'; reason: string; settingsWarning: boolean };

const PARK = new Set([400, 409, 413, 415, 422]);
const SETTINGS = new Set([401, 403, 404]);

export const RETRY_FIRST_MS = 5_000;
export const RETRY_MAX_MS = 5 * 60_000;

/** `status` is the HTTP status code, or null when no answer came back at all. */
export function classify(status: number | null, detail = ''): Outcome {
  if (status === 200 || status === 201) return { kind: 'confirm' };
  if (status !== null && PARK.has(status)) {
    return { kind: 'park', reason: detail || `The server refused this clip (${status}).` };
  }
  if (status === null) {
    return { kind: 'retry', reason: detail || 'No connection to the server.', settingsWarning: false };
  }
  const settingsWarning = SETTINGS.has(status);
  const reason = settingsWarning
    ? `The server answered ${status}. Check the address and token in Settings.`
    : `The server answered ${status}. Trying again later.`;
  return { kind: 'retry', reason, settingsWarning };
}

/** The wait before the next try: 5 s, 10 s, 20 s ... up to 5 minutes. */
export function retryDelay(failures: number): number {
  const steps = Math.max(0, failures - 1);
  return Math.min(RETRY_MAX_MS, RETRY_FIRST_MS * 2 ** Math.min(steps, 20));
}

/** The server's "detail" text from a JSON error body, if there is one. */
export function errorDetail(body: string): string {
  try {
    const parsed: unknown = JSON.parse(body);
    if (parsed && typeof parsed === 'object' && 'detail' in parsed) {
      const detail = (parsed as { detail: unknown }).detail;
      if (typeof detail === 'string') return detail;
    }
  } catch {
    // not JSON
  }
  return '';
}
