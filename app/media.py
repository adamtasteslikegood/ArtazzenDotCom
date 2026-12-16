"""Public image URLs, cache headers, artwork derivatives, and CDN purge."""

import asyncio
import atexit
import hashlib
import logging
import os
import re
import tempfile
import threading
import time
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import quote
from uuid import uuid4

import anyio
import httpx
from fastapi import HTTPException
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageCms, ImageOps
from starlette import status
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import config, sidecars

logger = logging.getLogger(__name__)

DERIVED_DIRNAME = ".derived"
_DERIVATIVE_SUFFIXES = {
    **{width: f"{width}.webp" for width in config.DERIVATIVE_WIDTHS},
    config.SOCIAL_WIDTH: f"{config.SOCIAL_WIDTH}.jpg",
}
CACHE_IMMUTABLE = "public, max-age=31536000, immutable"
CACHE_UNVERSIONED = "public, max-age=3600"
NO_STORE = {"Cache-Control": "no-store"}
# Every public page and the sitemap share this tag, so one purge drops them all.
PAGES_TAG = "pages"

# Longest the edge keeps a page. A purge follows every catalog change, so this
# only bounds how long a page stays stale after a purge that failed.
PAGE_EDGE_SECONDS = 7 * 86400
PAGE_EDGE_SECONDS_NO_PURGE = 300
# Cloudflare's Free plan allows 5 tag purges a minute, across the account, and
# 100 tags in one. Purges wait PURGE_SETTLE so one admin action's tags share a
# request, and requests are at least PURGE_INTERVAL apart. Each tag is purged
# again in a later request: a response built before the change can reach the edge
# after the first purge, and would otherwise stay there until the next change.
PURGE_SETTLE = 1.0
PURGE_INTERVAL = 15.0
PURGE_BATCH = 100

_TOKEN_RE = re.compile(r"^v[0-9a-f]{10}$")
# Sources whose derivatives failed to build, keyed by path with the file
# signature that failed, so a corrupt image is not reopened on every scan.
_Signature = tuple[int, int, int, int]
_failed_derivatives: dict[Path, _Signature] = {}
_derivative_lock = sidecars.TwoLayerLock(
    lambda: config.IMAGES_DIR / ".derivatives.lock"
)


# --- URLs -----------------------------------------------------------------


def version_token(path: Path) -> str:
    """Token that changes whenever the file's bytes do ('' if unreadable).

    The change time is included because an import (`shutil.copy2`) keeps the
    source's modified time, so a same-size replacement would otherwise keep
    its year-long immutable URL.
    """
    try:
        stat = path.stat()
    except OSError:
        return ""
    digest = hashlib.sha1(
        f"{stat.st_ino}-{stat.st_mtime_ns}-{stat.st_ctime_ns}-{stat.st_size}".encode(),
        usedforsecurity=False,
    ).hexdigest()
    return f"v{digest[:10]}"


def cache_tag(filename: str) -> str:
    """Cloudflare cache tag shared by an image and its derivatives."""
    digest = hashlib.sha1(filename.encode(), usedforsecurity=False).hexdigest()
    return f"img-{digest[:16]}"


# The response tag isn't known at request start. Record only invalidations
# (never arbitrary requested URLs), independently of the two purge timers.
_generation_lock = threading.Lock()
_generation = 0
_invalidated_at: dict[str, int] = {}
# Start generations of cacheable image responses still sending, by tag. One
# that started before a withdrawal keeps its ticket in the journal until it
# requeues a new purge.
_image_streams: dict[str, list[int]] = {}


def _invalidate(tag: str) -> int:
    global _generation
    with _generation_lock:
        _generation += 1
        _invalidated_at[tag] = _generation
        return _generation


def _release_image_stream(tag: str, started: int) -> None:
    with _generation_lock:
        _image_streams[tag].remove(started)
        if not _image_streams[tag]:
            del _image_streams[tag]


def _requeue_image_and_release(tag: str, started: int) -> None:
    """Keep the old response registered until its replacement purge is queued."""
    try:
        _requeue_image(tag)
    finally:
        _release_image_stream(tag, started)


