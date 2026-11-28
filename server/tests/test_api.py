from __future__ import annotations

import asyncio
import sqlite3
import uuid
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

import diary.api.app as app_module
from diary.api.app import MAX_UPLOAD_BYTES, create_app
from diary.core import lifecycle, notes
from diary.core.db import connect

from .conftest import TOKEN

AUTH = {"Authorization": f"Bearer {TOKEN}"}
NOW = "2026-11-22T03:00:00.000Z"


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture
def db(settings, client):
    connection = connect(settings.db_path)
    yield connection
    connection.close()


def form(note_id=None, **overrides):
    data = {
        "id": note_id or str(uuid.uuid4()),
        "recorded_at": "2026-11-22T07:05:00+05:30",
        "timezone": "Asia/Kolkata",
        "duration_ms": "2700",
    }
    data.update(overrides)
    return data


def upload(client, audio, note_id=None, headers=AUTH, **overrides):
    return client.post(
        "/v1/notes",
        data=form(note_id, **overrides),
        files={"audio": ("clip.m4a", audio, "audio/mp4")},
        headers=headers,
    )


def make_done(db, note_id, text="Bench forty five kilos for three reps."):
    assert lifecycle.claim(db, NOW)["id"] == note_id
    assert lifecycle.finish(db, note_id, text, "small.en", NOW)


def audio_files(settings):
    return [p for p in settings.audio_dir.rglob("*") if p.is_file()]


def test_upload_201_then_200_then_409(client, settings, clip, other_clip):
    note_id = str(uuid.uuid4())
    first = upload(client, clip, note_id)
    assert first.status_code == 201
    body = first.json()
    assert (body["id"], body["status"], body["local_date"]) == (note_id, "pending", "2026-11-22")
    assert body["recorded_at"] == "2026-11-22T01:35:00.000Z"
    assert "audio_path" not in body
    stored = settings.audio_dir / "2026" / "11" / f"{note_id}.m4a"
    assert stored.read_bytes() == clip

    assert upload(client, clip, note_id).status_code == 200
    assert upload(client, other_clip, note_id).status_code == 409
    assert stored.read_bytes() == clip
    assert audio_files(settings) == [stored]


def test_file_that_is_not_audio_gets_400_and_leaves_nothing(client, settings):
    response = upload(client, b"this is a text file, not audio" * 50)
    assert response.status_code == 400
    assert audio_files(settings) == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"id": "not-a-uuid"},
        {"id": str(uuid.uuid1())},
        {"recorded_at": "2026-11-22T07:05:00"},
        {"recorded_at": "yesterday"},
        {"timezone": "Mars/Olympus"},
        {"duration_ms": "499"},
        {"duration_ms": "1802001"},
        {"duration_ms": "abc"},
    ],
)
def test_bad_fields_get_422(client, settings, clip, overrides):
    assert upload(client, clip, **overrides).status_code == 422
    assert audio_files(settings) == []


def test_upload_over_the_size_limit_gets_413(client, settings):
    big = b"\0" * (MAX_UPLOAD_BYTES + 2 * 1024 * 1024)
    assert upload(client, big).status_code == 413
    assert audio_files(settings) == []


def test_token_is_required_everywhere_except_healthz(client, clip):
    note_id = str(uuid.uuid4())
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": TOKEN}):
        assert upload(client, clip, note_id, headers=headers).status_code == 401
        assert client.get("/v1/notes", headers=headers).status_code == 401
        assert client.get(f"/v1/notes/{note_id}", headers=headers).status_code == 401
        assert client.get(f"/v1/notes/{note_id}/audio", headers=headers).status_code == 401
        assert client.patch(f"/v1/notes/{note_id}", json={"text": "x"},
                            headers=headers).status_code == 401
        assert client.delete(f"/v1/notes/{note_id}", headers=headers).status_code == 401
        assert client.post(f"/v1/notes/{note_id}/retry", headers=headers).status_code == 401
    assert client.get("/v1/healthz").status_code == 200


