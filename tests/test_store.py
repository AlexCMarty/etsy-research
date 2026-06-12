import json

import pytest

from etsy_research.store import Store


@pytest.fixture
def store():
    s = Store.open(":memory:")
    yield s
    s.close()


def _api_call(store, op="getListing", key="k1"):
    return store.record_api_call(
        operation_id=op, method="GET", url="https://x/y", params={"a": 1},
        http_status=200, response_json='{"ok": true}', latency_ms=12, key=key,
    )


def test_record_and_lookup_api_call(store):
    call_id = _api_call(store, key="abc")
    row = store.latest_api_call("abc")
    assert row is not None
    assert row["id"] == call_id
    assert row["operation_id"] == "getListing"
    assert json.loads(row["response_json"]) == {"ok": True}


def test_latest_api_call_ignores_non_200(store):
    store.record_api_call(operation_id="getListing", method="GET", url="u",
                          params={}, http_status=404, response_json=None,
                          latency_ms=1, key="missing")
    assert store.latest_api_call("missing") is None


def test_listing_snapshots_are_append_only(store):
    call_id = _api_call(store)
    listing = {"listing_id": 42, "title": "v1", "price": {"amount": 1999, "divisor": 100,
               "currency_code": "USD"}, "tags": ["dad", "funny"]}
    store.insert_listing_snapshot(listing, call_id)
    listing["title"] = "v2"
    store.insert_listing_snapshot(listing, call_id)

    rows = store.conn.execute(
        "SELECT title FROM listing_snapshots WHERE listing_id = 42 ORDER BY id"
    ).fetchall()
    assert [r["title"] for r in rows] == ["v1", "v2"]  # history kept, nothing overwritten

    latest = store.conn.execute(
        "SELECT title FROM v_latest_listing WHERE listing_id = 42"
    ).fetchone()
    assert latest["title"] == "v2"  # view exposes newest


def test_raw_json_preserves_unknown_fields(store):
    call_id = _api_call(store)
    listing = {"listing_id": 7, "title": "t", "some_future_field": "keep me"}
    store.insert_listing_snapshot(listing, call_id)
    raw = store.conn.execute(
        "SELECT raw_json FROM listing_snapshots WHERE listing_id = 7"
    ).fetchone()["raw_json"]
    assert json.loads(raw)["some_future_field"] == "keep me"


def test_search_round_trip_in_order(store):
    call_id = _api_call(store, op="findAllListingsActive", key="search1")
    listings = [
        {"listing_id": 1, "title": "first", "price": {"amount": 1000, "divisor": 100,
         "currency_code": "USD"}},
        {"listing_id": 2, "title": "second", "price": {"amount": 2000, "divisor": 100,
         "currency_code": "USD"}},
    ]
    for ls in listings:
        store.insert_listing_snapshot(ls, call_id)
    search_id = store.insert_search(
        keywords="funny dad", key="search1", sort_on=None, sort_order=None,
        min_price=None, max_price=None, taxonomy_id=None, result_count=2, api_call_id=call_id,
    )
    store.insert_search_results(search_id, listings)

    assert store.latest_search("search1")["id"] == search_id
    rows = store.search_listings(search_id)
    assert [r["title"] for r in rows] == ["first", "second"]
    assert [r["position"] for r in rows] == [0, 1]


def test_media_dedup_by_hash(store):
    first = store.insert_media_file(
        source_type="listing_image", source_url="http://a/1.jpg",
        local_path="media/1.jpg", sha256="deadbeef", bytes_=100, content_type="image/jpeg",
    )
    second = store.insert_media_file(
        source_type="listing_image", source_url="http://b/2.jpg",
        local_path="media/2.jpg", sha256="deadbeef", bytes_=100, content_type="image/jpeg",
    )
    assert first == second  # same content hash -> one row reused
    count = store.conn.execute("SELECT COUNT(*) AS c FROM media_files").fetchone()["c"]
    assert count == 1
