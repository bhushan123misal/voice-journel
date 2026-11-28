import { toIso } from '../lib/time';
import { BYTES_PER_MS, Clip, ClipFileInfo, ClipMeta, MAX_CLIP_MS, MIN_CLIP_MS } from './types';

/** What a launch finds wrong between the rows and the files, and what to do about it. */
export type Fix =
  /** A file with no row: give it a row, so it is uploaded. */
  | { kind: 'add'; clip: Clip }
  /** A row whose file is gone: flag it, so I can see it. */
  | { kind: 'flag-missing'; id: string; reason?: string }
  /** The app stopped while recording: queue what was saved. */
  | { kind: 'queue-interrupted'; id: string; durationMs: number }
  /** Too short to keep (under 500 ms). Remove the row and any file. */
  | { kind: 'drop'; id: string; file: string | null };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

function estimatedMs(size: number): number {
  return Math.min(MAX_CLIP_MS, Math.round(size / BYTES_PER_MS));
}

/**
 * A 'recording' row that no recorder owns any more: the app, or the recorder, stopped
 * during the clip. What was saved is queued, and a clip under 500 ms is dropped.
 */
export function recordingFix(row: Clip, file: ClipFileInfo | undefined,
                             meta: ClipMeta | null): Fix {
  if (!file && meta) {
    // Its details show recording started. Expo Go records outside the clips folder, so
    // no file here does not mean nothing was recorded: flag it, do not drop it.
    return { kind: 'flag-missing', id: row.id,
             reason: 'The app stopped while recording, and the file is not in the clips folder.' };
  }
  const ms = file ? estimatedMs(file.size) : 0;
  if (ms < MIN_CLIP_MS) return { kind: 'drop', id: row.id, file: file ? row.file : null };
  return { kind: 'queue-interrupted', id: row.id, durationMs: ms };
}

/**
 * Compares the queue rows with the files in the clips folder (implementation plan,
 * step 3.4). `recordingNow` holds the ids being recorded or saved at this moment.
 */
export function reconcile(
  rows: Clip[],
  files: ClipFileInfo[],
  timeZone: string,
  now: number,
  recordingNow: ReadonlySet<string> = new Set(),
  metaFor: (id: string) => ClipMeta | null = () => null,
): Fix[] {
  const fixes: Fix[] = [];
  const byName = new Map(files.map((f) => [f.name, f]));
  const known = new Set(rows.map((r) => r.file));

  for (const row of rows) {
    if (recordingNow.has(row.id)) continue;
    const file = byName.get(row.file);
    if (row.state === 'recording') {
      fixes.push(recordingFix(row, file, metaFor(row.id)));
    } else if (!file && row.state !== 'missing') {
      fixes.push({ kind: 'flag-missing', id: row.id });
    }
  }

  for (const file of files) {
    const id = file.name.replace(/\.m4a$/, '');
    if (known.has(file.name) || recordingNow.has(id)) continue;
    if (!UUID.test(id) || !file.name.endsWith('.m4a')) continue;
    const durationMs = estimatedMs(file.size);
    if (durationMs < MIN_CLIP_MS) {
      fixes.push({ kind: 'drop', id, file: file.name });
      continue;
    }
    // The start time and zone are written next to the file before recording starts,
    // so the clip keeps its real day (rule 5). Only without that file are they
    // estimated, and the clip is parked so I check it before it is sent.
    const meta = metaFor(id);
    fixes.push({
      kind: 'add',
      clip: {
        id,
        file: file.name,
        startedAt: meta?.startedAt ?? toIso(new Date(file.modifiedAt - durationMs)),
        timeZone: meta?.timeZone ?? timeZone,
        durationMs,
        state: meta ? 'queued' : 'parked',
        attempts: 0,
        nextAttemptAt: now,
        lastError: meta ? null
          : 'Found without its details, so its time is a guess. Send it again if it looks right.',
      },
    });
  }
  return fixes;
}
