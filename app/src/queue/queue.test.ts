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
      if (status === 200 || status === 201) return { status, body: JSON.stringify({ id: clip.id }) };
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
  const queue = new UploadQueue(store, files, async (clip) => {
    inFlight += 1;
    most = Math.max(most, inFlight);
    await new Promise((r) => setTimeout(r, 5));
    inFlight -= 1;
    return { status: 201, body: JSON.stringify({ id: clip.id }) };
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

describe('an upload that never answers', () => {
  function hanging() {
    const store = new MemoryStore();
    const files = new MemoryFiles();
    const signals: AbortSignal[] = [];
    let now = 1_000_000;
    let hang = 1;
    const queue = new UploadQueue(store, files, (clip, signal) => {
      signals.push(signal);
      if (hang > 0) {
        hang -= 1;
        return new Promise<UploadAnswer>(() => undefined);
      }
      return Promise.resolve({ status: 201, body: JSON.stringify({ id: clip.id }) });
    }, {}, () => now);
    return { store, files, signals, queue, advance: (ms: number) => { now += ms; } };
  }

  it('is given up at its deadline and counted as no answer: the clip stays and goes again', async () => {
    jest.useFakeTimers();
    const { store, files, signals, queue, advance } = hanging();
    const clip = makeClip();
    await store.insert(clip);
    files.add(clip.file, 2_000_000);
    const running = queue.run();
    // 2 minutes plus 1 minute per MB: 4 minutes for 2 MB.
    await jest.advanceTimersByTimeAsync(4 * 60_000 - 1);
    expect(signals[0]!.aborted).toBe(false);
    await jest.advanceTimersByTimeAsync(1);
    await running;
    expect(signals[0]!.aborted).toBe(true);
    expect(store.rows.get(clip.id)).toMatchObject({
      state: 'queued', attempts: 1, lastError: 'No answer: Stopped after 4 minutes.' });
    expect(files.exists(clip.file)).toBe(true);

    advance(5_000);
    await queue.run();
    expect(store.rows.size).toBe(0);
  });

  it('is given up at once when the settings change, and the clip is sent again at once', async () => {
    jest.useFakeTimers();
    const { store, files, signals, queue } = hanging();
    const clip = makeClip();
    await store.insert(clip);
    files.add(clip.file);
    const running = queue.run();
    await jest.advanceTimersByTimeAsync(0);
    expect(signals).toHaveLength(1);
    queue.abortUpload('Stopped for the new settings.');
    void queue.wakeUp();
    await running;
    expect(signals[0]!.aborted).toBe(true);
    expect(signals).toHaveLength(2);
    expect(store.rows.size).toBe(0);
    expect(files.exists(clip.file)).toBe(false);
  });
});

describe('a 201 or 200 that is not about this clip', () => {
  it.each([
    [201, JSON.stringify({ id: '00000000-0000-4000-8000-ffffffffffff' })],
    [200, '<html>Sign in to the Wi-Fi</html>'],
    [201, ''],
  ])('%i with %s is no answer: the clip is kept and sent again', async (status, body) => {
    jest.useFakeTimers();
    const warn = jest.spyOn(console, 'warn').mockImplementation(() => undefined);
    const store = new MemoryStore();
    const files = new MemoryFiles();
    const queue = new UploadQueue(store, files, async () => ({ status, body }), {}, () => 1_000);
    const clip = makeClip();
    await store.insert(clip);
    files.add(clip.file);
    await queue.run();
    expect(store.rows.get(clip.id)).toMatchObject({
      state: 'queued', attempts: 1, lastError: expect.stringMatching(/not about this clip/) });
    expect(files.exists(clip.file)).toBe(true);
    expect(warn).toHaveBeenCalledWith(expect.stringContaining(clip.id));
    warn.mockRestore();
  });
});

describe('recoverRecordings: a recording no recorder owns any more', () => {
  it('is queued when the app comes back, with its length guessed from the file', async () => {
    const { queue, store, files } = setup([]);
    const left = makeClip({ state: 'recording', durationMs: 0 });
    await store.insert(left);
    files.add(left.file, 12_000);
    expect(await queue.recoverRecordings(() => new Set())).toBe(1);
    expect(store.rows.get(left.id)).toMatchObject({ state: 'queued', durationMs: 3_000 });
  });

  it('leaves alone a clip a recorder owns, also one that starts or ends meanwhile', async () => {
    const { queue, store, files } = setup([]);
    const live = makeClip({ state: 'recording', durationMs: 0 });
    const ending = makeClip({ state: 'recording', durationMs: 0 });
    const starting = makeClip({ state: 'recording', durationMs: 0 });
    for (const clip of [live, ending, starting]) {
      await store.insert(clip);
      files.add(clip.file);
    }
    const calls = [new Set([live.id, ending.id]), new Set([live.id, starting.id])];
    expect(await queue.recoverRecordings(() => calls.shift()!)).toBe(0);
    expect([...store.rows.values()].map((c) => c.state)).toEqual(['recording', 'recording', 'recording']);
  });

  it('flags one whose file is elsewhere, drops one too short, and leaves other clips alone', async () => {
    const { queue, store, files } = setup([]);
    const elsewhere = makeClip({ state: 'recording', durationMs: 0 });
    await store.insert(elsewhere);
    await files.writeMeta(elsewhere.id, { startedAt: elsewhere.startedAt, timeZone: 'UTC' });
    const short = makeClip({ state: 'recording', durationMs: 0 });
    await store.insert(short);
    files.add(short.file, 400);
    const waiting = makeClip();
    await store.insert(waiting);
    expect(await queue.recoverRecordings(() => new Set())).toBe(2);
    expect(store.rows.get(elsewhere.id)).toMatchObject({
      state: 'missing', lastError: expect.stringMatching(/stopped while recording/) });
    expect(store.rows.has(short.id)).toBe(false);
    expect(files.exists(short.file)).toBe(false);
    expect(store.rows.get(waiting.id)).toMatchObject({ state: 'queued' });
  });
});
