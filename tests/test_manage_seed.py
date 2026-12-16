"""Exercise the operator's preview-seed workflow without live bucket access."""

import io
import json
import os
import shutil
import tarfile
from pathlib import Path

import pytest
from PIL import Image, TiffImagePlugin

from scripts import manage_seed as manage
from scripts import seed_images as seed


def artwork(folder: Path, stem: str) -> None:
    Image.new("RGB", (4, 4)).save(folder / f"{stem}.png")
    meta = {
        "title": stem,
        "description": "Preview",
        "ai_generated": False,
        "ai_details": {},
        "status": "approved",
        "detected_at": 1,
    }
    (folder / f"{stem}.json").write_text(json.dumps(meta))


class Bucket:
    def __init__(self, data):
        self.data = data
        self.etag = '"first"'
        self.writes = 0

    def head_object(self, *, Bucket, Key):
        assert (Bucket, Key) == ("test", "seed/images.tar")
        return {
            "ETag": self.etag,
            "LastModified": "today",
            "ContentLength": len(self.data),
        }

    def get_object(self, **kwargs):
        return {**self.head_object(**kwargs), "Body": io.BytesIO(self.data)}

    def put_object(self, *, Bucket, Key, Body, IfMatch, ContentType):
        assert IfMatch == self.etag
        assert (Bucket, Key) == ("test", "seed/images.tar")
        self.data = Body.read()
        self.writes += 1
        self.etag = '"next"'
        return {"ETag": self.etag}

    def generate_presigned_url(self, method, *, Params, ExpiresIn):
        assert method == "get_object" and ExpiresIn == 90 * 86400
        assert Params == {"Bucket": "test", "Key": "seed/images.tar"}
        return "https://example.invalid/private-link"


@pytest.fixture
def bucket(tmp_path, monkeypatch):
    for name in ("RAILWAY_ENVIRONMENT_ID", "RAILWAY_ENVIRONMENT_NAME"):
        monkeypatch.delenv(name, raising=False)
    source = tmp_path / "source"
    source.mkdir()
    artwork(source, "keep")
    artwork(source, "remove")
    archive = tmp_path / "test.tar"
    seed.build_archive(source, archive)
    fake = Bucket(archive.read_bytes())
    monkeypatch.setattr(manage, "staging_bucket", lambda: (fake, "test"))
    monkeypatch.setattr(manage, "DEFAULT_DIR", tmp_path / "images")
    return fake


def test_download_remove_publish_and_refresh(bucket, tmp_path, capsys):
    assert manage.main(["download"]) == 0
    folder = tmp_path / "images"
    (folder / "remove.png").unlink()
    (folder / "remove.json").unlink()
    (folder / ".DS_Store").write_bytes(b"finder")
    assert manage.main(["download"]) == 1
    assert not (folder / "remove.png").exists()
    assert manage.main(["validate"]) == 0
    assert manage.main(["publish"]) == 0
    assert bucket.writes == 0
    assert manage.main(["publish", "--yes"]) == 0
    assert bucket.writes == 1
    with tarfile.open(fileobj=io.BytesIO(bucket.data)) as archive:
        assert set(archive.getnames()) == {"keep.png", "keep.json"}
    assert manage.main(["status"]) == 0
    assert "matches last" in capsys.readouterr().out
    fresh = tmp_path / "fresh"
    assert manage.main(["download", "--dir", str(fresh)]) == 0
    for name in ("keep.png", "keep.json"):
        assert (fresh / name).read_bytes() == (tmp_path / "source" / name).read_bytes()


def test_stale_machine_cannot_replace_new_seed(bucket, capsys):
    assert manage.main(["download"]) == 0
    bucket.etag = '"edited-elsewhere"'
    assert manage.main(["publish", "--yes"]) == 1
    assert "Remote seed changed" in capsys.readouterr().err
    assert bucket.writes == 0


