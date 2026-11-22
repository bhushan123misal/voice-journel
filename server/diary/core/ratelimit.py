"""Requests per minute, per client, for the API and the MCP server (implementation plan,
step 5.4). Inside the Python apps, so Caddy needs no extra module.

Each client has a bucket of `per_minute` requests that refills evenly over a minute.
When it is empty the answer is 429 with Retry-After. The phone's queue treats 429 as
"try again later", so it recovers by itself.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Callable
from dataclasses import dataclass

from starlette.types import ASGIApp, Receive, Scope, Send

DEFAULT_PER_MINUTE = 120
MAX_CLIENTS = 10_000


@dataclass
class _Bucket:
    tokens: float
    updated: float


class RateLimiter:
    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic,
                 max_clients: int = MAX_CLIENTS) -> None:
        if per_minute < 1:
            raise ValueError("per_minute must be at least 1")
        self.max_clients = max_clients
        self.capacity = float(per_minute)
        self.rate = per_minute / 60.0
        self.clock = clock
        self._buckets: dict[str, _Bucket] = {}

    def check(self, key: str) -> float:
        """Takes one request from the client's bucket. Returns 0 if allowed, otherwise the
        seconds to wait."""
        now = self.clock()
        bucket = self._buckets.get(key)
        if bucket is None:
            if len(self._buckets) >= self.max_clients:
                self._forget_full(now)
            # Still full, for example many addresses in one minute: the client seen
            # first goes. At worst it starts again with a full bucket.
            while len(self._buckets) >= self.max_clients:
                del self._buckets[next(iter(self._buckets))]
            bucket = self._buckets[key] = _Bucket(self.capacity, now)
        else:
            bucket.tokens = min(self.capacity, bucket.tokens + (now - bucket.updated) * self.rate)
            bucket.updated = now
        if bucket.tokens >= 1:
            bucket.tokens -= 1
            return 0.0
        return (1 - bucket.tokens) / self.rate

    def _forget_full(self, now: float) -> None:
        """Drops clients whose bucket has refilled: they would start full anyway."""
        for key, bucket in list(self._buckets.items()):
            if bucket.tokens + (now - bucket.updated) * self.rate >= self.capacity:
                del self._buckets[key]


def client_key(scope: Scope) -> str:
    """The client's address. Behind Caddy that is the last X-Forwarded-For entry, which
    Caddy sets itself; a client cannot choose it."""
    for name, value in scope.get("headers") or []:
        if name == b"x-forwarded-for":
            last = value.decode("latin-1").split(",")[-1].strip()
            if last:
                return last
    client = scope.get("client")
    return client[0] if client else "unknown"


class RateLimit:
    """Pure ASGI middleware, so a refused request is answered before its body is read."""

    def __init__(self, app: ASGIApp, *, per_minute: int = DEFAULT_PER_MINUTE,
                 exempt: frozenset[str] = frozenset(),
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.app = app
        self.exempt = exempt
        self.limiter = RateLimiter(per_minute, clock)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in self.exempt:
            await self.app(scope, receive, send)
            return
        wait = self.limiter.check(client_key(scope))
        if not wait:
            await self.app(scope, receive, send)
            return
        body = json.dumps({"detail": "Too many requests. Try again later."}).encode()
        await send({
            "type": "http.response.start",
            "status": 429,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"retry-after", str(max(1, math.ceil(wait))).encode()),
            ],
        })
        await send({"type": "http.response.body", "body": body})
