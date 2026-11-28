"""Requests per minute, per client, for the API and the MCP server (implementation plan,
step 5.4). Inside the Python apps, so Caddy needs no extra module.

Each client has a bucket of `limit` requests that refills evenly over its window (a
minute, unless said otherwise). When it is empty the answer is 429 with Retry-After.
The phone's queue treats 429 as "try again later", so it recovers by itself.
"""

from __future__ import annotations

import ipaddress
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
    def __init__(self, limit: int, clock: Callable[[], float] = time.monotonic,
                 max_clients: int = MAX_CLIENTS, window_s: float = 60.0) -> None:
        if limit < 1:
            raise ValueError("the limit must be at least 1")
        self.max_clients = max_clients
        self.capacity = float(limit)
        self.rate = limit / window_s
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
    Caddy sets itself; a client cannot choose it. Several header lines count as one
    list, in order (RFC 9110), so the last entry overall is the one a proxy added. An IPv6
    client usually has a whole /64 to pick addresses from, so the /64 counts as one
    client; an IPv4 address written as IPv6 (::ffff:a.b.c.d) stays that IPv4 address."""
    entries = [entry.strip()
               for name, value in scope.get("headers") or [] if name == b"x-forwarded-for"
               for entry in value.decode("latin-1").split(",")]
    entries = [entry for entry in entries if entry]
    if entries:
        address = entries[-1]
    else:
        client = scope.get("client")
        address = client[0] if client else "unknown"
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


class RateLimit:
    """Pure ASGI middleware, so a refused request is answered before its body is read.

    `per_minute` or `per_hour` requests for each client, or for everyone together with
    `shared`. `exempt` paths are never limited; with `only`, just those paths are.
    """

    def __init__(self, app: ASGIApp, *, per_minute: int | None = None,
                 per_hour: int | None = None, exempt: frozenset[str] = frozenset(),
                 only: frozenset[str] | None = None, shared: bool = False,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if per_minute is not None and per_hour is not None:
            raise ValueError("give per_minute or per_hour, not both")
        self.app = app
        self.exempt = exempt
        self.only = only
        self.shared = shared
        if per_hour is not None:
            self.limiter = RateLimiter(per_hour, clock, window_s=3600.0)
        else:
            self.limiter = RateLimiter(per_minute or DEFAULT_PER_MINUTE, clock)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (scope["type"] != "http" or scope["path"] in self.exempt
                or (self.only is not None and scope["path"] not in self.only)):
            await self.app(scope, receive, send)
            return
        wait = self.limiter.check("everyone" if self.shared else client_key(scope))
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
