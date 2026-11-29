import { UploadType } from 'expo-file-system';

import { clipFile } from '../queue/clipFiles';
import { Clip, UploadAnswer } from '../queue/types';
import { ServerSettings } from './settings';

/** A note as the API returns it (server/diary/api/app.py, note_out). */
export type Note = {
  id: string;
  recorded_at: string;
  timezone: string;
  local_date: string;
  duration_ms: number;
  status: 'pending' | 'transcribing' | 'done' | 'failed';
  text: string | null;
  edited: boolean;
  attempts: number;
  last_error: string | null;
  created_at: string;
  updated_at: string;
};

export type NotesPage = { notes: Note[]; next_cursor: string | null };

export class ApiError extends Error {
  constructor(readonly status: number | null, message: string) {
    super(message);
  }
}

const TIMEOUT_MS = 20_000;

function base(settings: ServerSettings): string {
  return `${settings.serverUrl}/v1`;
}

function auth(settings: ServerSettings): Record<string, string> {
  return { Authorization: `Bearer ${settings.token}` };
}

async function request<T>(settings: ServerSettings, path: string, init: RequestInit = {},
                          withToken = true): Promise<T> {
  const controller = new AbortController();
  // The timeout covers the whole answer, body included, not only its headers.
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  let response: Response;
  let text: string;
  try {
    response = await fetch(`${base(settings)}${path}`, {
      ...init,
      headers: { Accept: 'application/json', ...(withToken ? auth(settings) : {}),
                 ...(init.headers as Record<string, string> | undefined) },
      signal: controller.signal,
    });
    text = response.status === 204 ? '' : await response.text();
  } catch {
    throw new ApiError(null, 'No connection to the server.');
  } finally {
    clearTimeout(timer);
  }
  if (response.status === 204) return undefined as T;
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  if (!response.ok) {
    const detail = body && typeof body === 'object' && 'detail' in body &&
      typeof (body as { detail: unknown }).detail === 'string'
      ? (body as { detail: string }).detail
      : `The server answered ${response.status}.`;
    throw new ApiError(response.status, detail);
  }
  return body as T;
}

/** The "test connection" button in Settings (implementation plan, step 3.2). */
export async function testConnection(settings: ServerSettings): Promise<string> {
  try {
    await request(settings, '/healthz', {}, false);
  } catch (error) {
    throw new ApiError(error instanceof ApiError ? error.status : null,
                       'Cannot reach the server at this address.');
  }
  try {
    await request(settings, '/notes?limit=1');
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      throw new ApiError(401, 'The server is there, but it does not accept this token.');
    }
    throw error;
  }
  return 'Connected. The server accepts this token.';
}

export function listNotes(settings: ServerSettings, cursor: string | null = null,
                          limit = 50): Promise<NotesPage> {
  const query = new URLSearchParamsLite({ limit: String(limit), cursor });
  return request<NotesPage>(settings, `/notes?${query}`);
}

export function getNote(settings: ServerSettings, id: string): Promise<Note> {
  return request<Note>(settings, `/notes/${encodeURIComponent(id)}`);
}

export function editNote(settings: ServerSettings, id: string, text: string): Promise<Note> {
  return request<Note>(settings, `/notes/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
  });
}

export function deleteNote(settings: ServerSettings, id: string): Promise<void> {
  return request<void>(settings, `/notes/${encodeURIComponent(id)}`, { method: 'DELETE' });
}

export function retryNote(settings: ServerSettings, id: string): Promise<Note> {
  return request<Note>(settings, `/notes/${encodeURIComponent(id)}/retry`, { method: 'POST' });
}

/** For expo-audio: the note's audio, with the token in a header (step 4.2). */
export function audioSource(settings: ServerSettings, id: string) {
  return { uri: `${base(settings)}/notes/${encodeURIComponent(id)}/audio`,
           headers: auth(settings) };
}

/**
 * Sends one clip (implementation plan, step 3.5). It resolves for every HTTP answer,
 * error statuses included, and rejects only when no answer came back. Aborting
 * `signal` cancels the transfer; the queue sets the limit.
 *
 * The transfer runs in the app's own session for now, not iOS's background transfer
 * (SPEC section 9, change 27): expo-file-system 58.0.15 crashes the app on the first
 * background-session upload (expo/expo#54360, #54432). Go back to 'background' once a
 * fixed version is out and an upload on the iPhone no longer crashes.
 */
export async function uploadClip(settings: ServerSettings, clip: Clip,
                                 signal?: AbortSignal): Promise<UploadAnswer> {
  const result = await clipFile(clip.file).upload(`${base(settings)}/notes`, {
    httpMethod: 'POST',
    uploadType: UploadType.MULTIPART,
    fieldName: 'audio', // named explicitly: the default is "file"
    mimeType: 'audio/mp4',
    headers: auth(settings),
    parameters: {
      id: clip.id,
      recorded_at: clip.startedAt,
      timezone: clip.timeZone,
      duration_ms: String(clip.durationMs),
    },
    sessionType: 'foreground',
    signal,
  });
  return { status: result.status, body: result.body };
}

/** A tiny query-string builder; React Native's URLSearchParams is incomplete. */
class URLSearchParamsLite {
  constructor(private readonly values: Record<string, string | null | undefined>) {}
  toString(): string {
    return Object.entries(this.values)
      .filter((entry): entry is [string, string] => typeof entry[1] === 'string')
      .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(value)}`)
      .join('&');
  }
}
