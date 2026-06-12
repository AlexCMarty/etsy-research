import httpx
import respx

from etsy_research.media import MediaDownloader
from etsy_research.store import Store


@respx.mock
def test_download_writes_file_and_dedupes(tmp_path, config):
    store = Store.open(":memory:")
    img = b"\xff\xd8\xff\xff binary jpeg bytes"
    respx.get("https://cdn/a.jpg").mock(
        return_value=httpx.Response(200, content=img, headers={"Content-Type": "image/jpeg"})
    )
    respx.get("https://cdn/b.jpg").mock(
        return_value=httpx.Response(200, content=img, headers={"Content-Type": "image/jpeg"})
    )

    dl = MediaDownloader(store, tmp_path / "media")
    id_a = dl.download("https://cdn/a.jpg", source_type="listing_image")
    id_b = dl.download("https://cdn/b.jpg", source_type="listing_image")

    assert id_a == id_b  # identical bytes -> one media row
    rows = store.conn.execute("SELECT local_path, content_type FROM media_files").fetchall()
    assert len(rows) == 1
    assert rows[0]["content_type"] == "image/jpeg"

    path = rows[0]["local_path"]
    assert path.endswith(".jpg")
    with open(path, "rb") as fh:
        assert fh.read() == img
    dl.close()
    store.close()


def test_download_none_url_returns_none(tmp_path, config):
    store = Store.open(":memory:")
    dl = MediaDownloader(store, tmp_path / "media")
    assert dl.download("", source_type="review_image") is None
    dl.close()
    store.close()
