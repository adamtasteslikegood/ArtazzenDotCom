"""Public gallery routes."""

import logging
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote
from xml.etree import ElementTree

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from starlette import status

from app import config, curation, markdown, media, seo, sidecars

logger = logging.getLogger(__name__)

router = APIRouter()


def _page(request: Request, template: str, context: dict[str, Any]) -> Response:
    """Render a public page, as Markdown for clients that ask for it.

    Call it from a sync route, which runs in a worker thread: converting a
    large gallery takes long enough to hold up the event loop.
    """
    vary = {"Vary": "Accept"}
    if not markdown.wanted(request):
        return config.templates.TemplateResponse(
            request, template, context, headers=media.page_headers() | vary
        )
    # Cloudflare ignores `Vary: Accept` by default. Keeping Markdown out of the
    # edge cache means a browser can never be sent it.
    html = config.templates.get_template(template).render(
        {**context, "request": request}
    )
    return Response(
        markdown.from_html(html, str(request.base_url)),
        media_type=markdown.CONTENT_TYPE,
        headers=media.NO_STORE | vary,
    )


@router.get("/robots.txt", response_class=PlainTextResponse)
async def robots_txt():
    sitemap_url = f"{config.SITE_URL.rstrip('/')}/sitemap.xml"
    signal = config.CONTENT_SIGNAL
    return (
        "User-agent: *\n"
        + (f"Content-Signal: {signal}\n" if signal else "")
        + "Allow: /\n"
        "Disallow: /admin\n"
        f"\nSitemap: {sitemap_url}\n"
    )


@router.get("/sitemap.xml")
def sitemap_xml():
    site = config.SITE_URL.rstrip("/")
    root = ElementTree.Element(
        "urlset",
        {
            "xmlns": "http://www.sitemaps.org/schemas/sitemap/0.9",
            "xmlns:image": "http://www.google.com/schemas/sitemap-image/1.1",
        },
    )

    def add_url(
        path: str,
        source_paths: list[Path] | None = None,
        image_url: str | None = None,
        image_changed: float | None = None,
    ) -> None:
        url = ElementTree.SubElement(root, "url")
        ElementTree.SubElement(url, "loc").text = f"{site}{path}"
        lastmod = _latest_lastmod(source_paths or [], image_changed)
        if lastmod:
            ElementTree.SubElement(url, "lastmod").text = lastmod
        if image_url:
            image = ElementTree.SubElement(url, "image:image")
            ElementTree.SubElement(image, "image:loc").text = f"{site}{image_url}"

    add_url("/")
    add_url("/collections")
    add_url("/join")

    registry_path = config.IMAGES_DIR / ".curation" / "collections.json"
    registry_mtime = [registry_path] if registry_path.is_file() else []
    series_registry_path = config.IMAGES_DIR / ".curation" / "series.json"
    series_registry_mtime = (
        [series_registry_path] if series_registry_path.is_file() else []
    )
    for entry in curation.load_collections().get("collections", []):
        slug = entry.get("id", "")
        if not isinstance(slug, str) or not slug:
            continue
        view = curation.collection_view(slug)
        if view is None:
            continue
        members = list(view.get("artworks", []))
        members.extend(
            artwork
            for series in view.get("series", [])
            for artwork in series.get("artworks", [])
        )
        # A collection with child pages is itself useful to crawlers even when
        # it has no direct or series artwork of its own.
        if not members and not view.get("children"):
            continue
        member_paths = registry_mtime[:] + series_registry_mtime[:]
        for member in members:
            name = member.get("name", "")
            if isinstance(name, str) and name:
                member_paths.extend(_artwork_paths(name))
        add_url(f"/collections/{quote(slug, safe='')}", member_paths)

    for item in sidecars.get_artwork_files(status_filter="approved"):
        name = item.get("name", "")
        if isinstance(name, str) and name:
            # A missing derivative omits only the image, never the artwork page.
            image_url, image_changed = media.display_asset(name)
            add_url(
                f"/artwork/{quote(name, safe='')}",
                _artwork_paths(name),
                image_url=image_url,
                image_changed=image_changed,
            )

    xml = ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)
    return Response(
        content=xml, media_type="application/xml", headers=media.page_headers()
    )


