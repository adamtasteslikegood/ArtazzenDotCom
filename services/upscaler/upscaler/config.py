"""Service settings, read once from the environment.

On Railway every value comes from a variable reference: the bucket's
credentials from ``wrapped-stand``, the admin login from the gallery service,
and ``GALLERY_URL`` from the gallery's private domain. Nothing is copied.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parent.parent

# Same list as the gallery (app/config.py ALLOWED_IMAGE_EXTENSIONS).
ALLOWED_EXTENSIONS = frozenset(
    {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tiff"}
)

# Gallery derivative width used for picker thumbnails (gallery THUMB_WIDTH).
GALLERY_THUMB_WIDTH = 480


def _positive_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    value = float(raw) if raw else default
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a finite positive number")
    return value


def _non_negative_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    value = float(raw) if raw else default
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite number, zero or more")
    return value


def _positive_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    value = int(raw) if raw else default
    if value <= 0:
        raise ValueError(f"{name} must be a positive whole number")
    return value


def _int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw else default


DEFAULT_MODEL = "xinntao/realesrgan"


@dataclass(frozen=True)
class Settings:
    admin_username: str = "admin"
    admin_password: str = field(default="", repr=False)
    gallery_url: str = ""
    # Public gallery admin URL for the "back to gallery" link. GALLERY_URL is
    # the private-network address, which a browser cannot reach.
    gallery_admin_url: str = ""
    bucket: str = ""
    endpoint: str = ""
    access_key_id: str = ""
    secret_access_key: str = field(default="", repr=False)
    region: str = "auto"
    # Optional key prefix inside the bucket, e.g. "dev/" for local runs
    # against the production bucket.
    bucket_prefix: str = ""
    import_root: Path = SERVICE_DIR / "imports"
    max_upload_mb: float = 50.0
    max_megapixels: float = 100.0
    # Replicate. Untiled Real-ESRGAN fails above about 2.1 MP of input on any
    # GPU: nightmareai/real-esrgan (T4) refuses more than 2,096,704 pixels and
    # lucataco/real-esrgan (A100) crashed at 3.1 MP (both measured
    # 2026-11-12). 2,097,152 is 2**31 / (64 feature channels * 16), so the
    # cause is 32-bit indexing at 4x resolution, not memory.
    # xinntao/realesrgan (the authors' model, T4) takes a ``tile`` input and
    # upscales in tiles on Replicate, so phone and tablet exports go in one
    # prediction. The 8 MP input limit is a guess above a 5.6 MP iPad export.
    # Price: T4 is $0.000225/s on replicate.com/pricing.
    replicate_api_token: str = field(default="", repr=False)
    replicate_model: str = DEFAULT_MODEL
    replicate_version: str = ""
    replicate_max_input_mp: float = 8.0
    replicate_tile: int = 400
    replicate_timeout_seconds: float = 1800.0
    poll_seconds: float = 3.0
    seconds_per_mp: float = 10.0
    price_per_second: float = 0.000225
    max_concurrent_jobs: int = 1
    # Pillow refuses to decode beyond this; post-processing raises it on
    # purpose because a 4x master is 16x the input's pixels.
    max_output_megapixels: float = 400.0
    print_dpi: int = 300
    isolate_image_jobs: bool = False

    def __post_init__(self) -> None:
        if self.replicate_model == DEFAULT_MODEL and self.replicate_tile <= 100:
            raise ValueError(
                "UPSCALER_REPLICATE_TILE must be greater than 100 for "
                f"{DEFAULT_MODEL}; the model disables tiling at 100 or below"
            )

    @property
    def max_upload_bytes(self) -> int:
        return int(self.max_upload_mb * 1024 * 1024)

    @classmethod
    def from_env(cls) -> Settings:
        prefix = os.getenv("UPSCALER_BUCKET_PREFIX", "").strip().strip("/")
        return cls(
            admin_username=os.getenv("ADMIN_USERNAME", "admin"),
            admin_password=os.getenv("ADMIN_PASSWORD", ""),
            gallery_url=os.getenv("GALLERY_URL", "").strip().rstrip("/"),
            gallery_admin_url=os.getenv("GALLERY_ADMIN_URL", "").strip(),
            bucket=os.getenv("BUCKET", "").strip(),
            endpoint=os.getenv("ENDPOINT", "").strip(),
            access_key_id=os.getenv("ACCESS_KEY_ID", "").strip(),
            secret_access_key=os.getenv("SECRET_ACCESS_KEY", "").strip(),
            region=os.getenv("REGION", "").strip() or "auto",
            bucket_prefix=f"{prefix}/" if prefix else "",
            import_root=Path(
                os.getenv("UPSCALER_IMPORT_ROOT", "") or SERVICE_DIR / "imports"
            ),
            max_upload_mb=_positive_float("UPSCALER_MAX_UPLOAD_MB", 50.0),
            max_megapixels=_positive_float("UPSCALER_MAX_MEGAPIXELS", 100.0),
            replicate_api_token=os.getenv("REPLICATE_API_TOKEN", "").strip(),
            replicate_model=os.getenv("REPLICATE_UPSCALE_MODEL", "").strip()
            or DEFAULT_MODEL,
            replicate_version=os.getenv("REPLICATE_UPSCALE_VERSION", "").strip(),
            replicate_max_input_mp=_positive_float(
                "UPSCALER_REPLICATE_MAX_INPUT_MP", 8.0
            ),
            replicate_tile=_int("UPSCALER_REPLICATE_TILE", 400),
            replicate_timeout_seconds=_positive_float(
                "REPLICATE_TIMEOUT_SECONDS", 1800.0
            ),
            poll_seconds=_positive_float("UPSCALER_POLL_SECONDS", 3.0),
            seconds_per_mp=_positive_float("UPSCALER_SECONDS_PER_MP", 10.0),
            # Zero is a real price: a model that costs nothing to run.
            price_per_second=_non_negative_float("UPSCALER_PRICE_PER_SECOND", 0.000225),
            max_concurrent_jobs=max(1, _int("UPSCALER_MAX_CONCURRENT_JOBS", 1)),
            max_output_megapixels=_positive_float(
                "UPSCALER_MAX_OUTPUT_MEGAPIXELS", 400.0
            ),
            print_dpi=_positive_int("UPSCALER_PRINT_DPI", 300),
            isolate_image_jobs=os.getenv("UPSCALER_ISOLATE_IMAGE_JOBS", "").strip()
            == "1",
        )
