import { answerIsFor, classify, errorDetail, retryDelay, uploadDeadlineMs } from './policy';
import { Fix, reconcile, recordingFix } from './reconcile';
import { Clip, ClipFiles, ClipStore, UploadAnswer, UploadClip } from './types';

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
  private wake = false;
  private timer: ReturnType<typeof setTimeout> | null = null;
  /** Gives up on the upload in flight, if there is one. */
  private giveUp: ((reason: string) => void) | null = null;

  constructor(
    private readonly store: ClipStore,
    private readonly files: ClipFiles,
    private readonly upload: UploadClip,
    private readonly events: QueueEvents = {},
    private readonly now: () => number = Date.now,
  ) {}

  /** Fixes rows and files at launch (implementation plan, step 3.4). */
  async reconcile(timeZone: string, recordingNow: ReadonlySet<string> = new Set()): Promise<number> {
    const rows = await this.store.all();
    const fixes = reconcile(rows, this.files.list(), timeZone, this.now(), recordingNow,
                            (id) => this.files.readMeta(id));
    await this.applyFixes(fixes);
    // Details left behind by a clip that is gone: the server confirmed it, or I
    // discarded it, and the app stopped before this file went.
    const kept = new Set([...rows.map((r) => r.id), ...fixes.map((f) => 'clip' in f ? f.clip.id : f.id),
                          ...recordingNow]);
    for (const id of this.files.listMeta()) {
      if (!kept.has(id) && !this.files.exists(`${id}.m4a`)) this.files.removeMeta(id);
    }
    if (fixes.length) this.events.changed?.();
    return fixes.length;
  }

  /**
   * Queues a recording that no recorder owns any more, as a launch does: when the app
   * comes back to the front. `owned` gives the ids being recorded or saved now. It is
   * read before and after the rows, so a clip that starts or ends meanwhile is left alone.
   */
  async recoverRecordings(owned: () => ReadonlySet<string>): Promise<number> {
    const before = new Set(owned());
    const rows = (await this.store.all()).filter((row) => row.state === 'recording');
    const after = owned();
    const files = new Map(this.files.list().map((file) => [file.name, file]));
    const fixes = rows
      .filter((row) => !before.has(row.id) && !after.has(row.id))
      .map((row) => recordingFix(row, files.get(row.file), this.files.readMeta(row.id)));
    await this.applyFixes(fixes);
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
        if (this.wake) await this.makeDue();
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
    // Done inside the run, so a try still going now is also due again when it ends.
    this.wake = true;
    await this.run();
  }

  /**
   * Gives up on the upload in flight, if any, for example when the settings change. It
   * counts as no answer: the clip stays and is sent again. A second copy is harmless,
   * because the server answers 200 for the same id and bytes.
   */
  abortUpload(reason: string): void {
    this.giveUp?.(reason);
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
      const size = this.files.list().find((file) => file.name === clip.file)?.size ?? 0;
      const answer = await this.send(clip, uploadDeadlineMs(size));
      status = answer.status;
      detail = errorDetail(answer.body);
      if ((status === 200 || status === 201) && !answerIsFor(answer.body, clip.id)) {
        // Not the server's note for this clip, so the clip stays and goes again.
        console.warn(`Upload of ${clip.id}: a ${status} that is not about this clip`);
        detail = `No answer: a ${status} came back that is not about this clip.`;
        status = null;
      }
    } catch (error) {
      detail = error instanceof Error && error.message ? `No answer: ${error.message}` : '';
    }
    await this.apply(clip, classify(status, detail));
    return true;
  }

  /** One try, given up after `deadline` ms or by abortUpload. Giving up rejects at once. */
  private async send(clip: Clip, deadline: number): Promise<UploadAnswer> {
    const controller = new AbortController();
    let giveUp: (reason: string) => void = () => undefined;
    const abandoned = new Promise<never>((_, reject) => {
      giveUp = (reason) => {
        controller.abort();
        reject(new Error(reason));
      };
    });
    const minutes = Math.ceil(deadline / 60_000);
    const timer = setTimeout(() => giveUp(`Stopped after ${minutes} minutes.`), deadline);
    this.giveUp = giveUp;
    try {
      const sending = this.upload(clip, controller.signal);
      // An answer after giving up is ignored; the next try gets the server's 200.
      sending.catch(() => undefined);
      return await Promise.race([sending, abandoned]);
    } finally {
      clearTimeout(timer);
      this.giveUp = null;
    }
  }

  private async makeDue(): Promise<void> {
    this.wake = false;
    for (const clip of await this.store.all()) {
      if (clip.state === 'queued' && clip.nextAttemptAt > this.now()) {
        await this.store.update(clip.id, { nextAttemptAt: this.now() });
      }
    }
  }

  private async applyFixes(fixes: Fix[]): Promise<void> {
    for (const fix of fixes) {
      if (fix.kind === 'add') await this.store.insert(fix.clip);
      if (fix.kind === 'flag-missing') {
        await this.store.update(fix.id, { state: 'missing',
                                          lastError: fix.reason ?? 'The file is gone from the phone.' });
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
