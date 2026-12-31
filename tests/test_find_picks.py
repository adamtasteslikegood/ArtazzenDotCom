"""Exercise the loopback preview with all upstream requests intercepted."""

import json
from collections.abc import Callable

import httpx
import pytest
from fastapi.testclient import TestClient

from docs.prototypes.find import preview

ORIGIN = "http://127.0.0.1:8743"
GALLERY = "https://artazzen.com"
HEADERS = {"X-Find-Preview": "1"}


def preview_client(
    monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response]
) -> TestClient:
    original = httpx.AsyncClient
    monkeypatch.setattr(
        preview.httpx,
        "AsyncClient",
        lambda **kw: original(transport=httpx.MockTransport(handler), **kw),
    )
    return TestClient(preview.app, base_url=ORIGIN)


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

    with preview_client(monkeypatch, gallery) as client:
        assert client.get("/picks").status_code == 403
        wrong_host = {**HEADERS, "Host": "other.example"}
        assert client.get("/picks", headers=wrong_host).status_code == 403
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
        + entry("50%2520ink.jpg").replace("artwork/50%2520", "artwork/50%20")
    )
    assert list(parser.cards) == [
        GALLERY + "/artwork/a.png",
        GALLERY + "/artwork/50%2520ink.jpg",
    ]


def test_pick_checks_are_bounded_for_large_galleries(monkeypatch):
    requests = []

    def gallery(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        content = (
            "".join(entry(f"{i}.jpg") for i in range(30))
            if request.url.path == "/"
            else ""
        )
        return httpx.Response(200, headers={"content-type": "text/html"}, text=content)

    with preview_client(monkeypatch, gallery) as client:
        assert len(client.get("/picks", headers=HEADERS).json()) == 4
        assert len(requests) == len(set(requests)) == 5


def test_gallery_failure_does_not_fall_back_to_saved_cards(monkeypatch):
    def offline(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("offline")

    with preview_client(monkeypatch, offline) as client:
        assert client.get("/picks", headers=HEADERS).status_code == 502
        assert client.get("/").status_code == 200
        assert client.get("/preview.py").status_code == 404
        response = client.post(
            "/search",
            json={"messages": [{"role": "user", "content": "Blue"}]},
            headers={"Origin": ORIGIN},
        )
        assert response.status_code == 502


def test_reject_non_html_gallery_and_omit_unreachable_detail(monkeypatch):
    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/":
            raise httpx.ReadTimeout("detail unavailable")
        return httpx.Response(200, headers={"content-type": media}, text=entry("a.jpg"))

    with preview_client(monkeypatch, upstream) as client:
        media = "text/plain"
        assert client.get("/picks", headers=HEADERS).status_code == 502
        media = "text/html"
        assert client.get("/picks", headers=HEADERS).json() == []


@pytest.mark.parametrize("path", ["/search", "/chat/completions"])
def test_preview_relay_forwards_only_messages_from_loopback(monkeypatch, path):
    calls = []
    payload = {"messages": [{"role": "user", "content": "Blue"}]}

    def upstream(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        assert request.method == "POST"
        assert json.loads(request.content) == payload
        assert "cookie" not in request.headers
        assert "authorization" not in request.headers
        return httpx.Response(429, json={"error": "slow down"})

    with preview_client(monkeypatch, upstream) as client:
        foreign = {"Origin": "https://other.example"}
        assert client.post(path, json=payload, headers=foreign).status_code == 403
        assert not calls
        response = client.post(
            path,
            json={**payload, "extra": "ignored"},
            headers={"Origin": ORIGIN, "Authorization": "test", "Cookie": "test=1"},
        )
        assert calls == [preview.ENDPOINT + path]
        assert response.status_code == 429
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == {"error": "slow down"}
