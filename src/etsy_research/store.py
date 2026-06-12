"""SQLite backing store. Append-only: every method INSERTs, nothing updates or deletes.

The store is deliberately thin and ORM-free so the resulting `.sqlite` file is
trivially readable by any external SQL tool.
"""

from __future__ import annotations

import json
import sqlite3
import time
from importlib import resources
from pathlib import Path
from typing import Any

from etsy_research.cache import cache_key

_SCHEMA = resources.files("etsy_research").joinpath("schema.sql").read_text(encoding="utf-8")


def _now() -> int:
    return int(time.time())


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class Store:
    """An append-only SQLite store for Etsy research data."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(_SCHEMA)
        self.conn.commit()

    @classmethod
    def open(cls, path: Path | str) -> "Store":
        path = Path(path)
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
        return cls(sqlite3.connect(str(path)))

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- provenance --------------------------------------------------------

    def record_api_call(
        self,
        *,
        operation_id: str,
        method: str,
        url: str,
        params: dict[str, Any],
        http_status: int,
        response_json: str | None,
        latency_ms: int | None,
        key: str | None = None,
    ) -> int:
        cur = self.conn.execute(
            """INSERT INTO api_calls
                 (operation_id, method, url, params_json, cache_key, http_status,
                  response_json, latency_ms, fetched_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                operation_id,
                method,
                url,
                _dumps(params),
                key if key is not None else cache_key(operation_id, params),
                http_status,
                response_json,
                latency_ms,
                _now(),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def latest_api_call(self, key: str) -> sqlite3.Row | None:
        """Most recent successful api_call for a cache key, or None."""
        return self.conn.execute(
            """SELECT * FROM api_calls
               WHERE cache_key = ? AND http_status = 200
               ORDER BY fetched_at DESC, id DESC LIMIT 1""",
            (key,),
        ).fetchone()

    # -- searches ----------------------------------------------------------

    def insert_search(
        self,
        *,
        keywords: str,
        key: str,
        sort_on: str | None,
        sort_order: str | None,
        min_price: float | None,
        max_price: float | None,
        taxonomy_id: int | None,
        result_count: int,
        api_call_id: int | None,
    ) -> int:
        cur = self.conn.execute(
            """INSERT INTO searches
                 (keywords, cache_key, sort_on, sort_order, min_price, max_price,
                  taxonomy_id, result_count, fetched_at, api_call_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (keywords, key, sort_on, sort_order, min_price, max_price,
             taxonomy_id, result_count, _now(), api_call_id),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def latest_search(self, key: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM searches WHERE cache_key = ? ORDER BY fetched_at DESC, id DESC LIMIT 1",
            (key,),
        ).fetchone()

    def insert_search_results(self, search_id: int, listings: list[dict[str, Any]]) -> None:
        rows = []
        for position, listing in enumerate(listings):
            price = listing.get("price") or {}
            rows.append((
                search_id,
                listing.get("listing_id"),
                position,
                price.get("amount"),
                price.get("divisor"),
                price.get("currency_code"),
            ))
        self.conn.executemany(
            """INSERT INTO search_results
                 (search_id, listing_id, position, price_amount, price_divisor, currency_code)
               VALUES (?, ?, ?, ?, ?, ?)""",
            rows,
        )
        self.conn.commit()

    def search_listings(self, search_id: int) -> list[sqlite3.Row]:
        """The stored listing snapshots for a search, in original result order."""
        return self.conn.execute(
            """SELECT sr.position, ls.*
               FROM search_results sr
               JOIN listing_snapshots ls ON ls.id = (
                   SELECT id FROM listing_snapshots
                   WHERE listing_id = sr.listing_id
                   ORDER BY fetched_at DESC, id DESC LIMIT 1)
               WHERE sr.search_id = ?
               ORDER BY sr.position""",
            (search_id,),
        ).fetchall()

    # -- normalized entities ----------------------------------------------

    def insert_listing_snapshot(self, listing: dict[str, Any], api_call_id: int | None) -> int:
        price = listing.get("price") or {}
        cur = self.conn.execute(
            """INSERT INTO listing_snapshots
                 (listing_id, shop_id, user_id, title, description, state,
                  price_amount, price_divisor, currency_code, quantity, num_favorers,
                  tags_json, url, taxonomy_id, creation_timestamp, last_modified_timestamp,
                  raw_json, fetched_at, api_call_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                listing.get("listing_id"), listing.get("shop_id"), listing.get("user_id"),
                listing.get("title"), listing.get("description"), listing.get("state"),
                price.get("amount"), price.get("divisor"), price.get("currency_code"),
                listing.get("quantity"), listing.get("num_favorers"),
                _dumps(listing.get("tags")), listing.get("url"), listing.get("taxonomy_id"),
                listing.get("creation_timestamp"), listing.get("last_modified_timestamp"),
                _dumps(listing), _now(), api_call_id,
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def insert_review(self, review: dict[str, Any], api_call_id: int | None,
                      media_file_id: int | None = None) -> int:
        cur = self.conn.execute(
            """INSERT INTO reviews
                 (shop_id, listing_id, transaction_id, buyer_user_id, rating, review_text,
                  language, image_url, create_timestamp, update_timestamp, raw_json,
                  fetched_at, api_call_id, media_file_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                review.get("shop_id"), review.get("listing_id"), review.get("transaction_id"),
                review.get("buyer_user_id"), review.get("rating"), review.get("review"),
                review.get("language"), review.get("image_url_fullxfull"),
                review.get("create_timestamp") or review.get("created_timestamp"),
                review.get("update_timestamp") or review.get("updated_timestamp"),
                _dumps(review), _now(), api_call_id, media_file_id,
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def insert_listing_image(self, image: dict[str, Any], api_call_id: int | None,
                             media_file_id: int | None = None) -> int:
        cur = self.conn.execute(
            """INSERT INTO listing_images
                 (listing_id, listing_image_id, rank, url_fullxfull, full_width, full_height,
                  hex_code, alt_text, media_file_id, raw_json, fetched_at, api_call_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                image.get("listing_id"), image.get("listing_image_id"), image.get("rank"),
                image.get("url_fullxfull"), image.get("full_width"), image.get("full_height"),
                image.get("hex_code"), image.get("alt_text"), media_file_id,
                _dumps(image), _now(), api_call_id,
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def insert_listing_video(self, video: dict[str, Any], listing_id: int,
                             api_call_id: int | None, media_file_id: int | None = None) -> int:
        cur = self.conn.execute(
            """INSERT INTO listing_videos
                 (listing_id, video_id, video_url, thumbnail_url, width, height, video_state,
                  media_file_id, raw_json, fetched_at, api_call_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                listing_id, video.get("video_id"), video.get("video_url"),
                video.get("thumbnail_url"), video.get("width"), video.get("height"),
                video.get("video_state"), media_file_id, _dumps(video), _now(), api_call_id,
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def insert_shop(self, shop: dict[str, Any], api_call_id: int | None) -> int:
        cur = self.conn.execute(
            """INSERT INTO shops (shop_id, shop_name, raw_json, fetched_at, api_call_id)
               VALUES (?, ?, ?, ?, ?)""",
            (shop.get("shop_id"), shop.get("shop_name"), _dumps(shop), _now(), api_call_id),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    # -- media -------------------------------------------------------------

    def find_media_by_hash(self, sha256: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM media_files WHERE sha256 = ?", (sha256,)
        ).fetchone()

    def insert_media_file(
        self,
        *,
        source_type: str,
        source_url: str,
        local_path: str,
        sha256: str,
        bytes_: int,
        content_type: str | None,
    ) -> int:
        """Insert a media file, deduplicating by content hash.

        Returns the id of the existing row if this exact content was already stored.
        """
        existing = self.find_media_by_hash(sha256)
        if existing is not None:
            return int(existing["id"])
        cur = self.conn.execute(
            """INSERT INTO media_files
                 (source_type, source_url, local_path, sha256, bytes, content_type, downloaded_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (source_type, source_url, local_path, sha256, bytes_, content_type, _now()),
        )
        self.conn.commit()
        return int(cur.lastrowid)
