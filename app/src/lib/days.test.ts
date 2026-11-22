import type { Note } from '../api/client';
import { makeClip } from '../queue/testing';
import { groupByDay } from './days';

function note(id: string, recorded_at: string, local_date: string, timezone = 'Asia/Kolkata'): Note {
  return { id, recorded_at, local_date, timezone, duration_ms: 3000, status: 'done', text: id,
           edited: false, attempts: 1, last_error: null, created_at: recorded_at,
           updated_at: recorded_at };
}

it('groups by local date, newest day first, each day oldest first', () => {
  const days = groupByDay([
    note('b', '2026-11-22T08:00:00.000Z', '2026-11-22'),
    note('a', '2026-11-22T02:00:00.000Z', '2026-11-22'),
    note('old', '2026-11-20T08:00:00.000Z', '2026-11-20'),
  ], []);
  expect(days.map((d) => [d.day, d.entries.map((e) => e.id)])).toEqual([
    ['2026-11-22', ['a', 'b']],
    ['2026-11-20', ['old']],
  ]);
});

it('puts clips still on the phone on the day where they were recorded', () => {
  // 23:30 on the 21st in New York is the 22nd in UTC.
  const clip = makeClip({ startedAt: '2026-11-22T04:30:00.000Z', timeZone: 'America/New_York' });
  const days = groupByDay([note('n', '2026-11-22T05:00:00.000Z', '2026-11-22')], [clip]);
  expect(days.map((d) => [d.day, d.entries.map((e) => e.kind)])).toEqual([
    ['2026-11-22', ['note']],
    ['2026-11-21', ['clip']],
  ]);
});

it('shows a clip the server already has only once, as the note', () => {
  const clip = makeClip({ id: 'same' });
  const days = groupByDay([note('same', clip.startedAt, '2026-11-22')], [clip]);
  expect(days).toHaveLength(1);
  expect(days[0]!.entries.map((e) => e.kind)).toEqual(['note']);
});
