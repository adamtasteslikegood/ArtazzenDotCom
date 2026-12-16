"""Admin dashboard, review, upload, import, config, and curation routes."""

import asyncio
import contextlib
import copy
import logging
import os
import shutil
import tempfile
import threading
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import uuid4

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)
from starlette import status

from app import ai_metadata, config, curation, media, sidecars, watcher
from app.security import _verify_admin
from app.watcher import get_pending_files

logger = logging.getLogger(__name__)

router = APIRouter()
_settings_lock = threading.Lock()


def _select_import_files(candidate: str) -> list[Path]:
    """Select import files from an allowlist enumerated beneath ``IMPORT_ROOT``.

    The request value is used only to match relative path components; it is
    never used to construct or access a filesystem path.
    """
    requested = candidate.strip().replace("\\", "/")
    requested_path = PurePosixPath(requested)
    if (
        not requested
        or "\x00" in requested
        or requested_path.is_absolute()
        or ".." in requested_path.parts
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Import path must be relative to the configured import root",
        )

    requested_parts = (
        () if requested_path == PurePosixPath(".") else requested_path.parts
    )
    root_path = os.path.realpath(os.fspath(config.IMPORT_ROOT))
    root = Path(root_path)
    selected: list[Path] = []
    for discovered_path in root.rglob("*"):
        full_path = os.path.realpath(os.fspath(discovered_path))
        if not full_path.startswith(root_path + os.sep):
            continue
        safe_path = Path(full_path)
        if not safe_path.is_file():
            continue
        relative_parts = safe_path.relative_to(root).parts
        if (
            not requested_parts
            or relative_parts == requested_parts
            or relative_parts[: len(requested_parts)] == requested_parts
        ):
            selected.append(safe_path)

    if not selected:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Import path does not exist inside the configured import root",
        )
    return sorted(selected)


@router.get("/admin", response_class=HTMLResponse)
def admin_home(
    request: Request,
    pending_images: list[dict[str, Any]] = Depends(get_pending_files),
    _: None = Depends(_verify_admin),
) -> HTMLResponse:
    """Render the admin review dashboard."""
    gallery_images = media.admin_gallery()
    return config.templates.TemplateResponse(
        request,
        "reviewAddedFiles.html",
        {
            "pending_images": pending_images,
            "gallery_images": gallery_images,
            "allowed_extensions": sorted(config.ALLOWED_IMAGE_EXTENSIONS),
        },
    )


@router.get("/admin/review", response_class=HTMLResponse)
def review_added_files(
    request: Request,
    pending_images: list[dict[str, Any]] = Depends(get_pending_files),
    _: None = Depends(_verify_admin),
) -> HTMLResponse:
    """Render the admin review dashboard. Alias for /admin."""
    gallery_images = media.admin_gallery()
    return config.templates.TemplateResponse(
        request,
        "reviewAddedFiles.html",
        {
            "pending_images": pending_images,
            "gallery_images": gallery_images,
            "allowed_extensions": sorted(config.ALLOWED_IMAGE_EXTENSIONS),
        },
    )


@router.get("/admin/api/new-files", response_class=JSONResponse)
def api_new_files(
    pending: list[dict[str, Any]] = Depends(get_pending_files),
    _: None = Depends(_verify_admin),
) -> JSONResponse:
    """Return pending and gallery files as JSON."""
    gallery = media.admin_gallery()
    return JSONResponse({"pending": pending, "gallery": gallery})


@router.post("/admin/reconcile", status_code=status.HTTP_202_ACCEPTED)
async def reconcile_images(request: Request, _: None = Depends(_verify_admin)):
    """Schedule discovery for out-of-band volume changes."""
    await watcher.reconcile(request)
    media.purge_pages()  # the out-of-band change may already show on public pages
    return {"status": "scheduled"}


@router.get("/admin/image/{image_name}")
def admin_image(
    image_name: str,
    w: int | None = Query(None),
    _: None = Depends(_verify_admin),
) -> FileResponse:
    """Serve an image of any status to the admin (never cached).

    `w` selects a pre-generated derivative width; the original is sent when
    that derivative does not exist.
    """
    filename = sidecars._sanitize_filename(image_name)
    if not filename or not sidecars._allowed_image(filename):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image not found"
        )
    if not sidecars._resolve_image_path(filename).is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image not found"
        )
    return FileResponse(media.admin_preview_path(filename, w), headers=media.NO_STORE)


