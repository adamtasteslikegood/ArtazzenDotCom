# Railway: seed a new PR preview

**A bucket is not a mounted volume.** Trusted workstations publish one shared archive. Each new PR downloads it into its own volume. The base supplies settings, not files.

```text
Trusted computer: preview-safe folder (e.g. test_data/images/)
  └─ ./scripts/manage-seed.sh publish --yes
     → staging-dev / storage bucket / seed/images.tar  (one object, HTTPS)
       └─ read-only link → pr-preview-base-env / ArtazzenDotCom / SEED_ARCHIVE_URL
          └─ inherited by a NEW PR → python scripts/seed_images.py start
             → that PR's own volume mounted at /data/images → Procfile web command
```

Do not populate a base volume, copy production artwork, or attach a bucket to the gallery. Even if several environments show the same bucket label, use the **staging-dev** bucket for this workflow. Nothing reads the staging service's image volume.

## 1. Prepare the base before selecting it

In **ArtazZen.com → pr-preview-base-env → ArtazzenDotCom → Variables** check the following. Branch code can read inherited values. Check shared references as well as literal values.

| Setting                                                                                                  | Preview base                               | Production                                            |
| -------------------------------------------------------------------------------------------------------- | ------------------------------------------ | ----------------------------------------------------- |
| `IMAGES_DIR`                                                                                             | `/data/images`, matching the volume mount  | `/data/images`, existing production volume            |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD`                                                                       | `admin` and a unique preview-only password | Keep separate production credentials                  |
| `AI_METADATA_ENABLED`                                                                                    | `true` for AI tests, `false` otherwise     | Keep current policy                                   |
| `SEED_ARCHIVE_URL`                                                                                       | Unsealed link from step 2                  | **Unset**                                             |
| `SEED_S3_*`                                                                                              | **Unset**                                  | **Unset**                                             |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION`, `AWS_ENDPOINT_URL`, `S3_BUCKET_NAME` | Remove from the gallery service            | Leave existing settings alone; not needed for seeding |
| `MY_OPENAI_API_KEY`                                                                                      | Dedicated preview key only, or unset       | Keep existing production AI settings                  |
| `OPENAI_API_KEY`, `My_OpenAI_APIKey`                                                                     | Unset                                      | Leave existing settings alone                         |
| `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ZONE_ID`, `UPSCALER_URL`                                             | Unset                                      | Keep existing production settings                     |

**AI testing:** Only give the base an unsealed `MY_OPENAI_API_KEY` if every PR that inherits it is trusted. Use a dedicated key such as `artazzen_pr_preview`, separate from `artazzen_dev` and production. Restrict permissions and use a separate OpenAI project for independent usage and rate limits. If untrusted branches can run, leave the base key unset and add it only to a trusted preview. Never share the key in a PR or log.

`AI_METADATA_ENABLED` is an app default, not access control. Saved admin settings override defaults, and branch code can use an inherited key directly. Revoke the key in OpenAI to cut off access across existing previews. Leave `OPENAI_IMAGE_METADATA_TEMPERATURE` unset on the preview base (default `0.6`, omitted for reasoning models).

Before planning, check the base in the dashboard for undeclared names, especially `AWS_*`, `S3_BUCKET_NAME`, `OPENAI_API_KEY` and `OPENAI_IMAGE_METADATA_TEMPERATURE`. The config declares seven common variable names plus `SEED_ARCHIVE_URL` for the preview base (8 total), 14 names for staging and 17 for production. No production changes are required. The token limit and timeout can stay. Leave `PORT` to Railway. Never put bucket credentials on the gallery to seed it. Check existing previews separately: switching the base does not scrub old environments. If a production key reached PR code, rotate it at the provider and update the legitimate consumers.

## 2. Update the shared archive or renew the link