class CacheTagMiddleware:
    """Guard public pages, the sitemap and images across local invalidations."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        with _generation_lock:
            started = _generation
        sent_tag: str | None = None
        streaming: str | None = None
        delegated_stream = False

        def invalidated(tag: str) -> bool:
            with _generation_lock:
                return _invalidated_at.get(tag, 0) > started

        async def send_checked(message: Message) -> None:
            nonlocal sent_tag, streaming
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                tag = headers.get("Cache-Tag")
                with _generation_lock:
                    stale = bool(tag) and _invalidated_at.get(tag, 0) > started
                    if tag and not stale and tag != PAGES_TAG:
                        _image_streams.setdefault(tag, []).append(started)
                        streaming = tag
                if stale:
                    headers["Cache-Control"] = "no-store"
                    del headers["Cache-Tag"]
                else:
                    sent_tag = tag
            await send(message)

        try:
            await self.app(scope, receive, send_checked)
        finally:
            try:
                # Once headers have gone out, purge after the body drains. Don't
                # advance the generation again: a late send isn't a new mutation.
                if sent_tag and invalidated(sent_tag) and purge_configured():
                    if sent_tag == PAGES_TAG:
                        _queue_purge(sent_tag, "public pages")
                    else:
                        # Delegate stream cleanup to the worker. Native asyncio
                        # cancellation can escape an AnyIO shield while a thread
                        # continues, so the request task must not unregister it.
                        requeue = asyncio.create_task(
                            anyio.to_thread.run_sync(
                                _requeue_image_and_release, sent_tag, started
                            )
                        )
                        delegated_stream = True
                        with anyio.CancelScope(shield=True):
                            await asyncio.shield(requeue)
            finally:
                if streaming and not delegated_stream:
                    _release_image_stream(streaming, started)


def page_headers() -> dict[str, str]:
    """Cache headers for a public page: browsers revalidate, the edge keeps it.

    Pages have no per-visitor content. Cloudflare caches HTML only where a
    Cache Rule makes it eligible; these headers then set how long.
    """
    edge = PAGE_EDGE_SECONDS if purge_configured() else PAGE_EDGE_SECONDS_NO_PURGE
    return {
        "Cache-Control": f"public, max-age=0, s-maxage={edge}",
        "Cache-Tag": PAGES_TAG,
    }


def _within(root: Path, relative: str) -> Path | None:
    """Resolve `relative` beneath `root`, or None when it would escape it."""
    root_path = os.path.realpath(os.fspath(root))
    full_path = os.path.realpath(os.path.join(root_path, relative))
    if not full_path.startswith(root_path + os.sep):
        return None
    return Path(full_path)


def derivative_path(filename: str, width: int) -> Path:
    return _derived_path(f"{filename}.{_DERIVATIVE_SUFFIXES[width]}")


def _derived_path(name: str) -> Path:
    directory = config.IMAGES_DIR / DERIVED_DIRNAME
    if directory.is_symlink():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return sidecars._storage_file(directory, name)


def _versioned(prefix: str, path: Path, relative: str) -> str:
    token = version_token(path)
    encoded = quote(relative)
    return f"{prefix}/{token}/{encoded}" if token else f"{prefix}/{encoded}"


def public_url(filename: str) -> str:
    """Legacy original URL, only routable during explicit backfill compatibility."""
    return _versioned(
        config.IMAGES_URL_PREFIX, sidecars._resolve_image_path(filename), filename
    )


def _signature(path: Path) -> _Signature | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return (stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)


@lru_cache(maxsize=512)
def _read_build(path: Path, signature: _Signature) -> dict:
    try:
        return sidecars._read_sidecar(path)
    except (OSError, ValueError):
        return {}


def _built_widths(source: Path, signature: _Signature | None) -> dict[str, Any]:
    try:
        record = _derived_path(f".{source.name}.json")
    except HTTPException:
        return {}
    stamp = _signature(record)
    if signature is None or stamp is None:
        return {}
    build = _read_build(record, stamp)
    widths = build.get("widths")
    if build.get("source") != list(signature) or not isinstance(widths, dict):
        return {}
    return widths


def _fresh_asset(
    filename: str, nominal: int, widths: dict[str, Any]
) -> tuple[Path, int] | None:
    # Keep legacy bare-width WebP records readable during JPEG backfill.
    suffix = _DERIVATIVE_SUFFIXES.get(nominal)
    if not suffix:
        return None
    entry = widths.get(suffix)
    if entry is None and nominal in config.DERIVATIVE_WIDTHS:
        entry = widths.get(str(nominal))
    if not isinstance(entry, list) or len(entry) != 2:
        return None
    try:
        derived = derivative_path(filename, nominal)
    except HTTPException:
        return None
    width, built_signature = entry
    signature = _signature(derived)
    if (
        type(width) is int
        and width > 0
        and signature
        and list(signature) == built_signature
    ):
        return derived, width
    return None


def _available(source: Path, width: int) -> tuple[Path, int] | None:
    widths = _built_widths(source, _signature(source))
    return _fresh_asset(source.name, width, widths)


def _derived_url(derived: Path) -> str:
    return _versioned(
        config.IMAGES_URL_PREFIX, derived, f"{DERIVED_DIRNAME}/{derived.name}"
    )


def placeholder_url() -> str:
    return static_url("artwork-placeholder.svg")


def derivative_url(filename: str, width: int) -> str:
    """Never expose an original while an asset is missing or stale."""
    if asset := _available(sidecars._resolve_image_path(filename), width):
        return _derived_url(asset[0])
    return placeholder_url()


def cover_urls(filename: str) -> dict[str, str]:
    """Offer only fresh cover candidates, once per actual pixel width."""
    source = sidecars._resolve_image_path(filename)
    widths = _built_widths(source, _signature(source))
    candidates: dict[int, str] = {}
    for width in (config.THUMB_WIDTH, config.DISPLAY_WIDTH):
        if asset := _fresh_asset(filename, width, widths):
            path, actual = asset
            candidates.setdefault(actual, _derived_url(path))
    return {
        "cover_url": next(iter(candidates.values()), None) or placeholder_url(),
        "cover_srcset": ", ".join(f"{url} {w}w" for w, url in candidates.items()),
    }


def largest_url(filename: str) -> str:
    source = sidecars._resolve_image_path(filename)
    for width in (config.LARGE_WIDTH, config.DISPLAY_WIDTH):
        if asset := _available(source, width):
            return _derived_url(asset[0])
    return placeholder_url()


def display_asset(filename: str) -> tuple[str | None, float | None]:
    """Sitemap image and change time. Omit missing assets, not the page."""
    source = sidecars._resolve_image_path(filename)
    asset = _available(source, config.DISPLAY_WIDTH)
    if not asset:
        return None, None
    path = asset[0]
    try:
        stat = path.stat()
    except OSError:
        return None, None
    return _derived_url(path), max(stat.st_mtime, stat.st_ctime)


def derivative_srcset(filename: str) -> str:
    """`srcset` of the display and large derivatives that exist ('' if none).

    Each entry carries the file's real width: a derivative of a narrow source
    is narrower than its nominal size.
    """
    source = sidecars._resolve_image_path(filename)
    widths = _built_widths(source, _signature(source))
    entries = []
    for width in (config.DISPLAY_WIDTH, config.LARGE_WIDTH):
        if asset := _fresh_asset(filename, width, widths):
            derived, actual = asset
            entries.append(f"{_derived_url(derived)} {actual}w")
        elif width == config.DISPLAY_WIDTH:
            return ""
    return ", ".join(entries)


def add_urls(meta: dict[str, Any], filename: str) -> dict[str, Any]:
    """Attach only derivative or placeholder URLs to public artwork."""
    source = sidecars._resolve_image_path(filename)
    widths = _built_widths(source, _signature(source))
    meta.pop("url", None)
    meta["name"] = filename
    for field, width in (
        ("thumb_url", config.THUMB_WIDTH),
        ("display_url", config.DISPLAY_WIDTH),
    ):
        asset = _fresh_asset(filename, width, widths)
        meta[field] = _derived_url(asset[0]) if asset else placeholder_url()
    social = _fresh_asset(filename, config.SOCIAL_WIDTH, widths)
    meta["social_url"] = _derived_url(social[0]) if social else None
    return meta


def list_artworks(*, status_filter: str = "approved") -> list[dict[str, Any]]:
    """`sidecars.get_artwork_files` with public URLs attached."""
    return [
        add_urls(meta, meta["name"])
        for meta in sidecars.get_artwork_files(status_filter=status_filter)
    ]


def admin_url(filename: str, width: int | None = None) -> str:
    """Authenticated preview URL; works for any status."""
    url = f"/admin/image/{quote(filename)}"
    return f"{url}?w={width}" if width else url


def admin_gallery() -> list[dict[str, Any]]:
    """Mobile loads the approved gallery URL anonymously; admin previews require auth."""
    rows = sidecars.get_artwork_files(status_filter="approved")
    for row in rows:
        row["url"] = largest_url(row["name"])
        row["thumb_url"] = admin_url(row["name"], config.THUMB_WIDTH)
        row["display_url"] = admin_url(row["name"], config.DISPLAY_WIDTH)
    return rows


def admin_preview_path(filename: str, width: int | None) -> Path:
    """File the admin preview route should send for the requested width."""
    source = sidecars._resolve_image_path(filename)
    if width in config.DERIVATIVE_WIDTHS and (asset := _available(source, width)):
        return asset[0]
    return source


def static_url(path: str) -> str:
    """Versioned URL of a file under Static/ (for templates)."""
    return _versioned("/static", config.STATIC_DIR / path, path)


# --- Serving --------------------------------------------------------------


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, headers=NO_STORE)


def _split_token(path: str) -> tuple[str, str]:
    """Split a leading version segment off a mount-relative path."""
    head, _, rest = path.replace(os.sep, "/").partition("/")
    if rest and _TOKEN_RE.match(head):
        return head, rest
    return "", path.replace(os.sep, "/")


def _is_approved(filename: str) -> bool:
    try:
        source = sidecars._resolve_image_path(filename)
    except HTTPException:
        return False
    if not source.is_file():
        return False
    return sidecars._load_metadata(source).get("status", "pending") == "approved"


def _source_filename(relative: str) -> str | None:
    """Image filename a public path refers to, or None if it is not servable."""
    parts = relative.split("/")
    if len(parts) == 1 and config.PUBLIC_ORIGINALS:
        name = parts[0]
    elif len(parts) == 2 and parts[0] == DERIVED_DIRNAME:
        name = ""
        for variant in _DERIVATIVE_SUFFIXES.values():
            suffix = f".{variant}"
            if parts[1].endswith(suffix):
                name = parts[1][: -len(suffix)]
        if not name:
            return None
    else:
        return None
    if name.startswith(".") or not sidecars._allowed_image(name):
        return None
    return name


class _VersionedFiles(StaticFiles):
    """StaticFiles that understands `/v<token>/` segments and sets caching."""

    url_prefix = ""

    def _root(self) -> Path:
        return Path(str(self.directory))

    def _allowed(self, relative: str) -> str | None:
        """Return a cache tag ('' for none) or None when the path is blocked."""
        raise NotImplementedError

    async def get_response(self, path: str, scope: Scope) -> Response:
        token, relative = _split_token(path)
        tag = await anyio.to_thread.run_sync(self._allowed, relative)
        if tag is None:
            raise _not_found()
        full_path = _within(self._root(), relative)
        if full_path is None:
            raise _not_found()
        current = await anyio.to_thread.run_sync(version_token, full_path)
        if token and token != current:
            if not current:
                raise _not_found()
            # A stale or invented token must not create a new cacheable URL.
            return RedirectResponse(
                f"{self.url_prefix}/{current}/{quote(relative)}",
                status_code=status.HTTP_308_PERMANENT_REDIRECT,
                headers={"Cache-Control": CACHE_UNVERSIONED},
            )
        try:
            response = await super().get_response(relative, scope)
        except HTTPException as exc:
            if exc.status_code == status.HTTP_404_NOT_FOUND:
                raise _not_found() from exc
            raise
        if response.status_code in (status.HTTP_200_OK, status.HTTP_304_NOT_MODIFIED):
            response.headers["Cache-Control"] = self._cache_control(bool(token))
            if tag:
                response.headers["Cache-Tag"] = tag
        return response

    def _cache_control(self, versioned: bool) -> str:
        return CACHE_IMMUTABLE if versioned else CACHE_UNVERSIONED


class PublicImageFiles(_VersionedFiles):
    """Require approval and a fresh derivative before any token redirect."""

    def __init__(self) -> None:
        self.url_prefix = config.IMAGES_URL_PREFIX
        super().__init__(directory=config.IMAGES_DIR, check_dir=False)

    def _root(self) -> Path:
        return config.IMAGES_DIR

    def lookup_path(self, path: str) -> tuple[str, os.stat_result | None]:
        # Resolved against config.IMAGES_DIR on every request (not the
        # directory captured at mount time); `_allowed` has already limited
        # `path` to an image filename or one of its derivatives.
        full_path = _within(config.IMAGES_DIR, path)
        if full_path is None:
            return "", None
        try:
            return str(full_path), os.stat(full_path)
        except OSError:
            return "", None

    def _allowed(self, relative: str) -> str | None:
        name = _source_filename(relative)
        if name is None or not _is_approved(name):
            return None
        if relative.startswith(f"{DERIVED_DIRNAME}/"):
            width = int(relative.rsplit(".", 2)[1])
            if not _available(sidecars._resolve_image_path(name), width):
                return None
        return cache_tag(name)

    def _cache_control(self, versioned: bool) -> str:
        if not versioned:
            return CACHE_UNVERSIONED
        if purge_configured():
            return CACHE_IMMUTABLE
        # Without purge credentials an unapproved image could not be pulled
        # from the edge, so shared caches are capped at a day.
        return f"{CACHE_IMMUTABLE}, s-maxage=86400"


class VersionedStaticFiles(_VersionedFiles):
    """Serves Static/ assets; the images subtree is never served from here."""

    url_prefix = "/static"

    def __init__(self) -> None:
        super().__init__(directory=config.STATIC_DIR)

    def _allowed(self, relative: str) -> str | None:
        if relative == "images" or relative.startswith("images/"):
            return None
        return ""


# --- Derivatives ----------------------------------------------------------


def _save_atomic(image: Image.Image, target: Path, **options: Any) -> None:
    with tempfile.NamedTemporaryFile(
        dir=target.parent, prefix=".image-", suffix=".tmp", delete=False
    ) as tmp:
        try:
            image.save(tmp, **options)
            tmp.close()
            os.replace(tmp.name, target)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def _save_webp(image: Image.Image, target: Path) -> None:
    profile = image.info.get("icc_profile")
    _save_atomic(
        image,
        target,
        format="WEBP",
        quality=config.WEBP_QUALITY,
        method=4,
        icc_profile=(
            profile
            if isinstance(profile, bytes) and profile[16:20] == b"RGB "
            else None
        ),
    )


def _save_social(image: Image.Image, target: Path) -> None:
    """Flatten transparency onto Parchment without changing the WebP source."""
    rgb = image.convert("RGB")
    profile = image.info.get("icc_profile")
    if isinstance(profile, bytes) and profile[16:20] == b"RGB ":
        try:
            rgb = ImageCms.profileToProfile(
                rgb, BytesIO(profile), ImageCms.createProfile("sRGB"), outputMode="RGB"
            )
        except (ImageCms.PyCMSError, OSError, ValueError):
            logger.warning("Ignoring invalid color profile for %s", target.name)
    if image.mode == "RGBA":
        background = Image.new("RGB", image.size, "#F9F7F2")
        background.paste(rgb, mask=image.getchannel("A"))
        rgb = background
    _save_atomic(rgb, target, format="JPEG", quality=85, icc_profile=None)


def _oriented_width(image: Image.Image) -> int:
    """Width once EXIF orientation is applied, read from the header alone."""
    rotated = image.getexif().get(0x0112) in (5, 6, 7, 8)
    return image.height if rotated else image.width


def ensure_derivatives(image_path: Path, *, force: bool = False) -> bool:
    """Build missing or stale derivatives; return True if any work ran.

    The thumbnail and display sizes are always written (never upscaled, so a
    narrow source keeps its own width). The large size is written only when
    the source is wider than the display size. Animated sources use their
    first frame for still previews.
    """
    # Bound concurrent decoded pixels and serialize publication of the build record.
    with _derivative_lock.held():
        return _ensure_derivatives(sidecars._resolve_image_path(image_path.name), force)


def _ensure_derivatives(image_path: Path, force: bool) -> bool:
    filename = image_path.name
    thumb, display, large = (
        derivative_path(filename, width) for width in config.DERIVATIVE_WIDTHS
    )
    signature = _signature(image_path)
    if signature is None:
        return False
    if not force and _failed_derivatives.get(image_path) == signature:
        return False
    widths = {} if force else _built_widths(image_path, signature)
    fresh = {w for w in _DERIVATIVE_SUFFIXES if _fresh_asset(filename, w, widths)}
    required = {config.THUMB_WIDTH, config.DISPLAY_WIDTH, config.SOCIAL_WIDTH}
    if (
        _DERIVATIVE_SUFFIXES[config.LARGE_WIDTH] in widths
        or str(config.LARGE_WIDTH) in widths
    ):
        required.add(config.LARGE_WIDTH)
    if required <= fresh:
        return False
    decoding = True
    written: list[Path] = []
    try:
        thumb.parent.mkdir(exist_ok=True)
        with Image.open(image_path) as opened:
            # Pillow opens at frame zero. Encode only this still for animated
            # sources and multi-picture phone JPEGs; never publish the source.
            wants_large = _oriented_width(opened) > config.DISPLAY_WIDTH
            opened.draft("RGB", (config.LARGE_WIDTH, config.LARGE_WIDTH))
            ImageOps.exif_transpose(opened, in_place=True)
            image = opened
            if image.mode not in ("RGB", "RGBA") or "transparency" in image.info:
                alpha = "A" in image.getbands() or "transparency" in image.info
                image = image.convert("RGBA" if alpha else "RGB")
            decoding = False
            sizes = [
                (config.DISPLAY_WIDTH, display),
                (config.SOCIAL_WIDTH, derivative_path(filename, config.SOCIAL_WIDTH)),
                (config.THUMB_WIDTH, thumb),
            ]
            if wants_large:
                sizes.insert(0, (config.LARGE_WIDTH, large))
            else:
                large.unlink(missing_ok=True)
            built = {}
            for width, target in sizes:
                key = _DERIVATIVE_SUFFIXES[width]
                if width in fresh:
                    built[key] = widths.get(key, widths.get(str(width)))
                    continue
                if image.width > width:
                    image.thumbnail((width, image.height * 2))
                if width == config.SOCIAL_WIDTH:
                    _save_social(image, target)
                else:
                    _save_webp(image, target)
                written.append(target)
                built[key] = [image.width, _signature(target)]
        sidecars._atomic_write_json(
            _derived_path(f".{filename}.json"), {"source": signature, "widths": built}
        )
    except Exception as exc:
        logger.warning("No derivatives for %s: %s", filename, exc)
        # Keep assets that were already fresh before this attempt. In
        # particular, a failed social-JPEG backfill must not remove working
        # legacy WebPs. Newly written files have not been published in the
        # build record yet, so discard only those partial results.
        for target in written:
            try:
                target.unlink(missing_ok=True)
            except OSError as cleanup_exc:
                logger.warning(
                    "Could not remove failed derivative of %s: %s",
                    filename,
                    cleanup_exc,
                )
        if decoding and (
            isinstance(exc, (ValueError, Image.DecompressionBombError))
            or isinstance(exc, OSError)
            and exc.errno is None
        ):
            _failed_derivatives[image_path] = signature
        return True
    _failed_derivatives.pop(image_path, None)
    return True


def remove_derivatives(filename: str) -> None:
    with _derivative_lock.held():
        _remove_derivatives(filename)
        _failed_derivatives.pop(sidecars._resolve_image_path(filename), None)


def _remove_derivatives(filename: str) -> None:
    names = [
        f".{filename}.json",
        *(f"{filename}.{suffix}" for suffix in _DERIVATIVE_SUFFIXES.values()),
    ]
    for name in names:
        try:
            _derived_path(name).unlink(missing_ok=True)
        except (OSError, HTTPException) as exc:
            logger.warning("Could not remove derivative of %s: %s", filename, exc)


# --- CDN purge ------------------------------------------------------------


def purge_configured() -> bool:
    return bool(config.CLOUDFLARE_API_TOKEN and config.CLOUDFLARE_ZONE_ID)


class _Purge(NamedTuple):
    what: str  # log description
    ticket: str | None = None  # identifies a specific durable withdrawal
    since: int = 0  # invalidation generation the ticket guards


_purge_lock = threading.Lock()
_purge_sending = threading.Lock()  # one request at a time; shutdown waits its turn
_purge_pending: dict[str, _Purge] = {}
_purge_repeat: dict[str, _Purge] = {}  # tags waiting for their second purge
_purge_timer: threading.Timer | None = None
_purge_sent_at = float("-inf")


def _purge_journal() -> Path:
    return config.IMAGES_DIR / ".curation" / "pending-purges.json"


def _read_purges() -> dict[str, str]:
    """Read under the sidecar lock. Never treat a damaged journal as empty."""
    path = _purge_journal()
    if path.parent.is_symlink():
        raise ValueError("Invalid purge journal directory")
    try:
        pending = sidecars._read_sidecar(path)
    except FileNotFoundError:
        return {}
    if not all(
        re.fullmatch(r"img-[0-9a-f]{16}", tag)
        and isinstance(ticket, str)
        and re.fullmatch(r"[0-9a-f]{32}", ticket)
        for tag, ticket in pending.items()
    ):
        raise ValueError("Invalid image purge journal")
    return pending


def _record_purges(tags: Collection[str]) -> str:
    pending = _read_purges()
    ticket = uuid4().hex
    pending.update(dict.fromkeys(tags, ticket))
    sidecars._atomic_write_json(_purge_journal(), pending)
    return ticket


def _requeue_image(tag: str) -> None:
    """A late response can finish after both original purges were confirmed."""
    with sidecars.sidecar_mutation_lock.held():
        try:
            ticket = _record_purges([tag])
        except (OSError, ValueError) as exc:
            # The body was already sent. Still attempt the in-memory purge.
            logger.error("Cannot persist late purge for %s: %s", tag, exc)
            ticket = None
        with _generation_lock:
            since = _invalidated_at.get(tag, 0)
        _queue_purge(tag, tag, ticket, since)


class PurgeUnavailable(HTTPException):
    """A withdrawal cannot be recorded safely before the local change."""


@contextmanager
def withdrawing(names: Collection[str]) -> Iterator[None]:
    """Journal before a visibility change; never let the sender see it mid-commit."""
    with sidecars.sidecar_mutation_lock.held():
        ticket = None
        if names and purge_configured():
            try:
                ticket = _record_purges([cache_tag(name) for name in names])
            except (OSError, ValueError) as exc:
                logger.error("Cannot record image purges: %s", exc)
                raise PurgeUnavailable(
                    503, "Cannot safely schedule image removal"
                ) from exc
        try:
            yield
        finally:
            # Even a partial move or failed rollback can leave artwork private.
            for name in names:
                purge_public(name, ticket)


def recover_purges() -> None:
    """Replay interrupted withdrawals, including those awaiting their repeat."""
    if not purge_configured():
        return
    with sidecars.sidecar_mutation_lock.held():
        try:
            pending = _read_purges()
        except (OSError, ValueError) as exc:
            logger.error("Cannot recover image purges: %s", exc)
            return
        for tag, ticket in pending.items():
            _queue_purge(tag, tag, ticket)


def _confirm_purges(batch: dict[str, _Purge]) -> None:
    with sidecars.sidecar_mutation_lock.held():
        pending = _read_purges()
        with _generation_lock:
            streams = {tag: min(starts) for tag, starts in _image_streams.items()}
        for tag, work in batch.items():
            # The network call held no lock. A newer withdrawal can have
            # replaced this ticket even if the same image tag was sent. A
            # response from before the withdrawal can still reach the edge;
            # it replaces this ticket when it ends, so keep it until then.
            # Responses that began afterwards (say, after a reapproval) never
            # requeue, so they must not keep the ticket.
            if (
                work.ticket
                and pending.get(tag) == work.ticket
                and streams.get(tag, work.since) >= work.since
            ):
                with _purge_lock:
                    if not _hand_over(tag, work):
                        del pending[tag]
        sidecars._atomic_write_json(_purge_journal(), pending)


def _hand_over(tag: str, work: _Purge) -> bool:
    """Whether newer work for `tag` was queued while `work` was being sent.

    Newer work that could not record its own ticket (a late purge after a
    failed journal write) takes over this one, so the record on disk lasts
    until that work is confirmed. Call with `_purge_lock` held.
    """
    for queue in (_purge_pending, _purge_repeat):
        if newer := queue.get(tag):
            if newer.ticket is None and work.ticket:
                queue[tag] = newer._replace(ticket=work.ticket)
            return True
    return False


def _retry_images(batch: dict[str, _Purge]) -> None:
    with _purge_lock:
        for tag, work in batch.items():
            if tag != PAGES_TAG and not _hand_over(tag, work):
                _purge_repeat[tag] = work
        if _purge_repeat and _purge_timer is None:
            _arm_purge()


def _arm_purge() -> None:
    """Schedule the next purge request. Call with `_purge_lock` held."""
    global _purge_timer
    wait = max(PURGE_SETTLE, _purge_sent_at + PURGE_INTERVAL - time.monotonic())
    _purge_timer = threading.Timer(wait, flush_purges)
    _purge_timer.daemon = True  # a purge must not keep the process from exiting
    _purge_timer.start()


def _queue_purge(
    tag: str, what: str, ticket: str | None = None, since: int = 0
) -> None:
    with _purge_lock:
        # Superseded: start a fresh pair. Work that could not record its own
        # ticket carries the one it replaces, so that record still clears.
        superseded = _purge_repeat.pop(tag, None) or _purge_pending.get(tag)
        if ticket is None and superseded:
            ticket = superseded.ticket
        _purge_pending[tag] = _Purge(what, ticket, since)
        if _purge_timer is None:
            _arm_purge()


def _take_purge_batch(*, final: bool) -> dict[str, _Purge]:
    """Claim the next request's tags and, unless `final`, schedule what is left.

    New tags go first and are kept for a second purge; `final` skips that,
    because nothing is being served any more.
    """
    global _purge_timer, _purge_sent_at
    with _purge_lock:
        if _purge_timer is not None:
            _purge_timer.cancel()
            _purge_timer = None
        if not purge_configured():
            return {}
        first = {
            tag: _purge_pending.pop(tag) for tag in sorted(_purge_pending)[:PURGE_BATCH]
        }
        again = {
            tag: _purge_repeat.pop(tag)
            for tag in sorted(_purge_repeat)[: PURGE_BATCH - len(first)]
        }
        if first or again:
            _purge_sent_at = time.monotonic()
        if not final:
            _purge_repeat.update(first)
            # Only the repeat (or final shutdown drain) may retire a ticket.
            first = {tag: _Purge(work.what) for tag, work in first.items()}
            if _purge_pending or _purge_repeat:
                _arm_purge()
        return first | again


def flush_purges(*, drain: bool = False) -> None:
    """Send queued purges to Cloudflare now: one request, or all with `drain`.

    Never raises: the change that queued a purge has already succeeded. The
    purge timer sends one request and schedules the rest an interval later.
    Shutdown drains instead, back to back, because a timer would die with the
    process; it first waits for a request the timer is still sending, and stops
    at the first failed request so an unreachable Cloudflare costs one timeout,
    not one per request.
    """
    with _purge_sending:
        while batch := _take_purge_batch(final=drain):
            try:
                response = httpx.post(
                    "https://api.cloudflare.com/client/v4/zones/"
                    f"{config.CLOUDFLARE_ZONE_ID}/purge_cache",
                    headers={"Authorization": f"Bearer {config.CLOUDFLARE_API_TOKEN}"},
                    json={"tags": list(batch)},
                    timeout=10.0,
                )
                response.raise_for_status()
                result = response.json()
                if not isinstance(result, dict) or result.get("success") is not True:
                    raise ValueError("Cloudflare did not confirm the purge")
            except (httpx.HTTPError, OSError, ValueError) as exc:
                logger.warning(
                    "CDN purge failed for %s: %s",
                    ", ".join(work.what for work in batch.values()),
                    exc,
                )
                if not drain:
                    _retry_images(batch)
                return
            try:
                if any(work.ticket for work in batch.values()):
                    _confirm_purges(batch)
            except (OSError, ValueError) as exc:
                # Cloudflare already confirmed this request. Keep the journal
                # entry to replay, but do not let a local storage error strand
                # later in-memory work during the final shutdown drain.
                logger.warning(
                    "Cannot confirm successful CDN purge for %s: %s",
                    ", ".join(work.what for work in batch.values()),
                    exc,
                )
                if not drain:
                    _retry_images(batch)
                    return
            if not drain:
                return


# A command that changes a registry exits before the daemon timer fires.
atexit.register(flush_purges, drain=True)


def purge_public(filename: str, ticket: str | None = None) -> None:
    """Queue an image and its derivatives for removal from the Cloudflare edge.

    Called after an image stops being public.
    """
    tag = cache_tag(filename)
    since = _invalidate(tag)
    if not purge_configured():
        logger.info("CDN purge skipped for %s: Cloudflare is not configured", filename)
        return
    _queue_purge(tag, filename, ticket, since)


def purge_pages() -> None:
    """Queue every public page for removal from the Cloudflare edge.

    Call it after any change to what a public page shows, from any thread; it
    never blocks. Image and page purges share one queue, so the last change is
    always purged and a busy curating session stays inside Cloudflare's limit.
    """
    _invalidate(PAGES_TAG)
    if purge_configured():
        _queue_purge(PAGES_TAG, "public pages")
