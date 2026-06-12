from pathlib import Path

import pytest

from etsy_research.config import Config


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config(
        keystring="ks",
        shared_secret="ss",
        db_path=tmp_path / "test.sqlite",
        media_dir=tmp_path / "media",
        default_max_age=86400,
        rate_per_second=1000,  # effectively no throttling in tests
        rate_per_day=10_000,
    )