Run from the repository root **on a trusted computer**, never in a Railway container. Follow [Managing PR preview artwork](../Readme.md#managing-pr-preview-artwork) for dependencies and Railway login. Use only approved test artwork whose originals and metadata anyone with the link may download.

```bash
./scripts/manage-seed.sh download      # into an empty folder; keep the adjacent ETag
# Edit test_data/images/ and review the artwork and metadata.
./scripts/manage-seed.sh publish       # validate and review the file list
./scripts/manage-seed.sh publish --yes # replace only the downloaded revision
```

If the remote revision changed, download to a new folder and reconcile as described in the linked guide. Do not fall back to `push`. Existing links still read the replacement archive. To renew access without uploading, use `./scripts/manage-seed.sh renew | pbcopy` on macOS (or pipe to a secure clipboard elsewhere).

### Initial creation only

Only if you have confirmed that `seed/images.tar` does not exist, use the legacy `push` command once. It overwrites unconditionally and does not validate artwork. Coordinate with other operators and check every path in the dry run: the legacy packer includes unrelated regular files too.

```bash
source .venv/bin/activate
./scripts/manage-seed.sh validate --dir test_data/images
python scripts/seed_images.py push test_data/images --dry-run
```

Open **staging-dev → storage bucket → Credentials**. Export these variables only in a private Bash shell:

```bash
bash
read -rp 'Endpoint (https://...): ' SEED_S3_ENDPOINT
read -rp 'S3 bucket name (not display name): ' SEED_S3_BUCKET
read -rsp 'Access key ID: ' SEED_S3_ACCESS_KEY_ID; echo
read -rsp 'Secret access key: ' SEED_S3_SECRET_ACCESS_KEY; echo
export SEED_S3_ENDPOINT SEED_S3_BUCKET SEED_S3_ACCESS_KEY_ID SEED_S3_SECRET_ACCESS_KEY
unset SEED_S3_KEY SEED_S3_REGION  # defaults: seed/images.tar and auto
```

After reviewing the dry run, create the archive and copy the link privately:

```bash
python scripts/seed_images.py push test_data/images | pbcopy
exit
```

### Set the initial or renewed link

Check for the expiry message on stderr before pasting. Set **only `SEED_ARCHIVE_URL`** on the base gallery service to that URL, **unsealed**. Save/deploy the settings. The link expires after at most 90 days. Never post it in chat, GitHub or logs.

## 3. Plan and apply only the preview base

`railway.ts` replaces `railway.json`. A merge does **not** apply IaC. The `ArtazzenDotCom` partial declares Railpack V3, gallery tracing, its existing `artazzendotcom-volume` (5000 MB, `us-east4-eqdc4a`, `/data/images`) and managed variables. It does not manage the upscaler or buckets. Omitting the volume attachment can detach it. `preserve()` retains a value already in Railway; it neither creates a missing secret nor validates it. Undeclared variables can be **deleted** by an apply.

Use Node.js 24 (the pinned Railway SDK requires Node 22+, tests use native TypeScript support) and Railway CLI 5.63.0+ for tracing (the SDK alone requires 5.42.1+). These steps were checked with CLI 5.81.1. From the repo root, logged into Railway:

```bash
node --version     # use v24+ for the tests; the SDK requires v22+
railway --version  # v5.63.0+ for tracing
npm ci --prefix .railway --ignore-scripts
node --test .railway/railway.test.mjs
railway link --project ArtazZen.com --environment pr-preview-base-env --service ArtazzenDotCom
railway status
railway config migrate status
railway config plan
```

Confirm the exact project, environment and service. If migration status still lists the service, stop and review its legacy Config File setting before any cutover. Do not apply against staging, production or a PR. After step 1, expect only the base start command (and possibly a partial ownership claim). **Stop on any deletion, volume or tracing change, unexpected variable change or other service.** Do not force a destructive plan. Correct the dashboard/config discrepancy first and re-plan.

Only after approval, run `railway config apply` against that same base. Read back the gallery's start command and mount. The command runs `python scripts/seed_images.py start` or falls back to the Procfile's uvicorn line on older branches without the script. The base itself should log `Seed skipped: not a pull-request environment.` Staging and production keep the Procfile.

## 4. Verify before merging

Select `pr-preview-base-env` as the project's PR environment base **after** checking credentials and the applied command. Open a fresh trusted PR containing the migration (no root `railway.json` override). An old PR redeploy does not prove new inheritance.

- Verify its own `/data/images` mount, inherited start command and unsealed seed link. Check for no AWS credentials, Cloudflare tokens or generic `OPENAI_API_KEY`. If AI is enabled, verify one test request appears under the preview key in OpenAI usage. Never print keys or the URL.
- Require `Seeded /data/images: N files copied, ...` with `N > 0` on the first start and an expected approved artwork in the gallery. A green deploy alone proves nothing: failed or skipped seeding still starts the app. A 403 can mean an expired link.
- Redeploy that preview: existing files should be skipped. Images without sidecars are not restored. Empty app-created registries may be replaced only on a volume without artwork.

## Optional: repair one running preview

Run these alternatives locally with the Railway CLI. Replace the example environment with the actual non-production target. Neither command publishes a bucket object or configures future previews.

```bash
# Remote service downloads its own SEED_ARCHIVE_URL; keeps existing files.
bash scripts/seed-env-images.sh --from-archive ArtazzenDotCom-pr-123

# OR local folder → SSH → that service's /data/images; overwrites same names.
bash scripts/seed-env-images.sh ArtazzenDotCom-pr-123 test_data/images
```

After a manual copy, use **Discover files** in that preview's admin dashboard to rebuild missing derivatives. Both modes refuse production.
