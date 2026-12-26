import asyncio
import base64
import io
import json
import os
import re
import threading
import time
from contextlib import asynccontextmanager
from html import unescape
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import quote, urlparse
from xml.etree import ElementTree

import jsonschema
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

import main as gallery_app
from app import config, routes_admin
from main import ALLOWED_IMAGE_EXTENSIONS, IMAGES_DIR, app


def _basic_auth_header(username: str = "admin", password: str = "testpass") -> dict:
    """Return an Authorization header dict for HTTP Basic Auth."""
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


@pytest.fixture(scope="function")
def client():
    """Create a TestClient instance for the app."""
    with TestClient(gallery_app.create_app()) as c:
        yield c


@pytest.fixture(scope="function")
def authed_client(monkeypatch):
    """TestClient with ADMIN_PASSWORD set and correct auth headers baked in."""
    monkeypatch.setenv("ADMIN_PASSWORD", "testpass")
    with TestClient(app) as c:
        c.headers.update(_basic_auth_header())
        yield c


@pytest.fixture(autouse=True)
def disable_ambient_openai_credentials(monkeypatch):
    """Tests opt into stubbed AI explicitly; never use a developer's real key."""
    monkeypatch.setattr(gallery_app.ai_metadata, "_get_openai_api_key", lambda: None)


def _write_test_sidecar_atomically(path: Path, contents: str) -> None:
    """Publish a watched test sidecar without exposing a truncated file."""
    staged = path.with_name(f".{path.name}.tmp")
    staged.write_text(contents)
    os.replace(staged, path)


def setup_function(function):
    """Create a dummy image file for testing."""
    if not IMAGES_DIR.exists():
        IMAGES_DIR.mkdir(parents=True)
    dummy_image_path = IMAGES_DIR / "test_image.jpg"
    if not dummy_image_path.exists():
        dummy_image_path.touch()

    # Create a dummy sidecar file
    dummy_sidecar_path = IMAGES_DIR / "test_image.json"
    if not dummy_sidecar_path.exists():
        # TestClient startup runs the watcher in another thread. Publish the
        # complete fixture atomically so it can never parse a truncated file.
        _write_test_sidecar_atomically(
            dummy_sidecar_path,
            '{"title": "Test Image", "description": "A test image."}',
        )


def teardown_function(function):
    """Remove dummy files after tests."""
    for name in ("test_image.jpg", "test_image.json", "upload_test.png", "evil.svg"):
        p = IMAGES_DIR / name
        if p.exists():
            os.remove(p)
        # Remove the auto-generated sidecar only for image files (not .json files)
        if p.suffix.lower() != ".json":
            sidecar = p.with_suffix(".json")
            if sidecar.exists():
                os.remove(sidecar)


# ---------------------------------------------------------------------------
# Public gallery routes
# ---------------------------------------------------------------------------


def test_read_root(client: TestClient):
    """Test the root endpoint."""
    response = client.get("/")
    assert response.status_code == 200
    footer_start = response.text.find("<footer")
    assert footer_start != -1
    footer_end = response.text.find("</footer>", footer_start)
    assert footer_end != -1
    assert "<p>Artazzen</p>" in response.text[footer_start:footer_end]
    assert 'aria-current="page">Gallery</a>' in response.text
    assert 'aria-current="page">Collections</a>' not in response.text


def _approve_test_image():
    _write_test_sidecar_atomically(
        IMAGES_DIR / "test_image.json",
        '{"title": "Test Image", "description": "A test image.", "status": "approved"}',
    )


def test_artwork_detail(client: TestClient):
    """Test the artwork detail endpoint."""
    _approve_test_image()
    response = client.get("/artwork/test_image.jpg")
    assert response.status_code == 200
    assert "Test Image" in response.text


# ---------------------------------------------------------------------------
# SEO: robots.txt, sitemap.xml, canonical tags
# ---------------------------------------------------------------------------


def test_robots_txt(client: TestClient):
    response = client.get("/robots.txt")
    assert response.status_code == 200
    assert "text/plain" in response.headers["content-type"]
    assert "Disallow: /admin" in response.text
    assert "Sitemap:" in response.text
    assert "sitemap.xml" in response.text


def test_content_signal_in_robots_and_public_headers(
    client: TestClient, authed_client: TestClient, tmp_path, monkeypatch
):
    signal = "search=yes, ai-input=yes, ai-train=no, use=reference"
    monkeypatch.setattr(gallery_app.config, "CONTENT_SIGNAL", signal)
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "signal.jpg")
    media.ensure_derivatives(image_root / "signal.jpg")

    robots = client.get("/robots.txt").text
    assert robots.startswith(f"User-agent: *\nContent-Signal: {signal}\n")
    assert client.get("/").headers["content-signal"] == signal
    artwork = client.get("/artwork/signal.jpg")
    assert artwork.status_code == 200
    assert artwork.headers["content-signal"] == signal
    image = client.get(media.derivative_url("signal.jpg", 1600))
    assert image.status_code == 200
    assert image.headers["content-signal"] == signal
    assert "content-signal" not in authed_client.get("/admin").headers


def test_empty_content_signal_leaves_robots_and_headers_out(
    client: TestClient, monkeypatch
):
    monkeypatch.setattr(gallery_app.config, "CONTENT_SIGNAL", "")
    assert "Content-Signal" not in client.get("/robots.txt").text
    assert "content-signal" not in client.get("/").headers


def test_sitemap_xml(client: TestClient):
    response = client.get("/sitemap.xml")
    assert response.status_code == 200
    assert "application/xml" in response.headers["content-type"]
    assert "<urlset" in response.text
    assert "<loc>" in response.text


def test_sitemap_is_parseable_and_has_utc_lastmod(
    client: TestClient, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "dated.jpg", status="approved")
    response = client.get("/sitemap.xml")

    document = ElementTree.fromstring(response.content)
    namespace = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    artwork_url = next(
        node
        for node in document.findall("sm:url", namespace)
        if node.findtext("sm:loc", namespaces=namespace).endswith("/artwork/dated.jpg")
    )
    assert artwork_url.findtext("sm:lastmod", namespaces=namespace).endswith("Z")


def test_sitemap_escapes_special_characters(client: TestClient, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "a&b.jpg", status="approved")
    response = client.get("/sitemap.xml")

    # Parsing proves that ampersands are XML-escaped while the decoded URL is intact.
    document = ElementTree.fromstring(response.content)
    namespace = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locations = [node.text for node in document.findall(".//sm:loc", namespace)]
    assert "https://artazzen.com/artwork/a%26b.jpg" in locations


def test_sitemap_excludes_empty_collections(client: TestClient, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "member.jpg", collections=["filled"])
    gallery_app.curation.upsert_collection({"id": "filled", "title": "Filled"})
    gallery_app.curation.upsert_collection({"id": "empty", "title": "Empty"})

    response = client.get("/sitemap.xml")
    assert "/collections/filled" in response.text
    assert "/collections/empty" not in response.text


def test_sitemap_includes_parent_collection_with_child_page(
    client: TestClient, tmp_path, monkeypatch
):
    _make_curation_root(tmp_path, monkeypatch)
    gallery_app.curation.upsert_collection({"id": "parent", "title": "Parent"})
    gallery_app.curation.upsert_collection(
        {"id": "child", "title": "Child", "parent": "parent"}
    )

    response = client.get("/sitemap.xml")
    assert "/collections/parent" in response.text
    assert "/collections/child" not in response.text


def test_sitemap_tolerates_malformed_collection_artwork_filename(
    client: TestClient, tmp_path, monkeypatch
):
    _make_curation_root(tmp_path, monkeypatch)
    gallery_app.curation.upsert_collection({"id": "bad", "title": "Bad"})
    monkeypatch.setattr(
        gallery_app.curation,
        "collection_view",
        lambda _slug: {
            "artworks": [{"name": "../outside.jpg"}],
            "series": [],
            "children": [],
        },
    )

    response = client.get("/sitemap.xml")
    assert response.status_code == 200


def test_sitemap_approval_transition_adds_and_removes(
    client: TestClient, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "transition.jpg", status="pending")
    assert "/artwork/transition.jpg" not in client.get("/sitemap.xml").text

    sidecar_path = image_root / "transition.json"
    metadata = json.loads(sidecar_path.read_text())
    metadata["status"] = "approved"
    sidecar_path.write_text(json.dumps(metadata))
    assert "/artwork/transition.jpg" in client.get("/sitemap.xml").text

    metadata["status"] = "hidden"
    sidecar_path.write_text(json.dumps(metadata))
    assert "/artwork/transition.jpg" not in client.get("/sitemap.xml").text


def test_sitemap_contains_only_approved_artworks(
    client: TestClient, tmp_path, monkeypatch
):
    image_root = tmp_path / "images"
    image_root.mkdir()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    _add_image(image_root, "visible.jpg", status="approved")
    _add_image(image_root, "hidden.jpg", status="pending")
    gallery_app.curation.ensure_registries()

    response = client.get("/sitemap.xml")
    assert response.status_code == 200
    assert "/artwork/visible.jpg" in response.text
    assert "/artwork/hidden.jpg" not in response.text


def test_sitemap_lists_one_image_per_approved_artwork(
    client: TestClient, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    for name in ("shown.jpg", "a&b.jpg"):
        _add_real_image(image_root, name, size=(200, 100))
        media.ensure_derivatives(image_root / name)
    _add_image(image_root, "waiting.jpg", status="pending")
    _add_image(image_root, "tucked.jpg", status="hidden")

    response = client.get("/sitemap.xml")
    document = ElementTree.fromstring(response.content)
    namespace = {
        "sm": "http://www.sitemaps.org/schemas/sitemap/0.9",
        "image": "http://www.google.com/schemas/sitemap-image/1.1",
    }
    images = {}
    for node in document.findall("sm:url", namespace):
        locations = [
            loc.text for loc in node.findall("image:image/image:loc", namespace)
        ]
        if locations:
            images[node.findtext("sm:loc", namespaces=namespace)] = locations

    site = "https://artazzen.com"
    assert set(images) == {f"{site}/artwork/shown.jpg", f"{site}/artwork/a%26b.jpg"}
    for name in ("shown.jpg", "a&b.jpg"):
        page = f"{site}/artwork/{quote(name, safe='')}"
        assert images[page] == [f"{site}{media.derivative_url(name, 1600)}"]
        assert "/images/v" in images[page][0]
    assert "waiting.jpg" not in response.text
    assert "tucked.jpg" not in response.text


def test_sitemap_image_is_display_derivative_once_built(
    client: TestClient, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "big.jpg", status="approved")
    gallery_app.media.ensure_derivatives(image_root / "big.jpg")

    response = client.get("/sitemap.xml")
    display = gallery_app.media.derivative_url(
        "big.jpg", gallery_app.config.DISPLAY_WIDTH
    )
    assert "/.derived/" in display and display.endswith(".webp")
    assert f"<image:loc>https://artazzen.com{display}</image:loc>" in response.text
    assert gallery_app.media.public_url("big.jpg") not in response.text


def test_sitemap_lastmod_advances_when_the_listed_image_changes(
    client: TestClient, tmp_path, monkeypatch
):
    import shutil
    from datetime import UTC, datetime

    from PIL import Image

    media = gallery_app.media
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "big.jpg", status="approved")
    source = image_root / "big.jpg"
    display = media.derivative_path("big.jpg", gallery_app.config.DISPLAY_WIDTH)
    namespace = {
        "sm": "http://www.sitemaps.org/schemas/sitemap/0.9",
        "image": "http://www.google.com/schemas/sitemap-image/1.1",
    }

    def changed(path):
        stat = path.stat()
        return datetime.fromtimestamp(max(stat.st_mtime, stat.st_ctime), UTC)

    def entry():
        document = ElementTree.fromstring(client.get("/sitemap.xml").content)
        node = next(
            node
            for node in document.findall("sm:url", namespace)
            if node.findtext("sm:loc", namespaces=namespace).endswith("/big.jpg")
        )
        lastmod = node.findtext("sm:lastmod", namespaces=namespace)
        return (
            node.findtext("image:image/image:loc", namespaces=namespace),
            datetime.fromisoformat(lastmod),
        )

    def later():
        # File times can be as coarse as a kernel tick; keep the steps apart.
        time.sleep(0.05)

    # Missing: the page is still dated by its source and sidecar.
    missing_loc, missing_lastmod = entry()
    assert missing_loc is None
    assert missing_lastmod == max(changed(source), changed(source.with_suffix(".json")))

    # Built: the entry switches to the WebP and its date moves with it.
    later()
    media.ensure_derivatives(source)
    built_loc, built_lastmod = entry()
    assert built_loc.endswith(".webp") and "/.derived/" in built_loc
    assert built_lastmod == changed(display) > missing_lastmod

    # Source replaced the way a path import does it: `copy2` keeps the
    # incoming file's modified time, here older than every file in place.
    # A stale WebP is omitted, but the page date still follows the source.
    later()
    incoming, stage = tmp_path / "incoming.jpg", tmp_path / "stage.jpg"
    Image.new("RGB", (1800, 900), (10, 200, 90)).save(incoming)
    os.utime(incoming, (time.time() - 86400,) * 2)
    shutil.copy2(incoming, stage)
    os.replace(stage, source)
    assert source.stat().st_mtime == incoming.stat().st_mtime
    stale_loc, stale_lastmod = entry()
    assert stale_loc is None
    assert stale_lastmod == changed(source) > built_lastmod

    # Rebuilt: a new WebP URL, and the date advances again.
    later()
    media.ensure_derivatives(source)
    rebuilt_loc, rebuilt_lastmod = entry()
    assert rebuilt_loc.endswith(".webp") and rebuilt_loc != built_loc
    assert rebuilt_lastmod == changed(display) > stale_lastmod


# ---------------------------------------------------------------------------
# /llms.txt
# ---------------------------------------------------------------------------

_LLMS_SITE = "https://artazzen.com"
# An entry whose link text and note contain no unescaped Markdown markup.
_LLMS_ENTRY = re.compile(
    r"- \[(?P<title>(?:[^\[\]\\`*_~<>]|\\.)+)\]"
    r"\((?P<url>https://artazzen\.com/[^\s()<>\[\]]*)\)"
    r"(?:: (?P<note>(?:[^\[\]\\`*_~<>]|\\.)+))?"
)


def _llms_sections(client: TestClient) -> dict[str, dict[str, tuple[str, str | None]]]:
    """Parse /llms.txt strictly into {H2 heading: {url: (link text, note)}}."""
    response = client.get("/llms.txt")
    assert response.status_code == 200
    text = response.text
    assert text.endswith("\n") and not text.endswith("\n\n")
    lines = text[:-1].split("\n")
    assert lines[0].startswith("# ") and lines[1] == ""
    assert lines[2].startswith("> ") and lines[3] == ""
    sections: dict[str, dict[str, tuple[str, str | None]]] = {}
    current = None
    for line in lines[4:]:
        if not line:
            continue
        if line.startswith("## "):
            assert line[3:] not in sections, line
            current = sections.setdefault(line[3:], {})
            continue
        entry = _LLMS_ENTRY.fullmatch(line)
        assert entry and current is not None, line
        assert entry["url"] not in current, line
        current[entry["url"]] = (entry["title"], entry["note"])
    assert all(sections.values()), "a section without entries"
    return sections


def _sitemap_locations(client: TestClient) -> set[str]:
    document = ElementTree.fromstring(client.get("/sitemap.xml").content)
    namespace = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    return {node.text for node in document.findall("sm:url/sm:loc", namespace)}


def test_llms_txt_follows_the_llmstxt_layout(client: TestClient, tmp_path, monkeypatch):
    _curation_fixture(tmp_path, monkeypatch)
    response = client.get("/llms.txt")
    assert response.headers["content-type"] == "text/plain; charset=utf-8"
    assert response.text.startswith(f"# {gallery_app.config.GALLERY_TITLE}\n\n> ")

    sections = _llms_sections(client)
    assert list(sections) == ["Collections", "Artworks", "Optional"]
    assert sections["Collections"] == {
        f"{_LLMS_SITE}/collections/flora": ("Flora", None)
    }
    assert sections["Artworks"] == {
        f"{_LLMS_SITE}/artwork/a.jpg": ("A", None),
        f"{_LLMS_SITE}/artwork/b.jpg": ("B", None),
        f"{_LLMS_SITE}/artwork/c.jpg": ("C", None),
    }
    assert set(sections["Optional"]) == {
        f"{_LLMS_SITE}/",
        f"{_LLMS_SITE}/collections",
        f"{_LLMS_SITE}/join",
    }
    # Every entry is a page that answers, and one the sitemap lists too.
    links = {url for entries in sections.values() for url in entries}
    assert links <= _sitemap_locations(client)
    for url in links:
        assert client.get(url.removeprefix(_LLMS_SITE)).status_code == 200, url


def test_llms_txt_lists_only_approved_artworks(
    client: TestClient, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "shown.jpg", title="Shown", caption="A short caption")
    _add_image(image_root, "waiting.jpg", title="Waiting", status="pending")
    _add_image(image_root, "tucked.jpg", title="Tucked", status="hidden")

    assert _llms_sections(client)["Artworks"] == {
        f"{_LLMS_SITE}/artwork/shown.jpg": ("Shown", "A short caption")
    }
    text = client.get("/llms.txt").text
    for private in ("waiting.jpg", "Waiting", "tucked.jpg", "Tucked"):
        assert private not in text

    # Approval and withdrawal show on the next request, with no restart.
    sidecar_path = image_root / "waiting.json"
    metadata = json.loads(sidecar_path.read_text())
    metadata["status"] = "approved"
    sidecar_path.write_text(json.dumps(metadata))
    assert f"{_LLMS_SITE}/artwork/waiting.jpg" in _llms_sections(client)["Artworks"]

    metadata["status"] = "hidden"
    sidecar_path.write_text(json.dumps(metadata))
    assert "waiting.jpg" not in client.get("/llms.txt").text


def test_llms_txt_reads_each_sidecar_once(client: TestClient, tmp_path, monkeypatch):
    # Startup intake reads sidecars too; let it finish before counting.
    client.portal.call(client.app.state.intake.idle)
    image_root = _make_curation_root(tmp_path, monkeypatch)
    curation = gallery_app.curation
    for slug in ("first", "second", "third"):
        curation.upsert_collection({"id": slug})
    _add_image(image_root, "shared.jpg", collections=["first", "second"])
    _add_image(image_root, "hidden.jpg", status="hidden", collections=["third"])

    read = gallery_app.sidecars._read_sidecar
    reads = []

    def record_read(path):
        reads.append(path.name)
        return read(path)

    monkeypatch.setattr(gallery_app.sidecars, "_read_sidecar", record_read)
    sections = _llms_sections(client)
    assert set(sections["Collections"]) == {
        f"{_LLMS_SITE}/collections/first",
        f"{_LLMS_SITE}/collections/second",
    }
    assert sorted(reads) == ["hidden.json", "shared.json"]


def test_llms_txt_preserves_trailing_hash_in_heading(client: TestClient, monkeypatch):
    from markdown_it import MarkdownIt

    monkeypatch.setattr(gallery_app.config, "GALLERY_TITLE", "Studio #")
    response = client.get("/llms.txt")
    assert MarkdownIt("commonmark").render(response.text).splitlines()[0] == (
        "<h1>Studio #</h1>"
    )


def test_llms_txt_lists_only_collections_that_show_approved_artwork(
    client: TestClient, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    curation = gallery_app.curation
    for entry in (
        {"id": "filled", "title": "Filled", "description": "Direct\nmembers"},
        {"id": "empty", "title": "Empty"},
        {"id": "waiting", "title": "Waiting"},
        {"id": "strips", "title": "Strips"},
        {"id": "parent", "title": "Parent", "order": 1},
        {"id": "child", "title": "Child", "parent": "parent"},
        {"id": "hollow", "title": "Hollow"},
        {"id": "hollow-child", "title": "Hollow Child", "parent": "hollow"},
        {"id": "shelved", "title": "Shelved"},
    ):
        curation.upsert_collection(entry)
    _add_image(image_root, "direct.jpg", collections=["filled"])
    _add_image(image_root, "pending.jpg", status="pending", collections=["waiting"])
    _add_image(image_root, "hidden.jpg", status="hidden", collections=["waiting"])
    _add_image(image_root, "nested.jpg", collections=["child"])
    _add_image(image_root, "strip.jpg")
    curation.upsert_series(
        {
            "id": "edits",
            "title": "Edits",
            "collection": "strips",
            "images": ["strip.jpg"],
        }
    )

    # A series counts only through an approved work in it.
    curation.upsert_series(
        {
            "id": "drafts",
            "title": "Drafts",
            "collection": "shelved",
            "images": ["pending.jpg", "hidden.jpg"],
        }
    )

    listed = _llms_sections(client)["Collections"]
    assert listed == {
        f"{_LLMS_SITE}/collections/filled": ("Filled", "Direct members"),
        f"{_LLMS_SITE}/collections/strips": ("Strips", None),
        f"{_LLMS_SITE}/collections/parent": ("Parent", None),
        f"{_LLMS_SITE}/collections/child": ("Parent / Child", None),
    }
    # A sub-collection follows its parent.
    order = [url.rsplit("/", 1)[1] for url in listed]
    assert order.index("child") == order.index("parent") + 1
    assert set(listed) <= _sitemap_locations(client)

    # A new collection appears once it shows an approved work, and leaves
    # again when that work is withdrawn.
    fresh = f"{_LLMS_SITE}/collections/fresh"
    curation.upsert_collection({"id": "fresh", "title": "Fresh"})
    assert fresh not in _llms_sections(client)["Collections"]
    _add_image(image_root, "new.jpg", collections=["fresh"])
    assert fresh in _llms_sections(client)["Collections"]
    _add_image(image_root, "new.jpg", status="hidden", collections=["fresh"])
    assert fresh not in _llms_sections(client)["Collections"]

    # Approving one work of the shelved series lists its collection too.
    shelved = f"{_LLMS_SITE}/collections/shelved"
    series = curation.load_series()["series"]
    assert [s["images"] for s in series if s["id"] == "drafts"] == [
        ["pending.jpg", "hidden.jpg"]
    ]
    _add_image(image_root, "hidden.jpg", collections=["waiting"])
    assert {shelved, f"{_LLMS_SITE}/collections/waiting"} <= set(
        _llms_sections(client)["Collections"]
    )


def _write_registries(image_root, collections, series=()):
    """Write both registries as given, without the checks `upsert_*` makes."""
    curation_dir = image_root / ".curation"
    curation_dir.mkdir(exist_ok=True)
    (curation_dir / "collections.json").write_text(
        json.dumps({"version": 1, "collections": list(collections)})
    )
    (curation_dir / "series.json").write_text(
        json.dumps({"version": 1, "series": list(series)})
    )


_GOOD_ROW = {"id": "good", "title": "Good", "order": 1}
_HALF = "\ud800"  # half of a surrogate pair, as JSON `"\ud800"` decodes


@pytest.mark.parametrize(
    ("row", "series"),
    [
        ({"id": "odd", "title": "Odd", "parent": ["good"]}, ()),
        ({"id": "odd", "title": "Odd", "parent": []}, ()),
        ({"id": "odd", "title": "Odd", "parent": {}}, ()),
        ({"id": "odd", "title": None, "order": None}, ()),
        ({"id": "odd", "title": "Odd", "order": "first"}, ()),
        ({"id": "odd", "title": "Odd", "description": 7}, ()),
        ({"id": "odd", "title": "Odd", "cover": 7}, ()),
        ({"id": "Odd One", "title": "Odd"}, ()),
        ({"id": "..", "title": "Odd"}, ()),
        ({"id": f"odd{_HALF}", "title": "Odd"}, ()),
        (
            {"id": "odd", "title": "Odd"},
            [{"id": "edits", "title": "Edits", "collection": "odd", "images": 4}],
        ),
        (
            {"id": "odd", "title": "Odd"},
            [{"id": "e", "title": "E", "collection": "odd", "images": [None]}],
        ),
    ],
    ids=[
        "parent-list",
        "parent-empty-list",
        "parent-empty-object",
        "null-title-and-order",
        "text-order",
        "number-description",
        "number-cover",
        "id-not-a-slug",
        "id-dots",
        "id-half-surrogate",
        "series-images-number",
        "series-images-null-member",
    ],
)
def test_llms_txt_leaves_out_a_collection_its_page_cannot_render(
    client: TestClient, tmp_path, monkeypatch, row, series
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    slug = row["id"]
    _add_image(image_root, "in-good.jpg", collections=["good"])
    _add_image(image_root, "in-odd.jpg", collections=[slug])
    _add_image(image_root, "in-under.jpg", collections=["under"])
    _write_registries(
        image_root,
        [_GOOD_ROW, row, {"id": "under", "title": "Under", "parent": slug}],
        series,
    )

    sections = _llms_sections(client)
    assert set(sections["Collections"]) == {f"{_LLMS_SITE}/collections/good"}
    assert client.get("/collections/good").status_code == 200
    assert len(sections["Artworks"]) == 3


def test_llms_txt_lists_rows_the_pages_accept_though_the_schema_does_not(
    client: TestClient, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "one.jpg", collections=["first", "second"])
    _write_registries(
        image_root,
        [
            {
                "id": "parent",
                "title": "Parent",
                "order": 1.0,
                "cover": None,
                "parent": None,
            },
            {"id": "first", "title": "First", "parent": "parent", "order": 2.0},
            {
                "id": "second",
                "title": "Second",
                "parent": "parent",
                "order": 1,
                "description": None,
            },
        ],
    )
    listed = [url.rsplit("/", 1)[1] for url in _llms_sections(client)["Collections"]]
    assert listed == ["parent", "second", "first"]
    for slug in listed:
        assert client.get(f"/collections/{slug}").status_code == 200


def test_llms_txt_keeps_top_level_collections_beside_a_row_with_an_empty_id(
    client: TestClient, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "one.jpg", collections=["first", "good", ""])
    _write_registries(
        image_root,
        [
            {"id": "parent", "title": "Parent"},
            {"id": "first", "title": "First", "parent": "parent"},
            {"id": "", "title": "Bad", "parent": "parent"},
            _GOOD_ROW,
        ],
    )
    listed = _llms_sections(client)["Collections"]
    assert listed == {
        f"{_LLMS_SITE}/collections/first": ("Parent / First", None),
        f"{_LLMS_SITE}/collections/good": ("Good", None),
    }
    for url in listed:
        assert client.get(url.removeprefix(_LLMS_SITE)).status_code == 200


@pytest.mark.parametrize("first_parent", ["a", "b"])
def test_llms_txt_leaves_out_an_id_that_two_rows_share(
    client: TestClient, tmp_path, monkeypatch, first_parent
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "one.jpg", collections=["c", "good"])
    second_parent = "b" if first_parent == "a" else "a"
    _write_registries(
        image_root,
        [
            {"id": "a", "title": "A"},
            {"id": "b", "title": "B"},
            {"id": "c", "title": "C", "parent": first_parent},
            {"id": "c", "title": "C", "parent": second_parent},
            _GOOD_ROW,
        ],
    )
    # Both parents show the shared id as a sub-collection, so the index
    # leaves out all three whichever row comes last.
    listed = _llms_sections(client)["Collections"]
    assert set(listed) == {f"{_LLMS_SITE}/collections/good"}
    assert client.get("/collections/good").status_code == 200


@pytest.mark.parametrize(
    ("child_rows", "series"),
    [
        (
            [{"id": "child", "title": "Child", "parent": "parent"}],
            [{"id": "e", "title": "E", "collection": "child", "images": 4}],
        ),
        (
            [
                {"id": "child", "title": "Child", "parent": "parent", "order": None},
                {"id": "child", "title": "Child", "parent": "parent", "order": 1},
            ],
            (),
        ),
    ],
    ids=["child-series-images-number", "child-id-twice-first-malformed"],
)
def test_llms_txt_leaves_out_a_parent_whose_page_fails_on_its_child(
    client: TestClient, tmp_path, monkeypatch, child_rows, series
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "one.jpg", collections=["good", "parent"])
    _write_registries(
        image_root,
        [_GOOD_ROW, {"id": "parent", "title": "Parent"}, *child_rows],
        series,
    )
    with pytest.raises(TypeError):
        client.get("/collections/parent")
    listed = _llms_sections(client)["Collections"]
    assert set(listed) == {f"{_LLMS_SITE}/collections/good"}
    assert client.get("/collections/good").status_code == 200


def test_llms_txt_leaves_out_the_parent_of_a_malformed_collection(
    client: TestClient, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "one.jpg", collections=["good", "parent", "first", "second"])
    _write_registries(
        image_root,
        [
            _GOOD_ROW,
            {"id": "parent", "title": "Parent"},
            {"id": "first", "title": "First", "parent": "parent", "order": 1},
            {"id": "second", "title": "Second", "parent": "parent", "order": None},
        ],
    )
    # The parent's page sorts its sub-collections, and fails on this pair.
    with pytest.raises(TypeError):
        client.get("/collections/parent")
    # Its well-formed sub-collection has a page of its own that works.
    listed = _llms_sections(client)["Collections"]
    assert listed == {
        f"{_LLMS_SITE}/collections/good": ("Good", None),
        f"{_LLMS_SITE}/collections/first": ("Parent / First", None),
    }
    for url in listed:
        assert client.get(url.removeprefix(_LLMS_SITE)).status_code == 200


@pytest.mark.parametrize(
    ("collections", "series"),
    [
        ([_GOOD_ROW, None], ()),
        ([_GOOD_ROW, {"id": 5, "title": "Five"}], ()),
        ([_GOOD_ROW, {"id": ["x"], "title": "List"}], ()),
        ([_GOOD_ROW], [None]),
    ],
    ids=["null-row", "number-id", "list-id", "null-series-row"],
)
def test_llms_txt_lists_no_collection_when_a_registry_row_is_not_a_record(
    client: TestClient, tmp_path, monkeypatch, collections, series
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "in-good.jpg", collections=["good"])
    _write_registries(image_root, collections, series)

    sections = _llms_sections(client)
    assert list(sections) == ["Artworks", "Optional"]
    assert set(sections["Artworks"]) == {f"{_LLMS_SITE}/artwork/in-good.jpg"}


def test_llms_txt_survives_malformed_sidecar_data(
    client: TestClient, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    gallery_app.curation.upsert_collection({"id": "good", "title": "Good"})
    _add_image(image_root, "ok.jpg", title="Fine", collections=["good", 3, None])
    _add_image(image_root, "half.jpg", title=f"Half {_HALF} pair", caption=_HALF)
    _add_image(image_root, "waiting.jpg", status="pending", collections=1)
    _add_image(image_root, "text.jpg", collections="good")
    # A file whose name the file system could not decode, as `os.listdir`
    # reports it. Such a file cannot be created on every platform.
    listed = gallery_app.sidecars.get_artwork_files
    monkeypatch.setattr(
        gallery_app.sidecars,
        "get_artwork_files",
        lambda **kwargs: [
            *listed(**kwargs),
            {"name": "raw\udcff.jpg", "title": "Raw", "collections": ["good"]},
        ],
    )

    sections = _llms_sections(client)
    assert sections["Collections"] == {f"{_LLMS_SITE}/collections/good": ("Good", None)}
    assert sections["Artworks"] == {
        f"{_LLMS_SITE}/artwork/ok.jpg": ("Fine", None),
        f"{_LLMS_SITE}/artwork/half.jpg": ("Half ? pair", "?"),
        f"{_LLMS_SITE}/artwork/text.jpg": ("text.jpg", None),
    }


def test_llms_txt_matches_a_padded_series_member_as_the_page_does(
    client: TestClient, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "a.jpg")
    _write_registries(
        image_root,
        [{"id": "strips", "title": "Strips"}],
        [
            {
                "id": "edits",
                "title": "Edits",
                "collection": "strips",
                "images": [" a.jpg "],
            }
        ],
    )
    page = client.get("/collections/strips").text
    assert 'id="series-edits"' in page
    assert 'href="/artwork/%20a.jpg%20?from=strips"' in page
    assert client.get("/artwork/%20a.jpg%20?from=strips").status_code == 200
    assert set(_llms_sections(client)["Collections"]) == {
        f"{_LLMS_SITE}/collections/strips"
    }


def test_llms_txt_keeps_registry_order_between_equal_collections(
    client: TestClient, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    slugs = ["zinnia", "aster", "moss"]
    for slug in slugs:
        gallery_app.curation.upsert_collection(
            {"id": slug, "title": "Same", "order": 0}
        )
    _add_image(image_root, "one.jpg", collections=slugs)

    listed = [url.rsplit("/", 1)[1] for url in _llms_sections(client)["Collections"]]
    shown = re.findall(
        r'href="[^"]*/collections/([a-z]+)"', client.get("/collections").text
    )
    assert listed == slugs == list(dict.fromkeys(shown))


def test_llms_txt_links_are_rooted_at_site_url(
    client: TestClient, tmp_path, monkeypatch
):
    _curation_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(gallery_app.config, "SITE_URL", "https://gallery.example")
    text = client.get("/llms.txt").text
    urls = re.findall(r"\]\(([^)\s]+)\)", text)
    assert len(urls) == 7  # one collection, three artworks, three optional pages
    assert all(url.startswith("https://gallery.example/") for url in urls)
    assert "artazzen.com" not in text


def test_llms_txt_leaves_out_a_section_with_nothing_to_list(
    client: TestClient, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    gallery_app.curation.upsert_collection({"id": "empty", "title": "Empty"})
    assert list(_llms_sections(client)) == ["Optional"]

    _add_image(image_root, "only.jpg")
    assert list(_llms_sections(client)) == ["Artworks", "Optional"]


def test_llms_txt_keeps_catalog_text_from_becoming_markup(
    client: TestClient, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(
        image_root,
        "a b#(1)&[x].jpg",
        title="[ink](https://example.com/notes) *study* \\ no_1",
        caption="First line\n## Not a heading\n> <b>R&amp;D</b> & `code` ~~gone~~",
        collections=["odd"],
    )
    _add_image(image_root, "untitled.jpg", title="")
    gallery_app.curation.upsert_collection(
        {"id": "odd", "title": "Odd ]( title", "description": "Two\n\n- lines"}
    )

    sections = _llms_sections(client)
    page = f"{_LLMS_SITE}/artwork/a%20b%23%281%29%26%5Bx%5D.jpg"
    assert sections["Artworks"][page] == (
        r"\[ink\](https://example.com/notes) \*study\* \\ no\_1",
        r"First line ## Not a heading \> \<b\>R\&amp;D\</b\> & \`code\` \~\~gone\~\~",
    )
    assert client.get(page.removeprefix(_LLMS_SITE)).status_code == 200
    # Without a title the file name stands in, so the link is never empty.
    assert sections["Artworks"][f"{_LLMS_SITE}/artwork/untitled.jpg"] == (
        "untitled.jpg",
        None,
    )
    assert sections["Collections"] == {
        f"{_LLMS_SITE}/collections/odd": (r"Odd \]( title", "Two - lines")
    }
    # The only Markdown links are the entries themselves. A bare URL in a
    # caption stays as written, and some readers turn it into a link.
    text = client.get("/llms.txt").text
    assert text.count("](") - text.count("\\](") == sum(map(len, sections.values()))


def test_llms_txt_carries_the_page_cache_headers_and_content_signal(
    client: TestClient, tmp_path, monkeypatch
):
    _curation_fixture(tmp_path, monkeypatch)
    signal = "search=yes, ai-input=yes, ai-train=no, use=reference"
    monkeypatch.setattr(gallery_app.config, "CONTENT_SIGNAL", signal)
    monkeypatch.setattr(gallery_app.config, "CLOUDFLARE_API_TOKEN", "")
    response = client.get("/llms.txt")
    assert response.headers["cache-control"] == "public, max-age=0, s-maxage=300"
    assert response.headers["cache-tag"] == media.PAGES_TAG
    assert response.headers["content-signal"] == signal

    monkeypatch.setattr(gallery_app.config, "CONTENT_SIGNAL", "")
    assert "content-signal" not in client.get("/llms.txt").headers


def test_canonical_tag_on_public_pages(client: TestClient):
    response = client.get("/")
    assert response.status_code == 200
    assert 'rel="canonical"' in response.text


def test_public_seo_metadata_uses_canonical_path_without_query(client: TestClient):
    response = client.get("/?preview=1")

    assert response.status_code == 200
    assert '<link rel="canonical" href="https://artazzen.com/">' in response.text
    assert '<meta property="og:url" content="https://artazzen.com/">' in response.text
    assert '<meta property="og:type" content="website">' in response.text
    assert '<meta name="twitter:card" content="summary">' in response.text
    assert "preview=1" not in response.text


def test_artwork_seo_json_ld_is_valid_and_script_safe(
    client: TestClient, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    title = "Safe </script><script>alert(1)</script>"
    _add_real_image(
        image_root,
        "seo.jpg",
        title=title,
        description="An SEO test image.",
        artist="Test Artist",
    )

    media.ensure_derivatives(image_root / "seo.jpg")
    response = client.get("/artwork/seo.jpg")
    assert response.status_code == 200
    assert '<meta property="og:type" content="article">' in response.text
    social = media.derivative_url("seo.jpg", 1200)
    expected_image = f"https://artazzen.com{social}"
    assert re.search(r"/images/v[0-9a-f]{10}/\.derived/seo\.jpg\.1200\.jpg$", social)
    assert client.get(social).headers["content-type"] == "image/jpeg"
    assert f'<meta name="twitter:image" content="{expected_image}">' in response.text
    assert f'<meta property="og:image" content="{expected_image}">' in response.text
    assert "</script><script>alert(1)</script>" not in response.text

    script_bodies = re.findall(
        r'<script type="application/ld[+]json">(.*?)</script>',
        response.text,
        flags=re.DOTALL,
    )
    blocks = [json.loads(body) for body in script_bodies]
    artwork = next(block for block in blocks if block.get("@type") == "VisualArtwork")
    assert artwork["name"] == title
    assert artwork["image"] == expected_image
    assert artwork["creator"]["name"] == "Test Artist"


def test_collection_seo_includes_breadcrumb_json_ld(
    client: TestClient, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "member.jpg", collections=["featured"])
    gallery_app.curation.upsert_collection(
        {
            "id": "featured",
            "title": "Featured Work",
            "description": "A curated selection.",
        }
    )

    response = client.get("/collections/featured")
    assert response.status_code == 200
    assert '<meta name="description" content="A curated selection.">' in response.text
    assert (
        '<link rel="canonical" href="https://artazzen.com/collections/featured">'
        in response.text
    )

    script_bodies = re.findall(
        r'<script type="application/ld[+]json">(.*?)</script>',
        response.text,
        flags=re.DOTALL,
    )
    blocks = [json.loads(body) for body in script_bodies]
    breadcrumbs = next(
        block for block in blocks if block.get("@type") == "BreadcrumbList"
    )
    assert [item["name"] for item in breadcrumbs["itemListElement"]] == [
        "Gallery",
        "Collections",
        "Featured Work",
    ]


# ---------------------------------------------------------------------------
# Security headers
# ---------------------------------------------------------------------------


def test_security_headers_on_root(client: TestClient):
    """Ensure security headers are present on public responses."""
    response = client.get("/")
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert response.headers.get("x-frame-options") == "DENY"
    assert response.headers.get("referrer-policy") == "strict-origin-when-cross-origin"


@pytest.mark.parametrize(
    "path", ["/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"]
)
def test_api_schema_and_docs_are_not_served(client: TestClient, path: str):
    """The schema lists every admin route, so FastAPI's defaults stay off."""
    assert client.get(path).status_code == 404


# ---------------------------------------------------------------------------
# Admin authentication
# ---------------------------------------------------------------------------


def test_admin_requires_auth(client: TestClient):
    """Admin routes must reject unauthenticated requests."""
    response = client.get("/admin")
    # 401 when a password is configured; 503 when no password is set
    assert response.status_code in (401, 503)


def test_admin_wrong_password(monkeypatch):
    """Admin routes must reject incorrect credentials."""
    monkeypatch.setenv("ADMIN_PASSWORD", "correctpass")
    with TestClient(app) as c:
        response = c.get("/admin", headers=_basic_auth_header(password="wrongpass"))
    assert response.status_code == 401


def test_admin_correct_credentials(authed_client):
    """Admin routes must accept correct credentials."""
    response = authed_client.get("/admin")
    assert response.status_code == 200


def test_admin_api_new_files_requires_auth(client: TestClient):
    """API endpoint also requires auth."""
    response = client.get("/admin/api/new-files")
    assert response.status_code in (401, 503)


# ---------------------------------------------------------------------------
# SVG not accepted
# ---------------------------------------------------------------------------


def test_svg_not_in_allowed_extensions():
    """.svg must not be in ALLOWED_IMAGE_EXTENSIONS."""
    assert ".svg" not in ALLOWED_IMAGE_EXTENSIONS


def test_upload_rejects_svg(authed_client):
    """Upload endpoint must skip SVG files."""
    svg_content = (
        b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    )
    response = authed_client.post(
        "/admin/upload",
        files=[("files", ("evil.svg", io.BytesIO(svg_content), "image/svg+xml"))],
    )
    assert response.status_code == 200
    data = response.json()
    assert "evil.svg" in data.get("skipped", [])
    assert "evil.svg" not in data.get("saved", [])


# ---------------------------------------------------------------------------
# Filesystem containment
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "filename",
    ["../secret.jpg", "nested/secret.jpg", r"nested\secret.jpg", "..secret.jpg"],
)
def test_sanitize_filename_rejects_path_syntax(filename):
    assert gallery_app._sanitize_filename(filename) == ""


def test_resolve_image_path_rejects_escape_and_symlink(monkeypatch, tmp_path):
    image_root = tmp_path / "images"
    image_root.mkdir()
    outside = tmp_path / "outside.jpg"
    outside.touch()
    (image_root / "escape.jpg").symlink_to(outside)
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)

    assert gallery_app._resolve_image_path("safe.jpg") == image_root / "safe.jpg"
    for candidate in ("../outside.jpg", str(outside), "escape.jpg"):
        with pytest.raises(HTTPException) as exc_info:
            gallery_app._resolve_image_path(candidate)
        assert exc_info.value.status_code == 404


def test_select_import_files_uses_root_allowlist(monkeypatch, tmp_path):
    import_root = tmp_path / "imports"
    import_root.mkdir()
    nested = import_root / "batch"
    nested.mkdir()
    safe_file = nested / "safe.jpg"
    safe_file.touch()
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_file = outside / "secret.jpg"
    outside_file.touch()
    (import_root / "escape.jpg").symlink_to(outside_file)
    monkeypatch.setattr(gallery_app.config, "IMPORT_ROOT", import_root)

    assert gallery_app._select_import_files("batch") == [safe_file]
    assert gallery_app._select_import_files("batch/safe.jpg") == [safe_file]
    assert gallery_app._select_import_files(".") == [safe_file]
    for candidate in ("../outside", str(outside), "escape.jpg"):
        with pytest.raises(HTTPException) as exc_info:
            gallery_app._select_import_files(candidate)
        assert exc_info.value.status_code == 400


def test_atomic_json_write_rejects_unapproved_destination(monkeypatch, tmp_path):
    image_root = tmp_path / "images"
    image_root.mkdir()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)

    sidecar = image_root / "safe.json"
    gallery_app._atomic_write_json(sidecar, {"title": "Safe"})
    assert json.loads(sidecar.read_text(encoding="utf-8")) == {"title": "Safe"}

    with pytest.raises(ValueError, match="outside an approved storage root"):
        gallery_app._atomic_write_json(tmp_path / "outside.json", {"secret": True})


def test_regenerate_metadata_does_not_expose_exception_details(monkeypatch, tmp_path):
    image_root = tmp_path / "images"
    image_root.mkdir()
    (image_root / "safe.jpg").touch()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)

    secret_detail = "/srv/private/secret-key.txt"

    def fail_metadata(*_args, **_kwargs):
        raise RuntimeError(secret_detail)

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_populate_missing_metadata", fail_metadata
    )
    monkeypatch.setattr(
        gallery_app.watcher,
        "get_pending_files",
        AsyncMock(return_value=[{"name": "fresh-state.jpg"}]),
    )
    body = json.dumps({"images": ["safe.jpg"]}).encode("utf-8")

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/admin/ai/regenerate",
            "headers": [(b"content-type", b"application/json")],
            "app": app,
        },
        receive,
    )
    response = asyncio.run(
        gallery_app.regenerate_ai_metadata(
            request,
            _=None,
        )
    )
    payload = json.loads(response.body)

    assert payload["errors"] == [
        {"name": "safe.jpg", "error": "Metadata regeneration failed"}
    ]
    assert payload["pending"] == [{"name": "fresh-state.jpg"}]
    assert secret_detail not in response.body.decode("utf-8")