@router.get("/admin/api/collections", response_class=JSONResponse)
def list_collections(_: None = Depends(_verify_admin)) -> JSONResponse:
    """Return the collections registry with per-collection member counts."""
    counts = curation.membership_counts()
    entries = [
        {**entry, "count": counts.get(entry.get("id", ""), 0)}
        for entry in curation.load_collections().get("collections", [])
    ]
    return JSONResponse({"collections": entries})


@router.post("/admin/api/collections", response_class=JSONResponse)
async def mutate_collections(
    request: Request,
    _: None = Depends(_verify_admin),
) -> JSONResponse:
    """Create/update/delete a collection registry entry.

    Body: {"action": "create"|"update"|"delete", "collection": {...}}
    Delete removes the slug from all sidecars and re-parents children.
    """
    try:
        body = await request.json()
    except Exception:
        body = {}
    action = str(body.get("action") or "").strip()
    payload = body.get("collection") or {}
    try:
        if action in ("create", "update"):
            entry = await asyncio.to_thread(curation.upsert_collection, payload)
            return JSONResponse({"status": "ok", "collection": entry})
        if action == "delete":
            slug = str(payload.get("id") or "").strip()
            names: list[str] = []
            await asyncio.to_thread(
                curation.delete_collection, slug, changed_names=names
            )
            if names:
                await watcher.changed(request, *names)
            return JSONResponse({"status": "ok", "deleted": slug})
    except KeyError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found"
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="action must be one of: create, update, delete",
    )


@router.get("/admin/api/series", response_class=JSONResponse)
def list_series(_: None = Depends(_verify_admin)) -> JSONResponse:
    """Return the series registry."""
    return JSONResponse({"series": curation.load_series().get("series", [])})


@router.post("/admin/api/series", response_class=JSONResponse)
async def mutate_series(
    request: Request,
    _: None = Depends(_verify_admin),
) -> JSONResponse:
    """Create/update/delete/reorder a series registry entry.

    Body: {"action": "create"|"update"|"delete", "series": {...}}
    Updates (including reorders via the ordered images list) re-sync the
    sidecar series mirrors of every affected image.
    """
    try:
        body = await request.json()
    except Exception:
        body = {}
    action = str(body.get("action") or "").strip()
    payload = body.get("series") or {}
    names: list[str] = []
    try:
        if action in ("create", "update", "reorder"):
            entry = await asyncio.to_thread(
                curation.upsert_series, payload, changed_names=names
            )
            if names:
                await watcher.changed(request, *names)
            return JSONResponse({"status": "ok", "series": entry})
        if action == "delete":
            slug = str(payload.get("id") or "").strip()
            await asyncio.to_thread(curation.delete_series, slug, changed_names=names)
            if names:
                await watcher.changed(request, *names)
            return JSONResponse({"status": "ok", "deleted": slug})
    except KeyError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Series not found"
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="action must be one of: create, update, reorder, delete",
    )


@router.get("/admin/config", response_class=JSONResponse)
async def get_admin_config(_: None = Depends(_verify_admin)) -> JSONResponse:
    cfg = config._get_ai_config()
    return JSONResponse(
        {
            "ai": cfg,
            "allowed_extensions": sorted(config.ALLOWED_IMAGE_EXTENSIONS),
        }
    )


@router.post("/admin/config", response_class=JSONResponse)
async def update_admin_config(
    request: Request,
    _: None = Depends(_verify_admin),
) -> JSONResponse:
    try:
        body = await request.json()
    except Exception:
        body = {}
    ai = body.get("ai", body) if isinstance(body, dict) else {}
    cfg, changed = await asyncio.to_thread(
        _save_admin_settings, ai if isinstance(ai, dict) else {}
    )
    if changed:
        await watcher.settings_changed(request)
    return JSONResponse({"ai": cfg, "message": "Configuration updated and saved"})


def _save_admin_settings(ai: dict[str, Any] | None) -> tuple[dict[str, Any], bool]:
    with _settings_lock:
        previous = config._get_ai_config()
        cfg = config._default_ai_config_from_env() if ai is None else previous.copy()
        _apply_ai_settings(cfg, ai)
        config._save_ai_config(cfg)
        config.runtime_ai_config = cfg
        return cfg, previous != cfg


