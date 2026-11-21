from __future__ import annotations

from diary.core import lifecycle, notes
from diary.core.lifecycle import Outcome
from diary.core.migrate import migrate, schema_version
from diary.core.timeutil import local_date, parse_instant, to_iso

NOW = "2026-11-22T03:00:00.000Z"


def status(conn, note_id):
    return notes.get(conn, note_id)["status"]


def fts_count(conn):
    return conn.execute("SELECT count(*) FROM notes_fts").fetchone()[0]


def test_migrate_is_repeatable(conn):
    assert schema_version(conn) == 1
    assert migrate(conn) == 1


def test_claims_never_return_the_same_note(conn, add_note):
    first, second = add_note(), add_note()
    assert lifecycle.claim(conn, NOW)["id"] == first  # oldest first
    assert lifecycle.claim(conn, NOW)["id"] == second
    assert lifecycle.claim(conn, NOW) is None


def test_claim_counts_an_attempt(conn, add_note):
    note_id = add_note()
    claimed = lifecycle.claim(conn, NOW)
    assert (claimed["status"], claimed["attempts"], claimed["claimed_at"]) == (
        "transcribing", 1, NOW)
    assert status(conn, note_id) == "transcribing"


def test_finish_saves_transcript_and_search_entry(conn, add_note):
    note_id = add_note()
    lifecycle.claim(conn, NOW)
    assert lifecycle.finish(conn, note_id, "Called mom.", "small.en", NOW) is True
    row = notes.get(conn, note_id)
    assert (row["status"], row["transcript_original"], row["model"]) == (
        "done", "Called mom.", "small.en")
    assert [r["id"] for r in notes.search(conn, "mom")] == [note_id]


def test_third_failure_ends_in_failed_and_retry_requeues(conn, add_note):
    note_id = add_note()
    for expected in ("pending", "pending", "failed"):
        lifecycle.claim(conn, NOW)
        assert lifecycle.fail(conn, note_id, "boom", NOW) == expected
    row = notes.get(conn, note_id)
    assert (row["status"], row["attempts"], row["last_error"]) == ("failed", 3, "boom")
    assert lifecycle.claim(conn, NOW) is None  # failed notes are not claimed

    assert lifecycle.retry(conn, note_id, NOW) is Outcome.OK
    row = notes.get(conn, note_id)
    assert (row["status"], row["attempts"], row["last_error"]) == ("pending", 0, None)


def test_retry_only_from_failed(conn, add_note):
    note_id = add_note()
    assert lifecycle.retry(conn, note_id, NOW) is Outcome.WRONG_STATE
    assert lifecycle.retry(conn, "missing", NOW) is Outcome.NOT_FOUND


def test_reset_at_start_counts_like_an_error(conn, add_note):
    note_id = add_note()
    lifecycle.claim(conn, NOW)
    assert lifecycle.reset_at_start(conn, NOW) == 1
    row = notes.get(conn, note_id)
    assert (row["status"], row["attempts"], row["last_error"]) == (
        "pending", 1, lifecycle.ABANDONED)

    lifecycle.claim(conn, NOW)
    lifecycle.reset_at_start(conn, NOW)
    lifecycle.claim(conn, NOW)
    lifecycle.reset_at_start(conn, NOW)
    assert status(conn, note_id) == "failed"


def test_release_gives_the_attempt_back(conn, add_note):
    note_id = add_note()
    lifecycle.claim(conn, NOW)
    assert lifecycle.release(conn, note_id, NOW) is True
    row = notes.get(conn, note_id)
    assert (row["status"], row["attempts"]) == ("pending", 0)


def test_finish_after_delete_changes_nothing(conn, add_note):
    note_id = add_note()
    lifecycle.claim(conn, NOW)
    assert lifecycle.delete(conn, note_id) == f"audio/2026/11/{note_id}.m4a"
    assert lifecycle.finish(conn, note_id, "text", "small.en", NOW) is False
    assert notes.get(conn, note_id) is None
    assert fts_count(conn) == 0


def test_delete_works_in_every_state(conn, add_note):
    pending, transcribing, done, failed = add_note(), add_note(), add_note(), add_note()
    conn.execute("UPDATE notes SET status = 'failed' WHERE id = ?", (failed,))
    conn.execute("UPDATE notes SET status = 'done' WHERE id = ?", (done,))
    conn.execute("UPDATE notes SET status = 'transcribing' WHERE id = ?", (transcribing,))
    for note_id in (pending, transcribing, done, failed):
        assert lifecycle.delete(conn, note_id) is not None
    assert conn.execute("SELECT count(*) FROM notes").fetchone()[0] == 0
    assert lifecycle.delete(conn, pending) is None


def test_edit_only_on_done_and_search_follows(conn, add_note):
    note_id = add_note()
    assert lifecycle.edit(conn, note_id, "x", NOW) is Outcome.WRONG_STATE
    lifecycle.claim(conn, NOW)
    lifecycle.finish(conn, note_id, "Bench forty five kilos", "small.en", NOW)

    assert lifecycle.edit(conn, note_id, "Squat sixty kilos", NOW) is Outcome.OK
    row = notes.get(conn, note_id)
    assert row["transcript_original"] == "Bench forty five kilos"
    assert notes.effective_text(row) == "Squat sixty kilos"
    assert [r["id"] for r in notes.search(conn, "squat")] == [note_id]
    assert notes.search(conn, "bench") == []
    assert fts_count(conn) == 1


def test_search_matches_word_forms(conn, add_note):
    note_id = add_note()
    lifecycle.claim(conn, NOW)
    lifecycle.finish(conn, note_id, "I benched 45 kg today", "small.en", NOW)
    assert [r["id"] for r in notes.search(conn, "bench")] == [note_id]
    assert [r["id"] for r in notes.search(conn, "benching")] == [note_id]


def test_search_treats_punctuation_as_plain_text(conn, add_note):
    note_id = add_note()
    lifecycle.claim(conn, NOW)
    lifecycle.finish(conn, note_id, "Called mom about the trip", "small.en", NOW)
    for query in ('mom"', "(mom", "trip: mom*", "-mom", "mom NEAR trip)"):
        assert [r["id"] for r in notes.search(conn, query)] in ([note_id], [])
    for query in ('mom"', "(mom", "trip: mom*", "-mom"):
        assert [r["id"] for r in notes.search(conn, query)] == [note_id]
    # "AND" is an ordinary word here, and the note does not contain it.
    assert notes.search(conn, "mom AND trip") == []
    assert notes.search(conn, "!!!") == []


def test_local_date_uses_the_place_of_recording():
    moment = parse_instant("2026-11-22T23:30:00+05:30")  # 18:00 UTC
    assert to_iso(moment) == "2026-11-22T18:00:00.000Z"
    assert local_date(moment, "Asia/Kolkata") == "2026-11-22"
    assert local_date(moment, "Asia/Tokyo") == "2026-11-23"


def test_list_is_newest_first_and_pages(conn, add_note):
    ids = [
        add_note(recorded_at=f"2026-11-2{day}T05:00:00.000Z", local_date=f"2026-11-2{day}")
        for day in (0, 1, 2)
    ]
    page, cursor = notes.list_notes(conn, limit=2)
    assert [r["id"] for r in page] == [ids[2], ids[1]]
    page, cursor = notes.list_notes(conn, limit=2, cursor=cursor)
    assert ([r["id"] for r in page], cursor) == ([ids[0]], None)

    page, _ = notes.list_notes(conn, start_date="2026-11-21", end_date="2026-11-21")
    assert [r["id"] for r in page] == [ids[1]]
