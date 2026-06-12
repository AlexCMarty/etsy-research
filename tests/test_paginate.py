from etsy_research.paginate import paginate
from etsy_research.transport import Response


def _resp(results, count):
    return Response(200, {"count": count, "results": results}, "", "http://x", 1)


def test_gathers_all_pages():
    pages = {
        0: _resp([{"listing_id": i} for i in range(100)], 250),
        100: _resp([{"listing_id": i} for i in range(100, 200)], 250),
        200: _resp([{"listing_id": i} for i in range(200, 250)], 250),
    }
    calls = []

    def fetch(limit, offset):
        calls.append((limit, offset))
        return pages[offset]

    results, responses = paginate(fetch)
    assert len(results) == 250
    assert [r["listing_id"] for r in results] == list(range(250))
    assert len(responses) == 3
    assert calls == [(100, 0), (100, 100), (100, 200)]


def test_respects_max_results():
    def fetch(limit, offset):
        return _resp([{"listing_id": i} for i in range(offset, offset + limit)], 1000)

    results, responses = paginate(fetch, max_results=150)
    assert len(results) == 150
    # Second page requested only the remaining 50.
    assert len(responses) == 2


def test_stops_on_short_page():
    def fetch(limit, offset):
        return _resp([{"listing_id": 1}], count=None)

    results, responses = paginate(fetch)
    assert len(results) == 1
    assert len(responses) == 1