def test_upload_without_size_attribute_uses_streaming_limit(monkeypatch, tmp_path):
    image_root = tmp_path / "images"
    image_root.mkdir()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))

    class UploadWithoutSize:
        filename = "no-size.png"

        def __init__(self):
            self.file = io.BytesIO(b"small image payload")

        async def read(self, size):
            return self.file.read(size)

    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/admin/upload",
            "headers": [],
            "app": app,
        }
    )
    response = asyncio.run(
        gallery_app.upload_images(
            request,
            files=[UploadWithoutSize()],
            _=None,
        )
    )
    payload = json.loads(response.body)

    assert payload["saved"] == ["no-size.png"]
    assert (image_root / "no-size.png").exists()


def test_import_returns_refreshed_pending_state(monkeypatch, tmp_path):
    image_root = tmp_path / "images"
    image_root.mkdir()
    import_root = tmp_path / "imports"
    batch = import_root / "batch"
    batch.mkdir(parents=True)
    (batch / "imported.jpg").touch()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.config, "IMPORT_ROOT", import_root)
    monkeypatch.setattr(
        gallery_app.watcher,
        "changed",
        AsyncMock(return_value=[{"name": "fresh-state.jpg"}]),
    )
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/admin/import-path",
            "headers": [],
            "app": app,
        }
    )

    response = asyncio.run(
        gallery_app.import_from_path(
            request,
            path="batch",
            _=None,
        )
    )
    payload = json.loads(response.body)

    assert payload["copied"] == ["imported.jpg"]
    assert payload["pending"] == [{"name": "fresh-state.jpg"}]
    assert (image_root / "imported.jpg").exists()


def test_openai_http_error_details_are_not_exposed(monkeypatch, tmp_path):
    image_path = tmp_path / "safe.jpg"
    image_path.touch()
    secret_detail = "/srv/private/openai-response.txt"

    class FailingClient:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def post(self, *_args, **_kwargs):
            request = gallery_app.httpx.Request(
                "POST", "https://api.openai.com/v1/responses"
            )
            raise gallery_app.httpx.ConnectError(secret_detail, request=request)

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_prepare_image_for_openai",
        lambda _path: "data:image/jpeg;base64,eA==",
    )
    monkeypatch.setattr(gallery_app.httpx, "Client", FailingClient)

    result = gallery_app._request_openai_metadata(
        image_path, {}, ["title", "description"]
    )
    details = result["details"]

    assert details["error"] == "OpenAI metadata request failed."
    assert details["error_body"] == ""
    assert secret_detail not in json.dumps(result)


def test_openai_parse_error_details_are_not_exposed(monkeypatch, tmp_path):
    image_path = tmp_path / "safe.jpg"
    image_path.touch()
    secret_detail = "/srv/private/invalid-response.txt"

    class InvalidJsonResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "id": "response-id",
                "model": "test-model",
                "output": [
                    {
                        "content": [
                            {"type": "output_text", "text": f"not-json {secret_detail}"}
                        ]
                    }
                ],
            }

    class InvalidJsonClient:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def post(self, *_args, **_kwargs):
            return InvalidJsonResponse()

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_prepare_image_for_openai",
        lambda _path: "data:image/jpeg;base64,eA==",
    )
    monkeypatch.setattr(gallery_app.httpx, "Client", InvalidJsonClient)

    result = gallery_app._request_openai_metadata(
        image_path, {}, ["title", "description"]
    )

    assert result["details"]["error"] == "OpenAI metadata response could not be parsed."
    assert secret_detail not in result["details"]["error"]


# ---------------------------------------------------------------------------
# OpenAI response parser hardening
# ---------------------------------------------------------------------------


def _patch_openai_transport(monkeypatch, payload):
    """Patch key/image/httpx so _request_openai_metadata sees `payload`."""

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return payload

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def post(self, *_args, **_kwargs):
            return FakeResponse()

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_prepare_image_for_openai",
        lambda _path: "data:image/jpeg;base64,eA==",
    )
    monkeypatch.setattr(gallery_app.httpx, "Client", FakeClient)


def _output_text_payload(text: str) -> dict:
    return {
        "id": "resp_test",
        "status": "completed",
        "usage": {},
        "output": [{"content": [{"type": "output_text", "text": text}]}],
    }


def test_request_incomplete_response_returns_error(monkeypatch, tmp_path):
    """Truncated (incomplete) responses must not be parsed or stored."""
    payload = {
        "id": "resp_test",
        "status": "incomplete",
        "incomplete_details": {"reason": "max_output_tokens"},
        "usage": {},
        "output": [],
    }
    _patch_openai_transport(monkeypatch, payload)
    result = gallery_app._request_openai_metadata(tmp_path / "x.jpg", {}, ["title"])
    assert result["details"]["status"] == "error_incomplete"
    assert "max_output_tokens" in result["details"]["error"]
    assert result["title"] == ""


def test_request_failed_response_stays_retryable(monkeypatch, tmp_path):
    """A provider-side failed response keeps the normal retry budget."""
    payload = {
        "id": "resp_test",
        "status": "failed",
        "error": {"code": "server_error"},
        "usage": {},
        "output": [],
    }
    _patch_openai_transport(monkeypatch, payload)
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    image_path = tmp_path / "x.jpg"
    image_path.touch()

    result = gallery_app._request_openai_metadata(image_path, {}, ["title"])
    assert result["details"]["status"] == "error_response"

    result["details"]["attempted_at"] = (
        time.time() - gallery_app.config.AI_RETRY_DELAY_SECONDS - 1
    )
    assert gallery_app.ai_metadata._auto_retry_due(
        image_path, {"title": "", "ai_details": result["details"]}
    )


def test_request_fenced_json_parses(monkeypatch, tmp_path):
    """A markdown-fenced JSON reply is unwrapped and parsed."""
    text = '```json\n{"title": "Neon Fern"}\n```'
    _patch_openai_transport(monkeypatch, _output_text_payload(text))
    result = gallery_app._request_openai_metadata(tmp_path / "x.jpg", {}, ["title"])
    assert result["details"]["status"] == "success"
    assert result["title"] == "Neon Fern"


def test_request_double_encoded_json_parses(monkeypatch, tmp_path):
    """A JSON object double-encoded as a JSON string is decoded twice."""
    text = json.dumps(json.dumps({"title": "Neon Fern"}))
    _patch_openai_transport(monkeypatch, _output_text_payload(text))
    result = gallery_app._request_openai_metadata(tmp_path / "x.jpg", {}, ["title"])
    assert result["details"]["status"] == "success"
    assert result["title"] == "Neon Fern"


def test_request_non_dict_parse_errors(monkeypatch, tmp_path):
    """A parseable but non-object reply is a parse error, not a crash."""
    _patch_openai_transport(monkeypatch, _output_text_payload("[1, 2, 3]"))
    result = gallery_app._request_openai_metadata(tmp_path / "x.jpg", {}, ["title"])
    assert result["details"]["status"] == "error_parse"
    assert result["title"] == ""


def test_request_json_inside_title_unwrapped(monkeypatch, tmp_path):
    """A whole JSON object nested inside the title value is unwrapped."""
    nested = json.dumps({"title": "Clean Title", "description": "noise"})
    text = json.dumps({"title": nested})
    _patch_openai_transport(monkeypatch, _output_text_payload(text))
    result = gallery_app._request_openai_metadata(tmp_path / "x.jpg", {}, ["title"])
    assert result["details"]["status"] == "success"
    assert result["title"] == "Clean Title"


def test_request_double_nested_json_title_unwrapped(monkeypatch, tmp_path):
    """Double-nested JSON inside the title value is fully unwrapped."""
    inner = json.dumps({"title": "Clean Title"})
    outer = json.dumps({"title": inner})
    _patch_openai_transport(monkeypatch, _output_text_payload(outer))
    result = gallery_app._request_openai_metadata(tmp_path / "x.jpg", {}, ["title"])
    assert result["details"]["status"] == "success"
    assert result["title"] == "Clean Title"


def test_request_nested_json_wrong_key_unwrapped(monkeypatch, tmp_path):
    """Nested JSON with a different key name still extracts the string value."""
    inner = json.dumps({"name": "Sunset Over Fields"})
    outer = json.dumps({"title": inner})
    _patch_openai_transport(monkeypatch, _output_text_payload(outer))
    result = gallery_app._request_openai_metadata(tmp_path / "x.jpg", {}, ["title"])
    assert result["details"]["status"] == "success"
    assert result["title"] == "Sunset Over Fields"


def test_request_empty_content_no_crash(monkeypatch, tmp_path):
    """Empty output must produce a parse error, not an AttributeError."""
    payload = {"id": "resp_test", "status": "completed", "usage": {}, "output": []}
    _patch_openai_transport(monkeypatch, payload)
    result = gallery_app._request_openai_metadata(tmp_path / "x.jpg", {}, ["title"])
    assert result["details"]["status"] == "error_parse"
    assert result["title"] == ""


def test_ai_config_keeps_output_tokens_in_range(monkeypatch):
    """max_output_tokens is held between 4,000 and 14,000 for every model."""
    for stored, expected in [
        (624, 4000),
        (4000, 4000),
        (9400, 9400),
        (14000, 14000),
        (50000, 14000),
        ("not a number", 4000),
        (None, 4000),
        (float("inf"), 4000),
    ]:
        # Not only reasoning models: the range has no per-model exception.
        for model in ("gpt-6-luna", "gpt-4o-mini", "some-unlisted-model"):
            monkeypatch.setattr(
                gallery_app.config,
                "runtime_ai_config",
                {"model": model, "max_output_tokens": stored},
            )
            assert gallery_app._get_ai_config()["max_output_tokens"] == expected


def test_saved_and_env_token_limits_are_clamped_on_load(monkeypatch, tmp_path):
    config = gallery_app.config
    path = tmp_path / "ai.json"
    monkeypatch.setattr(config, "CONFIG_PATH", path)
    monkeypatch.setenv("OPENAI_IMAGE_METADATA_MAX_TOKENS", "600")
    assert config._default_ai_config_from_env()["max_output_tokens"] == 4000

    path.write_text(json.dumps({"max_output_tokens": 624}))
    assert config._load_ai_config()["max_output_tokens"] == 4000
    path.write_text(json.dumps({"max_output_tokens": 50000}))
    assert config._load_ai_config()["max_output_tokens"] == 14000
    # A saved value that is not a number falls back to the env default.
    monkeypatch.setenv("OPENAI_IMAGE_METADATA_MAX_TOKENS", "9000")
    path.write_text(json.dumps({"max_output_tokens": "junk"}))
    assert config._load_ai_config()["max_output_tokens"] == 9000


def test_admin_config_infinite_token_limit_keeps_saved_value(monkeypatch, tmp_path):
    monkeypatch.setattr(gallery_app.config, "CONFIG_PATH", tmp_path / "ai.json")
    monkeypatch.setattr(
        gallery_app.config, "runtime_ai_config", {"max_output_tokens": 9400}
    )
    monkeypatch.setenv("ADMIN_PASSWORD", "secret")
    client = TestClient(gallery_app.app)
    # json.loads reads 1e999 as infinity, which int() cannot convert.
    response = client.post(
        "/admin/config",
        content='{"ai": {"max_output_tokens": 1e999}}',
        headers={"Content-Type": "application/json"},
        auth=("admin", "secret"),
    )
    assert response.status_code == 200
    assert response.json()["ai"]["max_output_tokens"] == 9400


def test_unusable_model_catalog_yields_empty_catalog(tmp_path):
    """A broken catalog file must not stop the app from starting."""
    config = gallery_app.config
    assert config._load_model_catalog(tmp_path / "missing.json")["models"] == []
    for text in (
        "{not json",
        "[]",
        '{"models": [{"id": "x"}]}',
        '{"models": [{"id": "x", "reasoning_efforts": null}]}',
        '{"models": [{"id": "x", "reasoning_efforts": "low"}]}',
        '{"models": [{"id": "x", "reasoning_efforts": [["low"]]}]}',
        '{"models": [{"id": ["x"], "reasoning_efforts": ["low"]}]}',
    ):
        path = tmp_path / "models.json"
        path.write_text(text)
        assert config._load_model_catalog(path)["models"] == []

    # The loader checks the whole schema, not only the fields the server reads:
    # the form would print a missing price or description as it stands.
    shipped = json.loads(config.MODEL_CATALOG_PATH.read_text(encoding="utf-8"))
    path.write_text(json.dumps(shipped))
    assert config._load_model_catalog(path) == shipped
    for field in ("description", "input_price_per_mtok", "name"):
        broken = json.loads(json.dumps(shipped))
        del broken["models"][0][field]
        path.write_text(json.dumps(broken))
        assert config._load_model_catalog(path)["models"] == []
    broken = json.loads(json.dumps(shipped))
    del broken["as_of"]
    path.write_text(json.dumps(broken))
    assert config._load_model_catalog(path)["models"] == []
    # The server and the form fall back to the default effort, so a model
    # that does not accept it would turn every fallback into an HTTP 400.
    broken = json.loads(json.dumps(shipped))
    broken["models"][0]["reasoning_efforts"].remove(config.DEFAULT_REASONING_EFFORT)
    path.write_text(json.dumps(broken))
    assert config._load_model_catalog(path)["models"] == []
    broken = json.loads(json.dumps(shipped))
    broken["models"].append(json.loads(json.dumps(broken["models"][0])))
    path.write_text(json.dumps(broken))
    assert config._load_model_catalog(path)["models"] == []


def test_admin_config_clamps_output_tokens(monkeypatch, tmp_path):
    monkeypatch.setattr(gallery_app.config, "CONFIG_PATH", tmp_path / "ai.json")
    monkeypatch.setattr(gallery_app.config, "runtime_ai_config", {})
    monkeypatch.setenv("ADMIN_PASSWORD", "secret")
    client = TestClient(gallery_app.app)
    auth = ("admin", "secret")

    def save(value):
        response = client.post(
            "/admin/config", json={"ai": {"max_output_tokens": value}}, auth=auth
        )
        return response.json()["ai"]["max_output_tokens"]

    assert save(600) == 4000
    assert save(9400) == 9400
    assert save(99999) == 14000
    # A value that is not a number leaves the saved limit alone.
    assert save(9400) == 9400
    assert save("lots") == 9400
    assert json.loads((tmp_path / "ai.json").read_text())["max_output_tokens"] == 9400


def test_model_catalog_matches_schema_and_app():
    config = gallery_app.config
    catalog = json.loads(config.MODEL_CATALOG_PATH.read_text())
    schema = json.loads(
        (config.MODEL_CATALOG_PATH.parent / "models.schema.json").read_text()
    )
    jsonschema.validate(catalog, schema)
    # The file the app loaded is the shipped one, not the empty fallback.
    assert config.MODEL_CATALOG == catalog
    effort_enum = schema["properties"]["models"]["items"]["properties"][
        "reasoning_efforts"
    ]["items"]["enum"]
    assert tuple(effort_enum) == config.REASONING_EFFORTS
    # The schema names the fallback effort itself; keep it equal to the app's.
    fallback = schema["properties"]["models"]["items"]["properties"][
        "reasoning_efforts"
    ]["contains"]["const"]
    assert fallback == config.DEFAULT_REASONING_EFFORT

    ids = [entry["id"] for entry in catalog["models"]]
    assert len(ids) == len(set(ids))
    assert config.OPENAI_DEFAULT_MODEL in ids
    for entry in catalog["models"]:
        assert set(entry["reasoning_efforts"]) <= set(config.REASONING_EFFORTS)
        # The fallback effort must be one every listed model accepts.
        assert config.DEFAULT_REASONING_EFFORT in entry["reasoning_efforts"]


def test_admin_settings_list_models_with_prices(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "secret")
    client = TestClient(gallery_app.app)
    page = client.get("/admin", auth=("admin", "secret")).text

    config = gallery_app.config
    catalog = config.MODEL_CATALOG
    selected = []
    for entry in catalog["models"]:
        # Each model's own option carries that model's efforts and prices.
        match = re.search(rf'<option value="{re.escape(entry["id"])}"[^>]*>', page)
        assert match, entry["id"]
        option = match.group(0)
        assert f'data-efforts="{" ".join(entry["reasoning_efforts"])}"' in option
        assert f'data-input-price="{entry["input_price_per_mtok"]}"' in option
        assert f'data-output-price="{entry["output_price_per_mtok"]}"' in option
        if re.search(r"\sselected>", option):
            selected.append(entry["id"])
        # The label is the display name, with the id the API takes beside it.
        assert f'{option}{entry["name"]} ({entry["id"]})</option>' in page
    assert selected == [config.OPENAI_DEFAULT_MODEL]
    assert f'data-as-of="{catalog["as_of"]}"' in page
    assert f'data-input-tokens="{catalog["estimated_input_tokens_per_image"]}"' in page
    assert f'data-retries="{config.AI_MAX_RETRIES}"' in page
    effort_block = page.split('id="ai-effort"', 1)[1].split("</select>", 1)[0]
    for effort in config.REASONING_EFFORTS:
        assert f'<option value="{effort}"' in effort_block
    assert 'id="ai-tokens" min="4000" max="14000"' in page
    # Both hint lines change as the admin edits, so they are live regions.
    assert 'id="ai-model-info" class="form-hint" aria-live="polite"' in page
    assert 'id="ai-cost-info" class="form-hint" aria-live="polite"' in page


def test_gpt6_models_get_token_floor_and_no_temperature(monkeypatch, tmp_path):
    """GPT-6 models are reasoning models: token minimum, no temperature sent."""
    monkeypatch.setattr(
        gallery_app.config,
        "runtime_ai_config",
        {"model": "gpt-6.1-sol", "max_output_tokens": 624},
    )
    assert gallery_app._get_ai_config()["max_output_tokens"] == 4000

    _patch_openai_transport(monkeypatch, _output_text_payload('{"title": "T"}'))
    fake_client = gallery_app.ai_metadata.httpx.Client
    sent = {}

    class RecordingClient(fake_client):
        def post(self, url, **kwargs):
            sent.update(kwargs.get("json") or {})
            return super().post(url, **kwargs)

    monkeypatch.setattr(gallery_app.ai_metadata.httpx, "Client", RecordingClient)
    result = gallery_app._request_openai_metadata(tmp_path / "x.jpg", {}, ["title"])
    assert result["details"]["status"] == "success"
    assert sent["model"] == "gpt-6.1-sol"
    assert "temperature" not in sent
    assert sent["reasoning"] == {"effort": "low"}


def test_reasoning_effort_falls_back_when_model_rejects_it(monkeypatch):
    for model, effort, expected in [
        ("gpt-6-luna", "none", "none"),
        ("gpt-6-luna", "minimal", "low"),
        ("gpt-6-astra", "minimal", "low"),
        ("gpt-6-astra", "none", "low"),
        ("gpt-6.1-sol", "minimal", "low"),
        ("gpt-6.1-sol", "high", "high"),
        ("gpt-6.1-terra", "none", "none"),
        ("gpt-6.1-terra", "minimal", "low"),
        ("gpt-6.2-astra", "none", "low"),
        ("gpt-6.2-astra", "minimal", "low"),
        ("gpt-6.2-astra", "high", "high"),
        ("gpt-6.2-sol", "none", "low"),
        ("gpt-6.2-sol", "minimal", "low"),
        ("gpt-6.2-sol", "medium", "medium"),
        ("gpt-6.2-sol", "xhigh", "xhigh"),
        ("gpt-6-luna", "xhigh", "xhigh"),
        ("gpt-6-luna", "max", "max"),
        ("gpt-6.2-astra", "max", "max"),
        ("some-unlisted-model", "none", "none"),
        ("gpt-6-luna", "bogus", "low"),
    ]:
        monkeypatch.setattr(
            gallery_app.config,
            "runtime_ai_config",
            {"model": model, "reasoning_effort": effort},
        )
        assert gallery_app._get_ai_config()["reasoning_effort"] == expected


def test_admin_config_saves_reasoning_effort(monkeypatch, tmp_path):
    monkeypatch.setattr(gallery_app.config, "CONFIG_PATH", tmp_path / "ai.json")
    monkeypatch.setattr(gallery_app.config, "runtime_ai_config", {})
    client = TestClient(gallery_app.app)
    auth = ("admin", "secret")
    monkeypatch.setenv("ADMIN_PASSWORD", "secret")

    saved = client.post(
        "/admin/config",
        json={"ai": {"model": "gpt-6-luna", "reasoning_effort": "none"}},
        auth=auth,
    ).json()["ai"]
    assert saved["reasoning_effort"] == "none"
    assert "temperature" in saved  # still returned for the iOS client

    # Switching to a model that rejects the stored effort resets it.
    saved = client.post(
        "/admin/config", json={"ai": {"model": "gpt-6-astra"}}, auth=auth
    ).json()["ai"]
    assert saved["reasoning_effort"] == "low"
    assert json.loads((tmp_path / "ai.json").read_text())["reasoning_effort"] == "low"


def test_default_model_is_gpt6_luna():
    assert gallery_app.config.OPENAI_DEFAULT_MODEL == "gpt-6-luna"
    shipped = json.loads((gallery_app.config.BASE_DIR / "ai_config.json").read_text())
    assert shipped["model"] == "gpt-6-luna"


def test_stuffed_title_rejected(monkeypatch, tmp_path):
    """A title value containing embedded JSON keys is rejected, not injected."""
    stuffed = (
        "Backlit Scarlet Tulips Rising Over the Sea','tags':['tulips',"
        "'seascape','low-angle','backlit','silhouette','vibrant color',"
        "'coastal','horizon','botanical','landscape','contrast',"
        "'sculptural']}Editor's note: there is a formatting error"
    )
    text = json.dumps({"title": stuffed})
    _patch_openai_transport(monkeypatch, _output_text_payload(text))
    result = gallery_app._request_openai_metadata(tmp_path / "x.jpg", {}, ["title"])
    assert result["details"]["status"] == "error_field_validation"
    assert result["title"] == ""


def test_clean_title_not_rejected(monkeypatch, tmp_path):
    """A normal title value passes validation."""
    text = json.dumps({"title": "Rising Tulips by the Sea"})
    _patch_openai_transport(monkeypatch, _output_text_payload(text))
    result = gallery_app._request_openai_metadata(tmp_path / "x.jpg", {}, ["title"])
    assert result["details"]["status"] == "success"
    assert result["title"] == "Rising Tulips by the Sea"


def test_overlong_title_rejected(monkeypatch, tmp_path):
    """A title exceeding the length cap is rejected even without embedded keys."""
    text = json.dumps({"title": "A" * 400})
    _patch_openai_transport(monkeypatch, _output_text_payload(text))
    result = gallery_app._request_openai_metadata(tmp_path / "x.jpg", {}, ["title"])
    assert result["details"]["status"] == "error_field_validation"
    assert result["title"] == ""


def test_prompt_excludes_tags_instruction_for_title_only():
    """When only generating a title, the prompt must not mention tags format."""
    from pathlib import Path

    prompt = gallery_app.ai_metadata._build_openai_prompt(
        Path("test.jpg"),
        {"description": "A flower", "tags": ["tulips"]},
        ["title"],
    )
    assert "array of lowercase" not in prompt
    assert '"title"' in prompt


def test_prompt_includes_tags_instruction_when_tags_requested():
    """When tags are in needed_fields, the tags instruction is present."""
    from pathlib import Path

    prompt = gallery_app.ai_metadata._build_openai_prompt(
        Path("test.jpg"),
        {},
        ["title", "tags"],
    )
    assert "array of lowercase" in prompt


# ---------------------------------------------------------------------------
# Seeding an environment's images (scripts/seed_images.py, seed-env-images.sh)
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parent.parent
# What push and link read, on a trusted machine. Never set on an environment.
SEED_ENV = {
    "SEED_S3_ENDPOINT": "https://s3.example",
    "SEED_S3_BUCKET": "seed-bucket",
    "SEED_S3_ACCESS_KEY_ID": "key",
    "SEED_S3_SECRET_ACCESS_KEY": "secret",
}
# What an environment reads: a link that can only read the archive.
SEED_LINK = "https://seed-bucket.s3.example/seed/images.tar?X-Amz-Signature=sig"
ARCHIVE_ENV = {"SEED_ARCHIVE_URL": SEED_LINK}


def _seed_module():
    import sys
    from importlib import util

    spec = util.spec_from_file_location(
        "seed_images", REPO_ROOT / "scripts" / "seed_images.py"
    )
    module = util.module_from_spec(spec)
    # The dataclass decorator looks its module up by name while it runs.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _seed_archive(path, files, members=()):
    """Write a tar file holding ``files`` (name -> bytes) and raw ``members``."""
    import io
    import tarfile

    with tarfile.open(path, "w") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        for info in members:
            archive.addfile(info)
    return path


def _pull_archive(seed, tmp_path, files, dest, members=()):
    import tarfile

    path = _seed_archive(tmp_path / "seed.tar", files, members)
    with tarfile.open(path) as archive:
        return seed.pull(archive, dest)


