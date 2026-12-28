# CLAUDE.md — ArtazzenDotCom

Artwork gallery and curation platform built with FastAPI + Jinja2. Public gallery at `/`, admin dashboard at `/admin`.

## Session memory

Every agent, every session: start with `.session-memory/HANDOFF.md`, then `.session-memory/TODO.md`, then recent entries in `.session-memory/PROGRESS.md`. Verify the branch, revision, working tree and relevant evidence before relying on notes. Reconcile discrepancies. Notes provide context, not permission to start work.

- **HANDOFF**: Capture user intent, constraints, current focus, reasoning, useful brainstorming and side questions. Distinguish ideas from decisions. Link relevant artifacts, branches and issues. Record blockers, the exact stopping point and one next action. Aim for under 100–200 lines; shorter is fine.
- **TODO**: Prioritize outstanding actions with dependencies and references. Keep unresolved work; move completions to progress. Don't turn speculation or errors into assignments. Link to the durable backlog in `TODOS.md` rather than copying it.
- **PROGRESS**: Group dated changes, decisions, reasons, checks and gaps by session, not message (soft limit: 200–300 lines).

Save meaningful planning, discoveries, reversals and implementation milestones as they happen, and before pauses, context compression or handoff. Re-read before editing; update only affected notes. Preserve the last useful handoff if a run fails. Record actionable blockers, not logs, private material, secrets or transcripts.

Keep about three sessions of history, up to five for short sessions. Use `~~superseded idea~~ → reason` when helpful. Carry active context and unresolved work forward. Promote lasting decisions into docs. Condense older material only when preserved in docs or verified Git history; otherwise retain a short recap.

Track all three files alongside work or in dedicated planning commits under the normal branch and authorization rules. Local saves alone cannot survive disk loss. Don't publish automatically. Reconcile both branches' useful context during merges rather than taking one side wholesale.

## Pi orientation

Use the Quick Start, Architecture and Testing sections below. Start at `app/factory.py` for gallery wiring; the separate print service has its own [upscaler instructions](services/upscaler/README.md). Use the repo's virtual environment and run `python scripts/generate_agents_md.py` after editing this guidance in `CLAUDE.md`, then repeat with `--check`.

Pi skills use `/skill:name` when installed. Neither onboarding skill is required to resume. Optional `.pi/memory/` notes are local to Pi, not automatically loaded; never keep shared context only there.

@docs/agent-handbook.md
@DESIGN.md
@BRANCHING_STRATEGY.md

## Quick Start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in ADMIN_PASSWORD + API keys
uvicorn main:app --reload --env-file .env
```

Gallery: `http://127.0.0.1:8000/` | Admin: `http://127.0.0.1:8000/admin`

## Architecture

Modular FastAPI app serving Jinja2 templates with on-disk image storage. `main.py` is the uvicorn entrypoint and compatibility shim; the application lives in the layered `app/` package.

```
main.py                  # Entrypoint + compat shim (uvicorn main:app)
app/
  config.py              # Paths, env, runtime AI config (single source of truth)
  sidecars.py            # Schema, path safety, sidecar/metadata I/O
  media.py               # Image URLs, cache headers, WebP derivatives, CDN purge
  ai_metadata.py         # OpenAI prompt/request/populate pipeline
  curation.py            # Collections + series registries, migration, dedup
  watcher.py             # Event-driven pending index and artwork intake
  seo.py                 # Canonical URLs, OG/Twitter context, JSON-LD builders
  markdown.py            # Markdown versions of public pages (md4a)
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
artazzen-design-system/  # Design system spec and tokens
scripts/                 # ahead-behind.sh, generate_agents_md.py, migrate_v2.py, migrate_v3.py,
                         # seed_images.py + seed-env-images.sh (fill a PR environment's volume)
.railway/                # Railway IaC (railway.ts): applied by hand, never read on deploy
docs/agent-handbook.md   # Agent Handbook source (imported by CLAUDE.md via @)
.claude/                 # Claude Code hooks + settings
tests/test_main.py       # Pytest suite
```

