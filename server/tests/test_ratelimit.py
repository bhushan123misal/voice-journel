"""Rate limits (implementation plan, step 5.4)."""

from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from diary.api.app import create_app
from diary.core.ratelimit import RateLimiter, client_key
from diary.core.settings import load_settings
from diary.mcp.auth import load_mcp_settings
from tests.conftest import TOKEN
from tests.test_mcp_auth import ENV as MCP_ENV

AUTH = {"Authorization": f"Bearer {TOKEN}"}


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_a_burst_is_cut_off_and_the_bucket_refills_over_a_minute():
    clock = Clock()
    limiter = RateLimiter(60, clock)
    assert all(limiter.check("phone") == 0 for _ in range(60))
    wait = limiter.check("phone")
    assert 0.9 < wait <= 1.0  # one request a second comes back
    clock.now += 1
    assert limiter.check("phone") == 0
    assert limiter.check("phone") > 0
    clock.now += 60
    assert all(limiter.check("phone") == 0 for _ in range(60))


def test_an_hourly_limit_refills_over_an_hour():
    clock = Clock()
    limiter = RateLimiter(10, clock, window_s=3600)
    assert all(limiter.check("x") == 0 for _ in range(10))
    assert 359 < limiter.check("x") <= 360
    clock.now += 360
    assert limiter.check("x") == 0
    assert limiter.check("x") > 0


def test_a_limit_can_cover_only_some_paths():
    from diary.core.ratelimit import RateLimit
    seen = []

    async def app(scope, receive, send):
        seen.append(scope["path"])
    limit = RateLimit(app, per_hour=1, only=frozenset({"/register"}), clock=Clock())
    sent = []

    async def send(message):
        sent.append(message)

    async def go():
        for path in ["/register", "/register", "/mcp", "/mcp"]:
            await limit({"type": "http", "path": path, "headers": [], "client": ("a", 1)},
                        None, send)
    import asyncio
    asyncio.run(go())
    assert seen == ["/register", "/mcp", "/mcp"]
    assert sent[0]["status"] == 429


def test_each_client_has_its_own_bucket():
    limiter = RateLimiter(2, Clock())
    assert limiter.check("a") == 0 and limiter.check("a") == 0
    assert limiter.check("a") > 0
    assert limiter.check("b") == 0


def test_the_client_table_never_grows_past_its_cap():
    limiter = RateLimiter(60, Clock(), max_clients=3)
    for n in range(10):
        limiter.check(f"client-{n}")
        assert len(limiter._buckets) <= 3
    assert "client-9" in limiter._buckets


def test_the_client_is_the_address_caddy_forwards():
    def scope(headers, client=("172.20.0.2", 5000)):
        return {"headers": headers, "client": client}
    assert client_key(scope([(b"x-forwarded-for", b"203.0.113.9")])) == "203.0.113.9"
    # Caddy appends the real address, so a header the client made up does not help.
    assert client_key(scope([(b"x-forwarded-for", b"1.2.3.4, 203.0.113.9")])) == "203.0.113.9"
    assert client_key(scope([])) == "172.20.0.2"


def test_one_ipv6_block_counts_as_one_client():
    def scope(address):
        return {"headers": [(b"x-forwarded-for", address.encode())], "client": None}
    a = client_key(scope("2001:db8:1:2::1"))
    assert a == client_key(scope("2001:db8:1:2:ffff:ffff:ffff:ffff")) == "2001:db8:1:2::/64"
    assert client_key(scope("2001:db8:1:3::1")) != a
    assert client_key(scope("not:an:address")) == "not:an:address"
    # An IPv4 client written as IPv6 is still its own client.
    assert client_key(scope("::ffff:198.51.100.7")) == "198.51.100.7"
    assert client_key(scope("::ffff:198.51.100.8")) == "198.51.100.8"


def test_several_forwarded_lines_count_as_one_list():
    headers = [(b"x-forwarded-for", b"10.0.0.1, 10.0.0.2"), (b"x-forwarded-for", b"203.0.113.9")]
    assert client_key({"headers": headers, "client": None}) == "203.0.113.9"
    empty_last = [(b"x-forwarded-for", b"203.0.113.9"), (b"x-forwarded-for", b" ")]
    assert client_key({"headers": empty_last, "client": None}) == "203.0.113.9"


def test_the_api_answers_429_with_retry_after_and_keeps_healthz_open(settings, conn):
    client = TestClient(create_app(replace(settings, rate_limit_per_minute=5)))
    with client:
        phone = {**AUTH, "X-Forwarded-For": "198.51.100.7"}
        answers = [client.get("/v1/notes", headers=phone).status_code for _ in range(5)]
        assert answers == [200] * 5
        refused = client.get("/v1/notes", headers=phone)
        assert refused.status_code == 429
        assert int(refused.headers["retry-after"]) >= 1
        assert refused.json()["detail"].startswith("Too many requests")
        # Another client, and the health check, are not affected.
        other = {**AUTH, "X-Forwarded-For": "198.51.100.8"}
        assert client.get("/v1/notes", headers=other).status_code == 200
        assert client.get("/v1/healthz", headers=phone).status_code == 200


def test_guessing_the_token_is_limited_too(settings, conn):
    client = TestClient(create_app(replace(settings, rate_limit_per_minute=3)))
    with client:
        guesses = [client.get("/v1/notes", headers={"Authorization": "Bearer wrong",
                                                     "X-Forwarded-For": "192.0.2.1"}).status_code
                   for _ in range(4)]
    assert guesses == [401, 401, 401, 429]


@pytest.mark.parametrize("value", ["0", "-5"])
def test_a_limit_below_one_stops_either_server_from_starting(value):
    with pytest.raises(RuntimeError, match="at least 1"):
        load_settings({"RATE_LIMIT_PER_MINUTE": value})
    with pytest.raises(RuntimeError, match="at least 1"):
        load_mcp_settings({**MCP_ENV, "RATE_LIMIT_PER_MINUTE": value})