class _FakeBucket:
    """Stands in for the boto3 S3 client: just the calls push and link make."""

    def __init__(self):
        self.uploads = {}
        self.presigned = []
        self.heads = []

    def upload_file(self, filename, bucket, key):
        self.uploads[key] = Path(filename).read_bytes()

    def head_object(self, Bucket, Key):
        self.heads.append(Key)

    def generate_presigned_url(self, operation, Params, ExpiresIn):
        self.presigned.append((operation, Params["Bucket"], Params["Key"], ExpiresIn))
        return SEED_LINK


def test_seed_artwork_suffixes_match_the_app():
    # The seeder cannot import the app, so its copy of the list is checked here.
    assert _seed_module().ARTWORK_SUFFIXES == set(ALLOWED_IMAGE_EXTENSIONS)


def test_seed_lockfiles_match_the_app():
    # A lock file the seeder does not know about would be replaced under a
    # running app, which then holds its lock on a file nobody else can find.
    from app import curation, sidecars

    app_lockfiles = {
        lock._lockfile_getter().relative_to(config.IMAGES_DIR).as_posix()
        for lock in (sidecars.sidecar_mutation_lock, curation._registry_lock)
    }
    assert {path.as_posix() for path in _seed_module().LOCKFILES} == app_lockfiles


def test_seed_runtime_needs_no_bucket_credentials_or_client():
    # An environment gets a read-only link. Nothing it runs may need the
    # bucket's keys, and the S3 client is not an application dependency.
    requirements = (REPO_ROOT / "requirements.txt").read_text().lower()
    assert "boto3" not in requirements
    assert "botocore" not in requirements
    example = (REPO_ROOT / ".env.example").read_text()
    assert "SEED_ARCHIVE_URL" in example
    assert "SEED_S3_" not in example


def test_seed_source_reads_the_seed_variables():
    seed = _seed_module()
    assert seed.seed_source({}) is None
    source = seed.seed_source(SEED_ENV)
    assert (source.bucket, source.region, source.key) == (
        "seed-bucket",
        "auto",
        "seed/images.tar",
    )
    custom = seed.seed_source({**SEED_ENV, "SEED_S3_KEY": "/sets/orbs.tar"})
    assert custom.key == "sets/orbs.tar"
    partial = {**SEED_ENV, "SEED_S3_SECRET_ACCESS_KEY": ""}
    with pytest.raises(ValueError, match="SEED_S3_SECRET_ACCESS_KEY"):
        seed.seed_source(partial)


def test_seed_pull_copies_new_files_and_keeps_existing_ones(tmp_path, monkeypatch):
    import tarfile

    seed = _seed_module()
    dest = tmp_path / "images"
    dest.mkdir()
    (dest / "edited.jpg").write_bytes(b"artwork in the preview")
    (dest / "edited.json").write_text("edited in the preview")
    link = tarfile.TarInfo("passwd.json")
    link.type = tarfile.SYMTYPE
    link.linkname = "/etc/passwd"
    folder = tarfile.TarInfo("folder")
    folder.type = tarfile.DIRTYPE
    unpacked = []
    real_extract = seed._extract

    def extract(archive, member, into):
        unpacked.append(member.name)
        real_extract(archive, member, into)

    monkeypatch.setattr(seed, "_extract", extract)

    copied, skipped = _pull_archive(
        seed,
        tmp_path,
        {
            "a.jpg": b"image-a",
            "a.json": b"sidecar-a",
            "edited.json": b"from the seed",
            ".curation/collections.json": b"registry",
            "lost+found/junk": b"junk",
            "../escape.txt": b"escape",
            "/absolute.txt": b"escape",
            ".": b"",
        },
        dest,
        members=(link, folder),
    )

    assert (copied, skipped) == (3, 1)
    assert (dest / "a.jpg").read_bytes() == b"image-a"
    assert (dest / ".curation" / "collections.json").read_bytes() == b"registry"
    assert (dest / "edited.json").read_text() == "edited in the preview"
    assert not (dest / "lost+found").exists()
    assert not (tmp_path / "escape.txt").exists()
    assert not (dest / "absolute.txt").exists()
    assert not (dest / "passwd.json").exists()
    assert not (dest / "folder").exists()
    # Sidecars land before the images they describe, and no partial is left.
    assert unpacked.index("a.json") < unpacked.index("a.jpg")
    assert not [p for p in dest.rglob(".seed-*")]
    assert (dest / "a.jpg").stat().st_mode & 0o777 == 0o644


def test_seed_pull_rejects_a_destination_symlink_escape(tmp_path):
    seed = _seed_module()
    dest = tmp_path / "images"
    outside = tmp_path / "outside"
    dest.mkdir()
    outside.mkdir()
    (dest / "link").symlink_to(outside, target_is_directory=True)

    files = {"link/escaped.txt": b"escape"}
    assert _pull_archive(seed, tmp_path, files, dest) == (0, 0)
    assert not (outside / "escaped.txt").exists()


def test_seed_pull_skips_artwork_that_has_no_sidecar(tmp_path):
    seed = _seed_module()
    dest = tmp_path / "images"
    dest.mkdir()
    (dest / "described.json").write_text("sidecar already on the volume")

    copied, skipped = _pull_archive(
        seed,
        tmp_path,
        {
            "orphan.jpg": b"no sidecar anywhere",
            "described.png": b"its sidecar is on the volume",
            "paired.JPEG": b"image",
            "paired.json": b"sidecar",
            # Derivatives and trashed files never have sidecars.
            ".derived/paired.480.webp": b"derivative",
            ".trash/old.jpg": b"trashed",
        },
        dest,
    )

    assert (copied, skipped) == (5, 0)
    assert not (dest / "orphan.jpg").exists()
    assert (dest / "described.png").exists()
    assert (dest / "paired.JPEG").exists()
    assert (dest / ".derived" / "paired.480.webp").exists()
    assert (dest / ".trash" / "old.jpg").exists()


def test_seed_pull_replaces_app_made_registries_on_a_volume_without_artwork(
    tmp_path,
):
    seed = _seed_module()
    dest = tmp_path / "images"
    # What the app leaves behind when it first starts on an empty volume.
    (dest / ".curation").mkdir(parents=True)
    (dest / ".curation" / "collections.json").write_text('{"collections": []}')
    (dest / "a.json").write_text("sidecar-a")
    (dest / "lost+found").mkdir()
    assert not seed.holds_artwork(dest)
    assert not seed.holds_artwork(tmp_path / "missing")
    files = {
        ".curation/collections.json": b"seeded registry",
        "a.json": b"sidecar-a",
        "a.jpg": b"image-a",
    }

    assert _pull_archive(seed, tmp_path, files, dest) == (2, 1)
    assert (dest / ".curation" / "collections.json").read_text() == "seeded registry"
    assert (dest / "a.json").read_text() == "sidecar-a"
    assert seed.holds_artwork(dest)

    # From now on the volume's own files win, registries included.
    (dest / ".curation" / "collections.json").write_text("curated in the preview")
    assert _pull_archive(seed, tmp_path, files, dest) == (0, 3)
    assert (
        dest / ".curation" / "collections.json"
    ).read_text() == "curated in the preview"


def test_seed_pull_on_a_running_app_keeps_what_appears_during_the_copy(
    tmp_path, monkeypatch
):
    seed = _seed_module()
    dest = tmp_path / "images"
    (dest / ".curation").mkdir(parents=True)
    (dest / ".curation" / "collections.json").write_text('{"collections": []}')
    (dest / ".curation" / ".lock").write_text("held by the app")
    (dest / ".curation" / ".sidecars.lock").write_text("held by the app")
    real_extract = seed._extract

    def extract(archive, member, into):
        real_extract(archive, member, into)
        if member.name.endswith("collections.json"):
            # A curation edit lands after the unpacking starts. It must win.
            (dest / ".curation" / "collections.json").write_text(
                '{"collections": [{"id": "live-edit"}]}'
            )
        if member.name == "a.json":
            # The admin uploads files while the seed is still copying.
            (dest / "b.jpg").write_bytes(b"uploaded")
        if member.name == "c.jpg":
            (dest / "c.jpg").write_bytes(b"uploaded while unpacking")

    monkeypatch.setattr(seed, "_extract", extract)

    files = {
        ".curation/collections.json": b"seeded registry",
        ".curation/.lock": b"",
        ".curation/.sidecars.lock": b"",
        "a.json": b"sidecar-a",
        "b.json": b"sidecar-b",
        "b.jpg": b"seed-b",
        "c.json": b"sidecar-c",
        "c.jpg": b"seed-c",
    }
    assert _pull_archive(seed, tmp_path, files, dest) == (3, 3)
    assert json.loads((dest / ".curation" / "collections.json").read_text()) == {
        "collections": [{"id": "live-edit"}]
    }
    for lockfile in (".lock", ".sidecars.lock"):
        assert (dest / ".curation" / lockfile).read_text() == "held by the app"
    assert (dest / "b.jpg").read_bytes() == b"uploaded"
    assert (dest / "c.jpg").read_bytes() == b"uploaded while unpacking"
    assert not list(dest.rglob(".seed-*"))


def test_seed_pull_is_skipped_when_unconfigured_or_in_production(tmp_path):
    seed = _seed_module()

    def no_fetch(url, into):
        raise AssertionError("nothing must be downloaded")

    assert "SEED_ARCHIVE_URL is not set" in seed.run_pull({}, fetch=no_fetch)
    # The bucket's own keys are not a seed source for an environment.
    assert "is not set" in seed.run_pull(SEED_ENV, fetch=no_fetch)
    for production in (
        {"RAILWAY_ENVIRONMENT_NAME": "production"},
        {"RAILWAY_ENVIRONMENT_NAME": "Prod"},
        {"RAILWAY_ENVIRONMENT_ID": seed.PRODUCTION_ENVIRONMENT_ID},
    ):
        message = seed.run_pull(
            {**ARCHIVE_ENV, **production}, dest=tmp_path, fetch=no_fetch
        )
        assert "production" in message
    assert seed.production_reason({"RAILWAY_ENVIRONMENT_NAME": "Proj-pr-247"}) is None
    assert list(tmp_path.iterdir()) == []


def test_seed_pull_reports_what_it_copied(tmp_path, caplog):
    import shutil

    seed = _seed_module()
    stored = _seed_archive(tmp_path / "stored.tar", {"a.json": b"{}", "a.jpg": b"a"})
    fetched = []

    def fetch(url, into):
        fetched.append(url)
        shutil.copy(stored, into)

    dest = tmp_path / "images"
    message = seed.run_pull(ARCHIVE_ENV, dest=dest, fetch=fetch)
    assert "2 files copied, 0 already there" in message
    assert fetched == [SEED_LINK]
    assert SEED_LINK not in message
    assert "0 files copied, 2 already there" in seed.run_pull(
        ARCHIVE_ENV, dest=dest, fetch=fetch
    )

    _seed_archive(stored, {})
    assert "found nothing" in seed.run_pull(ARCHIVE_ENV, dest=dest, fetch=fetch)

    # Bucket keys found on a Railway environment are called out, not used.
    preview = {**ARCHIVE_ENV, **SEED_ENV, "RAILWAY_ENVIRONMENT_NAME": "Proj-pr-9"}
    with caplog.at_level("WARNING", logger="seed_images"):
        seed.run_pull(preview, dest=dest, fetch=fetch)
    assert "remove them here" in caplog.text

    # Any bucket setting is a policy violation in a Railway environment, not
    # only the secret key.
    for name in (*seed.REQUIRED_VARS, "SEED_S3_REGION", "SEED_S3_KEY"):
        caplog.clear()
        preview = {
            **ARCHIVE_ENV,
            "RAILWAY_ENVIRONMENT_NAME": "Proj-pr-9",
            name: "unexpected",
        }
        with caplog.at_level("WARNING", logger="seed_images"):
            seed.run_pull(preview, dest=dest, fetch=fetch)
        assert "remove them here" in caplog.text, name


def test_seed_fetch_accepts_only_https_links(tmp_path):
    seed = _seed_module()

    def no_opener(url, timeout):
        raise AssertionError("nothing must be requested")

    for bad in ("http://s3.example/seed.tar", "file:///etc/passwd", "https://", "x"):
        with pytest.raises(ValueError, match="must be an https link"):
            seed.fetch_archive(bad, tmp_path / "seed.tar", opener=no_opener)
    assert not (tmp_path / "seed.tar").exists()


def test_seed_fetch_downloads_and_never_repeats_the_link_in_errors(tmp_path):
    import io
    from urllib.error import HTTPError, URLError

    seed = _seed_module()
    into = tmp_path / "seed.tar"

    seed.fetch_archive(
        SEED_LINK, into, opener=lambda url, timeout: io.BytesIO(b"archive bytes")
    )
    assert into.read_bytes() == b"archive bytes"

    def expired(url, timeout):
        raise HTTPError(url, 403, "Forbidden", {}, None)

    def unreachable(url, timeout):
        raise URLError(f"cannot reach {url}")

    def slow(url, timeout):
        return io.BytesIO(b"never finishes in time")

    cases = (
        (expired, {}, "HTTP 403"),
        (unreachable, {}, "download failed"),
        (slow, {"deadline_seconds": -1}, "did not finish"),
    )
    for opener, options, expected in cases:
        with pytest.raises(RuntimeError, match=expected) as raised:
            seed.fetch_archive(SEED_LINK, into, opener=opener, **options)
        message = str(raised.value)
        assert "X-Amz-Signature" not in message
        assert SEED_LINK not in message
        assert raised.value.__cause__ is None
    # An expired link says how to renew it.
    with pytest.raises(RuntimeError, match="seed_images.py link"):
        seed.fetch_archive(SEED_LINK, into, opener=expired)


def test_seed_fetch_caps_each_socket_read_to_the_total_deadline(tmp_path, monkeypatch):
    seed = _seed_module()
    now = iter((10.0, 10.0, 11.0, 12.0, 13.0, 14.5, 15.1))
    monkeypatch.setattr(seed.time, "monotonic", lambda: next(now))

    class Socket:
        def __init__(self):
            self.timeouts = []

        def settimeout(self, value):
            self.timeouts.append(value)

    class Raw:
        def __init__(self, sock):
            self._sock = sock

    class FP:
        def __init__(self, sock):
            self.raw = Raw(sock)

    class Response:
        def __init__(self):
            self.socket = Socket()
            self.fp = FP(self.socket)
            self.reads = iter((b"a", b"b", b"c"))

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read1(self, _size):
            return next(self.reads)

        def read(self, _size):
            raise AssertionError("the bounded path must use read1")

    response = Response()
    with pytest.raises(RuntimeError, match="did not finish"):
        seed.fetch_archive(
            SEED_LINK,
            tmp_path / "seed.tar",
            opener=lambda _url, timeout: response,
            deadline_seconds=5,
        )

    assert response.socket.timeouts == [5.0, 3.0, 0.5]


def test_seed_archive_holds_the_folder_without_locks_links_or_owner(tmp_path):
    import tarfile

    seed = _seed_module()
    source = tmp_path / "set"
    (source / ".curation").mkdir(parents=True)
    (source / "lost+found").mkdir()
    (source / "a.jpg").write_bytes(b"image-a")
    (source / "a.json").write_bytes(b"sidecar-a")
    (source / ".curation" / "series.json").write_bytes(b"series")
    (source / ".curation" / ".lock").write_bytes(b"")
    (source / ".curation" / ".sidecars.lock").write_bytes(b"")
    (source / "lost+found" / "junk").write_bytes(b"junk")
    outside = tmp_path / "secret.txt"
    outside.write_bytes(b"not seed data")
    (source / "external.txt").symlink_to(outside)

    packed = tmp_path / "seed.tar"
    assert seed.build_archive(source, packed) == 3
    with tarfile.open(packed) as archive:
        members = archive.getmembers()
    assert {member.name for member in members} == {
        "a.jpg",
        "a.json",
        ".curation/series.json",
    }
    # Nothing about the machine or the person who packed it.
    assert {(m.uid, m.gid, m.uname, m.gname) for m in members} == {(0, 0, "", "")}

    # What push uploads is that archive, and pull restores the folder from it.
    bucket = _FakeBucket()
    assert seed.push(bucket, "seed-bucket", "seed/images.tar", source) == 3
    assert list(bucket.uploads) == ["seed/images.tar"]
    stored = tmp_path / "stored.tar"
    stored.write_bytes(bucket.uploads["seed/images.tar"])
    dest = tmp_path / "images"
    with tarfile.open(stored) as archive:
        assert seed.pull(archive, dest) == (3, 0)
    assert (dest / "a.jpg").read_bytes() == b"image-a"
    assert (dest / ".curation" / "series.json").read_bytes() == b"series"


def test_seed_push_and_link_print_a_read_only_link(tmp_path, monkeypatch, capsys):
    seed = _seed_module()
    source = tmp_path / "set"
    source.mkdir()
    (source / "a.jpg").write_bytes(b"image-a")
    (source / "a.json").write_bytes(b"sidecar-a")
    bucket = _FakeBucket()
    monkeypatch.setattr(seed, "make_client", lambda source: bucket)
    for name in ("SEED_S3_REGION", "SEED_S3_KEY"):
        monkeypatch.delenv(name, raising=False)

    # A dry run needs no credentials and contacts nothing.
    for name in SEED_ENV:
        monkeypatch.delenv(name, raising=False)
    assert seed.main(["push", str(source), "--dry-run"]) == 0
    assert "would pack a.jpg" in capsys.readouterr().out
    assert seed.main(["push", str(source)]) == 1
    assert "No SEED_S3_* variables" in capsys.readouterr().err
    assert bucket.uploads == {}

    for name, value in SEED_ENV.items():
        monkeypatch.setenv(name, value)
    # A link that cannot be made must not leave a new archive behind.
    assert seed.main(["push", str(source), "--days", "91"]) == 1
    assert "between 1 and 90" in capsys.readouterr().err
    assert bucket.uploads == {}

    assert seed.main(["push", str(source), "--days", "30"]) == 0
    printed = capsys.readouterr()
    # The link alone on stdout, so it can be piped; the rest on stderr.
    assert printed.out == SEED_LINK + "\n"
    assert "SEED_ARCHIVE_URL" in printed.err
    assert list(bucket.uploads) == ["seed/images.tar"]
    assert bucket.presigned[-1] == (
        "get_object",
        "seed-bucket",
        "seed/images.tar",
        30 * 24 * 60 * 60,
    )

    assert seed.main(["link"]) == 0
    assert capsys.readouterr().out == SEED_LINK + "\n"
    assert bucket.heads == ["seed/images.tar"]
    assert bucket.presigned[-1][3] == 90 * 24 * 60 * 60
    assert list(bucket.uploads) == ["seed/images.tar"]


def test_seed_start_runs_the_procfile_command_even_when_seeding_fails(monkeypatch):
    seed = _seed_module()
    procfile = (REPO_ROOT / "Procfile").read_text()
    web_command = seed.procfile_web_command()
    assert web_command.startswith("uvicorn main:app")
    assert f"web: {web_command}" in procfile

    launched = []
    monkeypatch.setattr(seed.os, "execvp", lambda file, args: launched.append(args))
    preview = {"RAILWAY_ENVIRONMENT_NAME": "ArtazzenDotCom-pr-252"}
    # A link that is not https makes the pull raise; the app must still start.
    seed.start({**preview, "SEED_ARCHIVE_URL": "http://s3.example/seed.tar"})
    seed.start(preview)
    seed.start({})
    assert launched == [["sh", "-c", f"exec {web_command}"]] * 3


def test_seed_start_pulls_only_in_pull_request_environments(monkeypatch):
    seed = _seed_module()
    monkeypatch.setattr(seed.os, "execvp", lambda file, args: None)
    pulled = []
    monkeypatch.setattr(
        seed,
        "run_pull",
        lambda environ: pulled.append(environ["RAILWAY_ENVIRONMENT_NAME"]) or "ok",
    )
    for name in (
        "staging-dev",
        "production",
        "pr-preview-base-env",
        "my-pr-12-copy",
        "",
    ):
        seed.start({**ARCHIVE_ENV, "RAILWAY_ENVIRONMENT_NAME": name})
    assert pulled == []
    seed.start({**ARCHIVE_ENV, "RAILWAY_ENVIRONMENT_NAME": "ArtazzenDotCom-pr-252"})
    assert pulled == ["ArtazzenDotCom-pr-252"]


def _run_seed_images(*args, env, **streams):
    """Run scripts/seed_images.py as its own process, as an environment does.

    Under pytest the root logger already has handlers, so main() called here
    would configure none of its own.
    """
    import subprocess
    import sys

    # Nothing the seeder reads may come from the shell that runs the tests,
    # nor may its buffering: with PYTHONUNBUFFERED nothing waits in a buffer,
    # and a start that fails to flush one would pass.
    inherited = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("SEED_", "RAILWAY_", "PYTHON"))
    }
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "seed_images.py"), *args],
        check=True,
        env={**inherited, **env},
        text=True,
        timeout=30,
        **{"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, **streams},
    )


