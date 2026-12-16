# Railway configuration (Infrastructure as Code)

`railway.ts` holds the gallery service's Railway settings. It replaces
`railway.json` (Config as Code, which Railway has deprecated; its docs give
2027-01-01 as the hard cutoff).

**Railway never reads this directory during a deploy.** Merging a change here
changes nothing in Railway. A change takes effect only when someone runs
`railway config plan` and `railway config apply` against one environment.

## What the file manages

| Setting                       | pr-preview-base-env            | staging-dev  | production       |
| ----------------------------- | ------------------------------ | ------------ | ---------------- |
| Builder                       | Railpack, build environment V3 | same         | same             |
| Start command                 | seeding start (below)          | Procfile     | Procfile         |
| Variable names (`preserve()`) | 7 common + `SEED_ARCHIVE_URL`  | 7 common + 7 | 7 common + 7 + 3 |

Seven names are common to every environment. Staging-dev and production add
the bucket keys (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`,
`AWS_DEFAULT_REGION`, `AWS_ENDPOINT_URL`, `S3_BUCKET_NAME`),
`OPENAI_API_KEY` and `OPENAI_IMAGE_METADATA_TEMPERATURE`, 14 in all. These
stay off `pr-preview-base-env` because every pull-request environment copies
its variables and runs branch code with them.

Production also declares `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ZONE_ID` and
`UPSCALER_URL`. Values stay in Railway; `preserve()` only declares a name so
`config plan` keeps the value. Before you set a new variable in the dashboard
(for example `MAX_UPLOAD_SIZE_MB` or `FIRE_OPAL_PAYLINK_URL`), add it to `env`
in `railway.ts`, or the next plan rejects the service.

Left out on purpose, so they stay as they are in the dashboard: the GitHub
source and branch, the `artazzen.com` custom domain and the generated
`up.railway.app` domains, the `/data/images` volume, region and replicas. The
`upscaler` service is not in this file either. `partial` keeps `config apply`
from deleting what the file does not declare.

### Preview seeding

`railway.json` gave pull-request environments, and only them, the start
command `python scripts/seed_images.py start`. IaC has no pull-request
override: it is applied to one environment at a time. Pull-request
environments are copies of their base environment, so the seeding start
command now lives on `pr-preview-base-env`, a base kept only for that. It is
written so that a branch without `scripts/seed_images.py` falls back to the
Procfile's uvicorn line:

```sh
sh -c 'if [ -f scripts/seed_images.py ]; then exec python scripts/seed_images.py start; else exec uvicorn main:app --host 0.0.0.0 --port "$PORT" --proxy-headers --forwarded-allow-ips="*"; fi'
```

In `pr-preview-base-env` itself the seeder copies nothing (only environments
named `<name>-pr-<n>` are seeded) and then runs the Procfile command.
`staging-dev` and production never run the seeder.

## Applying it

Before the first plan:

1. In the project's settings, make `pr-preview-base-env` the base environment
   for pull-request environments, if it is not already.
2. Set `SEED_ARCHIVE_URL` on the `ArtazzenDotCom` service in
   `pr-preview-base-env` to the link from `python scripts/seed_images.py link`.
   Leave it unsealed: sealed variables are not copied into pull-request
   environments.
3. Check the secret values on `pr-preview-base-env` (`ADMIN_PASSWORD`,
   `MY_OPENAI_API_KEY`). Every pull-request environment copies them and runs
   that branch's code with them, so they should be preview values (a shared
   test admin password, a limited or unset OpenAI key), not production's. The
   seven names this file leaves off the preview base (bucket keys,
   `OPENAI_API_KEY`, `OPENAI_IMAGE_METADATA_TEMPERATURE`) must also be absent
   from it before the first plan, because a plan rejects a variable the file
   does not declare. `railway variables` lists what is there; they were
   absent on 2026-12-16. This file does not set or copy any value:
   `preserve()` keeps whatever the environment already holds.

Then, from the repository root, with the Railway CLI logged in. The pinned
SDK needs Railway CLI 5.42.1 or newer, because the IaC engine now ships in the
CLI; an older CLI stops at `plan` with "This version of railway/iac requires
Railway CLI 5.42.1 or newer". Check first and upgrade if it is older
(`railway upgrade`, or reinstall the CLI the way you installed it). The SDK
also needs Node.js 22 or newer (its `engines` field), so check that too:

```bash
railway --version              # must be 5.42.1 or newer
node --version                 # must be v22 or newer
npm ci --prefix .railway       # the IaC SDK (railway 3.17.0), only for plan/apply
railway link                   # ArtazZen.com / pr-preview-base-env / ArtazzenDotCom
railway config migrate status  # expected to list no service (railway.json was auto-detected)
railway config plan            # review: see "What plan should show"
railway config apply
```

If `migrate status` does list `ArtazzenDotCom`, run
`railway config migrate cutover --service ArtazzenDotCom` first (reversible
with `railway config migrate undo`).

### What plan should show

- On `pr-preview-base-env`: the start command above added, and the ownership
  claim for the `ArtazzenDotCom` partial. Nothing about the source, domains,
  volume or variable values.
- On `staging-dev` and `production` (optional; link each the same way): no
  setting changes, only the ownership claim.

Stop and do not apply if the plan removes or changes anything else.

Apply `pr-preview-base-env` before the pull request that deletes
`railway.json` is merged. Otherwise previews opened between the merge and the
apply start without the seeder. Without `SEED_ARCHIVE_URL` a preview logs
`Seed skipped: SEED_ARCHIVE_URL is not set.` and starts empty.

After applying, read the `pr-preview-base-env` service settings back and check
the start command. Then open or redeploy a preview and look for `Seeded ...`
or `Seed found nothing` in its deploy log.
