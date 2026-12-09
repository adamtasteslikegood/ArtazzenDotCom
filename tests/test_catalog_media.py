import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image

from app import config, media, sidecars


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "IMAGES_DIR", tmp_path)
    return tmp_path


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        (None, ("", "", "pending")),
        ({"reviewed": True}, ("", "", "approved")),
        (
            {"title": "", "description": "Curator's text", "status": "hidden"},
            ("", "Curator's text", "hidden"),
        ),
    ],
)
def test_catalog_never_opens_original_for_descriptive_metadata(
    root, monkeypatch, fields, expected
):
    source = root / "art.jpg"
    exif = Image.Exif()
    exif[0x010E] = "Embedded description"
    exif[0x9C9B] = "Embedded title".encode("utf-16-le")
    Image.new("RGB", (8, 4)).save(source, exif=exif)
    if fields is not None:
        source.with_suffix(".json").write_text(json.dumps(fields))
    opens = []
    original_open = Image.open

    def counted_open(path, *args, **kwargs):
        opens.append(path)
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Image, "open", counted_open)
    [metadata] = media.list_artworks(status_filter="")
    assert (metadata["title"], metadata["description"], metadata["status"]) == expected
    assert opens == []


@pytest.mark.parametrize("contents", [b"{", b"[]", b"\xff"])
def test_strict_sidecar_reads_reject_unusable_existing_data(root, contents):
    source = root / "art.jpg"
    assert sidecars._load_metadata(source, strict=True)["status"] == "pending"
    source.with_suffix(".json").write_bytes(contents)
    with pytest.raises(ValueError):
        sidecars._load_metadata(source, strict=True)
    assert sidecars._load_metadata(source)["status"] == "pending"


def test_sidecars_never_read_or_overwrite_symlink_destination(root):
    source = root / "art.jpg"
    target = root / "private.json"
    target.write_text('{"status":"approved","title":"private"}')
    source.with_suffix(".json").symlink_to(target)
    assert sidecars._load_metadata(source)["status"] == "pending"
    with pytest.raises((ValueError, OSError)):
        sidecars._load_metadata(source, strict=True)
    with pytest.raises((ValueError, OSError)):
        sidecars._write_sidecar(source, {"title": "incorrect"})
    assert json.loads(target.read_text())["title"] == "private"


def test_missing_source_cannot_gain_an_orphaned_sidecar(root):
    source = root / "gone.jpg"
    with pytest.raises(FileNotFoundError):
        sidecars._ensure_sidecar(source, {})
    assert not source.with_suffix(".json").exists()


def test_discovery_does_not_clobber_new_external_sidecar(root, monkeypatch):
    image = root / "incoming.jpg"
    image.touch()
    sidecar = image.with_suffix(".json")
    mkstemp = sidecars.tempfile.mkstemp

    def external_publish(**kwargs):
        sidecar.write_text('{"status":"hidden","title":"Hand cataloged"}')
        return mkstemp(**kwargs)

    monkeypatch.setattr(sidecars.tempfile, "mkstemp", external_publish)
    sidecars._ensure_sidecar(image, {})
    assert json.loads(sidecar.read_text()) == {
        "status": "hidden",
        "title": "Hand cataloged",
    }


def test_catalog_skips_unsafe_and_symlinked_images(root):
    private = root / "private.txt"
    private.write_text("not artwork")
    (root / "alias.jpg").symlink_to(private)
    (root / "bad..name.jpg").touch()
    (root / ".hidden.jpg").touch()
    assert media.list_artworks(status_filter="") == []


def test_startup_migrates_once_without_repairing_unreadable_sidecars(root):
    for name in ("bad", "legacy", "link"):
        (root / f"{name}.jpg").touch()
    bad = root / "bad.json"
    bad.write_bytes(b"\xff")
    (root / "link.json").symlink_to(bad)
    good = root / "legacy.json"
    good.write_text('{"title":"Keep","reviewed":true}')
    sidecars._validate_and_migrate_sidecars()
    first = good.stat()
    assert json.loads(good.read_text())["status"] == "approved"
    assert bad.read_bytes() == b"\xff"
    assert (root / "link.json").is_symlink()
    sidecars._validate_and_migrate_sidecars()
    assert good.stat().st_ino == first.st_ino
    assert good.stat().st_mtime_ns == first.st_mtime_ns


