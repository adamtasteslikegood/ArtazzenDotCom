import threading
import time
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from upscaler import analysis, image_runner
from upscaler.app import create_app
from upscaler.config import Settings
from upscaler.jobs import get_job
from upscaler.replicate import ReplicateClient

from tests.conftest import auth_header
from tests.patterns import periodic, png, srgb_icc
from tests.test_jobs import master_image, prepare, upload, wait_for


@pytest.fixture
def isolated_client(settings, storage, fake_replicate):
    settings = replace(settings, isolate_image_jobs=True)
    replicate = ReplicateClient(settings, transport=httpx.MockTransport(fake_replicate))
    with TestClient(
        create_app(settings=settings, storage=storage, replicate=replicate)
    ) as c:
        c.headers.update(auth_header())
        yield c


def test_isolation_requires_opt_in(monkeypatch):
    monkeypatch.delenv("UPSCALER_ISOLATE_IMAGE_JOBS", raising=False)
    assert not Settings.from_env().isolate_image_jobs
    monkeypatch.setenv("UPSCALER_ISOLATE_IMAGE_JOBS", "1")
    assert Settings.from_env().isolate_image_jobs


@pytest.mark.parametrize("kind", ["print", "seamless", "tile"])
def test_isolated_job_keeps_pixels_out_of_web_process(
    isolated_client, client, storage, fake_replicate, monkeypatch, kind
):
    import_id = upload(client, png(periodic(200, 150), icc_profile=srgb_icc()))
    baseline_id = prepare(client, import_id, kind, 2)

    def artifacts(prefix):
        return {
            Path(key).name: storage.get_bytes(key) for key in storage.list_names(prefix)
        }

    baseline_staging = artifacts(f"staging/{baseline_id}/")
    client.post(f"/jobs/{baseline_id}/confirm")
    assert wait_for(client, baseline_id)["state"] == "done"
    baseline_results = artifacts(f"results/{baseline_id}/")
    request_count = len(fake_replicate.requests)

    def unexpected_parent_work(*args):
        pytest.fail("pixel work ran in the web process")

    monkeypatch.setattr(analysis, "seam_report", unexpected_parent_work)
    monkeypatch.setattr(analysis, "crop_box", unexpected_parent_work)
    c = isolated_client
    job_id = prepare(c, import_id, kind, 2)
    assert artifacts(f"staging/{job_id}/") == baseline_staging
    assert len(fake_replicate.requests) == request_count
    c.post(f"/jobs/{job_id}/confirm")
    job = wait_for(c, job_id)
    assert job["state"] == "done", job["error"]
    assert master_image(storage, job).size == tuple(n * 2 for n in job["base"])
    assert ("proof" in job["results"]) == (kind != "print")
    assert artifacts(f"results/{job_id}/") == baseline_results


@pytest.mark.parametrize("phase", ["prepare", "postprocess"])
def test_dead_worker_does_not_publish_partial_results(
    isolated_client, storage, fake_replicate, monkeypatch, phase
):
    c = isolated_client
    import_id = upload(c, png(periodic(200, 150)))
    spawn = image_runner.subprocess.Popen
    dirs = []

    def kill_worker(args, **kwargs):
        proc = spawn(args, **kwargs)
        if args[-2] == phase:
            dirs.append(Path(args[-1]))
            proc.kill()
        return proc

    monkeypatch.setattr(image_runner.subprocess, "Popen", kill_worker)
    if phase == "prepare":
        resp = c.post("/jobs/prepare", data={"import_id": import_id, "kind": "print"})
        assert "prepare image worker exited" in resp.text
        assert storage.list_names("staging/") == storage.list_names("jobs/") == []
        assert not fake_replicate.requests
    else:
        job_id = prepare(c, import_id)
        c.post(f"/jobs/{job_id}/confirm")
        job = wait_for(c, job_id)
        assert job["state"] == "error"
        assert "postprocess image worker exited" in job["error"]
        assert not job["results"] and storage.list_names("results/") == []
        assert storage.list_names("staging/")
        assert not any("/cancel" in str(r.url) for r in fake_replicate.requests)
    assert dirs and not dirs[0].exists()


def test_cancelling_local_work_reaps_child_and_cleans_staging(
    isolated_client, storage, fake_replicate, monkeypatch
):
    c = isolated_client
    job_id = prepare(c, upload(c, png(periodic(200, 150))))
    spawn = image_runner.subprocess.Popen
    started = threading.Event()
    children = []

    def slow_worker(args, **kwargs):
        child = spawn([args[0], "-c", "import time; time.sleep(60)"], **kwargs)
        children.append((child, Path(args[-1])))
        started.set()
        return child

    monkeypatch.setattr(image_runner.subprocess, "Popen", slow_worker)
    c.post(f"/jobs/{job_id}/confirm")
    assert started.wait(5)
    c.post(f"/jobs/{job_id}/cancel")
    deadline = time.monotonic() + 5
    while (
        get_job(storage, job_id).get("cleanup_pending") and time.monotonic() < deadline
    ):
        time.sleep(0.02)
    job = get_job(storage, job_id)
    assert job["state"] == "cancelled" and not job["cleanup_pending"]
    child, directory = children[0]
    assert child.returncode is not None and not directory.exists()
    assert storage.list_names("staging/") == storage.list_names("results/") == []
    assert not any("/cancel" in str(r.url) for r in fake_replicate.requests)
