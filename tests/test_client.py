import httpx
import pytest
import respx

from etsy_research.client import EtsyResearchClient
from etsy_research.media import MediaDownloader
from etsy_research.store import Store
from etsy_research.transport import Transport

BASE = "https://openapi.etsy.com"
ACTIVE = f"{BASE}/v3/application/listings/active"


@pytest.fixture
def client(config):
    store = Store.open(":memory:")
    c = EtsyResearchClient(
        config,
        store=store,
        transport=Transport(config),
        media=MediaDownloader(store, config.media_dir),
    )
    yield c
    c.close()


def _listing(i, title="t"):
    return {"listing_id": i, "shop_id": 9, "title": title,
            "price": {"amount": 1999, "divisor": 100, "currency_code": "USD"},
            "tags": ["funny", "dad"]}


@respx.mock
def test_search_miss_then_hit_uses_no_network(client):
    route = respx.get(ACTIVE).mock(
        return_value=httpx.Response(200, json={"count": 2, "results": [_listing(1), _listing(2)]})
    )
    first = client.search("funny dad shirts")
    assert [l.listing_id for l in first] == [1, 2]
    assert route.call_count == 1

    # Second identical search within max_age must hit the DB, not the network.
    second = client.search("funny dad shirts")
    assert [l.listing_id for l in second] == [1, 2]
    assert route.call_count == 1  # unchanged -> served from cache


@respx.mock
def test_search_max_age_zero_forces_refetch(client):
    route = respx.get(ACTIVE).mock(
        return_value=httpx.Response(200, json={"count": 1, "results": [_listing(1)]})
    )
    client.search("dad")
    client.search("dad", max_age=0)
    assert route.call_count == 2


@respx.mock
def test_search_is_append_only(client):
    respx.get(ACTIVE).mock(
        return_value=httpx.Response(200, json={"count": 1, "results": [_listing(1, "v1")]})
    )
    client.search("dad", max_age=0)
    respx.get(ACTIVE).mock(
        return_value=httpx.Response(200, json={"count": 1, "results": [_listing(1, "v2")]})
    )
    client.search("dad", max_age=0)

    snaps = client.store.conn.execute(
        "SELECT title FROM listing_snapshots WHERE listing_id = 1 ORDER BY id"
    ).fetchall()
    assert [s["title"] for s in snaps] == ["v1", "v2"]  # both observations kept
    searches = client.store.conn.execute("SELECT COUNT(*) AS c FROM searches").fetchone()["c"]
    assert searches == 2


@respx.mock
def test_search_paginates_full_result_set(client):
    page1 = [_listing(i) for i in range(100)]
    page2 = [_listing(i) for i in range(100, 130)]

    def handler(request):
        offset = int(request.url.params.get("offset", 0))
        return httpx.Response(200, json={"count": 130, "results": page1 if offset == 0 else page2})

    respx.get(ACTIVE).mock(side_effect=handler)
    results = client.search("dad")
    assert len(results) == 130


@respx.mock
def test_get_listing_reviews_caches_and_stores_text(client):
    reviews = [{"listing_id": 5, "shop_id": 9, "rating": 5, "review": "love it",
                "language": "en"}]
    route = respx.get(f"{BASE}/v3/application/listings/5/reviews").mock(
        return_value=httpx.Response(200, json={"count": 1, "results": reviews})
    )
    out = client.get_listing_reviews(5)
    assert out[0].review == "love it"
    assert route.call_count == 1

    client.get_listing_reviews(5)  # cached
    assert route.call_count == 1

    stored = client.store.conn.execute(
        "SELECT review_text FROM reviews WHERE listing_id = 5"
    ).fetchone()
    assert stored["review_text"] == "love it"


@respx.mock
def test_get_listing_images_downloads_media(client):
    img = b"\x89PNG binary"
    respx.get(f"{BASE}/v3/application/listings/7/images").mock(
        return_value=httpx.Response(200, json={"count": 1, "results": [
            {"listing_id": 7, "listing_image_id": 70, "rank": 1,
             "url_fullxfull": "https://cdn/7.png"}]})
    )
    respx.get("https://cdn/7.png").mock(
        return_value=httpx.Response(200, content=img, headers={"Content-Type": "image/png"})
    )
    images = client.get_listing_images(7, download=True)
    assert images[0].url_fullxfull == "https://cdn/7.png"

    row = client.store.conn.execute(
        "SELECT media_file_id FROM listing_images WHERE listing_id = 7"
    ).fetchone()
    assert row["media_file_id"] is not None
    media = client.store.conn.execute("SELECT bytes FROM media_files").fetchone()
    assert media["bytes"] == len(img)


@respx.mock
def test_unknown_fields_survive_in_raw_json(client):
    respx.get(ACTIVE).mock(return_value=httpx.Response(200, json={"count": 1, "results": [
        {"listing_id": 1, "title": "t", "brand_new_etsy_field": "surprise"}]}))
    client.search("dad")
    raw = client.store.conn.execute(
        "SELECT response_json FROM api_calls WHERE operation_id = 'findAllListingsActive'"
    ).fetchone()["response_json"]
    assert "brand_new_etsy_field" in raw
