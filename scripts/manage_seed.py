"""Manage the shared PR seed on a trusted workstation, never in a preview."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from jsonschema import ValidationError, validate
from PIL import Image, ImageSequence

from scripts import seed_images as seed

# Pin the staging-dev bucket. Do not depend on the current Railway link,
# AWS environment variables, or a bucket label shared across environments.
CREDENTIAL_QUERY = """
query {
  bucketS3Credentials(
    projectId: "182bb54e-88dc-4026-97ed-cffc1d3c1f33"
    environmentId: "e81410ef-ca84-493d-968e-b257cc7fafa0"
    bucketId: "0ba554f2-ed1c-423b-a9de-24bae4c024db"
  ) { endpoint bucketName accessKeyId secretAccessKey region }
}
"""
KEY = seed.DEFAULT_KEY
DEFAULT_DIR = seed.REPO_ROOT / "test_data" / "images"


def file_identity(info: os.stat_result) -> tuple[int, int, int, int, int, int]:
    """Fields that must stay stable between validation and capture."""
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def write_revision(revision: Path, etag: str) -> None:
    """Replace an ETag sidecar without mutating hard-linked stale copies."""
    revision.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(
        dir=revision.parent, prefix=f".{revision.name}.", text=True
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(etag)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, revision)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def staging_bucket() -> tuple[Any, str]:
    """Use the logged-in Railway CLI; never log or persist the response."""
    cli = shutil.which("railway")
    if not cli:
        raise ValueError("Install the Railway CLI and run railway login.")
    try:
        result = subprocess.run(
            [cli, "api", CREDENTIAL_QUERY],
            capture_output=True,
            check=True,
            timeout=30,
        )
        (info,) = json.loads(result.stdout)["data"]["bucketS3Credentials"]
        endpoint = urlsplit(info["endpoint"])
        if endpoint.scheme != "https" or not (endpoint.hostname or "").endswith(
            ".storageapi.dev"
        ):
            raise ValueError
        source = seed.seed_source(
            {
                "SEED_S3_ENDPOINT": info["endpoint"],
                "SEED_S3_BUCKET": info["bucketName"],
                "SEED_S3_ACCESS_KEY_ID": info["accessKeyId"],
                "SEED_S3_SECRET_ACCESS_KEY": info["secretAccessKey"],
                "SEED_S3_REGION": info.get("region") or "auto",
            }
        )
        if source is None:
            raise ValueError
    except (subprocess.SubprocessError, ValueError, TypeError, KeyError):
        raise ValueError("Check railway login and staging-dev bucket access.") from None
    try:
        return seed.make_client(source), source.bucket
    except RuntimeError:
        raise ValueError(
            "Install local dependencies: python -m pip install boto3"
        ) from None


def read_json(path: Path, schema: str) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        validate(data, json.loads((seed.REPO_ROOT / schema).read_bytes()))
    except (ValidationError, ValueError):
        raise ValueError(f"{path.name} does not match {schema}") from None
    return data


def validate_seed(
    folder: Path,
    identities: dict[Path, tuple[int, int, int, int, int, int]] | None = None,
) -> list[Path]:
    """Only publish approved pairs and the two optional registries."""
    try:
        folder_info = folder.lstat()
    except FileNotFoundError:
        folder_info = None
    if folder_info is None or not stat.S_ISDIR(folder_info.st_mode):
        raise ValueError(f"Not a local seed directory: {folder}")
    if identities is not None:
        identities[Path(".")] = file_identity(folder_info)
    files = []
    for path in sorted(folder.rglob("*")):
        name = path.relative_to(folder)
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            raise ValueError(f"Symlink not allowed: {name}")
        if name == Path(".curation") and stat.S_ISDIR(info.st_mode):
            if identities is not None:
                identities[name] = file_identity(info)
            continue
        if path.name == ".DS_Store" or name in seed.LOCKFILES:
            continue
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"Unexpected directory or special file: {name}")
        if identities is not None:
            identities[name] = file_identity(info)
        files.append(name)

    images = [
        f
        for f in files
        if len(f.parts) == 1
        and not f.name.startswith(".")
        and f.name.strip() == f.name
        and "\\" not in f.name
        and ".." not in f.name
        and f.suffix.lower() in seed.ARTWORK_SUFFIXES
    ]
    if not images:
        raise ValueError("No artwork to publish.")
    image_names = {image.name for image in images}
    sidecars = {f.with_suffix(".json") for f in images}
    extra = set(files) - set(images) - sidecars - set(seed.EMPTY_REGISTRIES)
    if extra:
        raise ValueError(f"Unexpected or unpaired file: {min(extra)}")

    memberships: dict[str, list[str]] = {name: [] for name in image_names}
    collections = {}
    for registry, kind in seed.EMPTY_REGISTRIES.items():
        path = folder / registry
        if not path.exists():
            continue
        entries = read_json(path, f"{kind.title()}Registry.schema.json")[kind]
        ids = [item["id"] for item in entries]
        if len(set(ids)) != len(ids):
            raise ValueError(f"{registry}: duplicate id")
        if kind == "collections":
            collections = {item["id"]: item for item in entries}
        for item in entries:
            owner = item.get("parent") or item.get("collection")
            if owner and owner not in collections:
                raise ValueError(f"{registry}: missing collection {owner}")
            cover = item.get("cover")
            if cover and cover not in image_names:
                raise ValueError(f"{registry}: missing image {cover}")
            for name in item.get("images", []):
                if not name or name not in image_names:
                    raise ValueError(f"{registry}: missing image {name}")
                memberships[name].append(item["id"])

    for collection in collections.values():
        current = collection["id"]
        seen = set()
        while current:
            if current in seen:
                raise ValueError(f"Collection parent cycle involving {current}")
            seen.add(current)
            current = collections.get(current, {}).get("parent", "")

    # sync_series_mirrors writes one list per sidecar, even for shared stems.
    mirrors: dict[Path, list[str]] = {}
    for image in images:
        sidecar = image.with_suffix(".json")
        series = memberships[image.name]
        if mirrors.setdefault(sidecar, series) != series:
            raise ValueError(f"{sidecar}: conflicting series memberships")
        if sidecar not in files:
            raise ValueError(f"Missing sidecar: {sidecar}")
        data = read_json(folder / sidecar, "ImageSidecar.schema.json")
        if data["status"] != "approved":
            raise ValueError(f"Not approved: {image}")
        if set(data.get("collections", [])) - collections.keys():
            raise ValueError(f"{sidecar}: unknown collection")
        try:
            with Image.open(folder / image) as im:
                for frame in ImageSequence.Iterator(im):
                    frame.load()
                    if frame.getexif().get_ifd(34853):
                        raise ValueError(
                            f"Remove GPS metadata from {image} before publishing."
                        )
        except OSError:
            raise ValueError(f"Cannot decode image: {image}") from None
    print(f"{len(images)} approved artworks, {len(files)} files.", file=sys.stderr)
    return files


def capture_seed(
    folder: Path,
    files: list[Path],
    identities: dict[Path, tuple[int, int, int, int, int, int]],
    snapshot: Path,
) -> None:
    """Copy exactly the regular files validated above, without following links."""
    for name, expected in identities.items():
        current = folder if name == Path(".") else folder / name
        try:
            if file_identity(current.lstat()) != expected:
                raise ValueError
        except (FileNotFoundError, ValueError):
            raise ValueError(f"Seed changed during capture: {name}") from None

    no_follow = getattr(os, "O_NOFOLLOW", None)
    if no_follow is None:
        raise ValueError("This platform cannot safely capture seed files.")
    for name in files:
        source = folder / name
        destination = snapshot / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            handle = os.open(source, os.O_RDONLY | no_follow)
        except OSError:
            raise ValueError(f"Seed changed during capture: {name}") from None
        try:
            before = os.fstat(handle)
            if (
                not stat.S_ISREG(before.st_mode)
                or file_identity(before) != identities[name]
            ):
                raise ValueError(f"Seed changed during capture: {name}")
            with (
                os.fdopen(handle, "rb", closefd=False) as source_file,
                destination.open("xb") as destination_file,
            ):
                shutil.copyfileobj(source_file, destination_file)
            if file_identity(os.fstat(handle)) != identities[name]:
                raise ValueError(f"Seed changed during capture: {name}")
        finally:
            os.close(handle)


def download(client: Any, bucket: str, folder: Path, revision: Path) -> None:
    if revision.is_symlink():
        raise ValueError("Refusing to write through a revision symlink.")
    if folder.is_symlink() or (folder.exists() and any(folder.iterdir())):
        raise ValueError(f"{folder} is not empty. Use --dir with a new folder.")
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as scratch:
        target = Path(scratch) / "images"
        archive = Path(scratch) / "seed.tar"
        obj = client.get_object(Bucket=bucket, Key=KEY)
        with obj["Body"] as stream, archive.open("wb") as out:
            shutil.copyfileobj(stream, out)
        with tarfile.open(archive) as tar:
            copied, skipped = seed.pull(tar, target)
            if skipped or copied != len(tar.getmembers()):
                raise ValueError("Incomplete or unsafe seed archive.")
        target.rename(folder)
        write_revision(revision, obj["ETag"])
    print(f"Downloaded to {folder}")


def publish(client: Any, bucket: str, folder: Path, revision: Path, yes: bool) -> None:
    if not revision.is_file() or revision.is_symlink():
        raise ValueError("Download the current seed before editing it.")
    etag = revision.read_text().strip()
    if client.head_object(Bucket=bucket, Key=KEY)["ETag"] != etag:
        raise ValueError("Remote seed changed. Download to a new --dir and reconcile.")
    identities: dict[Path, tuple[int, int, int, int, int, int]] = {}
    files = validate_seed(folder, identities)
    for name in files:
        print(name)
    if not yes:
        print(f"Dry run: publish --yes replaces staging-dev/{KEY}.")
        return
    with tempfile.TemporaryDirectory() as scratch:
        snapshot = Path(scratch) / "images"
        # Only pack the reviewed files. Validate the exact bytes to be uploaded.
        capture_seed(folder, files, identities, snapshot)
        validate_seed(snapshot)
        archive = Path(scratch) / "seed.tar"
        seed.build_archive(snapshot, archive)
        with archive.open("rb") as stream:
            result = client.put_object(
                Bucket=bucket,
                Key=KEY,
                Body=stream,
                ContentType="application/x-tar",
                IfMatch=etag,
            )
        write_revision(revision, result["ETag"])
    print(f"Published staging-dev/{KEY}. Existing unexpired links still work.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in {
        "download": "fetch the current archive into an empty directory",
        "validate": "check approved artwork and metadata locally, without bucket access",
        "publish": "list files; add --yes to replace the staging archive",
        "status": "check remote revision and local artwork counts",
    }.items():
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument(
            "--dir", type=Path, default=DEFAULT_DIR, help="default: test_data/images"
        )
        if name == "publish":
            cmd.add_argument(
                "--yes", action="store_true", help="replace the staging archive"
            )
    commands.add_parser("renew", help="print a private read-only URL to stdout")
    args = parser.parse_args(argv)
    try:
        if os.getenv("RAILWAY_ENVIRONMENT_ID") or os.getenv("RAILWAY_ENVIRONMENT_NAME"):
            raise ValueError("Run on a trusted local machine, not a Railway service.")
        if args.command == "validate":
            validate_seed(args.dir)
            return 0
        client, bucket = staging_bucket()
        if args.command == "renew":
            if sys.stdout.isatty():
                raise ValueError(
                    "Pipe renew to a secure clipboard (macOS: renew | pbcopy)."
                )
            client.head_object(Bucket=bucket, Key=KEY)
            expires = datetime.now(UTC) + timedelta(days=seed.MAX_LINK_DAYS)
            print(
                f"Set SEED_ARCHIVE_URL on pr-preview-base-env. Expires {expires:%Y-%m-%d}.",
                file=sys.stderr,
            )
            print(seed.presigned_link(client, bucket, KEY, seed.MAX_LINK_DAYS))
            return 0
        folder = args.dir.absolute()
        revision = folder.with_name(f".{folder.name}.etag")
        if args.command == "download":
            download(client, bucket, folder, revision)
        elif args.command == "publish":
            publish(client, bucket, folder, revision, args.yes)
        else:
            remote = client.head_object(Bucket=bucket, Key=KEY)
            print(
                f"staging-dev/{KEY}: {remote['ContentLength']} bytes, {remote['LastModified']}"
            )
            if not revision.is_file():
                print("No local download recorded.")
            elif revision.read_text().strip() != remote["ETag"]:
                print("Remote seed has changed since download.")
            else:
                print("Remote revision matches last download or publish.")
            if folder.exists():
                validate_seed(folder)
    except (ValueError, FileNotFoundError) as exc:
        print(f"Seed: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        # SDK errors can contain signed URLs. Never print their text.
        response = getattr(exc, "response", {})
        if not isinstance(response, dict):
            response = {}
        code = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if args.command == "publish" and code == 412:
            print(
                "Seed: Remote seed changed. Download to a new --dir and reconcile.",
                file=sys.stderr,
            )
            return 1
        print(
            f"Seed failed: {type(exc).__name__} (HTTP {code or 'n/a'}).",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
