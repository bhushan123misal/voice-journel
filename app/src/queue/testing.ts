/** Fakes for tests: a store and a clips folder kept in memory. */
import { Clip, ClipFileInfo, ClipFiles, ClipMeta, ClipStore } from './types';

export class MemoryStore implements ClipStore {
  rows = new Map<string, Clip>();
  async all() {
    return [...this.rows.values()].map((c) => ({ ...c }));
  }
  async insert(clip: Clip) {
    if (this.rows.has(clip.id)) throw new Error(`duplicate ${clip.id}`);
    this.rows.set(clip.id, { ...clip });
  }
  async update(id: string, patch: Partial<Clip>) {
    const row = this.rows.get(id);
    if (row) this.rows.set(id, { ...row, ...patch });
  }
  async remove(id: string) {
    this.rows.delete(id);
  }
}

export class MemoryFiles implements ClipFiles {
  files = new Map<string, ClipFileInfo>();
  add(name: string, size = 20_000, modifiedAt = Date.UTC(2026, 10, 22, 8, 0, 0)) {
    this.files.set(name, { name, size, modifiedAt });
  }
  list() {
    return [...this.files.values()];
  }
  exists(name: string) {
    return this.files.has(name);
  }
  remove(name: string) {
    this.files.delete(name);
  }
  meta = new Map<string, ClipMeta>();
  async writeMeta(id: string, meta: ClipMeta) {
    this.meta.set(id, { ...meta });
  }
  readMeta(id: string) {
    return this.meta.get(id) ?? null;
  }
  removeMeta(id: string) {
    this.meta.delete(id);
  }
  listMeta() {
    return [...this.meta.keys()];
  }
  async adopt(_uri: string | null, name: string) {
    return this.files.has(name);
  }
}

let counter = 0;
export function makeClip(patch: Partial<Clip> = {}): Clip {
  counter += 1;
  const id = patch.id ?? `00000000-0000-4000-8000-${String(counter).padStart(12, '0')}`;
  return {
    id,
    file: `${id}.m4a`,
    startedAt: new Date(Date.UTC(2026, 10, 22, 8, 0, counter)).toISOString(),
    timeZone: 'Asia/Kolkata',
    durationMs: 3_000,
    state: 'queued',
    attempts: 0,
    nextAttemptAt: 0,
    lastError: null,
    ...patch,
  };
}
