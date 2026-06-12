"""Download media binaries to disk and register them in the store (deduped by hash).

Etsy CDN URLs can change or expire, so we keep the actual bytes. Files are named by
their content hash, so identical images/videos are stored once on disk and once in
the ``media_files`` table.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import httpx

from etsy_research.store import Store

_EXT_BY_TYPE = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "video/mp4": ".mp4",
}


def _extension(url: str, content_type: str | None) -> str:
    if content_type:
        base = content_type.split(";")[0].strip()
        if base in _EXT_BY_TYPE:
            return _EXT_BY_TYPE[base]
    suffix = Path(url.split("?")[0]).suffix
    return suffix if suffix else ".bin"


class MediaDownloader:
    def __init__(self, store: Store, media_dir: Path, *, client: httpx.Client | None = None) -> None:
        self.store = store
        self.media_dir = Path(media_dir)
        self._client = client or httpx.Client(timeout=60.0, follow_redirects=True)

    def close(self) -> None:
        self._client.close()

    def download(self, url: str, *, source_type: str) -> int | None:
        """Download ``url``, store the bytes, and return the media_files row id.

        Returns the existing row id if identical content was already downloaded.
        Returns None if the URL is falsy.
        """
        if not url:
            return None

        resp = self._client.get(url)
        resp.raise_for_status()
        data = resp.content
        sha = hashlib.sha256(data).hexdigest()

        existing = self.store.find_media_by_hash(sha)
        if existing is not None:
            return int(existing["id"])

        content_type = resp.headers.get("Content-Type")
        ext = _extension(url, content_type)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        path = self.media_dir / f"{sha}{ext}"
        if not path.exists():
            path.write_bytes(data)

        return self.store.insert_media_file(
            source_type=source_type,
            source_url=url,
            local_path=str(path),
            sha256=sha,
            bytes_=len(data),
            content_type=content_type,
        )
