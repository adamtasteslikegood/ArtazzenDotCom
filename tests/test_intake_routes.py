"""Admin ingress sends only committed changes to the background intake."""

import io
import os
import secrets
import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from app import (
    ai_metadata,
    config,
    media,
    routes_admin,
    routes_public,
    sidecars,
    watcher,
)


@pytest.fixture
def admin(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "IMAGES_DIR", tmp_path)
    password = secrets.token_urlsafe()
    monkeypatch.setenv("ADMIN_PASSWORD", password)
    monkeypatch.setattr(config, "IMPORT_ROOT", tmp_path / "imports")
    app = FastAPI()
    app.include_router(routes_admin.router)
    app.include_router(routes_public.router)
    monkeypatch.setitem(config.templates.env.globals, "static_url", media.static_url)
    events = []

    async def changed(request, *names):
        events.append(set(names))
        return []

    async def reconcile(request):
        events.append("reconcile")

    async def pending(request):
        return []

    app.dependency_overrides[routes_admin.get_pending_files] = pending_dependency
    monkeypatch.setattr(watcher, "changed", changed, raising=False)
    monkeypatch.setattr(watcher, "reconcile", reconcile, raising=False)
    monkeypatch.setattr(watcher, "get_pending_files", pending)
    with TestClient(app) as client:
        client.auth = ("admin", password)
        yield client, events


async def pending_dependency():
    return []


def test_reconcile_is_explicit_authenticated_action(admin):
    client, events = admin
    assert client.get("/admin/api/new-files").status_code == 200
    page = client.get("/admin/review")
    assert "/admin/reconcile" in page.text
    assert events == []
    assert client.get("/admin/reconcile").status_code == 405
    assert (
        client.post(
            "/admin/reconcile", auth=("admin", secrets.token_urlsafe())
        ).status_code
        == 401
    )
    assert events == []
    assert client.post("/admin/reconcile").status_code == 202
    assert events == ["reconcile"]


def test_settings_only_reschedule_on_an_effective_change(admin, monkeypatch, tmp_path):
    client, events = admin
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "ai_config.json")
    monkeypatch.setattr(
        config, "runtime_ai_config", config._default_ai_config_from_env()
    )

    async def settings_changed(request):
        events.append("settings")

    monkeypatch.setattr(watcher, "settings_changed", settings_changed)
    assert client.post(
        "/admin/config", json={"ai": {"default_artist": "Test painter"}}
    ).is_success
    assert client.post(
        "/admin/config", json={"ai": {"default_artist": "Test painter"}}
    ).is_success
    assert client.post("/admin/config/reset").is_success
    assert client.post("/admin/config/reset").is_success
    assert events == ["settings", "settings"]


def test_review_actions_refresh_committed_names_and_recheck_bulk_approval(
    admin, tmp_path, monkeypatch
):
    client, events = admin
    for name, status in [("study.png", "pending"), ("private.jpg", "hidden")]:
        image = tmp_path / name
        image.touch()
        sidecars._write_sidecar(image, {"title": "Old", "status": status})
    assert (
        client.post(
            "/admin/metadata/study.png", data={"title": ""}, follow_redirects=False
        ).status_code
        == 303
    )
    assert sidecars._read_sidecar(tmp_path / "study.json")["title"] == ""
    assert client.post("/admin/unapprove/study.png").is_success

    async def stale_cache(request):
        return [{"name": "study.png"}, {"name": "private.jpg"}, {"name": "gone.png"}]

    monkeypatch.setattr(watcher, "get_pending_files", stale_cache)
    assert client.post("/admin/api/accept-all").json()["approved"] == ["study.png"]
    assert sidecars._read_sidecar(tmp_path / "private.json")["status"] == "hidden"
    assert client.post("/admin/delete/study.png").is_success
    assert not (tmp_path / "study.png").exists()
    assert events == [{"study.png"}] * 4


