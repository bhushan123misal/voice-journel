"""The App API (SPEC section 2.3). Base path /v1."""

from __future__ import annotations

import hashlib
import hmac
import os
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from diary.api.audio_check import InvalidAudio, check_decodes_as_audio
from diary.core import lifecycle, notes
from diary.core.db import connect, transaction
from diary.core.lifecycle import Outcome
from diary.core.migrate import migrate
from diary.core.ratelimit import RateLimit
from diary.core.settings import Settings, load_settings
from diary.core.timeutil import local_date, parse_instant, to_iso, utc_now_iso, valid_timezone

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
CHUNK = 1024 * 1024
# The whole request body: the audio plus the form fields and multipart framing.
MAX_BODY_BYTES = MAX_UPLOAD_BYTES + CHUNK
MIN_DURATION_MS = 500
MAX_DURATION_MS = 30 * 60 * 1000 + 2000  # 30 minutes, with 2 seconds of slack
OPEN_PATHS = frozenset({"/v1/healthz"})


class EditBody(BaseModel):
    text: str


def note_out(row: sqlite3.Row) -> dict:
    """The public shape of a note. File paths are never shown."""
    return {
        "id": row["id"],
        "recorded_at": row["recorded_at"],
        "timezone": row["timezone"],
        "local_date": row["local_date"],
        "duration_ms": row["duration_ms"],
        "status": row["status"],
        "text": notes.effective_text(row),
        "edited": row["transcript_edited"] is not None,
        "attempts": row["attempts"],
        "last_error": row["last_error"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def bearer_token_ok(header: str, expected: str) -> bool:
    """True if the Authorization header carries the expected bearer token."""
    scheme, _, token = header.partition(" ")
    return scheme.lower() == "bearer" and hmac.compare_digest(
        token.strip().encode(), expected.encode()
    )


class TokenGuard:
    """Refuse requests without the right token before any of the body is read.

    The route dependency checks the token again; this layer exists so that an upload
    without a token is never parsed or spooled to disk.
    """

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.token = token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] not in OPEN_PATHS:
            header = Headers(scope=scope).get("authorization", "")
            if not bearer_token_ok(header, self.token):
                response = JSONResponse({"detail": "Missing or wrong bearer token"},
                                        status_code=401, headers={"WWW-Authenticate": "Bearer"})
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _make_dirs_durably(path: Path) -> None:
    """Create a folder and any missing parents, syncing each new folder's entry to disk."""
    missing = []
    current = path
    while not current.exists():
        missing.append(current)
        current = current.parent
    for folder in reversed(missing):
        folder.mkdir(exist_ok=True)
        _fsync_dir(folder.parent)


def _clear_incoming(settings: Settings) -> None:
    """Remove half-written uploads left by an earlier run. Leaves anything else alone."""
    settings.incoming_dir.mkdir(parents=True, exist_ok=True)
    for leftover in settings.incoming_dir.glob("*.part"):
        if leftover.is_file():
            leftover.unlink(missing_ok=True)


def _last_backup(settings: Settings, now: float) -> tuple[bool | None, float | None]:
    """Whether the last backup succeeded, and how many hours ago it ran. None if it never ran."""
    try:
        result, when = settings.backup_status_path.read_text().split()[:2]
        age = round((now - parse_instant(when).timestamp()) / 3600, 1)
    except (OSError, ValueError):
        return None, None
    return result == "ok", age


def disk_used_pct(path: Path) -> int | None:
    """How full the data folder's disk is, as df shows it, in space or in files, whichever
    is fuller. Many small files can use up a disk's inodes while space is left, and then
    nothing more can be written either. Blocks reserved for root count as used."""
    try:
        disk = os.statvfs(path)
    except OSError:
        return None
    shares = []
    used_blocks = disk.f_blocks - disk.f_bfree
    if used_blocks + disk.f_bavail > 0:
        shares.append(used_blocks / (used_blocks + disk.f_bavail))
    # Some file systems have no fixed number of inodes and report 0.
    if disk.f_files > 0:
        shares.append((disk.f_files - disk.f_ffree) / disk.f_files)
    return round(100 * max(shares)) if shares else None


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    if len(settings.app_token) < 32:
        raise RuntimeError("APP_TOKEN must be set to a random value of at least 32 characters")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # One connection stays open for as long as the API runs. It applies the
        # migrations and keeps the WAL files in place for read-only readers.
        keeper = connect(settings.db_path)
        migrate(keeper)
        _clear_incoming(settings)
        app.state.keeper = keeper
        yield
        keeper.close()

    app = FastAPI(
        title="Voice diary API",
        lifespan=lifespan,
        # CLAUDE.md rule 3: no route without a token except /v1/healthz, so the
        # automatic documentation pages stay off.
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        # Counts every byte as it arrives, with or without Content-Length.
        max_body_size=MAX_BODY_BYTES,
    )
    app.add_middleware(TokenGuard, token=settings.app_token)
    # Added last, so it runs first: guessing the token is limited too (step 5.4).
    app.add_middleware(RateLimit, per_minute=settings.rate_limit_per_minute, exempt=OPEN_PATHS)

    def get_conn():
        conn = connect(settings.db_path)
        try:
            yield conn
        finally:
            conn.close()

    def require_token(request: Request) -> None:
        if not bearer_token_ok(request.headers.get("authorization", ""), settings.app_token):
            raise HTTPException(401, "Missing or wrong bearer token",
                                headers={"WWW-Authenticate": "Bearer"})

    def get_or_404(conn: sqlite3.Connection, note_id: str) -> sqlite3.Row:
        row = notes.get(conn, note_id)
        if row is None:
            raise HTTPException(404, "No note with this id")
        return row

    public = APIRouter(prefix="/v1")
    private = APIRouter(prefix="/v1", dependencies=[Depends(require_token)])

    @public.get("/healthz")
    def healthz():
        now = time.time()
        try:
            conn = connect(settings.db_path)
            try:
                oldest = conn.execute(
                    "SELECT MIN(created_at) FROM notes WHERE status IN ('pending','transcribing')"
                ).fetchone()[0]
            finally:
                conn.close()
        except sqlite3.Error:
            return JSONResponse({"status": "error", "database": False}, status_code=503)
        try:
            heartbeat_age = round(now - settings.heartbeat_path.stat().st_mtime, 1)
        except OSError:
            heartbeat_age = None
        oldest_age = None
        if oldest is not None:
            oldest_age = round(now - parse_instant(oldest).timestamp(), 1)
        backup_ok, backup_age = _last_backup(settings, now)
        disk_pct = disk_used_pct(settings.data_dir)
        # No note data here (CLAUDE.md rule 3): only what the monitoring checks need.
        return {
            "status": "ok",
            "database": True,
            "worker_heartbeat_age_s": heartbeat_age,
            "oldest_unfinished_age_s": oldest_age,
            "backup_ok": backup_ok,
            "backup_age_h": backup_age,
            "disk_used_pct": disk_pct,
        }

    @private.post("/notes")
    def upload_note(
        id: str = Form(),
        recorded_at: str = Form(),
        timezone: str = Form(),
        duration_ms: int = Form(),
        audio: UploadFile = File(),
        conn: sqlite3.Connection = Depends(get_conn),
    ):
        # 1. Copy the upload into the data folder, hashing as it goes.
        settings.incoming_dir.mkdir(parents=True, exist_ok=True)
        temp = settings.incoming_dir / f"{uuid.uuid4().hex}.part"
        digest, size = hashlib.sha256(), 0
        try:
            with temp.open("wb") as out:
                while chunk := audio.file.read(CHUNK):
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        raise HTTPException(413, "The upload is larger than 20 MB")
                    digest.update(chunk)
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
            sha256 = digest.hexdigest()

            # 2. Check the fields.
            try:
                parsed = uuid.UUID(id)
            except ValueError:
                raise HTTPException(422, "id must be a UUID") from None
            note_id = str(parsed)
            if parsed.version != 4 or note_id != id.lower():
                raise HTTPException(422, "id must be a UUID v4 in its usual form")
            try:
                moment = parse_instant(recorded_at)
            except ValueError:
                raise HTTPException(
                    422, "recorded_at must be an ISO 8601 time with an offset") from None
            if not valid_timezone(timezone):
                raise HTTPException(422, "timezone must be an IANA name such as Asia/Kolkata")
            if not MIN_DURATION_MS <= duration_ms <= MAX_DURATION_MS:
                raise HTTPException(422, "duration_ms must be between 500 ms and 30 minutes")
            if size == 0:
                raise HTTPException(400, "The audio file is empty")

            # 3. Already stored? Same bytes: 200. Different bytes: 409.
            existing = notes.get(conn, note_id)
            if existing is None:
                # 4. It must decode as audio.
                try:
                    check_decodes_as_audio(temp)
                except InvalidAudio as error:
                    raise HTTPException(400, str(error)) from None

                # 5. Move the file into place and insert the note, under the write lock.
                #    If the transaction does not commit, the moved file is removed again.
                relative = f"audio/{moment:%Y}/{moment:%m}/{note_id}.m4a"
                final = settings.data_dir / relative
                moved = committed = False
                try:
                    with transaction(conn):
                        existing = notes.get(conn, note_id)
                        if existing is None:
                            _make_dirs_durably(final.parent)
                            os.replace(temp, final)
                            moved = True
                            _fsync_dir(final.parent)
                            lifecycle.insert_pending(
                                conn, id=note_id, recorded_at=to_iso(moment), timezone=timezone,
                                local_date=local_date(moment, timezone), duration_ms=duration_ms,
                                audio_path=relative, audio_bytes=size, audio_sha256=sha256,
                                now=utc_now_iso(),
                            )
                    committed = True
                finally:
                    if moved and not committed:
                        final.unlink(missing_ok=True)
                if existing is None:
                    # 6. Stored. The commit above is synced to disk before this answer.
                    return JSONResponse(note_out(get_or_404(conn, note_id)), status_code=201)

            if existing["audio_sha256"] == sha256:
                return JSONResponse(note_out(existing), status_code=200)
            raise HTTPException(409, "A note with this id already exists with different audio")
        finally:
            temp.unlink(missing_ok=True)

    @private.get("/notes")
    def list_notes(
        start_date: date | None = None,
        end_date: date | None = None,
        limit: int = 50,
        cursor: str | None = None,
        conn: sqlite3.Connection = Depends(get_conn),
    ):
        if not 1 <= limit <= 200:
            raise HTTPException(422, "limit must be between 1 and 200")
        try:
            rows, next_cursor = notes.list_notes(
                conn,
                start_date=start_date.isoformat() if start_date else None,
                end_date=end_date.isoformat() if end_date else None,
                limit=limit,
                cursor=cursor,
            )
        except ValueError:
            raise HTTPException(422, "cursor is not valid") from None
        return {"notes": [note_out(row) for row in rows], "next_cursor": next_cursor}

    @private.get("/notes/{note_id}")
    def get_note(note_id: str, conn: sqlite3.Connection = Depends(get_conn)):
        return note_out(get_or_404(conn, note_id))

    @private.get("/notes/{note_id}/audio")
    def get_audio(note_id: str, conn: sqlite3.Connection = Depends(get_conn)):
        row = get_or_404(conn, note_id)
        path = settings.data_dir / row["audio_path"]
        if not path.is_file():
            raise HTTPException(404, "The audio file for this note is missing")
        return FileResponse(path, media_type="audio/mp4")

    @private.patch("/notes/{note_id}")
    def edit_note(note_id: str, body: EditBody, conn: sqlite3.Connection = Depends(get_conn)):
        text = body.text.strip()
        if not text:
            raise HTTPException(422, "text must not be empty")
        outcome = lifecycle.edit(conn, note_id, text, utc_now_iso())
        if outcome is Outcome.NOT_FOUND:
            raise HTTPException(404, "No note with this id")
        if outcome is Outcome.WRONG_STATE:
            raise HTTPException(409, "Only a done note can be edited")
        return note_out(get_or_404(conn, note_id))

    @private.delete("/notes/{note_id}", status_code=204)
    def delete_note(note_id: str, conn: sqlite3.Connection = Depends(get_conn)):
        audio_path = lifecycle.delete(conn, note_id)
        if audio_path is None:
            raise HTTPException(404, "No note with this id")
        # The phone may re-send the same note right after it was deleted. Remove the file
        # only if no note uses it any more. The write lock keeps such an upload from
        # slipping in between the check and the removal.
        with transaction(conn):
            if not notes.audio_in_use(conn, audio_path):
                (settings.data_dir / audio_path).unlink(missing_ok=True)
        return Response(status_code=204)

    @private.post("/notes/{note_id}/retry")
    def retry_note(note_id: str, conn: sqlite3.Connection = Depends(get_conn)):
        outcome = lifecycle.retry(conn, note_id, utc_now_iso())
        if outcome is Outcome.NOT_FOUND:
            raise HTTPException(404, "No note with this id")
        if outcome is Outcome.WRONG_STATE:
            raise HTTPException(409, "Only a failed note can be retried")
        return note_out(get_or_404(conn, note_id))

    app.include_router(public)
    app.include_router(private)
    return app