def _preview_start_env(tmp_path, uvicorn_script):
    """A PR environment with a bad seed link and a fake `uvicorn` on its PATH.

    Its start logs one WARNING (the failed pull) and one INFO (the command).
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "uvicorn"
    fake.write_text(f"#!/bin/sh\n{uvicorn_script}\n")
    fake.chmod(0o755)
    return {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "PORT": "8080",
        "IMAGES_DIR": str(tmp_path / "images"),
        "RAILWAY_ENVIRONMENT_NAME": "ArtazzenDotCom-pr-318",
        # Not https: the pull fails before it requests anything.
        "SEED_ARCHIVE_URL": "http://s3.example/seed.tar",
    }


def test_seed_start_logs_info_to_stdout_and_warnings_to_stderr(tmp_path):
    # Railway marks every stderr line as an error, so a start's routine lines
    # belong on stdout.
    result = _run_seed_images("start", env=_preview_start_env(tmp_path, "echo the app"))
    web_command = _seed_module().procfile_web_command()
    assert result.stdout == f"INFO:seed_images:Starting: {web_command}\nthe app\n"
    assert (
        "WARNING:seed_images:Seed failed, starting without it: "
        "SEED_ARCHIVE_URL must be an https link\n"
    ) in result.stderr
    assert "INFO:" not in result.stderr


@pytest.mark.parametrize("closed", ["stdout", "stderr"])
def test_seed_start_launches_the_app_when_a_log_stream_is_closed(tmp_path, closed):
    # A log pipe whose reader has gone loses its records. It must not stop
    # the web command: that would leave the environment without an app.
    launched = tmp_path / "launched"
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        _run_seed_images(
            "start",
            env=_preview_start_env(tmp_path, f': > "{launched}"'),
            **{closed: write_end},
        )
    finally:
        os.close(write_end)
    assert launched.exists()


def test_seed_link_keeps_log_records_off_stdout(tmp_path):
    # `link | pbcopy` copies stdout, which must be the link alone: for push
    # and link even an INFO record, here a library's, goes to stderr.
    stubs = tmp_path / "stubs"
    (stubs / "botocore").mkdir(parents=True)
    (stubs / "botocore" / "__init__.py").write_text("")
    (stubs / "botocore" / "config.py").write_text(
        "class Config:\n    def __init__(self, **settings):\n        pass\n"
    )
    (stubs / "boto3.py").write_text(
        "import logging\n"
        "class _Client:\n"
        "    def head_object(self, **params):\n"
        "        logging.getLogger('botocore').info('Found credentials')\n"
        "    def generate_presigned_url(self, *args, **params):\n"
        f"        return {SEED_LINK!r}\n"
        "def client(*args, **settings):\n"
        "    return _Client()\n"
    )
    result = _run_seed_images("link", env={**SEED_ENV, "PYTHONPATH": str(stubs)})
    assert result.stdout == SEED_LINK + "\n"
    assert "INFO:botocore:Found credentials\n" in result.stderr


def test_railway_iac_replaces_legacy_config():
    # Config as Code is gone; Railway would still auto-detect a root file.
    assert not (REPO_ROOT / "railway.json").exists()
    assert not (REPO_ROOT / "railway.toml").exists()
    assert (REPO_ROOT / ".railway" / "railway.ts").is_file()


def test_railway_iac_keeps_bucket_and_openai_keys_off_the_preview_base():
    source = (REPO_ROOT / ".railway" / "railway.ts").read_text()
    shared = source[
        source.index("const env: Record<string, VariableValue> = {") : source.index(
            "if (isPreviewBase) {"
        )
    ]
    preview_base = source[
        source.index("if (isPreviewBase) {") : source.index("} else {")
    ]
    elsewhere = source[source.index("} else {") : source.index("if (isProduction) {")]
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "OPENAI_API_KEY"):
        assert f"    {name}: preserve()" not in shared
        assert f"env.{name} = " not in preview_base
        assert f"env.{name} = preserve();" in elsewhere


def _railway_iac_start_command() -> str:
    source = (REPO_ROOT / ".railway" / "railway.ts").read_text()
    match = re.search(r"const SEEDING_START_COMMAND =\n(.*?);\n", source, re.DOTALL)
    assert match, "SEEDING_START_COMMAND not found in .railway/railway.ts"
    # Concatenated single- or double-quoted JS string literals (Prettier may
    # pick either quote style).
    literal = r"'((?:[^'\\]|\\.)*)'" + "|" + r'"((?:[^"\\]|\\.)*)"'
    parts = re.findall(literal, match.group(1))
    return "".join(
        re.sub(r"\\(.)", r"\1", single or double) for single, double in parts
    )


def test_railway_iac_start_command_falls_back_to_the_procfile(tmp_path):
    import subprocess

    command = _railway_iac_start_command()
    seed = _seed_module()
    web = seed.procfile_web_command().replace("$PORT", '"$PORT"')
    assert command == (
        "sh -c 'if [ -f scripts/seed_images.py ]; then exec python "
        f"scripts/seed_images.py start; else exec {web}; fi'"
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("python", "uvicorn"):
        fake = bin_dir / name
        fake.write_text(f'#!/bin/sh\necho {name} "$@"\n')
        fake.chmod(0o755)
    branch = tmp_path / "branch"
    (branch / "scripts").mkdir(parents=True)
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "PORT": "8080"}

    def run() -> str:
        result = subprocess.run(
            ["sh", "-c", command],
            capture_output=True,
            check=True,
            cwd=branch,
            env=env,
            text=True,
            timeout=30,
        )
        return result.stdout.strip()

    # A branch cut before the seeder existed starts from the Procfile line.
    assert run().startswith("uvicorn main:app --host 0.0.0.0 --port 8080 ")
    (branch / "scripts" / "seed_images.py").write_text("")
    assert run() == "python scripts/seed_images.py start"


def _run_seed_script(tmp_path, *args, env=None):
    """Run seed-env-images.sh with a fake `railway` that records its arguments."""
    import subprocess

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    calls = tmp_path / "railway-calls.txt"
    fake = bin_dir / "railway"
    fake.write_text(f'#!/bin/sh\ncat >/dev/null\necho "$@" >> "{calls}"\necho 26\n')
    fake.chmod(0o755)
    result = subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "seed-env-images.sh"), *args],
        capture_output=True,
        check=False,
        text=True,
        cwd=tmp_path,
        env={"PATH": f"{bin_dir}:{os.environ['PATH']}", **(env or {})},
        timeout=30,
    )
    recorded = calls.read_text().splitlines() if calls.exists() else []
    return result, recorded


def test_seed_script_help_and_usage_errors(tmp_path):
    for flag in ("-h", "--help"):
        result, calls = _run_seed_script(tmp_path, flag)
        assert result.returncode == 0
        assert result.stdout.startswith("Usage:")
        assert "--from-archive" in result.stdout
        assert "scripts/manage-seed.sh" in result.stdout
        assert "seed_images.py push" not in result.stdout
        assert calls == []
    for bad in (
        [],
        ["--nope", "pr-1"],
        ["pr-1", "a", "b"],
        ["--project"],
        ["--from-archive", "pr-1", "a"],
    ):
        result, calls = _run_seed_script(tmp_path, *bad)
        assert result.returncode == 2
        assert calls == []


def test_seed_script_rejects_values_railway_would_replace_with_a_default(tmp_path):
    # An empty project, service or environment makes railway choose one itself.
    for bad in (
        [""],
        ["--from-archive", ""],
        [" production"],
        ["pr-9 "],
        ["--", "-x"],
        ["--project=", "pr-9"],
        ["--service", "", "pr-9"],
        ["--project", "--from-archive", "pr-9"],
        ["--from-archive", "--remote-dir", "--project", "pr-9"],
    ):
        result, calls = _run_seed_script(tmp_path, *bad)
        assert result.returncode == 2, bad
        assert calls == [], bad


def test_seed_script_checks_project_and_service_from_the_environment(tmp_path):
    # RAILWAY_PROJECT and RAILWAY_SERVICE reach railway like the options do.
    for env in (
        {"RAILWAY_PROJECT": "--other-project"},
        {"RAILWAY_SERVICE": "-x"},
        {"RAILWAY_SERVICE": " padded"},
    ):
        result, calls = _run_seed_script(tmp_path, "pr-9", env=env)
        assert result.returncode == 2, env
        assert calls == [], env
    # An empty variable means "not set": the default is used.
    result, calls = _run_seed_script(
        tmp_path, "--from-archive", "pr-9", env={"RAILWAY_PROJECT": ""}
    )
    assert result.returncode == 0, result.stderr
    assert "--project=182bb54e-88dc-4026-97ed-cffc1d3c1f33" in calls[0]


def test_seed_script_refuses_production(tmp_path):
    for name in ("production", "Prod", "54b8b12f-df88-47f7-aef4-3cd356770e1a"):
        for mode in ([], ["--from-archive"]):
            result, calls = _run_seed_script(tmp_path, *mode, name)
            assert result.returncode == 1
            assert "Refusing" in result.stderr
            assert calls == []


def test_seed_script_options_win_over_environment_variables(tmp_path):
    source = tmp_path / "set"
    source.mkdir()
    (source / "a.jpg").write_bytes(b"a")
    result, calls = _run_seed_script(
        tmp_path,
        "--project=flag-project",
        "--remote-dir",
        "/data/flag",
        "pr-9",
        str(source),
        env={"RAILWAY_PROJECT": "env-project", "RAILWAY_SERVICE": "env-service"},
    )
    assert result.returncode == 0, result.stderr
    assert "Sending 1 files" in result.stdout
    assert len(calls) == 2
    for call in calls:
        assert "--project=flag-project" in call
        assert "--service=env-service" in call
        assert "--environment=pr-9" in call
        assert "/data/flag" in call


def test_seed_script_from_archive_runs_the_pull_in_the_environment(tmp_path):
    result, calls = _run_seed_script(tmp_path, "--from-archive", "pr-9")
    assert result.returncode == 0, result.stderr
    assert len(calls) == 1
    assert "--environment=pr-9" in calls[0]
    assert calls[0].endswith("python scripts/seed_images.py pull --dest '/data/images'")


# ---------------------------------------------------------------------------
# Collections and series (schema v3 curation)
# ---------------------------------------------------------------------------


def _make_curation_root(tmp_path, monkeypatch):
    image_root = tmp_path / "images"
    image_root.mkdir()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    return image_root


def _add_image(image_root, name, **fields):
    (image_root / name).touch()
    sidecar = {
        "title": fields.pop("title", name),
        "description": "",
        "ai_generated": False,
        "ai_details": {},
        "ai_fields": [],
        "status": fields.pop("status", "approved"),
        "detected_at": 0,
        "caption": "",
        "tags": [],
        "artist": "",
        "copyright": "",
        "collection": fields.pop("collection", ""),
        **fields,
    }
    (image_root / name).with_suffix(".json").write_text(json.dumps(sidecar))
    return sidecar


def test_migrate_legacy_collections_idempotent(tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "a.jpg", collection="Botanical Studies")
    _add_image(image_root, "b.jpg", collection="Botanical Studies")
    _add_image(image_root, "c.jpg", collection="")

    assert gallery_app.curation.migrate_legacy_collections() == 2
    reg = gallery_app.curation.load_collections()
    assert [c["id"] for c in reg["collections"]] == ["botanical-studies"]
    assert reg["collections"][0]["title"] == "Botanical Studies"
    saved = json.loads((image_root / "a.json").read_text())
    assert saved["collections"] == ["botanical-studies"]
    assert saved["collection"] == "Botanical Studies"  # deprecated field kept

    # Second run migrates nothing and changes nothing.
    assert gallery_app.curation.migrate_legacy_collections() == 0
    assert gallery_app.curation.load_collections() == reg


def test_migrate_slug_collision_first_seen_title_wins(tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "a.jpg", collection="Neon Flora")
    _add_image(image_root, "b.jpg", collection="neon   flora")

    gallery_app.curation.migrate_legacy_collections()
    reg = gallery_app.curation.load_collections()
    assert [c["id"] for c in reg["collections"]] == ["neon-flora"]
    assert reg["collections"][0]["title"] == "Neon Flora"
    assert json.loads((image_root / "b.json").read_text())["collections"] == [
        "neon-flora"
    ]


def test_series_mirror_drift_repaired_registry_wins(tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "a.jpg")
    _add_image(image_root, "b.jpg", series=["stale-series"])
    gallery_app.curation.upsert_collection({"id": "flora", "title": "Flora"})
    gallery_app.curation.upsert_series(
        {
            "id": "orchid-edits",
            "title": "Orchid Edits",
            "collection": "flora",
            "images": ["a.jpg"],
        }
    )

    report = gallery_app.curation.validate_registries(repair=True)
    assert report["errors"] == []
    assert json.loads((image_root / "a.json").read_text())["series"] == ["orchid-edits"]
    assert json.loads((image_root / "b.json").read_text())["series"] == []


def test_validate_flags_parent_cycles(tmp_path, monkeypatch):
    _make_curation_root(tmp_path, monkeypatch)
    gallery_app.curation.save_collections(
        {
            "version": 1,
            "collections": [
                {
                    "id": "a",
                    "title": "A",
                    "parent": "b",
                    "cover": "",
                    "description": "",
                    "order": 0,
                },
                {
                    "id": "b",
                    "title": "B",
                    "parent": "a",
                    "cover": "",
                    "description": "",
                    "order": 1,
                },
            ],
        }
    )
    report = gallery_app.curation.validate_registries(repair=False)
    assert any("cycle" in e for e in report["errors"])


def test_validate_drops_dangling_collection_slugs(tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "a.jpg", collections=["ghost-collection"])
    gallery_app.curation.ensure_registries()

    report = gallery_app.curation.validate_registries(repair=True)
    assert report["errors"] == []
    assert any("dangling" in w for w in report["warnings"])
    assert json.loads((image_root / "a.json").read_text())["collections"] == []


def test_upsert_collection_rejects_cycle(tmp_path, monkeypatch):
    _make_curation_root(tmp_path, monkeypatch)
    gallery_app.curation.upsert_collection({"id": "root", "title": "Root"})
    gallery_app.curation.upsert_collection(
        {"id": "child", "title": "Child", "parent": "root"}
    )
    with pytest.raises(ValueError):
        gallery_app.curation.upsert_collection(
            {"id": "root", "title": "Root", "parent": "child"}
        )


def test_manage_sidecars_cli_honors_images_dir_env(tmp_path):
    """The CLI's sidecar loop and registry validation must target the same
    root when IMAGES_DIR is set (e.g. the Railway volume)."""
    import subprocess
    import sys

    image_root = tmp_path / "volume-images"
    image_root.mkdir()
    env = {**os.environ, "IMAGES_DIR": str(image_root)}
    result = subprocess.run(
        [sys.executable, "manage_sidecars.py", "validate"],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(gallery_app.BASE_DIR),
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Validated 0 images" in result.stdout
    # Registry validation ran against the same env-configured root.
    assert (image_root / ".curation" / "collections.json").exists()


def test_upsert_collection_null_order_falls_back(tmp_path, monkeypatch):
    """A null/non-numeric order from client JSON must not raise."""
    _make_curation_root(tmp_path, monkeypatch)
    entry = gallery_app.curation.upsert_collection(
        {"id": "flora", "title": "Flora", "order": None}
    )
    assert isinstance(entry["order"], int)
    entry = gallery_app.curation.upsert_collection(
        {"id": "flora", "title": "Flora", "order": "not-a-number"}
    )
    assert isinstance(entry["order"], int)
    # JSON booleans coerce via int(True) == 1; the schema forbids them.
    entry = gallery_app.curation.upsert_collection(
        {"id": "flora", "title": "Flora", "order": 7}
    )
    entry = gallery_app.curation.upsert_collection(
        {"id": "flora", "title": "Flora", "order": True}
    )
    assert entry["order"] == 7
    # 1e999 decodes to infinity; int(inf) raises OverflowError.
    entry = gallery_app.curation.upsert_collection(
        {"id": "flora", "title": "Flora", "order": float("inf")}
    )
    assert entry["order"] == 7


def test_ai_persist_merges_concurrent_sidecar_changes(monkeypatch, tmp_path):
    """An admin change made during the (slow) AI call must survive the
    persist — the pre-call snapshot must not be written back wholesale."""
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "a.jpg", title="", status="pending")
    sidecar = image_root / "a.json"

    def approving_request(path, meta, fields):
        # Simulate an admin approving the image while the AI call is in
        # flight: the on-disk sidecar changes under the caller's snapshot —
        # including deliberately clearing AI provenance for a hand edit.
        data = json.loads(sidecar.read_text())
        data["status"] = "approved"
        data["description"] = "Edited during AI call"
        data["ai_fields"] = []
        sidecar.write_text(json.dumps(data))
        return {"title": "AI Title", "details": {"status": "success"}}

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_request_openai_metadata", approving_request
    )

    meta = gallery_app.sidecars._load_metadata(image_root / "a.jpg")
    result = gallery_app.ai_metadata._populate_missing_metadata(
        image_root / "a.jpg", meta, only_fields=["title"], persist=True
    )

    saved = json.loads(sidecar.read_text())
    assert saved["title"] == "AI Title"  # this call's field applied
    assert saved["status"] == "approved"  # concurrent approval survives
    assert saved["description"] == "Edited during AI call"
    # Only this call's provenance is added; the concurrent edit's cleared
    # ai_fields are not resurrected from the pre-call snapshot.
    assert saved["ai_fields"] == ["title"]
    assert result["status"] == "approved"  # caller sees the merged truth


def test_preview_regenerate_does_not_trigger_refresh(monkeypatch, tmp_path):
    """A preview request must not run the pending refresh, whose scan can
    AI-populate and persist other pending sidecars."""
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "a.jpg", status="pending")
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_populate_missing_metadata",
        lambda path, meta, only_fields=None, persist=True: {
            **meta,
            "title": "AI Title",
            "ai_details": {"status": "success"},
        },
    )
    refresh_calls = []

    async def recording_refresh(request, *names):
        refresh_calls.append(names)
        return []

    monkeypatch.setattr(gallery_app.watcher, "changed", recording_refresh)

    response = asyncio.run(
        gallery_app.regenerate_ai_metadata(
            _regen_request(
                {
                    "images": ["a.jpg"],
                    "fields": ["title"],
                    "force": True,
                    "preview": True,
                }
            ),
            _=None,
        )
    )
    payload = json.loads(response.body)
    assert payload["updated"][0]["preview"] is True
    assert refresh_calls == []

    # Non-preview still refreshes.
    asyncio.run(
        gallery_app.regenerate_ai_metadata(
            _regen_request({"images": ["a.jpg"], "fields": ["title"], "force": True}),
            _=None,
        )
    )
    assert refresh_calls == [("a.jpg",)]


def test_series_requires_existing_collection(tmp_path, monkeypatch):
    _make_curation_root(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        gallery_app.curation.upsert_series(
            {"id": "loose", "title": "Loose", "collection": "nope", "images": []}
        )


# ---------------------------------------------------------------------------
# Collections and series pages + admin API
# ---------------------------------------------------------------------------


def _curation_fixture(tmp_path, monkeypatch):
    """Images a/b/c approved + hidden.jpg; collection flora with a series."""
    image_root = _make_curation_root(tmp_path, monkeypatch)
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        _add_image(image_root, name, title=name.split(".")[0].upper())
    _add_image(image_root, "hidden.jpg", title="Hidden", status="hidden")
    gallery_app.curation.upsert_collection({"id": "flora", "title": "Flora"})
    # a and c are direct members; hidden too (must not render publicly)
    for name, slugs in (("a", ["flora"]), ("c", ["flora"]), ("hidden", ["flora"])):
        path = image_root / f"{name}.json"
        data = json.loads(path.read_text())
        data["collections"] = slugs
        path.write_text(json.dumps(data))
    # Series owned by flora, ordered b then a; a is ALSO a direct member.
    gallery_app.curation.upsert_series(
        {
            "id": "orchid-edits",
            "title": "Orchid Edits",
            "collection": "flora",
            "images": ["b.jpg", "a.jpg"],
        }
    )
    return image_root


def test_collection_page_series_order_anchor_and_dedup(client, tmp_path, monkeypatch):
    _curation_fixture(tmp_path, monkeypatch)
    response = client.get("/collections/flora")
    assert response.status_code == 200
    html = response.text
    assert 'id="series-orchid-edits"' in html
    # Registry order preserved: b before a inside the strip.
    assert html.index("/artwork/b.jpg") < html.index("/artwork/a.jpg")
    # Dedup: a is in the series AND a direct member — rendered exactly once.
    assert html.count('href="/artwork/a.jpg?from=flora"') == 1
    # c is standalone and renders in the grid; hidden is excluded.
    assert "/artwork/c.jpg" in html
    assert "hidden.jpg" not in html


def _add_captioned_and_bare(image_root, **fields):
    """One artwork with a caption and a description, one with a description only."""
    _add_image(
        image_root,
        "captioned.jpg",
        title="Captioned",
        caption="Petals in low light",
        description="A long description of the captioned work.",
        **fields,
    )
    _add_image(
        image_root,
        "bare.jpg",
        title="Bare",
        description="A long description of the bare work.",
        **fields,
    )


def _assert_grid_text_is_caption(html):
    assert '<p class="artwork-caption">Petals in low light</p>' in html
    assert "A long description of the captioned work." not in html
    # No caption: the title stands alone, the description does not fill in.
    assert "A long description of the bare work." not in html
    assert html.count('class="artwork-caption"') == 1
    assert "artwork-description" not in html


def test_gallery_grid_shows_caption_not_description(client, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_captioned_and_bare(image_root)
    response = client.get("/")
    assert response.status_code == 200
    assert "/artwork/bare.jpg" in response.text
    _assert_grid_text_is_caption(response.text)


def test_collection_grid_shows_caption_not_description(client, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    gallery_app.curation.upsert_collection({"id": "flora", "title": "Flora"})
    _add_captioned_and_bare(image_root, collections=["flora"])
    response = client.get("/collections/flora")
    assert response.status_code == 200
    assert "/artwork/bare.jpg" in response.text
    _assert_grid_text_is_caption(response.text)


def test_collection_image_state_markup_and_series_css(client, tmp_path, monkeypatch):
    _curation_fixture(tmp_path, monkeypatch)
    response = client.get("/collections/flora")
    assert response.status_code == 200

    series_item = re.search(
        r'<div class="series-item">\s*<a[^>]*>\s*<img[^>]*>',
        response.text,
        flags=re.DOTALL,
    )
    assert series_item is not None
    series_markup = series_item.group(0)
    assert "onload=\"this.parentElement.classList.add('img-loaded');\"" in series_markup
    assert "this.parentElement.classList.add('img-error');" in series_markup

    css_response = client.get("/static/css/styles.css")
    assert css_response.status_code == 200
    assert ".series-item a.img-error" in css_response.text
    assert ".series-item a.img-loaded::before" in css_response.text


def test_subcollection_cover_and_placeholder_image_states(
    client, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "cover.jpg", collections=["covered"])
    gallery_app.curation.upsert_collection({"id": "parent", "title": "Parent"})
    gallery_app.curation.upsert_collection(
        {"id": "covered", "title": "Covered", "parent": "parent"}
    )
    gallery_app.curation.upsert_collection(
        {"id": "empty", "title": "Empty", "parent": "parent"}
    )

    response = client.get("/collections/parent")
    assert response.status_code == 200

    covered_link = re.search(
        r'<a[^>]+href="[^"]*/collections/covered"[^>]*>.*?</a>',
        response.text,
        flags=re.DOTALL,
    )
    assert covered_link is not None
    assert (
        "onload=\"this.parentElement.classList.add('img-loaded');\""
        in covered_link.group(0)
    )
    assert "this.parentElement.classList.add('img-error');" in covered_link.group(0)

    empty_link = re.search(
        r'<a[^>]+href="[^"]*/collections/empty"[^>]*>',
        response.text,
    )
    assert empty_link is not None
    assert 'class="img-loaded"' in empty_link.group(0)
    assert 'aria-label="View collection: Empty"' in empty_link.group(0)
    assert "collection-cover-placeholder" in response.text


def test_collection_breadcrumb_for_nested(client, tmp_path, monkeypatch):
    _make_curation_root(tmp_path, monkeypatch)
    gallery_app.curation.upsert_collection({"id": "root", "title": "Root"})
    gallery_app.curation.upsert_collection(
        {"id": "child", "title": "Child", "parent": "root"}
    )
    response = client.get("/collections/child")
    assert response.status_code == 200
    links = re.findall(r'href="([^"]+)"', _breadcrumb_nav(response.text))
    assert [urlparse(link).path for link in links] == [
        "/",
        "/collections",
        "/collections/root",
    ]
    assert _breadcrumb_nav(response.text).count('class="breadcrumb-item"') == 4
    assert 'aria-current="page"' in response.text


def _breadcrumb_nav(html: str) -> str:
    return re.search(r'<nav class="breadcrumb".*?</nav>', html, flags=re.DOTALL).group(
        0
    )


def _breadcrumb_json_ld(html: str) -> list[tuple[str, str]]:
    bodies = re.findall(
        r'<script type="application/ld[+]json">(.*?)</script>', html, flags=re.DOTALL
    )
    blocks = [json.loads(body) for body in bodies]
    crumbs = next(b for b in blocks if b.get("@type") == "BreadcrumbList")
    return [(item["name"], item["item"]) for item in crumbs["itemListElement"]]


def test_artwork_breadcrumb_follows_collection_chain(client, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    gallery_app.curation.upsert_collection({"id": "root", "title": "Root"})
    gallery_app.curation.upsert_collection(
        {"id": "child", "title": "Child", "parent": "root"}
    )
    _add_image(image_root, "leaf.jpg", title="Leaf", collections=["root", "child"])

    # The collection page links to the artwork with its own slug.
    assert (
        'href="/artwork/leaf.jpg?from=child"' in client.get("/collections/child").text
    )

    response = client.get("/artwork/leaf.jpg?from=child")
    assert response.status_code == 200
    assert '<link rel="canonical" href="https://artazzen.com/artwork/leaf.jpg">' in (
        response.text
    )
    nav = _breadcrumb_nav(response.text)
    assert re.findall(r'href="([^"]+)"', nav) == [
        "/",
        "/collections",
        "/collections/root",
        "/collections/child",
    ]
    assert '<span aria-current="page">Leaf</span>' in nav
    assert _breadcrumb_json_ld(response.text) == [
        ("Gallery", "https://artazzen.com/"),
        ("Collections", "https://artazzen.com/collections"),
        ("Root", "https://artazzen.com/collections/root"),
        ("Child", "https://artazzen.com/collections/child"),
        ("Leaf", "https://artazzen.com/artwork/leaf.jpg"),
    ]

    # Arriving from the parent shows the parent's trail, not the child's.
    nav = _breadcrumb_nav(client.get("/artwork/leaf.jpg?from=root").text)
    assert re.findall(r'href="([^"]+)"', nav) == [
        "/",
        "/collections",
        "/collections/root",
    ]


def test_artwork_breadcrumb_follows_series_collection(client, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    gallery_app.curation.upsert_collection({"id": "edits", "title": "Edits"})
    _add_image(image_root, "variant.jpg", title="Variant")
    gallery_app.curation.upsert_series(
        {"id": "run", "title": "Run", "collection": "edits", "images": ["variant.jpg"]}
    )

    assert (
        'href="/artwork/variant.jpg?from=edits"'
        in client.get("/collections/edits").text
    )
    nav = _breadcrumb_nav(client.get("/artwork/variant.jpg?from=edits").text)
    assert re.findall(r'href="([^"]+)"', nav) == [
        "/",
        "/collections",
        "/collections/edits",
    ]


@pytest.mark.parametrize("query", ["", "?from=other", "?from=nope", "?from="])
def test_artwork_breadcrumb_defaults_to_deepest_collection(
    client, tmp_path, monkeypatch, query
):
    """Without a collection page that shows the image, the deepest chain is used."""
    image_root = _make_curation_root(tmp_path, monkeypatch)
    gallery_app.curation.upsert_collection({"id": "a-top", "title": "Top"})
    gallery_app.curation.upsert_collection(
        {"id": "mid", "title": "Mid", "parent": "a-top"}
    )
    gallery_app.curation.upsert_collection(
        {"id": "deep", "title": "Deep", "parent": "mid"}
    )
    gallery_app.curation.upsert_collection({"id": "other", "title": "Other"})
    _add_image(
        image_root, "leaf.jpg", title="Leaf", collections=["a-top", "mid", "deep"]
    )
    _add_image(image_root, "next.jpg", title="Next")

    response = client.get(f"/artwork/leaf.jpg{query}")
    assert response.status_code == 200
    nav = _breadcrumb_nav(response.text)
    assert re.findall(r'href="([^"]+)"', nav) == [
        "/",
        "/collections",
        "/collections/a-top",
        "/collections/mid",
        "/collections/deep",
    ]
    assert _breadcrumb_json_ld(response.text)[-2] == (
        "Deep",
        "https://artazzen.com/collections/deep",
    )
    # Previous/Next walk the gallery and carry no collection.
    assert "/artwork/next.jpg" in response.text
    assert "from=" not in response.text


def test_artwork_breadcrumb_depth_tie_uses_registry_order(
    client, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    gallery_app.curation.upsert_collection(
        {"id": "series-first", "title": "Series First", "order": 0}
    )
    gallery_app.curation.upsert_collection(
        {"id": "direct-last", "title": "Direct Last", "order": 10}
    )
    _add_image(image_root, "shared.jpg", collections=["direct-last"])
    gallery_app.curation.upsert_series(
        {
            "id": "run",
            "title": "Run",
            "collection": "series-first",
            "images": ["shared.jpg"],
        }
    )

    nav = _breadcrumb_nav(client.get("/artwork/shared.jpg").text)
    assert "/collections/series-first" in nav
    assert "/collections/direct-last" not in nav


def test_artwork_prev_next_stay_in_visited_collection(client, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    gallery_app.curation.upsert_collection({"id": "set", "title": "Set"})
    _add_image(image_root, "a.jpg", collections=["set"])
    _add_image(image_root, "b.jpg")
    _add_image(image_root, "c.jpg", collections=["set"])

    html = client.get("/artwork/a.jpg?from=set").text
    assert "/artwork/c.jpg?from=set" in html
    assert "/artwork/b.jpg" not in html

    html = client.get("/artwork/c.jpg?from=set").text
    assert "/artwork/a.jpg?from=set" in html
    assert "/artwork/b.jpg" not in html


def test_artwork_breadcrumb_without_collection(client, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "loose.jpg", title="Loose")

    response = client.get("/artwork/loose.jpg?from=nope")
    assert response.status_code == 200
    nav = _breadcrumb_nav(response.text)
    assert re.findall(r'href="([^"]+)"', nav) == ["/"]
    assert '<span aria-current="page">Loose</span>' in nav
    assert _breadcrumb_json_ld(response.text) == [
        ("Gallery", "https://artazzen.com/"),
        ("Loose", "https://artazzen.com/artwork/loose.jpg"),
    ]


def test_collection_unknown_slug_404(client, tmp_path, monkeypatch):
    _make_curation_root(tmp_path, monkeypatch)
    assert client.get("/collections/nope").status_code == 404


def test_collections_index_lists_top_level(client, tmp_path, monkeypatch):
    _make_curation_root(tmp_path, monkeypatch)
    gallery_app.curation.upsert_collection({"id": "flora", "title": "Flora"})
    gallery_app.curation.upsert_collection(
        {"id": "hidden-child", "title": "Nested", "parent": "flora"}
    )
    response = client.get("/collections")
    assert response.status_code == 200
    assert "/collections/flora" in response.text
    assert 'aria-label="View collection: Flora"' in response.text
    assert "/collections/hidden-child" not in response.text
    assert 'aria-current="page">Gallery</a>' not in response.text
    assert 'aria-current="page">Collections</a>' in response.text


def test_series_api_create_syncs_sidecar_mirrors(authed_client, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "a.jpg")
    gallery_app.curation.upsert_collection({"id": "flora", "title": "Flora"})

    response = authed_client.post(
        "/admin/api/series",
        json={
            "action": "create",
            "series": {
                "id": "new-series",
                "title": "New",
                "collection": "flora",
                "images": ["a.jpg"],
            },
        },
    )
    assert response.status_code == 200
    assert json.loads((image_root / "a.json").read_text())["series"] == ["new-series"]


def test_collection_delete_reparents_and_cleans_sidecars(
    authed_client, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "a.jpg", collections=["mid"])
    gallery_app.curation.upsert_collection({"id": "root", "title": "Root"})
    gallery_app.curation.upsert_collection(
        {"id": "mid", "title": "Mid", "parent": "root"}
    )
    gallery_app.curation.upsert_collection(
        {"id": "leaf", "title": "Leaf", "parent": "mid"}
    )

    response = authed_client.post(
        "/admin/api/collections",
        json={"action": "delete", "collection": {"id": "mid"}},
    )
    assert response.status_code == 200
    assert gallery_app.curation.get_collection("mid") is None
    assert gallery_app.curation.get_collection("leaf")["parent"] == "root"
    assert json.loads((image_root / "a.json").read_text())["collections"] == []


def test_metadata_post_persists_valid_collections(authed_client, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "a.jpg", status="pending")
    gallery_app.curation.upsert_collection({"id": "flora", "title": "Flora"})

    response = authed_client.post(
        "/admin/metadata/a.jpg",
        data={"title": "T", "collections": "flora, bogus", "action": "save"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    saved = json.loads((image_root / "a.json").read_text())
    assert saved["collections"] == ["flora"]


def test_metadata_post_without_collections_preserves_memberships(
    authed_client, tmp_path, monkeypatch
):
    """A client that doesn't send the collections field must not wipe them."""
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "a.jpg", status="pending", collections=["flora"])
    gallery_app.curation.upsert_collection({"id": "flora", "title": "Flora"})

    response = authed_client.post(
        "/admin/metadata/a.jpg",
        data={"title": "T", "action": "save"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    saved = json.loads((image_root / "a.json").read_text())
    assert saved["collections"] == ["flora"]


# ---------------------------------------------------------------------------
# Module split compatibility
# ---------------------------------------------------------------------------


@pytest.fixture
def isolated_config(monkeypatch, tmp_path):
    """Point config persistence at a temp file so POSTing /admin/config
    never rewrites the repo's real ai_config.json during tests."""
    monkeypatch.setattr(gallery_app.config, "CONFIG_PATH", tmp_path / "ai_config.json")
    monkeypatch.setattr(gallery_app.config, "runtime_ai_config", {})


def test_admin_config_string_false_disables_ai(authed_client, isolated_config):
    """JSON string booleans like \"false\" must not enable via truthiness."""
    response = authed_client.post("/admin/config", json={"ai": {"enabled": "false"}})
    assert response.status_code == 200
    assert response.json()["ai"]["enabled"] is False


def test_admin_post_rejects_lookalike_origin(authed_client, isolated_config):
    """Origin whose host merely contains ours as a substring is rejected."""
    response = authed_client.post(
        "/admin/config",
        json={"ai": {}},
        headers={"Origin": "https://testserver.attacker.tld"},
    )
    assert response.status_code == 403


def test_admin_post_allows_same_origin(authed_client, isolated_config):
    response = authed_client.post(
        "/admin/config",
        json={"ai": {}},
        headers={"Origin": "http://testserver"},
    )
    assert response.status_code == 200


# ---------------------------------------------------------------------------
# Watcher event-loop offload (issue #69)
# ---------------------------------------------------------------------------


@asynccontextmanager
async def _running_intake():
    intake = gallery_app.watcher.Intake()
    await intake.start()
    try:
        yield intake
    finally:
        await intake.close()


async def test_intake_image_jobs_are_serialized(monkeypatch, tmp_path):
    """An intake burst never runs two image jobs in parallel."""
    image_root = _make_curation_root(tmp_path, monkeypatch)
    names = ["a.jpg", "b.jpg", "c.jpg", "d.jpg"]
    for name in names:
        _add_real_image(image_root, name, size=(16, 16))

    processed = []
    active = maximum = 0
    guard = threading.Lock()
    process = gallery_app.watcher._process_file

    def slow_work(name):
        nonlocal active, maximum
        with guard:
            active += 1
            maximum = max(maximum, active)
        try:
            time.sleep(0.01)
            processed.append(name)
            return process(name)
        finally:
            with guard:
                active -= 1

    monkeypatch.setattr(gallery_app.watcher, "_process_file", slow_work)
    async with _running_intake() as intake:
        await intake.idle()
    assert sorted(processed) == names
    assert maximum == 1


async def test_get_pending_files_does_not_block_event_loop(monkeypatch, tmp_path):
    """Read the pending snapshot without waiting for another image's job."""
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "ready.jpg", status="pending", size=(16, 16))
    entered = threading.Event()
    release = threading.Event()
    timed_out = threading.Event()
    process = gallery_app.watcher._process_file

    def slow_work(name):
        if name == "slow.jpg":
            entered.set()
            if not release.wait(timeout=3):
                timed_out.set()
        return process(name)

    monkeypatch.setattr(gallery_app.watcher, "_process_file", slow_work)
    async with _running_intake() as intake:
        await intake.idle()
        monkeypatch.setattr(app.state, "intake", intake, raising=False)
        request = Request({"type": "http", "app": app})
        _add_real_image(image_root, "slow.jpg", status="pending", size=(16, 16))
        notify = asyncio.create_task(intake.changed("slow.jpg"))
        try:
            assert await asyncio.to_thread(entered.wait, 3)
            snapshot = await gallery_app.watcher.get_pending_files(request)
            assert "ready.jpg" in [row["name"] for row in snapshot]
            assert not timed_out.is_set()
        finally:
            release.set()
            await notify


async def test_late_reconciliation_does_not_restore_approved_pending_entry(
    monkeypatch, tmp_path
):
    """A pending snapshot taken before approval must not reappear after work settles."""
    image_root = _make_curation_root(tmp_path, monkeypatch)
    original = _add_real_image(
        image_root, "edited.jpg", status="pending", size=(16, 16)
    )
    async with _running_intake() as intake:
        await intake.idle()
        monkeypatch.setattr(app.state, "intake", intake, raising=False)
        request = Request({"type": "http", "app": app})
        assert [
            r["name"] for r in await gallery_app.watcher.get_pending_files(request)
        ] == ["edited.jpg"]
        finished_processing = threading.Event()
        release = threading.Event()
        process = gallery_app.watcher._process_file

        def delayed_result(name):
            result = process(name)
            finished_processing.set()
            release.wait(timeout=3)
            return result

        monkeypatch.setattr(gallery_app.watcher, "_process_file", delayed_result)
        intake.request_reconcile()
        try:
            assert await asyncio.to_thread(finished_processing.wait, 3)
            _write_test_sidecar_atomically(
                image_root / "edited.json",
                json.dumps({**original, "status": "approved"}),
            )
            notify = asyncio.create_task(intake.changed("edited.jpg"))
            await asyncio.sleep(0)
        finally:
            release.set()
        await notify
        await intake.idle()
        assert await gallery_app.watcher.get_pending_files(request) == []


def test_main_shim_exposes_compat_surface():
    """`import main` keeps exposing the pre-split public surface."""
    for name in ("app", "IMAGES_DIR", "_sanitize_filename", "templates"):
        assert hasattr(gallery_app, name), f"main no longer exposes {name}"


def test_base_template_on_public_pages(client: TestClient):
    """Public pages render through base.html: site nav, footer, theme-init."""
    _approve_test_image()
    for path in ("/", "/artwork/test_image.jpg"):
        response = client.get(path)
        assert response.status_code == 200
        assert 'class="site-nav"' in response.text, path
        assert "<footer>" in response.text, path
        assert "az-theme" in response.text, path


def test_base_template_on_admin_pages(authed_client):
    """Admin pages render through base_admin.html: admin nav + theme-init."""
    for path in ("/admin", "/admin/review/test_image.jpg"):
        response = authed_client.get(path)
        assert response.status_code == 200
        assert 'class="admin-nav"' in response.text, path
        assert 'class="admin-page"' in response.text, path
        assert "az-theme" in response.text, path


def test_all_routes_registered():
    """Every pre-split route path is still registered on main.app."""
    expected = {
        "/",
        "/robots.txt",
        "/sitemap.xml",
        "/artwork/{image_filename}",
        "/admin",
        "/admin/review",
        "/admin/review/{image_name}",
        "/admin/api/new-files",
        "/admin/api/collections",
        "/admin/config",
        "/admin/config/reset",
        "/admin/ai/regenerate",
        "/admin/upload",
        "/admin/import-path",
        "/admin/metadata/{image_name}",
        "/admin/unapprove/{image_name}",
        "/admin/delete/{image_name}",
    }
    # FastAPI 0.137+ may keep included routers as nested nodes, so inspect
    # the public OpenAPI path map instead of relying on the internal route tree.
    registered = set(gallery_app.create_app().openapi()["paths"])
    missing = expected - registered
    assert not missing, f"routes missing after split: {missing}"


# ---------------------------------------------------------------------------
# Collections API
# ---------------------------------------------------------------------------


def test_collections_requires_auth(client: TestClient):
    response = client.get("/admin/api/collections")
    assert response.status_code in (401, 503)


def test_collections_api_returns_registry_with_counts(
    authed_client, tmp_path, monkeypatch
):
    image_root = tmp_path / "images"
    image_root.mkdir()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    for name, slugs in (("a", ["flora"]), ("b", ["flora"]), ("c", ["fauna"])):
        (image_root / f"{name}.jpg").touch()
        (image_root / f"{name}.json").write_text(
            json.dumps({"title": name, "collections": slugs})
        )
    gallery_app.curation.upsert_collection({"id": "flora", "title": "Flora"})
    gallery_app.curation.upsert_collection({"id": "fauna", "title": "Fauna"})

    response = authed_client.get("/admin/api/collections")
    assert response.status_code == 200
    data = {c["id"]: c for c in response.json()["collections"]}
    assert data["flora"]["title"] == "Flora"
    assert data["flora"]["count"] == 2
    assert data["fauna"]["count"] == 1


# ---------------------------------------------------------------------------
# Per-field regeneration
# ---------------------------------------------------------------------------


def _regen_request(body_dict: dict) -> Request:
    """Build a fake POST request for regenerate_ai_metadata."""
    body = json.dumps(body_dict).encode()

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/admin/ai/regenerate",
            "headers": [(b"content-type", b"application/json")],
            "app": app,
        },
        receive,
    )


def _write_regen_sidecar(image_root, name="regen_test"):
    img = image_root / f"{name}.jpg"
    img.touch()
    sidecar = image_root / f"{name}.json"
    sidecar.write_text(
        json.dumps(
            {
                "title": "Original Title",
                "description": "Original description",
                "caption": "",
                "tags": [],
                "ai_generated": False,
                "ai_fields": [],
                "status": "approved",
                "detected_at": 0,
                "ai_details": {},
            }
        )
    )
    return sidecar


def test_populate_persist_false_leaves_sidecar_unchanged(monkeypatch, tmp_path):
    image_root = tmp_path / "images"
    image_root.mkdir()
    sidecar = _write_regen_sidecar(image_root)
    before = sidecar.read_bytes()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_request_openai_metadata",
        lambda path, meta, fields: {
            "title": "AI Title",
            "details": {"status": "success"},
        },
    )

    meta = {"title": "", "description": "keep", "ai_details": {}}
    result = gallery_app._populate_missing_metadata(
        image_root / "regen_test.jpg", meta, only_fields=["title"], persist=False
    )

    assert result["title"] == "AI Title"
    assert sidecar.read_bytes() == before


def test_regenerate_force_failure_leaves_sidecar_unchanged(monkeypatch, tmp_path):
    image_root = tmp_path / "images"
    image_root.mkdir()
    sidecar = _write_regen_sidecar(image_root)
    before = sidecar.read_bytes()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_populate_missing_metadata",
        lambda path, meta, only_fields=None, persist=True: {
            **meta,
            "ai_details": {"status": "error_parse"},
        },
    )
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))

    response = asyncio.run(
        gallery_app.regenerate_ai_metadata(
            _regen_request(
                {"images": ["regen_test.jpg"], "fields": ["title"], "force": True}
            ),
            _=None,
        )
    )
    payload = json.loads(response.body)

    assert payload["updated"] == []
    assert len(payload["errors"]) == 1
    assert "sidecar left unchanged" in payload["errors"][0]["error"]
    assert sidecar.read_bytes() == before


def test_regenerate_preview_returns_values_without_write(monkeypatch, tmp_path):
    image_root = tmp_path / "images"
    image_root.mkdir()
    sidecar = _write_regen_sidecar(image_root)
    before = sidecar.read_bytes()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_populate_missing_metadata",
        lambda path, meta, only_fields=None, persist=True: {
            **meta,
            "title": "AI Title",
            "ai_details": {"status": "success"},
        },
    )
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))

    response = asyncio.run(
        gallery_app.regenerate_ai_metadata(
            _regen_request(
                {
                    "images": ["regen_test.jpg"],
                    "fields": ["title"],
                    "force": True,
                    "preview": True,
                }
            ),
            _=None,
        )
    )
    payload = json.loads(response.body)

    assert len(payload["updated"]) == 1
    assert payload["updated"][0]["preview"] is True
    assert payload["updated"][0]["metadata"]["title"] == "AI Title"
    assert sidecar.read_bytes() == before


def test_regenerate_success_writes_once(monkeypatch, tmp_path):
    image_root = tmp_path / "images"
    image_root.mkdir()
    sidecar = _write_regen_sidecar(image_root)
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_populate_missing_metadata",
        lambda path, meta, only_fields=None, persist=True: {
            **meta,
            "title": "AI Title",
            "ai_details": {"status": "success"},
        },
    )
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))

    image_path = image_root / "regen_test.jpg"
    retry_key = str(image_path)
    monkeypatch.setitem(
        gallery_app.ai_metadata._auto_retries,
        retry_key,
        (gallery_app.ai_metadata._file_signature(image_path), 5, time.time()),
    )

    writes = []
    orig_write = gallery_app._write_sidecar

    def counting_write(path, meta):
        writes.append(path.name)
        return orig_write(path, meta)

    monkeypatch.setattr(gallery_app.sidecars, "_write_sidecar", counting_write)

    response = asyncio.run(
        gallery_app.regenerate_ai_metadata(
            _regen_request(
                {"images": ["regen_test.jpg"], "fields": ["title"], "force": True}
            ),
            _=None,
        )
    )
    payload = json.loads(response.body)

    assert len(payload["updated"]) == 1
    assert writes == ["regen_test.jpg"]
    assert json.loads(sidecar.read_text())["title"] == "AI Title"
    assert retry_key not in gallery_app.ai_metadata._auto_retries


def test_regenerate_resets_watcher_budget_with_relative_images_dir(
    monkeypatch, tmp_path
):
    """Admin's resolved path must clear state created from a watcher path."""
    monkeypatch.chdir(tmp_path)
    image_root = Path("images")
    image_root.mkdir()
    _write_regen_sidecar(image_root)
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_populate_missing_metadata",
        lambda path, meta, only_fields=None, persist=True: {
            **meta,
            "title": "AI Title",
            "ai_details": {"status": "success"},
        },
    )
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))

    watcher_path = image_root / "regen_test.jpg"
    resolved_path = gallery_app.sidecars._resolve_image_path("regen_test.jpg")
    assert watcher_path != resolved_path
    retry_key = gallery_app.ai_metadata._retry_key(watcher_path)
    monkeypatch.setitem(
        gallery_app.ai_metadata._auto_retries,
        retry_key,
        (gallery_app.ai_metadata._file_signature(watcher_path), 5, time.time()),
    )

    response = asyncio.run(
        gallery_app.regenerate_ai_metadata(
            _regen_request(
                {"images": ["regen_test.jpg"], "fields": ["title"], "force": True}
            ),
            _=None,
        )
    )

    assert json.loads(response.body)["errors"] == []
    assert retry_key not in gallery_app.ai_metadata._auto_retries


def test_regenerate_with_fields_preserves_omitted_target(monkeypatch, tmp_path):
    image_root = tmp_path / "images"
    image_root.mkdir()
    img = image_root / "field_test.jpg"
    img.touch()
    sidecar = image_root / "field_test.json"
    sidecar.write_text(
        json.dumps(
            {
                "title": "Keep",
                "description": "Keep",
                "caption": "Keep",
                "tags": ["keep"],
                "ai_generated": False,
                "ai_fields": [],
                "status": "pending",
                "detected_at": 0,
                "ai_details": {},
            }
        )
    )
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_populate_missing_metadata",
        lambda path, meta, only_fields=None, persist=True: {
            **meta,
            "caption": "AI caption",
            "ai_details": {"status": "success"},
        },
    )
    monkeypatch.setattr(
        gallery_app.watcher,
        "changed",
        AsyncMock(return_value=[]),
    )

    response = asyncio.run(
        gallery_app.regenerate_ai_metadata(
            _regen_request(
                {"images": ["field_test.jpg"], "fields": ["caption"], "force": True}
            ),
            _=None,
        )
    )
    payload = json.loads(response.body)

    assert len(payload["updated"]) == 1
    meta = payload["updated"][0]["metadata"]
    assert meta["title"] == "Keep"
    assert meta["description"] == "Keep"
    assert meta["caption"] == "AI caption"
    assert meta["tags"] == ["keep"]


