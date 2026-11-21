CREATE TABLE notes (
  seq                 INTEGER PRIMARY KEY,   -- internal row number, links to the search entry
  id                  TEXT NOT NULL UNIQUE,  -- UUID v4 from the app
  recorded_at         TEXT NOT NULL,         -- UTC
  timezone            TEXT NOT NULL,         -- IANA name
  local_date          TEXT NOT NULL,         -- YYYY-MM-DD at the place of recording
  duration_ms         INTEGER NOT NULL,
  audio_path          TEXT NOT NULL,         -- relative to the data folder
  audio_bytes         INTEGER NOT NULL,
  audio_sha256        TEXT NOT NULL,
  status              TEXT NOT NULL CHECK (status IN ('pending','transcribing','done','failed')),
  transcript_original TEXT,
  transcript_edited   TEXT,
  model               TEXT,
  attempts            INTEGER NOT NULL DEFAULT 0,
  last_error          TEXT,
  claimed_at          TEXT,
  created_at          TEXT NOT NULL,
  updated_at          TEXT NOT NULL
);

CREATE INDEX notes_status_created ON notes (status, created_at);
CREATE INDEX notes_local_date ON notes (local_date, recorded_at);

CREATE VIRTUAL TABLE notes_fts USING fts5 (text, tokenize = 'porter unicode61');