def _apply_ai_settings(cfg: dict[str, Any], ai: dict[str, Any] | None) -> None:
    if isinstance(ai, dict):
        if "enabled" in ai:
            cfg["enabled"] = config._coerce_bool(ai["enabled"])
        if "model" in ai and isinstance(ai["model"], str) and ai["model"].strip():
            cfg["model"] = ai["model"].strip()
        if "temperature" in ai:
            try:
                t = float(ai["temperature"])
                cfg["temperature"] = max(0.0, min(2.0, t))
            except (TypeError, ValueError):
                pass
        if "max_output_tokens" in ai:
            cfg["max_output_tokens"] = config._coerce_max_output_tokens(
                ai["max_output_tokens"], cfg["max_output_tokens"]
            )
        if "default_artist" in ai and isinstance(ai["default_artist"], str):
            cfg["default_artist"] = ai["default_artist"].strip()
        if "artist_in_prompt" in ai:
            cfg["artist_in_prompt"] = config._coerce_bool(ai["artist_in_prompt"])
        if "default_copyright" in ai and isinstance(ai["default_copyright"], str):
            cfg["default_copyright"] = ai["default_copyright"].strip()
        # Re-check against the model chosen in this same request.
        cfg["reasoning_effort"] = config._coerce_reasoning_effort(
            ai.get("reasoning_effort", cfg["reasoning_effort"]), cfg["model"]
        )


@router.post("/admin/config/reset", response_class=JSONResponse)
async def reset_admin_config(
    request: Request,
    _: None = Depends(_verify_admin),
) -> JSONResponse:
    cfg, changed = await asyncio.to_thread(_save_admin_settings, None)
    if changed:
        await watcher.settings_changed(request)
    return JSONResponse({"ai": cfg, "message": "Configuration reset to defaults"})


def _is_blank(value: Any) -> bool:
    """Empty as the AI generator sees it: no tags, or whitespace-only text."""
    return not str(value or "").strip()


def _release_when_done(
    worker: asyncio.Task[Any], held: contextlib.ExitStack[Any]
) -> None:
    """Release what `held` holds (an image claim) once `worker` has finished."""
    worker.add_done_callback(lambda _done: held.close())


def _metadata_snapshot(path: Path) -> tuple[dict[str, Any], tuple[int, int, int]]:
    with sidecars.sidecar_mutation_lock.held():
        return sidecars._load_metadata(path, strict=True), ai_metadata._file_signature(
            path
        )


def _merge_regenerated(
    path: Path,
    original: dict[str, Any],
    candidate: dict[str, Any],
    generated: set[str],
    image_signature: tuple[int, int, int],
) -> dict[str, Any] | None:
    """Write a regeneration's changes onto the CURRENT sidecar and return it.

    The OpenAI request runs in a worker thread, so the admin may edit or
    approve the image meanwhile. Writing the pre-call candidate whole would
    undo that; overlay only fields the AI actually generated plus its
    provenance, under the mutation lock. `generated` includes a field even
    when a forced run returned the same value as before. A field edited during
    the request keeps the edit.
    """
    written = generated
    with sidecars.sidecar_mutation_lock.held():
        if image_signature == (0, 0, 0) or (
            ai_metadata._file_signature(path) != image_signature
        ):
            return None
        fresh = sidecars._load_metadata(path, strict=True)
        applied: set[str] = set()
        for f in written:
            if fresh.get(f) != original.get(f):
                continue  # edited while the request ran: the edit wins
            fresh[f] = candidate[f]
            applied.add(f)
        fresh["ai_details"] = candidate.get("ai_details", {})
        if generated & applied:
            fresh["ai_generated"] = True
        fresh["ai_fields"] = sorted(
            set(fresh.get("ai_fields", [])) | (generated & applied)
        )
        sidecars._write_sidecar(path, fresh)
        return fresh


def _merge_regenerated_and_reset(
    path: Path,
    original: dict[str, Any],
    candidate: dict[str, Any],
    generated: set[str],
    image_signature: tuple[int, int, int],
) -> dict[str, Any] | None:
    """Merge a regeneration and reset its watcher retry budget on success."""
    stored = _merge_regenerated(path, original, candidate, generated, image_signature)
    if stored is not None:
        ai_metadata._reset_auto_retry_budget(path)
    return stored


async def _merge_and_notify(
    request: Request,
    path: Path,
    original: dict[str, Any],
    candidate: dict[str, Any],
    generated: set[str],
    image_signature: tuple[int, int, int],
) -> dict[str, Any] | None:
    stored = await asyncio.to_thread(
        _merge_regenerated_and_reset,
        path,
        original,
        candidate,
        generated,
        image_signature,
    )
    if stored is not None:
        await watcher.changed(request, path.name)
    return stored


