import type { Note } from '../api/client';
import type { Clip } from '../queue/types';
import { localDate } from './time';

export type Entry =
  | { kind: 'note'; id: string; at: string; timeZone: string; note: Note }
  | { kind: 'clip'; id: string; at: string; timeZone: string; clip: Clip };

export type Day = { day: string; entries: Entry[] };

/**
 * The Notes list (implementation plan, step 4.1): notes grouped by local date, newest
 * day first, each day in the order things happened. Clips still on the phone are
 * included, so today is complete even when I am offline. A note the server already has
 * is shown once.
 */
export function groupByDay(notes: Note[], clips: Clip[]): Day[] {
  const entries = new Map<string, { day: string; entry: Entry }>();
  for (const clip of clips) {
    entries.set(clip.id, {
      day: localDate(new Date(clip.startedAt), clip.timeZone),
      entry: { kind: 'clip', id: clip.id, at: clip.startedAt, timeZone: clip.timeZone, clip },
    });
  }
  for (const note of notes) {
    entries.set(note.id, {
      day: note.local_date,
      entry: { kind: 'note', id: note.id, at: note.recorded_at, timeZone: note.timezone, note },
    });
  }
  const days = new Map<string, Entry[]>();
  for (const { day, entry } of entries.values()) {
    const list = days.get(day) ?? [];
    list.push(entry);
    days.set(day, list);
  }
  return [...days.entries()]
    .sort(([a], [b]) => b.localeCompare(a))
    .map(([day, list]) => ({
      day,
      entries: list.sort((a, b) => a.at.localeCompare(b.at) || a.id.localeCompare(b.id)),
    }));
}
