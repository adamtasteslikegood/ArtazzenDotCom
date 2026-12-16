"""Paths, environment configuration, and runtime AI settings."""

import json
import logging
import os
import sys
import threading
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import urlsplit

from fastapi.templating import Jinja2Templates
from jsonschema import SchemaError, ValidationError
from jsonschema import validate as js_validate

# --- Configuration ---
# The repository root (this file lives in app/).
BASE_DIR = Path(__file__).resolve().parent.parent
# Static files are served from the URL path `/static`, but the folder in
# the repository is named with a capital "S".
STATIC_DIR = BASE_DIR / "Static"
IMAGES_DIR = Path(os.getenv("IMAGES_DIR", STATIC_DIR / "images"))
_USING_VOLUME = IMAGES_DIR != STATIC_DIR / "images"
# Images are always served from /images (approved-only, see app/media.py),
# whether or not IMAGES_DIR is a mounted volume.
IMAGES_URL_PREFIX = "/images"
# Pre-generated WebP derivative widths: gallery grids, the detail page, and
# the detail page's enlarged view (built only for sources wider than the
# display size).
THUMB_WIDTH = 480
DISPLAY_WIDTH = 1600
LARGE_WIDTH = 2560
DERIVATIVE_WIDTHS = (THUMB_WIDTH, DISPLAY_WIDTH, LARGE_WIDTH)
WEBP_QUALITY = 80
SOCIAL_WIDTH = 1200
# Temporary backfill compatibility. No other value enables public originals.
PUBLIC_ORIGINALS = os.getenv("PUBLIC_ORIGINALS") == "true"
# Cloudflare cache purge for images that stop being public; both optional.
CLOUDFLARE_API_TOKEN = os.getenv("CLOUDFLARE_API_TOKEN", "").strip()
CLOUDFLARE_ZONE_ID = os.getenv("CLOUDFLARE_ZONE_ID", "").strip()
IMPORT_ROOT = Path(os.getenv("IMPORT_ROOT", BASE_DIR / "imports"))
GALLERY_TITLE = os.getenv("GALLERY_TITLE", "Artazzen Gallery")
SITE_URL = os.getenv("SITE_URL", "https://artazzen.com").rstrip("/")
# Cloudflare Content Signals Policy statement for /robots.txt and the
# Content-Signal header on public responses. Empty leaves both out. Keep it in
# step with the line Cloudflare's managed robots.txt adds above the app's.
CONTENT_SIGNAL = " ".join(
    os.getenv(
        "CONTENT_SIGNAL", "search=yes, ai-input=yes, ai-train=no, use=reference"
    ).split()
)
TEMPLATES_DIR = BASE_DIR / "templates"
SCHEMA_PATH = BASE_DIR / "ImageSidecar.schema.json"
CONFIG_PATH = BASE_DIR / "ai_config.json"

ALLOWED_IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".bmp",
    ".tiff",
}

ADMIN_USERNAME_ENV = "ADMIN_USERNAME"
ADMIN_PASSWORD_ENV = "ADMIN_PASSWORD"

BYTES_PER_MB = 1024 * 1024
try:
    MAX_UPLOAD_SIZE_BYTES = int(os.getenv("MAX_UPLOAD_SIZE_MB", "50")) * BYTES_PER_MB
except ValueError:
    MAX_UPLOAD_SIZE_BYTES = 50 * BYTES_PER_MB
UPLOAD_CHUNK_SIZE = 64 * 1024  # 64 KB streaming chunks

OPENAI_API_KEY_ENV_PRIMARY = "MY_OPENAI_API_KEY"
OPENAI_API_KEY_ENV_LEGACY = "My_OpenAI_APIKey"
OPENAI_MODEL_ENV = "OPENAI_IMAGE_METADATA_MODEL"
OPENAI_DEFAULT_MODEL = "gpt-6-luna"
# Reasoning model families: no 'temperature' parameter, and they spend output
# tokens on reasoning before emitting text.
REASONING_MODEL_PREFIXES = ("gpt-5", "gpt-6")
REASONING_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
DEFAULT_REASONING_EFFORT = "low"
# Models offered in the admin settings, with list prices and the efforts each
# one accepts. Shipped data; see ai_config/README.md.
MODEL_CATALOG_PATH = BASE_DIR / "ai_config" / "models.json"
MODEL_CATALOG_SCHEMA_PATH = BASE_DIR / "ai_config" / "models.schema.json"


