"""EtsyResearchClient: the single public surface.

Every read method follows the same cache-aside rule:

1. Compute a cache key from the operation and its parameters.
2. If the local SQLite store holds a result newer than ``max_age`` seconds, return
   it without touching the network (a cache hit).
3. Otherwise call the Etsy API, store the raw response plus normalized rows
   (append-only — never overwriting history), then return the fresh data.

``max_age`` is per-call. ``max_age=0`` forces a refetch; ``None`` uses the
configured default.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable

from etsy_research.cache import cache_key, is_fresh
from etsy_research.config import Config
from etsy_research.media import MediaDownloader
from etsy_research.models import (
    ListingImage,
    ListingReview,
    ListingVideo,
    Shop,
    ShopListing,
)
from etsy_research.paginate import paginate
from etsy_research.store import Store
from etsy_research.transport import Transport

APP = "/v3/application"


@dataclass
class _Collection:
    items: list[dict[str, Any]]
    hit: bool
    api_call_id: int | None


class EtsyResearchClient:
    def __init__(
        self,
        config: Config,
        *,
        transport: Transport | None = None,
        store: Store | None = None,
        media: MediaDownloader | None = None,
    ) -> None:
        self.config = config
        self.store = store or Store.open(config.db_path)
        self.transport = transport or Transport(config)
        self.media = media or MediaDownloader(self.store, config.media_dir)

    @classmethod
    def from_env(cls) -> "EtsyResearchClient":
        return cls(Config.from_env())

    def close(self) -> None:
        self.transport.close()
        self.media.close()
        self.store.close()

    def __enter__(self) -> "EtsyResearchClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _max_age(self, max_age: float | None) -> float:
        return self.config.default_max_age if max_age is None else max_age

    # -- generic collection cache-aside -----------------------------------

    def _collection(
        self,
        *,
        operation_id: str,
        path: str,
        params: dict[str, Any],
        max_age: float | None,
        max_results: int | None = None,
    ) -> _Collection:
        """Cache-aside fetch for any ``{count, results}`` endpoint.

        On a miss, pages through the endpoint, records ONE aggregated api_call
        (raw results preserved), and returns the items plus that call id so the
        caller can write normalized rows. On a hit, returns items parsed from the
        stored response with ``api_call_id=None`` (rows already exist).
        """
        key = cache_key(operation_id, params)
        cached = self.store.latest_api_call(key)
        if cached is not None and is_fresh(cached["fetched_at"], self._max_age(max_age)):
            body = json.loads(cached["response_json"])
            return _Collection(body.get("results", []), hit=True, api_call_id=None)

        def fetch(limit: int, offset: int):
            return self.transport.get(path, {**params, "limit": limit, "offset": offset})

        items, responses = paginate(fetch, max_results=max_results)
        first_url = responses[0].url if responses else f"{self.config.base_url}{path}"
        latency = responses[0].latency_ms if responses else None
        aggregate = json.dumps({"count": len(items), "results": items}, ensure_ascii=False)
        call_id = self.store.record_api_call(
            operation_id=operation_id, method="GET", url=first_url, params=params,
            http_status=200, response_json=aggregate, latency_ms=latency, key=key,
        )
        return _Collection(items, hit=False, api_call_id=call_id)

    def _single(
        self,
        *,
        operation_id: str,
        path: str,
        params: dict[str, Any],
        max_age: float | None,
    ) -> tuple[Any, bool, int | None]:
        """Cache-aside fetch for single-object endpoints (e.g. getListing, getShop)."""
        key = cache_key(operation_id, params)
        cached = self.store.latest_api_call(key)
        if cached is not None and is_fresh(cached["fetched_at"], self._max_age(max_age)):
            return json.loads(cached["response_json"]), True, None
        resp = self.transport.get(path, params)
        call_id = self.store.record_api_call(
            operation_id=operation_id, method="GET", url=resp.url, params=params,
            http_status=resp.status_code, response_json=resp.text,
            latency_ms=resp.latency_ms, key=key,
        )
        return resp.json, False, call_id

    # -- search ------------------------------------------------------------

    def search(
        self,
        keywords: str,
        *,
        max_age: float | None = None,
        max_results: int | None = None,
        sort_on: str | None = None,
        sort_order: str | None = None,
        min_price: float | None = None,
        max_price: float | None = None,
        taxonomy_id: int | None = None,
    ) -> list[ShopListing]:
        """Keyword-search active Etsy listings (cache-aside, full result set stored)."""
        params = {
            "keywords": keywords, "sort_on": sort_on, "sort_order": sort_order,
            "min_price": min_price, "max_price": max_price, "taxonomy_id": taxonomy_id,
        }
        params = {k: v for k, v in params.items() if v is not None}
        key = cache_key("findAllListingsActive", params)

        prior = self.store.latest_search(key)
        if prior is not None and is_fresh(prior["fetched_at"], self._max_age(max_age)):
            rows = self.store.search_listings(prior["id"])
            return [ShopListing.model_validate_json(r["raw_json"]) for r in rows]

        def fetch(limit: int, offset: int):
            return self.transport.get(
                f"{APP}/listings/active", {**params, "limit": limit, "offset": offset}
            )

        listings, responses = paginate(fetch, max_results=max_results)
        first_url = responses[0].url if responses else f"{self.config.base_url}{APP}/listings/active"
        call_id = self.store.record_api_call(
            operation_id="findAllListingsActive", method="GET", url=first_url, params=params,
            http_status=200,
            response_json=json.dumps({"count": len(listings), "results": listings}),
            latency_ms=responses[0].latency_ms if responses else None, key=key,
        )
        for listing in listings:
            self.store.insert_listing_snapshot(listing, call_id)
        search_id = self.store.insert_search(
            keywords=keywords, key=key, sort_on=sort_on, sort_order=sort_order,
            min_price=min_price, max_price=max_price, taxonomy_id=taxonomy_id,
            result_count=len(listings), api_call_id=call_id,
        )
        self.store.insert_search_results(search_id, listings)
        return [ShopListing.model_validate(x) for x in listings]

    # -- listings ----------------------------------------------------------

    def get_listing(self, listing_id: int, *, max_age: float | None = None) -> ShopListing:
        data, hit, call_id = self._single(
            operation_id="getListing", path=f"{APP}/listings/{listing_id}",
            params={}, max_age=max_age,
        )
        listing = data["results"][0] if isinstance(data, dict) and "results" in data else data
        if not hit:
            self.store.insert_listing_snapshot(listing, call_id)
        return ShopListing.model_validate(listing)

    def get_listings(self, listing_ids: list[int], *, max_age: float | None = None) -> list[ShopListing]:
        """Batch fetch up to 100 listings by id."""
        if len(listing_ids) > 100:
            raise ValueError("getListings accepts at most 100 ids per call")
        ids = ",".join(str(i) for i in sorted(listing_ids))
        data, hit, call_id = self._single(
            operation_id="getListingsByListingIds", path=f"{APP}/listings/batch",
            params={"listing_ids": ids}, max_age=max_age,
        )
        results = data.get("results", []) if isinstance(data, dict) else []
        if not hit:
            for listing in results:
                self.store.insert_listing_snapshot(listing, call_id)
        return [ShopListing.model_validate(x) for x in results]

    # -- reviews -----------------------------------------------------------

    def get_listing_reviews(
        self, listing_id: int, *, max_age: float | None = None,
        max_results: int | None = None, download_images: bool = False,
    ) -> list[ListingReview]:
        coll = self._collection(
            operation_id="getReviewsByListing", path=f"{APP}/listings/{listing_id}/reviews",
            params={}, max_age=max_age, max_results=max_results,
        )
        if not coll.hit:
            self._store_reviews(coll.items, coll.api_call_id, download_images)
        return [ListingReview.model_validate(x) for x in coll.items]

    def get_shop_reviews(
        self, shop_id: int, *, max_age: float | None = None,
        max_results: int | None = None, download_images: bool = False,
    ) -> list[ListingReview]:
        coll = self._collection(
            operation_id="getReviewsByShop", path=f"{APP}/shops/{shop_id}/reviews",
            params={}, max_age=max_age, max_results=max_results,
        )
        if not coll.hit:
            self._store_reviews(coll.items, coll.api_call_id, download_images)
        return [ListingReview.model_validate(x) for x in coll.items]

    def _store_reviews(self, reviews: list[dict], call_id: int | None, download_images: bool) -> None:
        for review in reviews:
            media_id = None
            if download_images and review.get("image_url_fullxfull"):
                media_id = self.media.download(
                    review["image_url_fullxfull"], source_type="review_image"
                )
            self.store.insert_review(review, call_id, media_id)

    # -- media -------------------------------------------------------------

    def get_listing_images(
        self, listing_id: int, *, max_age: float | None = None, download: bool = True,
    ) -> list[ListingImage]:
        coll = self._collection(
            operation_id="getListingImages", path=f"{APP}/listings/{listing_id}/images",
            params={}, max_age=max_age,
        )
        if not coll.hit:
            for image in coll.items:
                media_id = (
                    self.media.download(image.get("url_fullxfull"), source_type="listing_image")
                    if download else None
                )
                self.store.insert_listing_image(image, coll.api_call_id, media_id)
        return [ListingImage.model_validate(x) for x in coll.items]

    def get_listing_videos(
        self, listing_id: int, *, max_age: float | None = None, download: bool = True,
    ) -> list[ListingVideo]:
        coll = self._collection(
            operation_id="getListingVideos", path=f"{APP}/listings/{listing_id}/videos",
            params={}, max_age=max_age,
        )
        if not coll.hit:
            for video in coll.items:
                media_id = (
                    self.media.download(video.get("video_url"), source_type="listing_video")
                    if download else None
                )
                self.store.insert_listing_video(video, listing_id, coll.api_call_id, media_id)
        return [ListingVideo.model_validate(x) for x in coll.items]

    # -- shop --------------------------------------------------------------

    def get_shop(self, shop_id: int, *, max_age: float | None = None) -> Shop:
        data, hit, call_id = self._single(
            operation_id="getShop", path=f"{APP}/shops/{shop_id}", params={}, max_age=max_age,
        )
        shop = data["results"][0] if isinstance(data, dict) and "results" in data else data
        if not hit:
            self.store.insert_shop(shop, call_id)
        return Shop.model_validate(shop)

    # -- convenience -------------------------------------------------------

    def enrich_listing(self, listing_id: int, *, max_age: float | None = None,
                       download: bool = True) -> dict[str, Any]:
        """Fetch a listing plus its reviews, images, and videos in one go."""
        return {
            "listing": self.get_listing(listing_id, max_age=max_age),
            "reviews": self.get_listing_reviews(
                listing_id, max_age=max_age, download_images=download),
            "images": self.get_listing_images(listing_id, max_age=max_age, download=download),
            "videos": self.get_listing_videos(listing_id, max_age=max_age, download=download),
        }
