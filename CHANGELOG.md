# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased]

### Added

- `/llms.txt` lists the public catalog for AI agents in the [llms.txt](https://llmstxt.org/) layout: the gallery title, a one-line summary, the collections, every approved artwork with its caption, and an "Optional" section with the gallery, collections and join pages. It is built on each request, so a newly approved work or a new collection appears without a deploy. Pending and hidden works are never listed, and a collection is listed only when its page, or the page of one of its sub-collections, shows approved artwork. Entries link to the canonical page addresses. It is sent with the same cache headers, `pages` cache tag and `Content-Signal` header as the sitemap, so the purge after a catalog change reaches it. Cloudflare caches no `.txt` address except `/robots.txt` by default: until `/llms.txt` is added to the "Cache public pages" Cache Rule, every request for it goes to Railway. ([#263](https://github.com/adamtasteslikegood/ArtazzenDotCom/issues/263))
- AI agents that send `Accept: text/markdown` now get the gallery, artwork, collection and join pages as Markdown at the same URLs, converted by [md4a](https://pypi.org/project/md4a-fastapi/). Links and image URLs are absolute, page controls are left out, and the `Content-Signal` header is kept. These responses are `no-store`. Before this reaches production, add the Cloudflare Cache Rule "Bypass cache for Markdown" (see "Cloudflare cache purge" in `CLAUDE.md`); until it is on, agents get HTML for any page the edge has cached.

### Fixed

- Artwork links in the gallery, collections, series, Previous/Next navigation and canonical metadata now percent-encode file names. Characters such as `#`, `?` or `%` could previously lead to a missing page.

### Security

- Removed `orjson` from `requirements.txt`. No dependency requires it, and FastAPI imports it only optionally: the gallery never uses `ORJSONResponse` or needs orjson to serialize a response, and GitHub reports four unpatched advisories against 3.13.0, one of them critical (GHSA-x24x-6cph-g679, GHSA-8w9h-qcf8-jg86, GHSA-gxwc-9pfr-x84p, GHSA-xx49-6mph-j9xm). JSON responses keep using the standard library encoder.

## [0.8.0] - 2026-12-16

### Added

- `/robots.txt` now states what AI systems may do with the site, as a `Content-Signal:` line under `User-agent: *` ([Content Signals Policy](https://blog.cloudflare.com/content-signals-policy)). Every response outside `/admin`, including pages and `/images`, carries the same value as a `Content-Signal` header, so Cloudflare's Markdown for Agents cannot stamp its own `ai-train=yes`. Set it with `CONTENT_SIGNAL` (default `search=yes, ai-input=yes, ai-train=no, use=reference`, which adds `ai-input=yes` to what Cloudflare's managed `robots.txt` already says); an empty value leaves both out. Copies already at the edge keep their old headers, for up to a year for images, so purge everything in Cloudflare after this is deployed and after any later change of the value. ([TAS-3478](https://linear.app/tasteslikegood/issue/TAS-3478/add-a-content-signal-line-to-robotstxt-and-as-a-response-header), [#328](https://github.com/adamtasteslikegood/ArtazzenDotCom/pull/328))

### Fixed

- After a forced restart, the gallery retries outstanding Cloudflare purges for withdrawn images instead of leaving cached previews available until they expire.

## [0.7.0] - 2026-12-15

### Added

- Manage shared preview artwork from a trusted machine with `scripts/manage-seed.sh`. Publishing defaults to a dry run and rejects stale downloads.
- Cloudflare can now cache public pages and the sitemap. The app sends them with `s-maxage` of 7 days (5 minutes when Cloudflare purge is not configured) and one shared cache tag, and purges that tag at startup and after every change to the catalog. Browsers still ask for a fresh page on every visit. Pages are cached only after a Cache Rule on the zone makes the public paths eligible; see "Cloudflare cache purge" in `CLAUDE.md`. Until then this affects only artwork pages whose address ends in an image extension, which Cloudflare already cached by default and never purged.

### Changed

- Every response under `/admin` is sent with `Cache-Control: no-store`.
- Cloudflare purges are batched. The purge of an unapproved or deleted image is sent in one request with the page purge, about a second after the change, or up to 15 seconds after it when another purge was just sent. It used to be sent on its own right after the change. A second purge about 15 seconds later catches late responses, but not ones reaching the edge after that repeat. The gallery now marks pages and sitemaps rendered across a catalog change as `no-store`. It does the same for images withdrawn during a request. If headers already went out, it queues another purge for the affected tag after the response finishes. Shutdown sends purges that are still waiting.
- Public artwork URLs now default to derivatives only, including zoom, social previews and sitemap images. If the 1600 px WebP is missing or stale, the sitemap keeps the artwork page but omits the image instead of linking to the original. Before production rollout, verify backfill and purge previously cached originals as described in `Readme.md`.
- Railway settings moved from `railway.json` (Config as Code, deprecated) to
  Infrastructure as Code in `.railway/railway.ts`. The seeding start command
  for pull-request previews now belongs to `pr-preview-base-env`, the base
  environment that previews copy, and falls back to the `Procfile` line on
  branches without `scripts/seed_images.py`. `staging-dev` and production
  still start from the `Procfile`.
  Railway does not read `.railway/` on deploy: the file takes effect only when
  `railway config apply` is run (`.railway/README.md`).

### Fixed

- The approved gallery in `/admin/api/new-files` keeps a public preview URL for mobile clients and authenticated thumbnail and display URLs for curators. Collection covers offer only fresh images in their responsive image lists.
- The preview seed validator rejects conflicting series memberships for images that share a JSON sidecar.
- Request bursts no longer make Railway drop log lines. Railway keeps at most 500 log lines a second from a replica, and the app wrote one access line for every request, so a scanner requesting about a thousand paths within a few seconds pushed the app past the limit (10 times in production in the week to 2026-12-16). The deployed app now starts with `--no-access-log`, and the three lines written on every gallery read (`Request received for root path`, `Scanning for artwork in`, `Found N artwork files`) are logged at DEBUG. Requests are still listed, with status, duration and user agent, in the service's HTTP logs on Railway. `uvicorn main:app` run by hand still prints access lines.
- `scripts/seed_images.py start`, the start command of pull-request previews, logs records below WARNING to stdout and warnings and errors to stderr, as the app has done since 0.6.1. Railway marks every stderr line as an error, so the seeder's routine lines (`Seeded /data/images: …`, `Starting: uvicorn …`) no longer show up as errors in a preview's deploy log. `pull` follows the same rule. `push` and `link` still send every record to stderr, because their stdout is the link alone.
- `scripts/seed_images.py start` runs the web command even when the reader of its stdout or stderr has closed. The records are lost, but a flush that failed used to stop the script before the app started.

### Security

- The gallery no longer serves FastAPI's generated API schema and docs pages. `/openapi.json`, `/docs` and `/redoc` now answer 404. The schema was public and listed every route, including those under `/admin`; the admin routes themselves were always behind the password.
- The upscaler service no longer serves its API schema either. Its `/openapi.json` was public and listed its import and job routes, which were always behind the password; its docs pages were already off.

## [0.6.1] - 2026-12-13

### Changed

- The sitemap lists each approved artwork's 1600 px WebP when it is current. If the WebP is missing or stale, the sitemap lists the original. Artwork `<lastmod>` now accounts for changes to the listed image as well as the source and sidecar.

### Fixed

- Log records below WARNING go to stdout and warnings and errors to stderr, for the app and for uvicorn's server messages. Railway marks every stderr line as an error, so routine INFO lines no longer show up as errors there.

## [0.6.0] - 2026-12-11

### Changed

- Gallery intake queues committed admin changes by filename on one worker instead of scanning every five seconds. After direct volume changes, finish copying files, click **Discover files** in admin review, then refresh. Startup also reconciles the volume. Ordinary reads never start automatic AI or build derivatives.
- Catalog fields come from JSON sidecars, not embedded EXIF, IPTC or XMP. WebP rendering still respects orientation and transparency without modifying originals.
- The upscaler releases decoded image buffers before writing the master. Running image phases in short-lived child processes is opt-in (`UPSCALER_ISOLATE_IMAGE_JOBS=1`); the default remains in-process.

### Rollout

- WebPs without build records regenerate once in the background. Approved images may temporarily serve originals, increasing transfer and processing costs. No new gallery settings are required.
- Removing the timer does not guarantee lower idle RAM or service sleep. Background work and retries can be delayed while a service sleeps.
- Regression tests cover targeted intake, discovery, sidecar reads and derivative recovery. Staging smoke checks after the intake change returned 200 for the gallery, a WebP thumbnail and `robots.txt`; they did not establish that all derivatives had rebuilt.

## [0.5.0] - 2026-12-06

### Added

- `/sitemap.xml` lists each approved artwork's image: its `<url>` entry now
  carries an `<image:image><image:loc>` with the public versioned image URL
  (Google image sitemap namespace). Pending and hidden images stay out.
- "Join the Collective" page at `/join`, linked from the header and footer of
  every public page and listed in the sitemap. It offers the early-access Fire
  Opal lifetime membership through a hosted pay link (`FIRE_OPAL_PAYLINK_URL`)
  and, optionally, sponsorship links on other platforms (`SUPPORT_LINKS`).
  The page presents Fire Opal as the founding membership of an artist
  collective and lists what founding members are first in line for (their own
  gallery, hand-minted NFTs on the XRP Ledger, per-use licensing), and says
  that none of it is open yet.
  Without a pay link the page says membership opens soon. Only `https://`
  URLs are accepted. An approved artwork is shown beside the offer:
  `JOIN_FEATURE_IMAGE` names it, and the gallery's first artwork is used when
  that is unset or is not an approved image.
- Upscaler service in `services/upscaler/`, deployed as its own Railway
  service. It imports copies into the `wrapped-stand` bucket from the gallery,
  a browser upload or a server path, and lists them in a Library. Importing
  never processes anything. From the Library a copy can be prepared as a
  print master, a seamless pattern or a seamless tile cut from a pattern; the
  job page shows the sizes, a time and cost estimate, and sends nothing to
  Replicate until "Start upscale". Jobs run Real-ESRGAN on Replicate in tiles
  and produce a PNG master tagged at 300 DPI. The gallery admin links to the
  service when `UPSCALER_URL` is set, and the gallery itself does no
  upscaling. Configuration is in `services/upscaler/README.md`.
- Enlarged view on the artwork page: clicking the image opens it full-window
  instead of opening the original in a new tab. "Full size" (or a click on the
  image) then loads the original and shows it at its real size; the original
  is not downloaded before that. Without JavaScript, and on Ctrl/Cmd/Shift
  click, the link still opens the original.
- 2560 px WebP derivative for images wider than 1600 px, used by the enlarged
  view. The artwork page image now has a `srcset`, so the browser picks the
  size that fits the screen.
- `gpt-6.2-astra`, `gpt-6.2-sol` and `gpt-6.1-terra` in the admin model list.
  Efforts the OpenAI model pages do not list for them (`none` and `minimal` on
  the two 6.2 models; `minimal` on `gpt-6.1-terra`) are disabled in the form
  and fall back to `low` on the server.
- `xhigh` and `max` reasoning efforts in the admin AI settings, for every
  listed model.
- Model catalog in `ai_config/models.json` (schema and README beside it): the
  admin model list, each model's description, list prices with an "as of"
  date, and the efforts each model accepts now come from this one file. The
  app checks it against the schema at startup and ignores a catalog that
  fails. The selector shows each model's name with its ID.
- Under the model selector: the model's description and its input and output
  price per 1M tokens. Under "Max output tokens": the most one attempt can
  cost at the current limit, and what one image can cost including its
  automatic retries.
- Pull-request environments can fill their empty image volume on their own.
  `railway.json` starts them (and only them) through
  `scripts/seed_images.py start`, which downloads one seed archive from the
  read-only link in `SEED_ARCHIVE_URL`, unpacks it into `IMAGES_DIR` and then
  runs the `Procfile` command. Files already on the volume are kept,
  production is refused, and with no link set the app starts as before.
  Environments never hold storage-bucket keys: `seed_images.py push` packs
  and uploads a local folder from a trusted machine and prints the link, and
  `link` renews it (a link lasts at most 90 days).
- `scripts/seed-env-images.sh` has `-h/--help`, options for the project,
  service and target directory (`--project`, `--service`, `--remote-dir`; an
  option wins over its environment variable), and `--from-archive` to make a
  running environment download and unpack its seed archive again. It refuses
  an empty environment, project or service name.
- Feature brief for AI prompt guidance on the admin settings page
  (`docs/superpowers/specs/2026-11-22-ai-prompt-guidance-brief.md`). Nothing
  in it is built yet.

### Changed

- The text under each thumbnail in the gallery and on collection pages is now
  the artwork's caption, shown whole (six lines at most), instead of the first
  two lines of its description. An artwork with no caption shows its title
  alone. The description stays on the artwork page.
- "Max output tokens" now ranges from 4,000 to 14,000 (was 16 to 4,000) and
  defaults to 4,000. Stored or posted values outside the range are moved to
  the nearest bound, so every existing setup is raised to at least 4,000.
- Images 1600 px wide or narrower now get a detail-page WebP at their own
  width; the artwork page used to load the original for them.
- The watcher builds the new sizes for existing images (five images per
  scan). An image whose sizes are rebuilt gets new thumbnail and detail URLs
  once.
- Public pages, after a design review:
  - The artwork page gives the image more of the width (7 of 12 columns, was
    half) and lines the details up with the top of the image.
  - Artwork is shown in its true colours. It used to be slightly desaturated
    until hovered.
  - The gallery is three columns on wide screens with the middle column set
    lower, and two columns from 601 to 1099 px. The offset used to alternate
    from row to row.
  - Descriptions on collection cards are cut to two lines.
  - Page headings keep a clear gap between words; the tight letter spacing
    had closed it, most visibly on phones.
  - On the artwork page every value sits the same distance under its label.
  - Public pages end 64px above the footer rule instead of 16 to 32px.
  - The header tagline and the artwork page's labels use the same letter
    spacing as the other small uppercase labels.
  - Collection cards are two to a row, level with each other, with a wider
    crop. Their covers load a larger image on wide screens, so they
    stay sharp at the new size.
- Dependencies: Pillow 13.0.0 in the gallery and in the upscaler service
  (was 12.3.0), FastAPI 0.165.0 (was 0.142.2), Starlette 1.10.0 (was 1.7.0),
  Pydantic 2.14.4, httpx 0.29.0, and routine updates to the other pinned
  packages.
- CI runs the upscaler service's tests and includes the service in the
  Bandit scan.

### Fixed

- Collection and series links on the artwork page were the browser's default
  blue, which was unreadable on the dark background. They now use the text
  colour and stay underlined.
- `minimal` effort is no longer offered for `gpt-6-luna` or `gpt-6-astra`.
  The API rejects it for both (HTTP 400), so a saved `minimal` setting made
  every request fail. It now falls back to `low`.
- Saving a token limit that is not a finite number (for example `1e999`) from
  an API client returned a 500. The saved limit is now kept.
- After a save, the admin AI settings form shows the token limit and effort
  the server stored. Saving with the token field empty keeps the saved limit,
  and the field used to stay blank.
- Admin AI regeneration no longer runs the OpenAI request on the event loop,
  so the rest of the site keeps serving while it waits. Its write merges into
  the current sidecar, so edits saved meanwhile are kept, and it is refused
  while the watcher or another regeneration is sending the same image (#249).
- Opening an image's review page no longer sends an AI request when a field
  is empty. The watcher fills empty fields within its retry limit, and the
  page's AI buttons regenerate a field on request (#250).
- The OpenAI timeout now grows with the reasoning effort and token limit,
  from `OPENAI_TIMEOUT_SECONDS` up to 300 s (a higher base is kept). A timeout is recorded as
  `error_timeout`, and after a timeout or an incomplete reply the watcher does
  not retry an image until the model, effort or token limit changes; a change
  grants a fresh retry budget (#251).
  Sidecars record those settings in `ai_details.request_settings`.
- The watcher drops an AI result when the image file was replaced or deleted
  while the request ran, as admin regeneration already did. It used to write
  the old image's title, caption and tags onto the replacement's sidecar.
- A review page AI button no longer clears its field when the AI returns
  nothing for it: the request reports an error and the field keeps its value.
- Deleting an image while the watcher is writing its AI metadata no longer
  leaves an orphaned sidecar behind: the image and its sidecar move to the
  trash together, after the write.

## [0.4.0] - 2026-10-11

### Added

- WebP derivatives for every image: 480 px for gallery, collection and series
  grids and 1600 px for the artwork page, stored in `IMAGES_DIR/.derived/`.
  Built on upload and import, backfilled by the watcher for existing images
  (five per scan), never upscaled, EXIF orientation applied, none for animated
  GIFs. Pages use the original until a derivative exists.
- Versioned URLs for images and the stylesheet (`/images/v<token>/<name>`,
  `/static/v<token>/css/styles.css`) served with
  `Cache-Control: public, max-age=31536000, immutable`. Unversioned URLs get
  one hour, and a stale or invented token redirects (308) to the current URL.
- `GET /admin/image/{image_name}` (Basic auth, `no-store`, optional
  `?w=480|1600`) for previews of images of any status.
- Cloudflare purge by `Cache-Tag` when an image is unapproved or deleted,
  enabled by `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ZONE_ID`. Without them
  shared caches are capped at one day (`s-maxage=86400`).
- Breadcrumb on the artwork page, replacing the "Back to Gallery" link:
  Gallery / Collections / parent collections / collection / title. Reached
  from a collection page (links there carry `?from=<slug>`) it shows that
  collection, and Previous / Next step through that collection's page.
  Otherwise it shows the deepest collection the artwork is in, or Gallery /
  title for an artwork in none, and Previous / Next step through the gallery.
  The `BreadcrumbList` JSON-LD follows the same chain, and the canonical URL
  stays query-free. The collection page's breadcrumb now starts at Gallery too.
- "Use artist's name in prompt" checkbox in the admin AI settings
  (`artist_in_prompt`, off by default). While off, the artist's name is left
  out of the AI metadata prompt, so generated descriptions and captions no
  longer name the artist. Existing installs pick up the off default on upgrade;
  tick the box to send the name again.
- `scripts/seed-env-images.sh` copies a local image folder (default
  `test_data/images`, git-ignored) into a Railway environment's `/data/images`
  over `railway ssh`. It refuses production and deletes nothing.
- Backend refactor roadmap (`docs/backend-refactor-roadmap.md`).

### Changed

- **Breaking:** images are served only from `/images`, and only when their
  status is `approved`. Sidecar JSON, `.curation/`, `.trash/`, and pending or
  hidden images return 404. `/static/images/...` returns 404 in every
  environment; previously it served every file in the folder when no volume
  was configured.
- `/artwork/{name}` returns 404 unless the image is approved; it used to show
  the title, description and tags of pending and hidden images.
- An unapproved collection cover is ignored in favour of the first approved
  member.
- `/admin/api/new-files` items carry `thumb_url` (and `display_url` for
  gallery items); pending `url` values point at `/admin/image/{name}`.
- The "Reasoning effort" setting in the admin AI settings is labelled
  "Effort". The stored key (`reasoning_effort`) is unchanged.

## [0.3.0] - 2026-10-10

### Added

- Reasoning effort setting in the admin AI settings (`none`, `minimal`, `low`,
  `medium`, `high`; default `low`), sent to GPT-5 and GPT-6 models. Efforts a
  model rejects (`none` on `gpt-6-astra`; `none` and `minimal` on
  `gpt-6.1-sol`) are disabled in the form and fall back to `low` on the
  server.
- `AI_MAX_RETRIES` (default 5) and `AI_RETRY_DELAY_SECONDS` (default 60)
  environment variables for the watcher's automatic AI retries.
- WAI DocBot configuration (`.github/wai-docbot.yml`).

### Changed

- Default AI metadata model is now `gpt-6-luna` (code default and the shipped
  `ai_config.json`, which takes precedence over
  `OPENAI_IMAGE_METADATA_MODEL`).
- The admin model list is now `gpt-6.1-sol`, `gpt-6-luna` and `gpt-6-astra`;
  older models are no longer offered. A previously saved model that is no
  longer listed stays visible and selected.
- GPT-6 models are handled like GPT-5: no `temperature` is sent and
  `max_output_tokens` is raised to at least 1200.
- The admin temperature control is removed. `/admin/config` still accepts and
  returns `temperature` for older clients; it is sent only to non-reasoning
  models.
- Copilot code-review instructions now ask for all findings in the first
  review and limit re-reviews to changed lines.
- Dependency updates, including FastAPI 0.142.2, Starlette 1.7.0, Uvicorn
  0.54.0, Pydantic 2.13.5 and sentry-sdk 2.70.0. `pydantic-core` is no longer
  pinned directly.

### Fixed

- Background watcher no longer re-sends an image to OpenAI on every 5-second
  poll when an attempt leaves fields empty. After the first attempt it makes
  at most `AI_MAX_RETRIES` further tries per image, at least
  `AI_RETRY_DELAY_SECONDS` apart. A restart grants a new set of retries.
  Admin-triggered regeneration is not limited.
- The retry count starts over when an image file is replaced under the same
  name or regenerated from the admin page, is not used up while AI is
  disabled or no API key is set, and is dropped when the image is deleted.
- An unexpected error during an automatic AI request is recorded on the
  sidecar as `error_processing` and counts as a failed attempt, instead of
  being retried on every poll;
  preview and other non-saving requests still raise it.

## [0.2.0] - 2026-09-02

### Added

- SEO foundation (`app/seo.py`): canonical URLs, Open Graph and Twitter Card
  meta tags, JSON-LD structured data (`VisualArtwork` for artwork pages,
  `BreadcrumbList` for artwork and collection pages), dynamic `/sitemap.xml`
  (approved artworks + collections that are non-empty or have child
  collections, `<lastmod>` from filesystem mtimes), and `/robots.txt`
  (disallows `/admin`, advertises sitemap).
- Collections (schema v3): nested, multi-membership albums. Sidecars record
  memberships in a `collections` slug array; collection metadata (title,
  parent chain, cover, order) lives in the `IMAGES_DIR/.curation/collections.json`
  registry. New public pages `/collections` and `/collections/{slug}`.
- Series (schema v3): ordered groups of related edits owned by one collection,
  rendered as strips inside the collection page (`#series-{id}` anchors) with
  an authoritative `IMAGES_DIR/.curation/series.json` registry mirrored into
  sidecar `series` arrays.
- Admin curation APIs (`/admin/api/collections`, `/admin/api/series`) and a
  minimal curation panel in the admin Settings tab.
- Preview mode for AI regeneration: per-field regens fill the edit form
  without persisting; only Approve & Save writes the sidecar.
- Base templates (`base.html`, `base_admin.html`) with shared header, site
  navigation, footer, and theme init; all pages extend them.
- `scripts/migrate_v3.py` (idempotent) and registry validation in
  `manage_sidecars.py validate`.
- Semantic versioning with GitHub tagged releases, CI-gated version bumps on
  PRs to `main`, and automated changelog-based release notes.

### Changed

- Gallery grid: live CSS shimmer replaces dead skeleton CSS, stops on image
  load via `img-loaded` class toggle.
- Detail page grayscale reduced from 10% to 8% and transition shortened from
  0.5s to 0.4s for consistency with gallery grid.
- Active nav link uses `aria-current="page"` instead of class-based styling.
- Modularized `main.py` into the layered `app/` package (config, sidecars,
  ai_metadata, curation, watcher, security, routers, factory); `main.py` is
  now a thin entrypoint + compatibility shim.
- `max_output_tokens` is floored at 1200 for gpt-5\* reasoning models.

### Fixed

- Broken images now hide gracefully with CSS-only fallback and set
  `aria-label` for screen readers.
- Footer simplified to plain text "Artazzen" (removed non-functional
  "AUTHENTICATED ARTIFACT" line).
- Shimmer animation respects `prefers-reduced-motion`.
- AI-regenerated titles could contain the whole JSON reply; the response
  parser now unwraps nested JSON, strips code fences, decodes double-encoded
  replies, rejects truncated (incomplete) responses, and no longer crashes on
  empty output.
- A failed AI call after force-regenerate no longer blanks stored metadata,
  and regeneration no longer double-writes the sidecar.
- Cancel on the review edit form now genuinely reverts all fields.

### Removed

- The SwiftUI iOS app moved to its own repository (`~/Projects/ArtazzenMobile`).

## [0.1.1] - 2026-04-21

### Added

- Implemented the new "Techno-Botanical" design system for a unique and beautiful visual experience.
- Added a comprehensive test suite to ensure application stability and prevent future regressions.
- You can now manage your artwork with the new admin dashboard, which includes features for reviewing, uploading, and importing images.
- Artwork pages now feature dynamic accent colors extracted from the art itself, creating a more immersive viewing experience.
- Added a "Zoom & Bloom" animation for a more engaging transition when viewing artwork.

### Changed

- Refactor admin routes to use FastAPI dependency injection
- Refactor event handlers to use lifespan context manager
- Update TemplateResponse calls to resolve deprecation warnings

### Fixed

- Resolve dependency conflicts with Python 3.14
- Fix various test failures and warnings
- Resolve merge conflict in .gitignore
