"""Independent offline transport for captured financial-statement responses."""
import gzip
import json
from pathlib import Path

import httpx

FIXTURE_MANIFEST_VERSION = "financial-statements-fixture-replay/1"

__all__ = ["FIXTURE_MANIFEST_VERSION", "FixtureFileTransport"]


class _LazyFixtureStream(httpx.SyncByteStream):
    """Lazy byte stream so BudgetedHTTPTransport meters the replay bytes.

    Without this the MockTransport short-circuits and offline receipts show
    zero response bytes (W19-R9).
    """

    def __init__(self, payload: bytes):
        self._payload = payload

    def __iter__(self):
        yield self._payload


class FixtureFileTransport:
    """Serves frozen gzip responses by exact URL for offline replay."""

    def __init__(self, fixture_root: Path):
        self.fixture_root = fixture_root
        manifest_path = fixture_root / "manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError(f"fixture manifest missing: {manifest_path.name}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.by_url: dict[str, bytes] = {}
        for entry in manifest.get("fixtures", []):
            url = entry["url"]
            payload = gzip.decompress((fixture_root / entry["file"]).read_bytes())
            self.by_url[url] = payload

    def __call__(self, request):  # httpx handler protocol
        url = str(request.url)
        if url not in self.by_url:
            return httpx.Response(
                404, json={"error": "fixture_not_found", "url": url.split("?")[0]}
            )
        return httpx.Response(
            200,
            stream=_LazyFixtureStream(self.by_url[url]),
            headers={"content-type": "application/json; charset=utf-8"},
        )
