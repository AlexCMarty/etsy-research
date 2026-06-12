"""HTTP transport for the Etsy Open API v3.

Wraps an httpx client with the required ``x-api-key`` header, rate limiting, and
retry-with-backoff on 429 and 5xx responses (honoring ``Retry-After``). Returns
both the parsed JSON and the raw response text so the store can hoard the latter.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from etsy_research.config import Config
from etsy_research.ratelimit import RateLimiter


class EtsyAPIError(RuntimeError):
    """A non-retryable 4xx error from the Etsy API."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(f"Etsy API {status_code}: {message}")
        self.status_code = status_code


@dataclass
class Response:
    status_code: int
    json: Any
    text: str
    url: str
    latency_ms: int


class Transport:
    def __init__(
        self,
        config: Config,
        *,
        client: httpx.Client | None = None,
        rate_limiter: RateLimiter | None = None,
        max_retries: int = 5,
        sleep=time.sleep,
    ) -> None:
        self.config = config
        self._client = client or httpx.Client(
            base_url=config.base_url,
            headers={"x-api-key": config.api_key_header},
            timeout=30.0,
        )
        self._rate = rate_limiter or RateLimiter(config.rate_per_second, config.rate_per_day)
        self._max_retries = max_retries
        self._sleep = sleep

    def close(self) -> None:
        self._client.close()

    def get(self, path: str, params: dict[str, Any] | None = None) -> Response:
        """GET a path, retrying transient failures. Raises EtsyAPIError on 4xx."""
        params = {k: v for k, v in (params or {}).items() if v is not None}
        attempt = 0
        while True:
            self._rate.acquire()
            started = time.monotonic()
            resp = self._client.get(path, params=params)
            latency_ms = int((time.monotonic() - started) * 1000)

            if resp.status_code == 200:
                return Response(200, resp.json(), resp.text, str(resp.url), latency_ms)

            retryable = resp.status_code == 429 or 500 <= resp.status_code < 600
            if retryable and attempt < self._max_retries:
                self._sleep(self._backoff(resp, attempt))
                attempt += 1
                continue

            if 400 <= resp.status_code < 500:
                raise EtsyAPIError(resp.status_code, resp.text)
            # Exhausted retries on a 5xx/429: surface a typed error too.
            raise EtsyAPIError(resp.status_code, resp.text)

    def _backoff(self, resp: httpx.Response, attempt: int) -> float:
        retry_after = resp.headers.get("Retry-After")
        if retry_after:
            try:
                return float(retry_after)
            except ValueError:
                pass
        return min(2.0**attempt, 30.0)