### Generated Files

- `AGENTS.md` — generated by `scripts/generate_agents_md.py` from `CLAUDE.md` + its `@`-imports. Never edit directly; run `python scripts/generate_agents_md.py` to regenerate or `--check` to validate.

Layering (no cycles): `config → sidecars → media → ai_metadata → curation → watcher → seo → markdown/security/routes → factory → main`. Cross-module calls go through module attributes (e.g. `config.IMAGES_DIR`) so tests monkeypatch the defining module.

### Key Concepts

- **Image sidecars**: Every image in `Static/images/` has a co-located `.json` file conforming to `ImageSidecar.schema.json`. Required fields: `title`, `description`, `ai_generated`, `ai_details`, `status`, `detected_at`. These are the source of truth for artwork metadata.
- **Collections (v3)**: Album-like groups. A sidecar's `collections` array of slugs is the authoritative membership record; collection metadata (title, description, `parent` for nesting, `cover`, `order`) lives in `IMAGES_DIR/.curation/collections.json`. The v2 `collection` string is deprecated but kept; `scripts/migrate_v3.py` (and app startup) migrate it.
- **Series (v3)**: Ordered groups of related edits (usually stylized variants of one source photo) owned by exactly one collection and rendered inside that collection's page (`#series-{id}` anchors). The registry `IMAGES_DIR/.curation/series.json` is authoritative for membership and order; sidecar `series` arrays are mirrors that validation re-syncs (registry wins). On a collection page, an image that is both a direct member and in one of that collection's series renders only in the series strip.
- **SEO metadata**: Every public page gets consistent metadata via `seo.build_context()`: page title, description (truncated to 160 chars), canonical URL (query-string-free, rooted at `SITE_URL`), Open Graph and Twitter Card tags, and optional JSON-LD (`VisualArtwork` for artwork pages, `BreadcrumbList` for artwork and collection pages). `/robots.txt` disallows `/admin`, advertises the sitemap and states `CONTENT_SIGNAL` as a `Content-Signal:` line; every response outside `/admin` carries the same value as a `Content-Signal` header (both omitted when the value is empty). `/sitemap.xml` is generated at request time using `xml.etree.ElementTree` and includes approved artworks (with an `<image:image>` entry only when the 1600 px WebP is fresh), non-empty collections (or collections with children), and `<lastmod>` timestamps from filesystem mtimes (UTC ISO-8601). Approval changes are reflected immediately without a rebuild. `/llms.txt` (`routes_public.llms_txt`) is generated at request time too, in the [llmstxt.org](https://llmstxt.org/) layout and with `media.page_headers()` like the sitemap: `GALLERY_TITLE` as the H1, a one-line summary, `## Collections`, `## Artworks` (approved only, with the caption as the note) and `## Optional` (`/`, `/collections`, `/join`). A collection is listed when its page shows approved artwork, directly or in a series, or a sub-collection's page does; a sub-collection is titled `Parent / Child`. A section with nothing to list is left out. Entries link to canonical page URLs under `SITE_URL`, and sidecar and registry text goes through `routes_public._markdown_text()` so it cannot become Markdown markup (a bare URL in a caption stays as written, and some readers link it). On data the shared loaders return, the route does not fail on a field of the wrong type, and it leaves out a collection whose own registry row or series is not shaped as its page needs, or whose id is used by more than one row, together with its sub-collections and the entry of its parent, whose page shows it (the parent's other sub-collections stay). It errs toward leaving out: the parent's entry goes even where its page would still render. A collection row that is not an object with a text id, or a series row that is not an object, leaves out every collection. This is as far as it goes: what the loaders themselves fail on fails here too, and pages can still fail on other malformed data (a sidecar whose `collections` is not a list, text that is not valid Unicode), so on such data an entry can lead to a page that fails. Make the readers in `app/curation.py` tolerant, not this route.
- **Image delivery**: `app/media.py` owns every image URL. `/images` serves only fresh derivatives of **approved** works by default (anything else is 404, `no-store`). Only literal `PUBLIC_ORIGINALS=true` enables temporary direct access to approved originals during backfill. Use authenticated `/admin/image/{name}` for all original previews. URLs carry a version segment (`/images/v<token>/.derived/<name>`, token from inode, mtime, ctime and size) and are sent `immutable` for a year; an unversioned URL of an approved image gets one hour, and a stale token answers 308 to the current URL. Derivatives (480/1600/2560 px WebP for grids/detail/zoom, 1200 px JPEG for social cards; never upscaled, first frame for animations) live in `IMAGES_DIR/.derived/`, are built by intake after uploads/imports and during explicit backfill, and public pages use a placeholder while missing SEO images are omitted. Unapprove and delete purge the image's Cloudflare `Cache-Tag`. Build URLs with `media.add_urls()` / `media.list_artworks()` (public) or `media.admin_url()` (admin), never by hand.
- **Page caching**: Public pages and `/sitemap.xml` are the same for every visitor. `media.page_headers()` sends them with `Cache-Control: public, max-age=0, s-maxage=604800` (`s-maxage=300` when purge is not configured) and one shared `Cache-Tag: pages`, so browsers always ask and the Cloudflare edge answers. `media.purge_pages()` drops every page from the edge: at startup, after every committed admin change (`Intake.changed`), after a registry write, after intake builds previews or AI fills an approved work, and on `POST /admin/reconcile`. It never blocks. Everything under `/admin` is `no-store`. Render a new public page with `routes_public._page()`, and call `media.purge_pages()` from new code that changes what public pages show.
- **Markdown for agents**: The gallery, collections, artwork and join pages negotiate `GET` requests in `routes_public._page()`. Both representations vary on `Accept`. Only explicit `text/markdown` opts in (`q=0` refuses it); repeated field lines are combined. Markdown has `no-store`, no purge tag and the same site `Content-Signal` policy as HTML. It is never read from or written to an md4a store. `/admin`, errors, image delivery and discovery files are not converted.
- **Conversion**: `app/markdown.py` uses the negotiator and HTML converter in `md4a._negotiation` from the `md4a-fastapi` release pinned in `requirements.txt`. The public middleware converts on the event loop and may serve stored bodies before the gallery checks approval. Keep page routes sync `def` so conversion runs in a worker thread; recheck the private imports, metadata and header tests on upgrades. Internal Markdown links and the frontmatter image stay on the request deployment, while HTML canonical and social metadata use `SITE_URL`. Text and image attributes are escaped; give links text or an `alt` so the converter keeps them. Add new page controls to `_STRIP_SELECTORS` alongside navigation, Previous/Next, zoom and the footer.
- **Intake**: One background consumer processes affected artwork after committed admin mutations. Startup, changed AI settings and authenticated `POST /admin/reconcile` can discover out-of-band changes and recover unfinished work. No periodic scan or processing on reads. Catalog fields come from JSON, never embedded descriptions. See `Readme.md` → “When artwork is processed” for recovery and retry semantics.
- **AI metadata**: Optional OpenAI integration generates titles/descriptions. Controlled via `/admin/config`.

### Route Map

| Path                           | Method   | Purpose                                                  |
| ------------------------------ | -------- | -------------------------------------------------------- |
| `/`                            | GET      | Public gallery                                           |
| `/robots.txt`                  | GET      | SEO: robots.txt with sitemap directive                   |
| `/sitemap.xml`                 | GET      | SEO: dynamic XML sitemap (approved artworks+collections) |
| `/llms.txt`                    | GET      | Catalog index for AI agents (llmstxt.org layout)         |
| `/artwork/{image_filename}`    | GET      | Single artwork detail                                    |
| `/admin`                       | GET      | Admin dashboard                                          |
| `/admin/review`                | GET      | Review queue                                             |
| `/admin/review/{image_name}`   | GET      | Review specific image                                    |
| `/admin/api/new-files`         | GET      | JSON: pending files                                      |
| `/admin/reconcile`             | POST     | Queue a discovery pass after out-of-band volume changes  |
| `/admin/image/{image_name}`    | GET      | Image of any status for the admin (`?w=480\|1600\|2560`) |
| `/images/[v<token>/]{name}`    | GET      | Approved `.derived/` WebP and JPEG previews              |
| `/admin/upload`                | POST     | Upload artwork                                           |
| `/admin/import-path`           | POST     | Import from filesystem                                   |
| `/admin/metadata/{image_name}` | POST     | Save image metadata                                      |
| `/collections`                 | GET      | Collections index                                        |
| `/collections/{slug}`          | GET      | Collection page (series strips + grid)                   |
| `/join`                        | GET      | Join the Collective: membership pay link + support links |
| `/admin/api/collections`       | GET/POST | Collections registry CRUD                                |
| `/admin/api/series`            | GET/POST | Series registry CRUD                                     |
| `/admin/config`                | GET/POST | AI config CRUD                                           |
| `/admin/config/reset`          | POST     | Reset AI config                                          |
| `/admin/ai/regenerate`         | POST     | AI regeneration (supports `fields`, `force`, `preview`)  |

## Tech Stack

- **Runtime**: Python 3.11+, FastAPI, Uvicorn
- **Templating**: Jinja2
- **Image processing**: Pillow
- **Validation**: jsonschema, Pydantic
- **HTTP client**: httpx (for AI API calls)
- **Monitoring**: Sentry SDK
- **Testing**: pytest, pytest-asyncio, Playwright
- **Deployment**: Procfile-based (Heroku/Railway style)

## Development Rules

- Application code lives in the `app/` package (see Architecture); `main.py` stays a thin entrypoint/shim. Put new code in the module that owns its layer.
- Sidecar JSON must validate against `ImageSidecar.schema.json`. Run `python manage_sidecars.py validate` after schema changes (also validates the curation registries).
- `Static/` is capital-S everywhere; FastAPI mounts it at `/static`.
- Templates use the Techno-Botanical design system from `DESIGN.md`.
- Python: PEP 8, type hints, `logging.getLogger(__name__)`.

## Testing

```bash
pytest                    # Run test suite
python manage_sidecars.py validate  # Validate all sidecars
```

Manual verification endpoints:

```bash
curl http://127.0.0.1:8000/admin/api/new-files
curl -F "files=@image.jpg" http://127.0.0.1:8000/admin/upload
curl http://127.0.0.1:8000/admin/config
```

## Git Workflow

`dev` is the primary working branch. `main` is the deploy target.

```bash
# Sync local dev with remote
git checkout dev && git fetch origin && git pull origin dev

# Check ahead/behind status across all branches
bash scripts/ahead-behind.sh          # top 10 branches vs repo default
bash scripts/ahead-behind.sh --base dev  # compare against dev

# Start a new feature branch from dev
git checkout dev && git pull origin dev
git checkout -b feature/my-thing dev
```

Always branch from `dev`, never from `main`. PRs target `dev`.

On completion of any `feat/`, `fix/`, `docs/`, or `chore/` branch: commit, push, and open a PR targeting `dev`. Open as **draft** if work is still in progress or needs discussion; open as **ready for review** if all checks should pass and it's mergeable.

### Branch Protection

Direct pushes to `dev` and `main` are **blocked** by GitHub rulesets. All changes go through pull requests. See `BRANCHING_STRATEGY.md` for full ruleset details.

### PR Lifecycle

1. **Create a PR** from your feature branch targeting `dev`.
2. **Wait for automated checks** — CodeQL, Copilot review, and code quality must pass.
3. **Request review** if needed; respond to every comment.
4. **Read all review comments** — do not merge with unread feedback.
5. **Fix requested changes**, push new commits, and reply to each thread.
6. **Resolve all comment threads** (required on `main` by ruleset).
7. **Merge** via rebase or merge commit (squash is not allowed by ruleset).

### Releasing to Production

Releases use semantic versioning (`X.Y.Z`) with GitHub tagged releases.

1. **Bump version** — update `VERSION` and `pyproject.toml` with the new semver. Must be exactly one increment (major, minor, or patch) from `main`'s current version.
2. **Update CHANGELOG** — roll the `[Unreleased]` section into `## [X.Y.Z] - YYYY-MM-DD`.
3. **PR to `main`** — the `release-gate` CI check validates: valid semver in `VERSION`, incremental bump from `main`, fresh tag, CHANGELOG entry exists, `pyproject.toml` matches.
4. **Merge** — on merge to `main`, the `release` workflow auto-creates a git tag (`vX.Y.Z`) and GitHub release with changelog notes.

> **Manual step**: Add "Release gate / Validate version bump" to the `main` branch ruleset's required checks in GitHub settings to enforce gating.

## Deployment

**Production**: https://artazzen.com — deployed on Railway, auto-deploys from `main`.

### Infrastructure

- **Hosting**: Railway (dedicated project), Procfile: `uvicorn main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips="*" --no-access-log`
- **DNS**: Cloudflare nameservers. Apex domain (`artazzen.com`) is canonical.
- **www redirect**: `www.artazzen.com` → `artazzen.com` via Cloudflare 301 permanent redirect rule. `www` uses a proxied DNS record that resolves through Cloudflare edge IPs.
- **CDN/Proxy**: Cloudflare proxy enabled on apex — provides SSL termination, DDoS protection, and caching.

### Railway Volume

A persistent volume is attached to the FastAPI service, mounted at `/data/images`. In production, set `IMAGES_DIR=/data/images` so artwork persists across deploys. Locally, `IMAGES_DIR` defaults to `Static/images/`.

Images are always served from `/images` (`media.PublicImageFiles`), with or without a volume. `/static` never serves the `images/` subtree, so `/static/images/...` is 404 everywhere. Derivatives are written to `IMAGES_DIR/.derived/` and so persist on the volume.

### PR environment images

A PR environment's volume starts empty; the repository holds no artwork. PR environments are copies of `pr-preview-base-env`, and `.railway/railway.ts` gives that base (only) the start command `python scripts/seed_images.py start` (with a Procfile fallback for branches without the script). In a PR environment that command downloads the seed archive behind the read-only link in `SEED_ARCHIVE_URL` and unpacks it into `IMAGES_DIR` (never overwriting a file already on the volume, never in production) and then runs the `Procfile` web command. In the base itself the seeder copies nothing, since only `<name>-pr-<n>` environments are seeded; `staging-dev` and production start from the `Procfile` directly. Railway reads `.railway/` only when `railway config apply` is run (see `.railway/README.md`). `scripts/seed-env-images.sh` fills a volume by hand over `railway ssh`. On a trusted machine, use `./scripts/manage-seed.sh download` before editing, `publish` to review, then `publish --yes` for a conditional replacement. Use `renew` for a new link. Reserve `seed_images.py push` for initial creation only: it overwrites without checking the revision. Never put bucket keys on the preview base. Follow `.railway/README.md` for setup and verification.

### Cloudflare cache purge

Set `CLOUDFLARE_API_TOKEN` (a token with only Zone → Cache Purge) and `CLOUDFLARE_ZONE_ID` on the Railway service. With both set, unapproving or deleting an image purges its edge copies by cache tag, and versioned image URLs may stay on the edge for a year. With either unset, purge is skipped and shared caches are capped at one day (`s-maxage=86400`). A failed purge logs a warning and never fails the admin action. Image and page purges share one queue (`media._queue_purge`): tags are sent together in one request about a second after the first change, then at most one request every 15 seconds, because the Free plan allows 5 tag purges a minute for the whole account. A second purge about 15 seconds later catches late arrivals, but not responses reaching the edge after that repeat. `media.CacheTagMiddleware` checks the last local invalidation of each response’s tag (`pages` for HTML, the sitemap and `/llms.txt`, `img-*` per artwork). If the tag changed since the request began, the response is `no-store`. If headers already went out, the app queues that tag again when the body finishes. Shutdown, and the exit of a command such as `manage_sidecars.py`, send whatever is still queued.

With purge configured, wrap withdrawals in `media.withdrawing(names)` under the sidecar lock. It atomically records image tags in `IMAGES_DIR/.curation/pending-purges.json` before publication changes and queues them afterward. Startup replays outstanding tags. Only a successful Cloudflare acknowledgement of the matching repeat or shutdown batch clears a record; an older response cannot clear a newer withdrawal, and a record stays while a cacheable response for that image from before the withdrawal is still sending (its late purge then replaces it). If newer work for the same tag is queued when the acknowledgement arrives, the record stays, and work that has no record of its own takes it over. Every image batch must return `success: true`, with or without a record, or it is retried. The lock is never held across an HTTP request. See `Readme.md` for recovery.

Public pages are purged the same way, all at once, by the tag `pages` (see Page caching). Cloudflare does not cache HTML by default: the zone's Cache Rule "Cache public pages" makes `/`, `/collections`, `/join`, `/sitemap.xml`, `/collections/*` and `/artwork/*` eligible. Add a new public page to that rule, and never `/admin`. Its Edge TTL and Browser TTL follow the app's headers, and a response without `Cache-Control` is not cached. With purge unset, pages stay on the edge for at most 5 minutes. `/llms.txt` is sent with the same headers and tag, but Cloudflare caches no `.txt` address except `/robots.txt` by default, so every request for it reaches Railway until it is added to the rule.

Cloudflare ignores `Vary: Accept` by default, so a warm HTML hit can prevent Markdown requests from reaching the app. A direct Railway preview cannot verify this. Before production rollout, separately approve and verify a "Bypass cache for Markdown" Cache Rule **after** "Cache public pages" (the last matching rule wins): expression `any(lower(http.request.headers["accept"][*])[*] contains "text/markdown")`, Cache eligibility **Bypass cache**. This conservative match also bypasses for `q=0`; the app still returns HTML. Test on an approved proxied deployment after either rule changes:

```bash
url="${PROXIED_ORIGIN:?set an approved proxied origin}/collections"
show() { curl -sS -o /dev/null -D - -H "Accept: $1" "$url" | grep -iE '^(HTTP/|content-type:|cache-control:|content-signal:|vary:|cf-cache-status:)'; }
show text/html; show text/html          # second: text/html, cf-cache-status: HIT
show text/markdown; show text/markdown  # both: text/markdown, no-store, the CONTENT_SIGNAL value, never HIT
show 'text/html, text/markdown;q=0'     # HTML, even after Markdown requests
show text/html                          # still text/html, HIT
```

Cloudflare ignores `Vary: Accept` by default, so a page already cached as HTML is also what an agent asking for Markdown gets. A second Cache Rule, "Bypass cache for Markdown", must come **after** "Cache public pages" (the last matching rule wins): expression `any(lower(http.request.headers["accept"][*])[*] contains "text/markdown")`, Cache eligibility **Bypass cache**. Without it nothing breaks for browsers, but agents get HTML whenever the page is cached. Test it after adding the rule, and after any change to either rule, with a page that is already cached as HTML:

```bash
url=https://artazzen.com/collections
show() { curl -s -o /dev/null -D - -H "Accept: $1" "$url" | grep -iE '^(content-type|cache-control|content-signal|cf-cache-status):'; }
show text/html; show text/html          # second: text/html, cf-cache-status: HIT
show text/markdown; show text/markdown  # both: text/markdown, no-store, the CONTENT_SIGNAL value, never HIT
show text/html                          # still text/html, HIT
```

`CONTENT_SIGNAL` is sent as a header, so a copy already at the edge keeps the old value (or none) until it expires, up to a year for images. `/robots.txt` and `/static` have no cache tag. After deploying a change of the value, use Caching → Configuration → Purge Everything in Cloudflare.

The plan for caching, scanner blocking and leaving the volume, with its current progress, is [docs/edge-architecture-roadmap.md](docs/edge-architecture-roadmap.md). Its scanner rules answer 403 to a new public `.json` or `.js` address outside `/static/` until an exception is added.

### Admin Authentication

Admin routes (`/admin/*`) are protected by HTTP Basic Auth.

- `ADMIN_USERNAME` — defaults to `admin`
- `ADMIN_PASSWORD` — **required**; admin access is disabled when unset

### Environment Variables

See `.env.example` for the full list. Key vars:

| Variable                           | Default                                                | Description                                                                                                         |
| ---------------------------------- | ------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------- |
| `SITE_URL`                         | `https://artazzen.com`                                 | Canonical site URL for SEO (sitemap, robots.txt, canonical tags)                                                    |
| `CONTENT_SIGNAL`                   | `search=yes, ai-input=yes, ai-train=no, use=reference` | Content Signals line in `/robots.txt` and `Content-Signal` header outside `/admin`; empty sends neither             |
| `UPSCALER_URL`                     | (unset)                                                | Public URL of the separate upscaler service (`services/upscaler`); the admin shows an "Upscaler" link only when set |
| `IMAGES_DIR`                       | `Static/images`                                        | Image storage path. Set to `/data/images` on Railway                                                                |
| `IMPORT_ROOT`                      | `imports`                                              | Only server directory allowed as a source for admin filesystem imports                                              |
| `ADMIN_USERNAME`                   | `admin`                                                | Basic auth username for admin                                                                                       |
| `ADMIN_PASSWORD`                   | _(none)_                                               | Basic auth password (**required** for admin)                                                                        |
| `MY_OPENAI_API_KEY`                | _(none)_                                               | OpenAI API key for AI metadata                                                                                      |
| `OPENAI_IMAGE_METADATA_MODEL`      | `gpt-6-luna`                                           | Model for AI descriptions                                                                                           |
| `OPENAI_IMAGE_METADATA_MAX_TOKENS` | `4000`                                                 | Startup output token limit per AI request, kept inside 4,000 to 14,000; a limit saved in `ai_config.json` wins      |
| `OPENAI_TIMEOUT_SECONDS`           | `30`                                                   | Base OpenAI timeout; scaled by effort and token limit, to 300 s (or this, if higher)                                |
| `AI_MAX_RETRIES`                   | `5`                                                    | Targeted retries after a failed automatic AI attempt                                                                |
| `AI_RETRY_DELAY_SECONDS`           | `60`                                                   | Minimum wait between those automatic retries                                                                        |
| `MAX_UPLOAD_SIZE_MB`               | `50`                                                   | Max upload file size                                                                                                |
| `CLOUDFLARE_API_TOKEN`             | _(none)_                                               | Cache Purge token; with the zone id, enables purge of images and public pages                                       |
| `CLOUDFLARE_ZONE_ID`               | _(none)_                                               | Cloudflare zone of the site                                                                                         |
| `FIRE_OPAL_PAYLINK_URL`            | _(none)_                                               | Hosted pay link for the Fire Opal membership on `/join` (https only)                                                |
| `SUPPORT_LINKS`                    | _(none)_                                               | `Label\|URL; Label\|URL` sponsorship links on `/join` (https only)                                                  |
| `JOIN_FEATURE_IMAGE`               | _(first artwork)_                                      | File name of the approved image shown beside the offer on `/join`                                                   |
| `PORT`                             | _(uvicorn default)_                                    | Server port (set by Railway)                                                                                        |

## Core Principles

Follow the four Karpathy principles for LLM-assisted coding:

1. **Think Before Coding** — State assumptions before implementing. If a request admits multiple interpretations, list them rather than silently picking one. When something is genuinely unclear, stop and ask.
2. **Simplicity First** — Write the minimum code that solves the stated problem. No speculative features, premature abstractions, or configuration knobs for one call site.
3. **Surgical Changes** — Touch only what the task requires. Do not opportunistically refactor adjacent code. Every changed line should be traceable to the user's request.
4. **Goal-Driven Execution** — Convert vague requests into checkable success criteria before coding. For multi-step tasks, state the plan with verification per step.

## Workflow Instructions

1. **Branch** from `dev` using the appropriate prefix (`feat/`, `fix/`, `docs/`, `chore/`).
2. **Develop** incrementally — commit often with clear messages.
3. **Validate** — run the CI checks locally before pushing:
   ```bash
   pytest tests/test_main.py -q                          # Tests
   python manage_sidecars.py validate                     # Sidecar JSON
   ruff check .                                           # Lint
   black --check --target-version py311 .                 # Format (Python)
   npx --yes prettier --check "**/*.{md,yml,yaml,json}"   # Format (docs/config)
   ```
4. **Push** and open a PR targeting `dev`. Mark as draft if still in progress.
5. **Review** — wait for CodeQL and Copilot checks; respond to every comment thread.
6. **Merge** via rebase or merge commit (squash is not allowed by ruleset).

See [Git Workflow](#git-workflow) and [BRANCHING_STRATEGY.md](BRANCHING_STRATEGY.md) for full details.

## PR Review — Reading Comments

When receiving code review or preparing to merge, use the GitHub API to read **all** feedback. `gh pr view --comments` misses review bodies and suppressed Copilot reviews.

```bash
# Full review bodies (includes suppressed Copilot reviews)
gh api repos/{owner}/{repo}/pulls/{number}/reviews \
  --jq '.[] | {user: .user.login, state: .state, body: .body}'

# Inline review comments (file-level feedback)
gh api repos/{owner}/{repo}/pulls/{number}/comments \
  --jq '.[] | {user: .user.login, path: .path, body: .body}'

# General PR comments (top-level discussion)
gh api repos/{owner}/{repo}/issues/{number}/comments \
  --jq '.[] | {user: .user.login, body: .body}'
```

A deterministic PreToolUse hook (`.claude/hooks/pretooluse-pr-review-nudge.sh`) guards this: `gh pr merge` requires confirmation that all comments are addressed, `gh pr view --comments` is denied in favor of the API calls above, and reads/replies get skill nudges. It fires only on matching `gh` commands.

> **Hook registration:** Only `pretooluse-pr-review-nudge.sh` is registered in `.claude/settings.json`. `pre-commit.sh` (CLAUDE.md validator) exists but is **not wired up** — register it as a `PreCommit` hook to activate.

## Common Commands

```bash
# Development
uvicorn main:app --reload --env-file .env     # Start dev server with local env
pytest                                       # Run test suite
python manage_sidecars.py validate           # Validate sidecar JSON

# API probes
curl http://127.0.0.1:8000/admin/api/new-files
curl -F "files=@image.jpg" http://127.0.0.1:8000/admin/upload
curl http://127.0.0.1:8000/admin/config

# Branch management
bash scripts/ahead-behind.sh                 # Branch divergence vs default
bash scripts/ahead-behind.sh --base dev      # Branch divergence vs dev

# Generated files
python scripts/generate_agents_md.py         # Regenerate AGENTS.md from CLAUDE.md
python scripts/generate_agents_md.py --check # Validate AGENTS.md is current
```

## Quality Checklist

Before submitting a PR, verify:

- [ ] Sidecar JSON validates: `python manage_sidecars.py validate`
- [ ] Tests pass: `pytest`
- [ ] Gallery renders correctly at `/`
- [ ] Admin dashboard loads at `/admin`
- [ ] Upload flow works end-to-end
- [ ] No hardcoded secrets or API keys in diff
- [ ] `Static/` capitalization preserved

## Skill routing

When the user's request matches an available skill, invoke it via the Skill tool. When in doubt, invoke the skill.

Key routing rules:

- Product ideas/brainstorming → invoke /office-hours
- Strategy/scope → invoke /plan-ceo-review
- Architecture → invoke /plan-eng-review
- Design system/plan review → invoke /design-consultation or /plan-design-review
- Full review pipeline → invoke /autoplan
- Bugs/errors → invoke /investigate
- QA/testing site behavior → invoke /qa or /qa-only
- Code review/diff check → invoke /review
- Visual polish → invoke /design-review
- Ship/deploy/PR → invoke /ship or /land-and-deploy
- Save progress → invoke /context-save
- Resume context → invoke /context-restore
- Author a backlog-ready spec/issue → invoke /spec
