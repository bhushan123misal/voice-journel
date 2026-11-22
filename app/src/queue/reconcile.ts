import { toIso } from '../lib/time';
import { BYTES_PER_MS, Clip, ClipFileInfo, MAX_CLIP_MS, MIN_CLIP_MS } from './types';

/** What a launch finds wrong between the rows and the files, and what to do about it. */
export type Fix =
  /** A file with no row: give it a row, so it is uploaded. */
  | { kind: 'add'; clip: Clip }
  /** A row whose file is gone: flag it, so I can see it. */
  | { kind: 'flag-missing'; id: string }
  /** The app stopped while recording: queue what was saved. */
  | { kind: 'queue-interrupted'; id: string; durationMs: number }
  /** Too short to keep (under 500 ms). Remove the row and any file. */
  | { kind: 'drop'; id: string; file: string | null };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

function estimatedMs(size: number): number {
  return Math.min(MAX_CLIP_MS, Math.round(size / BYTES_PER_MS));
}

/**
 * Compares the queue rows with the files in the clips folder (implementation plan,
 * step 3.4). `recordingNow` is the id being recorded at this moment, if any.
 */
export function reconcile(
  rows: Clip[],
  files: ClipFileInfo[],
  timeZone: string,
  now: number,
  recordingNow: string | null = null,
): Fix[] {
  const fixes: Fix[] = [];
  const byName = new Map(files.map((f) => [f.name, f]));
  const known = new Set(rows.map((r) => r.file));

  for (const row of rows) {
    if (row.id === recordingNow) continue;
    const file = byName.get(row.file);
    if (row.state === 'recording') {
      const ms = file ? estimatedMs(file.size) : 0;
      if (ms < MIN_CLIP_MS) fixes.push({ kind: 'drop', id: row.id, file: file ? row.file : null });
      else fixes.push({ kind: 'queue-interrupted', id: row.id, durationMs: ms });
    } else if (!file && row.state !== 'missing') {
      fixes.push({ kind: 'flag-missing', id: row.id });
    }
  }

  for (const file of files) {
    if (known.has(file.name) || file.name === `${recordingNow}.m4a`) continue;
    const id = file.name.replace(/\.m4a$/, '');
    if (!UUID.test(id) || !file.name.endsWith('.m4a')) continue;
    const durationMs = estimatedMs(file.size);
    if (durationMs < MIN_CLIP_MS) {
      fixes.push({ kind: 'drop', id, file: file.name });
      continue;
    }
    // The row is written when recording starts, so a file loses its row only when the
    // app stops between the server's confirmation and the file's deletion. The server
    // then has the note, with its real time and zone, and answers 200 whatever is
    // sent here. So the start and the zone below are estimates that never matter for
    // a clip the server already has.
    fixes.push({
      kind: 'add',
      clip: {
        id,
        file: file.name,
        startedAt: toIso(new Date(file.modifiedAt - durationMs)),
        timeZone,
        durationMs,
        state: 'queued',
        attempts: 0,
        nextAttemptAt: now,
        lastError: null,
      },
    });
  }
  return fixes;
}