# Characters that would turn catalog text into Markdown markup, and `&` only
# where it starts a character reference.
_MARKDOWN_SPECIALS = re.compile(r"[\\`*_~\[\]<>]|&(?=#?\w+;)")


def _markdown_text(value: Any) -> str:
    """Sidecar or registry text as one line that Markdown shows as written."""
    if not isinstance(value, str):
        return ""
    # JSON can carry half of a surrogate pair, which cannot be sent as UTF-8.
    text = value.encode("utf-8", "replace").decode("utf-8")
    return _MARKDOWN_SPECIALS.sub(r"\\\g<0>", " ".join(text.split()))


def _in_utf8(value: Any) -> bool:
    """Whether `value` is non-empty text that a URL and the response can carry.

    A file name the file system could not decode cannot.
    """
    if not isinstance(value, str) or not value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _well_formed(entry: dict[str, Any]) -> bool:
    """Whether a collection row has the shape its page is rendered from.

    Only what a page would fail on counts: a row that differs from the schema
    in a way the pages accept, such as `"order": 1.0`, is still listed.
    """
    return (
        curation.SLUG_RE.fullmatch(entry["id"]) is not None
        and isinstance(entry.get("title"), str)
        and all(
            entry.get(field) is None or isinstance(entry[field], str)
            for field in ("description", "parent", "cover")
        )
        and isinstance(entry.get("order", 0), int | float)
    )


def _shown_collections(
    approved_artworks: list[dict[str, Any]],
) -> list[list[dict[str, Any]]]:
    """Parent chains (root first) of the collections that show approved artwork.

    A collection counts when its own page shows a work, directly or in one of
    its series, or when a collection beneath it does. Each one is followed by
    its sub-collections, in the order the collection pages use.

    Only a collection whose page can be rendered is listed. A row that is not
    shaped as the page needs, or that shares its id with another row, is left
    out with the collections beneath it, and so is the owner of such a series. Its parent's page shows and sorts it, so
    the parent's own entry is left out too, even where that page would still
    render; the parent's other sub-collections stay. Collection pages read
    every row, so a row that is not an object with a text id leaves all of
    them out.
    """
    entries = curation.load_collections().get("collections", [])
    all_series = curation.load_series().get("series", [])
    if not all(
        isinstance(entry, dict) and isinstance(entry.get("id"), str)
        for entry in entries
    ) or not all(isinstance(series, dict) for series in all_series):
        return []
    # An empty id names no page, and a top-level row's parent is "".
    by_id = {entry["id"]: entry for entry in entries if entry["id"]}
    position = {slug: index for index, slug in enumerate(by_id)}
    # Every row counts, also one that a later row with the same id replaces.
    # An id is unique by definition, so two rows with one id are malformed.
    uses = Counter(entry["id"] for entry in entries)
    broken = {
        entry["id"]
        for entry in entries
        if not _well_formed(entry) or uses[entry["id"]] > 1
    }

    names = {artwork["name"] for artwork in approved_artworks}
    shown: set[str] = set()
    for artwork in approved_artworks:
        memberships = artwork.get("collections")
        if isinstance(memberships, list):
            shown.update(slug for slug in memberships if isinstance(slug, str))
    for series in all_series:
        owner, members = series.get("collection"), series.get("images") or []
        if not isinstance(owner, str):
            continue
        if not isinstance(members, list) or not all(
            isinstance(name, str) for name in members
        ):
            broken.add(owner)
        elif any(sidecars._sanitize_filename(name) in names for name in members):
            shown.add(owner)
    beside_broken = {
        entry["parent"]
        for entry in entries
        if entry["id"] in broken and isinstance(entry.get("parent"), str)
    }

    chains: dict[str, list[dict[str, Any]]] = {}
    for slug in shown & by_id.keys():
        chain: list[dict[str, Any]] = []
        seen: set[str] = set()
        while isinstance(slug, str) and slug in by_id and slug not in seen:
            seen.add(slug)
            entry = by_id[slug]
            chain.append(entry)
            slug = entry.get("parent", "")
        if seen & broken:
            continue
        chain.reverse()
        for depth, ancestor in enumerate(chain, 1):
            if ancestor["id"] not in chains and ancestor["id"] not in beside_broken:
                chains[ancestor["id"]] = chain[:depth]
    return sorted(
        chains.values(),
        key=lambda chain: [
            (entry.get("order", 0), entry["title"], position[entry["id"]])
            for entry in chain
        ],
    )


