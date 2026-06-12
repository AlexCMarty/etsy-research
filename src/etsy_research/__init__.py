"""Etsy market-research API client backed by an append-only SQLite store.

Public entry point is :class:`etsy_research.client.EtsyResearchClient`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from etsy_research.client import EtsyResearchClient
    from etsy_research.config import Config

__all__ = ["EtsyResearchClient", "Config"]


def __getattr__(name: str) -> Any:
    if name == "EtsyResearchClient":
        from etsy_research.client import EtsyResearchClient

        return EtsyResearchClient
    if name == "Config":
        from etsy_research.config import Config

        return Config
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
