"""Exercise the operator's preview-seed workflow without live bucket access."""

import io
import json
import tarfile
from pathlib import Path

import pytest
from PIL import Image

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


def test_gps_blocks_publication(bucket, monkeypatch, capsys):
    assert manage.main(["download"]) == 0
    monkeypatch.setattr(
        Image.Exif, "get_ifd", lambda self, key: {1: "N"} if key == 34853 else {}
    )
    assert manage.main(["publish", "--yes"]) == 1
    assert "GPS" in capsys.readouterr().err
    assert bucket.writes == 0


def test_cli_failure_does_not_display_credentials(monkeypatch, capsys):
    def fail(*args, **kwargs):
        raise manage.subprocess.CalledProcessError(1, args, stderr="private-response")

    monkeypatch.setattr(manage.shutil, "which", lambda _: "railway")
    monkeypatch.setattr(manage.subprocess, "run", fail)
    assert manage.main(["status"]) == 1
    out = capsys.readouterr()
    assert "private-response" not in out.err + out.out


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