def test_same_size_replacement_invalidates_every_derivative_read(root):
    source = root / "art.png"
    image = Image.new("RGB", (36, 18), "red")
    image.save(source, compress_level=0)
    source.with_suffix(".json").write_text('{"status":"approved"}')
    assert media.ensure_derivatives(source)
    old = source.stat()
    old_thumb = media.derivative_url(source.name, config.THUMB_WIDTH)
    replacement = root / "new.png"
    Image.new("RGB", image.size, "blue").save(replacement, compress_level=0)
    assert replacement.stat().st_size == old.st_size
    os.utime(replacement, ns=(old.st_atime_ns, old.st_mtime_ns))
    os.replace(replacement, source)
    assert media.derivative_url(source.name, config.THUMB_WIDTH) == media.public_url(
        source.name
    )
    assert media.derivative_srcset(source.name) == ""
    assert media.admin_preview_path(source.name, config.THUMB_WIDTH) == source
    assert media.PublicImageFiles()._allowed(old_thumb.split("/", 3)[3]) is None
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(media.ensure_derivatives, [source] * 3))
    assert results.count(True) == 1
    with Image.open(media.derivative_path(source.name, config.THUMB_WIDTH)) as thumb:
        assert thumb.getpixel((0, 0))[2] > 240


def test_derivative_preserves_rgb_png_transparency_and_applies_orientation(root):
    source = root / "keyed.png"
    image = Image.new("RGB", (30, 15), "red")
    image.paste("blue", (15, 0, 30, 15))
    exif = Image.Exif()
    exif[0x0112] = 6
    image.save(source, transparency=(255, 0, 0), exif=exif)
    assert media.ensure_derivatives(source)
    with Image.open(media.derivative_path(source.name, config.THUMB_WIDTH)) as thumb:
        rgba = thumb.convert("RGBA")
        assert rgba.size == (15, 30)
        assert rgba.getpixel((5, 5))[3] == 0
        assert rgba.getpixel((5, 20))[3] == 255


def test_changed_source_during_build_is_not_advertised(root, monkeypatch):
    source = root / "race.png"
    Image.new("RGB", (10, 20)).save(source)
    replacement = root / "new.png"
    Image.new("RGB", (15, 10)).save(replacement)
    save = media._save_webp

    def replace_during_build(image, target):
        if replacement.exists():
            os.replace(replacement, source)
        save(image, target)

    monkeypatch.setattr(media, "_save_webp", replace_during_build)
    assert media.ensure_derivatives(source)
    assert media.derivative_srcset(source.name) == ""
    assert media.ensure_derivatives(source)
    assert " 15w" in media.derivative_srcset(source.name)


def test_only_damaged_derivative_is_repaired(root):
    source = root / "complete.png"
    Image.new("RGB", (12, 24)).save(source)
    assert media.ensure_derivatives(source)
    thumb_url = media.derivative_url(source.name, config.THUMB_WIDTH)
    display = media.derivative_path(source.name, config.DISPLAY_WIDTH)
    display.write_bytes(b"interrupted external copy")
    assert media.derivative_srcset(source.name) == ""
    assert media.ensure_derivatives(source)
    assert media.derivative_url(source.name, config.THUMB_WIDTH) == thumb_url
    assert " 12w" in media.derivative_srcset(source.name)


def test_transient_source_io_failure_retried_on_next_request(root, monkeypatch):
    source = root / "readable.png"
    Image.new("RGB", (12, 24)).save(source)
    with monkeypatch.context() as m:

        def denied(*args, **kwargs):
            raise PermissionError(13, "temporarily inaccessible")

        m.setattr(Image, "open", denied)
        assert media.ensure_derivatives(source)
    assert media.ensure_derivatives(source)
    assert " 12w" in media.derivative_srcset(source.name)
