> **Proposal for my decision, not approved.** Written on 2026-11-29. Where it differs from
> `docs/SPEC.md`, the spec wins until I approve a change.

# Phase 6 proposals: more languages, and daily digests

**Status:** proposal, written 2026-11-29. Nothing is built. Each part needs your approval
before any code changes, and each part lists the SPEC edits it needs.

**Scope:** SPEC section 8 lists both items under Phase 6. Neither proposal touches the one
open question in SPEC section 9 (whether audio is kept forever).

**Short version**

- **Languages:** switch the worker to the multilingual `small` model (`base` as fallback).
  It is the same size and speed class as `small.en`. Detect the language automatically, but
  only among a short list you set. Store the language on each note. Fix the search index,
  which today breaks words in scripts such as Devanagari. No app change is needed.
- **Digests:** just ask Claude. It works today, costs nothing, and changes no rule. If you
  want the digest to arrive by itself and you already pay for Claude Pro, add a Claude
  scheduled task. Do not build a server job that calls the Claude API: it is a paid
  service, and it adds a component, a key and an outbound connection.

---

## Part 1. More languages

### 1.1 What the code does today

- `server/diary/worker/transcriber.py` calls faster-whisper with `language="en"`, the voice
  filter on, 8-bit on CPU, 2 threads, `local_files_only=True`.
- `server/diary/worker/fetch_model.py` pins `small.en` and `base.en` to Hugging Face commits.
  Both commits are still the current ones on Hugging Face (checked today).
- `server/worker.Dockerfile` downloads both models at build time into `/models` and sets
  `HF_HUB_OFFLINE=1`. The worker has `network_mode: none`. So rule 6 already holds.
- `server/diary/core/migrations/0001_init.sql` makes the search index with
  `tokenize = 'porter unicode61'`.
- `server/diary/core/notes.py` `plain_words_query` splits the query with the regex `\w+`
  and quotes each word (rule 7). Both the App API and the MCP server use it.
- The notes table has a `model` column but no language column.
- Step 1.6 (the speed test on the CAX11) has not been run yet (README status).

### 1.2 Which model

Sizes are the `model.bin` files on Hugging Face (fp16; CTranslate2 turns them into 8-bit
when it loads them). Parameters and relative speed come from OpenAI's Whisper README.

| Model | Parameters | Download | Multilingual | OpenAI relative speed (GPU) | Fit for a CAX11 |
|---|---|---|---|---|---|
| `tiny` | 39 M | 76 MB | yes | ~10x | Fast, but poor accuracy |
| `base` | 74 M | 145 MB | yes | ~7x | **Fallback** |
| `small` | 244 M | 484 MB | yes | ~4x | **Recommended** |
| `small.en` (today) | 244 M | 484 MB | no | ~4x | English only |
| `medium` | 769 M | 1,528 MB | yes | ~2x | Probably too slow and too big. Must be measured |
| `turbo` (large-v3-turbo) | 809 M | 1,618 MB | yes | ~8x | Fast on GPU only. Its encoder is large-v3's. Not for 2 cores |
| `large-v3` | 1,550 M | 3,087 MB | yes | 1x | No |
| `distil-*` | | | no | | Built for English speech recognition |

Why `small`:

- It is the same architecture as `small.en`, so it has the same memory and the same time
  per 30-second window. What step 1.6 measures for `small.en` holds for `small`.
- OpenAI says the `.en` models are better for English "especially for the `tiny.en` and
  `base.en` models", and "the difference becomes less significant for the `small.en` and
  `medium.en` models". So English should lose little with `small`. Your own clips decide.
- OpenAI's model card says accuracy is uneven across languages, with "lower accuracy on
  low-resource and/or low-discoverability languages", and hallucination "may be worse" there.
  How good `small` is in your languages must be measured.

Speed and memory on the CAX11 **must be measured**. The only published CPU numbers are in
the faster-whisper README: the `small` model, 8-bit, beam 5, on an Intel Core i7-12700K with
8 threads, transcribed the 13-minute benchmark clip in 1 min 42 s with 1,477 MB of RAM.
The CAX11 has 2 shared Arm vCPUs, so expect it to be several times slower. Do not use the
`batch_size=8` mode: it needed 3,608 MB in the same benchmark. CTranslate2 lists AArch64 as
supported, and the current worker image already runs 8-bit on linux/arm64 (step 1.5 ran it
in containers on the Mac).