@router.post("/admin/ai/regenerate", response_class=JSONResponse)
async def regenerate_ai_metadata(
    request: Request,
    _: None = Depends(_verify_admin),
) -> JSONResponse:
    try:
        body = await request.json()
    except Exception:
        body = {}
    images = body.get("images") or []
    force = config._coerce_bool(body.get("force", False))
    preview = config._coerce_bool(body.get("preview", False))
    fields: list[str] | None
    if "fields" not in body or body.get("fields") is None:
        fields = None
    elif not isinstance(body.get("fields"), list):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="fields must be a JSON array. Supported values: title, description, caption, tags",
        )
    else:
        fields = list(
            dict.fromkeys(
                f
                for f in body["fields"]
                if f in ("title", "description", "caption", "tags")
            )
        )
        if not fields:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No supported fields provided. Use: title, description, caption, tags",
            )

    if not isinstance(images, list) or not images:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="No images provided"
        )

    updated = []
    errors = []
    for name in dict.fromkeys(str(name) for name in images):
        fname = sidecars._sanitize_filename(name)
        if not fname or not sidecars._allowed_image(fname):
            errors.append({"name": name, "error": "Unsupported or invalid filename"})
            continue
        path = sidecars._resolve_image_path(fname)
        if not path.exists():
            errors.append({"name": name, "error": "File not found"})
            continue
        claim = ai_metadata._claim_request(path)
        try:
            with contextlib.ExitStack() as held:
                claimed = held.enter_context(claim)
                if not claimed:
                    errors.append(
                        {
                            "name": fname,
                            "error": "An AI request for this image is already running",
                        }
                    )
                    continue

                # Work on a candidate copy so a failed AI call can never blank or
                # otherwise corrupt the stored sidecar.
                original, image_signature = await asyncio.to_thread(
                    _metadata_snapshot, path
                )
                candidate = copy.deepcopy(original)
                if force:
                    blank_fields = fields or ["title", "description", "caption", "tags"]
                    for f in blank_fields:
                        if f == "tags":
                            candidate["tags"] = []
                        else:
                            candidate[f] = ""
                # The OpenAI request blocks for seconds; keep it off the event
                # loop so the rest of the site keeps serving meanwhile.
                worker = asyncio.create_task(
                    asyncio.to_thread(
                        ai_metadata._populate_missing_metadata,
                        path,
                        candidate,
                        only_fields=fields,
                        persist=False,
                    )
                )
                try:
                    candidate = await asyncio.shield(worker)
                except asyncio.CancelledError:
                    # to_thread cannot stop a running worker. Keep this image
                    # claimed until it exits so cancellation cannot start a
                    # duplicate paid request for the same image. The worker
                    # releases the claim itself: waiting for it here would
                    # release early if this handler is cancelled again.
                    _release_when_done(worker, held.pop_all())
                    raise
                ai_status = (candidate.get("ai_details") or {}).get("status")
                if force and ai_status != "success":
                    errors.append(
                        {
                            "name": fname,
                            "error": "AI generation failed"
                            + (f" ({ai_status})" if ai_status else "")
                            + "; sidecar left unchanged",
                        }
                    )
                    continue
                if preview:
                    if force:
                        # The targets were blanked before the request. Never
                        # hand a blank back as a result: the review page puts
                        # it in the form and marks it AI-generated.
                        unfilled = [f for f in blank_fields if not candidate.get(f)]
                        if len(unfilled) == len(blank_fields):
                            errors.append(
                                {
                                    "name": fname,
                                    "error": "AI returned no "
                                    + ", ".join(unfilled)
                                    + "; nothing to preview",
                                }
                            )
                            continue
                        for f in unfilled:
                            candidate[f] = original.get(f, candidate[f])
                    updated.append(
                        {"name": fname, "metadata": candidate, "preview": True}
                    )
                else:
                    targets = fields or ["title", "description", "caption", "tags"]
                    generated = (
                        {
                            f
                            for f in targets
                            if candidate.get(f)
                            and (force or _is_blank(original.get(f)))
                        }
                        if ai_status == "success"
                        else set()
                    )
                    if force and not generated:
                        errors.append(
                            {
                                "name": fname,
                                "error": "AI returned none of the requested fields; "
                                "sidecar left unchanged",
                            }
                        )
                        continue

                    merge_worker = asyncio.create_task(
                        _merge_and_notify(
                            request,
                            path,
                            original,
                            candidate,
                            generated,
                            image_signature,
                        )
                    )
                    try:
                        stored = await asyncio.shield(merge_worker)
                    except asyncio.CancelledError:
                        # The merge thread may still be writing. Keep the
                        # image claimed until it has also reset the retry
                        # budget and finished.
                        _release_when_done(merge_worker, held.pop_all())
                        raise
                    if stored is None:
                        errors.append(
                            {
                                "name": fname,
                                "error": (
                                    "Image changed while AI generation was running; "
                                    "generated metadata discarded"
                                ),
                            }
                        )
                        continue
                    updated.append({"name": fname, "metadata": stored})
        except Exception:
            logger.exception("Failed to regenerate metadata for %s", fname)
            errors.append({"name": fname, "error": "Metadata regeneration failed"})

    pending = await watcher.get_pending_files(request)
    return JSONResponse({"updated": updated, "errors": errors, "pending": pending})