def test_get_list_and_date_filter(client, clip, other_clip):
    older = upload(client, clip, recorded_at="2026-11-21T22:00:00+05:30").json()["id"]
    newer = upload(client, other_clip).json()["id"]

    assert client.get(f"/v1/notes/{newer}", headers=AUTH).json()["id"] == newer
    assert client.get(f"/v1/notes/{uuid.uuid4()}", headers=AUTH).status_code == 404

    listing = client.get("/v1/notes", headers=AUTH).json()
    assert [n["id"] for n in listing["notes"]] == [newer, older]
    assert listing["next_cursor"] is None

    page = client.get("/v1/notes?limit=1", headers=AUTH).json()
    assert [n["id"] for n in page["notes"]] == [newer]
    rest = client.get(f"/v1/notes?limit=1&cursor={page['next_cursor']}", headers=AUTH).json()
    assert [n["id"] for n in rest["notes"]] == [older]

    one_day = client.get("/v1/notes?start_date=2026-11-21&end_date=2026-11-21", headers=AUTH)
    assert [n["id"] for n in one_day.json()["notes"]] == [older]
    assert client.get("/v1/notes?start_date=tomorrow", headers=AUTH).status_code == 422
    assert client.get("/v1/notes?cursor=garbage", headers=AUTH).status_code == 422


def test_audio_download_supports_ranges(client, clip):
    note_id = upload(client, clip).json()["id"]
    full = client.get(f"/v1/notes/{note_id}/audio", headers=AUTH)
    assert (full.status_code, full.content) == (200, clip)
    assert full.headers["content-type"] == "audio/mp4"

    part = client.get(f"/v1/notes/{note_id}/audio", headers={**AUTH, "Range": "bytes=0-99"})
    assert (part.status_code, part.content) == (206, clip[:100])
    assert client.get(f"/v1/notes/{uuid.uuid4()}/audio", headers=AUTH).status_code == 404


def test_edit_only_done_notes(client, db, clip):
    note_id = upload(client, clip).json()["id"]
    url = f"/v1/notes/{note_id}"
    assert client.patch(url, json={"text": "new"}, headers=AUTH).status_code == 409

    make_done(db, note_id)
    assert client.patch(url, json={"text": "   "}, headers=AUTH).status_code == 422
    edited = client.patch(url, json={"text": "Squat sixty kilos."}, headers=AUTH)
    assert edited.status_code == 200
    assert (edited.json()["text"], edited.json()["edited"]) == ("Squat sixty kilos.", True)
    assert [r["id"] for r in notes.search(db, "squat")] == [note_id]
    assert notes.search(db, "bench") == []
    assert client.patch(f"/v1/notes/{uuid.uuid4()}", json={"text": "x"},
                        headers=AUTH).status_code == 404


def test_delete_removes_row_search_entry_and_file(client, db, settings, clip):
    note_id = upload(client, clip).json()["id"]
    make_done(db, note_id)
    assert client.delete(f"/v1/notes/{note_id}", headers=AUTH).status_code == 204
    assert client.get(f"/v1/notes/{note_id}", headers=AUTH).status_code == 404
    assert notes.search(db, "bench") == []
    assert audio_files(settings) == []
    assert client.delete(f"/v1/notes/{note_id}", headers=AUTH).status_code == 404


def test_delete_during_transcription_stays_deleted(client, db, settings, clip):
    note_id = upload(client, clip).json()["id"]
    lifecycle.claim(db, NOW)
    assert client.delete(f"/v1/notes/{note_id}", headers=AUTH).status_code == 204
    assert lifecycle.finish(db, note_id, "late transcript", "small.en", NOW) is False
    assert notes.search(db, "late") == []
    assert audio_files(settings) == []


