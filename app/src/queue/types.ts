/** One clip on the phone, from the moment recording starts until the server has it. */

export type ClipState =
  /** Being recorded now, or the app stopped while it was being recorded. */
  | 'recording'
  /** Waiting to be uploaded, or waiting for its next try. */
  | 'queued'
  /** The server refused it. Kept on the phone until I retry or discard it. */
  | 'parked'
  /** The row is here but the file is gone. */
  | 'missing';

export type Clip = {
  /** UUID v4, lowercase. Also the note's id on the server and the file's name. */
  id: string;
  /** The file's name in the clips folder, such as "<id>.m4a". */
  file: string;
  /** When recording started, UTC ISO 8601. */
  startedAt: string;
  /** IANA time zone of the phone when recording started. */
  timeZone: string;
  durationMs: number;
  state: ClipState;
  /** Failed tries since the last success or manual retry. */
  attempts: number;
  /** Epoch milliseconds. The clip is not tried before this. */
  nextAttemptAt: number;
  lastError: string | null;
};

/** Where clip rows live. The app uses SQLite; tests use memory. */
export interface ClipStore {
  all(): Promise<Clip[]>;
  insert(clip: Clip): Promise<void>;
  update(id: string, patch: Partial<Omit<Clip, 'id'>>): Promise<void>;
  remove(id: string): Promise<void>;
}

export type ClipFileInfo = { name: string; size: number; modifiedAt: number };

/** Kept next to each clip as <id>.json, so a clip that loses its row keeps its day. */
export type ClipMeta = { startedAt: string; timeZone: string };

/** The clips folder. */
export interface ClipFiles {
  /** The audio files (.m4a). */
  list(): ClipFileInfo[];
  exists(name: string): boolean;
  remove(name: string): void;
  writeMeta(id: string, meta: ClipMeta): Promise<void>;
  readMeta(id: string): ClipMeta | null;
  removeMeta(id: string): void;
  /** Ids that have a .json file. */
  listMeta(): string[];
  /**
   * Moves a finished recording from where the recorder put it into the clips folder,
   * under `name` (SPEC 2.2: "on stop, move the file to the documents directory").
   * Returns false if there is no file at either place.
   */
  adopt(uri: string | null, name: string): Promise<boolean>;
}

export type UploadAnswer = { status: number; body: string };

/**
 * Sends one clip. Resolves with any HTTP answer; rejects only if none came back.
 * `signal` is aborted when the queue gives up on this try.
 */
export type UploadClip = (clip: Clip, signal: AbortSignal) => Promise<UploadAnswer>;

export const MIN_CLIP_MS = 500;
export const MAX_CLIP_MS = 30 * 60_000;
/** 32 kbit/s AAC is about 4 bytes per millisecond. Used only when the length is lost. */
export const BYTES_PER_MS = 4;
