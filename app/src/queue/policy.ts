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

/**
 * How long one upload may take before the queue gives up on it and tries again: 2
 * minutes, plus 1 minute per MB. A 30-minute clip is about 7 MB, so about 9 minutes,
 * which a link of about 17 KB/s still manages. Without a limit, iOS's background
 * transfer waits up to 7 days for a server it cannot reach, and the queue with it.
 */
export const UPLOAD_BASE_MS = 2 * 60_000;
export const UPLOAD_PER_MB_MS = 60_000;

export function uploadDeadlineMs(bytes: number): number {
  return UPLOAD_BASE_MS + Math.ceil((Math.max(0, bytes) / 1_000_000) * UPLOAD_PER_MB_MS);
}

/**
 * Whether a 201 or 200 is really the server's answer about this clip: its body is the
 * note, with the clip's id (SPEC 4.1, server/diary/api/app.py note_out). Anything else
 * answered, such as a Wi-Fi login page, and the clip must not be deleted.
 */
export function answerIsFor(body: string, id: string): boolean {
  try {
    const parsed: unknown = JSON.parse(body);
    return !!parsed && typeof parsed === 'object' && (parsed as { id?: unknown }).id === id;
  } catch {
    return false;
  }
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