def test_publish_conflict_explains_recovery_without_leaking_details(
    bucket, monkeypatch, capsys
):
    assert manage.main(["download"]) == 0

    class Conflict(Exception):
        def __init__(self, message):
            super().__init__(message)
            self.response = {"ResponseMetadata": {"HTTPStatusCode": 412}}

    def conflict(**kwargs):
        raise Conflict("private signed request")

    monkeypatch.setattr(bucket, "put_object", conflict)
    assert manage.main(["publish", "--yes"]) == 1
    output = capsys.readouterr()
    assert "Remote seed changed. Download to a new --dir and reconcile." in output.err
    assert "private signed request" not in output.err + output.out
    assert bucket.writes == 0


def test_capture_rejects_a_file_replaced_after_validation(
    bucket, tmp_path, monkeypatch
):
    assert manage.main(["download"]) == 0
    folder = tmp_path / "images"
    copyfileobj = manage.shutil.copyfileobj
    copied = 0

    def replace_after_first_copy(source, destination):
        nonlocal copied
        copyfileobj(source, destination)
        copied += 1
        if copied == 1:
            replacement = tmp_path / "replacement.png"
            Image.new("RGB", (4, 4), "red").save(replacement)
            replacement.replace(folder / "keep.png")

    monkeypatch.setattr(manage.shutil, "copyfileobj", replace_after_first_copy)
    assert manage.main(["publish", "--yes"]) == 1
    assert bucket.writes == 0


def test_capture_does_not_follow_a_symlink_inserted_after_validation(
    bucket, tmp_path, monkeypatch
):
    assert manage.main(["download"]) == 0
    folder = tmp_path / "images"
    copyfileobj = manage.shutil.copyfileobj
    copied = 0

    def link_after_first_copy(source, destination):
        nonlocal copied
        copyfileobj(source, destination)
        copied += 1
        if copied == 1:
            (folder / "keep.png").unlink()
            (folder / "keep.png").symlink_to(folder / "remove.png")

    monkeypatch.setattr(manage.shutil, "copyfileobj", link_after_first_copy)
    assert manage.main(["publish", "--yes"]) == 1
    assert bucket.writes == 0


def test_download_allows_a_pending_seed_to_be_repaired(bucket, tmp_path):
    source = tmp_path / "pending-source"
    source.mkdir()
    artwork(source, "pending")
    sidecar = source / "pending.json"
    sidecar.write_text(sidecar.read_text().replace("approved", "pending"))
    archive = tmp_path / "pending.tar"
    seed.build_archive(source, archive)
    bucket.data = archive.read_bytes()

    assert manage.main(["download"]) == 0
    folder = tmp_path / "images"
    assert '"status": "pending"' in (folder / "pending.json").read_text()
    sidecar = folder / "pending.json"
    sidecar.write_text(sidecar.read_text().replace("pending", "approved"))
    assert manage.main(["publish", "--yes"]) == 0
    assert bucket.writes == 1


def test_revision_replace_does_not_update_a_hardlinked_stale_copy(
    bucket, tmp_path, capsys
):
    assert manage.main(["download"]) == 0
    current = tmp_path / "images"
    stale = tmp_path / "stale"
    shutil.copytree(current, stale)
    current_revision = tmp_path / ".images.etag"
    stale_revision = tmp_path / ".stale.etag"
    os.link(current_revision, stale_revision)

    assert manage.main(["publish", "--yes"]) == 0
    assert current_revision.read_text() == '"next"'
    assert stale_revision.read_text() == '"first"'
    assert manage.main(["publish", "--yes", "--dir", str(stale)]) == 1
    assert "Remote seed changed" in capsys.readouterr().err
    assert bucket.writes == 1


@pytest.mark.parametrize(
    "problem",
    ["unpaired", "extra", "symlink", "pending", "invalid", "cover", "corrupt"],
)
def test_reject_unsafe_or_incomplete_seed(bucket, tmp_path, problem):
    assert manage.main(["download"]) == 0
    folder = tmp_path / "images"
    sidecar = folder / "keep.json"
    if problem == "unpaired":
        sidecar.unlink()
    elif problem == "extra":
        (folder / ".env").write_text("not for upload")
    elif problem == "symlink":
        (folder / "link.png").symlink_to(folder / "keep.png")
    elif problem == "pending":
        sidecar.write_text(sidecar.read_text().replace("approved", "pending"))
    elif problem == "invalid":
        sidecar.write_text("{}")
    elif problem == "cover":
        (folder / ".curation").mkdir()
        (folder / ".curation" / "collections.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "collections": [
                        {"id": "one", "title": "One", "cover": "missing.png"}
                    ],
                }
            )
        )
    elif problem == "corrupt":
        (folder / "keep.png").write_bytes(b"not an image")
    assert manage.main(["publish", "--yes"]) == 1
    assert bucket.writes == 0