def test_forced_regenerate_reports_success_without_requested_fields_as_error(
    monkeypatch, tmp_path
):
    """A successful response that generated nothing must not report an update."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    sidecar = _write_regen_sidecar(image_root)
    before = sidecar.read_bytes()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_populate_missing_metadata",
        lambda path, meta, only_fields=None, persist=True: {
            **meta,
            "ai_details": {"status": "success"},
        },
    )
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))

    response = asyncio.run(
        gallery_app.regenerate_ai_metadata(
            _regen_request(
                {
                    "images": ["regen_test.jpg"],
                    "fields": ["title"],
                    "force": True,
                }
            ),
            _=None,
        )
    )
    payload = json.loads(response.body)

    assert payload["updated"] == []
    assert payload["errors"] == [
        {
            "name": "regen_test.jpg",
            "error": "AI returned none of the requested fields; sidecar left unchanged",
        }
    ]
    assert sidecar.read_bytes() == before


# ---------------------------------------------------------------------------
# AI provenance through the preview-then-save flow
# ---------------------------------------------------------------------------


def _write_provenance_sidecar(image_root, name="prov_test"):
    img = image_root / f"{name}.jpg"
    img.touch()
    sidecar = image_root / f"{name}.json"
    sidecar.write_text(
        json.dumps(
            {
                "title": "Old",
                "description": "Old",
                "caption": "",
                "tags": [],
                "artist": "",
                "copyright": "",
                "collection": "",
                "ai_generated": False,
                "ai_fields": [],
                "ai_details": {},
                "status": "pending",
                "detected_at": 0,
            }
        )
    )
    return sidecar


def test_metadata_post_unions_ai_fields(authed_client, tmp_path, monkeypatch):
    image_root = tmp_path / "images"
    image_root.mkdir()
    sidecar = _write_provenance_sidecar(image_root)
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)

    response = authed_client.post(
        "/admin/metadata/prov_test.jpg",
        data={
            "title": "AI Title",
            "description": "Manually written",
            "ai_fields": "title,caption",
            "ai_generated": "true",
            "action": "save",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303

    saved = json.loads(sidecar.read_text(encoding="utf-8"))
    assert saved["ai_fields"] == ["caption", "title"]
    assert saved["ai_generated"] is True


def test_metadata_post_drops_invalid_ai_fields(authed_client, tmp_path, monkeypatch):
    image_root = tmp_path / "images"
    image_root.mkdir()
    sidecar = _write_provenance_sidecar(image_root)
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)

    response = authed_client.post(
        "/admin/metadata/prov_test.jpg",
        data={
            "title": "AI Title",
            "ai_fields": "title,bogus,__proto__",
            "action": "save",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303

    saved = json.loads(sidecar.read_text(encoding="utf-8"))
    assert saved["ai_fields"] == ["title"]


def test_review_page_has_preview_regen_and_hidden_ai_fields(authed_client):
    response = authed_client.get("/admin/review/test_image.jpg")
    assert response.status_code == 200
    assert "preview: true" in response.text
    assert 'id="ai_fields"' in response.text
    assert 'id="cancel-button"' in response.text


# ---------------------------------------------------------------------------
# Metadata POST persists v2 fields
# ---------------------------------------------------------------------------


def test_metadata_post_persists_v2_fields(authed_client, tmp_path, monkeypatch):
    image_root = tmp_path / "images"
    image_root.mkdir()
    img = image_root / "v2test.jpg"
    img.touch()
    sidecar = image_root / "v2test.json"
    sidecar.write_text(
        json.dumps(
            {
                "title": "",
                "description": "",
                "caption": "",
                "tags": [],
                "artist": "",
                "copyright": "",
                "collection": "",
                "ai_generated": False,
                "ai_fields": [],
                "ai_details": {},
                "status": "pending",
                "detected_at": 0,
            }
        )
    )
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)

    response = authed_client.post(
        "/admin/metadata/v2test.jpg",
        data={
            "title": "Bloom",
            "description": "A flower",
            "caption": "Delicate petals",
            "tags": "botanical, flora",
            "artist": "Ada",
            "copyright": "2026",
            "collection": "Garden",
            "action": "save",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303

    saved = json.loads(sidecar.read_text(encoding="utf-8"))
    assert saved["caption"] == "Delicate petals"
    assert saved["tags"] == ["botanical", "flora"]
    assert saved["artist"] == "Ada"
    assert saved["copyright"] == "2026"
    assert saved["collection"] == "Garden"
    assert saved["status"] == "approved"


def test_regenerate_rejects_unsupported_fields(monkeypatch, tmp_path):
    image_root = tmp_path / "images"
    image_root.mkdir()
    (image_root / "x.jpg").touch()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)

    body = json.dumps({"images": ["x.jpg"], "fields": ["artist"]}).encode()

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/admin/ai/regenerate",
            "headers": [(b"content-type", b"application/json")],
            "app": app,
        },
        receive,
    )
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(gallery_app.regenerate_ai_metadata(request, _=None))
    assert exc_info.value.status_code == 400
    assert "No supported fields" in exc_info.value.detail


# ---------------------------------------------------------------------------
# Duplicate detection on upload
# ---------------------------------------------------------------------------


def test_upload_duplicate_detected_and_reported(monkeypatch, tmp_path):
    """Uploading a file that already exists (same name+size) reports a duplicate."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    payload = b"duplicate content"
    (image_root / "dup.png").write_bytes(payload)
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))

    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/admin/upload",
            "headers": [],
            "app": app,
        }
    )

    class FakeUpload:
        filename = "dup.png"
        size = len(payload)

        def __init__(self):
            self.file = io.BytesIO(payload)

        async def read(self, size):
            return self.file.read(size)

        async def close(self):
            pass

    response = asyncio.run(
        gallery_app.upload_images(request, files=[FakeUpload()], force=False, _=None)
    )
    data = json.loads(response.body)
    assert len(data["duplicates"]) == 1
    assert data["duplicates"][0]["name"] == "dup.png"
    assert "existing_url" in data["duplicates"][0]


def test_upload_duplicate_force_overwrites(monkeypatch, tmp_path):
    """Uploading with force=True overwrites the duplicate."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    (image_root / "dup.png").write_bytes(b"old content here")
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))

    new_payload = b"old content here"  # same size triggers dup

    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/admin/upload?force=true",
            "headers": [],
            "query_string": b"force=true",
            "app": app,
        }
    )

    class FakeUpload:
        filename = "dup.png"
        size = len(new_payload)

        def __init__(self):
            self.file = io.BytesIO(new_payload)

        async def read(self, size):
            return self.file.read(size)

    response = asyncio.run(
        gallery_app.upload_images(request, files=[FakeUpload()], force=True, _=None)
    )
    data = json.loads(response.body)
    assert "dup.png" in data["saved"]


def test_import_duplicate_preserves_paired_sidecar(monkeypatch, tmp_path):
    """Rejecting a duplicate image must not overwrite its existing sidecar."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    import_root = tmp_path / "imports"
    batch = import_root / "batch"
    batch.mkdir(parents=True)

    image_bytes = b"same image bytes"
    existing_sidecar = b'{"title":"Existing metadata","status":"approved"}'
    (image_root / "dup.jpg").write_bytes(image_bytes)
    (image_root / "dup.json").write_bytes(existing_sidecar)
    (batch / "dup.jpg").write_bytes(image_bytes)
    (batch / "dup.json").write_text(
        '{"title":"Incoming metadata","status":"pending"}', encoding="utf-8"
    )

    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.config, "IMPORT_ROOT", import_root)
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))

    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/admin/import-path",
            "headers": [],
            "app": app,
        }
    )
    response = asyncio.run(
        gallery_app.import_from_path(request, path="batch", force=False, _=None)
    )
    data = json.loads(response.body)

    assert [item["name"] for item in data["duplicates"]] == ["dup.jpg"]
    assert data["copied"] == []
    assert data["skipped"] == ["dup.json"]
    assert (image_root / "dup.jpg").read_bytes() == image_bytes
    assert (image_root / "dup.json").read_bytes() == existing_sidecar


# ---------------------------------------------------------------------------
# Accept All endpoint
# ---------------------------------------------------------------------------


def test_accept_all_approves_pending(monkeypatch, tmp_path):
    """POST /admin/api/accept-all flips pending images to approved."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    img = image_root / "pend.jpg"
    img.touch()
    sidecar = image_root / "pend.json"
    sidecar.write_text(
        json.dumps(
            {
                "title": "Pend",
                "description": "",
                "ai_generated": False,
                "ai_details": {},
                "status": "pending",
                "detected_at": 0,
            }
        )
    )
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)

    from app.routes_admin import accept_all_pending

    monkeypatch.setattr(
        gallery_app.watcher,
        "get_pending_files",
        AsyncMock(return_value=[{"name": "pend.jpg"}]),
    )
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/admin/api/accept-all",
            "headers": [],
            "app": app,
        }
    )
    response = asyncio.run(accept_all_pending(request, _=None))
    data = json.loads(response.body)
    assert data["count"] == 1

    updated = json.loads(sidecar.read_text())
    assert updated["status"] == "approved"


# ---------------------------------------------------------------------------
# Sidecar JSON endpoint
# ---------------------------------------------------------------------------


def test_sidecar_endpoint_requires_auth(client: TestClient):
    """GET /admin/api/sidecar/{name} without auth returns 401 or 503."""
    response = client.get("/admin/api/sidecar/test_image.jpg")
    assert response.status_code in (401, 503)


def test_sidecar_endpoint_returns_verbatim(authed_client: TestClient):
    """GET /admin/api/sidecar/{name} returns the raw sidecar file content."""
    response = authed_client.get("/admin/api/sidecar/test_image.jpg")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    data = response.json()
    assert data["title"] == "Test Image"


def test_sidecar_endpoint_rejects_traversal(authed_client: TestClient):
    """Path traversal in the image name is rejected."""
    response = authed_client.get("/admin/api/sidecar/../../../etc/passwd")
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Config: artist attribution round-trip
# ---------------------------------------------------------------------------


def test_config_artist_attribution_persists(authed_client, isolated_config):
    """default_artist and default_copyright survive a save and reload."""
    authed_client.post(
        "/admin/config",
        json={
            "ai": {
                "default_artist": "Test Artist",
                "default_copyright": "CC0",
            }
        },
    )
    response = authed_client.get("/admin/config")
    data = response.json()
    assert data["ai"]["default_artist"] == "Test Artist"
    assert data["ai"]["default_copyright"] == "CC0"


def test_artist_in_prompt_toggle_controls_prompt(authed_client, isolated_config):
    """The artist's name reaches the prompt only while the setting is on."""
    from pathlib import Path

    metadata = {"title": "Dusk", "artist": "Ada Lovelace"}

    def prompt() -> str:
        return gallery_app.ai_metadata._build_openai_prompt(
            Path("test.jpg"), metadata, ["description"]
        )

    assert authed_client.get("/admin/config").json()["ai"]["artist_in_prompt"] is False
    assert "Ada Lovelace" not in prompt()
    assert "Existing title: Dusk" in prompt()

    response = authed_client.post(
        "/admin/config", json={"ai": {"artist_in_prompt": True}}
    )
    assert response.json()["ai"]["artist_in_prompt"] is True
    assert "Existing artist: Ada Lovelace" in prompt()

    # Saving other settings leaves the choice alone, and it survives a reload.
    authed_client.post("/admin/config", json={"ai": {"default_artist": "Ada"}})
    assert gallery_app.config._load_ai_config()["artist_in_prompt"] is True


def test_watcher_does_not_resend_failed_image_on_every_event(monkeypatch, tmp_path):
    """A burst of events cannot bypass the cooldown after a failed call."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    (image_root / "stuck.jpg").touch()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    calls = []

    def failing_request(_path, _meta, _fields):
        calls.append(time.time())
        return {
            "title": "",
            "description": "",
            "details": {"status": "error_http", "attempted_at": time.time()},
        }

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_request_openai_metadata", failing_request
    )

    for _ in range(5):
        gallery_app.watcher._process_file("stuck.jpg")

    assert len(calls) == 1


def _age_auto_retry_state(image_path):
    """Advance an image's in-memory retry clock past the configured delay."""
    key = gallery_app.ai_metadata._retry_key(image_path)
    signature, retries, _ = gallery_app.ai_metadata._auto_retries[key]
    gallery_app.ai_metadata._auto_retries[key] = (
        signature,
        retries,
        time.time() - gallery_app.config.AI_RETRY_DELAY_SECONDS - 1,
    )


async def test_failed_image_gets_only_its_bounded_retry_without_directory_scan(
    monkeypatch, tmp_path
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "stuck.jpg", status="pending", size=(16, 16))
    _add_real_image(
        image_root,
        "done.jpg",
        status="approved",
        description="Already described",
        caption="Complete",
        tags=["complete"],
        size=(16, 16),
    )
    monkeypatch.setattr(gallery_app.config, "AI_MAX_RETRIES", 1)
    delay = 1.1
    monkeypatch.setattr(gallery_app.config, "AI_RETRY_DELAY_SECONDS", delay)
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    retried = threading.Event()
    calls = []
    processed = []
    listings = []
    list_names = gallery_app.watcher._list_names
    process = gallery_app.watcher._process_file

    def list_once():
        listings.append(1)
        return list_names()

    def track_work(name):
        processed.append(name)
        return process(name)

    def failing_request(path, _metadata, _fields):
        calls.append((path.name, time.monotonic()))
        if len(calls) == 2:
            retried.set()
        return {"details": {"status": "error_http", "attempted_at": time.time()}}

    monkeypatch.setattr(gallery_app.watcher, "_list_names", list_once)
    monkeypatch.setattr(gallery_app.watcher, "_process_file", track_work)
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_request_openai_metadata", failing_request
    )
    async with _running_intake() as intake:
        assert await asyncio.to_thread(retried.wait, 3)
        await asyncio.sleep(delay + 0.1)
        await intake.idle()

    assert [name for name, _ in calls] == ["stuck.jpg", "stuck.jpg"]
    assert calls[1][1] - calls[0][1] >= delay - 0.01
    assert sorted(processed) == ["done.jpg", "stuck.jpg", "stuck.jpg"]
    assert len(listings) == 1


def test_watcher_retries_failed_image_after_delay(monkeypatch, tmp_path):
    image_root = tmp_path / "images"
    image_root.mkdir()
    (image_root / "stuck.jpg").touch()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    calls = []

    def stale_failure(_path, _meta, _fields):
        calls.append(1)
        stale = time.time() - gallery_app.config.AI_RETRY_DELAY_SECONDS - 1
        return {
            "title": "",
            "description": "",
            "details": {"status": "error_http", "attempted_at": stale},
        }

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_request_openai_metadata", stale_failure
    )

    gallery_app.watcher._process_file("stuck.jpg")
    _age_auto_retry_state(image_root / "stuck.jpg")
    gallery_app.watcher._process_file("stuck.jpg")

    assert len(calls) == 2


def test_watcher_persists_unexpected_processing_failure(monkeypatch, tmp_path):
    """A post-request exception must still put the image on cooldown."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    image_path = image_root / "stuck.jpg"
    image_path.touch()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    calls = []

    def raising_request(_path, _meta, _fields):
        calls.append(1)
        raise ValueError("invalid post-request payload")

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_request_openai_metadata", raising_request
    )

    gallery_app.watcher._process_file(image_path.name)
    gallery_app.watcher._process_file(image_path.name)

    assert len(calls) == 1
    stored = json.loads(image_path.with_suffix(".json").read_text())
    assert stored["ai_details"]["status"] == "error_processing"
    assert stored["ai_details"]["attempted_at"] > 0


async def test_watcher_retry_limit_survives_sidecar_write_failures(
    monkeypatch, tmp_path
):
    """A failed sidecar write must not turn every event into a first attempt."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    image_path = image_root / "stuck.jpg"
    image_path.touch()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.config, "AI_MAX_RETRIES", 1)
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    calls = []

    def failing_request(_path, _meta, _fields):
        calls.append(1)
        return {
            "title": "",
            "description": "",
            "details": {"status": "error_http", "attempted_at": time.time()},
        }

    def failing_persist(*_args, **_kwargs):
        raise OSError("temporary sidecar write failure")

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_request_openai_metadata", failing_request
    )
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_persist_populated_fields", failing_persist
    )

    async with _running_intake() as intake:
        await intake.idle()
        assert len(calls) == 1
        key = gallery_app.ai_metadata._retry_key(image_path)
        assert gallery_app.ai_metadata._auto_retries[key][1] == 0
        _age_auto_retry_state(image_path)
        await intake.changed(image_path.name)
        await intake.idle()
        assert len(calls) == 2
        assert gallery_app.ai_metadata._auto_retries[key][1] == 1
        _age_auto_retry_state(image_path)
        await intake.changed(image_path.name)
        await intake.idle()
        assert len(calls) == 2


def test_watcher_retries_immediately_when_api_key_becomes_available(
    monkeypatch, tmp_path
):
    image_root = tmp_path / "images"
    image_root.mkdir()
    image_path = image_root / "missing-key.jpg"
    image_path.touch()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.ai_metadata, "_get_openai_api_key", lambda: None)

    gallery_app.watcher._process_file(image_path.name)

    stored = json.loads(image_path.with_suffix(".json").read_text())
    assert stored["ai_details"]["status"] == "skipped_no_api_key"

    calls = []

    def successful_request(_path, _meta, _fields):
        calls.append(1)
        return {
            "title": "Generated title",
            "description": "Generated description",
            "details": {
                "status": "success",
                "attempted_at": time.time(),
            },
        }

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "new-test-key"
    )
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_request_openai_metadata", successful_request
    )

    gallery_app.watcher._process_file(image_path.name)

    assert len(calls) == 1


def test_regenerate_leaves_sidecar_unchanged_on_unexpected_ai_failure(
    monkeypatch, tmp_path
):
    """Non-forced admin regeneration must report an unexpected AI failure as
    an error, not write an error_processing candidate and call it updated."""
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "a.jpg", status="pending")
    sidecar = image_root / "a.json"
    data = json.loads(sidecar.read_text())
    data["title"] = ""
    sidecar.write_text(json.dumps(data))
    before = sidecar.read_text()
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )

    def exploding_request(_path, _meta, _fields):
        raise RuntimeError("unexpected response shape")

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_request_openai_metadata", exploding_request
    )

    meta = gallery_app.sidecars._load_metadata(image_root / "a.jpg")
    with pytest.raises(RuntimeError):
        gallery_app.ai_metadata._populate_missing_metadata(
            image_root / "a.jpg", meta, only_fields=["title"], persist=False
        )

    assert sidecar.read_text() == before


async def test_watcher_prunes_retry_budget_for_deleted_images(monkeypatch, tmp_path):
    image_root = tmp_path / "images"
    image_root.mkdir()
    image_path = image_root / "deleted.jpg"
    image_path.touch()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)

    key = str(image_path)
    gallery_app.ai_metadata._auto_retries[key] = (
        gallery_app.ai_metadata._file_signature(image_path),
        1,
        time.time(),
    )
    image_path.unlink()

    async with _running_intake() as intake:
        await intake.idle()

    assert key not in gallery_app.ai_metadata._auto_retries


async def test_watcher_keeps_retry_budget_when_directory_scan_fails(
    monkeypatch, tmp_path
):
    image_root = tmp_path / "images"
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)

    key = str(image_root / "stuck.jpg")
    monkeypatch.setitem(
        gallery_app.ai_metadata._auto_retries,
        key,
        ((1, 2, 3), 1, time.time()),
    )

    async with _running_intake() as intake:
        await intake.idle()
        assert key in gallery_app.ai_metadata._auto_retries
        image_root.mkdir()
        intake.request_reconcile()
        await intake.idle()
        assert key not in gallery_app.ai_metadata._auto_retries


def test_watcher_preserves_retry_budget_while_ai_unavailable(monkeypatch, tmp_path):
    """Disabled AI or a missing key must not consume an image's retry budget."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    (image_root / "stuck.jpg").touch()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.config, "AI_MAX_RETRIES", 1)

    runtime = {"enabled": True, "key": "test-key"}
    monkeypatch.setattr(
        gallery_app.config,
        "_get_ai_config",
        lambda: {"enabled": runtime["enabled"]},
    )
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_get_openai_api_key",
        lambda: runtime["key"],
    )
    calls = []

    def stale_failure(_path, _meta, _fields):
        calls.append(1)
        stale = time.time() - gallery_app.config.AI_RETRY_DELAY_SECONDS - 1
        return {
            "title": "",
            "description": "",
            "details": {"status": "error_http", "attempted_at": stale},
        }

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_request_openai_metadata", stale_failure
    )

    gallery_app.watcher._process_file("stuck.jpg")
    assert len(calls) == 1

    runtime["enabled"] = False
    for _ in range(3):
        gallery_app.watcher._process_file("stuck.jpg")
    assert len(calls) == 1

    runtime["enabled"] = True
    runtime["key"] = None
    for _ in range(3):
        gallery_app.watcher._process_file("stuck.jpg")
    assert len(calls) == 1

    runtime["key"] = "restored-test-key"
    _age_auto_retry_state(image_root / "stuck.jpg")
    gallery_app.watcher._process_file("stuck.jpg")
    gallery_app.watcher._process_file("stuck.jpg")

    assert len(calls) == 2  # the one retry was preserved until AI was available


def test_watcher_stops_after_max_retries(monkeypatch, tmp_path):
    """After AI_MAX_RETRIES spaced retries the watcher gives up on an image."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    (image_root / "stuck.jpg").touch()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.config, "AI_MAX_RETRIES", 3)
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    calls = []

    def stale_failure(_path, _meta, _fields):
        calls.append(1)
        stale = time.time() - gallery_app.config.AI_RETRY_DELAY_SECONDS - 1
        return {
            "title": "",
            "description": "",
            "details": {"status": "error_http", "attempted_at": stale},
        }

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_request_openai_metadata", stale_failure
    )

    for _ in range(10):
        gallery_app.watcher._process_file("stuck.jpg")
        _age_auto_retry_state(image_root / "stuck.jpg")

    assert len(calls) == 1 + 3  # first attempt plus three retries