def test_upload_signals_image_and_json_only_changes_but_not_duplicates(admin, tmp_path):
    client, events = admin
    image = io.BytesIO()
    Image.new("RGB", (12, 8)).save(image, format="PNG")
    upload = ("study.PNG", image.getvalue(), "image/png")
    assert client.post("/admin/upload", files={"files": upload}).json()["saved"] == [
        "study.PNG"
    ]
    assert events == [{"study.PNG"}]
    events.clear()
    (tmp_path / "study.json").write_text('{"title":"Existing"}')
    duplicate = client.post(
        "/admin/upload",
        files=[
            ("files", ("study.json", b'{"title":"incoming"}')),
            ("files", upload),
        ],
    ).json()
    assert duplicate["saved"] == []
    assert duplicate["skipped"] == ["study.json"]
    assert events == []
    assert (tmp_path / "study.json").read_text() == '{"title":"Existing"}'
    response = client.post(
        "/admin/upload", files={"files": ("study.json", b'{"title":"new"}')}
    )
    assert response.json()["saved"] == ["study.json"]
    assert events == [{"study.PNG"}]


def test_shared_sidecar_is_hidden_for_all_owners_and_retained_on_delete(
    admin, tmp_path, monkeypatch
):
    client, _ = admin
    for name in ("study.jpg", "study.PNG"):
        (tmp_path / name).touch()
    path = tmp_path / "study.json"
    path.write_text('{"title":"Kept","status":"approved"}')
    purges = []
    monkeypatch.setattr(media, "purge_public", lambda name, ticket: purges.append(name))
    assert client.post("/admin/unapprove/study.jpg").is_success
    assert set(purges) == {"study.jpg", "study.PNG"}
    assert client.post("/admin/delete/study.jpg").is_success
    assert sidecars._read_sidecar(path)["title"] == "Kept"
    assert (tmp_path / "study.PNG").exists()


def test_automatic_ai_preserves_same_field_edit(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "IMAGES_DIR", tmp_path)
    monkeypatch.setattr(ai_metadata, "_get_openai_api_key", lambda: "unused")
    monkeypatch.setattr(config, "runtime_ai_config", {"enabled": True})
    image = tmp_path / "study.jpg"
    image.touch()
    sidecars._write_sidecar(image, {"title": "", "caption": ""})
    started = threading.Event()
    finish = threading.Event()

    def generate(*args):
        started.set()
        assert finish.wait(5)
        return {"details": {"status": "success"}, "title": "AI", "caption": "New"}

    monkeypatch.setattr(ai_metadata, "_request_openai_metadata", generate)
    thread = threading.Thread(
        target=ai_metadata._populate_missing_metadata,
        args=(image, sidecars._load_metadata(image)),
    )
    thread.start()
    try:
        assert started.wait(5)
        sidecars._write_sidecar(image, {"title": "Curator", "status": "approved"})
    finally:
        finish.set()
        thread.join(5)
    result = sidecars._load_metadata(image)
    assert result["title"] == "Curator"
    assert result["status"] == "approved"
    assert result["caption"] == "New"
    assert result["ai_fields"] == ["caption"]


@pytest.mark.parametrize(
    "old_status,new_status", [("approved", "pending"), ("pending", "approved")]
)
def test_paired_replacement_orders_visibility_and_purges(
    admin, tmp_path, monkeypatch, old_status, new_status
):
    client, events = admin
    image = tmp_path / "draft.png"
    image.write_bytes(b"previous bytes")
    sidecar = image.with_suffix(".json")
    sidecar.write_text(f'{{"status":"{old_status}"}}')
    observed = []
    purges = []
    replace = os.replace

    def observe(src, dst):
        replace(src, dst)
        if dst == image or dst == sidecar:
            observed.append((image.read_bytes(), media._is_approved(image.name)))

    monkeypatch.setattr(routes_admin.os, "replace", observe)
    monkeypatch.setattr(media, "purge_public", lambda name, ticket: purges.append(name))
    result = client.post(
        "/admin/upload?force=true",
        files=[
            ("files", (image.name, b"replacement bytes")),
            ("files", (sidecar.name, f'{{"status":"{new_status}"}}'.encode())),
        ],
    )
    assert result.status_code == 200
    assert set(result.json()["saved"]) == {image.name, sidecar.name}
    assert events == [{image.name}]
    if new_status == "pending":
        assert (b"replacement bytes", True) not in observed
        assert purges == [image.name]
    else:
        assert (b"previous bytes", True) not in observed
        assert purges == []


