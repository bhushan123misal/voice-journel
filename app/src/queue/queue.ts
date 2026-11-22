import { classify, errorDetail, retryDelay } from './policy';
import { reconcile } from './reconcile';
import { Clip, ClipFiles, ClipStore, UploadClip } from './types';

export type QueueEvents = {
  /** Something in the queue changed: refresh what is shown. */
  changed?: () => void;
  /** The server's answer suggests wrong settings (401, 403, 404), or that is over. */
  settingsWarning?: (message: string | null) => void;
};

/**
 * The upload queue (SPEC section 2.2): one clip at a time, oldest first. A clip that
 * waits for a retry holds back the clips behind it, so they arrive in order. A parked
 * clip does not.
 */
export class UploadQueue {
  private running = false;
  private again = false;
  private timer: ReturnType<typeof setTimeout> | null = null;

  constructor(
    private readonly store: ClipStore,
    private readonly files: ClipFiles,
    private readonly upload: UploadClip,
    private readonly events: QueueEvents = {},
    private readonly now: () => number = Date.now,
  ) {}

  /** Fixes rows and files at launch (implementation plan, step 3.4). */
  async reconcile(timeZone: string, recordingNow: string | null = null): Promise<number> {
    const rows = await this.store.all();
    const fixes = reconcile(rows, this.files.list(), timeZone, this.now(), recordingNow,
                            (id) => this.files.readMeta(id));
    for (const fix of fixes) {
      if (fix.kind === 'add') await this.store.insert(fix.clip);
      if (fix.kind === 'flag-missing') {
        await this.store.update(fix.id, { state: 'missing', lastError: 'The file is gone from the phone.' });
      }
      if (fix.kind === 'queue-interrupted') {
        await this.store.update(fix.id, { state: 'queued', durationMs: fix.durationMs,
                                          nextAttemptAt: this.now() });
      }
      if (fix.kind === 'drop') {
        if (fix.file) this.files.remove(fix.file);
        this.files.removeMeta(fix.id);
        await this.store.remove(fix.id);
      }
    }
    // Details left behind by a clip that is gone: the server confirmed it, or I
    // discarded it, and the app stopped before this file went.
    const kept = new Set([...rows.map((r) => r.id), ...fixes.map((f) => 'clip' in f ? f.clip.id : f.id),
                          recordingNow]);
    for (const id of this.files.listMeta()) {
      if (!kept.has(id) && !this.files.exists(`${id}.m4a`)) this.files.removeMeta(id);
    }
    if (fixes.length) this.events.changed?.();
    return fixes.length;
  }

  /** Starts the queue, or makes a running queue look again when it is done. */
  async run(): Promise<void> {
    if (this.running) {
      this.again = true;
      return;
    }
    this.running = true;
    try {
      do {
        this.again = false;
        while (await this.step()) {
          // keep going while clips are sent or parked
        }
      } while (this.again);
    } finally {
      this.running = false;
    }
  }

  /** Makes every waiting clip due now: when the app opens, or on "retry now". */
  async wakeUp(): Promise<void> {
    for (const clip of await this.store.all()) {
      if (clip.state === 'queued' && clip.nextAttemptAt > this.now()) {
        await this.store.update(clip.id, { nextAttemptAt: this.now() });
      }
    }
    await this.run();
  }

  /** A parked clip goes back in the queue. */
  async retryParked(id: string): Promise<void> {
    await this.store.update(id, { state: 'queued', attempts: 0, nextAttemptAt: this.now(),
                                  lastError: null });
    this.events.changed?.();
    await this.run();
  }

  /** Throws a parked or missing clip away, file and all. */
  async discard(id: string): Promise<void> {
    const clip = (await this.store.all()).find((c) => c.id === id);
    if (!clip || (clip.state !== 'parked' && clip.state !== 'missing')) return;
    if (this.files.exists(clip.file)) this.files.remove(clip.file);
    this.files.removeMeta(id);
    await this.store.remove(id);
    this.events.changed?.();
  }

  stop(): void {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
  }

  /** Sends the oldest queued clip. Returns false when there is nothing to send now. */
  private async step(): Promise<boolean> {
    const queued = (await this.store.all())
      .filter((c) => c.state === 'queued')
      .sort((a, b) => a.startedAt.localeCompare(b.startedAt) || a.id.localeCompare(b.id));
    const clip = queued[0];
    if (!clip) return false;
    const wait = clip.nextAttemptAt - this.now();
    if (wait > 0) {
      this.schedule(wait);
      return false;
    }
    if (!this.files.exists(clip.file)) {
      await this.store.update(clip.id, { state: 'missing', lastError: 'The file is gone from the phone.' });
      this.events.changed?.();
      return true;
    }

    let status: number | null = null;
    let detail = '';
    try {
      const answer = await this.upload(clip);
      status = answer.status;
      detail = errorDetail(answer.body);
    } catch (error) {
      detail = error instanceof Error && error.message ? `No answer: ${error.message}` : '';
    }
    await this.apply(clip, classify(status, detail));
    return true;
  }

  private async apply(clip: Clip, outcome: ReturnType<typeof classify>): Promise<void> {
    if (outcome.kind === 'confirm') {
      // The row goes first. If the app stops before the file is deleted, the next
      // launch finds a file with no row and sends it again; the server answers 200.
      await this.store.remove(clip.id);
      if (this.files.exists(clip.file)) this.files.remove(clip.file);
      this.files.removeMeta(clip.id);
      this.events.settingsWarning?.(null);
    } else if (outcome.kind === 'park') {
      await this.store.update(clip.id, { state: 'parked', lastError: outcome.reason });
    } else {
      const attempts = clip.attempts + 1;
      await this.store.update(clip.id, {
        attempts,
        nextAttemptAt: this.now() + retryDelay(attempts),
        lastError: outcome.reason,
      });
      this.events.settingsWarning?.(outcome.settingsWarning ? outcome.reason : null);
    }
    this.events.changed?.();
  }

  private schedule(wait: number): void {
    if (this.timer) clearTimeout(this.timer);
    // iOS runs no timers while the app is suspended. This only helps while it is open.
    this.timer = setTimeout(() => {
      this.timer = null;
      void this.run();
    }, wait);
  }
}
