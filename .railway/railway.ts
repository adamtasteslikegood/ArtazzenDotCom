import { defineRailway, preserve, project, service, type VariableValue } from 'railway/iac';

// Railway Infrastructure as Code for the gallery service (replaces railway.json).
// Railway never reads this file during a deploy: nothing here changes until
// someone runs `railway config plan` and `railway config apply` (see README.md
// in this directory). Apply it to one environment at a time.

// This file manages only the gallery service. The upscaler service in the same
// project is left to the dashboard. A partial keeps `config apply` from
// deleting resources this file does not declare.
// See https://docs.railway.com/infrastructure-as-code#multi-repo-projects
export const partial = 'ArtazzenDotCom';

// Pull-request environments are copies of staging-dev, so staging-dev's start
// command is how previews seed their empty image volume. `seed_images.py start`
// copies nothing outside an environment named `<name>-pr-<n>` and then runs
// the Procfile's web command, so staging-dev itself starts as before. A branch
// cut before the script existed starts from the Procfile line directly.
// Production keeps no start command of its own and starts from the Procfile.
const SEEDING_START_COMMAND =
  'sh -c \'if [ -f scripts/seed_images.py ]; then exec python scripts/seed_images.py start; ' +
  'else exec uvicorn main:app --host 0.0.0.0 --port "$PORT" --proxy-headers --forwarded-allow-ips="*"; fi\'';

export default defineRailway((ctx) => {
  const isProduction = ctx.isEnvironment('production');
  const isStaging = ctx.isEnvironment('staging-dev');

  // The values live in Railway. preserve() declares each variable so
  // `config plan` keeps its value instead of rejecting it as undeclared.
  // Add a variable here before you set it in the dashboard.
  const env: Record<string, VariableValue> = {
    ADMIN_PASSWORD: preserve(),
    ADMIN_USERNAME: preserve(),
    AI_METADATA_ENABLED: preserve(),
    AWS_ACCESS_KEY_ID: preserve(),
    AWS_DEFAULT_REGION: preserve(),
    AWS_ENDPOINT_URL: preserve(),
    AWS_SECRET_ACCESS_KEY: preserve(),
    IMAGES_DIR: preserve(),
    MY_OPENAI_API_KEY: preserve(),
    OPENAI_API_KEY: preserve(),
    OPENAI_IMAGE_METADATA_MAX_TOKENS: preserve(),
    OPENAI_IMAGE_METADATA_TEMPERATURE: preserve(),
    OPENAI_TIMEOUT_SECONDS: preserve(),
    S3_BUCKET_NAME: preserve(),
  };
  if (isStaging) {
    // The read-only seed link previews download from (BRANCHING_STRATEGY.md,
    // "Seeding preview images"). Set it on staging-dev before the first plan;
    // previews copy it. Never set it in production.
    env.SEED_ARCHIVE_URL = preserve();
  }
  if (isProduction) {
    // Set only in production (as of 2026-11-30).
    env.CLOUDFLARE_API_TOKEN = preserve();
    env.CLOUDFLARE_ZONE_ID = preserve();
    env.UPSCALER_URL = preserve();
  }

  // Source repo and branch, domains, the /data/images volume, region and
  // replicas are left out on purpose: they differ per environment and stay as
  // they are in the dashboard.
  const gallery = service('ArtazzenDotCom', {
    build: { builder: 'RAILPACK', buildEnvironment: 'V3' },
    ...(isStaging ? { deploy: { startCommand: SEEDING_START_COMMAND } } : {}),
    env,
  });

  return project('ArtazZen.com', {
    resources: [gallery],
  });
});
