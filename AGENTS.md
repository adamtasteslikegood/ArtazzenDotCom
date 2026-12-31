<!-- GENERATED FILE - DO NOT EDIT.
     Produced by scripts/generate_agents_md.py from CLAUDE.md and its
     @-imports. Edit those source files and re-run the script instead. -->

# AGENTS.md - ArtazzenDotCom

> Flattened, self-contained copy of `CLAUDE.md` and the files it imports,
> for agent tools that do not support `@`-import syntax.
> `CLAUDE.md` remains the source of truth.

Artwork gallery and curation platform built with FastAPI + Jinja2. Public gallery at `/`, admin dashboard at `/admin`.

## Session memory

Every agent, every session: start with `.session-memory/HANDOFF.md`, then `.session-memory/TODO.md`, then recent entries in `.session-memory/PROGRESS.md`. Verify the branch, revision, working tree and relevant evidence before relying on notes. Reconcile discrepancies. Notes provide context, not permission to start work.

- **HANDOFF**: Capture user intent, constraints, current focus, reasoning, useful brainstorming and side questions. Distinguish ideas from decisions. Link relevant artifacts, branches and issues. Record blockers, the exact stopping point and one next action. Aim for under 100–200 lines; shorter is fine.
- **TODO**: Prioritize outstanding actions with dependencies and references. Keep unresolved work; move completions to progress. Don't turn speculation or errors into assignments. Link to the durable backlog in `TODOS.md` rather than copying it.
- **PROGRESS**: Group dated changes, decisions, reasons, checks and gaps by session, not message (soft limit: 200–300 lines).

Save meaningful planning, discoveries, reversals and implementation milestones as they happen, and before pauses, context compression or handoff. Re-read before editing; update only affected notes. Preserve the last useful handoff if a run fails. Record actionable blockers, not logs, private material, secrets or transcripts.

Keep about three sessions of history, up to five for short sessions. Use `~~superseded idea~~ → reason` when helpful. Carry active context and unresolved work forward. Promote lasting decisions into docs. Condense older material only when preserved in docs or verified Git history; otherwise retain a short recap.

Track all three files alongside work or in dedicated planning commits under the normal branch and authorization rules. Local saves alone cannot survive disk loss. Don't publish automatically. Reconcile both branches' useful context during merges rather than taking one side wholesale.

## Atlassian

Open the **Docs** tab on the ART board to reach the linked ArtaZzen space. An empty connector graph result alone is insufficient reason to relink it.

