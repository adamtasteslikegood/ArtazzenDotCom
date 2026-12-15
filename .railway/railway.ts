import { defineRailway, preserve, project, service, volume, type VariableValue } from 'railway/iac';

// Railway Infrastructure as Code for the gallery service (replaces railway.json).
// Railway never reads this file during a deploy: nothing here changes until
// someone runs `railway config plan` and `railway config apply` (see README.md
// in this directory). Apply it to one environment at a time.

// This partial manages the gallery and its volume, not the upscaler or
// buckets. Fields of a managed resource can still be removed by omission.
// See https://docs.railway.com/infrastructure-as-code#multi-repo-projects
export const partial = 'ArtazzenDotCom';

// Pull-request environments are copies of pr-preview-base-env, a base
// environment kept only for that, so its start command is how previews seed
// their empty image volume. `seed_images.py start` copies nothing outside an
// environment named `<name>-pr-<n>` and then runs the Procfile's web command,
// so the base itself starts the app as usual. A branch cut before the script
// existed starts from the Procfile line directly. staging-dev and production
// keep no start command of their own and start from the Procfile.
const SEEDING_START_COMMAND =
  'sh -c \'if [ -f scripts/seed_images.py ]; then exec python scripts/seed_images.py start; ' +
  'else exec uvicorn main:app --host 0.0.0.0 --port "$PORT" --proxy-headers --forwarded-allow-ips="*"; fi\'';

export default defineRailway((ctx) => {
  const isProduction = ctx.isEnvironment('production');
  const isPreviewBase = ctx.isEnvironment('pr-preview-base-env');
  const isStaging = ctx.isEnvironment('staging-dev');
  if (!isProduction && !isPreviewBase && !isStaging) {
    throw new Error('Target production, staging-dev or pr-preview-base-env, not a PR.');
  }

  // preserve() keeps a live value, not a default. In managed mode, omitting
  // a live variable can plan its deletion. Review every plan before applying.
  const env: Record<string, VariableValue> = {
    ADMIN_PASSWORD: preserve(),
    ADMIN_USERNAME: preserve(),
    AI_METADATA_ENABLED: preserve(),
    IMAGES_DIR: preserve(),
    OPENAI_IMAGE_METADATA_MAX_TOKENS: preserve(),
    OPENAI_IMAGE_METADATA_TEMPERATURE: preserve(),
    OPENAI_TIMEOUT_SECONDS: preserve(),
  };
  if (isPreviewBase) {
    // The read-only seed link previews download from (BRANCHING_STRATEGY.md,
    // "Seeding preview images"). Set it on pr-preview-base-env, unsealed,
    // before the first plan; previews copy it. Never set it in production.
    env.SEED_ARCHIVE_URL = preserve();
    // Trusted PRs only: the base must hold its own revocable preview key,
    // never a reference to the staging or production key.
    env.MY_OPENAI_API_KEY = preserve();
  } else {
    // Keep bucket credentials and the generic OpenAI key out of previews.
    env.AWS_ACCESS_KEY_ID = preserve();
    env.AWS_DEFAULT_REGION = preserve();
    env.AWS_ENDPOINT_URL = preserve();
    env.AWS_SECRET_ACCESS_KEY = preserve();
    env.S3_BUCKET_NAME = preserve();
    env.MY_OPENAI_API_KEY = preserve();
    env.OPENAI_API_KEY = preserve();
  }
  if (isProduction) {
    // Set only in production (as of 2026-11-30).
    env.CLOUDFLARE_API_TOKEN = preserve();
    env.CLOUDFLARE_ZONE_ID = preserve();
    env.UPSCALER_URL = preserve();
  }

  // Omitting the attachment would detach the existing gallery volume.
  // Use its Railway name, not a bucket or an environment-specific ID.
  // Keep the live size and region explicit: omitting them plans a reset.
  const images = volume('artazzendotcom-volume', {
    region: 'us-east4-eqdc4a',
    sizeMB: 5000,
  });
  const gallery = service('ArtazzenDotCom', {
    build: { builder: 'RAILPACK', buildEnvironment: 'V3' },
    volumeMounts: { '/data/images': images },
    ...(isPreviewBase ? { start: SEEDING_START_COMMAND } : {}),
    env,
  });

  return project('ArtazZen.com', {
    resources: [gallery, images],
  });
});