@router.get("/llms.txt", response_class=PlainTextResponse)
def llms_txt():
    """Index of the public catalog for AI agents, in the llmstxt.org layout."""
    site = config.SITE_URL.rstrip("/")
    approved_artworks = [
        artwork
        for artwork in sidecars.get_artwork_files(status_filter="approved")
        if _in_utf8(artwork.get("name"))
    ]

    def link(title: str, path: str, note: Any = "") -> str:
        """One list entry. `title` is Markdown already; `note` is plain text."""
        note = _markdown_text(note)
        return f"- [{title}]({site}{path})" + (f": {note}" if note else "")

    collections = [
        link(
            " / ".join(
                _markdown_text(entry.get("title")) or _markdown_text(entry["id"])
                for entry in chain
            ),
            f"/collections/{quote(chain[-1]['id'], safe='')}",
            chain[-1].get("description"),
        )
        for chain in _shown_collections(approved_artworks)
    ]
    artworks = [
        link(
            _markdown_text(artwork.get("title")) or _markdown_text(artwork["name"]),
            f"/artwork/{quote(artwork['name'], safe='')}",
            artwork.get("caption"),
        )
        for artwork in approved_artworks
    ]
    # A trailing hash can close an ATX heading instead of appearing as text.
    gallery_title = _markdown_text(config.GALLERY_TITLE).replace("#", r"\#")
    sections = [
        f"# {gallery_title}",
        "> Curated artwork, with a page for each collection and each work.",
        *(["## Collections", "\n".join(collections)] if collections else []),
        *(["## Artworks", "\n".join(artworks)] if artworks else []),
        "## Optional",
        "\n".join(
            [
                link("Gallery", "/", "Every artwork on one page"),
                link("Collections", "/collections", "The top-level collections"),
                link(
                    "Join the Collective",
                    "/join",
                    "Membership and ways to support the gallery",
                ),
            ]
        ),
    ]
    return PlainTextResponse("\n\n".join(sections) + "\n", headers=media.page_headers())


def _artwork_paths(name: str) -> list[Path]:
    """Return existing image and sidecar paths for sitemap timestamps."""
    if not isinstance(name, str) or not name:
        return []
    try:
        image_path = sidecars._resolve_image_path(name)
    except (HTTPException, OSError, TypeError, ValueError):
        # Registry data is user-editable. A malformed filename must not make
        # the entire sitemap unavailable.
        return []
    paths = [image_path, image_path.with_suffix(".json")]
    return [path for path in paths if path.is_file()]


def _latest_lastmod(paths: list[Path], changed: float | None = None) -> str | None:
    """Format the newest available file change as sitemap UTC ISO-8601.

    `changed` is one more timestamp to count: when the listed image changed.
    """
    mtimes = [] if changed is None else [changed]
    for path in paths:
        try:
            stat = path.stat()
            # An imported replacement can preserve an older mtime. Keep the
            # page date current even while its stale derivative is omitted.
            mtimes.append(max(stat.st_mtime, stat.st_ctime))
        except OSError:
            continue
    if not mtimes:
        return None
    return datetime.fromtimestamp(max(mtimes), UTC).isoformat().replace("+00:00", "Z")


