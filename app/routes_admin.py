"""Admin dashboard, review, upload, import, config, and curation routes."""

import asyncio
import contextlib
import copy
import logging
import os
import shutil
import time
from pathlib import Path, PurePosixPath
from typing import Any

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
async def admin_home(
    request: Request,
    pending_images: list[dict[str, Any]] = Depends(get_pending_files),
    _: None = Depends(_verify_admin),
) -> HTMLResponse:
    """Render the admin review dashboard."""
    gallery_images = media.list_artworks(status_filter="approved")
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
async def review_added_files(
    request: Request,
    pending_images: list[dict[str, Any]] = Depends(get_pending_files),
    _: None = Depends(_verify_admin),
) -> HTMLResponse:
    """Render the admin review dashboard. Alias for /admin."""
    gallery_images = media.list_artworks(status_filter="approved")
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
async def api_new_files(
    pending: list[dict[str, Any]] = Depends(get_pending_files),
    _: None = Depends(_verify_admin),
) -> JSONResponse:
    """Return pending and gallery files as JSON."""
    gallery = media.list_artworks(status_filter="approved")
    return JSONResponse({"pending": pending, "gallery": gallery})


@router.get("/admin/image/{image_name}")
async def admin_image(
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
async def list_collections(_: None = Depends(_verify_admin)) -> JSONResponse:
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
            await asyncio.to_thread(curation.delete_collection, slug)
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
async def list_series(_: None = Depends(_verify_admin)) -> JSONResponse:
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
    try:
        if action in ("create", "update", "reorder"):
            entry = await asyncio.to_thread(curation.upsert_series, payload)
            return JSONResponse({"status": "ok", "series": entry})
        if action == "delete":
            slug = str(payload.get("id") or "").strip()
            await asyncio.to_thread(curation.delete_series, slug)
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
    cfg = config._get_ai_config()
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
    config.runtime_ai_config = cfg
    config._save_ai_config(cfg)
    return JSONResponse({"ai": cfg, "message": "Configuration updated and saved"})


@router.post("/admin/config/reset", response_class=JSONResponse)
async def reset_admin_config(
    request: Request,
    _: None = Depends(_verify_admin),
) -> JSONResponse:
    cfg = config._default_ai_config_from_env()
    config.runtime_ai_config = cfg
    config._save_ai_config(cfg)
    return JSONResponse({"ai": cfg, "message": "Configuration reset to defaults"})


def _is_blank(value: Any) -> bool:
    """Empty as the AI generator sees it: no tags, or whitespace-only text."""
    return not str(value or "").strip()


def _release_when_done(
    worker: asyncio.Task[Any], held: contextlib.ExitStack[Any]
) -> None:
    """Release what `held` holds (an image claim) once `worker` has finished."""
    worker.add_done_callback(lambda _done: held.close())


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
        fresh = sidecars._load_metadata(path)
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
    for name in images:
        fname = sidecars._sanitize_filename(str(name))
        if not fname or not sidecars._allowed_image(fname):
            errors.append({"name": name, "error": "Unsupported or invalid filename"})
            continue
        path = sidecars._resolve_image_path(fname)
        if not path.exists():
            errors.append({"name": name, "error": "File not found"})
            continue
        # A writing regeneration and the watcher must not send the same image
        # at once: that pays twice and the later merge replaces the other's
        # ai_details. Previews write nothing and stay independent, so the
        # review page's per-field AI buttons can run side by side.
        claim = (
            contextlib.nullcontext(True)
            if preview
            else ai_metadata._claim_request(path)
        )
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
                original = sidecars._load_metadata(path)
                image_signature = ai_metadata._file_signature(path)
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
                        asyncio.to_thread(
                            _merge_regenerated_and_reset,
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

    if preview:
        # A preview must not write anything — refresh_pending_files scans,
        # and the scan may AI-populate and persist OTHER pending sidecars.
        # Serve the cached list instead (the watcher keeps it fresh).
        pending = getattr(request.app.state, "pending_images", [])
    else:
        pending = await watcher.refresh_pending_files(request)
    return JSONResponse({"updated": updated, "errors": errors, "pending": pending})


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

    saved: list[str] = []
    skipped: list[str] = []
    duplicates: list[dict[str, Any]] = []

    for upload in files:
        filename = sidecars._sanitize_filename(upload.filename)
        if not filename:
            continue
        suffix = Path(filename).suffix.lower()
        if not sidecars._allowed_image(filename) and suffix != ".json":
            skipped.append(filename)
            continue

        destination = sidecars._resolve_image_path(filename)

        if not force and destination.exists() and sidecars._allowed_image(filename):
            existing_size = destination.stat().st_size
            upload_size_check = getattr(upload, "size", None)
            if upload_size_check is not None and upload_size_check == existing_size:
                duplicates.append(
                    {
                        "name": filename,
                        "existing_url": media.admin_url(filename, config.THUMB_WIDTH),
                        "existing_size": existing_size,
                    }
                )
                upload.file.close()
                continue

        try:
            # Fast pre-check using Content-Length / spooled size when available
            upload_size = getattr(upload, "size", None)
            if upload_size is not None and upload_size > config.MAX_UPLOAD_SIZE_BYTES:
                logger.warning(
                    "Upload rejected: %s exceeds size limit (%d MB)",
                    filename,
                    config.MAX_UPLOAD_SIZE_BYTES // config.BYTES_PER_MB,
                )
                skipped.append(filename)
                continue
            # Stream to disk in chunks to avoid holding entire files in memory
            bytes_written = 0
            exceeded = False
            with destination.open("wb") as buffer:
                while True:
                    chunk = await upload.read(config.UPLOAD_CHUNK_SIZE)
                    if not chunk:
                        break
                    bytes_written += len(chunk)
                    if bytes_written > config.MAX_UPLOAD_SIZE_BYTES:
                        exceeded = True
                        break
                    buffer.write(chunk)
            if exceeded:
                destination.unlink(missing_ok=True)
                logger.warning(
                    "Upload rejected: %s exceeds size limit (%d MB)",
                    filename,
                    config.MAX_UPLOAD_SIZE_BYTES // config.BYTES_PER_MB,
                )
                skipped.append(filename)
                continue
            saved.append(filename)
            if sidecars._allowed_image(filename):
                # Ensure sidecar exists for newly uploaded images
                sidecars._ensure_sidecar(
                    destination, sidecars._load_metadata(destination)
                )
                await asyncio.to_thread(
                    media.ensure_derivatives, destination, force=True
                )
        except OSError as exc:
            logger.error("Failed to save %s: %s", filename, exc)
            skipped.append(filename)
        finally:
            upload.file.close()

    message = "Uploaded files successfully" if saved else "No supported files uploaded"
    pending = await watcher.refresh_pending_files(request)
    return JSONResponse(
        {
            "saved": saved,
            "skipped": skipped,
            "duplicates": duplicates,
            "message": message,
            "pending": pending,
        }
    )


@router.post("/admin/import-path")
async def import_from_path(
    request: Request,
    path: str = Form(...),
    force: bool = Query(False),
    _: None = Depends(_verify_admin),
) -> JSONResponse:
    source_files = _select_import_files(path)

    copied: list[str] = []
    skipped: list[str] = []
    duplicates: list[dict[str, Any]] = []

    # Treat an imported image and its same-stem sidecar as one unit. Without
    # this pre-pass, a duplicate image could be skipped while the later .json
    # copy silently replaced the existing artwork's metadata.
    duplicate_image_stems: set[str] = set()
    if not force:
        for file_path in source_files:
            target_name = sidecars._sanitize_filename(file_path.name)
            if not target_name or not sidecars._allowed_image(target_name):
                continue
            target = sidecars._resolve_image_path(target_name)
            if target.exists() and file_path.stat().st_size == target.stat().st_size:
                duplicate_image_stems.add(Path(target_name).stem)

    for file_path in source_files:
        target_name = sidecars._sanitize_filename(file_path.name)
        if target_name and (
            sidecars._allowed_image(target_name) or file_path.suffix.lower() == ".json"
        ):
            target = sidecars._resolve_image_path(target_name)

            if (
                not force
                and file_path.suffix.lower() == ".json"
                and Path(target_name).stem in duplicate_image_stems
            ):
                skipped.append(target_name)
                continue

            if not force and target.exists() and sidecars._allowed_image(target_name):
                source_size = file_path.stat().st_size
                existing_size = target.stat().st_size
                if source_size == existing_size:
                    duplicates.append(
                        {
                            "name": target_name,
                            "existing_url": media.admin_url(
                                target_name, config.THUMB_WIDTH
                            ),
                            "existing_size": existing_size,
                        }
                    )
                    continue

            try:
                shutil.copy2(file_path, target)
                copied.append(target_name)
                if sidecars._allowed_image(target_name):
                    sidecars._ensure_sidecar(target, sidecars._load_metadata(target))
                    # copy2 keeps the source mtime, so freshness checks cannot
                    # tell a re-import apart: always rebuild.
                    await asyncio.to_thread(
                        media.ensure_derivatives, target, force=True
                    )
            except OSError as exc:
                logger.error("Failed to copy %s: %s", file_path, exc)
                skipped.append(target_name)
        else:
            skipped.append(target_name)

    confirm_duplicates = len(source_files) == 1 and len(duplicates) == 1 and not force
    pending = await watcher.refresh_pending_files(request)
    return JSONResponse(
        {
            "copied": copied,
            "skipped": skipped,
            "duplicates": duplicates,
            "confirm_duplicates": confirm_duplicates,
            "pending": pending,
        }
    )


@router.get("/admin/review/{image_name}", response_class=HTMLResponse)
async def preview_image_metadata(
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
    sidecars._ensure_sidecar(image_path, metadata)
    # Opening the page never calls OpenAI (a GET has no side effects): the
    # watcher fills empty fields within its retry limit, and the page's AI
    # buttons regenerate a field on request.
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
    _pending_refresh: list[dict[str, Any]] = Depends(get_pending_files),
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
        "title": title.strip() or image_path.stem,
        "description": description.strip(),
        "caption": caption.strip(),
        "tags": tag_list,
        "artist": artist.strip(),
        "copyright": copyright_info.strip(),
        "collection": collection.strip(),
    }
    # Collections are hand-curated: only touch memberships when the field is
    # actually submitted (absent != empty; "" is a deliberate clear-all).
    if collections is not None:
        known_slugs = {
            c.get("id")
            for c in curation.load_collections().get("collections", [])
            if c.get("id")
        }
        collection_slugs = [
            s for s in (part.strip() for part in collections.split(",")) if s
        ]
        clean_metadata["collections"] = [
            s for s in collection_slugs if s in known_slugs
        ]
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
        with sidecars.sidecar_mutation_lock.held():
            existing = sidecars._load_metadata(image_path)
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

    return RedirectResponse(
        url=request.url_for("review_added_files"),
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/admin/unapprove/{image_name}", response_class=JSONResponse)
async def unapprove_image(
    image_name: str,
    background_tasks: BackgroundTasks,
    _: None = Depends(_verify_admin),
) -> JSONResponse:
    """Move an approved image back to pending status."""
    image_path = sidecars._resolve_image_path(image_name)
    if not image_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image not found"
        )
    await asyncio.to_thread(sidecars._set_status_sidecar, image_path, "pending")
    background_tasks.add_task(media.purge_public, image_path.name)
    return JSONResponse({"status": "ok", "image": image_name, "new_status": "pending"})


@router.post("/admin/delete/{image_name}", response_class=JSONResponse)
async def soft_delete_image(
    image_name: str,
    background_tasks: BackgroundTasks,
    _: None = Depends(_verify_admin),
) -> JSONResponse:
    """Soft-delete an image by moving it and its sidecar to .trash/."""
    image_path = sidecars._resolve_image_path(image_name)
    if not image_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Image not found"
        )

    def _move_to_trash() -> None:
        trash_dir = config.IMAGES_DIR / ".trash"
        trash_dir.mkdir(exist_ok=True)
        sidecar_path = image_path.with_suffix(".json")
        trash_name = image_path.name
        if (trash_dir / trash_name).exists():
            stem, suffix = image_path.stem, image_path.suffix
            trash_name = f"{stem}_{int(time.time())}{suffix}"
        # Under the sidecar lock, so an AI write that has just checked the image
        # is still there finishes first and its sidecar is moved with the image.
        # This helper runs in a worker because acquiring the lock can block.
        with sidecars.sidecar_mutation_lock.held():
            shutil.move(str(image_path), str(trash_dir / trash_name))
            if sidecar_path.exists():
                trash_sidecar = Path(trash_name).with_suffix(".json").name
                shutil.move(str(sidecar_path), str(trash_dir / trash_sidecar))

    await asyncio.to_thread(_move_to_trash)
    media.remove_derivatives(image_path.name)
    background_tasks.add_task(media.purge_public, image_path.name)
    logger.info("Soft-deleted %s to .trash/", image_name)
    return JSONResponse({"status": "ok", "image": image_name, "action": "deleted"})


@router.get("/admin/api/sidecar/{image_name}")
async def get_sidecar_json(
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
    if not json_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Sidecar not found"
        )
    return Response(
        content=json_path.read_text(encoding="utf-8"),
        media_type="application/json",
    )


@router.post("/admin/api/accept-all", response_class=JSONResponse)
async def accept_all_pending(
    request: Request,
    _: None = Depends(_verify_admin),
) -> JSONResponse:
    """Approve all pending images with their current metadata."""
    pending = getattr(request.app.state, "pending_images", None)
    if pending is None:
        pending = await watcher.refresh_pending_files(request)
    approved: list[str] = []
    for item in pending:
        name = item.get("name", "")
        if not name:
            continue
        try:
            image_path = sidecars._resolve_image_path(name)
            if image_path.exists():
                await asyncio.to_thread(
                    sidecars._set_status_sidecar, image_path, "approved"
                )
                approved.append(name)
        except Exception:
            logger.warning("Failed to approve %s", name, exc_info=True)
    return JSONResponse({"approved": approved, "count": len(approved)})