@pytest.mark.parametrize("encoding", ["utf-16", "utf-8-sig"])
@pytest.mark.parametrize("name", ["keep.json", ".curation/collections.json"])
def test_reject_json_the_gallery_cannot_read(bucket, tmp_path, encoding, name):
    assert manage.main(["download"]) == 0
    folder = tmp_path / "images"
    write_registries(folder, [{"id": "one", "title": "One"}])
    path = folder / name
    path.write_bytes(path.read_text(encoding="utf-8").encode(encoding))
    assert manage.main(["validate"]) == 1
    assert manage.main(["publish", "--yes"]) == 1
    assert bucket.writes == 0


def test_shared_sidecar_round_trip_checks_both_images(bucket, tmp_path):
    assert manage.main(["download"]) == 0
    folder = tmp_path / "images"
    Image.new("RGB", (4, 4)).save(folder / "keep.jpg")
    assert manage.main(["publish", "--yes"]) == 0
    fresh = tmp_path / "fresh"
    assert manage.main(["download", "--dir", str(fresh)]) == 0
    for name in ("keep.jpg", "keep.png", "keep.json"):
        assert (fresh / name).read_bytes() == (folder / name).read_bytes()

    (folder / "keep.png").write_bytes(b"corrupt second image")
    assert manage.main(["publish", "--yes"]) == 1
    assert bucket.writes == 1


def test_shared_sidecar_requires_identical_series_memberships(bucket, tmp_path):
    assert manage.main(["download"]) == 0
    folder = tmp_path / "images"
    Image.new("RGB", (4, 4)).save(folder / "keep.jpg")
    collections = [{"id": "one", "title": "One"}]
    series = {
        "id": "set",
        "title": "Set",
        "collection": "one",
        "images": ["keep.jpg"],
    }
    write_registries(folder, collections, [series])
    assert manage.main(["validate"]) == 1
    assert manage.main(["publish", "--yes"]) == 1
    assert bucket.writes == 0

    series["images"].append("keep.png")
    write_registries(folder, collections, [series])
    assert manage.main(["validate"]) == 0
    assert manage.main(["publish", "--yes"]) == 0
    assert bucket.writes == 1


def test_gps_blocks_publication(bucket, monkeypatch, capsys):
    assert manage.main(["download"]) == 0
    monkeypatch.setattr(
        Image.Exif, "get_ifd", lambda self, key: {1: "N"} if key == 34853 else {}
    )
    assert manage.main(["publish", "--yes"]) == 1
    assert "GPS" in capsys.readouterr().err
    assert bucket.writes == 0


def test_gps_on_later_image_frame_blocks_publication(
    bucket, tmp_path, monkeypatch, capsys
):
    assert manage.main(["download"]) == 0
    folder = tmp_path / "images"
    (folder / "keep.png").unlink()
    first = Image.new("RGB", (4, 4), "red")
    second = Image.new("RGB", (4, 4), "blue")
    first.save(folder / "keep.tiff", save_all=True, append_images=[second])

    class GPSExif:
        def get(self, key, default=None):
            return default

        def get_ifd(self, key):
            return {1: "N"} if key == 34853 else {}

    def frame_exif(self):
        if self.format == "TIFF" and self.tell() == 1:
            return GPSExif()
        return Image.Exif()

    monkeypatch.setattr(TiffImagePlugin.TiffImageFile, "getexif", frame_exif)
    assert manage.main(["publish", "--yes"]) == 1
    assert "GPS" in capsys.readouterr().err
    assert bucket.writes == 0


