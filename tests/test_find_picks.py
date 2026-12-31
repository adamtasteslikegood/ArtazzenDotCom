"""Preview gallery checks. No AI, production gallery or real artwork is needed."""

import httpx
from fastapi.testclient import TestClient

from docs.prototypes.find import preview

ORIGIN = "http://127.0.0.1:8743"
GALLERY = "https://artazzen.com"
HEADERS = {"X-Find-Preview": "1"}


def entry(name: str, title: str = "Test &amp; ink") -> str:
    return (
        f'<a href="/artwork/{name}"><img alt="{title}" '
        f'src="/images/v1234567890/.derived/{name}.480.webp"></a>'
    )


def test_opening_picks_follow_gallery_changes(monkeypatch):
    content = entry("Blue%20sky.jpg") + entry("gone.jpg") + entry("moved.jpg")
    requests = []

    def gallery(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        assert request.method == "GET"
        assert "cookie" not in request.headers
        assert "authorization" not in request.headers
        assert request.headers["accept"] == "text/html"
        if str(request.url) == GALLERY + "/artwork/gone.jpg":
            return httpx.Response(404)
        if str(request.url) == GALLERY + "/artwork/moved.jpg":
            return httpx.Response(302, headers={"location": GALLERY + "/"})
        assert str(request.url) in {GALLERY + "/", GALLERY + "/artwork/Blue%20sky.jpg"}
        return httpx.Response(200, headers={"content-type": "text/html"}, text=content)

    original = httpx.AsyncClient
    monkeypatch.setattr(
        preview.httpx,
        "AsyncClient",
        lambda **kw: original(transport=httpx.MockTransport(gallery), **kw),
    )
    with TestClient(preview.app, base_url=ORIGIN) as client:
        assert client.get("/picks").status_code == 403
        assert not requests
        response = client.get("/picks", headers={**HEADERS, "Cookie": "test=1"})
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == [
            {
                "title": "Test & ink",
                "href": GALLERY + "/artwork/Blue%20sky.jpg",
                "image": GALLERY
                + "/images/v1234567890/.derived/Blue%20sky.jpg.480.webp",
            }
        ]
        content = ""
        assert client.get("/picks", headers=HEADERS).json() == []
        assert requests.count(GALLERY + "/") == 2


def test_only_matching_gallery_thumbnails_are_eligible():
    parser = preview.GalleryCards()
    parser.feed(
        entry("a.png") * 2
        + entry("b.jpg", "")
        + entry("c.jpg").replace("/artwork/", "https://other.example/artwork/")
        + entry("d.jpg").replace("/images/", "//other.example/images/")
        + entry("e.jpg").replace("e.jpg.480", "f.jpg.480")
        + entry("g.jpg").replace("v1234567890/.derived/g.jpg.480.webp", "g.jpg")
        + entry("..%2Fadmin")
        + entry("..%5Cadmin")
        + entry("..")
    )
    assert list(parser.cards) == [GALLERY + "/artwork/a.png"]


def test_gallery_failure_does_not_fall_back_to_saved_cards(monkeypatch):
    def offline(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("offline")

    original = httpx.AsyncClient
    monkeypatch.setattr(
        preview.httpx,
        "AsyncClient",
        lambda **kw: original(transport=httpx.MockTransport(offline), **kw),
    )
    with TestClient(preview.app, base_url=ORIGIN) as client:
        assert client.get("/picks", headers=HEADERS).status_code == 502
        assert client.get("/").status_code == 200