def test_watcher_retry_budget_resets_when_image_is_replaced(monkeypatch, tmp_path):
    """A new upload under the same filename must not inherit the previous
    file's exhausted retry count."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    image_path = image_root / "stuck.jpg"
    image_path.write_bytes(b"old")
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.config, "AI_MAX_RETRIES", 1)
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    calls = []

    def stale_failure(_path, _meta, _fields):
        calls.append(1)
        stale = time.time() - gallery_app.config.AI_RETRY_DELAY_SECONDS - 1
        return {
            "title": "",
            "description": "",
            "details": {"status": "error_http", "attempted_at": stale},
        }

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_request_openai_metadata", stale_failure
    )

    for _ in range(4):
        gallery_app.watcher._process_file(image_path.name)
        _age_auto_retry_state(image_path)
    assert len(calls) == 2  # first attempt plus the single retry, then stop

    image_path.write_bytes(b"replacement image bytes")  # sidecar stays in place
    for _ in range(4):
        gallery_app.watcher._process_file(image_path.name)
        _age_auto_retry_state(image_path)

    assert len(calls) == 4  # replacement gets a fresh first attempt and one retry


# ---------------------------------------------------------------------------
# Image caching, approved-only serving, derivatives, CDN purge
# ---------------------------------------------------------------------------

media = gallery_app.media
IMMUTABLE = "public, max-age=31536000, immutable"


def _add_real_image(image_root, name, *, size=(2000, 1000), orientation=None, **fields):
    """Like _add_image, but the file is a decodable image."""
    from PIL import Image

    sidecar = _add_image(image_root, name, **fields)
    image = Image.new("RGB", size, (120, 40, 200))
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    image.save(image_root / name, exif=exif)
    return sidecar


def _derived_size(name, width):
    from PIL import Image

    with Image.open(media.derivative_path(name, width)) as image:
        return image.size


def _configure_purge(monkeypatch, calls, *, status_code=200, error=None):
    """Enable Cloudflare purge with a stubbed HTTP call recorded in `calls`.

    Queued purges are sent only by `media.flush_purges()`: the purge timer is
    replaced by one that never fires. Returns the timers the queue created.
    """
    import httpx

    timers = []

    class Timer:
        def __init__(self, interval, function):
            self.interval, self.function = interval, function
            timers.append(self)

        def start(self):
            pass

        def cancel(self):
            pass

    monkeypatch.setattr(media, "threading", SimpleNamespace(Timer=Timer))
    monkeypatch.setattr(media, "_purge_pending", {})
    monkeypatch.setattr(media, "_purge_repeat", {})
    monkeypatch.setattr(media, "_purge_timer", None)
    monkeypatch.setattr(media, "_purge_sent_at", float("-inf"))

    monkeypatch.setattr(gallery_app.config, "CLOUDFLARE_API_TOKEN", "token")
    monkeypatch.setattr(gallery_app.config, "CLOUDFLARE_ZONE_ID", "zone")

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        if error:
            raise error
        return httpx.Response(
            status_code, json={"success": True}, request=httpx.Request("POST", url)
        )

    monkeypatch.setattr(media.httpx, "post", fake_post)
    return timers


@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_original_denied_before_redirect_or_range(
    client, tmp_path, monkeypatch, method
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg")
    media.ensure_derivatives(image_root / "a.jpg")
    for url in (
        "/images/a.jpg",
        media.public_url("a.jpg"),
        "/images/v0123456789/a.jpg",
    ):
        response = client.request(
            method, url, headers={"Range": "bytes=0-31"}, follow_redirects=False
        )
        assert response.status_code == 404
        assert response.headers["cache-control"] == "no-store"
        assert "location" not in response.headers


def test_compatibility_versioned_original_is_immutable_and_tagged(
    client, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg")
    _configure_purge(monkeypatch, [])

    monkeypatch.setattr(gallery_app.config, "PUBLIC_ORIGINALS", True)
    url = media.public_url("a.jpg")
    assert re.fullmatch(r"/images/v[0-9a-f]{10}/a\.jpg", url)
    response = client.get(url)
    assert response.status_code == 200
    assert response.headers["cache-control"] == IMMUTABLE
    assert response.headers["cache-tag"] == media.cache_tag("a.jpg")
    assert response.content == (image_root / "a.jpg").read_bytes()


def test_public_image_unversioned_url_is_short_lived(client, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg")

    monkeypatch.setattr(gallery_app.config, "PUBLIC_ORIGINALS", True)
    response = client.get("/images/a.jpg")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=3600"
    assert response.headers["cache-tag"] == media.cache_tag("a.jpg")


def test_public_image_stale_token_redirects_to_current(client, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg")

    monkeypatch.setattr(gallery_app.config, "PUBLIC_ORIGINALS", True)
    response = client.get("/images/v0123456789/a.jpg", follow_redirects=False)
    assert response.status_code == 308
    assert response.headers["location"] == media.public_url("a.jpg")
    assert "immutable" not in response.headers["cache-control"]


@pytest.mark.parametrize("image_status", ["pending", "hidden"])
def test_public_image_requires_approval(client, tmp_path, monkeypatch, image_status):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg", status=image_status)
    media.ensure_derivatives(image_root / "a.jpg")
    thumb = media.derivative_path("a.jpg", gallery_app.config.THUMB_WIDTH)
    assert thumb.is_file()

    token = media.version_token(image_root / "a.jpg")
    for path in (
        "/images/a.jpg",
        f"/images/{token}/a.jpg",
        media.derivative_url("a.jpg", 1200),
        f"/images/.derived/{thumb.name}",
        f"/images/{media.version_token(thumb)}/.derived/{thumb.name}",
    ):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 404, path
        assert response.headers["cache-control"] == "no-store", path


def test_public_image_mount_serves_nothing_but_images(client, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg")
    gallery_app.curation.ensure_registries()
    trash = image_root / ".trash"
    trash.mkdir()
    (trash / "gone.jpg").write_bytes((image_root / "a.jpg").read_bytes())
    (trash / "gone.json").write_text((image_root / "a.json").read_text())

    for path in (
        "/images/a.json",
        "/images/.curation/collections.json",
        "/images/.trash/gone.jpg",
        "/images/.derived/",
        "/images/",
        "/images/missing.jpg",
        "/images/%2e%2e/main.py",
    ):
        response = client.get(path)
        assert response.status_code == 404, path


def test_legacy_manifest_preserves_webps_while_backfilling_social(
    client, tmp_path, monkeypatch
):
    root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(root, "old.jpg", size=(2000, 1000))
    source = root / "old.jpg"
    media.ensure_derivatives(source)
    urls = [media.derivative_url(source.name, w) for w in (480, 1600, 2560)]
    record = root / ".derived" / ".old.jpg.json"
    build = json.loads(record.read_text())
    build["widths"] = {
        key.removesuffix(".webp"): entry
        for key, entry in build["widths"].items()
        if key.endswith(".webp")
    }
    record.write_text(json.dumps(build))
    assert all(client.get(url).status_code == 200 for url in urls)
    assert "og:image" not in client.get("/artwork/old.jpg").text
    assert media.ensure_derivatives(source)
    assert [media.derivative_url(source.name, w) for w in (480, 1600, 2560)] == urls
    assert "og:image" in client.get("/artwork/old.jpg").text
    assert not media.ensure_derivatives(source)


def test_failed_social_backfill_preserves_legacy_webps(client, tmp_path, monkeypatch):
    root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(root, "old.jpg", size=(2000, 1000))
    source = root / "old.jpg"
    media.ensure_derivatives(source)
    urls = [media.derivative_url(source.name, w) for w in (480, 1600, 2560)]
    record = root / ".derived" / ".old.jpg.json"
    build = json.loads(record.read_text())
    build["widths"] = {
        key.removesuffix(".webp"): entry
        for key, entry in build["widths"].items()
        if key.endswith(".webp")
    }
    record.write_text(json.dumps(build))
    media.derivative_path(source.name, 1200).unlink()

    def fail_social(*_args, **_kwargs):
        raise OSError("social write failed")

    monkeypatch.setattr(media, "_save_social", fail_social)
    assert media.ensure_derivatives(source)
    assert record.is_file()
    assert [media.derivative_url(source.name, w) for w in (480, 1600, 2560)] == urls
    assert all(client.get(url).status_code == 200 for url in urls)
    assert not media.derivative_path(source.name, 1200).exists()


def test_social_jpeg_delivery_and_cleanup(client, tmp_path, monkeypatch):
    root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(root, "a.jpg", size=(2000, 1600), orientation=6)
    media.ensure_derivatives(root / "a.jpg")
    _configure_purge(monkeypatch, [])
    url = media.derivative_url("a.jpg", 1200)
    assert _derived_size("a.jpg", 1200) == (1200, 1500)
    response = client.get(url)
    assert response.headers["content-type"] == "image/jpeg"
    assert response.headers["cache-tag"] == media.cache_tag("a.jpg")
    assert response.headers["cache-control"] == IMMUTABLE
    stale = client.get(
        "/images/v0123456789/.derived/a.jpg.1200.jpg", follow_redirects=False
    )
    assert stale.status_code == 308
    assert stale.headers["location"] == url
    for suffix in ("1200.webp", "480.jpg", "1600.jpg"):
        (root / ".derived" / f"a.jpg.{suffix}").write_bytes(response.content)
        assert client.get(f"/images/.derived/a.jpg.{suffix}").status_code == 404
    media.derivative_path("a.jpg", 1200).write_bytes(b"stale")
    assert client.get(url).status_code == 404
    assert media.ensure_derivatives(root / "a.jpg")
    assert media.derivative_url("a.jpg", 1200) != url
    media.remove_derivatives("a.jpg")
    assert not media.derivative_path("a.jpg", 1200).exists()


@pytest.mark.parametrize("mode,ext", [("RGBA", "png"), ("RGBA", "webp"), ("P", "png")])
def test_social_jpeg_flattens_transparency(tmp_path, monkeypatch, mode, ext):
    from PIL import Image

    root = _make_curation_root(tmp_path, monkeypatch)
    path = root / f"alpha.{ext}"
    image = Image.new(mode, (80, 40))
    if mode == "P":
        image.putpalette([0, 0, 0, 255, 0, 0])
        image.paste(1, (40, 0, 80, 40))
        image.save(path, transparency=0)
    else:
        image.paste((255, 0, 0, 128), (40, 0, 80, 40))
        image.save(path, lossless=True)
    media.ensure_derivatives(path)
    with Image.open(media.derivative_path(path.name, 1200)) as card:
        assert (card.format, card.mode, card.size) == ("JPEG", "RGB", image.size)
        assert card.getpixel((10, 10)) == pytest.approx((249, 247, 242), abs=5)
        expected = (255, 0, 0) if mode == "P" else (252, 123, 121)
        assert card.getpixel((60, 10)) == pytest.approx(expected, abs=5)
    with Image.open(media.derivative_path(path.name, 480)) as webp:
        assert webp.convert("RGBA").getpixel((10, 10))[3] == 0


def test_public_misses_are_read_only_and_admin_reconcile_repairs(
    authed_client, tmp_path, monkeypatch
):
    intake = app.state.intake
    authed_client.portal.call(intake.idle)
    root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(root, "a.jpg", collections=["flora"], size=(600, 300))
    gallery_app.curation.upsert_collection({"id": "flora", "title": "Flora"})
    source = root / "a.jpg"
    sidecar = root / "a.json"
    placeholder = media.placeholder_url()
    original = media.public_url("a.jpg")
    # Compatibility only affects direct URLs, never the links we publish.
    monkeypatch.setattr(gallery_app.config, "PUBLIC_ORIGINALS", True)
    with TestClient(gallery_app.create_app()) as public:
        public.portal.call(public.app.state.intake.idle)
        media.remove_derivatives("a.jpg")
        before = sidecar.stat().st_mtime_ns
        assert public.get(placeholder).status_code == 200
        for _ in range(2):
            for path in (
                "/",
                "/collections",
                "/collections/flora",
                "/join",
                "/artwork/a.jpg",
            ):
                page = public.get(path)
                assert page.status_code == 200
                assert placeholder in page.text
                assert original not in page.text and 'src=""' not in page.text
            assert "og:image" not in page.text and "twitter:image" not in page.text
            assert '"image":' not in page.text
            sitemap = public.get("/sitemap.xml").text
            assert "/artwork/a.jpg" in sitemap and "<image:loc>" not in sitemap
        public.portal.call(public.app.state.intake.idle)
        assert sidecar.stat().st_mtime_ns == before
        assert not media.derivative_path("a.jpg", 480).exists()
    for path in ("/admin", "/admin/review"):
        assert media.admin_url("a.jpg", 480) in authed_client.get(path).text
    row = authed_client.get("/admin/api/new-files").json()["gallery"][0]
    assert row["url"] == placeholder
    assert row["display_url"] == media.admin_url("a.jpg", 1600)
    assert authed_client.get(row["thumb_url"]).content == source.read_bytes()
    assert authed_client.post("/admin/reconcile").status_code == 202
    authed_client.portal.call(intake.idle)
    assert placeholder not in authed_client.get("/artwork/a.jpg").text
    assert ".1600.webp" in authed_client.get("/sitemap.xml").text


def test_mobile_gallery_url_needs_no_admin_credentials(
    authed_client, tmp_path, monkeypatch
):
    root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(root, "a.jpg")
    _add_real_image(root, "pending.jpg", status="pending")
    media.ensure_derivatives(root / "a.jpg")
    (row,) = authed_client.get("/admin/api/new-files").json()["gallery"]
    assert row["url"] == media.largest_url("a.jpg")
    assert row["thumb_url"] == media.admin_url("a.jpg", 480)
    assert row["display_url"] == media.admin_url("a.jpg", 1600)
    authed_client.headers.pop("Authorization")
    image = authed_client.get(row["url"])
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/webp"
    for field in ("thumb_url", "display_url"):
        assert authed_client.get(row[field]).status_code == 401


def test_public_derivative_is_immutable_webp(client, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg")
    media.ensure_derivatives(image_root / "a.jpg")
    _configure_purge(monkeypatch, [])

    url = media.derivative_url("a.jpg", gallery_app.config.THUMB_WIDTH)
    assert re.fullmatch(r"/images/v[0-9a-f]{10}/\.derived/a\.jpg\.480\.webp", url)
    response = client.get(url)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/webp"
    assert response.headers["cache-control"] == IMMUTABLE
    assert response.headers["cache-tag"] == media.cache_tag("a.jpg")


def test_public_image_edge_lifetime_capped_without_purge(client, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg")
    monkeypatch.setattr(gallery_app.config, "CLOUDFLARE_API_TOKEN", "")

    media.ensure_derivatives(image_root / "a.jpg")
    response = client.get(media.derivative_url("a.jpg", 1200))
    assert response.headers["cache-control"] == f"{IMMUTABLE}, s-maxage=86400"


def test_static_assets_versioned_and_images_subtree_blocked(client, monkeypatch):
    url = media.static_url("css/styles.css")
    assert re.fullmatch(r"/static/v[0-9a-f]{10}/css/styles\.css", url)
    assert f'href="{url}"' in client.get("/").text

    versioned = client.get(url)
    assert versioned.status_code == 200
    assert versioned.headers["cache-control"] == IMMUTABLE

    plain = client.get("/static/css/styles.css")
    assert plain.status_code == 200
    assert plain.headers["cache-control"] == "public, max-age=3600"

    stale = client.get("/static/v0123456789/css/styles.css", follow_redirects=False)
    assert stale.status_code == 308
    assert stale.headers["location"] == url

    _approve_test_image()
    for path in ("/static/images/test_image.jpg", "/static/images/test_image.json"):
        response = client.get(path)
        assert response.status_code == 404, path
        assert response.headers["cache-control"] == "no-store"


def test_admin_image_serves_pending_with_auth_only(
    authed_client, client, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "p.jpg", status="pending")
    media.ensure_derivatives(image_root / "p.jpg")

    assert media.admin_url("p.jpg") == "/admin/image/p.jpg"
    response = authed_client.get("/admin/image/p.jpg")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.content == (image_root / "p.jpg").read_bytes()

    thumb = authed_client.get(media.admin_url("p.jpg", 480))
    assert thumb.status_code == 200
    assert thumb.headers["content-type"] == "image/webp"
    assert thumb.headers["cache-control"] == "no-store"

    assert client.get("/admin/image/p.jpg").status_code == 401
    assert authed_client.get("/admin/image/p.json").status_code == 404
    assert authed_client.get("/admin/image/missing.jpg").status_code == 404


def test_upload_creates_derivatives(authed_client, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    source = tmp_path / "src"
    source.mkdir()
    _add_real_image(source, "up.jpg", size=(2400, 1200))

    response = authed_client.post(
        "/admin/upload",
        files={"files": ("up.jpg", (source / "up.jpg").read_bytes(), "image/jpeg")},
    )
    assert response.status_code == 200
    assert response.json()["saved"] == ["up.jpg"]
    authed_client.portal.call(app.state.intake.idle)
    assert _derived_size("up.jpg", 480) == (480, 240)
    assert _derived_size("up.jpg", 1600) == (1600, 800)
    pending = response.json()["pending"]
    row = next(item for item in pending if item["name"] == "up.jpg")
    assert row["url"] == "/admin/image/up.jpg"
    assert row["thumb_url"] == "/admin/image/up.jpg?w=480"
    assert (image_root / "up.json").is_file()


def test_derivatives_never_upscale(tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "small.png", size=(300, 200))
    _add_real_image(image_root, "mid.jpg", size=(1000, 500))

    assert media.ensure_derivatives(image_root / "small.png") is True
    assert _derived_size("small.png", 480) == (300, 200)
    assert _derived_size("small.png", 1600) == (300, 200)
    assert not media.derivative_path("small.png", 2560).exists()

    media.ensure_derivatives(image_root / "mid.jpg")
    assert _derived_size("mid.jpg", 480) == (480, 240)
    # Narrower than the display size: a WebP at the source's own width.
    assert _derived_size("mid.jpg", 1600) == (1000, 500)
    assert ".1600.webp" in media.derivative_url("mid.jpg", 1600)
    assert not media.derivative_path("mid.jpg", 2560).exists()
    # Already built and fresh: nothing to do.
    assert media.ensure_derivatives(image_root / "mid.jpg") is False


def test_large_derivative_only_for_sources_wider_than_display(tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "huge.jpg", size=(6000, 3000))
    _add_real_image(image_root, "wide.jpg", size=(2000, 1000))
    _add_real_image(image_root, "exact.jpg", size=(1600, 800))
    for name in ("huge.jpg", "wide.jpg", "exact.jpg"):
        media.ensure_derivatives(image_root / name)

    assert _derived_size("huge.jpg", 2560) == (2560, 1280)
    assert _derived_size("huge.jpg", 1600) == (1600, 800)
    assert _derived_size("wide.jpg", 2560) == (2000, 1000)
    assert _derived_size("exact.jpg", 1600) == (1600, 800)
    assert not media.derivative_path("exact.jpg", 2560).exists()
    assert media.ensure_derivatives(image_root / "exact.jpg") is False


def test_derivatives_backfilled_for_images_built_before_new_sizes(
    tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "wide.jpg", size=(3000, 1500))
    _add_real_image(image_root, "mid.jpg", size=(1000, 500))
    for name in ("wide.jpg", "mid.jpg"):
        media.ensure_derivatives(image_root / name)
    # As left by the previous release: no large size, and no display size for
    # a source narrower than it.
    media.derivative_path("wide.jpg", 2560).unlink()
    media.derivative_path("mid.jpg", 1600).unlink()
    media._read_build.cache_clear()

    assert media.ensure_derivatives(image_root / "wide.jpg") is True
    assert _derived_size("wide.jpg", 2560) == (2560, 1280)
    assert media.ensure_derivatives(image_root / "mid.jpg") is True
    assert _derived_size("mid.jpg", 1600) == (1000, 500)

    # After a restart a narrow source is checked once, not rebuilt.
    media._read_build.cache_clear()
    before = media.derivative_path("mid.jpg", 480).stat().st_mtime_ns
    assert media.ensure_derivatives(image_root / "mid.jpg") is False
    assert media.derivative_path("mid.jpg", 480).stat().st_mtime_ns == before


def test_large_derivative_is_served_and_removed(client, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg", size=(3000, 1500))
    media.ensure_derivatives(image_root / "a.jpg")

    url = media.derivative_url("a.jpg", 2560)
    assert ".2560.webp" in url
    response = client.get(url)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/webp"

    media.remove_derivatives("a.jpg")
    assert not any(
        media.derivative_path("a.jpg", w).exists() for w in (480, 1600, 2560)
    )


async def test_watcher_backfills_all_derivatives_without_repeat_builds(
    tmp_path, monkeypatch
):
    """One startup reconciliation backfills all images, one job at a time."""
    image_root = _make_curation_root(tmp_path, monkeypatch)
    names = ["a.jpg", "b.jpg", "c.jpg"]
    built = []
    for name in names:
        _add_real_image(image_root, name, size=(600, 300))

    ensure = media.ensure_derivatives

    def track_build(path, **kwargs):
        created = ensure(path, **kwargs)
        if created:
            built.append(path.name)
        return created

    monkeypatch.setattr(media, "ensure_derivatives", track_build)
    async with _running_intake() as intake:
        await intake.idle()
        assert sorted(built) == names
        assert all(media.derivative_path(name, 480).exists() for name in names)
        intake.request_reconcile()
        await intake.idle()
        assert sorted(built) == names


def test_derivative_regenerated_when_source_replaced(tmp_path, monkeypatch):
    from PIL import Image

    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg", size=(2000, 1000))
    source = image_root / "a.jpg"
    media.ensure_derivatives(source)
    old_token = media.version_token(source)
    old_url = media.derivative_url("a.jpg", 480)

    Image.new("RGB", (1000, 1000), (1, 2, 3)).save(source)
    stat = source.stat()
    os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))

    assert media.version_token(source) != old_token
    # Stale derivative is not offered while the new one is missing.
    assert media.derivative_url("a.jpg", 480) == media.placeholder_url()
    assert media.ensure_derivatives(source) is True
    assert _derived_size("a.jpg", 480) == (480, 480)
    assert _derived_size("a.jpg", 1600) == (1000, 1000)
    # The replacement is too narrow for the large size the old source had.
    assert not media.derivative_path("a.jpg", 2560).exists()
    assert media.derivative_url("a.jpg", 480) != old_url


def test_soft_delete_removes_derivatives_and_purges(
    authed_client, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg")
    media.ensure_derivatives(image_root / "a.jpg")
    calls = []
    _configure_purge(monkeypatch, calls)

    response = authed_client.post("/admin/delete/a.jpg")
    assert response.status_code == 200
    assert not media.derivative_path("a.jpg", 480).exists()
    assert not media.derivative_path("a.jpg", 1600).exists()
    assert not media.derivative_path("a.jpg", 2560).exists()
    assert (image_root / ".trash" / "a.jpg").is_file()
    media.flush_purges()
    assert len(calls) == 1
    assert calls[0][1]["json"] == {"tags": [media.cache_tag("a.jpg"), media.PAGES_TAG]}


def test_corrupt_image_falls_back_to_placeholder(client, tmp_path, monkeypatch, caplog):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "bad.jpg")
    (image_root / "bad.jpg").write_bytes(b"not an image")

    with caplog.at_level("WARNING", logger="app.media"):
        assert media.ensure_derivatives(image_root / "bad.jpg") is True
        # The failure is remembered, so later scans do not reopen the file.
        assert media.ensure_derivatives(image_root / "bad.jpg") is False
    assert caplog.text.count("No derivatives for bad.jpg") == 1
    assert not media.derivative_path("bad.jpg", 480).exists()
    assert media.derivative_url("bad.jpg", 480) == media.placeholder_url()
    assert client.get("/").status_code == 200


@pytest.mark.parametrize("name", ["anim.gif", "anim.webp"])
def test_animation_uses_first_frame_only(client, tmp_path, monkeypatch, name):
    from PIL import Image

    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, name)
    frames = [Image.new("RGB", (600, 600), color) for color in ("red", "blue")]
    frames[0].save(
        image_root / name, save_all=True, append_images=frames[1:], duration=50
    )

    media.ensure_derivatives(image_root / name)
    assert client.get(media.public_url(name)).status_code == 404
    for width in (480, 1200, 1600):
        assert client.get(media.derivative_url(name, width)).status_code == 200
        with Image.open(media.derivative_path(name, width)) as still:
            assert not getattr(still, "is_animated", False)
            assert still.getpixel((0, 0))[0] > 240


def test_concurrent_derivative_builds_do_not_corrupt(tmp_path, monkeypatch, caplog):
    """An upload and the watcher backfill can build the same image at once."""
    from concurrent.futures import ThreadPoolExecutor

    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg", size=(2000, 1000))
    source = image_root / "a.jpg"

    with (
        caplog.at_level("WARNING", logger="app.media"),
        ThreadPoolExecutor(max_workers=4) as pool,
    ):
        for _ in range(10):
            media.remove_derivatives("a.jpg")
            jobs = [
                pool.submit(media.ensure_derivatives, source, force=forced)
                for forced in (True, False, True, False)
            ]
            assert all(isinstance(job.result(), bool) for job in jobs)
            assert _derived_size("a.jpg", 480) == (480, 240)
            assert _derived_size("a.jpg", 1600) == (1600, 800)
    assert "No derivatives" not in caplog.text
    assert not list((image_root / ".derived").glob(".*.tmp"))


def test_multi_picture_jpeg_is_not_treated_as_animated(tmp_path, monkeypatch):
    from PIL import Image

    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "phone.jpg")
    frames = [Image.new("RGB", (2000, 1000), color) for color in ("red", "blue")]
    frames[0].save(
        image_root / "phone.jpg", format="MPO", save_all=True, append_images=frames[1:]
    )
    with Image.open(image_root / "phone.jpg") as opened:
        assert opened.format == "MPO" and opened.is_animated

    media.ensure_derivatives(image_root / "phone.jpg")
    assert _derived_size("phone.jpg", 480) == (480, 240)
    assert _derived_size("phone.jpg", 1600) == (1600, 800)


def test_unapprove_purges_cdn_by_tag(authed_client, client, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg")
    calls = []
    _configure_purge(monkeypatch, calls)
    media.ensure_derivatives(image_root / "a.jpg")
    social = media.derivative_url("a.jpg", 1200)
    assert client.get(social).status_code == 200

    response = authed_client.post("/admin/unapprove/a.jpg")
    assert response.status_code == 200
    assert calls == []  # queued: the image and the pages go in one request
    media.flush_purges()
    assert len(calls) == 1
    url, kwargs = calls[0]
    assert url == "https://api.cloudflare.com/client/v4/zones/zone/purge_cache"
    assert kwargs["headers"] == {"Authorization": "Bearer token"}
    assert kwargs["json"] == {"tags": [media.cache_tag("a.jpg"), media.PAGES_TAG]}
    assert kwargs["timeout"] == 10.0
    assert client.get(social).status_code == 404


@pytest.mark.parametrize("withdrawn", ["a.jpg", "other.jpg"])
def test_versioned_image_checked_before_unapprove_spans_both_purges(
    authed_client, tmp_path, monkeypatch, withdrawn
):
    authed_client.portal.call(app.state.intake.idle)
    root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(root, "a.jpg")
    _add_real_image(root, "other.jpg")
    media.ensure_derivatives(root / "a.jpg")
    url = media.derivative_url("a.jpg", 480)
    calls = []
    timers = _configure_purge(monkeypatch, calls)
    allowed = media.PublicImageFiles._allowed

    def delayed_check(self, relative):
        tag = allowed(self, relative)
        assert tag == media.cache_tag("a.jpg")
        # Pause in the worker after authorization, before response headers.
        assert authed_client.post(f"/admin/unapprove/{withdrawn}").is_success
        authed_client.portal.call(app.state.intake.idle)
        timers[0].function()
        timers[1].function()
        assert all(media.cache_tag(withdrawn) in c[1]["json"]["tags"] for c in calls)
        return tag

    with monkeypatch.context() as patch:
        patch.setattr(media.PublicImageFiles, "_allowed", delayed_check)
        response = authed_client.get(url)
    assert response.status_code == 200
    assert len(calls) == len(timers) == 2
    if withdrawn == "a.jpg":
        assert response.headers["cache-control"] == "no-store"
        assert "cache-tag" not in response.headers
        assert authed_client.get(url).status_code == 404
    else:
        assert response.headers["cache-control"] == IMMUTABLE
        assert response.headers["cache-tag"] == media.cache_tag("a.jpg")


def test_versioned_image_deleted_during_send_is_purged_after_body(
    authed_client, tmp_path, monkeypatch
):
    authed_client.portal.call(app.state.intake.idle)
    root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(root, "a.jpg")
    media.ensure_derivatives(root / "a.jpg")
    url = media.derivative_url("a.jpg", 480)
    tag = media.cache_tag("a.jpg")
    calls = []
    timers = _configure_purge(monkeypatch, calls)

    async def stalled_download(scope, receive, send):
        async def delayed_send(message):
            if message["type"] == "http.response.body" and not calls:
                deleted = await asyncio.to_thread(
                    authed_client.post, "/admin/delete/a.jpg"
                )
                assert deleted.is_success
                timers[0].function()
                timers[1].function()
                assert len(calls) == len(timers) == 2
                assert all(tag in c[1]["json"]["tags"] for c in calls)
            await send(message)

        await app(scope, receive, delayed_send)

    response = TestClient(stalled_download).get(url)
    assert response.headers["cache-control"] == IMMUTABLE
    assert response.headers["cache-tag"] == tag
    assert len(timers) == 3
    assert tag in _outstanding(root)
    timers[2].function()
    assert calls[2][1]["json"] == {"tags": [tag]}
    assert authed_client.get(url).status_code == 404


@pytest.mark.parametrize("requeue", ["persisted", "disk_full"])
def test_withdrawal_stays_durable_while_an_older_image_response_drains(
    authed_client, tmp_path, monkeypatch, requeue
):
    authed_client.portal.call(app.state.intake.idle)
    root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(root, "a.jpg")
    media.ensure_derivatives(root / "a.jpg")
    url = media.derivative_url("a.jpg", 480)
    tag = media.cache_tag("a.jpg")
    calls = []
    timers = _configure_purge(monkeypatch, calls)
    journal = {}

    def full_disk(tags):
        raise OSError("disk full")

    async def stalled_download(scope, receive, send):
        async def delayed_send(message):
            if message["type"] == "http.response.body" and not calls:
                deleted = await asyncio.to_thread(
                    authed_client.post, "/admin/delete/a.jpg"
                )
                assert deleted.is_success
                timers[0].function()
                timers[1].function()
                assert len(calls) == 2
                # Both purges were confirmed, but this body can still reach
                # the edge. A forced stop here must leave the ticket to replay.
                journal.update(_outstanding(root))
                if requeue == "disk_full":
                    monkeypatch.setattr(media, "_record_purges", full_disk)
            await send(message)

        await app(scope, receive, delayed_send)

    response = TestClient(stalled_download).get(url)
    assert response.headers["cache-tag"] == tag
    assert set(journal) == {tag}
    assert not media._image_streams
    timers[2].function()
    timers[3].function()
    assert calls[2][1]["json"] == calls[3][1]["json"] == {"tags": [tag]}
    if requeue == "persisted":
        assert not _outstanding(root)
        return
    # The late purge could not be recorded, so the original ticket stays.
    assert _outstanding(root) == journal
    _configure_purge(monkeypatch, calls)
    media.recover_purges()
    media.flush_purges(drain=True)
    assert calls[-1][1]["json"] == {"tags": [tag]}
    assert not _outstanding(root)


def test_response_after_reapproval_does_not_keep_a_withdrawal_ticket(
    client, tmp_path, monkeypatch
):
    root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(root, "a.jpg")
    media.ensure_derivatives(root / "a.jpg")
    url = media.derivative_url("a.jpg", 480)
    tag = media.cache_tag("a.jpg")
    calls = []
    timers = _configure_purge(monkeypatch, calls)
    # Withdraw, then reapprove before the confirming repeat.
    with media.withdrawing(["a.jpg"]):
        pass
    timers[0].function()
    assert tag in _outstanding(root)

    async def streaming_download(scope, receive, send):
        async def delayed_send(message):
            if message["type"] == "http.response.body" and len(calls) == 1:
                await asyncio.to_thread(timers[1].function)
                assert not _outstanding(root)
            await send(message)

        await app(scope, receive, delayed_send)

    response = TestClient(streaming_download).get(url)
    assert response.headers["cache-tag"] == tag
    assert len(calls) == len(timers) == 2
    assert not _outstanding(root)
    assert not media._image_streams


@pytest.mark.parametrize("ack", [{"success": True}, {"success": False}])
def test_late_ack_keeps_record_for_an_unrecorded_late_purge(tmp_path, monkeypatch, ack):
    import httpx

    root = _make_curation_root(tmp_path, monkeypatch)
    tag = media.cache_tag("a.jpg")
    calls = []
    timers = _configure_purge(monkeypatch, calls)
    post = media.httpx.post
    with media.withdrawing(["a.jpg"]):
        pass
    timers[0].function()
    ticket = _outstanding(root)[tag]
    record = media._record_purges

    def full_disk(tags):
        raise OSError("disk full")

    def delayed_ack(url, **kwargs):
        # An older body drains while the repeat is in flight, and its own
        # late purge cannot be recorded.
        monkeypatch.setattr(media, "_record_purges", full_disk)
        media._requeue_image(tag)
        monkeypatch.setattr(media, "_record_purges", record)
        calls.append((url, kwargs))
        return httpx.Response(200, json=ack, request=httpx.Request("POST", url))

    monkeypatch.setattr(media.httpx, "post", delayed_ack)
    timers[1].function()
    # A forced stop here must still leave the withdrawal to replay.
    assert _outstanding(root) == {tag: ticket}
    monkeypatch.setattr(media.httpx, "post", post)
    timers[2].function()
    timers[3].function()
    assert len(calls) == len(timers) == 4
    assert all(c[1]["json"] == {"tags": [tag]} for c in calls)
    assert not _outstanding(root)


def test_unrecorded_late_purge_keeps_the_waiting_repeat_ticket(tmp_path, monkeypatch):
    root = _make_curation_root(tmp_path, monkeypatch)
    tag = media.cache_tag("a.jpg")
    calls = []
    timers = _configure_purge(monkeypatch, calls)
    with media.withdrawing(["a.jpg"]):
        pass
    timers[0].function()  # the ticketed repeat now waits
    ticket = _outstanding(root)[tag]

    def full_disk(tags):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(media, "_record_purges", full_disk)
        media._requeue_image(tag)  # a late body ends; its record can't be saved
    assert _outstanding(root) == {tag: ticket}
    timers[1].function()
    timers[2].function()
    assert len(calls) == len(timers) == 3
    assert not _outstanding(root)


@pytest.mark.asyncio
async def test_disconnected_image_response_still_requeues_its_late_purge(
    tmp_path, monkeypatch
):
    import anyio
    from starlette.responses import Response

    root = _make_curation_root(tmp_path, monkeypatch)
    tag = media.cache_tag("a.jpg")
    calls = []
    timers = _configure_purge(monkeypatch, calls)
    image = Response(
        b"old", headers={"Cache-Tag": tag, "Cache-Control": media.CACHE_IMMUTABLE}
    )
    with anyio.CancelScope() as disconnect:

        async def send(message):
            if message["type"] == "http.response.body":
                with media.withdrawing(["a.jpg"]):
                    pass
                timers[0].function()
                timers[1].function()
                assert tag in _outstanding(root)
                disconnect.cancel()

        await media.CacheTagMiddleware(image)({"type": "http"}, None, send)
    assert not media._image_streams
    assert len(timers) == 3
    timers[2].function()
    timers[3].function()
    assert len(calls) == 4
    assert not _outstanding(root)


@pytest.mark.asyncio
async def test_native_cancellation_keeps_stream_until_requeue_finishes(
    tmp_path, monkeypatch
):
    from starlette.responses import Response

    root = _make_curation_root(tmp_path, monkeypatch)
    tag = media.cache_tag("a.jpg")
    calls = []
    timers = _configure_purge(monkeypatch, calls)
    image = Response(
        b"old", headers={"Cache-Tag": tag, "Cache-Control": media.CACHE_IMMUTABLE}
    )
    started = threading.Event()
    release = threading.Event()
    requeue = media._requeue_image

    def blocked_requeue(value):
        started.set()
        assert release.wait(5)
        requeue(value)

    monkeypatch.setattr(media, "_requeue_image", blocked_requeue)

    async def send(message):
        if message["type"] == "http.response.body":
            with media.withdrawing(["a.jpg"]):
                pass
            timers[0].function()
            timers[1].function()
            assert tag in _outstanding(root)

    request = asyncio.create_task(
        media.CacheTagMiddleware(image)({"type": "http"}, None, send)
    )
    assert await asyncio.to_thread(started.wait, 5)
    request.cancel()
    with pytest.raises(asyncio.CancelledError):
        await request

    # The worker still owns the stream registration, so an acknowledgement
    # cannot clear the old ticket before the replacement purge is queued.
    assert tag in media._image_streams
    assert tag in _outstanding(root)

    release.set()
    for _ in range(100):
        if not media._image_streams:
            break
        await asyncio.sleep(0.01)
    assert not media._image_streams
    assert len(timers) == 3
    timers[2].function()
    timers[3].function()
    assert len(calls) == 4
    assert not _outstanding(root)


def test_unconfirmed_purge_without_a_ticket_is_retried(monkeypatch):
    import httpx

    calls = []
    timers = _configure_purge(monkeypatch, calls)
    post = media.httpx.post
    refused = []

    def unconfirmed(url, **kwargs):
        refused.append(kwargs["json"])
        return httpx.Response(
            200, json={"success": False}, request=httpx.Request("POST", url)
        )

    monkeypatch.setattr(media.httpx, "post", unconfirmed)
    media.purge_public("a.jpg")  # e.g. a late purge whose journal write failed
    timers[0].function()
    timers[1].function()
    tag = media.cache_tag("a.jpg")
    assert refused == [{"tags": [tag]}] * 2
    assert len(timers) == 3
    monkeypatch.setattr(media.httpx, "post", post)
    timers[2].function()
    assert calls[0][1]["json"] == {"tags": [tag]}
    assert len(timers) == 3


@pytest.mark.parametrize("failure", ["http_500", "timeout"])
def test_purge_failure_does_not_fail_admin_action(
    authed_client, tmp_path, monkeypatch, caplog, failure
):
    import httpx

    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg")
    calls = []
    if failure == "timeout":
        _configure_purge(monkeypatch, calls, error=httpx.ReadTimeout("slow"))
    else:
        _configure_purge(monkeypatch, calls, status_code=500)

    with caplog.at_level("WARNING", logger="app.media"):
        response = authed_client.post("/admin/unapprove/a.jpg")
        media.flush_purges()
    assert response.status_code == 200
    assert len(calls) == 1
    assert "CDN purge failed for a.jpg, public pages" in caplog.text
    assert json.loads((image_root / "a.json").read_text())["status"] == "pending"


def test_purge_skipped_when_cloudflare_unconfigured(
    authed_client, tmp_path, monkeypatch
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg")
    calls = []
    _configure_purge(monkeypatch, calls)
    monkeypatch.setattr(gallery_app.config, "CLOUDFLARE_ZONE_ID", "")

    assert authed_client.post("/admin/unapprove/a.jpg").status_code == 200
    media.flush_purges()
    assert calls == []
    assert not (image_root / ".curation" / "pending-purges.json").exists()


# Public pages: edge cache headers and purge
# ---------------------------------------------------------------------------


def _record_page_purges(monkeypatch):
    purges = []
    monkeypatch.setattr(media, "purge_pages", lambda: purges.append(True))
    return purges


def test_public_pages_are_edge_cacheable_under_one_tag(client, tmp_path, monkeypatch):
    _curation_fixture(tmp_path, monkeypatch)
    _configure_purge(monkeypatch, [])
    for path in (
        "/",
        "/collections",
        "/collections/flora",
        "/artwork/a.jpg",
        "/artwork/a.jpg?from=flora",
        "/join",
        "/sitemap.xml",
        "/llms.txt",
    ):
        response = client.get(path)
        assert response.status_code == 200, path
        assert (
            response.headers["cache-control"] == "public, max-age=0, s-maxage=604800"
        ), path
        assert response.headers["cache-tag"] == media.PAGES_TAG, path


@pytest.mark.parametrize("path", ["/", "/sitemap.xml", "/llms.txt"])
def test_render_spanning_both_purges_is_not_cacheable(
    authed_client, tmp_path, monkeypatch, path
):
    from concurrent.futures import ThreadPoolExecutor

    authed_client.portal.call(app.state.intake.idle)
    root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(root, "withdrawn.jpg")
    calls = []
    timers = _configure_purge(monkeypatch, calls)
    read = gallery_app.sidecars.get_artwork_files
    captured = threading.Event()
    release = threading.Event()

    def slow_read(**kwargs):
        rows = read(**kwargs)
        if not captured.is_set():
            captured.set()
            assert release.wait(10)
        return rows

    monkeypatch.setattr(gallery_app.sidecars, "get_artwork_files", slow_read)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(authed_client.get, path)
        try:
            assert captured.wait(5)
            assert authed_client.post("/admin/unapprove/withdrawn.jpg").is_success
            timers[0].function()
            timers[1].function()
            assert len(calls) == 2
        finally:
            release.set()
        stale = future.result()

    assert "withdrawn.jpg" in stale.text
    assert stale.headers["cache-control"] == "no-store"
    assert "cache-tag" not in stale.headers
    # Intake purges pages again once it has processed the unapproved image.
    authed_client.portal.call(app.state.intake.idle)
    fresh = authed_client.get(path)
    assert "withdrawn.jpg" not in fresh.text
    assert fresh.headers["cache-tag"] == media.PAGES_TAG


@pytest.mark.asyncio
async def test_page_sent_across_a_change_is_purged_after_the_body(monkeypatch):
    from starlette.responses import Response

    calls = []
    timers = _configure_purge(monkeypatch, calls)

    async def send(message):
        if message["type"] == "http.response.body":
            # Headers are already committed. Simulate a stalled final send.
            media.purge_pages()
            timers[0].function()
            timers[1].function()
            assert len(timers) == 2

    page = Response("old", headers=media.page_headers())
    await media.CacheTagMiddleware(page)({"type": "http"}, None, send)
    timers[2].function()
    assert calls[2][1]["json"] == {"tags": [media.PAGES_TAG]}


def test_public_pages_leave_the_edge_soon_without_purge(client, tmp_path, monkeypatch):
    _curation_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(gallery_app.config, "CLOUDFLARE_API_TOKEN", "")
    response = client.get("/")
    assert response.headers["cache-control"] == "public, max-age=0, s-maxage=300"
    assert response.headers["cache-tag"] == media.PAGES_TAG


def test_admin_and_missing_pages_are_not_edge_cacheable(
    authed_client, client, tmp_path, monkeypatch
):
    _curation_fixture(tmp_path, monkeypatch)
    _configure_purge(monkeypatch, [])
    for response in (
        authed_client.get("/admin"),
        authed_client.get("/admin/api/new-files"),
        client.get("/admin", headers={"Authorization": ""}),
    ):
        assert response.headers["cache-control"] == "no-store"
        assert "cache-tag" not in response.headers
    missing = client.get("/artwork/hidden.jpg")
    assert missing.status_code == 404
    assert "cache-tag" not in missing.headers
    assert "s-maxage" not in missing.headers.get("cache-control", "")


@pytest.mark.parametrize(
    "method_path_body",
    [
        ("/admin/metadata/new.jpg", {"data": {"title": "T", "action": "save"}}),
        ("/admin/unapprove/a.jpg", {}),
        ("/admin/delete/a.jpg", {}),
        (
            "/admin/api/collections",
            {"json": {"action": "create", "collection": {"id": "x", "title": "X"}}},
        ),
        (
            "/admin/api/collections",
            {"json": {"action": "update", "collection": {"id": "flora", "title": "F"}}},
        ),
        (
            "/admin/api/series",
            {"json": {"action": "delete", "series": {"id": "orchid-edits"}}},
        ),
        ("/admin/reconcile", {}),
    ],
    ids=lambda case: f"{case[0]} {next(iter(case[1].get('json', {}).values()), '')}",
)
def test_committed_admin_changes_purge_public_pages(
    authed_client, tmp_path, monkeypatch, method_path_body
):
    image_root = _curation_fixture(tmp_path, monkeypatch)
    _add_image(image_root, "new.jpg", status="pending")
    # Leave only the request's own purge: intake work purges on its own.
    monkeypatch.setattr(gallery_app.watcher, "_process_file", lambda name: None)
    purges = _record_page_purges(monkeypatch)

    path, body = method_path_body
    response = authed_client.post(path, follow_redirects=False, **body)
    assert response.status_code < 400
    assert purges


def test_read_only_requests_do_not_purge_public_pages(
    authed_client, client, tmp_path, monkeypatch
):
    _curation_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(gallery_app.watcher, "_process_file", lambda name: None)
    purges = _record_page_purges(monkeypatch)
    for response in (
        client.get("/"),
        client.get("/artwork/a.jpg"),
        client.get("/sitemap.xml"),
        client.get("/llms.txt"),
        authed_client.get("/admin"),
        authed_client.get("/admin/api/collections"),
    ):
        assert response.status_code == 200
    assert purges == []


def test_startup_purges_public_pages(tmp_path, monkeypatch):
    _make_curation_root(tmp_path, monkeypatch)
    gallery_app.curation.ensure_registries()
    purges = _record_page_purges(monkeypatch)
    with TestClient(gallery_app.create_app()):
        assert purges == [True]


def test_intake_purges_pages_when_it_builds_previews(tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg", status="pending")
    purges = _record_page_purges(monkeypatch)

    gallery_app.watcher._process_file("a.jpg")
    assert purges == [True]
    gallery_app.watcher._process_file("a.jpg")  # previews are fresh: nothing new
    assert purges == [True]


@pytest.mark.parametrize("status, purged", [("approved", True), ("pending", False)])
def test_intake_purges_pages_when_ai_fills_a_public_work(
    tmp_path, monkeypatch, status, purged
):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg", status=status)
    media.ensure_derivatives(image_root / "a.jpg")
    ai = gallery_app.ai_metadata
    monkeypatch.setattr(ai, "_auto_retry_due", lambda path, data: True)
    monkeypatch.setattr(
        ai, "_populate_missing_metadata", lambda path, data: {**data, "caption": "x"}
    )
    monkeypatch.setattr(ai, "_has_missing_ai_fields", lambda data: False)
    purges = _record_page_purges(monkeypatch)

    gallery_app.watcher._process_file("a.jpg")
    assert bool(purges) is purged


def _outstanding(root):
    path = root / ".curation" / "pending-purges.json"
    return json.loads(path.read_text()) if path.exists() else {}


def test_forced_exit_replays_shared_image_purges_at_startup(tmp_path, monkeypatch):
    import subprocess
    import sys

    root = _make_curation_root(tmp_path, monkeypatch)
    for name in ("shared.jpg", "shared.png"):
        _add_real_image(root, name, size=(32, 32))
    # Stop before the batch timer, skipping lifespan shutdown and atexit.
    code = """
import os
from fastapi.testclient import TestClient
from app import config, factory, media
config.CLOUDFLARE_API_TOKEN = config.CLOUDFLARE_ZONE_ID = "stub"
media.PURGE_SETTLE = 600
media.httpx.post = lambda *args, **kwargs: os._exit(2)
app = factory.create_app()
with TestClient(app) as client:
    client.portal.call(app.state.intake.idle)
    client.auth = ("admin", os.environ["ADMIN_PASSWORD"])
    assert client.post("/admin/unapprove/shared.jpg").is_success
    os._exit(0)
