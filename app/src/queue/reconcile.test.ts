import { UploadQueue } from './queue';
import { reconcile } from './reconcile';
import { makeClip, MemoryFiles, MemoryStore } from './testing';

const NOW = Date.UTC(2026, 10, 22, 12, 0, 0);
const ID = '6a5550bc-f704-4370-bed1-727524d1fb03';

it('a file without a row keeps its real time and zone from the details beside it', () => {
  const meta = { startedAt: '2026-11-21T18:00:00.000Z', timeZone: 'America/New_York' };
  const fixes = reconcile([], [{ name: `${ID}.m4a`, size: 40_000, modifiedAt: NOW }],
                          'Europe/London', NOW, new Set(), (id) => (id === ID ? meta : null));
  expect(fixes).toEqual([{
    kind: 'add',
    clip: expect.objectContaining({ id: ID, state: 'queued', durationMs: 10_000, ...meta }),
  }]);
});

it('without those details the time is a guess, so the clip is parked for me to check', () => {
  const fixes = reconcile([], [{ name: `${ID}.m4a`, size: 40_000, modifiedAt: NOW }],
                          'Europe/London', NOW);
  expect(fixes).toEqual([{
    kind: 'add',
    clip: expect.objectContaining({ id: ID, state: 'parked', timeZone: 'Europe/London',
                                    startedAt: new Date(NOW - 10_000).toISOString(),
                                    lastError: expect.stringMatching(/time is a guess/) }),
  }]);
});

it('files that are not clips are left alone', () => {
  expect(reconcile([], [{ name: 'notes.db', size: 9, modifiedAt: NOW },
                        { name: 'not-a-uuid.m4a', size: 40_000, modifiedAt: NOW }],
                   'UTC', NOW)).toEqual([]);
});

it('a row without its file is flagged once', () => {
  const clip = makeClip();
  expect(reconcile([clip], [], 'UTC', NOW)).toEqual([{ kind: 'flag-missing', id: clip.id }]);
  expect(reconcile([{ ...clip, state: 'missing' }], [], 'UTC', NOW)).toEqual([]);
});

it('a recording cut off by the app stopping is queued, or dropped when too short', () => {
  const long = makeClip({ state: 'recording', durationMs: 0 });
  const short = makeClip({ state: 'recording', durationMs: 0 });
  const fixes = reconcile([long, short], [
    { name: long.file, size: 8_000, modifiedAt: NOW },
    { name: short.file, size: 1_000, modifiedAt: NOW },
  ], 'UTC', NOW);
  expect(fixes).toEqual([
    { kind: 'queue-interrupted', id: long.id, durationMs: 2_000 },
    { kind: 'drop', id: short.id, file: short.file },
  ]);
});

it('the clip being recorded right now is not touched, row or file', () => {
  const live = makeClip({ state: 'recording' });
  expect(reconcile([live], [], 'UTC', NOW, new Set([live.id]))).toEqual([]);
  // Even when its file is seen without the row.
  expect(reconcile([], [{ name: `${ID}.m4a`, size: 40_000, modifiedAt: NOW }], 'UTC', NOW,
                   new Set([ID]))).toEqual([]);
});

it('a cut-off recording whose file is not in the clips folder is flagged, not dropped, when it really started', () => {
  // Expo Go records outside the clips folder, so the file may be elsewhere.
  const started = makeClip({ state: 'recording', durationMs: 0 });
  const meta = { startedAt: started.startedAt, timeZone: started.timeZone };
  expect(reconcile([started], [], 'UTC', NOW, new Set(),
                   (id) => (id === started.id ? meta : null))).toEqual([{
    kind: 'flag-missing', id: started.id, reason: expect.stringMatching(/stopped while recording/),
  }]);
  // Without its details nothing shows it ever started: the row goes.
  expect(reconcile([started], [], 'UTC', NOW)).toEqual([{ kind: 'drop', id: started.id, file: null }]);
});

it('details left behind by a clip that is gone are removed at launch', async () => {
  const store = new MemoryStore();
  const files = new MemoryFiles();
  const queue = new UploadQueue(store, files, async () => ({ status: 201, body: '' }), {},
                                () => NOW);
  const kept = makeClip();
  await store.insert(kept);
  files.add(kept.file);
  await files.writeMeta(kept.id, { startedAt: kept.startedAt, timeZone: kept.timeZone });
  await files.writeMeta('gone', { startedAt: kept.startedAt, timeZone: 'UTC' });
  await queue.reconcile('UTC');
  expect(files.listMeta()).toEqual([kept.id]);
});

it('the queue applies the fixes, and the recovered clip is sent', async () => {
  const store = new MemoryStore();
  const files = new MemoryFiles();
  const sent: string[] = [];
  const queue = new UploadQueue(store, files, async (clip) => {
    sent.push(clip.id);
    return { status: 200, body: JSON.stringify({ id: clip.id }) };
  }, {}, () => NOW);
  files.add(`${ID}.m4a`, 40_000, NOW);
  await files.writeMeta(ID, { startedAt: new Date(NOW - 10_000).toISOString(), timeZone: 'UTC' });
  const gone = makeClip();
  await store.insert(gone);
  expect(await queue.reconcile('UTC')).toBe(2);
  expect((await store.all()).find((c) => c.id === gone.id)!.state).toBe('missing');
  await queue.run();
  expect(sent).toEqual([ID]);
  expect(files.exists(`${ID}.m4a`)).toBe(false);
  expect(files.readMeta(ID)).toBeNull();
});