@router.get("/collections", response_class=HTMLResponse)
def collections_index(request: Request):
    """Top-level collections grid."""
    collections = [
        {**entry, **curation.collection_cover(entry)}
        for entry in curation.top_level_collections()
    ]
    context = seo.build_context(
        request,
        title=f"Collections — {config.GALLERY_TITLE}",
        description=f"Browse curated collections from {config.GALLERY_TITLE}.",
        breadcrumbs=[
            {"name": "Gallery", "path": "/"},
            {"name": "Collections", "path": "/collections"},
        ],
    )
    return _page(
        request,
        "collections_index.html",
        {**context, "collections": collections, "gallery_title": config.GALLERY_TITLE},
    )


@router.get("/collections/{slug}", response_class=HTMLResponse)
def collection_detail(request: Request, slug: str):
    """A collection page: breadcrumb, sub-collections, series strips, grid."""
    view = curation.collection_view(slug)
    if view is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found"
        )
    context = seo.build_context(
        request,
        title=f"{view['collection'].get('title', slug)} — Collections",
        description=view["collection"].get("description")
        or f"Explore the {slug} collection.",
        breadcrumbs=[
            {"name": "Gallery", "path": "/"},
            {"name": "Collections", "path": "/collections"},
            *[
                {"name": crumb["title"], "path": f"/collections/{quote(crumb['id'])}"}
                for crumb in view["breadcrumb"]
            ],
        ],
    )
    return _page(
        request,
        "collection_detail.html",
        {
            "collection": view["collection"],
            "breadcrumb": view["breadcrumb"],
            "children": view["children"],
            "series_list": view["series"],
            "artworks": view["artworks"],
            "gallery_title": config.GALLERY_TITLE,
            **context,
        },
    )


@router.get("/artwork/{image_filename}", response_class=HTMLResponse)
def artwork_detail(request: Request, image_filename: str):
    """
    Displays the details of a single piece of artwork.
    """
    filename = sidecars._sanitize_filename(image_filename)
    if not filename or not sidecars._allowed_image(filename):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Artwork not found"
        )

    image_path = sidecars._resolve_image_path(filename)
    if not image_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Artwork not found"
        )

    metadata = sidecars._load_metadata(image_path)
    if metadata.get("status", "pending") != "approved":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Artwork not found"
        )
    urls = media.add_urls({}, filename)
    social_url = urls["social_url"]

    artwork_data = {
        "title": metadata.get("title", "Artwork"),
        "description": metadata.get("description", ""),
        "caption": metadata.get("caption", ""),
        "tags": metadata.get("tags", []),
        "artist": metadata.get("artist", ""),
        "copyright": metadata.get("copyright", ""),
        "collection": metadata.get("collection", ""),
        "image_url": media.largest_url(filename),
        "display_url": urls["display_url"],
        "srcset": media.derivative_srcset(filename),
    }

    # A visitor who arrived from a collection page (?from=<slug>) keeps that
    # collection: the trail shows its chain and Previous/Next walk its page.
    # Anyone else gets the deepest collection the image is shown in, and
    # Previous/Next walk the gallery.
    collections = curation.collections_for_image(filename)
    series_memberships = curation.series_for_image(filename)
    shown_on_entries = {c["id"]: c for c in collections}
    for series in series_memberships:
        owner = curation.get_collection(series.get("collection", ""))
        if owner:
            shown_on_entries.setdefault(owner["id"], owner)
    shown_on = [
        entry["id"]
        for entry in sorted(
            shown_on_entries.values(),
            key=lambda entry: (entry.get("order", 0), entry.get("title", "")),
        )
    ]
    came_from = request.query_params.get("from", "")
    view = curation.collection_view(came_from) if came_from in shown_on else None
    if view:
        chain = view["breadcrumb"]
        names = [a["name"] for s in view["series"] for a in s["artworks"]]
        names += [a["name"] for a in view["artworks"]]
        filenames = list(dict.fromkeys(names))
    else:
        came_from = ""
        chain = max(
            (curation.breadcrumb(slug) for slug in shown_on), key=len, default=[]
        )
        gallery = sidecars.get_artwork_files(status_filter="approved")
        filenames = [item["name"] for item in gallery]
    prev_artwork = None
    next_artwork = None
    if filename in filenames:
        idx = filenames.index(filename)
        if idx > 0:
            prev_artwork = filenames[idx - 1]
        if idx < len(filenames) - 1:
            next_artwork = filenames[idx + 1]

    crumbs = [{"name": "Gallery", "path": "/"}]
    if chain:
        crumbs.append({"name": "Collections", "path": "/collections"})
        crumbs.extend(
            {"name": crumb["title"], "path": f"/collections/{quote(crumb['id'])}"}
            for crumb in chain
        )
    crumbs.append(
        {"name": artwork_data["title"], "path": f"/artwork/{quote(filename)}"}
    )

    context = seo.build_context(
        request,
        title=f"{artwork_data['title']} — Artazzen",
        description=artwork_data["description"]
        or f"View {artwork_data['title']} in the Artazzen gallery.",
        image_url=social_url,
        page_type="article",
        breadcrumbs=crumbs,
        structured_data={
            "@context": "https://schema.org",
            "@type": "VisualArtwork",
            "name": artwork_data["title"],
            "description": artwork_data["description"],
            **({"image": seo.absolute_url(social_url)} if social_url else {}),
            "url": seo.absolute_url(f"/artwork/{quote(filename)}"),
            **(
                {"creator": {"@type": "Person", "name": artwork_data["artist"]}}
                if artwork_data["artist"]
                else {}
            ),
        },
    )
    return _page(
        request,
        "artwork_detail.html",
        {
            "artwork": artwork_data,
            "prev_artwork": prev_artwork,
            "next_artwork": next_artwork,
            "came_from": came_from,
            "collections": collections,
            "breadcrumb": crumbs,
            "series_memberships": series_memberships,
            **context,
        },
    )