def _load_model_catalog(path: Path) -> dict[str, Any]:
    """Read the model catalog and check it against its schema.

    A missing or invalid file must not stop the public site, so it yields an
    empty catalog (no model listed, no effort blocked) and an error in the log.
    """
    try:
        catalog = json.loads(path.read_text(encoding="utf-8"))
        schema = json.loads(MODEL_CATALOG_SCHEMA_PATH.read_text(encoding="utf-8"))
        js_validate(instance=catalog, schema=schema)
        model_ids = [entry["id"] for entry in catalog["models"]]
        if len(model_ids) != len(set(model_ids)):
            raise ValueError("model ids must be unique")
        return catalog
    except (OSError, ValueError, ValidationError, SchemaError):
        logging.getLogger(__name__).exception("Model catalog %s is unusable", path)
        return {"as_of": "", "estimated_input_tokens_per_image": 0, "models": []}


MODEL_CATALOG: dict[str, Any] = _load_model_catalog(MODEL_CATALOG_PATH)
# Efforts a model rejects with HTTP 400. A model outside the catalog has no
# entry, so nothing is blocked for it.
UNSUPPORTED_REASONING_EFFORTS: dict[str, frozenset[str]] = {
    entry["id"]: frozenset(REASONING_EFFORTS) - frozenset(entry["reasoning_efforts"])
    for entry in MODEL_CATALOG["models"]
}
# Bounds for the admin "Max output tokens" setting. Reasoning models spend
# output tokens on reasoning before emitting text, so a small budget yields
# incomplete (empty-text) responses.
MIN_OUTPUT_TOKENS = 4000
MAX_OUTPUT_TOKENS = 14000


def _coerce_reasoning_effort(value: Any, model: str) -> str:
    """Return a reasoning effort the given model accepts."""
    effort = str(value or "").strip().lower()
    if effort not in REASONING_EFFORTS:
        return DEFAULT_REASONING_EFFORT
    if effort in UNSUPPORTED_REASONING_EFFORTS.get(model, frozenset()):
        return DEFAULT_REASONING_EFFORT
    return effort


def _coerce_max_output_tokens(value: Any, default: int = MIN_OUTPUT_TOKENS) -> int:
    """Return an output token limit inside the allowed range.

    A value that is not a finite number yields `default` (itself clamped).
    """
    try:
        tokens = int(value)
    except (TypeError, ValueError, OverflowError):
        tokens = default
    return max(MIN_OUTPUT_TOKENS, min(MAX_OUTPUT_TOKENS, tokens))


try:
    OPENAI_TIMEOUT_SECONDS = float(os.getenv("OPENAI_TIMEOUT_SECONDS", "30"))
except ValueError:
    OPENAI_TIMEOUT_SECONDS = 30.0

# OPENAI_TIMEOUT_SECONDS fits the default settings (low effort, the minimum
# token limit). Higher efforts and limits make a reasoning model think longer,
# so the read timeout grows with both, up to this ceiling.
OPENAI_MAX_TIMEOUT_SECONDS = 300.0
REASONING_EFFORT_TIMEOUT_FACTORS: dict[str, float] = {
    "none": 1.0,
    "minimal": 1.0,
    "low": 1.0,
    "medium": 1.5,
    "high": 2.0,
    "xhigh": 3.0,
    "max": 4.0,
}


def _openai_timeout_seconds(ai_cfg: dict[str, Any]) -> float:
    """Return the OpenAI read timeout for the given AI settings.

    The base timeout is scaled by the reasoning effort (reasoning models only)
    and by the output token limit relative to MIN_OUTPUT_TOKENS, then capped.
    It never drops below OPENAI_TIMEOUT_SECONDS, and an operator who sets that
    above the ceiling keeps their value.
    """
    timeout = OPENAI_TIMEOUT_SECONDS
    if str(ai_cfg.get("model", "")).startswith(REASONING_MODEL_PREFIXES):
        timeout *= REASONING_EFFORT_TIMEOUT_FACTORS.get(
            str(ai_cfg.get("reasoning_effort", "")), 1.0
        )
    tokens = _coerce_max_output_tokens(ai_cfg.get("max_output_tokens"))
    timeout *= tokens / MIN_OUTPUT_TOKENS
    ceiling = max(OPENAI_MAX_TIMEOUT_SECONDS, OPENAI_TIMEOUT_SECONDS)
    return max(OPENAI_TIMEOUT_SECONDS, min(timeout, ceiling))


# Create necessary directories if they don't exist
STATIC_DIR.mkdir(parents=True, exist_ok=True)
IMAGES_DIR.mkdir(parents=True, exist_ok=True)
IMPORT_ROOT.mkdir(parents=True, exist_ok=True)
TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
(STATIC_DIR / "css").mkdir(parents=True, exist_ok=True)  # For optional CSS