@dataclass
class _Ingress:
    saved: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    duplicates: list[dict[str, Any]] = field(default_factory=list)
    names: set[str] = field(default_factory=set)
    purges: set[str] = field(default_factory=set)

    def cache_purges(self) -> BackgroundTasks:
        tasks = BackgroundTasks()
        for name in self.purges:
            tasks.add_task(media.purge_public, name)
        return tasks


def _stage_source(source: Path | UploadFile, stage: Path) -> None:
    if isinstance(source, Path):
        shutil.copy2(source, stage)
        return
    if (getattr(source, "size", None) or 0) > config.MAX_UPLOAD_SIZE_BYTES:
        raise ValueError("Upload exceeds size limit")
    with stage.open("wb") as out:
        while chunk := source.file.read(config.UPLOAD_CHUNK_SIZE):
            if out.tell() + len(chunk) > config.MAX_UPLOAD_SIZE_BYTES:
                raise ValueError("Upload exceeds size limit")
            out.write(chunk)


def _sidecar_is_public(data: dict[str, Any]) -> bool:
    if "status" in data:
        return data["status"] == "approved"
    return config._coerce_bool(data.get("reviewed", False))


def _sidecar_owners(stems: Collection[str]) -> dict[str, set[str]]:
    owners: dict[str, set[str]] = {}
    if stems:
        # Extension case is significant on disk. Only inspect matching
        # entries; never read the metadata of unrelated artwork.
        for path in config.IMAGES_DIR.iterdir():
            if (
                path.stem in stems
                and sidecars._allowed_image(path.name)
                and not path.is_symlink()
                and path.is_file()
            ):
                owners.setdefault(path.stem, set()).add(path.name)
    return owners


class _RollbackFailed(OSError):
    pass


def _commit_group(group: list[tuple[Path, Path, bool | None]]) -> None:
    if len(group) == 1:
        target, stage, _ = group[0]
        os.replace(stage, target)
        return

    sidecar = group[0][0].with_suffix(".json")
    for path in {sidecar, *(target for target, _, _ in group)}:
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise OSError(f"Cannot replace non-regular file {path.name}")
    backup = Path(tempfile.mkdtemp(dir=config.IMAGES_DIR, prefix=".intake-recovery-"))
    previous = backup / sidecar.name
    touched: list[Path] = []
    keep_backup = False
    try:
        # Missing sidecars are private. Withhold the old metadata until
        # either all new pixels or all restored pixels are in place.
        final_sidecar = None
        if sidecar.exists():
            os.replace(sidecar, previous)
            final_sidecar = previous
        for target, stage, public in group:
            if public is not None:
                final_sidecar = stage
                continue
            if target.exists():
                os.replace(target, backup / target.name)
            touched.append(target)
            os.replace(stage, target)
        if final_sidecar is not None:
            os.replace(final_sidecar, sidecar)
    except OSError:
        try:
            for target in reversed(touched):
                original = backup / target.name
                if original.exists():
                    os.replace(original, target)
                else:
                    target.unlink(missing_ok=True)
            if previous.exists():
                os.replace(previous, sidecar)
        except OSError as exc:
            keep_backup = True
            raise _RollbackFailed(
                f"Artwork left private; originals retained at {backup}"
            ) from exc
        raise
    finally:
        if not keep_backup:
            shutil.rmtree(backup, ignore_errors=True)