### 1.3 Detecting the language

How faster-whisper 1.2.1 does it (read from its source, the version in `uv.lock`):

- If `language` is not given, it detects the language from the first 30 seconds of speech,
  after the voice filter. It runs the encoder once for that, then again to transcribe.
  So detection adds about one encoder pass per note. On a short note that pass is most of
  the work, so short notes could take close to twice as long. **Must be measured.**
- `detect_language()` returns every language with its probability. Nothing in the API limits
  the choice to a list.

Options:

| Option | How | For | Against |
|---|---|---|---|
| A. Fixed language | One code in a setting, as today | No extra cost | Only one language |
| B. Free detection | `language=None` | No setup | Can pick any of ~99 languages. Short clips are where it goes wrong |
| **C. Detection within your list** | The worker calls `detect_language()`, keeps the most likely language from your list, then transcribes with it | Short clips can only land on a language you speak | One extra encoder pass |
| D. Language from the phone | The app sends a `language` field with each upload | No detection cost | A tap before each note, against SPEC 1 priority 1 ("Recording is instant"). Changes the app, the queue table, the upload and the API. A value the server no longer accepts gets 422, so the app parks the clip |

**Recommendation: C**, with a new worker setting `WHISPER_LANGUAGES`, for example `en,hi`.
With one code in the list (the default `en`), the worker skips detection and behaves exactly
as today. D can be added later if C turns out to be wrong too often.

### 1.4 Notes that mix languages

- Whisper writes one language per 30-second window. faster-whisper's `multilingual=True`
  detects again for each window, not for each sentence, and does not respect your list.
- Most notes are a few seconds long, so in practice each note gets one language.
- Switching language inside a sentence is not covered by OpenAI's model card. The output may
  come out in one script, in transliteration, or partly translated into English.
  **Must be measured** with your own mixed notes.
