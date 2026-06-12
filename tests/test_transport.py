import httpx
import pytest
import respx

from etsy_research.ratelimit import DailyLimitExceeded, RateLimiter
from etsy_research.transport import EtsyAPIError, Transport

BASE = "https://openapi.etsy.com"


@respx.mock
def test_get_sends_api_key_and_parses_json(config):
    route = respx.get(f"{BASE}/v3/application/listings/active").mock(
        return_value=httpx.Response(200, json={"count": 0, "results": []})
    )
    t = Transport(config)
    resp = t.get("/v3/application/listings/active", params={"keywords": "dad", "skip": None})

    assert resp.status_code == 200
    assert resp.json == {"count": 0, "results": []}
    assert route.calls.last.request.headers["x-api-key"] == "ks:ss"
    # None-valued params are dropped from the query string.
    assert "skip" not in str(route.calls.last.request.url)
    t.close()


@respx.mock
def test_retries_then_succeeds_on_429(config):
    sleeps = []
    route = respx.get(f"{BASE}/x").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "2"}, text="slow down"),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    t = Transport(config, sleep=sleeps.append)
    resp = t.get("/x")

    assert resp.json == {"ok": True}
    assert route.call_count == 2
    assert sleeps == [2.0]  # honored Retry-After
    t.close()


@respx.mock
def test_4xx_raises_immediately(config):
    respx.get(f"{BASE}/missing").mock(return_value=httpx.Response(404, text="nope"))
    t = Transport(config)
    with pytest.raises(EtsyAPIError) as exc:
        t.get("/missing")
    assert exc.value.status_code == 404
    t.close()


def test_rate_limiter_blocks_to_respect_per_second():
    clock = [0.0]
    slept = []

    def fake_sleep(s):
        slept.append(s)
        clock[0] += s

    limiter = RateLimiter(
        per_second=2, per_day=100, sleep=fake_sleep,
        monotonic=lambda: clock[0], wallclock=lambda: 0.0,
    )
    for _ in range(5):
        limiter.acquire()
    # Started with 2 tokens; 3 further acquisitions must wait ~0.5s each.
    assert len(slept) == 3
    assert all(abs(s - 0.5) < 1e-9 for s in slept)


def test_rate_limiter_enforces_daily_cap():
    limiter = RateLimiter(
        per_second=1000, per_day=3,
        sleep=lambda s: None, monotonic=lambda: 0.0, wallclock=lambda: 0.0,
    )
    for _ in range(3):
        limiter.acquire()
    with pytest.raises(DailyLimitExceeded):
        limiter.acquire()