def _publish_ingress(sources: Sequence[UploadFile | Path], force: bool) -> _Ingress:
    result = _Ingress()
    rejected: set[str] = set()
    groups: dict[str, list[tuple[Path, Path, bool | None]]] = {}
    targets: set[Path] = set()
    sidecar_stems: set[str] = set()
    with tempfile.TemporaryDirectory(dir=config.IMAGES_DIR, prefix=".intake-") as temp:
        for index, source in enumerate(sources):
            name = sidecars._sanitize_filename(
                source.name if isinstance(source, Path) else source.filename
            )
            if not name:
                continue
            is_json = Path(name).suffix.lower() == ".json"
            if not is_json and not sidecars._allowed_image(name):
                result.skipped.append(name)
                continue
            if is_json:
                name = str(Path(name).with_suffix(".json"))
            stage = Path(temp) / str(index)
            try:
                if (config.IMAGES_DIR / name).is_symlink():
                    raise ValueError("Cannot replace a symlink")
                target = sidecars._resolve_image_path(name)
                if target in targets:
                    raise ValueError("Multiple files have the same destination")
                targets.add(target)
                _stage_source(source, stage)
                public = None
                if is_json:
                    public = _sidecar_is_public(sidecars._read_sidecar(stage))
                    sidecar_stems.add(target.stem)
                groups.setdefault(target.stem, []).append((target, stage, public))
            except (OSError, ValueError) as exc:
                logger.warning("Cannot stage %s: %s", name, exc)
                result.skipped.append(name)
                rejected.add(Path(name).stem)

        with sidecars.sidecar_mutation_lock.held():
            owners = _sidecar_owners(
                sidecar_stems | {s for s, group in groups.items() if len(group) > 1}
            )
            for stem, group in groups.items():
                duplicates = set()
                for target, stage, public in group:
                    if public is None and not force and target.exists():
                        try:
                            size = target.stat().st_size
                        except FileNotFoundError:
                            continue
                        except OSError as exc:
                            logger.warning("Cannot inspect %s: %s", target.name, exc)
                            rejected.add(stem)
                            break
                        if size == stage.stat().st_size:
                            result.duplicates.append(
                                {
                                    "name": target.name,
                                    "existing_url": media.admin_url(
                                        target.name, config.THUMB_WIDTH
                                    ),
                                    "existing_size": size,
                                }
                            )
                            duplicates.add(target.name)
                if duplicates or stem in rejected:
                    result.skipped.extend(
                        t.name for t, _, _ in group if t.name not in duplicates
                    )
                    continue

                try:
                    purge: set[str] = set()
                    for target, _, public in group:
                        if public is False and owners.get(stem):
                            with contextlib.suppress(ValueError, FileNotFoundError):
                                if _sidecar_is_public(sidecars._read_sidecar(target)):
                                    purge = owners[stem]
                    _commit_group(group)
                except OSError as exc:
                    logger.warning("Cannot publish artwork %s: %s", stem, exc)
                    result.skipped.extend(t.name for t, _, _ in group)
                    if isinstance(exc, _RollbackFailed):
                        result.names.update(owners.get(stem, ()))
                        result.purges.update(owners.get(stem, ()))
                    continue
                result.saved.extend(target.name for target, _, _ in group)
                result.names.update(t.name for t, _, public in group if public is None)
                if stem in sidecar_stems:
                    result.names.update(owners.get(stem, ()))
                result.purges.update(purge)
    return result


async def _pending_after(
    request: Request, names: Collection[str]
) -> list[dict[str, Any]]:
    if names:
        return await watcher.changed(request, *names)
    return await watcher.get_pending_files(request)


@router.post("/admin/upload")
async def upload_images(
    request: Request,
    files: list[UploadFile] = File(...),
    force: bool = Query(False),
    _: None = Depends(_verify_admin),
) -> JSONResponse:
    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="No files uploaded"
        )
    result = await asyncio.to_thread(_publish_ingress, files, force)
    pending = await _pending_after(request, result.names)
    return JSONResponse(
        {
            "saved": result.saved,
            "skipped": result.skipped,
            "duplicates": result.duplicates,
            "message": (
                "Uploaded files successfully"
                if result.saved
                else "No supported files uploaded"
            ),
            "pending": pending,
        },
        background=result.cache_purges(),
    )


@router.post("/admin/import-path")
async def import_from_path(
    request: Request,
    path: str = Form(...),
    force: bool = Query(False),
    _: None = Depends(_verify_admin),
) -> JSONResponse:
    source_files = await asyncio.to_thread(_select_import_files, path)
    result = await asyncio.to_thread(_publish_ingress, source_files, force)
    pending = await _pending_after(request, result.names)
    return JSONResponse(
        {
            "copied": result.saved,
            "skipped": result.skipped,
            "duplicates": result.duplicates,
            "confirm_duplicates": len(source_files) == 1
            and len(result.duplicates) == 1
            and not force,
            "pending": pending,
        },
        background=result.cache_purges(),
    )


