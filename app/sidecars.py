"""Sidecar JSON storage: schema loading, path safety, metadata I/O."""

import json
import logging
import os
import stat
import tempfile
import threading
import time
from contextlib import contextmanager, suppress
from copy import deepcopy
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from jsonschema import ValidationError
from jsonschema import validate as js_validate
from starlette import status

from app import config

logger = logging.getLogger(__name__)


# Defined in config (the lowest layer) so every module can use it;
# aliased here because callers and the main shim import it from sidecars.
_coerce_bool = config._coerce_bool


class TwoLayerLock:
    """Thread RLock plus a POSIX flock, re-entrant per thread.

    Serializes read-modify-write cycles both across threads in this
    process and across processes sharing the same IMAGES_DIR (a second
    worker, or manage_sidecars.py run against a live app). The file lock
    fails open with a warning where flock is unavailable; deployment
    targets are Linux (Railway/local).
    """

    def __init__(self, lockfile_getter):
        self._rlock = threading.RLock()
        self._depth = threading.local()
        self._lockfile_getter = lockfile_getter

    def _acquire_file(self):
        handle = None
        try:
            import fcntl

            path = self._lockfile_getter()
            path.parent.mkdir(parents=True, exist_ok=True)
            # The handle must outlive this method: closing it releases the
            # flock, which held() does once the critical section ends.
            handle = open(path, "a")  # noqa: SIM115
            fcntl.flock(handle, fcntl.LOCK_EX)
            return handle
        except Exception as exc:  # pragma: no cover - platform dependent
            if handle is not None:
                handle.close()
            logger.warning("File lock unavailable (%s); proceeding", exc)
            return None

    @contextmanager
    def held(self):
        with self._rlock:
            depth = getattr(self._depth, "value", 0)
            self._depth.value = depth + 1
            handle = self._acquire_file() if depth == 0 else None
            try:
                yield
            finally:
                self._depth.value = depth
                if handle is not None:
                    handle.close()  # closing releases the flock


# Guards every sidecar read-modify-write cycle (AI persist merge, status
# flips, metadata saves, curation mirror/membership loops). The lockfile
# lives under .curation/, which image-listing loops already skip.
sidecar_mutation_lock = TwoLayerLock(
    lambda: config.IMAGES_DIR / ".curation" / ".sidecars.lock"
)


