# Copilot Instructions for ArtazzenDotCom

## Project Overview

ArtazzenDotCom is a FastAPI + Jinja2 artwork gallery and curation platform. Public gallery at `/`, admin dashboard at `/admin`. Deployed on Railway, auto-deploys from `main`.

## Atlassian

For requested Atlassian work, use [Jira `ART` · board 34](https://artazzen-dev.atlassian.net/jira/software/projects/ART/boards/34) and [Confluence `ART` · proposed space](https://artazzen-dev.atlassian.net/wiki/spaces/ART). Atlassian/Jira connectors, MCP or Rovo MCP may show only one organization. If access fails or only `RCP`, `KAN`, `PLZG` and `CURS` appear, check Artazzen's ignored `.atlassian/.env` and root `.env` in a trusted local session for direct API credentials before reporting unavailable. Verify the site and key first. Never expose secrets or load them in untrusted PR jobs. Follow [the access checks](../CLAUDE.md#atlassian).

## Code Review

- Flag concrete regressions in changed behavior using repository evidence; avoid formatting-only comments and speculative scale concerns.
- Check admin mutations and uploads for authentication, path safety, validation, and exposure of private originals or unapproved artwork through public routes.
- Check sidecar and curation registry changes against their schemas; preserve fields, atomic writes, membership and ordering, and safe concurrent updates.
- Check media and cache changes for approved-only derivatives, correct invalidation and purges, and stale public pages or previews.
- Check SEO changes for consistent canonical, Open Graph, JSON-LD, robots and sitemap output for approved works.
- Check agent discovery and negotiated pages: list only approved works in `/llms.txt`, keep `Vary: Accept` on both HTML and Markdown, and keep Markdown responses `no-store`.
- Check intake and background work for lost or duplicated work, stale state, and regression tests; preserve acyclic app layers and `Static/` capitalization.
- On follow-up reviews, avoid repeating resolved feedback and focus on changed lines unless an unchanged issue is critical.

## Architecture

Modular FastAPI app with layered `app/` package. `main.py` is the uvicorn entrypoint and compatibility shim; application logic lives in the `app/` package.

```
main.py                  # Entrypoint + compat shim (uvicorn main:app)
app/
  config.py              # Paths, env, runtime AI config
  sidecars.py            # Schema, path safety, sidecar/metadata I/O
  media.py               # Image URLs, cache headers, WebP derivatives, CDN purge
  ai_metadata.py         # OpenAI prompt/request/populate pipeline
  curation.py            # Collections + series registries, migration
  watcher.py             # Event-driven intake and pending index
  seo.py                 # Canonical URLs, OG/Twitter context, JSON-LD builders
  markdown.py            # Markdown representations of public pages
  security.py            # Basic auth dependency + security headers
  routes_admin.py        # All /admin routes (APIRouter)
  routes_public.py       # Gallery, artwork detail, collections (APIRouter)
  factory.py             # create_app: lifespan, mounts, middleware, routers
manage_sidecars.py       # CLI: validate/migrate sidecars + curation registries
ImageSidecar.schema.json # Authoritative schema for per-image metadata
templates/               # Jinja2: base + base_admin, pages extend them
Static/                  # Mounted at /static (preserve capital S)
  css/                   # Stylesheets
  images/                # Artwork files + co-located .json sidecars
    .curation/           # collections.json + series.json registries
tests/                   # Pytest suite including intake and route tests
```

Layering (no cycles): `config → sidecars → media → ai_metadata → curation → watcher → seo → markdown/security/routes → factory → main`.

## Key Concepts

- **Image sidecars**: Every image in `Static/images/` has a co-located `.json` sidecar conforming to `ImageSidecar.schema.json`. Required fields: `title`, `description`, `ai_generated`, `ai_details`, `status`, `detected_at`.
- **Collections (v3)**: Album-like groups. Sidecar `collections` array is authoritative membership; metadata lives in `.curation/collections.json`.
- **Series (v3)**: Ordered groups of related edits, owned by one collection. Registry at `.curation/series.json` is authoritative.
- **Intake**: A single consumer processes queued artwork after admin changes. Startup, AI settings changes and authenticated reconciliation request discovery.
- **AI metadata**: Optional OpenAI integration generates titles/descriptions, controlled via `/admin/config`.
- **SEO metadata**: Every public page gets canonical URLs, Open Graph and Twitter Card tags, and optional JSON-LD (`VisualArtwork`, `BreadcrumbList`). `/robots.txt` disallows `/admin`; `/sitemap.xml` is generated at request time for approved artworks and collections that are non-empty or have child collections.

## Coding Standards

- Python >= 3.11, PEP 8, type hints throughout.
- Logging via `logging.getLogger(__name__)` — no `print()` in production paths.
- `snake_case` for functions/variables; `PascalCase` for classes.
- Never rename or relocate the `Static/` directory — FastAPI mount depends on the exact capitalisation.
- Sidecar JSON must conform to `ImageSidecar.schema.json`; always validate after writing.
- New application code goes in the `app/` module that owns its layer, not in `main.py`.

## Environment & Dependencies

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
test -e .env || cp .env.example .env  # set ADMIN_PASSWORD locally
uvicorn main:app --reload --env-file .env  # dev server → http://127.0.0.1:8000/
```

Key env vars: `ADMIN_PASSWORD` (required for admin), `MY_OPENAI_API_KEY`, `IMAGES_DIR` (defaults to `Static/images`), `OPENAI_IMAGE_METADATA_MODEL`, `OPENAI_TIMEOUT_SECONDS`, `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ZONE_ID` (optional cache purge).

Images are public only when `status == "approved"`: `/images` (`media.PublicImageFiles`) enforces it, `/static` never serves `images/`, and admin previews use `/admin/image/{name}`. Build image URLs with `app/media.py` helpers, not by hand.

## Testing & Validation

```bash
pytest                              # test suite
python manage_sidecars.py validate  # sidecar + curation registry schema check
```

Regression-check: gallery view (`/`), admin dashboard (`/admin`), upload flow, collections (`/collections`), metadata persistence, and SEO output (`/robots.txt`, `/sitemap.xml`, canonical/OG/Twitter tags, JSON-LD).

## Common Pitfalls

- Use `sidecars.sidecar_mutation_lock.held()` for sidecar mutations and the existing `_save_admin_settings` path for AI settings. `_save_ai_config` acquires its own lock. The intake index has a separate async lock.
- Image uploads are validated against `ALLOWED_IMAGE_EXTENSIONS`.
- Write sidecars atomically (`write temp → rename`) so concurrent readers see complete files.
- Do not introduce extra keys beyond `ImageSidecar.schema.json`, and do not drop required keys from sidecar JSON.
- Cross-module calls go through module attributes (e.g. `config.IMAGES_DIR`).

## 📚 AI-Generated Code Documentation

DocBot can generate repository documentation under `_docs/` after a documentation run is approved. This configuration change does not create that folder by itself.

When `_docs/` is present, it may provide:

- **Function-level documentation** - Parameters, return values, and function relationships
- **File overviews** - Purpose and functionality of each module
- **Directory indexes** - Navigation that mirrors the repository structure
- **Direct source code links** - Line references to the source revision used for generation

**When assisting with development:**

- Use `_docs/` as a navigation aid, not as an authoritative source
- Verify generated claims and line links against the current source code
- Treat the current source code and tests as authoritative when they disagree with generated documentation

**Expected documentation structure:**

- `_docs/README.md` - Main documentation index
- Additional folders mirror the documented repository structure

## Excluded Paths

Do not analyze, lint, or comment on files in these directories — they contain agent skills and generated artifacts that are not part of the application codebase:

- `.claude/skills/`
- `.claude/agents/`
- `.claude/commands/`
- `.copilot/skills/`
- `.github/instructions/`
- `artazzen-design-system/`
- `AGENTS.md` (generated file)
