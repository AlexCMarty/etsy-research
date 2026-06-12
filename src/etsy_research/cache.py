"""Cache-aside helpers: canonical cache keys and freshness checks.

A cache key is a stable hash of an operation id plus its normalized parameters,
so the same logical request always maps to the same key regardless of dict order
or ``None`` values.
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any


def cache_key(operation_id: str, params: dict[str, Any]) -> str:
    """Stable hash for (operation_id, params). None-valued params are ignored."""
    clean = {k: v for k, v in params.items() if v is not None}
    payload = operation_id + "\n" + json.dumps(clean, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def is_fresh(fetched_at: int, max_age: float, *, now: float | None = None) -> bool:
    """True if a record fetched at ``fetched_at`` is within ``max_age`` seconds.

    ``max_age <= 0`` always misses (forces a refetch); ``max_age == inf`` always
    hits if any record exists.
    """
    if max_age <= 0:
        return False
    now = time.time() if now is None else now
    return (now - fetched_at) <= max_age