"""
    subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).parent.parent,
        env={
            **os.environ,
            "IMAGES_DIR": str(root),
            "ADMIN_USERNAME": "admin",
            "ADMIN_PASSWORD": "testpass",
            "MY_OPENAI_API_KEY": "",
        },
        check=True,
        timeout=30,
    )
    tags = {media.cache_tag(name) for name in ("shared.jpg", "shared.png")}
    assert set(_outstanding(root)) == tags
    calls = []
    timers = _configure_purge(monkeypatch, calls)
    restarted = gallery_app.create_app()
    with TestClient(restarted) as client:
        client.portal.call(restarted.state.intake.idle)
        assert calls == []
        timers[0].function()
        assert set(_outstanding(root)) == tags  # repeat still due
        timers[1].function()
        assert not _outstanding(root)
    assert [set(kwargs["json"]["tags"]) for _, kwargs in calls] == [
        tags | {media.PAGES_TAG}
    ] * 2


@pytest.mark.parametrize("action", ["delete", "unapprove", "upload", "import-path"])
def test_withdrawal_requires_durable_intent_before_commit(
    authed_client, tmp_path, monkeypatch, action
):
    authed_client.portal.call(app.state.intake.idle)
    root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(root, "a.jpg", size=(32, 32))
    _configure_purge(monkeypatch, [])
    original = gallery_app.sidecars._atomic_write_json

    def full_disk(path, data, **kwargs):
        if path.name == "pending-purges.json":
            assert media._is_approved("a.jpg")
            raise OSError("disk full")
        original(path, data, **kwargs)

    monkeypatch.setattr(gallery_app.sidecars, "_atomic_write_json", full_disk)
    pending = b'{"status":"pending"}'
    if action == "upload":
        response = authed_client.post(
            "/admin/upload", files={"files": ("a.json", pending)}
        )
    elif action == "import-path":
        imports = tmp_path / "imports"
        imports.mkdir()
        monkeypatch.setattr(config, "IMPORT_ROOT", imports)
        (imports / "a.json").write_bytes(pending)
        response = authed_client.post("/admin/import-path", data={"path": "a.json"})
    else:
        response = authed_client.post(f"/admin/{action}/a.jpg")
    if action in {"upload", "import-path"}:
        assert response.json()["skipped"] == ["a.json"]
    else:
        assert response.status_code == 503
    assert media._is_approved("a.jpg")


@pytest.mark.parametrize("answer", [{"success": False}, {}, None])
def test_unconfirmed_purge_survives_until_success(
    authed_client, tmp_path, monkeypatch, answer
):
    import httpx

    authed_client.portal.call(app.state.intake.idle)
    root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(root, "a.jpg", size=(32, 32))
    calls = []
    timers = _configure_purge(monkeypatch, calls)
    post = media.httpx.post

    def unconfirmed(url, **kwargs):
        return httpx.Response(200, json=answer, request=httpx.Request("POST", url))

    monkeypatch.setattr(media.httpx, "post", unconfirmed)
    assert authed_client.post("/admin/delete/a.jpg").is_success
    timers[0].function()
    timers[1].function()
    tag = media.cache_tag("a.jpg")
    assert tag in _outstanding(root)
    monkeypatch.setattr(media.httpx, "post", post)
    timers[2].function()
    assert calls[0][1]["json"] == {"tags": [tag]}
    assert not _outstanding(root)


def test_failed_shutdown_purge_survives_disabled_cdn_until_recovery(
    authed_client, tmp_path, monkeypatch
):
    authed_client.portal.call(app.state.intake.idle)
    root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(root, "a.jpg", size=(32, 32))
    failed = []
    _configure_purge(monkeypatch, failed, status_code=503)
    assert authed_client.post("/admin/delete/a.jpg").is_success
    media.flush_purges(drain=True)
    assert len(failed) == 1
    ticket = _outstanding(root)
    assert set(ticket) == {media.cache_tag("a.jpg")}

    calls = []
    timers = _configure_purge(monkeypatch, calls)
    with monkeypatch.context() as patch:
        patch.setattr(config, "CLOUDFLARE_API_TOKEN", "")
        media.recover_purges()
        assert not timers
        assert _outstanding(root) == ticket

    media.recover_purges()
    media.flush_purges(drain=True)
    assert calls[0][1]["json"] == {"tags": list(ticket)}
    assert not _outstanding(root)


def test_damaged_purge_journal_is_not_overwritten(tmp_path, monkeypatch, caplog):
    root = _make_curation_root(tmp_path, monkeypatch)
    _configure_purge(monkeypatch, [])
    path = root / ".curation" / "pending-purges.json"
    path.parent.mkdir()
    path.write_text('{"bogus": "tag"}')
    media.recover_purges()
    assert "Cannot recover image purges" in caplog.text
    with pytest.raises(media.PurgeUnavailable), media.withdrawing(["a.jpg"]):
        pytest.fail("Withdrawal must not proceed without a durable record")
    assert path.read_text() == '{"bogus": "tag"}'


def test_old_purge_ack_does_not_clear_new_withdrawal(
    authed_client, tmp_path, monkeypatch
):
    authed_client.portal.call(app.state.intake.idle)
    root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(root, "a.jpg", size=(32, 32))
    calls = []
    timers = _configure_purge(monkeypatch, calls)
    assert authed_client.post("/admin/unapprove/a.jpg").is_success
    authed_client.portal.call(app.state.intake.idle)
    timers[0].function()
    previous = _outstanding(root)
    post = media.httpx.post

    def overlapping_post(url, **kwargs):
        assert authed_client.post("/admin/delete/a.jpg").is_success
        return post(url, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(media.httpx, "post", overlapping_post)
        timers[1].function()
    assert _outstanding(root) != previous
    assert media.cache_tag("a.jpg") in _outstanding(root)
    media.flush_purges(drain=True)
    assert not _outstanding(root)


def test_purges_share_one_request_and_keep_their_distance(monkeypatch):
    calls = []
    timers = _configure_purge(monkeypatch, calls)

    media.purge_pages()
    media.purge_public("a.jpg")
    media.purge_pages()
    assert calls == []
    assert [timer.interval for timer in timers] == [media.PURGE_SETTLE]
    timers[0].function()
    assert [kwargs["json"] for _, kwargs in calls] == [
        {"tags": [media.cache_tag("a.jpg"), media.PAGES_TAG]}
    ]

    media.purge_pages()  # the next request waits out the rest of the interval
    assert len(calls) == 1 and len(timers) == 2
    assert media.PURGE_INTERVAL - 1 < timers[1].interval <= media.PURGE_INTERVAL
    media.flush_purges()
    assert len(calls) == 2


def test_each_purge_is_repeated_once(monkeypatch):
    """A page built before a change can reach the edge after the first purge."""
    calls = []
    timers = _configure_purge(monkeypatch, calls)
    media.purge_pages()
    timers[0].function()
    assert len(timers) == 2  # the repeat is scheduled, an interval later
    assert media.PURGE_INTERVAL - 1 < timers[1].interval <= media.PURGE_INTERVAL
    timers[1].function()
    media.flush_purges()  # nothing is left to send
    assert len(timers) == 2
    assert [kwargs["json"] for _, kwargs in calls] == [{"tags": [media.PAGES_TAG]}] * 2


def test_more_tags_than_one_request_holds_wait_for_the_next(monkeypatch):
    calls = []
    timers = _configure_purge(monkeypatch, calls)
    for number in range(media.PURGE_BATCH + 5):
        media.purge_public(f"{number}.jpg")

    media.flush_purges()
    assert [len(kwargs["json"]["tags"]) for _, kwargs in calls] == [media.PURGE_BATCH]
    assert len(timers) == 2  # the rest is scheduled, an interval later
    media.flush_purges()
    media.flush_purges()
    media.flush_purges()
    sent = [kwargs["json"]["tags"] for _, kwargs in calls]
    assert all(len(tags) <= media.PURGE_BATCH for tags in sent)
    tags = [tag for batch in sent for tag in batch]
    assert len(set(sent[0] + sent[1])) == media.PURGE_BATCH + 5  # new tags go first
    assert all(tags.count(tag) == 2 for tag in tags)


def test_shutdown_drains_every_queued_batch_until_one_fails(monkeypatch):
    import httpx

    calls = []
    timers = _configure_purge(monkeypatch, calls)
    for number in range(2 * media.PURGE_BATCH + 5):
        media.purge_public(f"{number}.jpg")
    media.flush_purges(drain=True)
    assert [len(kwargs["json"]["tags"]) for _, kwargs in calls] == [100, 100, 5]
    assert len(timers) == 1  # nothing is left to a timer that dies with the process

    failed = []
    _configure_purge(monkeypatch, failed, error=httpx.ConnectError("down"))
    for number in range(2 * media.PURGE_BATCH):
        media.purge_public(f"{number}.jpg")
    media.flush_purges(drain=True)
    assert len(failed) == 1  # one timeout at most, however much is queued


def test_purge_journal_is_synced_before_the_withdrawal(tmp_path, monkeypatch):
    root = _make_curation_root(tmp_path, monkeypatch)
    _configure_purge(monkeypatch, [])
    synced = []
    fsync = os.fsync
    monkeypatch.setattr(
        gallery_app.sidecars.os, "fsync", lambda fd: synced.append(fd) or fsync(fd)
    )
    with media.withdrawing(["a.jpg"]):
        assert len(synced) == 2  # the journal file, then its directory
    assert media.cache_tag("a.jpg") in _outstanding(root)

    def failing_sync(fd):
        raise OSError("I/O error")

    monkeypatch.setattr(gallery_app.sidecars.os, "fsync", failing_sync)
    with pytest.raises(media.PurgeUnavailable), media.withdrawing(["b.jpg"]):
        pytest.fail("Withdrawal must not proceed without a synced record")


def test_confirmed_purge_is_not_resent_when_the_journal_fails(tmp_path, monkeypatch):
    root = _make_curation_root(tmp_path, monkeypatch)
    tag = media.cache_tag("a.jpg")
    calls = []
    timers = _configure_purge(monkeypatch, calls)
    with media.withdrawing(["a.jpg"]):
        pass
    timers[0].function()

    def unwritable_journal(batch):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(media, "_confirm_purges", unwritable_journal)
        timers[1].function()
    assert len(calls) == len(timers) == 2  # Cloudflare confirmed: no resend
    assert tag in _outstanding(root)  # left for startup after the repair
    media.recover_purges()
    media.flush_purges(drain=True)
    assert calls[-1][1]["json"] == {"tags": [tag]}
    assert not _outstanding(root)


def test_shutdown_continues_after_journal_confirmation_fails(monkeypatch):
    first = media._Purge("recorded image", "ticket")
    second = media._Purge("unrecorded late image")
    batches = iter(
        [
            {"img-0000000000000000": first},
            {"img-1111111111111111": second},
            {},
        ]
    )
    calls = []
    _configure_purge(monkeypatch, calls)
    monkeypatch.setattr(media, "_take_purge_batch", lambda *, final: next(batches))

    def unwritable_journal(batch):
        raise OSError("disk full")

    monkeypatch.setattr(media, "_confirm_purges", unwritable_journal)
    media.flush_purges(drain=True)

    assert [kwargs["json"] for _, kwargs in calls] == [
        {"tags": ["img-0000000000000000"]},
        {"tags": ["img-1111111111111111"]},
    ]


def test_shutdown_waits_for_a_purge_the_timer_is_still_sending(monkeypatch):
    import httpx

    calls = []
    _configure_purge(monkeypatch, calls)
    sending, finish = threading.Event(), threading.Event()

    def slow_post(url, **kwargs):
        calls.append(kwargs["json"]["tags"])
        sending.set()
        assert finish.wait(5)
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(media.httpx, "post", slow_post)
    media.purge_public("a.jpg")
    timer = threading.Thread(target=media.flush_purges)
    timer.start()
    assert sending.wait(5)

    media.purge_pages()
    shutdown = threading.Thread(target=media.flush_purges, kwargs={"drain": True})
    shutdown.start()
    shutdown.join(0.2)
    assert shutdown.is_alive() and len(calls) == 1  # no second request yet

    finish.set()
    timer.join(5)
    shutdown.join(5)
    assert not shutdown.is_alive()
    image = media.cache_tag("a.jpg")
    assert calls == [[image], [media.PAGES_TAG, image]]  # with the image's repeat


def test_a_command_sends_its_queued_purges_when_it_exits(tmp_path):
    import subprocess
    import sys

    sent = tmp_path / "sent"
    code = """
import sys, httpx
from app import config, media
config.CLOUDFLARE_API_TOKEN = config.CLOUDFLARE_ZONE_ID = "x"
def post(url, **kwargs):
    open(sys.argv[1], "w").write(",".join(kwargs["json"]["tags"]))
    return httpx.Response(200, request=httpx.Request("POST", url))
media.httpx.post = post
media.purge_pages()
"""
    subprocess.run(
        [sys.executable, "-c", code, str(sent)],
        cwd=Path(__file__).parent.parent,
        check=True,
        timeout=30,
    )
    assert sent.read_text() == media.PAGES_TAG


def test_page_purge_does_nothing_without_cloudflare(monkeypatch):
    calls = []
    timers = _configure_purge(monkeypatch, calls)
    monkeypatch.setattr(gallery_app.config, "CLOUDFLARE_API_TOKEN", "")

    media.purge_pages()
    media.flush_purges()
    assert calls == [] and timers == []


def test_shutdown_sends_queued_purges(tmp_path, monkeypatch):
    _make_curation_root(tmp_path, monkeypatch)
    calls = []
    _configure_purge(monkeypatch, calls)
    with TestClient(gallery_app.create_app()):
        assert calls == []
    assert [kwargs["json"] for _, kwargs in calls] == [{"tags": [media.PAGES_TAG]}]


def test_grids_use_thumbnails_and_detail_uses_display(client, tmp_path, monkeypatch):
    image_root = _curation_fixture(tmp_path, monkeypatch)
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        _add_real_image(image_root, name, size=(2000, 1000))
        media.ensure_derivatives(image_root / name)
    for name, slugs in (("a", ["flora"]), ("c", ["flora"])):
        path = image_root / f"{name}.json"
        path.write_text(
            json.dumps({**json.loads(path.read_text()), "collections": slugs})
        )

    def thumb(name):
        return f'<img src="{media.derivative_url(name, 480)}"'

    assert ".480.webp" in thumb("a.jpg")
    gallery = client.get("/").text
    assert all(thumb(name) in gallery for name in ("a.jpg", "b.jpg", "c.jpg"))
    assert media.public_url("a.jpg") not in gallery

    collection = client.get("/collections/flora").text
    assert thumb("c.jpg") in collection  # direct member grid
    assert thumb("b.jpg") in collection  # series strip
    assert thumb("a.jpg") in client.get("/collections").text  # cover

    detail = client.get("/artwork/a.jpg").text
    original = media.public_url("a.jpg")
    assert f'<img src="{media.derivative_url("a.jpg", 1600)}"' in detail
    assert ".1600.webp" in media.derivative_url("a.jpg", 1600)
    srcset = (
        f'{media.derivative_url("a.jpg", 1600)} 1600w, '
        f'{media.derivative_url("a.jpg", 2560)} 2000w'
    )
    assert media.derivative_srcset("a.jpg") == srcset
    # The original is neither linked nor listed as a candidate.
    assert f'srcset="{srcset}" sizes="(max-width: 900px)' in detail
    assert f'data-srcset="{srcset}"' in detail
    assert original not in srcset
    assert original not in detail
    largest = media.derivative_url("a.jpg", 2560)
    assert f'<a href="{largest}"' in detail
    assert f'data-full="{largest}"' in detail
    social = media.derivative_url("a.jpg", 1200)
    assert (
        f'<meta property="og:image" content="https://artazzen.com{social}">' in detail
    )


def test_artwork_zoom_restores_responsive_image(client, tmp_path, monkeypatch):
    from shutil import which

    from playwright.sync_api import expect, sync_playwright

    chrome = which("google-chrome") or which("chromium")
    if not chrome:
        pytest.skip("Requires Chrome or Chromium")
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "zoom.jpg", size=(3200, 1800))
    media.ensure_derivatives(image_root / "zoom.jpg")
    origin = "http://testserver"

    def serve(route):
        if not route.request.url.startswith(origin + "/"):
            return route.abort()
        response = client.get(route.request.url)
        route.fulfill(
            status=response.status_code,
            content_type=response.headers["content-type"],
            body=response.content,
        )

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chrome)
        page = browser.new_page(viewport={"width": 1800, "height": 960})
        page.route("**/*", serve)
        page.goto(origin + "/artwork/zoom.jpg")
        link = page.locator("#artwork-zoom-link")
        image = page.locator("dialog img")
        toggle = page.locator("[data-zoom-toggle]")
        fitted = origin + media.derivative_url("zoom.jpg", 2560)
        assert link.get_attribute("href") == media.largest_url("zoom.jpg")
        link.click()
        expect(image).to_have_js_property("currentSrc", fitted)
        toggle.click()
        expect(toggle).to_have_text("Fit to screen")
        expect(image).to_have_js_property("currentSrc", fitted)
        toggle.click()
        expect(toggle).to_have_text("Full size")
        expect(image).to_have_js_property("currentSrc", fitted)
        toggle.click()
        expect(image).to_have_js_property("currentSrc", fitted)
        page.keyboard.press("Escape")
        link.click()
        expect(image).to_have_js_property("currentSrc", fitted)
        browser.close()


def test_unapproved_collection_cover_falls_back_to_member(tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "member.jpg", collections=["flora"])
    _add_real_image(image_root, "draft.jpg", status="pending", collections=["flora"])
    media.ensure_derivatives(image_root / "member.jpg")
    entry = gallery_app.curation.upsert_collection(
        {"id": "flora", "title": "Flora", "cover": "draft.jpg"}
    )
    assert entry["cover"] == "draft.jpg"

    cover = gallery_app.curation.collection_cover_url(entry)
    assert "member.jpg" in cover
    assert "draft.jpg" not in cover


def test_forced_reimport_with_same_mtime_rebuilds_derivatives(
    authed_client, tmp_path, monkeypatch
):
    from PIL import Image

    image_root = _make_curation_root(tmp_path, monkeypatch)
    import_root = tmp_path / "imports"
    import_root.mkdir()
    monkeypatch.setattr(gallery_app.config, "IMPORT_ROOT", import_root)
    source = import_root / "art.jpg"
    Image.new("RGB", (2000, 1000), (9, 9, 9)).save(source)
    fixed = (1_700_000_000, 1_700_000_000)
    os.utime(source, fixed)

    first = authed_client.post("/admin/import-path", data={"path": "art.jpg"})
    assert first.json()["copied"] == ["art.jpg"]
    authed_client.portal.call(app.state.intake.idle)
    assert _derived_size("art.jpg", 480) == (480, 240)

    Image.new("RGB", (1000, 1000), (200, 9, 9)).save(source)
    os.utime(source, fixed)  # changed bytes, identical mtime
    second = authed_client.post(
        "/admin/import-path?force=true", data={"path": "art.jpg"}
    )
    assert second.json()["copied"] == ["art.jpg"]
    authed_client.portal.call(app.state.intake.idle)
    assert _derived_size("art.jpg", 480) == (480, 480)
    assert _derived_size("art.jpg", 1600) == (1000, 1000)
    assert not media.derivative_path("art.jpg", 2560).exists()

    # Same size and same mtime, different bytes: the immutable URL of the
    # original must still change.
    size = source.stat().st_size
    url_before = media.public_url("art.jpg")
    source.write_bytes(bytes(reversed(source.read_bytes())))
    os.utime(source, fixed)
    time.sleep(0.02)  # let the change time advance past the previous copy
    third = authed_client.post(
        "/admin/import-path?force=true", data={"path": "art.jpg"}
    )
    assert third.json()["copied"] == ["art.jpg"]
    imported = image_root / "art.jpg"
    assert imported.stat().st_size == size
    assert imported.stat().st_mtime == fixed[1]
    assert media.public_url("art.jpg") != url_before


def test_derivatives_apply_exif_orientation(tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    # Stored landscape, EXIF orientation 6: displayed as portrait.
    _add_real_image(image_root, "rot.jpg", size=(2000, 1000), orientation=6)

    media.ensure_derivatives(image_root / "rot.jpg")
    assert _derived_size("rot.jpg", 480) == (480, 960)
    # 1000 px wide once rotated: display at its own width, no large size.
    assert _derived_size("rot.jpg", 1600) == (1000, 2000)
    assert not media.derivative_path("rot.jpg", 2560).exists()

    _add_real_image(image_root, "tall.jpg", size=(1000, 2000), orientation=6)
    media.ensure_derivatives(image_root / "tall.jpg")
    assert _derived_size("tall.jpg", 2560) == (2000, 1000)


def test_urls_percent_encode_filenames(client, tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    name = "APEX-XO-21OCT2025- - 53.JPG"
    _add_real_image(image_root, name)
    media.ensure_derivatives(image_root / name)

    url = media.public_url(name)
    assert url.endswith("/APEX-XO-21OCT2025-%20-%2053.JPG")
    thumb_url = media.derivative_url(name, 480)
    assert " " not in thumb_url
    assert media.admin_url(name) == "/admin/image/APEX-XO-21OCT2025-%20-%2053.JPG"
    assert client.get(url).status_code == 404
    assert client.get(thumb_url).headers["content-type"] == "image/webp"
    stale = client.get(
        f"/images/v0123456789/.derived/{name}.480.webp", follow_redirects=False
    )
    assert stale.headers["location"] == thumb_url


@pytest.mark.parametrize("image_status", ["pending", "hidden"])
def test_artwork_page_requires_approval(client, tmp_path, monkeypatch, image_status):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(image_root, "a.jpg", title="Secret Title", status=image_status)

    response = client.get("/artwork/a.jpg")
    assert response.status_code == 404
    assert "Secret Title" not in response.text


def test_admin_nav_links_upscaler_only_when_configured(authed_client, monkeypatch):
    from app import config as gallery_config

    globals_ = gallery_config.templates.env.globals
    monkeypatch.setitem(globals_, "upscaler_url", "")
    assert "Upscaler" not in authed_client.get("/admin").text

    monkeypatch.setitem(globals_, "upscaler_url", "https://upscaler.example")
    page = authed_client.get("/admin").text
    assert 'href="https://upscaler.example"' in page


# ---------------------------------------------------------------------------
# Join the Collective (/join)
# ---------------------------------------------------------------------------


def test_join_page_without_paylink(client: TestClient, monkeypatch):
    monkeypatch.setattr(config, "FIRE_OPAL_PAYLINK_URL", "")
    monkeypatch.setattr(config, "SUPPORT_LINKS", [])
    response = client.get("/join")
    assert response.status_code == 200
    assert "Fire Opal Lifetime Membership" in response.text
    assert "Membership opens soon." in response.text
    assert "Become a Fire Opal member" not in response.text
    assert "Support the Collective" not in response.text
    assert '<link rel="canonical" href="https://artazzen.com/join">' in response.text


def test_join_page_with_paylink_and_support_links(client: TestClient, monkeypatch):
    monkeypatch.setattr(config, "FIRE_OPAL_PAYLINK_URL", "https://pay.example/fo")
    monkeypatch.setattr(
        config,
        "SUPPORT_LINKS",
        [{"label": "Buy Me a Coffee", "url": "https://buymeacoffee.example/a"}],
    )
    response = client.get("/join")
    assert response.status_code == 200
    assert 'href="https://pay.example/fo"' in response.text
    assert "Membership opens soon." not in response.text
    assert 'href="https://buymeacoffee.example/a"' in response.text
    assert "Buy Me a Coffee" in response.text


_JOIN_DRAFT_COPY = (
    "DRAFT COPY",
    "your name on the Collective",
    "Member pricing or first refusal",
    "Behind-the-scenes notes",
    "Members-only updates",
    "One-time payment of",
    "Early-access pricing is available",
    "first N members",
    "TODO",
)


@pytest.mark.parametrize("paylink", ["", "https://pay.example/fo"])
def test_join_page_has_no_placeholder_copy(tmp_path, monkeypatch, paylink):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "a.jpg", title="First Work")
    monkeypatch.setattr(config, "FIRE_OPAL_PAYLINK_URL", paylink)
    monkeypatch.setattr(
        config,
        "SUPPORT_LINKS",
        [{"label": "Buy Me a Coffee", "url": "https://buymeacoffee.example/a"}],
    )
    with TestClient(app) as c:
        response = c.get("/join")
    assert response.status_code == 200
    for draft in _JOIN_DRAFT_COPY:
        assert draft not in response.text
    main = re.search(r'<main class="join-page">(.*?)</main>', response.text, re.DOTALL)
    assert main is not None
    visible = unescape(re.sub(r"<[^>]+>", " ", main.group(1)))
    assert "Founding members are first in line for" in visible
    assert "[" not in visible
    assert "]" not in visible
    description = re.search(
        r'<meta name="description" content="([^"]*)"', response.text
    )
    assert description is not None
    assert "[" not in description.group(1)
    assert "]" not in description.group(1)
    assert description.group(1).endswith(".")
    assert ("Checkout is handled securely" in visible) is bool(paylink)


def test_collection_cards_offer_a_larger_cover(client, tmp_path, monkeypatch):
    root = _curation_fixture(tmp_path, monkeypatch)
    _add_real_image(root, "a.jpg", collections=["flora"])
    media.ensure_derivatives(root / "a.jpg")
    page = client.get("/collections").text
    srcset = re.search(r'srcset="([^"]+)"', page).group(1)
    assert " 480w, " in srcset
    assert srcset.endswith(" 1600w")
    entry = {"id": "empty-collection"}
    assert gallery_app.curation.collection_cover(entry) == {
        "cover_url": "",
        "cover_srcset": "",
    }


@pytest.mark.parametrize("damaged, remaining", [(1600, 480), (480, 1600)])
def test_collection_covers_only_offer_fresh_candidates(
    client, tmp_path, monkeypatch, damaged, remaining
):
    root = _make_curation_root(tmp_path, monkeypatch)
    _add_real_image(root, "cover.jpg", size=(800, 400))
    media.ensure_derivatives(root / "cover.jpg")
    gallery_app.curation.upsert_collection(
        {"id": "flora", "title": "Flora", "cover": "cover.jpg"}
    )
    media.derivative_path("cover.jpg", damaged).write_bytes(b"broken")
    page = client.get("/collections").text
    url = media.derivative_url("cover.jpg", remaining)
    assert f'src="{url}"' in page
    assert f'srcset="{url} {min(remaining, 800)}w"' in page

    media.derivative_path("cover.jpg", remaining).unlink()
    page = client.get("/collections").text
    assert f'src="{media.placeholder_url()}"' in page
    assert "srcset=" not in page


def test_join_feature_uses_configured_artwork(tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "a.jpg", title="First Work")
    _add_image(image_root, "b#featured.jpg", title="Chosen Work")
    monkeypatch.setattr(gallery_app.config, "JOIN_FEATURE_IMAGE", "b#featured.jpg")
    with TestClient(app) as c:
        page = c.get("/join").text
    assert '/artwork/b%23featured.jpg"' in page
    assert "Chosen Work, from the gallery" in page
    assert "/artwork/a.jpg" not in page


def test_join_feature_falls_back_to_first_approved(tmp_path, monkeypatch):
    image_root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(image_root, "a.jpg", title="First Work")
    _add_image(image_root, "hidden.jpg", title="Secret Work", status="pending")
    for wanted in ("", "missing.jpg", "hidden.jpg"):
        monkeypatch.setattr(gallery_app.config, "JOIN_FEATURE_IMAGE", wanted)
        with TestClient(app) as c:
            page = c.get("/join").text
        assert '/artwork/a.jpg"' in page
        assert "Secret Work" not in page


def test_join_page_without_artwork(tmp_path, monkeypatch):
    _make_curation_root(tmp_path, monkeypatch)
    with TestClient(app) as c:
        response = c.get("/join")
    assert response.status_code == 200
    assert "join-feature" not in response.text


def test_join_linked_from_public_nav_and_footer_not_admin(
    client: TestClient, authed_client: TestClient
):
    page = client.get("/").text
    assert page.count('/join"') == 2  # header nav + footer
    assert '/join"' not in authed_client.get("/admin").text


def test_join_in_sitemap(client: TestClient):
    assert "<loc>https://artazzen.com/join</loc>" in client.get("/sitemap.xml").text


def test_https_url_rejects_other_schemes():
    assert config._https_url(" https://pay.example/x ", "X") == "https://pay.example/x"
    assert config._https_url("javascript:alert(1)", "X") == ""
    assert config._https_url("http://pay.example/x", "X") == ""
    assert config._https_url("https://", "X") == ""
    assert config._https_url("https:///missing-host", "X") == ""
    assert config._https_url("", "X") == ""


def test_parse_support_links():
    links = config._parse_support_links(
        "Buy Me a Coffee|https://bmc.example/a; GitHub Sponsors | https://gh.example/s;"
        " bad entry; Evil|javascript:alert(1)"
    )
    assert links == [
        {"label": "Buy Me a Coffee", "url": "https://bmc.example/a"},
        {"label": "GitHub Sponsors", "url": "https://gh.example/s"},
    ]
    assert config._parse_support_links("") == []


# ---------------------------------------------------------------------------
# AI requests: event loop (#249), review page (#250), timeouts and retries (#251)
# ---------------------------------------------------------------------------


async def test_regenerate_does_not_block_event_loop(monkeypatch, tmp_path):
    """A slow OpenAI request must not stall other requests (#249)."""
    import threading

    import httpx

    image_root = tmp_path / "images"
    image_root.mkdir()
    _write_regen_sidecar(image_root)
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setenv("ADMIN_PASSWORD", "testpass")
    started = threading.Event()
    release = threading.Event()
    released_by_test = []

    def slow_request(_path, _meta, _fields):
        started.set()
        # On the event loop this blocks the test itself, so the wait can only
        # end by timing out; off the loop the test releases it.
        released_by_test.append(release.wait(timeout=5))
        return {
            "title": "AI Title",
            "details": {"status": "success", "attempted_at": time.time()},
        }

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_request_openai_metadata", slow_request
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as ac:
        regen = asyncio.create_task(
            ac.post(
                "/admin/ai/regenerate",
                json={
                    "images": ["regen_test.jpg"],
                    "fields": ["caption"],
                    "preview": True,
                },
                headers=_basic_auth_header(),
            )
        )
        try:
            for _ in range(200):
                if started.is_set():
                    break
                await asyncio.sleep(0.01)
            assert started.is_set()

            gallery = await asyncio.wait_for(ac.get("/"), timeout=5)
            assert gallery.status_code == 200
            assert not release.is_set()
        finally:
            release.set()
        response = await regen
    assert released_by_test == [True]
    assert response.status_code == 200
    assert response.json()["updated"][0]["metadata"]["caption"] == ""


def test_review_page_does_not_call_openai(monkeypatch, tmp_path):
    """Loading the review page never sends an AI request (#250)."""

    monkeypatch.setenv("ADMIN_PASSWORD", "testpass")
    image_root = tmp_path / "images"
    image_root.mkdir()
    (image_root / "blank.jpg").touch()
    (image_root / "blank.json").write_text(
        json.dumps({"title": "", "description": "", "status": "pending"})
    )
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    calls = []

    def failing_request(_path, _meta, _fields):
        calls.append(1)
        return {"details": {"status": "error_http", "attempted_at": time.time()}}

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_request_openai_metadata", failing_request
    )

    # A client without lifespan isolates the GETs from the startup reconcile.
    authed_client = TestClient(app)
    try:
        authed_client.headers.update(_basic_auth_header())
        for _ in range(3):
            response = authed_client.get("/admin/review/blank.jpg")
            assert response.status_code == 200
    finally:
        authed_client.close()
    assert calls == []
    assert 'data-field="title"' in response.text


@pytest.mark.parametrize(
    ("model", "effort", "tokens", "expected"),
    [
        ("gpt-6-luna", "low", 4000, 30.0),
        ("gpt-6-luna", "high", 8000, 120.0),
        ("gpt-6-luna", "max", 14000, 300.0),
        ("gpt-4o", "max", 4000, 30.0),
    ],
)
def test_openai_timeout_scales_with_effort_and_tokens(
    monkeypatch, model, effort, tokens, expected
):
    """The read timeout grows with effort and token limit, capped (#251)."""
    monkeypatch.setattr(gallery_app.config, "OPENAI_TIMEOUT_SECONDS", 30.0)
    cfg = {"model": model, "reasoning_effort": effort, "max_output_tokens": tokens}
    assert gallery_app.config._openai_timeout_seconds(cfg) == expected


def test_openai_timeout_keeps_operator_value_above_ceiling(monkeypatch):
    monkeypatch.setattr(gallery_app.config, "OPENAI_TIMEOUT_SECONDS", 400.0)
    cfg = {"model": "gpt-6-luna", "reasoning_effort": "max", "max_output_tokens": 14000}
    assert gallery_app.config._openai_timeout_seconds(cfg) == 400.0


def test_request_timeout_is_reported_as_error_timeout(monkeypatch, tmp_path):
    """A timeout gets its own status and records the settings used (#251)."""
    seen_timeouts = []

    class TimingOutClient:
        def __init__(self, **kwargs):
            seen_timeouts.append((kwargs["timeout"].connect, kwargs["timeout"].read))

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def post(self, *_args, **_kwargs):
            request = gallery_app.httpx.Request(
                "POST", "https://api.openai.com/v1/responses"
            )
            raise gallery_app.httpx.ReadTimeout("slow", request=request)

    monkeypatch.setattr(gallery_app.config, "OPENAI_TIMEOUT_SECONDS", 30.0)
    monkeypatch.setattr(
        gallery_app.config,
        "runtime_ai_config",
        {"model": "gpt-6-luna", "reasoning_effort": "high", "max_output_tokens": 8000},
    )
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_prepare_image_for_openai",
        lambda _path: "data:image/jpeg;base64,eA==",
    )
    monkeypatch.setattr(gallery_app.httpx, "Client", TimingOutClient)

    result = gallery_app._request_openai_metadata(tmp_path / "x.jpg", {}, ["title"])
    details = result["details"]

    assert seen_timeouts == [(30.0, 120.0)]
    assert details["status"] == "error_timeout"
    assert "120 s" in details["error"]
    assert details["request_settings"] == {
        "model": "gpt-6-luna",
        "reasoning_effort": "high",
        "max_output_tokens": 8000,
    }