- **Recommendation:** store one language per note (the first window's). Leave
  `multilingual` off. A wrong result is corrected the way it is today: edit the text in the
  app. Note that there is no "transcribe again" flow: retry works only on failed notes
  (SPEC 5), and adding one would change the lifecycle.

### 1.5 Worker changes

- `Transcriber.transcribe` returns the text plus `language` and `language_probability`
  instead of a plain string. `FakeTranscriber` in `tests/test_worker.py` follows.
- `WhisperTranscriber` decodes the audio once (`faster_whisper.decode_audio`), detects within
  the list when it has more than one entry, then calls `transcribe(language=...)`.
- A clip with no speech at all must still work. Detection on an empty clip must be guarded
  and tested.
- At start, the worker refuses to run if a listed language is not in
  `model.supported_languages`, or if the list has more than English and the model is a
  `.en` one. It fails with a clear message, as it does today for a missing model.
- `lifecycle.finish` gets the two new values and writes them in the same transaction as the
  transcript, the status and the search entry (rule 1).
- `wait_for_schema` waits for schema version 2, not just "above 0". Otherwise a new worker
  that starts before the API has migrated would fail in `finish`, exit, and lose an attempt
  on that note when it restarts.
- `fetch_model.REVISIONS` gets two new pins:
  - `small`: `536b0662742c02347bc0e980a01041f333bce120`
  - `base`: `ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66`
- `deploy/worker.env.example` documents `WHISPER_MODEL=small` and `WHISPER_LANGUAGES`.
- When the vocabulary file (step 5.3) is built later, its hints should be names, or one list
  per language. A long English hint could pull a Hindi note toward English.

### 1.6 Database

One new migration, `0002_languages.sql`. I ran this exact SQL in a scratch database built
from `0001_init.sql`, inside the same `BEGIN IMMEDIATE ... COMMIT` that `migrate()` uses:

```sql
ALTER TABLE notes ADD COLUMN language TEXT;              -- e.g. 'en', 'hi'; NULL until done
ALTER TABLE notes ADD COLUMN language_probability REAL;
-- Every note so far was made by an English-only model.
UPDATE notes SET language = 'en', language_probability = 1.0
 WHERE status = 'done' AND model LIKE '%.en';
-- Rebuild the search index with the tokenizer from 1.7.
DROP TABLE notes_fts;
CREATE VIRTUAL TABLE notes_fts USING fts5 (
  text, tokenize = "porter unicode61 remove_diacritics 2 categories 'L* N* Co M*'");
INSERT INTO notes_fts (rowid, text)
  SELECT seq, COALESCE(transcript_edited, transcript_original, '') FROM notes WHERE status = 'done';
```

- The API applies it at start, as it does today. The worker waits for it (1.5). Until it
  runs, the MCP server answers "cannot be read right now", which Claude can retry.
- It changes no status, so rule 1 holds.
- The API's `note_out` adds `"language"`. Older app builds ignore an extra field.
- An edit keeps the detected language. If the language was wrong, the column stays wrong.

### 1.7 Search (FTS5)

I tested the current setup against Hindi, Marathi, Spanish, German, Japanese and English text
with SQLite 3.53.1 (the version in the server's Python).

**Problem found.** FTS5's `unicode61` tokenizer counts only the categories `L* N* Co` as
parts of a word. Vowel signs and the virama in Devanagari (and other Indic scripts) are
category `M`, so they split words. Python's `\w` has the same gap. Today:

- "मैंने" is stored as the fragments "म" and "न".
- Searching "माँ" (mother) finds the Hindi note and also an unrelated Marathi note, because
  both contain the fragment "म".

**Fix.** Two changes, which must ship together:

1. The tokenizer from 1.6: `categories 'L* N* Co M*'` keeps whole words.
2. `plain_words_query` splits on the same categories (letters, numbers, marks) with
   `unicodedata` instead of `\w+`. It still quotes every word, so FTS5 syntax stays inert
   (rule 7). I tested `"mom" OR x* NEAR(a b)`; it becomes plain quoted words.

Test results in the scratch database:

| Query | Today | New tokenizer, old query code | Both changes |
|---|---|---|---|
| माँ | 2 notes (1 wrong) | 0 | 1 (right) |
| मैंने | 2 notes (1 wrong) | 0 | 1 (right) |
| mom, calling | finds "call", "Called" | same | same |
| llame | finds "llamé" | same | same |

The middle column is why the two changes must ship together.

**Stemming.** SQLite's docs say the porter stemmer "is designed for use with English language
terms only". FTS5 has no stemmer for other languages. So:

- English keeps matching word forms ("bench" finds "benched"), as SPEC 3 promises.
- Other languages match whole words as written. Accents are ignored for Latin script
  (`remove_diacritics`). Spelling variants are not: "फोन" does not find "फ़ोन".
- Options considered:
  - **Whole words, as above (recommended).** Claude knows the grammar of your languages and
    can search several forms and both languages. The tool description says so (1.8).
  - A second index with the `trigram` tokenizer. It matches parts of words, so it catches
    some inflections. But queries shorter than 3 characters match nothing, every write
    touches two indexes, and it gives looser matches. Only if whole words prove too weak.
  - A Snowball stemmer as a compiled SQLite extension. Every image that reads or writes the
    index would need it. Too much for the gain.
- Chinese and Japanese do not work with `unicode61` at all: a whole sentence becomes one
  token. They would need the `trigram` tokenizer. Out of scope unless you speak them.

### 1.8 MCP tools

The three tools keep their names and parameters (SPEC 2.3). Only the text changes:

- `list_notes` and `search_notes` add a tag such as `[hi]` to a note that is not English.
  English notes look exactly as today.
- `get_note`'s header adds the language, for example "transcribed by small, in Hindi".
- `INSTRUCTIONS` and the `search_notes` description add: notes can be in these languages;
  search matches whole words as written outside English, so try other forms and the other
  language ("mom" and "माँ").
- The MCP server still opens the database read-only and still never sees audio (rule 2).
  It does not need `WHISPER_LANGUAGES`; each container keeps its own env file.

### 1.9 The app

No change is needed. The app uploads audio; the server finds the language. React Native
shows any script, and edits already go through `PATCH`. An optional later step: show the
language on the note detail screen from the new `language` field. No new library.

### 1.10 Docker image

The models are still downloaded at build time, so the worker still needs no network when it
runs (rule 6).

| Models baked into the image | Size of the models |
|---|---|
| Today: `small.en` + `base.en` | 634 MB |
| Replace with `small` + `base` | 634 MB (no change) |
| Both pairs, for an easy way back during the trial | 1,268 MB |
| Adding `medium` | +1,531 MB |

The 40 GB disk has room for any of these. **Recommendation:** ship both pairs while you
compare, then drop the `.en` pair.

### 1.11 Rules check

| Rule | Effect |
|---|---|
| 1. Status only in `lifecycle.py`, one transaction | Kept. The language is saved inside `finish` |
| 2. Sides meet only at `notes.db`, MCP read-only | Kept |
| 3. Bearer token on every route | Kept. No new route |
| 4. Idempotent uploads | Kept. Uploads do not change |
| 5. Days are `local_date` | Kept |
| 6. Worker has no network, models from disk | Kept. New models are baked in at build time |
| 7. Search is plain words | Kept. The new splitter still quotes every word |
| 8. No secrets | Kept. No new secret |

### 1.12 SPEC edits for you to approve

- 2.3, worker: "model small (multilingual), 8-bit on CPU (fallback base). It detects the
  language among those in `WHISPER_LANGUAGES`."
- 3, data model: add `language` and `language_probability`. The search index "matches English
  word forms; other languages match whole words".
- 10.4: the fallback becomes `base`.
- 8, Phase 6: mark "more languages" as planned.

### 1.13 Steps

1. You choose the languages for `WHISPER_LANGUAGES`, and record test clips: short and long,
   quiet and gym, with numbers and names, in each language, plus a few mixed ones.
2. Run step 1.6 with four models instead of two: `small.en`, `small`, `base.en`, `base`.
   Write down the time per audio minute, the peak memory, and the mistakes, per language.
   Measure the cost of detection on short clips.
3. Decide from those numbers. Edit the SPEC (1.12).
4. Migration `0002_languages.sql` and the new `plain_words_query`, with tests for Devanagari,
   accented Latin and rule 7. Check that the rebuilt index matches the notes table.
5. Worker: the transcriber result, detection within the list, the start checks, `finish`
   with the language, the two new pins. Fast tests with the fake transcriber; a slow test
   with one non-English fixture clip.
6. MCP: the language tag, the `get_note` header, the new instruction text. Update
   `test_mcp_reading.py`.
7. API: `language` in `note_out`. Update `test_api.py`.
8. Rebuild the worker image with both model pairs. Run `scripts/e2e.sh` and
   `deploy/check.sh`.
9. After a week of real use, set the model in `worker.env` and drop the unused pair from the
   image.

### 1.14 Must be measured

- Speed and peak memory of `small` and `base` on the CAX11.
- How much detection slows short notes.
- Accuracy in each of your languages, compared with `small.en` for English.
- What happens to your mixed-language notes.

---

## Part 2. Daily digests

### 2.1 What exists already

SPEC 1 already lists "What did I do today?" and "What do I still have to do?" as questions for
Claude. The MCP server's `INSTRUCTIONS` already tell Claude to list the whole day with
`list_notes` and to answer with what you did and what you still have to do. So a digest on
request works today. Phase 6 adds value only if the digest should **arrive by itself**, be
**kept**, or **show in the app**.

Two limits apply to every option:

- The MCP server must stay read-only (rule 2). Claude cannot save a digest on the server.
  SPEC 10.6 already says write tools would need a redesign.
- A to-do often spans days ("buy groceries tomorrow"). A good digest reads a few days back,
  not only the one day.

### 2.2 The options

| | A. Ask Claude | B. Claude scheduled task | C. Server job calling the Claude API | D1. Rule-based list in the app | D2. Local LLM on the server |
|---|---|---|---|---|---|
| Build | None | Set up in claude.ai, no code | New job, key, storage, endpoint | Small app change | New container and model |
| Extra cost | €0 | €0 if you already have Pro or higher. Not on Free | A few cents to about $3.30 a month (2.3). Needs a paid API account | €0 | €0, but uses the server's CPU and RAM |
| Notes leave the server | Only the days you ask about, to Anthropic | The days it reads, to Anthropic, every day | Every day, to Anthropic's API | No | No |
| Where the digest is kept and shown | In your Claude chat | In the task's run history on claude.ai | On the server; in the app and for Claude with new code | Computed on the phone when you open a day | On the server, as in C |
| SPEC rules touched | None | None on the server | Rule 2's shape, rule 3 (new route), rule 8 (new key), SPEC 2.3 and 6 | None. SPEC 2.2 screen text | New component. Its model must be baked in, like rule 6 |
| Quality | Good | Good | Good | Weak | Must be measured. Likely weak on 2 cores |

### A. Ask Claude (zero build)

- In Claude on the web, desktop or phone: "Digest for yesterday: what I did, and what is still
  open from the last week."
- It works on the Free plan. Free allows one custom connector, which is enough for this one.
- Privacy: the same read path as today. The text goes to Anthropic only when you ask. Chats
  follow your Claude privacy settings; on Free, Pro and Max you choose whether chats may be
  used for training.
- Optional small change (no new tool, no new flow): add a "digest" paragraph to
  `INSTRUCTIONS` in `server/diary/mcp/server.py` with the format you want (done, still to do,
  open thoughts) and the rule to look back 7 days for open to-dos. Then "digest for
  yesterday" is enough.

### B. Claude scheduled task (formerly "routines")

- A scheduled task runs a saved prompt in Anthropic's cloud on a schedule. With no repository
  selected it is a claude.ai chat task, which suits this.
- Prompt idea: "With the Voice diary connector, list yesterday's notes and the 7 days before.
  Write: done, still to do, open thoughts. Say which local date you covered."
- Plans: Pro, Max, Ultra, Team and Enterprise. It is in research preview, so behaviour and
  limits may change.
- Runs count against your plan's usage.
- All your connectors are attached by default, and the docs warn that Claude can use them,
  including writes, without asking. Remove every connector except Voice diary.
- The digest stays in the run's session on claude.ai. Do not add a repository: that would
  put diary text in GitHub.
- Days: rule 5 makes each note's day its `local_date`. A task fires at one UTC time, so pick a
  time when the day is over where you usually are. When you travel, "yesterday" can be
  cut short; the digest names the date it covered, and you can ask again (A). Notes still
  being transcribed are not shown yet.
- Check on the first run that the connector's sign-in works with no browser.

### C. Server job calling the Claude API

- It cannot run in the worker (no network, rule 6), the API (its network has no internet by
  design), or the MCP server (it must stay read-only). So it is a new component: a host cron
  job like `backup.sh`, or a new container with internet.
- It needs an Anthropic API key in a new gitignored env file (rule 8), and a new outbound
  connection from the app side. SPEC 2.3 and 6 would change.
- To show the digest in the app it needs a new API route behind `APP_TOKEN` (rule 3). To show
  it to Claude it needs a fourth MCP tool, or a change to `list_notes`.
- A stored digest keeps text from notes you later edit or delete. SPEC 4.3 says delete
  removes the row, the search entry and the audio; a digest would need a rule too.
- Privacy: every day's notes go to Anthropic's API, asked for or not. Anthropic deletes API
  inputs and outputs within 30 days, with exceptions (Usage Policy enforcement, law, or a
  different agreement). The consumer training setting does not apply to the API.
- It is a paid service. New API accounts get some free credits, but not for ever.

### D1. Rule-based list in the app

- When you open a day, the app picks out lines like "need to", "have to", "remember to",
  "tomorrow", and greys one out when a later note shares its main word ("call mom", then
  "called mom").
- No server change, no network, nothing leaves the phone or the server. It fits SPEC 1:
  to-dos are worked out from notes, not stored.
- Weak: phrase lists per language, many misses and false hits. It cannot judge whether
  something is really done. A helper, not a digest.

### D2. Local LLM on the server

- A small open model baked into its own image, with no network, run once a night.
- The CAX11 has 4 GB of RAM, shared with Whisper (about 1.5 GB at peak in the published
  benchmark), the API, the MCP server and Caddy, and only 2 cores. Speed, memory and quality
  **must be measured**. Small models are weak at mixed-language diaries. Not recommended now.

### 2.3 Cost estimate for C

Assumptions (estimates, not measurements):

- About 140 spoken words per minute of audio. At the planned 60 minutes a day that is about
  8,400 words, about 13,000 input tokens. At 30 minutes, about 7,000. Claude's newer
  tokenizer makes about 30% more tokens than the old one. Non-Latin scripts take more tokens
  per word. Count real days with the token-counting endpoint before trusting this.
- 500 tokens of instructions, 800 tokens of digest. "Thinking" tokens are billed as output;
  the second figure allows 2,000 of them.
- 30 digests a month. The Batch API halves the price, and a nightly job can wait for it.

Prices from Anthropic's pricing page today, per million tokens (input / output):
Haiku 5.5 $0.10 / $0.50 (prompts up to 100,000 tokens), Haiku 4.5 $1 / $5,
Sonnet 5.5 $2 / $10, Opus 5.5 $4 / $20.

| Model | 60 min a day | With 2,000 thinking tokens | With the Batch API |
|---|---|---|---|
| Haiku 5.5 | $0.05 a month | $0.08 | $0.03 to $0.04 |
| Haiku 4.5 | $0.53 | $0.82 | $0.26 to $0.41 |
| Sonnet 5.5 | $1.05 | $1.65 | $0.53 to $0.82 |
| Opus 5.5 | $2.10 | $3.30 | $1.05 to $1.65 |

At 30 minutes a day, roughly halve the input part. Small, but not zero, and it needs a card.

### 2.4 Recommendation

1. **Use A now.** Zero build, zero cost, no spec change, no rule touched. If you like, approve
   the small `INSTRUCTIONS` paragraph so a short question gives the format you want.
2. **Add B only if you already pay for Claude Pro or higher** and want the digest to arrive
   by itself. Keep only the Voice diary connector and no repository.
3. **Do not build C.** It breaks "no paid services", adds a component, a key and an outbound
   connection, and raises a new question about deleted notes.
4. **Consider D1 later** if you want to-do hints in the app without Claude.

### 2.5 Steps

For A:

1. Try it for a week with your own wording. Note what is missing from the answers.
2. If useful, approve the `INSTRUCTIONS` paragraph. It is one string in
   `server/diary/mcp/server.py` and a test in `test_mcp_reading.py` or the server tests.
   No SPEC change is needed, because the tools stay the same.

For B (only on a paid plan you already have):

1. claude.ai/code/routines: new scheduled task, no repository, daily, a few minutes past the
   hour (runs exactly on the hour can start late).
2. Paste the prompt from B. Remove every connector except Voice diary.
3. Click "Run now" once. Check the connector signs in and the digest covers the right date.

---

## Questions for you

1. Which languages should `WHISPER_LANGUAGES` list?
2. May I run the extended speed test (1.13 step 2) when the CAX11 is up?
3. Is a digest on request (A) enough, or must it arrive by itself (B)? Which Claude plan do you
   have?
4. If you ever want stored digests (C or D2): what should happen to a digest when you delete
   or edit a note it used?

## Sources

- faster-whisper README, CPU benchmark: https://github.com/SYSTRAN/faster-whisper
- faster-whisper 1.2.1 source, `faster_whisper/transcribe.py` (`transcribe`,
  `detect_language`, `multilingual`), read from the installed package in `server/.venv`
- OpenAI Whisper README, model table and `.en` note: https://github.com/openai/whisper
- OpenAI Whisper model card, accuracy by language and hallucination:
  https://github.com/openai/whisper/blob/main/model-card.md
- distil-large-v3 model card ("on English speech recognition"):
  https://huggingface.co/distil-whisper/distil-large-v3
- Model sizes and commits, Hugging Face API:
  https://huggingface.co/api/models/Systran/faster-whisper-small ,
  https://huggingface.co/api/models/Systran/faster-whisper-base (same pattern for the others;
  turbo is `mobiuslabsgmbh/faster-whisper-large-v3-turbo`)
- CTranslate2 hardware support (AArch64): https://opennmt.net/CTranslate2/hardware_support.html
- SQLite FTS5 tokenizers: https://sqlite.org/fts5.html#unicode61_tokenizer ,
  https://sqlite.org/fts5.html#porter_tokenizer , https://sqlite.org/fts5.html#the_trigram_tokenizer
- Anthropic API pricing and Batch API discount: https://platform.claude.com/docs/en/about-claude/pricing
- Claude scheduled tasks (formerly routines), plans, connectors, limits:
  https://code.claude.com/docs/en/routines
- Custom connectors, Free plan limit of one:
  https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp
- API data retention: https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data
- Consumer terms and the training setting: https://www.anthropic.com/news/updates-to-our-consumer-terms
- Local checks run for this proposal: FTS5 tokenizers and the migration above, in scratch
  databases with SQLite 3.53.1 (scripts in the scratchpad `ftstest` folder, not in the repo)