@pytest.mark.parametrize("bad_name", ["keep..png", " keep.png", "keep\\name.png"])
def test_reject_image_names_the_gallery_cannot_serve(bucket, tmp_path, bad_name):
    assert manage.main(["download"]) == 0
    folder = tmp_path / "images"
    (folder / "keep.png").rename(folder / bad_name)
    (folder / "keep.json").rename(folder / Path(bad_name).with_suffix(".json"))
    assert manage.main(["publish", "--yes"]) == 1
    assert bucket.writes == 0


def write_registries(folder, collections, series=None):
    curation = folder / ".curation"
    curation.mkdir(exist_ok=True)
    (curation / "collections.json").write_text(
        json.dumps({"version": 1, "collections": collections})
    )
    if series is not None:
        (curation / "series.json").write_text(
            json.dumps({"version": 1, "series": series})
        )


@pytest.mark.parametrize(
    ("collections", "series"),
    [
        (
            [{"id": "one", "title": "One"}, {"id": "one", "title": "Again"}],
            None,
        ),
        (
            [{"id": "one", "title": "One"}],
            [
                {"id": "set", "title": "Set", "collection": "one"},
                {"id": "set", "title": "Again", "collection": "one"},
            ],
        ),
    ],
)
def test_reject_duplicate_registry_ids(bucket, tmp_path, collections, series):
    assert manage.main(["download"]) == 0
    write_registries(tmp_path / "images", collections, series)
    assert manage.main(["publish", "--yes"]) == 1
    assert bucket.writes == 0


@pytest.mark.parametrize(
    "collections",
    [
        [{"id": "one", "title": "One", "parent": "one"}],
        [
            {"id": "one", "title": "One", "parent": "two"},
            {"id": "two", "title": "Two", "parent": "one"},
        ],
    ],
)
def test_reject_collection_parent_cycles(bucket, tmp_path, collections):
    assert manage.main(["download"]) == 0
    write_registries(tmp_path / "images", collections)
    assert manage.main(["publish", "--yes"]) == 1
    assert bucket.writes == 0


@pytest.mark.parametrize(
    ("collections", "series"),
    [
        ([{"id": "one", "title": "One", "cover": "./keep.png"}], None),
        (
            [{"id": "one", "title": "One"}],
            [
                {
                    "id": "set",
                    "title": "Set",
                    "collection": "one",
                    "images": [""],
                }
            ],
        ),
    ],
)
def test_reject_nonliteral_registry_image_references(
    bucket, tmp_path, collections, series
):
    assert manage.main(["download"]) == 0
    write_registries(tmp_path / "images", collections, series)
    assert manage.main(["publish", "--yes"]) == 1
    assert bucket.writes == 0


def test_cli_failure_does_not_display_credentials(monkeypatch, capsys):
    def fail(*args, **kwargs):
        raise manage.subprocess.CalledProcessError(1, args, stderr="private-response")

    monkeypatch.setattr(manage.shutil, "which", lambda _: "railway")
    monkeypatch.setattr(manage.subprocess, "run", fail)
    assert manage.main(["status"]) == 1
    out = capsys.readouterr()
    assert "private-response" not in out.err + out.out


def test_sdk_error_with_none_response_stays_redacted(monkeypatch, capsys):
    class PrivateError(Exception):
        response = None

    def fail():
        raise PrivateError("private signed url")

    monkeypatch.setattr(manage, "staging_bucket", fail)
    assert manage.main(["status"]) == 1
    out = capsys.readouterr()
    assert "private signed url" not in out.err + out.out
    assert "PrivateError (HTTP n/a)" in out.err


def test_renew_only_emits_read_link(bucket, capsys):
    assert manage.main(["renew"]) == 0
    output = capsys.readouterr()
    assert output.out == "https://example.invalid/private-link\n"
    assert "private-link" not in output.err
    assert bucket.writes == 0


def test_railway_runtime_never_reads_credentials(monkeypatch):
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_NAME", "production")
    monkeypatch.setattr(manage, "staging_bucket", lambda: pytest.fail("bucket access"))
    assert manage.main(["renew"]) == 1
