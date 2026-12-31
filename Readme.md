# Artwork Gallery Web Application

ArtazzenDotCom is a FastAPI + Jinja2 artwork gallery and curation platform. Images live on disk with JSON "sidecars" that describe each piece, while the app provides a public gallery, collection pages, and an admin dashboard for uploads, reviews, and optional AI-powered metadata generation.

**Production**: [artazzen.com](https://artazzen.com) — deployed on Railway, auto-deploys from `main`.

## Highlights

- Responsive gallery view with artwork detail pages and the Techno-Botanical accent palette.
- Collections (nested, multi-membership albums) and series (ordered groups of related edits).
- Admin dashboard (`/admin`) for uploads, metadata review, curation, and AI configuration.
- Per-image JSON sidecars validated against `ImageSidecar.schema.json`; no centralized manifest.
- `/llms.txt` lists the collections and approved artwork for AI agents ([llmstxt.org](https://llmstxt.org/) layout), built on each request.
- SEO: canonical URLs, Open Graph + Twitter Card tags, JSON-LD (`VisualArtwork`, `BreadcrumbList`), dynamic sitemap, and robots.txt.
- Public pages answer `Accept: text/markdown` with a Markdown version for AI agents ([md4a](https://github.com/adamtasteslikegood/md4a-fastapi)).
- Event-driven intake prepares new artwork without polling the image volume.
- Optional OpenAI-powered title and description generation with per-field regeneration and preview mode.
- "Techno-Botanical" design system documented in `DESIGN.md`.

## Requirements

- Python 3.11 or newer
- `pip` for dependency management
- (Optional) OpenAI API key for AI metadata suggestions

## Quick Start

```bash
git clone https://github.com/adamtasteslikegood/ArtazzenDotCom.git
cd ArtazzenDotCom
python -m venv .venv
source .venv/bin/activate            # use .\.venv\Scripts\activate on Windows
pip install -r requirements.txt
test -e .env || cp .env.example .env  # set ADMIN_PASSWORD locally, preserve existing credentials
uvicorn main:app --reload --env-file .env
```

Gallery: `http://127.0.0.1:8000/` | Admin: `http://127.0.0.1:8000/admin`

For Markdown, run `curl -i -H 'Accept: text/markdown' http://127.0.0.1:8000/`.
The gallery, collections, artwork and join pages negotiate at their normal URLs.
Ordinary requests and `text/markdown;q=0` still get HTML. Markdown is generated
on each request, uses the current deployment for internal links and images, and
is sent with `Cache-Control: no-store`. `/llms.txt` remains a separate plain-text
index with canonical links. See [the edge cache prerequisite](CLAUDE.md#cloudflare-cache-purge)
before enabling this behind Cloudflare.

## Project Layout

```
main.py                  # Entrypoint + compat shim (uvicorn main:app)
app/
  config.py              # Paths, env, runtime AI config (single source of truth)
  sidecars.py            # Schema, path safety, sidecar/metadata I/O
  media.py               # Image URLs, cache headers, WebP derivatives, CDN purge
  ai_metadata.py         # OpenAI prompt/request/populate pipeline
  curation.py            # Collections + series registries, migration, dedup
  watcher.py             # Targeted intake, pending index and explicit recovery
  seo.py                 # Canonical URLs, OG/Twitter context, JSON-LD builders
  markdown.py            # Negotiate and convert the rendered public pages
  security.py            # Basic auth dependency + security headers
  routes_admin.py        # All /admin routes (APIRouter)
  routes_public.py       # Gallery, artwork detail, collections (APIRouter)
  factory.py             # create_app: lifespan, mounts, middleware, routers
manage_sidecars.py       # CLI: validate/migrate sidecars + curation registries
ImageSidecar.schema.json # Authoritative schema for per-image metadata
ai_config/               # AI model catalog: models.json (prices, efforts), schema, README
CollectionsRegistry.schema.json  # Schema for .curation/collections.json
SeriesRegistry.schema.json       # Schema for .curation/series.json
templates/               # Jinja2: base + base_admin, pages extend them
Static/                  # Mounted at /static (preserve capital S)
  css/                   # Stylesheets (Techno-Botanical design system)
  images/                # Artwork files + co-located .json sidecars
    .curation/           # collections.json + series.json registries
scripts/                 # Migration, branch status, codegen utilities
tests/                   # Pytest suite including intake and route tests
```

Module layering (no cycles): `config -> sidecars -> media -> ai_metadata -> curation -> watcher -> seo -> markdown/security/routes -> factory -> main`.

## Route Map

| Path                           | Method   | Purpose                                  |
| ------------------------------ | -------- | ---------------------------------------- |
| `/`                            | GET      | Public gallery                           |
| `/artwork/{image_filename}`    | GET      | Single artwork detail                    |
| `/collections`                 | GET      | Collections index                        |
| `/collections/{slug}`          | GET      | Collection page (series strips + grid)   |
| `/robots.txt`                  | GET      | SEO: robots.txt with sitemap directive   |
| `/sitemap.xml`                 | GET      | SEO: dynamic XML sitemap                 |
| `/llms.txt`                    | GET      | Catalog index for AI agents (llms.txt)   |
| `/admin`                       | GET      | Admin dashboard                          |
| `/admin/review`                | GET      | Review queue                             |
| `/admin/review/{image_name}`   | GET      | Review specific image                    |
| `/admin/upload`                | POST     | Upload artwork                           |
| `/admin/import-path`           | POST     | Import from filesystem                   |
| `/admin/metadata/{image_name}` | POST     | Save image metadata                      |
| `/admin/api/new-files`         | GET      | JSON: pending and gallery files          |
| `/admin/reconcile`             | POST     | Queue a volume discovery pass (admin)    |
| `/admin/api/collections`       | GET/POST | Collections registry CRUD                |
| `/admin/api/series`            | GET/POST | Series registry CRUD                     |
| `/admin/config`                | GET/POST | AI config CRUD                           |
| `/admin/config/reset`          | POST     | Reset AI config to defaults              |
| `/admin/ai/regenerate`         | POST     | AI regeneration (fields, force, preview) |

## Metadata Workflow

1. Upload or import through the admin, or copy files into `IMAGES_DIR` and request discovery as described below. Supported formats: JPG/JPEG, PNG, GIF, WebP, BMP, TIFF.
2. Intake creates a missing JSON sidecar (same filename, `.json` extension) with required fields:
   - `title` (string)
   - `description` (string)
   - `ai_generated` (boolean)
   - `ai_details` (object)
   - `status` (`"pending"` | `"approved"` | `"hidden"`)
   - `detected_at` (Unix epoch seconds, number)
3. The admin review page (`/admin/review`) lets you edit metadata, approve/hide items, assign collections, and save changes atomically.
4. Sidecars validate against `ImageSidecar.schema.json`. Run `python manage_sidecars.py validate` after any manual edits.

### When artwork is processed

Catalog text comes only from the sidecar, a curator, or configured AI. Missing or empty catalog fields are never inferred from embedded EXIF/IPTC/XMP. Originals are not modified; rendering a WebP still decodes pixels and handles orientation, size, transparency and compatible RGB color profiles. Each derivative set has a build record in `.derived/`. Public pages use a placeholder until a fresh derivative exists. Missing social or sitemap images are omitted, never replaced with the original.

Treat `IMAGES_DIR` as trusted application storage: grant write access only to the app and trusted administrators. A process that can rewrite artwork, directory entries or approval JSON on that volume already controls what the gallery can publish. Stage outside the volume before importing from untrusted sources.

- **Admin writes:** committed uploads/imports, replacements and edits notify intake about the affected filenames. The response need not wait for WebP encoding or automatic AI. Authenticated admin previews can still use the original. Admin reads and gallery requests never start intake. The review list is a snapshot and may still be filling during startup; use Refresh to see later results, not to start new work. Public delivery always checks the current approval status.
- **Direct volume changes:** there is **no filesystem listener or periodic scan**. After copying, replacing, editing or removing files out of band, use the review dashboard’s discovery action or authenticated `POST /admin/reconcile`, then refresh the list. Finish the entire copy first (prefer staging plus atomic rename). Reconciliation also runs once on startup and when AI settings change. An approved sidecar can affect the public gallery immediately, before discovery; use pending status for unreviewed files. Direct edits bypass the admin’s CDN purge: use the admin to take a previously public work down.
- **Backfill and recovery:** a discovery pass lists the volume, indexes pending entries in batches, and queues individual files for a single background consumer. Duplicate queued names collapse; a change arriving during processing schedules a follow-up. The worker exits when done. Overlapping discovery requests coalesce. Shutdown finishes current work; the next startup reconstructs pending and unfinished work from the volume. Correct a broken file or permissions and request discovery again. No DB or external queue is needed; this design targets **one app process per volume**.
- **AI:** automatic calls still only fill missing eligible fields when enabled. Each retryable failure can schedule a delayed wake for that image alone (`AI_RETRY_DELAY_SECONDS`, `AI_MAX_RETRIES`); a timeout or incomplete reply tied to unchanged request settings does not schedule a retry. A missing key or disabled AI does not spin. Attempt timestamps/settings survive in the sidecar; as before, the retry counter is process-local and a restart can grant more attempts. Manual regeneration remains available. A hard stop after the provider accepts a request but before its result reaches disk can repeat that request after recovery; this is not exactly-once billing.

An image-only replacement preserves its current review state. For a paired image/sidecar replacement the old approval is withheld while files change; only the final sidecar can publish the new pair. If a rename fails, intake attempts to restore the previous files. If rollback also fails, or the process is killed mid-publish, inspect the hidden `.intake-recovery-*` directory on the volume. Restore the intended pixels **before** their sidecar, then request discovery. Startup does not guess which half of an interrupted admin upload to publish or delete its recovery copies.

## AI Metadata Support

Enable automatic suggestions via environment variables:

```bash
export MY_OPENAI_API_KEY=sk-...
export OPENAI_IMAGE_METADATA_MODEL=gpt-6-luna   # startup fallback
```

Runtime settings persist in `ai_config.json` and are editable from the admin UI under **AI Metadata Settings**. When that file contains a model, it takes precedence over `OPENAI_IMAGE_METADATA_MODEL`; use the admin reset action to reload and persist the environment defaults. The app triggers AI generation when new assets arrive or when you request suggestions during review. Per-field regeneration and preview mode are available from the review detail page.

## Environment Variables

See `.env.example` for the full list. Key variables:

| Variable                           | Default                                                | Description                                                                                                         |
| ---------------------------------- | ------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------- |
| `SITE_URL`                         | `https://artazzen.com`                                 | Canonical site URL for SEO (sitemap, canonical tags)                                                                |
| `CONTENT_SIGNAL`                   | `search=yes, ai-input=yes, ai-train=no, use=reference` | Content Signals line in `/robots.txt` and `Content-Signal` header outside `/admin`; empty sends neither             |
| `UPSCALER_URL`                     | (unset)                                                | Public URL of the separate upscaler service (`services/upscaler`); the admin shows an "Upscaler" link only when set |
| `IMAGES_DIR`                       | `Static/images`                                        | Image storage path. Set to `/data/images` on Railway                                                                |
| `IMPORT_ROOT`                      | `imports`                                              | Allowed source directory for admin filesystem imports                                                               |
| `ADMIN_USERNAME`                   | `admin`                                                | Basic auth username for admin                                                                                       |
| `ADMIN_PASSWORD`                   | _(none)_                                               | Basic auth password (**required** for admin access)                                                                 |
| `MY_OPENAI_API_KEY`                | _(none)_                                               | OpenAI API key for AI metadata                                                                                      |
| `OPENAI_IMAGE_METADATA_MODEL`      | `gpt-6-luna`                                           | Startup model fallback; persisted AI config wins                                                                    |
| `OPENAI_IMAGE_METADATA_MAX_TOKENS` | `4000`                                                 | Startup output token limit, kept inside 4,000 to 14,000; persisted AI config wins                                   |
| `OPENAI_TIMEOUT_SECONDS`           | `30`                                                   | Base OpenAI timeout; scaled by effort and token limit, to 300 s (or this, if higher)                                |
| `AI_MAX_RETRIES`                   | `5`                                                    | Automatic AI retries per image after a failed attempt                                                               |
| `AI_RETRY_DELAY_SECONDS`           | `60`                                                   | Minimum seconds between automatic AI retries                                                                        |
| `MAX_UPLOAD_SIZE_MB`               | `50`                                                   | Max upload file size                                                                                                |
| `CLOUDFLARE_API_TOKEN`             | _(none)_                                               | Cache Purge token; enables purge of unpublished images and of public pages                                          |
| `CLOUDFLARE_ZONE_ID`               | _(none)_                                               | Cloudflare zone id, required with the token                                                                         |

By default, `/images` serves only fresh derivatives of approved artwork. Grids use 480 px WebP and artwork pages and sitemap entries use 1600 px WebP. Zoom opens the 2560 px WebP when available (sources wider than 1600 px), otherwise the display copy. Social cards and artwork JSON-LD use a 1200 px JPEG with transparency composited over Parchment. Animated GIFs and WebPs use still previews from the first frame. The files in `IMAGES_DIR/.derived/` are never upscaled. Small copies can retain the source dimensions. Versioned assets cache for a year; unversioned ones cache for an hour. Use authenticated `/admin/image/{name}` for originals.

**Image purge recovery:** When Cloudflare purge is configured, the gallery records image tags in `IMAGES_DIR/.curation/pending-purges.json` before withdrawing artwork. Keep this file on the image volume. The app retries unconfirmed image purges in the background and replays outstanding tags on startup, even if the artwork itself has been deleted. The journal is synced to disk, so it also survives a host crash. If Cloudflare confirms a purge but the journal cannot be updated, the purge is not resent; the entry stays for startup to replay. A restart can repeat a successful purge harmlessly. With purge disabled, the app leaves existing records untouched and does not record new withdrawals.

If the app logs `Cannot recover image purges` or `Cannot record image purges`, check volume permissions, free space and the journal. Unapprove and delete return 503 if the record cannot be saved; uploads and imports skip the affected file group. Preserve the journal, repair storage or restore a valid copy, then restart and verify outstanding tags clear. If records cannot be recovered, arrange a manual Cloudflare purge of affected previews; a page purge alone does not remove images.

**Cutover:** Only literal `PUBLIC_ORIGINALS=true` temporarily keeps direct approved original URLs working for backfill. Leave it unset for private delivery. Before promoting to production, finish intake, verify all expected previews and sitemap images, and review animated stills. Block edge refills, drain in-flight requests and purge all previously public originals (including historical URLs). Require confirmation of coverage or an approved zone-wide purge. Verify bare and versioned original URLs return 404 with `Cache-Control: no-store` at origin and through Cloudflare after lifting the block. If verification fails, restore the block and keep originals private. Deploying the app alone does not revoke cached copies.

## Managing PR preview artwork

Run `scripts/manage-seed.sh` from a trusted checkout, **not a Railway service**. It targets the existing `seed/images.tar` in the `staging-dev` bucket regardless of your linked environment. It never copies a service volume or changes Railway variables. Remote commands use your logged-in Railway CLI to retrieve staging bucket credentials in memory. No AWS exports or keys in the repo are needed.

On each Mac, use Python 3.11+ and the Railway CLI with `railway api` support. The wrapper prefers the repo's `.venv`; set `PYTHON` to override.

```bash
python3 -m venv .venv  # only if you don't already have one
.venv/bin/python -m pip install pillow jsonschema 'boto3>=1.36'
railway login          # if not already signed in
./scripts/manage-seed.sh download  # first time: populates ignored test_data/images/
./scripts/manage-seed.sh status
```

Edit the folder, not the bucket. Save sidecars and registries as UTF-8 without a BOM. Each image needs a same-stem JSON sidecar. If `study.jpg` and `study.PNG` share `study.json`, keep the sidecar until you remove the last image with that stem. Include both images in the same series: one shared sidecar cannot mirror different memberships. Update any collection covers and series references in `.curation/`. Include only approved, preview-safe works: anyone with the signed link can read the originals and metadata. Validation checks the schemas and rejects unexpected files, missing pairs, non-approved works, and EXIF GPS data. Review the content yourself too.

```bash
./scripts/manage-seed.sh validate       # offline
./scripts/manage-seed.sh publish        # dry run: review the file list
./scripts/manage-seed.sh publish --yes  # replace the shared archive
```

Download refuses to overwrite local work. Keep the adjacent `test_data/.images.etag` revision file. If another computer has published since your last download, run `./scripts/manage-seed.sh download --dir test_data/fresh`, reapply your edits there, and pass `--dir test_data/fresh` to validate, status and publish. Paths are relative to the repo root.

Publishing keeps existing unexpired links working. To renew the 90-day link **without uploading**, run `./scripts/manage-seed.sh renew | pbcopy` on macOS. Paste it into the unsealed `SEED_ARCHIVE_URL` on the `pr-preview-base-env` gallery service. Never log or commit the link. New previews use the updated archive; existing volumes keep files already present, including removed works. Remove those separately if needed.

## Testing

```bash
pytest                              # Run test suite
python manage_sidecars.py validate  # Validate all sidecars + curation registries
```

CI also runs `ruff check`, `black --check`, and `npx prettier --check`.

## Useful Commands

```bash
# Development
uvicorn main:app --reload --env-file .env     # Start dev server with local env
pytest                                       # Run test suite
python manage_sidecars.py validate           # Validate sidecar JSON

# Local API probes: replace admin if the server uses a different ADMIN_USERNAME.
# Curl prompts for the password. The upload writes a test image.
curl --user admin http://127.0.0.1:8000/admin/api/new-files
curl --user admin -F "files=@image.jpg" http://127.0.0.1:8000/admin/upload
curl --user admin http://127.0.0.1:8000/admin/config

# Branch management
bash scripts/ahead-behind.sh                 # Branch divergence vs default
bash scripts/ahead-behind.sh --base dev      # Branch divergence vs dev
```

## Development Notes

- Application code lives in the `app/` package; `main.py` is a thin entrypoint/shim. New code goes in the module that owns its layer.
- Follow PEP 8 with type hints and `logging.getLogger(__name__)`.
- Keep handlers asynchronous and avoid blocking I/O on request paths.
- `Static/` is capital-S everywhere; FastAPI mounts it at `/static`.
- Templates use the Techno-Botanical design system from `DESIGN.md`.
- Sidecar JSON must validate against `ImageSidecar.schema.json`.

## Contributing

- Keep commits small, imperative, and scoped (e.g., `Add admin metadata review`).
- Branch from `dev`, never from `main`. PRs target `dev`. See `BRANCHING_STRATEGY.md`.
- Document UI changes with screenshots and verification steps in PRs.
- Discuss significant architectural changes before implementation.

## License & Credits

This project is released under the MIT License — see `LICENSE` for details.

Maintainers: Adam Schoen, Allison Lunn, Gemini 2.5, Claude 3.5 Sonnet
Built with FastAPI, Jinja2, Pillow, and friends.
