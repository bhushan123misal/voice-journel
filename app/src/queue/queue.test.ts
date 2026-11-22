import { UploadQueue } from './queue';
import { makeClip, MemoryFiles, MemoryStore } from './testing';
import { Clip, UploadAnswer } from './types';

function setup(answers: (number | null)[]) {
  const store = new MemoryStore();
  const files = new MemoryFiles();
  const sent: string[] = [];
  let now = 1_000_000;
  const warnings: (string | null)[] = [];
  const queue = new UploadQueue(
    store,
    files,
    async (clip: Clip): Promise<UploadAnswer> => {
      sent.push(clip.id);
      const status = answers.length ? answers.shift()! : 201;
      if (status === null) throw new Error('offline');
      return { status, body: status === 422 ? '{"detail":"bad"}' : '{}' };
    },
    { settingsWarning: (m) => warnings.push(m) },
    () => now,
  );
  const add = async (patch: Partial<Clip> = {}) => {
    const clip = makeClip(patch);
    await store.insert(clip);
    files.add(clip.file);
    return clip;
  };
  return { store, files, sent, queue, add, warnings, advance: (ms: number) => { now += ms; } };
}

afterEach(() => jest.useRealTimers());

it('sends every clip once, oldest first, and deletes each file only after the server has it', async () => {
  const { queue, add, sent, store, files } = setup([]);
  const later = await add({ startedAt: '2026-11-22T09:00:00.000Z' });
  const earlier = await add({ startedAt: '2026-11-22T08:00:00.000Z' });
  await queue.run();
  expect(sent).toEqual([earlier.id, later.id]);
  expect(store.rows.size).toBe(0);
  expect(files.files.size).toBe(0);
});

it('a 200 for a clip the server already has also confirms it', async () => {
  const { queue, add, store, files } = setup([200]);
  await add();
  await queue.run();
  expect(store.rows.size).toBe(0);
  expect(files.files.size).toBe(0);
});

it('parks a refused clip, keeps its file, and moves on to the next', async () => {
  jest.useFakeTimers();
  const { queue, add, sent, store, files } = setup([422, 201]);
  const bad = await add();
  const good = await add();
  await queue.run();
  expect(sent).toEqual([bad.id, good.id]);
  expect(store.rows.get(bad.id)).toMatchObject({ state: 'parked', lastError: 'bad' });
  expect(files.exists(bad.file)).toBe(true);
  expect(store.rows.has(good.id)).toBe(false);
});

it('a clip waiting for a retry holds back the clips behind it, so they arrive in order', async () => {
  jest.useFakeTimers();
  const { queue, add, sent, store, advance } = setup([null, null]);
  const first = await add();
  const second = await add();
  await queue.run();
  expect(sent).toEqual([first.id]);
  expect(store.rows.get(first.id)).toMatchObject({ attempts: 1, state: 'queued' });
  expect(store.rows.get(first.id)!.nextAttemptAt).toBe(1_000_000 + 5_000);

  advance(5_000);
  await queue.run();
  expect(sent).toEqual([first.id, first.id]);
  expect(store.rows.get(first.id)!.attempts).toBe(2);
  expect(store.rows.get(first.id)!.nextAttemptAt).toBe(1_005_000 + 10_000);

  advance(10_000);
  await queue.run();
  expect(sent).toEqual([first.id, first.id, first.id, second.id]);
  expect(store.rows.size).toBe(0);
});

it('wrong settings keep retrying and raise a warning, which a success clears', async () => {
  jest.useFakeTimers();
  const { queue, add, warnings, advance } = setup([401, 201]);
  await add();
  await queue.run();
  expect(warnings[0]).toMatch(/Check the address and token/);
  advance(5_000);
  await queue.run();
  expect(warnings.at(-1)).toBeNull();
});

it('wakeUp makes a waiting clip due at once', async () => {
  jest.useFakeTimers();
  const { queue, add, sent } = setup([500]);
  const clip = await add();
  await queue.run();
  await queue.wakeUp();
  expect(sent).toEqual([clip.id, clip.id]);
});

it('only one upload runs at a time, and a second run call is not lost', async () => {
  const store = new MemoryStore();
  const files = new MemoryFiles();
  let inFlight = 0;
  let most = 0;
  const queue = new UploadQueue(store, files, async () => {
    inFlight += 1;
    most = Math.max(most, inFlight);
    await new Promise((r) => setTimeout(r, 5));
    inFlight -= 1;
    return { status: 201, body: '' };
  });
  const a = makeClip();
  await store.insert(a);
  files.add(a.file);
  const first = queue.run();
  const b = makeClip();
  await store.insert(b);
  files.add(b.file);
  await Promise.all([first, queue.run(), queue.run()]);
  expect(most).toBe(1);
  expect(store.rows.size).toBe(0);
});

it('a clip whose file is gone is flagged, not sent', async () => {
  const { queue, store, sent } = setup([]);
  const clip = makeClip();
  await store.insert(clip);
  await queue.run();
  expect(sent).toEqual([]);
  expect(store.rows.get(clip.id)!.state).toBe('missing');
});

it('retry and discard of a parked clip', async () => {
  jest.useFakeTimers();
  const { queue, add, store, files, sent } = setup([422, 201, 422]);
  const clip = await add();
  await queue.run();
  await queue.retryParked(clip.id);
  expect(sent).toEqual([clip.id, clip.id]);
  expect(store.rows.size).toBe(0);

  const other = await add();
  await queue.run();
  await queue.discard(other.id);
  expect(store.rows.size).toBe(0);
  expect(files.exists(other.file)).toBe(false);
});

it('discard never throws away a clip that is still waiting to be sent', async () => {
  jest.useFakeTimers();
  const { queue, add, store, files } = setup([null]);
  const clip = await add();
  await queue.run();
  await queue.discard(clip.id);
  expect(store.rows.has(clip.id)).toBe(true);
  expect(files.exists(clip.file)).toBe(true);
});
