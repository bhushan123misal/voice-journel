import * as SQLite from 'expo-sqlite';

import { Clip, ClipState, ClipStore } from './types';

/** The queue table (implementation plan, step 3.4). One row per clip on the phone. */
const SCHEMA = `
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS clips (
  id              TEXT PRIMARY KEY NOT NULL,
  file            TEXT NOT NULL,
  started_at      TEXT NOT NULL,
  time_zone       TEXT NOT NULL,
  duration_ms     INTEGER NOT NULL,
  state           TEXT NOT NULL,
  attempts        INTEGER NOT NULL DEFAULT 0,
  next_attempt_at INTEGER NOT NULL DEFAULT 0,
  last_error      TEXT
);
`;

type Row = {
  id: string;
  file: string;
  started_at: string;
  time_zone: string;
  duration_ms: number;
  state: ClipState;
  attempts: number;
  next_attempt_at: number;
  last_error: string | null;
};

const COLUMNS: Record<keyof Omit<Clip, 'id'>, keyof Row> = {
  file: 'file',
  startedAt: 'started_at',
  timeZone: 'time_zone',
  durationMs: 'duration_ms',
  state: 'state',
  attempts: 'attempts',
  nextAttemptAt: 'next_attempt_at',
  lastError: 'last_error',
};

function fromRow(row: Row): Clip {
  return {
    id: row.id,
    file: row.file,
    startedAt: row.started_at,
    timeZone: row.time_zone,
    durationMs: row.duration_ms,
    state: row.state,
    attempts: row.attempts,
    nextAttemptAt: row.next_attempt_at,
    lastError: row.last_error,
  };
}

export class SqliteClipStore implements ClipStore {
  private constructor(private readonly db: SQLite.SQLiteDatabase) {}

  static async open(name = 'queue.db'): Promise<SqliteClipStore> {
    const db = await SQLite.openDatabaseAsync(name);
    await db.execAsync(SCHEMA);
    return new SqliteClipStore(db);
  }

  async all(): Promise<Clip[]> {
    const rows = await this.db.getAllAsync<Row>('SELECT * FROM clips ORDER BY started_at, id');
    return rows.map(fromRow);
  }

  async insert(clip: Clip): Promise<void> {
    await this.db.runAsync(
      `INSERT INTO clips (id, file, started_at, time_zone, duration_ms, state, attempts,
                          next_attempt_at, last_error)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      clip.id, clip.file, clip.startedAt, clip.timeZone, clip.durationMs, clip.state,
      clip.attempts, clip.nextAttemptAt, clip.lastError,
    );
  }

  async update(id: string, patch: Partial<Omit<Clip, 'id'>>): Promise<void> {
    const keys = Object.keys(patch) as (keyof typeof COLUMNS)[];
    if (!keys.length) return;
    const sets = keys.map((key) => `${COLUMNS[key]} = ?`).join(', ');
    const values = keys.map((key) => patch[key] ?? null);
    await this.db.runAsync(`UPDATE clips SET ${sets} WHERE id = ?`, ...values, id);
  }

  async remove(id: string): Promise<void> {
    await this.db.runAsync('DELETE FROM clips WHERE id = ?', id);
  }
}
