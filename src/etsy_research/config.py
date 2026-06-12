"""Runtime configuration: API credentials, storage paths, cache and rate defaults.

Values come from the environment, optionally seeded from a `.env` file in the
project root. The Etsy API key is never hard-coded or committed.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    """Populate os.environ from a simple KEY=value .env file (no overwrite)."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


@dataclass(frozen=True)
class Config:
    """Resolved configuration for an :class:`~etsy_research.client.EtsyResearchClient`."""

    keystring: str
    shared_secret: str
    db_path: Path
    media_dir: Path
    default_max_age: float
    rate_per_second: float
    rate_per_day: int
    base_url: str = "https://openapi.etsy.com"

    @property
    def api_key_header(self) -> str:
        """The value for the `x-api-key` header: `keystring:shared_secret`."""
        return f"{self.keystring}:{self.shared_secret}"

    @classmethod
    def from_env(cls, dotenv: Path | str | None = ".env") -> Config:
        """Build a Config from environment variables (optionally loading a .env first).

        Raises ``RuntimeError`` if the API credentials are missing — callers that
        only touch the local database can build a Config directly instead.
        """
        if dotenv is not None:
            _load_dotenv(Path(dotenv))

        keystring = os.environ.get("ETSY_KEYSTRING", "")
        shared_secret = os.environ.get("ETSY_SHARED_SECRET", "")
        if not keystring or not shared_secret:
            raise RuntimeError(
                "ETSY_KEYSTRING and ETSY_SHARED_SECRET must be set (see .env.example). "
                "Register an app at https://www.etsy.com/developers/register"
            )

        return cls(
            keystring=keystring,
            shared_secret=shared_secret,
            db_path=Path(os.environ.get("ETSY_DB_PATH", "data/etsy_research.sqlite")),
            media_dir=Path(os.environ.get("ETSY_MEDIA_DIR", "media")),
            default_max_age=float(os.environ.get("ETSY_DEFAULT_MAX_AGE", "86400")),
            rate_per_second=float(os.environ.get("ETSY_RATE_PER_SECOND", "10")),
            rate_per_day=int(os.environ.get("ETSY_RATE_PER_DAY", "10000")),
        )