@pytest.mark.parametrize("failure", ["draft.png", "draft.json", None])
@pytest.mark.parametrize("final_status", ["approved", "pending"])
def test_approved_pair_publication_is_guarded_and_rolls_back(
    admin, tmp_path, monkeypatch, failure, final_status
):
    client, events = admin
    image = tmp_path / "draft.png"
    sidecar = tmp_path / "draft.json"
    old = b'{"title":"original","status":"approved"}'
    new = f'{{"title":"incoming","status":"{final_status}"}}'.encode()
    image.write_bytes(b"original")
    sidecar.write_bytes(old)
    replace = os.replace
    observed = []
    failed = False

    def publish(src, dst):
        nonlocal failed
        if not failed and dst in (sidecar, image) and dst.name == failure:
            failed = True
            raise OSError("interrupted publication")
        replace(src, dst)
        if image.exists() and media._is_approved(image.name):
            observed.append((image.read_bytes(), sidecar.read_bytes()))

    monkeypatch.setattr(routes_admin.os, "replace", publish)
    data = client.post(
        "/admin/upload?force=true",
        files=[
            ("files", ("draft.png", b"incoming")),
            ("files", ("draft.json", new)),
        ],
    ).json()
    assert (b"incoming", old) not in observed
    assert (b"original", new) not in observed
    if failure:
        assert data["saved"] == []
        assert set(data["skipped"]) == {image.name, sidecar.name}
        assert (image.read_bytes(), sidecar.read_bytes()) == (b"original", old)
        assert not events
    else:
        assert set(data["saved"]) == {image.name, sidecar.name}
        assert (image.read_bytes(), sidecar.read_bytes()) == (b"incoming", new)
        assert events == [{image.name}]


def test_multi_image_replacement_restores_unsupplied_sidecar_last(
    admin, tmp_path, monkeypatch
):
    client, events = admin
    names = ["study.jpg", "study.png"]
    for name in names:
        (tmp_path / name).write_bytes(b"old")
    sidecar = tmp_path / "study.json"
    old = b'{"status":"approved","artist":"original"}'
    sidecar.write_bytes(old)
    replace = os.replace

    def checked(src, dst):
        replace(src, dst)
        if dst.name in names and dst.parent == tmp_path:
            assert not media._is_approved(dst.name)

    monkeypatch.setattr(routes_admin.os, "replace", checked)
    result = client.post(
        "/admin/upload?force=true", files=[("files", (name, b"new")) for name in names]
    ).json()
    assert set(result["saved"]) == set(names)
    assert sidecar.read_bytes() == old
    assert events == [set(names)]


@pytest.mark.parametrize("status", ["approved", "pending", None])
def test_image_only_replacement_preserves_existing_review_state(
    admin, tmp_path, status
):
    client, events = admin
    image = tmp_path / "solo.jpg"
    image.write_bytes(b"old")
    sidecar = image.with_suffix(".json")
    if status:
        sidecar.write_text(f'{{"status":"{status}","artist":"previous"}}')
    original = sidecar.read_bytes() if sidecar.exists() else None
    assert client.post(
        "/admin/upload?force=true", files={"files": (image.name, b"new")}
    ).json()["saved"] == [image.name]
    assert image.read_bytes() == b"new"
    assert (sidecar.read_bytes() if sidecar.exists() else None) == original
    assert media._is_approved(image.name) == (status == "approved")
    assert events == [{image.name}]


def test_failed_rollback_does_not_restore_approval(admin, tmp_path, monkeypatch):
    client, events = admin
    image = tmp_path / "draft.png"
    image.write_bytes(b"old bytes")
    sidecar = image.with_suffix(".json")
    sidecar.write_text('{"title":"old","status":"approved"}')
    purges = []
    monkeypatch.setattr(media, "purge_public", lambda name, ticket: purges.append(name))
    replace = os.replace

    def fail(src, dst):
        if dst == sidecar or (
            dst == image and src.parent.name.startswith(".intake-recovery-")
        ):
            raise OSError("unavailable")
        replace(src, dst)

    monkeypatch.setattr(routes_admin.os, "replace", fail)
    data = client.post(
        "/admin/upload?force=true",
        files=[
            ("files", (image.name, b"new bytes")),
            ("files", (sidecar.name, b'{"title":"new","status":"approved"}')),
        ],
    ).json()
    assert data["saved"] == []
    assert not media._is_approved(image.name)
    (backup,) = tmp_path.glob(".intake-recovery-*")
    assert (backup / image.name).read_bytes() == b"old bytes"
    assert sidecars._read_sidecar(backup / sidecar.name)["title"] == "old"
    assert events == [{image.name}]
    assert purges == [image.name]