def test_retry_only_failed_notes(client, db, clip):
    note_id = upload(client, clip).json()["id"]
    url = f"/v1/notes/{note_id}/retry"
    assert client.post(url, headers=AUTH).status_code == 409
    for _ in range(3):
        lifecycle.claim(db, NOW)
        lifecycle.fail(db, note_id, "boom", NOW)
    retried = client.post(url, headers=AUTH)
    assert retried.status_code == 200
    assert (retried.json()["status"], retried.json()["attempts"]) == ("pending", 0)
    assert client.post(f"/v1/notes/{uuid.uuid4()}/retry", headers=AUTH).status_code == 404


def test_healthz_reports_ages(client, settings, clip):
    empty = client.get("/v1/healthz").json()
    assert empty.keys() == {"status", "database", "worker_heartbeat_age_s",
                            "oldest_unfinished_age_s", "backup_ok", "backup_age_h",
                            "disk_used_pct"}  # nothing about notes themselves (rule 3)
    assert empty["status"] == "ok" and empty["database"] is True
    assert empty["worker_heartbeat_age_s"] is None and empty["oldest_unfinished_age_s"] is None
    upload(client, clip)
    settings.heartbeat_path.write_text("now")
    busy = client.get("/v1/healthz").json()
    assert busy["worker_heartbeat_age_s"] is not None
    assert busy["oldest_unfinished_age_s"] is not None


def test_app_refuses_to_start_without_a_long_token(settings):
    from dataclasses import replace

    with pytest.raises(RuntimeError):
        create_app(replace(settings, app_token="short"))


# --- Edge cases found by the PR #1 reviews ---------------------------------------------------


MB = 1024 * 1024


def raw_post(app, headers, chunks):
    """Call the ASGI app directly with a chunked body (no Content-Length).

    Returns the response status and how many body bytes the app pulled in.
    """
    consumed, status, source = 0, None, iter(chunks)

    async def receive():
        nonlocal consumed
        chunk = next(source, None)
        if chunk is None:
            return {"type": "http.request", "body": b"", "more_body": False}
        consumed += len(chunk)
        return {"type": "http.request", "body": chunk, "more_body": True}

    async def send(message):
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
        "scheme": "http", "path": "/v1/notes", "raw_path": b"/v1/notes", "query_string": b"",
        "root_path": "", "client": ("test", 1), "server": ("test", 80),
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
    }
    asyncio.run(app(scope, receive, send))
    return status, consumed


def multipart_chunks(file_mb: int):
    boundary = "XYZ"
    head = "".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
        for k, v in form().items()
    )
    head += (f'--{boundary}\r\nContent-Disposition: form-data; name="audio"; '
             'filename="clip.m4a"\r\nContent-Type: audio/mp4\r\n\r\n')
    zeros = b"\0" * MB
    return ({"content-type": f"multipart/form-data; boundary={boundary}"},
            [head.encode(), *([zeros] * file_mb), f"\r\n--{boundary}--\r\n".encode()])


