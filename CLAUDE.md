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

@docs/agent-handbook.md
@DESIGN.md
@BRANCHING_STRATEGY.md
@docs/gallery-architecture.md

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