@router.get("/admin/review/{image_name}", response_class=HTMLResponse)
def preview_image_metadata(
    request: Request,
    image_name: str,
    _: None = Depends(_verify_admin),
) -> HTMLResponse:
    filename = sidecars._sanitize_filename(image_name)
    if not filename or not sidecars._allowed_image(filename):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image not found"
        )

    image_path = sidecars._resolve_image_path(filename)
    if not image_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image not found"
        )

    metadata = sidecars._load_metadata(image_path)

    current_status = metadata.get("status", "pending")
    siblings = sidecars.get_artwork_files(status_filter=current_status)
    sibling_names = [item["name"] for item in siblings]
    prev_image = None
    next_image = None
    if filename in sibling_names:
        idx = sibling_names.index(filename)
        if idx > 0:
            prev_image = sibling_names[idx - 1]
        if idx < len(sibling_names) - 1:
            next_image = sibling_names[idx + 1]

    return config.templates.TemplateResponse(
        request,
        "previewImageText.html",
        {
            "image_name": filename,
            "image_url": media.admin_url(filename),
            "display_url": media.admin_url(filename, config.DISPLAY_WIDTH),
            "metadata": metadata,
            "review_url": request.url_for("review_added_files"),
            "prev_image": prev_image,
            "next_image": next_image,
        },
    )


@router.post("/admin/metadata/{image_name}")
async def update_image_metadata(
    request: Request,
    image_name: str,
    title: str = Form(""),
    description: str = Form(""),
    caption: str = Form(""),
    tags: str = Form(""),
    artist: str = Form(""),
    copyright_info: str = Form("", alias="copyright"),
    collection: str = Form(""),
    collections: str | None = Form(None),
    ai_fields: str = Form(""),
    ai_generated: str = Form(""),
    action: str = Form("save"),
    _: None = Depends(_verify_admin),
) -> RedirectResponse:
    filename = sidecars._sanitize_filename(image_name)
    if not filename or not sidecars._allowed_image(filename):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image not found"
        )

    if action == "cancel":
        return RedirectResponse(
            url=request.url_for("review_added_files"),
            status_code=status.HTTP_303_SEE_OTHER,
        )

    image_path = sidecars._resolve_image_path(filename)
    if not image_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image not found"
        )

    tag_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else []
    clean_metadata = {
        "title": title.strip(),
        "description": description.strip(),
        "caption": caption.strip(),
        "tags": tag_list,
        "artist": artist.strip(),
        "copyright": copyright_info.strip(),
        "collection": collection.strip(),
    }
    # Fields regenerated via preview arrive as a hidden form field; union
    # them so provenance survives the preview-then-save flow.
    incoming_ai = {
        f.strip()
        for f in ai_fields.split(",")
        if f.strip() in ("title", "description", "caption", "tags")
    }
    mark_generated = bool(incoming_ai) or sidecars._coerce_bool(ai_generated)

    def _save_metadata() -> None:
        # Read-modify-write under the sidecar mutation lock (and off the
        # event loop): a concurrent AI persist or curation sync must not
        # land between our read and write, and the file lock must never
        # block request handling.
        with contextlib.ExitStack() as locks:
            if collections is not None:
                locks.enter_context(curation._registry_lock.held())
                known_slugs = {
                    c["id"]
                    for c in curation.load_collections().get("collections", [])
                    if c.get("id")
                }
                clean_metadata["collections"] = [
                    slug
                    for part in collections.split(",")
                    if (slug := part.strip()) in known_slugs
                ]
            locks.enter_context(sidecars.sidecar_mutation_lock.held())
            if not image_path.is_file():
                raise HTTPException(status_code=404, detail="Image not found")
            existing = sidecars._load_metadata(image_path, strict=True)
            prior_ai = set(existing.get("ai_fields", []))
            changed = {
                f
                for f in ("title", "description", "caption", "tags")
                if f in clean_metadata and clean_metadata[f] != existing.get(f)
            }
            existing["ai_fields"] = sorted((prior_ai - changed) | incoming_ai)
            if mark_generated:
                existing["ai_generated"] = True
            existing.update(clean_metadata)
            existing["status"] = "approved"
            sidecars._write_sidecar(image_path, existing)

    await asyncio.to_thread(_save_metadata)
    await watcher.changed(request, filename)

    return RedirectResponse(
        url=request.url_for("review_added_files"),
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/admin/unapprove/{image_name}", response_class=JSONResponse)
async def unapprove_image(
    image_name: str,
    background_tasks: BackgroundTasks,
    request: Request,
    _: None = Depends(_verify_admin),
) -> JSONResponse:
    """Move an approved image back to pending status."""
    if not sidecars._allowed_image(image_name):
        raise HTTPException(status_code=404, detail="Image not found")
    image_path = sidecars._resolve_image_path(image_name)
    if not image_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image not found"
        )

    def unpublish() -> set[str]:
        with sidecars.sidecar_mutation_lock.held():
            owners = _sidecar_owners({image_path.stem})
            _set_existing_status(image_path, "pending")
            return owners.get(image_path.stem, set())

    owners = await asyncio.to_thread(unpublish)
    await watcher.changed(request, image_name)
    for name in owners:
        background_tasks.add_task(media.purge_public, name)
    return JSONResponse({"status": "ok", "image": image_name, "new_status": "pending"})


