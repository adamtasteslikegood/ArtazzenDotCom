import asyncio
import json
import threading
from types import SimpleNamespace

from PIL import Image

from app import ai_metadata, config, media, watcher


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