Use `https://artazzen-dev.atlassian.net` for [Jira `ART` · board 34](https://artazzen-dev.atlassian.net/jira/software/projects/ART/boards/34) and [ArtaZzen Confluence `ART`](https://artazzen-dev.atlassian.net/wiki/spaces/ART). Jira is the company-managed Artazzen.com Kanban project. Leave the older `ARTZN` project alone. See [GitHub documentation](https://artazzen-dev.atlassian.net/wiki/spaces/ART/folder/3768321), [ART delivery review](https://artazzen-dev.atlassian.net/wiki/spaces/ART/pages/3866625) and [Find release checks](https://artazzen-dev.atlassian.net/wiki/spaces/ART/pages/3801092).

1. For requested Jira or Confluence work, select this exact site in the Atlassian/Jira connector, MCP or Rovo MCP. A connection may expose only one organization at a time. Seeing only `RCP`, `KAN`, `PLZG` and `CURS` suggests a different site. Never substitute its cloud ID or write there.
2. Before reporting access unavailable, check Artazzen's ignored `.atlassian/.env` and existing root `.env` for site settings and direct API credentials. Check the trusted original checkout if the worktree lacks them. Treat values as data. Never source or overwrite the files, expose secrets in arguments, logs, issues, pages or commits, or load credentials in untrusted PR jobs.
3. For new local setup, copy the [optional template](.atlassian/.env.example) to `.atlassian/.env` only if absent. This keeps credentials out of the gallery process. Skip profiles configured for another site. For [HTTP Basic authentication](https://developer.atlassian.com/cloud/jira/platform/basic-auth-for-rest-apis/), prefer `ATLASSIAN_EMAIL` and the raw `ATLASSIAN_API_TOKEN` from the same profile. Choose `JIRA_API_TOKEN` or `CONFLUENCE_API_TOKEN` for the matching product if provided. If only `ATLASSIAN_BASIC_AUTH_B64` is configured, it already encodes `email:api_token`. Prefix it with `Basic ` once and protect it like the token.
4. Verify the site before sending credentials. For an unscoped API token use the exact site above. For a [scoped token](https://support.atlassian.com/atlassian-account/docs/manage-api-tokens-for-your-atlassian-account/) use `https://api.atlassian.com/ex/{jira|confluence}/{cloudId}` with the ID from this site's `/_edge/tenant_info`. Check access read-only with `GET /rest/api/3/project/ART` or `GET /wiki/api/v2/spaces?keys=ART` as appropriate. Confirm the returned key, name and site before any requested change. Check existing spaces and work items to avoid duplicates.
5. If needed, try a signed-in Artazzen browser session. Report which site or permission is missing without exposing credentials. Ask for reconnection or local configuration, never a token in chat.

## Pi orientation

Use Quick Start, the [gallery architecture](docs/gallery-architecture.md) and Testing below. Start at `app/factory.py` for gallery wiring. The separate print service has its own [upscaler instructions](services/upscaler/README.md). Use the repo's virtual environment and run `python scripts/generate_agents_md.py` after editing `CLAUDE.md` or its imports, then repeat with `--check`.

For pull requests and releases, see the [CI workflow](.github/workflows/ci.yml) and the complete [release checklist](BRANCHING_STRATEGY.md#release-process).

Pi skills use `/skill:name` when installed. Neither onboarding skill is required to resume. Optional `.pi/memory/` notes are local to Pi, not automatically loaded; never keep shared context only there.

## Quick Start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
test -e .env || cp .env.example .env   # set ADMIN_PASSWORD locally, preserve existing credentials
uvicorn main:app --reload --env-file .env
```

Gallery: `http://127.0.0.1:8000/` | Admin: `http://127.0.0.1:8000/admin`

## Tech Stack

- **Runtime**: Python 3.11+, FastAPI, Uvicorn
- **Templating**: Jinja2
- **Image processing**: Pillow
- **Validation**: jsonschema, Pydantic
- **HTTP client**: httpx (for AI API calls)
- **Monitoring**: Sentry SDK is pinned. The gallery does not initialize it.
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

Manual verification on a local instance: replace `admin` with the server's configured `ADMIN_USERNAME` if it differs. Curl prompts for the password. The upload writes a test image.

```bash
curl --user admin http://127.0.0.1:8000/admin/api/new-files
curl --user admin -F "files=@image.jpg" http://127.0.0.1:8000/admin/upload
curl --user admin http://127.0.0.1:8000/admin/config
```

<!-- Keep Quick Start, Testing and workflow links before the long imports. -->

<!-- Inlined from docs/agent-handbook.md -->

# Agent Handbook

This guide summarizes how autonomous coding agents should work inside the ArtazzenDotCom repository. Keep it handy while you collaborate with the human maintainers.

## Mission Profile

- Deliver well-explained code or documentation improvements without breaking existing flows.
- Respect the FastAPI + Jinja2 architecture in the `app/` package (`main.py` is a thin entrypoint shim).
- Treat sidecar JSON files next to each image as the source of truth—the schema lives in `ImageSidecar.schema.json`.
- Preserve `Static/` capitalization; FastAPI mounts it at `/static`.

## Project tracking

For requested Atlassian work, use [Jira `ART` · board 34](https://artazzen-dev.atlassian.net/jira/software/projects/ART/boards/34) and [ArtaZzen Confluence `ART`](https://artazzen-dev.atlassian.net/wiki/spaces/ART). Atlassian/Jira connectors, MCP or Rovo MCP may show only one organization. If access fails or only `RCP`, `KAN`, `PLZG` and `CURS` appear, check Artazzen's ignored `.atlassian/.env` and root `.env` in a trusted local session for direct API credentials before reporting unavailable. Verify the site and key first. Never expose secrets or load them in untrusted PR jobs. See the **Atlassian** section of the repository's `CLAUDE.md` or generated `AGENTS.md` for the read-only checks.

## Daily Workflow

1. **Understand the request.** Confirm whether it is a code change, doc update, or review. Ask clarifying questions only when truly needed.
2. **Check the repo state.** Assume the working tree may be dirty—never revert changes you did not introduce.
3. **Plan first.** Use the planning tool for any non-trivial task (multi-file edits, new features, refactors). Skip it only for the simplest 1–2 step requests.
4. **Work incrementally.** Prefer `apply_patch` for manual edits. Do not run destructive git commands or rely on global `cd`; set `workdir` on shell calls.
5. **Validate.** Run targeted commands when possible (formatters, scripts, manual curl checks). If sandboxing blocks a critical command, request approval with a clear justification.

## Coding Standards

- Python code follows PEP 8, uses type hints, and logs through `logging.getLogger(__name__)`.
- Functions use `snake_case`; classes use `PascalCase`.
- Sidecar files must conform to `ImageSidecar.schema.json` (the authoritative source). Required fields: `title`, `description`, `ai_generated`, `ai_details`, `status`, `detected_at`.
- Template filenames stay aligned with existing naming (`index.html`, `reviewAddedFiles.html`, etc.).

## Documentation & Communication

- Write concise, actionable commit-ready descriptions even if you are not creating the commit.
- In final responses: lead with the change explanation, cite files as `path:line`, and offer natural next steps (tests, review reminders) when relevant.
- Summaries should be informative yet brief; avoid dumping entire file contents.

## Tooling Expectations

- Python ≥3.11 required (virtual env: `python -m venv .venv` → `source .venv/bin/activate`).
- Install dependencies with `pip install -r requirements.txt`.
- Set `ADMIN_PASSWORD` in the ignored local `.env`, start `uvicorn main:app --reload --env-file .env` and visit `http://127.0.0.1:8000/`.
- Local admin probes require HTTP Basic authentication. Use `curl --user admin http://127.0.0.1:8000/admin/api/new-files`, replacing `admin` if the server uses a different `ADMIN_USERNAME`. Enter the password at the prompt. See **Testing** in `CLAUDE.md` for the upload and config checks.
- Sidecar management CLI: `python manage_sidecars.py validate`.

## Testing & Quality

- Run `pytest` for the automated test suite; CI also runs `ruff check`, `black --check`, and `npx prettier --check`.
- When adding tests, prefer `pytest` + `httpx` in `tests/test_*.py`, keeping runs fast and isolated.
- Watch for regressions in gallery view (`/`), admin dashboard (`/admin`), upload flow, metadata persistence, and SEO output (`/robots.txt`, `/sitemap.xml`, `/llms.txt`, canonical/OG/Twitter tags, JSON-LD).

## Sandbox & Approvals

- Check the active session's filesystem, network and approval settings. Request escalation only when necessary and supported, with a one-sentence justification.
- Never execute GUI apps or destructive commands without explicit user direction.
- If unexpected repo changes appear mid-task, stop and ask how to proceed.

Stay deliberate, keep communication tight, and ensure each hand-off leaves the repository healthier than you found it.

<!-- End of docs/agent-handbook.md -->
<!-- Inlined from DESIGN.md -->

# Design System — Artazzen

## Product Context

- **What this is:** An artwork gallery and curation platform for high-end digital and physical art.
- **Who it's for:** Collectors, curators, and the artist.
- **Space/industry:** Digital Art, AI Art, Botanical Illustration.
- **Project type:** Web App + Admin Dashboard.

## Aesthetic Direction

- **Direction:** Techno-Botanical
- **Decoration level:** Intentional (Canvas textures, noise shaders, architectural offsets).
- **Mood:** Sophisticated, high-contrast, precise, and organic.

## Typography

- **Display/Hero:** Clash Grotesk — Bold and architectural to match the art's sharp lines.
- **Body:** Instrument Sans — Professional and highly legible.
- **Data/Tables:** JetBrains Mono — For the JSON-based admin workflow.
- **Scale:** Modular 8px scale.

## Color

- **Approach:** Balanced (Monochrome base with dynamic accents).
- **Primary:** #121212 (Carbon)
- **Secondary:** #F9F7F2 (Parchment)
- **Accents:** Dynamic violet, orange, and teal pulled from the artwork.
- **Dark mode:** Redesign surfaces to pure Carbon with reduced saturation for accents.

### Dynamic Accent Algorithm

To ensure brand consistency and accessibility, dynamic accent colors are chosen from artwork using a defined algorithm:

1.  **Extraction:** On processing a new artwork, the backend will extract a palette of 5-8 dominant colors using a k-means clustering algorithm on the image's pixels.
2.  **Selection:** From this palette, the algorithm will select the color that is:
    a. Not too dark or too light (e.g., filter out colors near black or white).
    b. Has the highest saturation.
3.  **Accessibility Check:** The selected color will be checked for a minimum WCAG AA contrast ratio (4.5:1) against the primary backgrounds (#F9F7F2 and #121212). If it fails, the next most saturated color is chosen until one passes. If no color passes, a default accent color (e.g., `--accent-violet`) will be used.
4.  **Storage:** The chosen accent color is stored in the artwork's JSON sidecar file.

**Implementation Note:** The parameters for this algorithm (e.g., number of clusters for k-means, brightness/saturation thresholds) should be kept in the application's configuration code and not exposed through an admin UI, to ensure portability and consistency.

## Spacing & Layout

- **Base unit:** 8px
- **Density:** Hybrid (Spacious for gallery, compact for admin).
- **Layout:** Asymmetric editorial overlap for gallery; strict grid for admin.
- **Border radius:** sm: 2px, md: 4px, lg: 8px.

## Information Architecture

### Page Structure & Flow

The application has two primary areas: the public-facing **Gallery** and the private **Admin Dashboard**.

**1. Public Gallery Flow**

The public gallery follows a simple, two-level hierarchy:

1.  **Gallery (Home):** The main entry point, displaying a curated collection of all artworks.
2.  **Artwork Detail:** A dedicated page for each artwork, accessed from the gallery.

```ascii
[ / (Gallery) ]
      |
      +--> [ /artwork/{id_1} (Detail) ]
      |
      +--> [ /artwork/{id_2} (Detail) ]
      |
      ...
```

**2. Admin Dashboard Flow**

The admin dashboard provides tools for content management and system configuration.

```ascii
[ /admin (Dashboard) ]
      |
      +--> [ /admin/review (Review Queue) ]
      |      |
      |      +--> [ /admin/review/{id} (Review Detail) ]
      |
      +--> [ /admin/config (Configuration) ]
```

### Content Hierarchy (per page)

#### Gallery Page (`/`)

1.  **Primary:** The visual grid of artwork thumbnails. The user's primary focus is browsing art.
2.  **Secondary:** Artwork titles.
3.  **Tertiary:** Artwork captions (the description is on the detail page).

#### Artwork Detail Page (`/artwork/{id}`)

1.  **Primary:** The main artwork image.
2.  **Secondary:** The artwork description/text.
    ...
3.  **Tertiary:** Navigation back to the gallery.

## Interaction States

| FEATURE                 | LOADING                                           | EMPTY                                                             | ERROR                                                                     | SUCCESS                             | PARTIAL |
| ----------------------- | ------------------------------------------------- | ----------------------------------------------------------------- | ------------------------------------------------------------------------- | ----------------------------------- | ------- |
| Gallery Grid            | Show skeleton placeholders for each artwork item. | Display a message with a call to action (e.g., "No artwork yet.") | Display a generic error message.                                          | Artworks are displayed in the grid. | N/A     |
| Artwork Image (in grid) | Skeleton placeholder.                             | N/A                                                               | `onerror` handler shows a 'Not Found' placeholder.                        | Image is displayed.                 | N/A     |
| ...                     |
| Artwork Detail Page     | Show skeleton placeholders for image and text.    | N/A                                                               | If artwork not found, the server should return a standard 404 error page. | Artwork details are displayed.      | N/A     |

## User Journey & Emotional Arc

This storyboard maps the user's path through the gallery, ensuring the design supports the intended emotional arc of discovery and appreciation.

| STEP | USER DOES                   | USER FEELS                                                                                                                                                    | PLAN SPECIFIES?                   |
| ---- | --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------- |
| 1    | Lands on the gallery page   | **Intrigued, Curious.** The high-contrast, architectural layout creates a sense of entering a special, curated space.                                         | Asymmetric grid, hero typography. |
| 2    | Scrolls through the artwork | **Engaged, Exploring.** The "bloom" animations and editorial layout make browsing feel like a deliberate, paced experience, not an endless scroll.            | Motion system, layout rules.      |
| 3    | Clicks on an artwork        | **Anticipation.** The user has found something that resonates and wants to see more.                                                                          | "Zoom & Bloom" page transition.   |
| 4    | Views the artwork detail    | **Focused, Appreciative.** The minimal layout with the large image and focused text allows the user to immerse themselves in the artwork without distraction. | Detail page layout, typography.   |
| ...  |
| 5    | Returns to the gallery      | **Satisfied, Ready for more.** The easy navigation encourages further exploration.                                                                            | Back navigation.                  |

## Responsive & Accessibility (A11y)

### Responsive Design

The layout should adapt fluidly to different screen sizes. Key breakpoints are:

- **Desktop ( > 900px):** Full asymmetric grid layout.
- **Tablet (601px - 900px):** Simplified grid, possibly single-column for admin areas.
- **Mobile (<= 600px):** Single-column layout for the gallery grid. All touch targets should be at least 44x44px.

### Accessibility

Accessibility is a primary concern. The application must be usable for everyone.

- **Semantic HTML:** Use appropriate HTML5 tags (`<main>`, `<header>`, `<nav>`, etc.) to give structure to the page.
- **ARIA Roles:** Where necessary, use ARIA roles to enhance semantics for screen readers (e.g., `role="button"` on non-button elements that act as buttons).
- **Keyboard Navigation:** All interactive elements must be focusable and operable via the keyboard. Focus order must be logical. A visible focus indicator is required.
- **Image Alt Text:** All images must have descriptive `alt` text. Decorative images should have an empty `alt=""`.
- **Color Contrast:** All text must meet WCAG AA contrast ratios (4.5:1 for normal text, 3:1 for large text). The current Carbon/Parchment palette has excellent contrast.

## Motion

- **Approach:** Intentional "Bloom" animations.
- **Easing:** ease-out for entrances (blooming), ease-in for exits.
- **Duration:** 250ms short, 400ms medium.
- **Page Transitions:** Use a "Zoom & Bloom" animation when navigating from the gallery to the artwork detail page. This should be implemented using the **View Transitions API**.
  - The clicked artwork thumbnail should be the origin of the transition.
  - For browsers that do not support the View Transitions API, a simple CSS fade-in/fade-out should be used as a fallback.
  - All transitions must respect the `prefers-reduced-motion` media query and be disabled (or reduced to a simple fade) when it is active.

## Changelog

| Date       | Change                        | Notes                                                                |
| ---------- | ----------------------------- | -------------------------------------------------------------------- |
| 2026-04-20 | Initial design system created | Tailored to "Techno-Botanical" art style and Claude Design workflow. |

## Known Gaps

> **Note:** The tokens under `artazzen-design-system/` are incomplete — that
> content was truncated partway through, before Claude Design finished
> implementing this DESIGN.md. Treat the sections above as authoritative and
> re-generate the token files before relying on them.

<!-- End of DESIGN.md -->
<!-- Inlined from BRANCHING_STRATEGY.md -->

# Branching Strategy

## Branch Model

```
main (production)          ← deployed to Railway production environment
  └── dev (integration)    ← default working branch, all feature branches start here
       ├── feat/...        ← new features
       ├── fix/...         ← bug fixes
       ├── docs/...        ← documentation changes
       └── chore/...       ← maintenance, deps, CI config
```

### Branch Roles

| Branch                                 | Purpose                   | Deploys To                        | Protected                               |
| -------------------------------------- | ------------------------- | --------------------------------- | --------------------------------------- |
| `main`                                 | Production-ready code     | Railway production                | Yes — PR required, all threads resolved |
| `dev`                                  | Integration and staging   | Railway staging (when configured) | Yes — PR required, all threads resolved |
| `feat/*`, `fix/*`, `docs/*`, `chore/*` | Short-lived work branches | Railway PR previews               | No                                      |

### Rules

- **Always branch from `dev`**, never from `main`.
- PRs from feature branches target `dev`. `dev` is promoted to `main` for production releases.
- Direct pushes to `dev` and `main` are blocked by GitHub rulesets.
- Force-push and branch deletion are blocked on `dev` and `main`.
- Keep branches short-lived — merge or close within days, not weeks.

## GitHub Rulesets

[Check the current rulesets](https://github.com/adamtasteslikegood/ArtazzenDotCom/rules) before a merge. Both `dev` and `main` require the following protections.

- No direct push, no force-push, no deletion
- Pull request required (0 approvals minimum), all review threads resolved
- Rebase or merge commit only
- Copilot code review on push and drafts
- CodeQL security scanning (high+ security, errors threshold)
- Code quality checks (errors threshold)

The [dev ruleset](https://github.com/adamtasteslikegood/ArtazzenDotCom/rules/20827220) requires **Tests & coverage** and **Type check**. The [production ruleset](https://github.com/adamtasteslikegood/ArtazzenDotCom/rules/20827389) covers `main`, `production` and `prod` and requires **Validate version bump** on an up-to-date branch. A [second default branch ruleset](https://github.com/adamtasteslikegood/ArtazzenDotCom/rules/15769835) also applies to `dev`.

## PR Lifecycle

1. **Branch** — `git checkout dev && git pull origin dev && git checkout -b feat/my-thing dev`
2. **Develop** — make changes, commit with clear messages.
3. **Push** — `git push -u origin feat/my-thing`
4. **Open PR** — target `dev`. Open as draft if still in progress; ready for review if mergeable. Write a summary and test plan.
5. **Automated checks** — wait for CodeQL, Copilot review, and code quality to pass.
6. **Review** — request review if needed. Read every comment carefully.
7. **Respond** — reply to each review thread. Push fix commits (don't force-push).
8. **Resolve threads** — resolve all review threads before merging to `dev` or `main`.
9. **Merge** — use rebase or merge commit. Delete the feature branch after merge.

### Check Branch Status

```bash
bash scripts/ahead-behind.sh              # all branches vs repo default
bash scripts/ahead-behind.sh --base dev   # all branches vs dev
bash scripts/ahead-behind.sh 5 --newest   # 5 most recently updated branches
```

## Railway Environments

Railway supports multiple environments tied to branches. Each environment has its own service instances, variables, and (optionally) volumes.

### Production (`main`)

- **URL**: https://artazzen.com (canonical apex domain)
- **Branch**: `main` — auto-deploys on push/merge
- **Hosting**: Dedicated Railway project
- **DNS**: Cloudflare nameservers. `www.artazzen.com` → 301 redirect to apex via Cloudflare rule. `www` uses a proxied DNS record that resolves through Cloudflare edge IPs.
- **CDN/Proxy**: Cloudflare proxy on apex — SSL termination, DDoS protection, caching
- **Volume**: persistent storage mounted at `/data/images` (`IMAGES_DIR=/data/images`)
- **Variables**: `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `MY_OPENAI_API_KEY`, and other production secrets set in Railway dashboard

### PR Deploy Previews

Configure `pr-preview-base-env` as the PR base **after** removing credentials that PR code must not inherit. Each new preview gets its own service, URL and empty image volume at `/data/images`. Do not copy production secrets or artwork. Follow the [preview setup and verification runbook](.railway/README.md) before merging the IaC migration.

### Environment Variable Matrix

| Variable                      | Production                                                   | PR Preview                  |
| ----------------------------- | ------------------------------------------------------------ | --------------------------- |
| `IMAGES_DIR`                  | `/data/images` (volume)                                      | `/data/images` (own volume) |
| `IMPORT_ROOT`                 | `/data/images/imports` or another approved staging directory | unset (uses `imports/`)     |
| `ADMIN_USERNAME`              | `admin`                                                      | `admin`                     |
| `ADMIN_PASSWORD`              | production secret                                            | shared test password        |
| `MY_OPENAI_API_KEY`           | production key                                               | preview-only key or unset   |
| `OPENAI_IMAGE_METADATA_MODEL` | `gpt-6-luna`                                                 | `gpt-6-luna`                |
| `MAX_UPLOAD_SIZE_MB`          | `50`                                                         | `50`                        |
| `CLOUDFLARE_API_TOKEN`        | Cache Purge token                                            | unset (no purge)            |
| `CLOUDFLARE_ZONE_ID`          | artazzen.com zone id                                         | unset                       |
| `FIRE_OPAL_PAYLINK_URL`       | GoDaddy/PayPal pay link                                      | unset or same link          |
| `SUPPORT_LINKS`               | sponsorship links                                            | unset or same links         |
| `JOIN_FEATURE_IMAGE`          | file name of an approved image                               | unset (first artwork)       |
| `SEED_ARCHIVE_URL`            | unset                                                        | from `pr-preview-base-env`  |
| `SEED_S3_*`                   | unset                                                        | unset (never on Railway)    |
| `PORT`                        | set by Railway                                               | set by Railway              |

### Seeding preview images

The [operator runbook](.railway/README.md) lists the credentials, commands and verification steps. The `staging-dev` **bucket** stores the archive; the `pr-preview-base-env` **gallery service** holds only its read-only link. Neither service's image volume supplies the files.

**Automatically, from a seed archive.** Pull-request environments are copies
of `pr-preview-base-env`, a base environment kept only for that, and
`.railway/railway.ts` gives it the start command
`python scripts/seed_images.py start` (a branch without the script falls back
to the `Procfile` line). In a pull-request environment it downloads one
archive, unpacks it into `IMAGES_DIR` and then runs the `Procfile`'s web
command. In the base itself it copies nothing and only runs the web command.
`staging-dev` and production start from the `Procfile`. It runs in the
start command because Railway does not mount volumes during a pre-deploy
command. Files already on the volume are never overwritten, so edits made in a
preview survive its next deploy. The one exception: while the volume still has
no artwork, an empty collection or series registry that the app created on its
first start is replaced, under the app's registry lock, because it would
otherwise hide the seeded one.
An artwork image is unpacked only if its sidecar is in the archive or already
on the volume. Without the variable below it logs one line and starts the app;
a failed download logs a warning and starts the app.

The archive lives in the `staging-dev` environment's storage bucket. A bucket
has no file path or mount: it is reached over HTTPS, with credentials. Previews
do not get those credentials. They get a presigned link:

| Variable           | Set on                        | Value                           |
| ------------------ | ----------------------------- | ------------------------------- |
| `SEED_ARCHIVE_URL` | `pr-preview-base-env` service | the link from `push` or `renew` |

- The link can read that one archive and nothing else. It cannot write, delete
  or list, so code running in a preview cannot change the seed. Anyone who has
  the link can download the archive until it expires.
- **The link expires after at most 90 days** (Railway's limit). After that a
  preview logs `the seed link answered HTTP 403` and starts empty. Run
  `./scripts/manage-seed.sh renew | pbcopy` on macOS and update the variable.
- Do not seal it. Sealed variables are not copied into PR environments.
- Never set the bucket's keys (`SEED_S3_*`) on a Railway environment.
  Railway has no read-only bucket keys, so those keys can overwrite the seed.
  The seeder warns when it finds them in an environment.
- The seeder refuses to run when `RAILWAY_ENVIRONMENT_NAME` starts with `prod`
  or the environment is the production one. `start` also copies nothing unless
  the name ends in `-pr-<number>`, which is how Railway names pull-request
  environments, so it is safe as the start command of any environment.
- **Railway reads `.railway/railway.ts` only when it is applied by hand**
  (`railway config plan`, then `railway config apply`, one environment at a
  time). A merge does not apply it. Infrastructure as Code has no
  pull-request override, which is why the start command lives on
  `pr-preview-base-env`. Steps are in `.railway/README.md`.

On a trusted workstation, follow [Managing PR preview artwork](Readme.md#managing-pr-preview-artwork): run `./scripts/manage-seed.sh download` before editing, review with `./scripts/manage-seed.sh publish`, then use `./scripts/manage-seed.sh publish --yes` to replace only the revision you downloaded. Reserve `seed_images.py push` for initial creation only: it overwrites without validation or a revision check. Never use private originals or secrets in a seed folder.

**By hand, over `railway ssh`.** `scripts/seed-env-images.sh <environment>`
sends a local folder to the environment's volume and overwrites same-named
files. `scripts/seed-env-images.sh --from-archive <environment>` makes a
running environment download and unpack its seed archive again. Both refuse
production; see `--help`.

## Workflow Summary

```
developer creates feat/thing from dev
       │
       ▼
push to origin/feat/thing
       │
       ▼
open PR targeting dev ──► Railway PR preview spins up (when enabled)
       │
       ▼
automated checks run (CodeQL, Copilot, code quality)
       │
       ▼
code review ◄──► fix and respond to comments
       │
       ▼
all threads resolved, checks pass
       │
       ▼
merge to dev ──► prepare release PR to main
       │
       ▼
bump VERSION + pyproject.toml, roll CHANGELOG [Unreleased] → [X.Y.Z]
       │
       ▼
open PR targeting main ──► release-gate CI validates version bump
       │
       ▼
merge to main ──► release workflow tags vX.Y.Z + creates GitHub release
       │              ──► Railway production auto-deploys
       ▼
delete feat/thing branch
```

## Release Process

Releases use semantic versioning (`X.Y.Z`) with GitHub tagged releases.

### Version Files

- `VERSION` — single source of truth, contains `X.Y.Z` (no `v` prefix)
- `pyproject.toml` `version` field — must match `VERSION` exactly

### Release Workflow

1. Accumulate changes on `dev` with entries in the `[Unreleased]` section of `CHANGELOG.md`
2. When ready to release, create a PR from `dev` to `main`:
   - Bump `VERSION` to the next semver (exactly one of: major+1.0.0, minor+1, patch+1)
   - Update `pyproject.toml` version to match
   - Roll `[Unreleased]` into `## [X.Y.Z] - YYYY-MM-DD` in `CHANGELOG.md`
3. The `release-gate` CI check validates:
   - `VERSION` is valid `X.Y.Z` semver
   - Version is exactly one increment from `main`'s current version
   - Tag `vX.Y.Z` does not already exist
   - `CHANGELOG.md` contains a `## [X.Y.Z]` entry
   - `pyproject.toml` version matches `VERSION`
4. On merge to `main`, the `release` workflow:
   - Creates git tag `vX.Y.Z`
   - Creates a GitHub release with the changelog section as notes
5. Railway auto-deploys from `main`

### CI Workflows

The CI push trigger also covers `feature/**`. For the usual `feat/`, `fix/`, `docs/` and `chore/` branches, check the PR run against `dev`.

| Workflow       | Trigger              | Purpose                                         |
| -------------- | -------------------- | ----------------------------------------------- |
| `ci.yml`       | Push/PR to dev, main | Lint, typecheck, test, prettier, security scan  |
| `release-gate` | PR to main           | Validate version bump, changelog, tag freshness |
| `release`      | Push to main         | Auto-create git tag + GitHub release            |

<!-- End of BRANCHING_STRATEGY.md -->
<!-- Inlined from docs/gallery-architecture.md -->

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
tests/                   # Pytest suite including intake and route tests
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
| `/admin/api/new-files`         | GET      | JSON: pending and gallery files                          |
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

<!-- End of docs/gallery-architecture.md -->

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
git checkout -b feat/my-thing dev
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
6. **Resolve all comment threads** (required on both `dev` and `main`).
7. **Merge** via rebase or merge commit (squash is not allowed by ruleset).

### Releasing to Production

Releases use semantic versioning (`X.Y.Z`) with GitHub tagged releases.

1. **Bump version** — update `VERSION` and `pyproject.toml` with the new semver. Must be exactly one increment (major, minor, or patch) from `main`'s current version.
2. **Update CHANGELOG** — roll the `[Unreleased]` section into `## [X.Y.Z] - YYYY-MM-DD`.
3. **PR to `main`** — the `release-gate` CI check validates: valid semver in `VERSION`, incremental bump from `main`, fresh tag, CHANGELOG entry exists, `pyproject.toml` matches.
4. **Merge** — on merge to `main`, the `release` workflow auto-creates a git tag (`vX.Y.Z`) and GitHub release with changelog notes.

> The `main` ruleset requires the **Validate version bump** check.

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
3. **Validate** — run these local checks before pushing. See [CI](.github/workflows/ci.yml) for the full set.
   ```bash
   pytest tests/ -q                                       # Gallery tests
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
gh api --paginate repos/{owner}/{repo}/pulls/{number}/reviews \
  --jq '.[] | {user: .user.login, state: .state, body: .body}'

# Inline review comments (file-level feedback)
gh api --paginate repos/{owner}/{repo}/pulls/{number}/comments \
  --jq '.[] | {user: .user.login, path: .path, body: .body}'

# General PR comments (top-level discussion)
gh api --paginate repos/{owner}/{repo}/issues/{number}/comments \
  --jq '.[] | {user: .user.login, body: .body}'
```

A deterministic PreToolUse hook (`.claude/hooks/pretooluse-pr-review-nudge.sh`) guards this: `gh pr merge` requires confirmation that all comments are addressed, `gh pr view --comments` is denied in favor of the API calls above, and reads/replies get skill nudges. It fires only on matching `gh` commands.

> **Hook registration:** Only `pretooluse-pr-review-nudge.sh` is registered in `.claude/settings.json`. `pre-commit.sh` (CLAUDE.md validator) exists but is **not wired up** — register it as a `PreCommit` hook to activate.

## Common Commands

See [Quick Start](#quick-start) for the local server, [Testing](#testing) for tests and API probes, [Git Workflow](#git-workflow) for branch comparisons and [Pi orientation](#pi-orientation) for regenerating `AGENTS.md`.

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

- Jira and Confluence → follow [Atlassian](#atlassian). Where installed, use PM Skills with `atlassian-admin`, `confluence-expert` or `atlassian-templates` as appropriate.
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