@pytest.mark.parametrize("failure", ["error_timeout", "error_incomplete"])
def test_watcher_waits_for_new_settings_after_settings_bound_failure(
    monkeypatch, tmp_path, failure
):
    """No unchanged retry after a timeout or incomplete reply (#251)."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    image_path = image_root / "stuck.jpg"
    image_path.touch()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.config,
        "runtime_ai_config",
        {"model": "gpt-6-luna", "reasoning_effort": "high", "max_output_tokens": 8000},
    )
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    calls = []

    def failing_request(_path, _meta, _fields):
        calls.append(1)
        ai_cfg = gallery_app.config._get_ai_config()
        stale = time.time() - gallery_app.config.AI_RETRY_DELAY_SECONDS - 1
        return {
            "title": "",
            "description": "",
            "details": {
                "status": failure,
                "attempted_at": stale,
                "request_settings": gallery_app.ai_metadata._request_settings(ai_cfg),
            },
        }

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_request_openai_metadata", failing_request
    )

    gallery_app.watcher._process_file(image_path.name)
    _age_auto_retry_state(image_path)
    gallery_app.watcher._process_file(image_path.name)
    assert len(calls) == 1

    stored = json.loads(image_path.with_suffix(".json").read_text())
    schema = json.loads(gallery_app.config.SCHEMA_PATH.read_text())
    jsonschema.validate(instance=stored, schema=schema)

    # A changed effort is a different request, so the retry budget applies again.
    gallery_app.config.runtime_ai_config["reasoning_effort"] = "low"
    _age_auto_retry_state(image_path)
    gallery_app.watcher._process_file(image_path.name)
    assert len(calls) == 2


def test_watcher_grants_fresh_budget_when_settings_change(monkeypatch, tmp_path):
    """A settings change after an exhausted budget still allows a retry."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    image_path = image_root / "stuck.jpg"
    image_path.touch()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.config, "AI_MAX_RETRIES", 1)
    monkeypatch.setattr(
        gallery_app.config,
        "runtime_ai_config",
        {"model": "gpt-6-luna", "reasoning_effort": "high", "max_output_tokens": 8000},
    )
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    statuses = iter(["error_http", "error_timeout", "error_timeout"])
    calls = []

    def failing_request(_path, _meta, _fields):
        calls.append(1)
        ai_cfg = gallery_app.config._get_ai_config()
        return {
            "title": "",
            "description": "",
            "details": {
                "status": next(statuses),
                "attempted_at": time.time() - gallery_app.config.AI_RETRY_DELAY_SECONDS,
                "request_settings": gallery_app.ai_metadata._request_settings(ai_cfg),
            },
        }

    def rewind_dispatch():
        # The watcher reserves a dispatch just before the request records its
        # attempt time; keep that order while skipping the retry delay.
        key = gallery_app.ai_metadata._retry_key(image_path)
        signature, retries, _ = gallery_app.ai_metadata._auto_retries[key]
        gallery_app.ai_metadata._auto_retries[key] = (signature, retries, 0.0)

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_request_openai_metadata", failing_request
    )

    gallery_app.watcher._process_file(image_path.name)  # first attempt: error_http
    rewind_dispatch()
    gallery_app.watcher._process_file(image_path.name)  # the one retry: error_timeout
    rewind_dispatch()
    gallery_app.watcher._process_file(image_path.name)  # held: same settings
    assert len(calls) == 2

    gallery_app.config.runtime_ai_config["max_output_tokens"] = 12000
    gallery_app.watcher._process_file(image_path.name)  # fresh budget for new settings
    assert len(calls) == 3
    gallery_app.watcher._process_file(image_path.name)  # held again: same new settings
    assert len(calls) == 3


def test_regenerate_keeps_edits_made_during_the_request(monkeypatch, tmp_path):
    """An approval saved while OpenAI runs must survive the write (#249)."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    sidecar = _write_regen_sidecar(image_root)
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))

    def populate_while_admin_approves(path, meta, only_fields=None, persist=True):
        current = json.loads(sidecar.read_text())
        current["status"] = "approved"
        current["description"] = "Edited by admin"
        current["title"] = "Title typed by admin"
        sidecar.write_text(json.dumps(current))
        return {
            **meta,
            "title": "AI Title",
            "caption": "AI Caption",
            "ai_fields": ["caption", "title"],
            "ai_generated": True,
            "ai_details": {"status": "success"},
        }

    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_populate_missing_metadata",
        populate_while_admin_approves,
    )

    response = asyncio.run(
        gallery_app.regenerate_ai_metadata(
            _regen_request(
                {"images": ["regen_test.jpg"], "fields": ["caption", "title"]}
            ),
            _=None,
        )
    )
    assert json.loads(response.body)["updated"]

    stored = json.loads(sidecar.read_text())
    assert stored["status"] == "approved"
    assert stored["description"] == "Edited by admin"
    assert stored["caption"] == "AI Caption"
    assert "caption" in stored["ai_fields"]
    # A targeted field edited during the request keeps the edit.
    assert stored["title"] == "Title typed by admin"
    assert "title" not in stored["ai_fields"]


def test_regenerate_discards_result_when_image_is_replaced(monkeypatch, tmp_path):
    """Metadata generated from old bytes must not be attached to a replacement."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    sidecar = _write_regen_sidecar(image_root)
    before = sidecar.read_bytes()
    image_path = image_root / "regen_test.jpg"
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))

    def populate_while_image_is_replaced(path, meta, only_fields=None, persist=True):
        image_path.write_bytes(b"replacement image bytes")
        return {
            **meta,
            "caption": "Caption for the old image",
            "ai_fields": ["caption"],
            "ai_generated": True,
            "ai_details": {"status": "success"},
        }

    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_populate_missing_metadata",
        populate_while_image_is_replaced,
    )

    response = asyncio.run(
        gallery_app.regenerate_ai_metadata(
            _regen_request({"images": ["regen_test.jpg"], "fields": ["caption"]}),
            _=None,
        )
    )
    payload = json.loads(response.body)

    assert payload["updated"] == []
    assert payload["errors"] == [
        {
            "name": "regen_test.jpg",
            "error": (
                "Image changed while AI generation was running; "
                "generated metadata discarded"
            ),
        }
    ]
    assert sidecar.read_bytes() == before


def test_watcher_discards_result_when_image_is_replaced(monkeypatch, tmp_path):
    """The watcher's own request must not describe a replaced image either."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    image_path = image_root / "fresh.jpg"
    image_path.write_bytes(b"first upload")
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    sent = []

    def request_while_image_is_replaced(_path, _meta, _fields):
        sent.append(image_path.read_bytes())
        if len(sent) == 1:
            image_path.write_bytes(b"a different image under the same name")
        return {
            "title": f"Title for upload {len(sent)}",
            "details": {"status": "success", "attempted_at": time.time()},
        }

    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_request_openai_metadata",
        request_while_image_is_replaced,
    )

    gallery_app.watcher._process_file(image_path.name)
    stored = json.loads(image_path.with_suffix(".json").read_text())
    assert stored["title"] == ""
    assert stored["ai_details"] == {}

    # The replacement is a new file, so the next scan sends it without delay.
    gallery_app.watcher._process_file(image_path.name)
    assert sent == [b"first upload", b"a different image under the same name"]
    stored = json.loads(image_path.with_suffix(".json").read_text())
    assert stored["title"] == "Title for upload 2"


def test_watcher_does_not_recreate_sidecar_of_deleted_image(monkeypatch, tmp_path):
    """An image deleted during the watcher's request leaves no sidecar behind."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    image_path = image_root / "gone.jpg"
    image_path.write_bytes(b"soon deleted")
    sidecar = image_path.with_suffix(".json")
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )

    def request_while_image_is_deleted(_path, _meta, _fields):
        image_path.unlink()
        sidecar.unlink()
        return {
            "title": "Title for the deleted image",
            "details": {"status": "success", "attempted_at": time.time()},
        }

    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_request_openai_metadata",
        request_while_image_is_deleted,
    )

    gallery_app.watcher._process_file(image_path.name)
    assert not sidecar.exists()


def test_ai_population_skips_image_deleted_before_signature(monkeypatch, tmp_path):
    """A stale watcher path must not make a paid call or recreate a sidecar."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    image_path = image_root / "gone.jpg"
    sidecar = image_path.with_suffix(".json")
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )

    def unexpected_request(*_args):
        raise AssertionError("missing image must not be sent to OpenAI")

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_request_openai_metadata", unexpected_request
    )

    result = gallery_app.ai_metadata._populate_missing_metadata(
        image_path,
        {"title": "", "description": "", "ai_details": {}},
        persist=True,
    )

    assert result["title"] == ""
    assert not sidecar.exists()


def test_regeneration_merge_rejects_missing_initial_image(monkeypatch, tmp_path):
    """Admin regeneration cannot write a sidecar when its snapshot was missing."""
    from app import routes_admin

    image_root = tmp_path / "images"
    image_root.mkdir()
    image_path = image_root / "gone.jpg"
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)

    stored = routes_admin._merge_regenerated(
        image_path,
        {"title": ""},
        {"title": "AI title", "ai_details": {"status": "success"}},
        {"title"},
        (0, 0, 0),
    )

    assert stored is None
    assert not image_path.with_suffix(".json").exists()


def test_delete_waits_for_a_watcher_write_in_progress(monkeypatch, tmp_path):
    """A delete cannot land between the watcher's image check and its write."""
    image_root = _make_curation_root(tmp_path, monkeypatch)
    image_path = image_root / "gone.jpg"
    image_path.write_bytes(b"soon deleted")
    sidecar = image_path.with_suffix(".json")
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_request_openai_metadata",
        lambda _path, _meta, _fields: {
            "title": "AI Title",
            "details": {"status": "success", "attempted_at": time.time()},
        },
    )
    writing = threading.Event()
    deleted = threading.Event()
    real_persist = gallery_app.ai_metadata._persist_populated_fields

    def slow_persist(*args):
        # The image check has passed; give a delete the chance to slip in.
        writing.set()
        deleted.wait(timeout=0.5)
        return real_persist(*args)

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_persist_populated_fields", slow_persist
    )
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))
    scan = threading.Thread(
        target=gallery_app.watcher._process_file, args=(image_path.name,)
    )
    scan.start()
    assert writing.wait(timeout=2)

    async def delete_without_blocking_the_loop():
        task = asyncio.create_task(
            routes_admin.soft_delete_image("gone.jpg", _regen_request({}), _=None)
        )
        await asyncio.sleep(0.05)
        assert not task.done()
        deleted.set()
        await task

    asyncio.run(delete_without_blocking_the_loop())
    scan.join(timeout=5)
    assert not scan.is_alive()

    assert (image_root / ".trash" / "gone.jpg").is_file()
    assert not sidecar.exists()


def test_cancelled_regenerate_keeps_claim_until_worker_finishes(monkeypatch, tmp_path):
    """Cancelling the handler must not expose a still-running paid request."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    _write_regen_sidecar(image_root)
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))
    started = threading.Event()
    release = threading.Event()

    def blocking_populate(path, meta, only_fields=None, persist=True):
        started.set()
        assert release.wait(timeout=5)
        return {
            **meta,
            "caption": "AI Caption",
            "ai_fields": ["caption"],
            "ai_generated": True,
            "ai_details": {"status": "success"},
        }

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_populate_missing_metadata", blocking_populate
    )
    image_path = gallery_app.sidecars._resolve_image_path("regen_test.jpg")

    async def scenario():
        task = asyncio.create_task(
            gallery_app.regenerate_ai_metadata(
                _regen_request({"images": ["regen_test.jpg"], "fields": ["caption"]}),
                _=None,
            )
        )
        assert await asyncio.to_thread(started.wait, 2)
        task.cancel()
        await asyncio.sleep(0)
        with gallery_app.ai_metadata._claim_request(image_path) as claimed:
            assert not claimed
        # A second cancellation (anyio scopes, as under BaseHTTPMiddleware,
        # re-deliver it while the handler is still unwinding) must not free
        # the image either.
        task.cancel()
        await asyncio.sleep(0.05)
        with gallery_app.ai_metadata._claim_request(image_path) as claimed:
            assert not claimed
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        for _ in range(200):
            with gallery_app.ai_metadata._claim_request(image_path) as claimed:
                if claimed:
                    break
            await asyncio.sleep(0.01)
        assert claimed

    asyncio.run(scenario())


def test_cancelled_regenerate_keeps_claim_until_merge_finishes(monkeypatch, tmp_path):
    """Cancellation during the merge must not expose its image or skip reset."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    _write_regen_sidecar(image_root)
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))
    started = threading.Event()
    release = threading.Event()
    resets = []

    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_populate_missing_metadata",
        lambda path, meta, only_fields=None, persist=True: {
            **meta,
            "caption": "AI Caption",
            "ai_fields": ["caption"],
            "ai_generated": True,
            "ai_details": {"status": "success"},
        },
    )

    def blocking_merge(path, original, candidate, generated, image_signature):
        started.set()
        assert release.wait(timeout=5)
        return candidate

    monkeypatch.setattr(routes_admin, "_merge_regenerated", blocking_merge)
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_reset_auto_retry_budget",
        lambda path: resets.append(path),
    )
    image_path = gallery_app.sidecars._resolve_image_path("regen_test.jpg")

    async def scenario():
        task = asyncio.create_task(
            gallery_app.regenerate_ai_metadata(
                _regen_request({"images": ["regen_test.jpg"], "fields": ["caption"]}),
                _=None,
            )
        )
        assert await asyncio.to_thread(started.wait, 2)
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0.05)
        with gallery_app.ai_metadata._claim_request(image_path) as claimed:
            assert not claimed

        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        for _ in range(200):
            with gallery_app.ai_metadata._claim_request(image_path) as claimed:
                if claimed:
                    break
            await asyncio.sleep(0.01)
        assert claimed
        assert resets == [image_path]

    asyncio.run(scenario())


def test_regenerate_refuses_image_with_request_in_flight(monkeypatch, tmp_path):
    """A writing regeneration does not send an image already being sent."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    _write_regen_sidecar(image_root)
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))
    calls = []

    def counting_populate(path, meta, only_fields=None, persist=True):
        calls.append(1)
        return meta

    monkeypatch.setattr(
        gallery_app.ai_metadata, "_populate_missing_metadata", counting_populate
    )
    image_path = gallery_app.sidecars._resolve_image_path("regen_test.jpg")

    with gallery_app.ai_metadata._claim_request(image_path):
        response = asyncio.run(
            gallery_app.regenerate_ai_metadata(
                _regen_request({"images": ["regen_test.jpg"], "fields": ["caption"]}),
                _=None,
            )
        )
        payload = json.loads(response.body)
        assert payload["errors"][0]["error"].startswith("An AI request")
        assert calls == []

        # Previews also cost a request and share the claim.
        response = asyncio.run(
            gallery_app.regenerate_ai_metadata(
                _regen_request(
                    {
                        "images": ["regen_test.jpg"],
                        "fields": ["caption"],
                        "preview": True,
                    }
                ),
                _=None,
            )
        )
        assert json.loads(response.body)["errors"][0]["error"].startswith(
            "An AI request"
        )
        assert calls == []


def test_watcher_skips_image_with_request_in_flight(monkeypatch, tmp_path):
    """The watcher neither sends nor spends a retry while an admin request runs."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    image_path = image_root / "busy.jpg"
    image_path.touch()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    calls = []
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_request_openai_metadata",
        lambda *_a: calls.append(1) or {"details": {"status": "error_http"}},
    )

    with gallery_app.ai_metadata._claim_request(image_path):
        gallery_app.watcher._process_file(image_path.name)
    assert calls == []
    key = gallery_app.ai_metadata._retry_key(image_path)
    assert key not in gallery_app.ai_metadata._auto_retries

    gallery_app.watcher._process_file(image_path.name)
    assert calls == [1]


def test_forced_regenerate_keeps_provenance_for_unchanged_value(monkeypatch, tmp_path):
    """A forced run that returns the same title still marks it AI-generated."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    sidecar = _write_regen_sidecar(image_root)
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_populate_missing_metadata",
        lambda path, meta, only_fields=None, persist=True: {
            **meta,
            "title": "Original Title",
            "ai_fields": ["title"],
            "ai_generated": True,
            "ai_details": {"status": "success"},
        },
    )

    asyncio.run(
        gallery_app.regenerate_ai_metadata(
            _regen_request(
                {"images": ["regen_test.jpg"], "fields": ["title"], "force": True}
            ),
            _=None,
        )
    )
    stored = json.loads(sidecar.read_text())
    assert stored["title"] == "Original Title"
    assert "title" in stored["ai_fields"]


def test_forced_regenerate_preserves_field_omitted_from_success(monkeypatch, tmp_path):
    """A partial successful response must not blank an omitted forced field."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    sidecar = _write_regen_sidecar(image_root)
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_populate_missing_metadata",
        lambda path, meta, only_fields=None, persist=True: {
            **meta,
            "title": "AI Title",
            "ai_fields": ["title"],
            "ai_generated": True,
            "ai_details": {"status": "success"},
        },
    )

    asyncio.run(
        gallery_app.regenerate_ai_metadata(
            _regen_request(
                {
                    "images": ["regen_test.jpg"],
                    "fields": ["title", "description"],
                    "force": True,
                }
            ),
            _=None,
        )
    )
    stored = json.loads(sidecar.read_text())
    assert stored["title"] == "AI Title"
    assert stored["description"] == "Original description"
    assert stored["ai_fields"] == ["title"]


@pytest.mark.parametrize("ai_enabled", [True, False])
def test_forced_preview_reports_field_the_ai_left_empty(
    monkeypatch, tmp_path, ai_enabled
):
    """The review page's AI button must not get a blank back as a result.

    It sends a forced preview for one field and puts the returned value in
    the form. The field is blanked before the request, so an empty reply (or
    no request at all, with AI switched off after an earlier success) used to
    come back as a successful empty value.
    """
    image_root = tmp_path / "images"
    image_root.mkdir()
    sidecar = _write_regen_sidecar(image_root)
    current = json.loads(sidecar.read_text())
    current["ai_details"] = {"status": "success"}
    sidecar.write_text(json.dumps(current))
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.config,
        "runtime_ai_config",
        {**gallery_app.config._get_ai_config(), "enabled": ai_enabled},
    )
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_request_openai_metadata",
        lambda _path, _meta, _fields: {
            "description": "",
            "details": {"status": "success", "attempted_at": time.time()},
        },
    )

    response = asyncio.run(
        gallery_app.regenerate_ai_metadata(
            _regen_request(
                {
                    "images": ["regen_test.jpg"],
                    "fields": ["description"],
                    "force": True,
                    "preview": True,
                }
            ),
            _=None,
        )
    )
    payload = json.loads(response.body)
    assert payload["updated"] == []
    assert payload["errors"][0]["name"] == "regen_test.jpg"
    assert "description" in payload["errors"][0]["error"]


def test_forced_preview_keeps_stored_value_for_omitted_field(monkeypatch, tmp_path):
    """A partial forced preview shows the stored value, not the blank."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    _write_regen_sidecar(image_root)
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_request_openai_metadata",
        lambda _path, _meta, _fields: {
            "title": "AI Title",
            "description": "",
            "details": {"status": "success", "attempted_at": time.time()},
        },
    )

    response = asyncio.run(
        gallery_app.regenerate_ai_metadata(
            _regen_request(
                {
                    "images": ["regen_test.jpg"],
                    "fields": ["title", "description"],
                    "force": True,
                    "preview": True,
                }
            ),
            _=None,
        )
    )
    payload = json.loads(response.body)
    assert payload["errors"] == []
    metadata = payload["updated"][0]["metadata"]
    assert metadata["title"] == "AI Title"
    assert metadata["description"] == "Original description"


def test_regenerate_does_not_claim_ai_when_every_field_was_edited(
    monkeypatch, tmp_path
):
    """If the admin edits every targeted field meanwhile, nothing is AI-marked."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    sidecar = _write_regen_sidecar(image_root)
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))

    def populate_while_admin_types(path, meta, only_fields=None, persist=True):
        current = json.loads(sidecar.read_text())
        current["caption"] = "Caption typed by admin"
        sidecar.write_text(json.dumps(current))
        return {
            **meta,
            "caption": "AI Caption",
            "ai_fields": ["caption"],
            "ai_generated": True,
            "ai_details": {"status": "success"},
        }

    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_populate_missing_metadata",
        populate_while_admin_types,
    )

    asyncio.run(
        gallery_app.regenerate_ai_metadata(
            _regen_request({"images": ["regen_test.jpg"], "fields": ["caption"]}),
            _=None,
        )
    )
    stored = json.loads(sidecar.read_text())
    assert stored["caption"] == "Caption typed by admin"
    assert stored["ai_generated"] is False
    assert "caption" not in stored["ai_fields"]


def test_regenerate_marks_provenance_for_whitespace_only_field(monkeypatch, tmp_path):
    """A field holding only spaces counts as empty, as it does for the generator."""
    image_root = tmp_path / "images"
    image_root.mkdir()
    sidecar = _write_regen_sidecar(image_root)
    current = json.loads(sidecar.read_text())
    current["caption"] = "   "
    sidecar.write_text(json.dumps(current))
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(gallery_app.watcher, "changed", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_populate_missing_metadata",
        lambda path, meta, only_fields=None, persist=True: {
            **meta,
            "caption": "AI Caption",
            "ai_fields": ["caption"],
            "ai_generated": True,
            "ai_details": {"status": "success"},
        },
    )

    asyncio.run(
        gallery_app.regenerate_ai_metadata(
            _regen_request({"images": ["regen_test.jpg"], "fields": ["caption"]}),
            _=None,
        )
    )
    stored = json.loads(sidecar.read_text())
    assert stored["caption"] == "AI Caption"
    assert "caption" in stored["ai_fields"]


def test_connect_timeout_stays_retryable(monkeypatch, tmp_path):
    """Only a read timeout is settings-bound; a connect timeout is retried."""

    class ConnectTimingOutClient:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def post(self, *_args, **_kwargs):
            request = gallery_app.httpx.Request(
                "POST", "https://api.openai.com/v1/responses"
            )
            raise gallery_app.httpx.ConnectTimeout("no route", request=request)

    image_root = tmp_path / "images"
    image_root.mkdir()
    image_path = image_root / "stuck.jpg"
    image_path.touch()
    monkeypatch.setattr(gallery_app.config, "IMAGES_DIR", image_root)
    monkeypatch.setattr(
        gallery_app.ai_metadata, "_get_openai_api_key", lambda: "test-key"
    )
    monkeypatch.setattr(
        gallery_app.ai_metadata,
        "_prepare_image_for_openai",
        lambda _path: "data:image/jpeg;base64,eA==",
    )
    monkeypatch.setattr(gallery_app.httpx, "Client", ConnectTimingOutClient)

    result = gallery_app._request_openai_metadata(image_path, {}, ["title"])
    assert result["details"]["status"] == "error_http"

    details = dict(result["details"])
    details["attempted_at"] = (
        time.time() - gallery_app.config.AI_RETRY_DELAY_SECONDS - 1
    )
    metadata = {"title": "", "ai_details": details}
    key = gallery_app.ai_metadata._retry_key(image_path)
    monkeypatch.setitem(
        gallery_app.ai_metadata._auto_retries,
        key,
        (gallery_app.ai_metadata._file_signature(image_path), 0, 0.0),
    )
    assert gallery_app.ai_metadata._auto_retry_due(image_path, metadata)


def test_split_stream_handlers_send_info_to_stdout_and_warnings_to_stderr():
    import logging

    out, err = io.StringIO(), io.StringIO()
    logger = logging.getLogger("test.split_streams")
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    logger.handlers = config.split_stream_handlers(out, err)

    logger.info("seen")
    logger.warning("careful")
    logger.error("broken")

    assert out.getvalue() == "INFO:test.split_streams:seen\n"
    assert err.getvalue() == (
        "WARNING:test.split_streams:careful\nERROR:test.split_streams:broken\n"
    )


def test_public_requests_write_no_log_line_of_their_own(client, caplog):
    # Railway drops a replica's log lines beyond 500 a second, so a line per
    # request lets a burst of requests (a scanner requesting a thousand paths
    # within a few seconds) push out the lines that matter.
    with caplog.at_level("INFO"):
        for path in ("/", "/collections", "/sitemap.xml", "/.env"):
            client.get(path)
    assert [
        record.getMessage()
        for record in caplog.records
        if record.name in ("app.routes_public", "app.sidecars")
    ] == []


def test_deployed_app_writes_no_access_log():
    # Railway's HTTP log already records every request; uvicorn's copy of it
    # is what exceeded the log limit. `uvicorn main:app` run by hand keeps it.
    assert "--no-access-log" in _seed_module().procfile_web_command().split()


# ---------------------------------------------------------------------------
# Markdown for agents (md4a)
# ---------------------------------------------------------------------------

MARKDOWN = {"Accept": "text/markdown, text/html;q=0.9"}


@pytest.fixture
def markdown_catalog(client, tmp_path, monkeypatch):
    """Finish startup intake before switching volumes and checking cache headers."""
    client.portal.call(client.app.state.intake.idle)
    return _curation_fixture(tmp_path, monkeypatch)


def test_public_pages_negotiate_markdown(client, markdown_catalog, monkeypatch):
    _configure_purge(monkeypatch, [])
    monkeypatch.setattr(gallery_app.config, "CONTENT_SIGNAL", "ai-train=no")
    for path in ("/", "/collections", "/collections/flora", "/artwork/a.jpg", "/join"):
        for _ in range(2):
            page = client.get(path, headers=MARKDOWN)
            assert page.status_code == 200, path
            assert page.headers["content-type"] == "text/markdown; charset=utf-8"
            assert "accept" in page.headers["vary"].lower(), path
            assert page.headers["cache-control"] == "no-store", path
            assert "cache-tag" not in page.headers, path
            assert page.headers["content-signal"] == "ai-train=no", path
            assert page.headers["x-frame-options"] == "DENY", path
            assert "](/" not in page.text, path
            assert "\n# " in page.text, path

        html = client.get(path, headers={"Accept": "text/html"})
        assert html.headers["content-type"].startswith("text/html"), path
        assert "accept" in html.headers["vary"].lower(), path
        assert html.headers["cache-tag"] == media.PAGES_TAG, path


def test_refused_markdown_is_the_plain_page(client, markdown_catalog, monkeypatch):
    _configure_purge(monkeypatch, [])
    plain = client.get("/", headers={"Accept": "text/html"})
    refused = client.get("/", headers={"Accept": "text/html, text/markdown;q=0"})
    assert refused.text == plain.text
    assert refused.headers == plain.headers
    assert refused.headers["cache-tag"] == media.PAGES_TAG


def test_repeated_accept_headers_are_one_list(client, markdown_catalog):
    for values in (
        ("text/html;q=0.9", "text/markdown"),
        ("text/html", "text/markdown;q=0"),
    ):
        split = client.get("/", headers=[("Accept", value) for value in values])
        joined = client.get("/", headers={"Accept": ", ".join(values)})
        assert split.headers == joined.headers, values
        assert split.text == joined.text, values
    assert (
        client.get(
            "/", headers=[("Accept", "text/html;q=0.9"), ("Accept", "text/markdown")]
        )
        .headers["content-type"]
        .startswith("text/markdown")
    )


def _markdown_links(text):
    """Destination of each link and image a Markdown reader would see."""
    from markdown_it import MarkdownIt

    body = text.split("\n---\n", 1)[1]
    found = []
    for block in MarkdownIt().parse(body):
        for token in block.children or []:
            if token.type == "link_open":
                found.append(token.attrs["href"])
            elif token.type == "image":
                found.append(token.attrs["src"])
    return found


def test_markdown_keeps_metadata_as_text(client, tmp_path, monkeypatch):
    root = _make_curation_root(tmp_path, monkeypatch)
    trap = 'Study [ink](https://bad.example/x) ](https://bad.example/y) \\" # <b>'
    _add_image(
        root,
        "a.jpg",
        title=trap,
        caption=trap,
        description=trap,
        artist=trap,
        copyright=trap,
        tags=[trap],
        collections=["trap"],
    )
    gallery_app.curation.upsert_collection(
        {"id": "trap", "title": trap, "description": trap}
    )
    for path, expected in (
        ("/", "/artwork/a.jpg"),
        ("/artwork/a.jpg", "/collections/trap"),
        ("/collections", "/collections/trap"),
        ("/collections/trap", "/artwork/a.jpg?from=trap"),
        ("/join", "/artwork/a.jpg"),
    ):
        links = _markdown_links(client.get(path, headers=MARKDOWN).text)
        assert f"http://testserver{expected}" in links, path
        assert not [link for link in links if "bad.example" in link], path


def test_markdown_links_collections_without_a_cover(client, tmp_path, monkeypatch):
    _make_curation_root(tmp_path, monkeypatch)
    gallery_app.curation.upsert_collection({"id": "parent", "title": "Parent"})
    gallery_app.curation.upsert_collection(
        {"id": "child", "title": "Child", "parent": "parent"}
    )
    for path, expected in (
        ("/collections", "/collections/parent"),
        ("/collections/parent", "/collections/child"),
    ):
        links = _markdown_links(client.get(path, headers=MARKDOWN).text)
        assert f"http://testserver{expected}" in links, path


def test_markdown_is_converted_off_the_event_loop(
    client, markdown_catalog, monkeypatch
):
    import asyncio

    from app import markdown

    convert = markdown.from_html
    on_loop = []

    def spy(*args):
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        return convert(*args)

    monkeypatch.setattr(markdown, "from_html", spy)
    paths = ("/", "/collections", "/collections/flora", "/artwork/a.jpg", "/join")
    for path in paths:
        assert client.get(path, headers=MARKDOWN).is_success
    assert on_loop == [False] * len(paths)


def test_artwork_markdown_has_content_without_page_controls(
    client, tmp_path, monkeypatch
):
    root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(root, "a b#1.jpg", title="Lotus", tags=["blue lotus", "ink"])
    _add_image(root, "c.jpg", title="Fern")
    path = "/artwork/a%20b%231.jpg"
    assert f"](http://testserver{path} " in client.get("/", headers=MARKDOWN).text

    text = client.get(path, headers=MARKDOWN).text
    assert "# Lotus" in text
    assert "* blue lotus\n* ink" in text
    assert "[Gallery](http://testserver/)" in text
    for control in ("Previous", "Next", "Full size", "Close", "Join the Collective"):
        assert control not in text


def test_markdown_does_not_reach_hidden_artwork_or_admin(
    authed_client, tmp_path, monkeypatch
):
    root = _make_curation_root(tmp_path, monkeypatch)
    _add_image(root, "secret.jpg", title="Unseen", status="pending")
    hidden = authed_client.get("/artwork/secret.jpg", headers=MARKDOWN)
    assert hidden.status_code == 404
    assert "Unseen" not in hidden.text

    admin = authed_client.get("/admin", headers=MARKDOWN)
    assert admin.headers["content-type"].startswith("text/html")
    assert "vary" not in admin.headers


def test_markdown_media_and_series_links_stay_on_the_deployment(
    client, tmp_path, monkeypatch
):
    import yaml

    root = _make_curation_root(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "SITE_URL", "https://canonical.example")
    filename = "Café #4? 50% (study).jpg"
    encoded = "Caf%C3%A9%20%234%3F%2050%25%20%28study%29.jpg"
    _add_real_image(root, filename, title="Lotus", collections=["flora"])
    media.ensure_derivatives(root / filename)
    gallery_app.curation.upsert_collection({"id": "flora", "title": "Flora"})
    gallery_app.curation.upsert_series(
        {"id": "edits", "title": "Edits", "collection": "flora", "images": [filename]}
    )
    path = f"/artwork/{encoded}?from=flora"
    collection = client.get("/collections/flora", headers=MARKDOWN)
    assert _markdown_links(collection.text).count(f"http://testserver{path}") == 1

    text = client.get(path, headers=MARKDOWN).text
    assert "http://testserver/collections/flora#series-edits" in _markdown_links(text)
    frontmatter = yaml.safe_load(text.split("---\n", 2)[1])
    assert frontmatter["title"] == "Lotus — Artazzen"
    assert frontmatter["image"].endswith(f"/.derived/{encoded}.1200.jpg")
    assert frontmatter["image"].startswith("http://testserver/images/v")
    images = [url for url in _markdown_links(text) if "/images/" in url]
    assert len(images) == 2
    for url in images:
        assert url.startswith("http://testserver/images/v")
        assert f"/.derived/{encoded}." in url and url.endswith(".webp")
    html = client.get(path).text
    social = frontmatter["image"].replace("http://testserver", config.SITE_URL)
    assert f'<meta property="og:image" content="{social}">' in html
    assert f'<link rel="canonical" href="{config.SITE_URL}/artwork/{encoded}">' in html


def test_artwork_pager_encodes_filenames_and_preserves_collection(
    client, tmp_path, monkeypatch
):
    root = _make_curation_root(tmp_path, monkeypatch)
    gallery_app.curation.upsert_collection({"id": "flora", "title": "Flora"})
    for name in ("a #.jpg", "b.jpg", "c?%.jpg"):
        _add_image(root, name, collections=["flora"])
    page = client.get("/artwork/b.jpg?from=flora").text
    for encoded in ("a%20%23.jpg", "c%3F%25.jpg"):
        path = f"/artwork/{encoded}?from=flora"
        assert f'{path}"' in page
        assert client.get(path).status_code == 200


def test_repeated_markdown_reflects_edits_and_withdrawal(
    client, markdown_catalog, monkeypatch
):
    _configure_purge(monkeypatch, [])
    path = "/artwork/a.jpg"
    html = client.get(path)
    assert html.headers["cache-control"] == "public, max-age=0, s-maxage=604800"
    assert html.headers["cache-tag"] == "pages"
    assert "# A" in client.get(path, headers=MARKDOWN).text
    for url in ("/", "/collections/flora"):
        assert path in client.get(url, headers=MARKDOWN).text
    sidecar = markdown_catalog / "a.json"
    data = json.loads(sidecar.read_text())
    data["title"] = "Revised"
    sidecar.write_text(json.dumps(data))
    monkeypatch.setattr(config, "CONTENT_SIGNAL", "")
    updated = client.get(path, headers=MARKDOWN)
    assert "# Revised" in updated.text
    assert "content-signal" not in updated.headers
    assert updated.headers["cache-control"] == "no-store"
    data["status"] = "pending"
    sidecar.write_text(json.dumps(data))
    assert client.get(path, headers=MARKDOWN).status_code == 404
    for url in ("/", "/collections/flora"):
        page = client.get(url, headers=MARKDOWN)
        assert page.status_code == 200
        assert path not in page.text and "Revised" not in page.text
        assert "hidden.jpg" not in page.text


def test_markdown_leaves_discovery_errors_and_private_routes_alone(
    client, markdown_catalog, monkeypatch
):
    monkeypatch.setenv("ADMIN_PASSWORD", "testpass")
    for path, status in (
        ("/robots.txt", 200),
        ("/sitemap.xml", 200),
        ("/llms.txt", 200),
        ("/collections/missing", 404),
        ("/artwork/hidden.jpg", 404),
        ("/admin", 401),
        ("/admin/api/new-files", 401),
    ):
        normal = client.get(path)
        requested = client.get(path, headers=MARKDOWN)
        assert requested.status_code == normal.status_code == status, path
        assert requested.headers == normal.headers, path
        assert requested.content == normal.content, path