def test_docs_and_schema_pages_are_closed(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 401, path  # no token: refused outright
        assert client.get(path, headers=AUTH).status_code == 404, path  # and turned off


def test_upload_without_token_is_refused_before_the_body_is_read(settings, client):
    headers, chunks = multipart_chunks(5)
    status, consumed = raw_post(client.app, headers, chunks)
    assert status == 401
    assert consumed == 0


def test_chunked_upload_stops_at_the_limit(settings, client):
    headers, chunks = multipart_chunks(25)
    status, consumed = raw_post(client.app, {**headers, "authorization": f"Bearer {TOKEN}"},
                                chunks)
    assert status == 413
    assert consumed <= MAX_UPLOAD_BYTES + 2 * MB
    assert audio_files(settings) == []


def test_failed_commit_leaves_no_audio_file(settings, clip, monkeypatch):
    @contextmanager
    def commit_fails(conn):
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        finally:
            conn.execute("ROLLBACK")
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(app_module, "transaction", commit_fails)
    with TestClient(create_app(settings), raise_server_exceptions=False) as test_client:
        assert upload(test_client, clip).status_code == 500
    assert audio_files(settings) == []


def test_new_month_folders_are_synced_before_the_answer(client, settings, clip, monkeypatch):
    synced = []
    monkeypatch.setattr(app_module, "_fsync_dir", lambda path: synced.append(path))
    assert upload(client, clip).status_code == 201
    audio = settings.audio_dir
    assert {audio, audio / "2026", audio / "2026" / "11"} <= set(synced)


def test_errors_do_not_show_server_paths(client, settings):
    detail = upload(client, b"this is a text file, not audio" * 50).json()["detail"]
    assert str(settings.data_dir) not in detail
    assert ".incoming" not in detail


def test_startup_tolerates_stray_entries_in_incoming(settings):
    settings.incoming_dir.mkdir(parents=True)
    (settings.incoming_dir / "stray-folder").mkdir()
    (settings.incoming_dir / "old.part").write_bytes(b"x")
    with TestClient(create_app(settings)) as test_client:
        assert test_client.get("/v1/healthz").status_code == 200
    assert (settings.incoming_dir / "stray-folder").is_dir()
    assert not (settings.incoming_dir / "old.part").exists()


def test_reupload_right_after_delete_keeps_its_audio(client, db, settings, clip, monkeypatch):
    """The phone re-sends a note in the moment between the delete's commit and the file removal."""
    note_id = upload(client, clip).json()["id"]
    real_delete = lifecycle.delete
    audio_path = f"audio/2026/11/{note_id}.m4a"

    def delete_then_reupload(conn, deleted_id):
        result = real_delete(conn, deleted_id)
        # The same note arrives again: a new file at the same path and a new pending row.
        (settings.data_dir / audio_path).write_bytes(clip)
        lifecycle.insert_pending(
            db, id=note_id, recorded_at="2026-11-22T01:35:00.000Z", timezone="Asia/Kolkata",
            local_date="2026-11-22", duration_ms=2700, audio_path=audio_path,
            audio_bytes=len(clip), audio_sha256="0" * 64, now=NOW,
        )
        return result

    monkeypatch.setattr(lifecycle, "delete", delete_then_reupload)
    assert client.delete(f"/v1/notes/{note_id}", headers=AUTH).status_code == 204
    assert notes.get(db, note_id)["status"] == "pending"
    assert (settings.data_dir / audio_path).read_bytes() == clip


def test_healthz_reports_the_last_backup_and_the_disk(client, settings):
    first = client.get("/v1/healthz").json()
    assert first["backup_ok"] is None and first["backup_age_h"] is None
    assert 0 <= first["disk_used_pct"] <= 100

    settings.backup_status_path.write_text("ok 2000-01-01T03:30:00Z\n")
    old = client.get("/v1/healthz").json()
    assert old["backup_ok"] is True and old["backup_age_h"] > 24

    settings.backup_status_path.write_text("failed 2000-01-01T03:30:00Z upload of the audio\n")
    assert client.get("/v1/healthz").json()["backup_ok"] is False

    settings.backup_status_path.write_text("garbage")
    assert client.get("/v1/healthz").json()["backup_ok"] is None


def test_the_disk_counts_as_full_when_its_files_run_out(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from diary.api import app as api

    def statvfs(blocks_free, files_free):
        return lambda path: SimpleNamespace(f_blocks=1000, f_bfree=blocks_free,
                                            f_bavail=blocks_free, f_files=100,
                                            f_ffree=files_free)
    monkeypatch.setattr(api.os, "statvfs", statvfs(900, 3))
    assert api.disk_used_pct(tmp_path) == 97  # space left, but almost no inodes
    monkeypatch.setattr(api.os, "statvfs", statvfs(50, 90))
    assert api.disk_used_pct(tmp_path) == 95
    monkeypatch.setattr(api.os, "statvfs", lambda path: SimpleNamespace(
        f_blocks=1000, f_bfree=500, f_bavail=500, f_files=0, f_ffree=0))
    assert api.disk_used_pct(tmp_path) == 50  # no fixed inode count
