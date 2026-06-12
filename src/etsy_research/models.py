"""Typed views over Etsy API objects.

These mirror the fields we care about but use ``extra="allow"`` so any field Etsy
adds in the future is still parsed and accessible. The full raw JSON is stored in
the database regardless, so these models never cause data loss.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class _Base(BaseModel):
    model_config = ConfigDict(extra="allow")


class Money(_Base):
    amount: int | None = None
    divisor: int | None = None
    currency_code: str | None = None

    def as_float(self) -> float | None:
        if self.amount is None or not self.divisor:
            return None
        return self.amount / self.divisor


class ShopListing(_Base):
    listing_id: int
    shop_id: int | None = None
    user_id: int | None = None
    title: str | None = None
    description: str | None = None
    state: str | None = None
    quantity: int | None = None
    num_favorers: int | None = None
    tags: list[str] | None = None
    url: str | None = None
    taxonomy_id: int | None = None
    price: Money | None = None


class ListingReview(_Base):
    shop_id: int | None = None
    listing_id: int | None = None
    transaction_id: int | None = None
    buyer_user_id: int | None = None
    rating: int | None = None
    review: str | None = None
    language: str | None = None
    image_url_fullxfull: str | None = None


class ListingImage(_Base):
    listing_id: int | None = None
    listing_image_id: int | None = None
    rank: int | None = None
    url_fullxfull: str | None = None
    full_width: int | None = None
    full_height: int | None = None
    alt_text: str | None = None


class ListingVideo(_Base):
    video_id: int | None = None
    video_url: str | None = None
    thumbnail_url: str | None = None
    width: int | None = None
    height: int | None = None
    video_state: str | None = None


class Shop(_Base):
    shop_id: int
    shop_name: str | None = None
