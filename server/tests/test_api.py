from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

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
    assert empty == {"status": "ok", "database": True, "worker_heartbeat_age_s": None,
                     "oldest_unfinished_age_s": None}
    upload(client, clip)
    settings.heartbeat_path.write_text("now")
    busy = client.get("/v1/healthz").json()
    assert busy["worker_heartbeat_age_s"] is not None
    assert busy["oldest_unfinished_age_s"] is not None


def test_app_refuses_to_start_without_a_long_token(settings):
    from dataclasses import replace

    with pytest.raises(RuntimeError):
        create_app(replace(settings, app_token="short"))