class _BelowWarning(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno < logging.WARNING


def split_stream_handlers(
    stdout: TextIO, stderr: TextIO, formatter: logging.Formatter | None = None
) -> list[logging.Handler]:
    """Handlers that write records below WARNING to stdout, the rest to stderr.

    Railway marks every stderr line as an error, so INFO logged to stderr
    (the logging default) shows up as errors in its log view.
    """
    out = logging.StreamHandler(stdout)
    out.addFilter(_BelowWarning())
    err = logging.StreamHandler(stderr)
    err.setLevel(logging.WARNING)
    for handler in (out, err):
        handler.setFormatter(formatter or logging.Formatter(logging.BASIC_FORMAT))
    return [out, err]


logging.basicConfig(
    level=logging.INFO, handlers=split_stream_handlers(sys.stdout, sys.stderr)
)
# Uvicorn configures its "uvicorn" logger (server lifecycle messages, all on
# stderr) before it imports the app; split it the same way, keeping its format.
_uvicorn_logger = logging.getLogger("uvicorn")
if _uvicorn_logger.handlers:
    _uvicorn_logger.handlers = split_stream_handlers(
        sys.stdout, sys.stderr, _uvicorn_logger.handlers[0].formatter
    )
logger = logging.getLogger(__name__)

templates = Jinja2Templates(directory=TEMPLATES_DIR)
templates.env.globals["site_url"] = SITE_URL
# Public URL of the separate upscaler service (services/upscaler). The admin
# nav links to it only when set; the gallery itself never upscales.
templates.env.globals["upscaler_url"] = os.getenv("UPSCALER_URL", "").strip()


def _https_url(value: str, name: str) -> str:
    """Return ``value`` if it is a valid https URL, else "" (logged)."""
    value = value.strip()
    if not value:
        return ""
    try:
        parsed = urlsplit(value)
        valid = parsed.scheme.lower() == "https" and bool(parsed.hostname)
    except ValueError:
        valid = False
    if not valid:
        logger.warning("Ignoring %s: only valid https:// URLs are allowed", name)
        return ""
    return value


def _parse_support_links(raw: str) -> list[dict[str, str]]:
    """Parse ``Label|https://url; Label|https://url`` into label/url dicts."""
    links: list[dict[str, str]] = []
    for entry in raw.split(";"):
        label, sep, url = entry.partition("|")
        label = label.strip()
        url = _https_url(url, "SUPPORT_LINKS entry") if sep else ""
        if label and url:
            links.append({"label": label, "url": url})
        elif entry.strip():
            logger.warning("Ignoring malformed SUPPORT_LINKS entry: %r", entry)
    return links


# Hosted checkout for the early-access Fire Opal lifetime membership (/join).
FIRE_OPAL_PAYLINK_URL = _https_url(
    os.getenv("FIRE_OPAL_PAYLINK_URL", ""), "FIRE_OPAL_PAYLINK_URL"
)
# Sponsorship/donation links on other platforms (/join), optional.
SUPPORT_LINKS = _parse_support_links(os.getenv("SUPPORT_LINKS", ""))
# Artwork shown beside the offer on /join: the file name of an approved image
# (a path is accepted; only its last part is used). Optional.
JOIN_FEATURE_IMAGE = Path(os.getenv("JOIN_FEATURE_IMAGE", "").strip()).name

# RLock: writers that must make a read-merge-write cycle atomic (e.g. the
# AI populate persist path) hold it across _write_sidecar, which acquires
# it again.
sidecar_lock = threading.RLock()
config_lock = threading.Lock()

# Runtime AI configuration, populated by the app lifespan and the admin
# config routes. Kept at module level (not app.state) so every layer reads
# the same source of truth.
runtime_ai_config: dict[str, Any] = {}


def _coerce_bool(value: Any) -> bool:
    """Safely coerce a bool or string to a Python bool.

    Strings like "false"/"0"/"no" become False; plain bool() would treat
    any non-empty string as True.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "y"}
    return bool(value)


def _get_ai_config() -> dict[str, Any]:
    """Return runtime AI config with env fallbacks."""
    cfg = runtime_ai_config
    enabled = _coerce_bool(cfg.get("enabled", True))
    model = str(cfg.get("model", os.getenv(OPENAI_MODEL_ENV, OPENAI_DEFAULT_MODEL)))
    try:
        temperature = float(cfg.get("temperature", 0.6))
    except (TypeError, ValueError):
        temperature = 0.6
    return {
        "enabled": enabled,
        "model": model,
        "temperature": temperature,
        "reasoning_effort": _coerce_reasoning_effort(
            cfg.get("reasoning_effort"), model
        ),
        "max_output_tokens": _coerce_max_output_tokens(cfg.get("max_output_tokens")),
        "default_artist": str(cfg.get("default_artist", "")),
        "artist_in_prompt": _coerce_bool(cfg.get("artist_in_prompt", False)),
        "default_copyright": str(cfg.get("default_copyright", "")),
    }


def _parse_bool_env(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    candidate = value.strip().lower()
    if candidate in {"1", "true", "yes", "y", "on"}:
        return True
    if candidate in {"0", "false", "no", "n", "off"}:
        return False
    try:
        return bool(int(candidate))
    except ValueError:
        return default


def _parse_float_env(value: str | None, default: float) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _parse_int_env(value: str | None, default: int) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# Automatic OpenAI retries for an image whose attempt left fields
# empty: at most AI_MAX_RETRIES more tries, AI_RETRY_DELAY_SECONDS apart.
AI_MAX_RETRIES = max(0, _parse_int_env(os.getenv("AI_MAX_RETRIES"), 5))
AI_RETRY_DELAY_SECONDS = max(
    5.0,
    _parse_float_env(os.getenv("AI_RETRY_DELAY_SECONDS"), 60.0),
)


# Read by the admin settings form.
templates.env.globals["ai_models"] = MODEL_CATALOG
templates.env.globals["ai_default_model"] = OPENAI_DEFAULT_MODEL
templates.env.globals["ai_token_limits"] = {
    "min": MIN_OUTPUT_TOKENS,
    "max": MAX_OUTPUT_TOKENS,
}
templates.env.globals["ai_max_retries"] = AI_MAX_RETRIES


def _default_ai_config_from_env() -> dict[str, Any]:
    return {
        "enabled": _parse_bool_env(os.getenv("AI_METADATA_ENABLED"), True),
        "model": os.getenv(OPENAI_MODEL_ENV, OPENAI_DEFAULT_MODEL),
        "temperature": _parse_float_env(
            os.getenv("OPENAI_IMAGE_METADATA_TEMPERATURE"), 0.6
        ),
        "reasoning_effort": DEFAULT_REASONING_EFFORT,
        "max_output_tokens": _coerce_max_output_tokens(
            os.getenv("OPENAI_IMAGE_METADATA_MAX_TOKENS")
        ),
        "default_artist": os.getenv("DEFAULT_ARTIST", ""),
        "artist_in_prompt": False,
        "default_copyright": os.getenv("DEFAULT_COPYRIGHT", ""),
    }


def _sanitize_ai_config(cfg: dict[str, Any]) -> dict[str, Any]:
    out = dict(_default_ai_config_from_env())
    if isinstance(cfg, dict):
        if "enabled" in cfg:
            out["enabled"] = _coerce_bool(cfg.get("enabled"))
        if isinstance(cfg.get("model"), str) and cfg.get("model").strip():
            out["model"] = cfg["model"].strip()
        try:
            t = float(cfg.get("temperature", out["temperature"]))
            out["temperature"] = max(0.0, min(2.0, t))
        except (TypeError, ValueError):
            pass
        out["max_output_tokens"] = _coerce_max_output_tokens(
            cfg.get("max_output_tokens"), out["max_output_tokens"]
        )
        if isinstance(cfg.get("default_artist"), str):
            out["default_artist"] = cfg["default_artist"].strip()
        if "artist_in_prompt" in cfg:
            out["artist_in_prompt"] = _coerce_bool(cfg.get("artist_in_prompt"))
        if isinstance(cfg.get("default_copyright"), str):
            out["default_copyright"] = cfg["default_copyright"].strip()
        out["reasoning_effort"] = _coerce_reasoning_effort(
            cfg.get("reasoning_effort", out["reasoning_effort"]), out["model"]
        )
    return out


def _load_ai_config() -> dict[str, Any]:
    from contextlib import suppress

    base = _default_ai_config_from_env()
    if CONFIG_PATH.exists():
        with suppress(json.JSONDecodeError, OSError):
            persisted = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            return _sanitize_ai_config({**base, **(persisted or {})})
    return base


def _save_ai_config(cfg: dict[str, Any]) -> None:
    from app import sidecars

    with config_lock:
        sidecars._atomic_write_json(CONFIG_PATH, _sanitize_ai_config(cfg))
