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
