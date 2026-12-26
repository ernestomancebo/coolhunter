"""API test fixtures: a seeded Faker and an environment with no COOLHUNTER_* variables."""

import os

import pytest


@pytest.fixture
def fake():
    from faker import Faker

    instance = Faker()
    instance.seed_instance(0)
    return instance


@pytest.fixture
def clean_env(monkeypatch):
    for name in list(os.environ):
        if name.startswith("COOLHUNTER_"):
            monkeypatch.delenv(name)
    return monkeypatch


STORE_ID = "teststore123"
BLOB_API = "https://vercel.com/api/blob"
DELIVERY_HOST = f"{STORE_ID.lower()}.private.blob.vercel-storage.com"


class FakeBlobServer:
    """The Vercel Blob API and a private store's delivery host, over httpx.MockTransport.

    `blobs` maps pathname to (content, uploaded_at). Listing pages hold at most
    `page_limit` blobs, so pagination shows with a few. `download_error` and
    `delete_error` make those calls fail: an HTTP status, or an exception the
    transport raises. `stream_error` breaks a download after its first chunk.
    """

    def __init__(self) -> None:
        from coolhunter_api.testing import NOW

        self.store_id = STORE_ID
        self.now = NOW
        self.blobs: dict[str, tuple[bytes, object]] = {}
        self.page_limit = 1000
        self.requests: list = []
        self.deleted: list[str] = []
        self.delete_batches: list[list[str]] = []
        self.chunks_served = 0
        self.download_error: int | Exception | None = None
        self.delete_error: int | Exception | None = None
        self.head_error: int | Exception | None = None
        self.stream_error: Exception | None = None
        self.content_length = True

    def put(self, pathname: str, content: bytes = b"x", uploaded_at=None) -> None:
        self.blobs[pathname] = (content, uploaded_at or self.now)

    def client(self):
        import httpx

        return httpx.AsyncClient(transport=httpx.MockTransport(self._handle))

    def _handle(self, request):
        import json
        from urllib.parse import unquote

        import httpx

        self.requests.append(request)
        if request.url.host == DELIVERY_HOST and request.method == "GET":
            return self._download(unquote(request.url.path.removeprefix("/")))
        path = f"{request.url.scheme}://{request.url.host}{request.url.path}"
        if path == BLOB_API and request.method == "GET":
            if "url" in request.url.params:
                return self._head(request.url.params["url"])
            return self._list(request.url.params)
        if path.rstrip("/") == BLOB_API and request.method == "PUT":
            return self._put(request)
        if path == f"{BLOB_API}/delete" and request.method == "POST":
            return self._delete(json.loads(request.content)["urls"])
        return httpx.Response(404, json={"error": {"code": "not_found"}})

    @staticmethod
    def _fail(error):
        import httpx

        if isinstance(error, Exception):
            raise error
        return httpx.Response(error, json={"error": {"code": "unknown_error"}})

    def _put(self, request):
        import httpx

        pathname = request.url.params["pathname"]
        overwrite = request.headers.get("x-allow-overwrite") == "1"
        if pathname in self.blobs and not overwrite:
            return httpx.Response(400, json={"error": {"code": "bad_request"}})
        self.put(pathname, request.content)
        url = f"https://{DELIVERY_HOST}/{pathname}"
        content_type = request.headers.get("x-content-type", "")
        return httpx.Response(
            200,
            json={
                "url": url,
                "downloadUrl": f"{url}?download=1",
                "pathname": pathname,
                "contentType": content_type,
                "contentDisposition": "inline",
                "etag": '"1"',
            },
        )

    def _head(self, pathname: str):
        import httpx

        if self.head_error is not None:
            return self._fail(self.head_error)
        if pathname not in self.blobs:
            return httpx.Response(404, json={"error": {"code": "not_found"}})
        content, uploaded_at = self.blobs[pathname]
        url = f"https://{DELIVERY_HOST}/{pathname}"
        return httpx.Response(
            200,
            json={
                "url": url,
                "downloadUrl": f"{url}?download=1",
                "pathname": pathname,
                "size": len(content),
                "uploadedAt": uploaded_at.isoformat(),
                "etag": '"1"',
            },
        )

    def _download(self, pathname: str):
        import httpx

        if self.download_error is not None:
            return self._fail(self.download_error)
        if pathname not in self.blobs:
            return httpx.Response(404, json={"error": {"code": "not_found"}})
        content = self.blobs[pathname][0]
        chunks = [content[i : i + 1024] for i in range(0, len(content), 1024)]

        async def body():
            for n, chunk in enumerate(chunks):
                if n == 1 and self.stream_error is not None:
                    raise self.stream_error
                self.chunks_served += 1
                yield chunk

        headers = {"content-type": "image/jpeg"}
        if self.content_length:
            headers["content-length"] = str(len(content))
        return httpx.Response(200, headers=headers, content=body())

    def _list(self, params):
        import httpx

        prefix = params.get("prefix", "")
        start = int(params.get("cursor", "0"))
        limit = min(int(params.get("limit", "1000")), self.page_limit)
        names = sorted(name for name in self.blobs if name.startswith(prefix))
        page = names[start : start + limit]
        more = start + limit < len(names)
        body = {
            "blobs": [
                {
                    "url": f"https://{DELIVERY_HOST}/{name}",
                    "downloadUrl": f"https://{DELIVERY_HOST}/{name}?download=1",
                    "pathname": name,
                    "size": len(self.blobs[name][0]),
                    "uploadedAt": self.blobs[name][1].isoformat(),
                    "etag": f'"{n}"',
                }
                for n, name in enumerate(page)
            ],
            "hasMore": more,
        }
        if more:
            body["cursor"] = str(start + limit)
        return httpx.Response(200, json=body)

    def _delete(self, urls: list[str]):
        import httpx

        if self.delete_error is not None:
            return self._fail(self.delete_error)
        self.delete_batches.append(list(urls))
        for url in urls:
            name = url.removeprefix(f"https://{DELIVERY_HOST}/")
            self.deleted.append(name)
            self.blobs.pop(name, None)
        return httpx.Response(200, json={})


@pytest.fixture
def blob_server():
    return FakeBlobServer()


@pytest.fixture
def make_product():
    """A catalog product with one available variant, priced as asked."""
    from decimal import Decimal

    from coolhunter_api.domain.catalog import CatalogProduct, CatalogVariant

    def build(price="10", currency="USD", title="x", seller="s"):
        variant = CatalogVariant(
            id="v",
            title=title,
            price=Decimal(price),
            currency=currency,
            available=True,
            seller=seller,
            url="https://example.com/x",
            options={},
        )
        return CatalogProduct(
            id=f"p{price}", title=title, image_url=None, variants=(variant,)
        )

    return build