@router.get("/", response_class=HTMLResponse)
def read_root(request: Request):
    """
    Handles requests to the root URL ('/').
    It gets the list of artwork files and renders the index.html template.
    """
    logger.debug("Request received for root path ('/')")
    artwork_list = media.list_artworks()

    # Data to pass to the HTML template
    context = {
        "request": request,  # Required by Jinja2Templates
        "artwork_files": artwork_list,
        "gallery_title": config.GALLERY_TITLE,
    }

    # Render the HTML template with the context data
    context.update(
        seo.build_context(
            request,
            title=config.GALLERY_TITLE,
            description=f"Explore curated artwork in the {config.GALLERY_TITLE}.",
            breadcrumbs=[{"name": "Gallery", "path": "/"}],
        )
    )
    return _page(request, "index.html", context)


def _join_feature() -> dict[str, Any] | None:
    """Approved artwork shown on /join: the configured one, else the first."""
    artworks = media.list_artworks()
    wanted = config.JOIN_FEATURE_IMAGE
    if wanted:
        for artwork in artworks:
            if artwork["name"] == wanted:
                return artwork
        logger.warning(
            "JOIN_FEATURE_IMAGE %r is not an approved artwork; using the first",
            wanted,
        )
    return artworks[0] if artworks else None


@router.get("/join", response_class=HTMLResponse)
def join(request: Request):
    """Membership and support page ("Join the Collective")."""
    context = {
        "request": request,
        "gallery_title": config.GALLERY_TITLE,
        "fire_opal_url": config.FIRE_OPAL_PAYLINK_URL,
        "support_links": config.SUPPORT_LINKS,
        "feature": _join_feature(),
    }
    context.update(
        seo.build_context(
            request,
            title=f"Join the Collective | {config.GALLERY_TITLE}",
            description=(
                "Fire Opal is the founding lifetime membership of the Artazzen "
                "Collective, which is building artist galleries, per-use "
                "licensing and hand-minted NFTs."
            ),
            breadcrumbs=[
                {"name": "Gallery", "path": "/"},
                {"name": "Join the Collective", "path": "/join"},
            ],
        )
    )
    return _page(request, "join.html", context)