def _atomic_write_json(
    path: Path,
    data: dict[str, Any],
    *,
    create_only: bool = False,
    durable: bool = False,
) -> None:
    """Write JSON atomically to reduce corruption risk across workers.

    `durable` also flushes the file and its directory to disk, so the write
    survives a host crash, not just a killed process.
    """
    if path.is_symlink():
        raise ValueError("Refusing to write a symlinked JSON file")
    candidate_path = os.path.join(os.path.realpath(path.parent), path.name)
    config_path = os.path.realpath(os.fspath(config.CONFIG_PATH))
    images_root = os.path.realpath(os.fspath(config.IMAGES_DIR))
    is_config = candidate_path == config_path
    is_image_sidecar = candidate_path.startswith(
        images_root + os.sep
    ) and candidate_path.lower().endswith(".json")
    if not (is_config or is_image_sidecar):
        raise ValueError("JSON destination is outside an approved storage root")

    safe_path = Path(candidate_path)
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    # Unique temp name per writer: a fixed .tmp path lets concurrent
    # processes clobber each other's staging file before the rename.
    fd, tmp_name = tempfile.mkstemp(
        dir=safe_path.parent, prefix=safe_path.name + ".", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
            tmp_file.write(text)
            if durable:
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
        if create_only:
            with suppress(FileExistsError):
                os.link(tmp_name, safe_path)
        else:
            os.replace(tmp_name, safe_path)
        if durable:
            dir_fd = os.open(safe_path.parent, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
    finally:
        Path(tmp_name).unlink(missing_ok=True)


def _load_schema() -> dict[str, Any]:
    try:
        return json.loads(config.SCHEMA_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Unable to load schema at %s: %s", config.SCHEMA_PATH, exc)
        # Minimal fallback
        return {
            "type": "object",
            "properties": {
                "title": {"type": "string", "default": ""},
                "description": {"type": "string", "default": ""},
                "status": {
                    "type": "string",
                    "enum": ["pending", "approved", "hidden"],
                    "default": "pending",
                },
                "detected_at": {"type": "number", "default": 0},
            },
            "required": ["title", "description", "status", "detected_at"],
            "additionalProperties": False,
        }


def _sanitize_filename(filename: str | None) -> str:
    """Return a safe single-component filename or an empty string.

    Filenames are identifiers in this application, not paths. Rejecting path
    syntax instead of silently stripping it prevents ambiguous uploads and
    gives static analysis a clear allowlist boundary.
    """
    candidate = (filename or "").strip()
    if (
        not candidate
        or "\x00" in candidate
        or "/" in candidate
        or "\\" in candidate
        or ".." in candidate
        or candidate != os.path.basename(candidate)
    ):
        return ""
    return candidate


def _resolve_image_path(filename: str) -> Path:
    """Return a normalized image path contained beneath ``IMAGES_DIR``."""
    return _storage_file(config.IMAGES_DIR, filename)


def _storage_file(directory: Path, filename: str) -> Path:
    safe_name = _sanitize_filename(filename)
    if not safe_name:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image not found"
        )

    root_path = os.path.realpath(os.fspath(directory))
    expected = os.path.join(root_path, safe_name)
    full_path = os.path.realpath(expected)
    if (
        not full_path.startswith(root_path + os.sep)
        or full_path != expected
        or os.path.islink(full_path)
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image not found"
        )
    return Path(full_path)


def _allowed_image(filename: str) -> bool:
    return (
        not filename.startswith(".")
        and _sanitize_filename(filename) == filename
        and Path(filename).suffix.lower() in config.ALLOWED_IMAGE_EXTENSIONS
    )


def _read_sidecar(path: Path) -> dict[str, Any]:
    """Read an existing regular JSON file, never a sidecar symlink."""
    if path.is_symlink():
        raise ValueError("Refusing to read a symlinked JSON file")

    def opener(name: str, flags: int) -> int:
        return os.open(
            name, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        )

    with open(path, encoding="utf-8", opener=opener) as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            raise ValueError("Expected a regular JSON file")
        data = json.load(file)
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")  # noqa: TRY004
    return data


def _ensure_sidecar(
    image_path: Path, metadata: dict[str, Any], *, series: list[str] | None = None
) -> None:
    """Ensure a JSON sidecar exists for the provided image with schema fields."""
    safe_image_path = _resolve_image_path(image_path.name)
    json_path = safe_image_path.with_suffix(".json")
    if json_path.exists():
        return
    schema = _load_schema()
    now = time.time()
    # Base with schema defaults
    sidecar_data: dict[str, Any] = {}
    for key, spec in schema.get("properties", {}).items():
        if "default" in spec:
            sidecar_data[key] = spec["default"]
    if series is not None:
        sidecar_data["series"] = series
    # Fill from detected metadata
    sidecar_data["title"] = str(metadata.get("title") or "").strip()
    sidecar_data["description"] = str(metadata.get("description") or "").strip()
    sidecar_data["ai_generated"] = bool(metadata.get("ai_generated", False))
    sidecar_ai_details = (
        metadata.get("ai_details")
        if isinstance(metadata.get("ai_details"), dict)
        else {}
    )
    sidecar_data["ai_details"] = sidecar_ai_details
    sidecar_data["status"] = metadata.get(
        "status",
        "approved" if _coerce_bool(metadata.get("reviewed", False)) else "pending",
    )
    sidecar_data["detected_at"] = float(metadata.get("detected_at", now))
    ai_cfg = config._get_ai_config()
    if not sidecar_data.get("artist") and ai_cfg.get("default_artist"):
        sidecar_data["artist"] = ai_cfg["default_artist"]
    if not sidecar_data.get("copyright") and ai_cfg.get("default_copyright"):
        sidecar_data["copyright"] = ai_cfg["default_copyright"]
    with sidecar_mutation_lock.held():
        if not safe_image_path.is_file():
            raise FileNotFoundError(safe_image_path)
        if not json_path.exists():
            _atomic_write_json(json_path, sidecar_data, create_only=True)


def _write_sidecar(image_path: Path, metadata: dict[str, Any]) -> None:
    safe_image_path = _resolve_image_path(image_path.name)
    json_path = safe_image_path.with_suffix(".json")
    with sidecar_mutation_lock.held():
        _atomic_write_json(json_path, metadata)


def _set_status_sidecar(image_path: Path, new_status: str) -> None:
    safe_image_path = _resolve_image_path(image_path.name)
    json_path = safe_image_path.with_suffix(".json")
    with sidecar_mutation_lock.held():
        data: dict[str, Any] = {}
        with suppress(FileNotFoundError):
            data = _read_sidecar(json_path)
        data["status"] = new_status
        data.setdefault("title", "")
        data.setdefault("description", "")
        data.setdefault("ai_generated", False)
        if not isinstance(data.get("ai_details"), dict):
            data["ai_details"] = {}
        data.setdefault("detected_at", time.time())
        _write_sidecar(image_path, data)


def _load_metadata(image_path: Path, *, strict: bool = False) -> dict[str, Any]:
    """Read catalog fields from the sidecar, failing closed on invalid data."""
    image_path = _resolve_image_path(image_path.name)
    data: dict[str, Any] = {}
    json_path = image_path.with_suffix(".json")
    try:
        data = _read_sidecar(json_path)
    except FileNotFoundError:
        pass
    except (ValueError, OSError) as exc:
        if strict:
            raise
        logger.warning("Unable to load or parse sidecar JSON in %s: %s", json_path, exc)

    data.setdefault("title", "")
    data.setdefault("description", "")
    if "status" not in data and "reviewed" in data:
        data["status"] = "approved" if _coerce_bool(data["reviewed"]) else "pending"
    data.setdefault("status", "pending")
    data.setdefault("detected_at", time.time())
    data.setdefault("ai_generated", False)
    if not isinstance(data.get("ai_details"), dict):
        data["ai_details"] = {}
    return data


def _apply_schema_defaults(
    data: dict[str, Any], schema: dict[str, Any]
) -> dict[str, Any]:
    props = schema.get("properties", {})
    required = set(schema.get("required", []))
    for key in required:
        spec = props.get(key, {})
        if key not in data:
            if "default" in spec:
                data[key] = spec["default"]
            elif spec.get("type") == "string":
                data[key] = ""
            elif spec.get("type") == "boolean":
                data[key] = False
            elif spec.get("type") == "number":
                data[key] = 0.0
            elif spec.get("type") == "object":
                data[key] = {}
            else:
                data[key] = None
    # Simple coercions
    if "status" in data and data["status"] not in ("pending", "approved", "hidden"):
        data["status"] = "pending"
    if isinstance(data.get("ai_generated"), str):
        lowered = data["ai_generated"].strip().lower()
        if lowered in {"true", "1", "yes", "y"}:
            data["ai_generated"] = True
        elif lowered in {"false", "0", "no", "n"}:
            data["ai_generated"] = False
    if isinstance(data.get("detected_at"), str):
        try:
            data["detected_at"] = float(data["detected_at"])
        except ValueError:
            data["detected_at"] = time.time()
    if not isinstance(data.get("ai_details"), dict):
        data["ai_details"] = {}
    ai_spec = props.get("ai_details", {})
    if isinstance(data.get("ai_details"), dict):
        for sub_key, sub_spec in ai_spec.get("properties", {}).items():
            if sub_key not in data["ai_details"] and "default" in sub_spec:
                data["ai_details"][sub_key] = sub_spec["default"]
    return data


def _validate_and_migrate_sidecars() -> None:
    """Validate all sidecars against the schema and migrate if needed."""
    schema = _load_schema()
    try:
        files = os.listdir(config.IMAGES_DIR)
    except OSError as exc:
        logger.error("Unable to list images for validation: %s", exc)
        return
    for name in files:
        image_path = config.IMAGES_DIR / name
        if not (
            _allowed_image(name)
            and image_path.is_file()
            and not image_path.is_symlink()
        ):
            continue
        try:
            with sidecar_mutation_lock.held():
                path = _resolve_image_path(name).with_suffix(".json")
                try:
                    original = _read_sidecar(path)
                except FileNotFoundError:
                    _ensure_sidecar(image_path, {})
                    original = _read_sidecar(path)
                data = deepcopy(original)
                if "status" not in data and "reviewed" in data:
                    data["status"] = (
                        "approved" if _coerce_bool(data["reviewed"]) else "pending"
                    )
                data = _apply_schema_defaults(data, schema)
                js_validate(instance=data, schema=schema)
                if data != original:
                    _write_sidecar(image_path, data)
        except (ValueError, OSError, ValidationError, HTTPException) as exc:
            logger.warning("Skipping invalid sidecar for %s: %s", name, exc)


def get_artwork_files(*, status_filter: str = "approved"):
    """Scan IMAGES_DIR and return metadata for images matching status_filter.

    Entries carry `name` only; `media.list_artworks` adds the URLs.
    """
    artwork = []
    logger.debug(f"Scanning for artwork in: {config.IMAGES_DIR}")
    if config.IMAGES_DIR.exists() and config.IMAGES_DIR.is_dir():
        try:
            for filename in os.listdir(config.IMAGES_DIR):
                file_path = config.IMAGES_DIR / filename
                if (
                    _allowed_image(filename)
                    and not file_path.is_symlink()
                    and file_path.is_file()
                ):
                    meta = _load_metadata(file_path)
                    if status_filter and meta.get("status", "pending") != status_filter:
                        continue
                    meta["name"] = filename
                    artwork.append(meta)
                    logger.debug(f"Loaded metadata for {filename}")
        except OSError as e:
            logger.error(f"Error reading image directory {config.IMAGES_DIR}: {e}")
            return []
    else:
        logger.warning(
            f"Images directory not found or is not a directory: {config.IMAGES_DIR}"
        )

    logger.debug(f"Found {len(artwork)} artwork files (filter={status_filter}).")
    return artwork
