# Railway configuration (Infrastructure as Code)

`railway.ts` holds the gallery service's Railway settings. It replaces
`railway.json` (Config as Code, which Railway has deprecated; its docs give
2027-01-01 as the hard cutoff).

**Railway never reads this directory during a deploy.** Merging a change here
changes nothing in Railway. A change takes effect only when someone runs
`railway config plan` and `railway config apply` against one environment.

## What the file manages

| Setting                         | staging-dev                    | production         |
| ------------------------------- | ------------------------------ | ------------------ |
| Builder                         | Railpack, build environment V3 | same               |
| Start command                   | seeding start (below)          | none: the Procfile |
| Variables (names, `preserve()`) | 14 shared + `SEED_ARCHIVE_URL` | 14 shared + 3 more |

Production also declares `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ZONE_ID` and
`UPSCALER_URL`. Values stay in Railway; `preserve()` only declares a name so
`config plan` keeps the value. Before you set a new variable in the dashboard
(for example `MAX_UPLOAD_SIZE_MB` or `FIRE_OPAL_PAYLINK_URL`),
add it to `env` in `railway.ts`, or the next plan rejects the service.

Left out on purpose, so they stay as they are in the dashboard: the GitHub
source and branch (`main` / `dev`), the `artazzen.com` custom domain and the
generated `up.railway.app` domains, the `/data/images` volume, region and
replicas. The `upscaler` service is not in this file either. `partial` keeps
`config apply` from deleting what the file does not declare.

### Preview seeding

`railway.json` gave pull-request environments, and only them, the start
command `python scripts/seed_images.py start`. IaC has no pull-request
override: it is applied to one environment at a time. Pull-request
environments are copies of `staging-dev`, so the seeding start command now
lives on `staging-dev`, written so that a branch without
`scripts/seed_images.py` falls back to the Procfile's uvicorn line:

```sh
sh -c 'if [ -f scripts/seed_images.py ]; then exec python scripts/seed_images.py start; else exec uvicorn main:app --host 0.0.0.0 --port "$PORT" --proxy-headers --forwarded-allow-ips="*"; fi'
```

On `staging-dev` itself the seeder copies nothing (only environments named
`<name>-pr-<n>` are seeded) and then runs the Procfile command, so staging
starts the app as before. Production never runs the seeder.

## Applying it

Run from the repository root, with the Railway CLI logged in.

```bash
npm ci --prefix .railway       # the IaC SDK (railway 3.17.0), only for plan/apply
railway link                   # ArtazZen.com / staging-dev / ArtazzenDotCom
# Set SEED_ARCHIVE_URL on staging-dev first (the link from
# `python scripts/seed_images.py link`); the file declares it there.
railway config migrate status  # expected to list no service (railway.json was auto-detected)
railway config plan            # review: see "What plan should show"
railway config apply
```

If `migrate status` does list `ArtazzenDotCom`, run
`railway config migrate cutover --service ArtazzenDotCom` first (reversible
with `railway config migrate undo`).

### What plan should show

- On `staging-dev`: the start command above added, and the ownership claim for
  the `ArtazzenDotCom` partial. Nothing about the source, domains, volume or
  variable values.
- On `production` (optional; link it the same way): no setting changes, only
  the ownership claim.

Stop and do not apply if the plan removes or changes anything else.

Apply `staging-dev` before the pull request that deletes `railway.json` is
merged. Otherwise previews opened between the merge and the apply start with an
empty image volume. Seeding also needs `SEED_ARCHIVE_URL` set on `staging-dev`
(see `BRANCHING_STRATEGY.md`, "Seeding preview images"); without it a preview
logs `Seed skipped: SEED_ARCHIVE_URL is not set.` and starts empty.

After applying, read the staging-dev service settings back and check the start
command, then open or redeploy a preview.

To check it worked, open a preview and look for `Seeded ...` or
`Seed found nothing` in its deploy log.
