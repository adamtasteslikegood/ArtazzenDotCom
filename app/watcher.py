"""Single-instance, event-driven image intake. No work runs on idle reads."""

import asyncio
import logging
import os
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from contextvars import copy_context
from functools import partial
from itertools import islice
from typing import Any, Literal

from fastapi import Request

from app import ai_metadata, config, curation, media, sidecars

logger = logging.getLogger(__name__)
Row = dict[str, Any]


def _list_names() -> set[str]:
    with os.scandir(config.IMAGES_DIR) as entries:
        names = {
            entry.name
            for entry in entries
            if sidecars._allowed_image(entry.name)
            and entry.is_file(follow_symlinks=False)
        }
    ai_metadata._prune_auto_retries([config.IMAGES_DIR / name for name in names])
    return names


def _read_rows(names: tuple[str, ...]) -> dict[str, Row | None]:
    rows: dict[str, Row | None] = {}
    for name in names:
        try:
            path = sidecars._resolve_image_path(name)
            if not path.is_file() or (config.IMAGES_DIR / name).is_symlink():
                continue
            rows[name] = None
            data = sidecars._load_metadata(path, strict=True)
            if data.get("status") == "pending":
                rows[name] = {
                    "name": name,
                    "url": media.admin_url(name),
                    "thumb_url": media.admin_url(name, config.THUMB_WIDTH),
                    "metadata": data,
                    "detected_at": data.get("detected_at"),
                    "sidecar_exists": path.with_suffix(".json").exists(),
                }
        except Exception as exc:
            logger.warning("Cannot index %s: %s", name, exc)
    return rows


def _process_file(name: str) -> float | Literal["busy"] | None:
    """Process one committed image, reporting when the consumer should retry."""
    path = sidecars._resolve_image_path(name)
    if (config.IMAGES_DIR / name).is_symlink() or not path.is_file():
        ai_metadata._reset_auto_retry_budget(path)
        return None
    if media.ensure_derivatives(path):
        media.purge_pages()  # pages cached without these previews show a placeholder
    with ai_metadata._claim_request(path) as claimed:
        if not claimed:
            return "busy"
        if not path.with_suffix(".json").exists():
            curation.ensure_intake_sidecar(path)
        with sidecars.sidecar_mutation_lock.held():
            if not path.is_file():
                return None
            data = sidecars._load_metadata(path, strict=True)
        if ai_metadata._auto_retry_due(path, data):
            data = ai_metadata._populate_missing_metadata(path, data)
            if data.get("status") == "approved":
                media.purge_pages()
        if ai_metadata._has_missing_ai_fields(data):
            return ai_metadata._next_retry_delay(path, data)
    return None


class Intake:
    """One loop-owned consumer; serialized image work stays on one thread."""

    def __init__(self) -> None:
        self._image_executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="gallery-intake"
        )
        self.pending: dict[str, Row] = {}
        self._owners: dict[str, set[str]] = {}
        self._queue: OrderedDict[str, None] = OrderedDict()
        self._retries: dict[str, asyncio.TimerHandle] = {}
        self._discover_requested = False
        self._closed = False
        self._worker: asyncio.Task | None = None
        self._index_lock = asyncio.Lock()

    async def start(self) -> None:
        self.request_reconcile()

    def _wake(self) -> None:
        if not self._closed and (self._worker is None or self._worker.done()):
            self._worker = asyncio.create_task(self._drain())

    def request_reconcile(self) -> None:
        self._discover_requested = True
        self._wake()

    async def _refresh(self, names: tuple[str, ...]) -> None:
        async with self._index_lock:
            related = set(names)
            for name in names:
                related.update(self._owners.get(os.path.splitext(name)[0], ()))
            rows = await asyncio.to_thread(_read_rows, tuple(related))
            for name in related:
                stem = os.path.splitext(name)[0]
                if name in rows:
                    self._owners.setdefault(stem, set()).add(name)
                elif stem in self._owners:
                    self._owners[stem].discard(name)
                    if not self._owners[stem]:
                        del self._owners[stem]
                row = rows.get(name)
                if row is None:
                    self.pending.pop(name, None)
                else:
                    self.pending[name] = row

    async def changed(self, *names: str) -> None:
        names = tuple(dict.fromkeys(n for n in names if sidecars._allowed_image(n)))
        if names:
            media.purge_pages()  # a committed change may alter any public page
            self._queue.update(dict.fromkeys(names))
            self._wake()
            await self._refresh(names)

    def _retry(self, name: str) -> None:
        if self._closed:
            return
        timer = self._retries.pop(name, None)
        if timer:
            timer.cancel()
        self._queue[name] = None
        self._wake()

    def _released(self, loop: asyncio.AbstractEventLoop, name: str) -> None:
        if not self._closed:
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(self._retry, name)

    async def _discover(self) -> None:
        names = await asyncio.to_thread(_list_names)
        for owners in self._owners.values():
            names.update(owners)
        items = iter(sorted(names | self._retries.keys()))
        while batch := tuple(islice(items, 64)):
            if self._closed:
                return
            self._queue.update(dict.fromkeys(batch))
            await self._refresh(batch)

    async def _drain(self) -> None:
        while not self._closed:
            if not self._queue and self._discover_requested:
                self._discover_requested = False
                try:
                    await self._discover()
                except OSError as exc:
                    logger.warning("Cannot discover images: %s", exc)
            if not self._queue:
                if self._discover_requested:
                    continue
                return
            name, _ = self._queue.popitem(last=False)
            timer = self._retries.pop(name, None)
            if timer:
                timer.cancel()
            try:
                loop = asyncio.get_running_loop()
                delay = await loop.run_in_executor(
                    self._image_executor, copy_context().run, _process_file, name
                )
                if delay == "busy":
                    wake = partial(self._released, loop, name)
                    await asyncio.to_thread(
                        ai_metadata.after_current_request,
                        config.IMAGES_DIR / name,
                        wake,
                    )
                elif delay is not None and not self._closed:
                    self._retries[name] = loop.call_later(delay, self._retry, name)
            except Exception as exc:
                logger.warning("Cannot process %s; reconcile to retry: %s", name, exc)
            await self._refresh((name,))

    async def idle(self) -> None:
        if self._worker:
            await asyncio.shield(self._worker)

    async def close(self) -> None:
        self._closed = True
        for timer in self._retries.values():
            timer.cancel()
        self._retries.clear()
        try:
            await self.idle()
        finally:
            await asyncio.to_thread(self._image_executor.shutdown)


async def get_pending_files(request: Request) -> list[Row]:
    intake = getattr(request.app.state, "intake", None)
    return list(intake.pending.values()) if intake else []


async def changed(request: Request, *names: str) -> list[Row]:
    await request.app.state.intake.changed(*names)
    return await get_pending_files(request)


async def reconcile(request: Request) -> None:
    request.app.state.intake.request_reconcile()


settings_changed = reconcile
