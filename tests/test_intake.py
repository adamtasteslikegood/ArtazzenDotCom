import asyncio
import json
import threading
import time
from contextvars import ContextVar
from types import SimpleNamespace

from PIL import Image, ImageCms

from app import ai_metadata, config, curation, media, watcher


def test_rgb_webp_retains_color_profile_not_catalog_text(tmp_path, monkeypatch):
    path = tmp_path / "profiled.jpg"
    monkeypatch.setattr(config, "IMAGES_DIR", tmp_path)
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    exif = Image.Exif()
    exif[270] = "Private source description"
    Image.new("RGB", (32, 24)).save(path, icc_profile=profile, exif=exif)
    original = path.read_bytes()
    media.ensure_derivatives(path)
    assert path.read_bytes() == original
    with Image.open(media.derivative_path(path.name, config.THUMB_WIDTH)) as thumb:
        assert thumb.info["icc_profile"] == profile
        assert 270 not in thumb.getexif()


async def test_idle_and_ordinary_reads_never_request_discovery(monkeypatch):
    listings = []
    monkeypatch.setattr(watcher, "_list_names", lambda: listings.append(True) or set())
    intake = watcher.Intake()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(intake=intake)))
    await intake.start()
    try:
        await intake.idle()
        for _ in range(3):
            assert await watcher.get_pending_files(request) == []
            await asyncio.sleep(3.5)
        assert listings == [True]
    finally:
        await intake.close()


async def test_events_during_processing_coalesce_without_losing_last(monkeypatch):
    entered, release = threading.Event(), threading.Event()
    processed = []

    def process(name):
        processed.append(name)
        entered.set()
        assert release.wait(3)

    monkeypatch.setattr(watcher, "_process_file", process)
    monkeypatch.setattr(watcher, "_list_names", lambda: {"one.png"})
    intake = watcher.Intake()
    await intake.start()
    try:
        assert await asyncio.to_thread(entered.wait, 2)
        await asyncio.wait_for(intake.changed(*["one.png"] * 10), 1)
        await intake.changed("two.png")
        release.set()
        await asyncio.wait_for(intake.idle(), 2)
        assert processed.count("one.png") == 2
        assert processed.count("two.png") == 1
    finally:
        release.set()
        await intake.close()


async def test_intake_reuses_and_releases_its_image_thread(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "IMAGES_DIR", tmp_path)
    current_batch = ContextVar("current_batch")
    seen = []

    def process(name):
        seen.append((threading.current_thread(), current_batch.get(), name))

    monkeypatch.setattr(watcher, "_process_file", process)
    intake = watcher.Intake()
    try:
        for name in ("one.jpg", "two.png"):
            token = current_batch.set(name)
            try:
                await intake.changed(name)
                await intake.idle()
            finally:
                current_batch.reset(token)
        worker = seen[0][0]
        assert seen == [(worker, "one.jpg", "one.jpg"), (worker, "two.png", "two.png")]
    finally:
        await intake.close()
    assert not worker.is_alive()


async def test_reconcile_out_of_band_files_and_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "IMAGES_DIR", tmp_path)
    monkeypatch.setattr(ai_metadata, "_get_openai_api_key", lambda: None)
    intake = watcher.Intake()
    await intake.start()
    try:
        await intake.idle()
        path = tmp_path / "external.png"
        Image.new("RGBA", (24, 32)).save(path)
        request = SimpleNamespace(
            app=SimpleNamespace(state=SimpleNamespace(intake=intake))
        )
        assert not await watcher.get_pending_files(request)
        assert not path.with_suffix(".json").exists()
        await watcher.reconcile(request)
        await intake.idle()
        assert intake.pending[path.name]["metadata"]["status"] == "pending"
        assert media.derivative_path(path.name, config.THUMB_WIDTH).is_file()
        sidecar = path.with_suffix(".json")
        data = json.loads(sidecar.read_text())
        data.update(status="hidden", title="Kept by the curator")
        sidecar.write_text(json.dumps(data))
    finally:
        await intake.close()

    late = tmp_path / "during-downtime.jpg"
    Image.new("RGB", (24, 32)).save(late)
    restarted = watcher.Intake()
    await restarted.start()
    try:
        await restarted.idle()
        assert set(restarted.pending) == {late.name}
        assert json.loads(sidecar.read_text()) == data
    finally:
        await restarted.close()


async def test_automatic_work_resumes_after_interactive_claim(tmp_path, monkeypatch):
    path = tmp_path / "busy.png"
    Image.new("RGB", (32, 24)).save(path)
    monkeypatch.setattr(config, "IMAGES_DIR", tmp_path)
    monkeypatch.setattr(ai_metadata, "_get_openai_api_key", lambda: None)
    intake = watcher.Intake()
    try:
        with ai_metadata._claim_request(path):
            await intake.start()
            await intake.idle()
            assert not path.with_suffix(".json").exists()
        await asyncio.sleep(0)
        await intake.idle()
        assert path.with_suffix(".json").is_file()
    finally:
        await intake.close()


async def test_shared_sidecar_change_updates_all_known_owners(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "IMAGES_DIR", tmp_path)
    monkeypatch.setattr(ai_metadata, "_get_openai_api_key", lambda: None)
    for filename in ("one.JPG", "one.png"):
        Image.new("RGB", (32, 24)).save(tmp_path / filename)
    intake = watcher.Intake()
    await intake.start()
    try:
        await intake.idle()
        assert set(intake.pending) == {"one.JPG", "one.png"}
        (tmp_path / "one.json").write_text('{"status":"hidden"}')
        await intake.changed("one.png")
        assert not intake.pending
    finally:
        await intake.close()


def test_scheduling_preserves_fresh_retry_budget_after_replacement(
    tmp_path, monkeypatch
):
    path = tmp_path / "replaced.png"
    path.write_bytes(b"first image")
    old_attempt = time.time() - 1000
    key = ai_metadata._retry_key(path)
    monkeypatch.setitem(
        ai_metadata._auto_retries,
        key,
        (ai_metadata._file_signature(path), 1, old_attempt),
    )
    monkeypatch.setattr(config, "runtime_ai_config", {"enabled": True})
    monkeypatch.setattr(config, "AI_MAX_RETRIES", 1)
    monkeypatch.setattr(ai_metadata, "_get_openai_api_key", lambda: True)
    path.write_bytes(b"a new replacement")
    data = {"ai_details": {"status": "error_http", "attempted_at": old_attempt}}
    assert ai_metadata._next_retry_delay(path, data) is not None
    assert ai_metadata._auto_retry_due(path, data)
    assert ai_metadata._auto_retries[key][1] == 0


def test_sidecar_created_after_series_assignment_mirrors_registry(
    tmp_path, monkeypatch
):
    path = tmp_path / "waiting.png"
    Image.new("RGB", (32, 24)).save(path)
    monkeypatch.setattr(config, "IMAGES_DIR", tmp_path)
    monkeypatch.setattr(config, "runtime_ai_config", {"enabled": False})
    curation.upsert_collection({"id": "edits", "title": "Edits"})
    curation.upsert_series(
        {"id": "first", "title": "First", "collection": "edits", "images": [path.name]}
    )
    watcher._process_file(path.name)
    assert json.loads(path.with_suffix(".json").read_text())["series"] == ["first"]
