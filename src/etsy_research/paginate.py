"""Offset pagination for Etsy list endpoints.

Etsy list endpoints return ``{"count": N, "results": [...]}`` and page via
``limit``/``offset``. This gathers the complete result set (up to an optional
``max_results`` cap) so a search stores the full, unabridged listing set.
"""

from __future__ import annotations

from typing import Any, Callable

from etsy_research.transport import Response

PAGE_SIZE = 100  # Etsy's maximum per page


def paginate(
    fetch: Callable[[int, int], Response],
    *,
    max_results: int | None = None,
    page_size: int = PAGE_SIZE,
) -> tuple[list[dict[str, Any]], list[Response]]:
    """Page through a list endpoint.

    ``fetch(limit, offset)`` performs one request and returns its Response. Returns
    the accumulated ``results`` and every page Response (for provenance recording).
    Stops at ``count``, an empty page, or ``max_results``.
    """
    results: list[dict[str, Any]] = []
    responses: list[Response] = []
    offset = 0

    while True:
        remaining = None if max_results is None else max_results - len(results)
        if remaining is not None and remaining <= 0:
            break
        limit = page_size if remaining is None else min(page_size, remaining)

        resp = fetch(limit, offset)
        responses.append(resp)
        body = resp.json or {}
        page = body.get("results") or []
        results.extend(page)

        count = body.get("count")
        offset += len(page)
        if not page or len(page) < limit:
            break
        if count is not None and offset >= count:
            break

    if max_results is not None:
        results = results[:max_results]
    return results, responses