@router.post("/admin/delete/{image_name}", response_class=JSONResponse)
async def soft_delete_image(
    image_name: str,
    background_tasks: BackgroundTasks,
    request: Request,
    _: None = Depends(_verify_admin),
) -> JSONResponse:
    """Soft-delete an image by moving it and its sidecar to .trash/."""
    if not sidecars._allowed_image(image_name):
        raise HTTPException(status_code=404, detail="Image not found")
    image_path = sidecars._resolve_image_path(image_name)
    if not image_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image not found"
        )

    def _move_to_trash() -> None:
        trash_dir = config.IMAGES_DIR / ".trash"
        trash_dir.mkdir(exist_ok=True)
        sidecar_path = image_path.with_suffix(".json")
        # Under the sidecar lock, so an AI write that has just checked the image
        # is still there finishes first and its sidecar is moved with the image.
        # This helper runs in a worker because acquiring the lock can block.
        with sidecars.sidecar_mutation_lock.held():
            if not image_path.is_file():
                raise HTTPException(status_code=404, detail="Image not found")
            owners = _sidecar_owners({image_path.stem})
            trash_name = image_path.name
            if (trash_dir / trash_name).exists() or (
                trash_dir / sidecar_path.name
            ).exists():
                trash_name = f"{image_path.stem}_{uuid4().hex}{image_path.suffix}"
            shutil.move(str(image_path), str(trash_dir / trash_name))
            if sidecar_path.exists() and not (
                owners.get(image_path.stem, set()) - {image_path.name}
            ):
                trash_sidecar = Path(trash_name).with_suffix(".json").name
                shutil.move(str(sidecar_path), str(trash_dir / trash_sidecar))

    await asyncio.to_thread(_move_to_trash)
    await asyncio.to_thread(media.remove_derivatives, image_path.name)
    await watcher.changed(request, image_name)
    background_tasks.add_task(media.purge_public, image_path.name)
    logger.info("Soft-deleted %s to .trash/", image_name)
    return JSONResponse({"status": "ok", "image": image_name, "action": "deleted"})


@router.get("/admin/api/sidecar/{image_name}")
def get_sidecar_json(
    image_name: str,
    _: None = Depends(_verify_admin),
) -> Response:
    """Return verbatim sidecar JSON for an image (admin-only, keeps path private)."""
    filename = sidecars._sanitize_filename(image_name)
    if not filename or not sidecars._allowed_image(filename):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image not found"
        )
    image_path = sidecars._resolve_image_path(filename)
    if not image_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image not found"
        )
    json_path = image_path.with_suffix(".json")
    if json_path.is_symlink() or not json_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Sidecar not found"
        )
    return Response(
        content=json_path.read_text(encoding="utf-8"),
        media_type="application/json",
    )


def _set_existing_status(image_path: Path, status: str) -> bool:
    with sidecars.sidecar_mutation_lock.held():
        if not image_path.is_file():
            raise HTTPException(status_code=404, detail="Image not found")
        data = sidecars._load_metadata(image_path, strict=True)
        if status == "approved" and (
            not image_path.with_suffix(".json").is_file()
            or data.get("status") != "pending"
        ):
            return False
        data["status"] = status
        sidecars._write_sidecar(image_path, data)
        return True


@router.post("/admin/api/accept-all", response_class=JSONResponse)
async def accept_all_pending(
    request: Request,
    _: None = Depends(_verify_admin),
) -> JSONResponse:
    """Approve all pending images with their current metadata."""
    pending = await watcher.get_pending_files(request)
    approved: list[str] = []
    for item in pending:
        name = item.get("name", "")
        if not name:
            continue
        try:
            image_path = sidecars._resolve_image_path(name)
            if await asyncio.to_thread(_set_existing_status, image_path, "approved"):
                approved.append(name)
        except Exception:
            logger.warning("Failed to approve %s", name, exc_info=True)
    if approved:
        await watcher.changed(request, *approved)
    return JSONResponse({"approved": approved, "count": len(approved)})
