import assert from "node:assert/strict";
import test from "node:test";
import config, { partial } from "./railway.ts";

// Evaluate the actual SDK graph without Railway credentials or a network call.
const graph = (name) => config({ isEnvironment: (value) => value === name });

for (const name of ["pr-preview-base-env", "staging-dev", "production"]) {
  test(`${name}: keep the gallery volume and isolate preview settings`, () => {
    const { resources } = graph(name);
    assert.equal(partial, "ArtazzenDotCom");
    assert.equal(resources.length, 2);
    const gallery = resources.find((r) => r.name === "ArtazzenDotCom");
    const volume = resources.find((r) => r.name === "artazzendotcom-volume");
    assert.equal(gallery.tracing.enabled, true);
    const mount = gallery.volumeAttachments[volume.name];
    assert.equal(mount.volume, volume.address);
    assert.equal(mount.mountPath, "/data/images");
    assert.equal(volume.config.sizeMB, 5000);
    assert.equal(volume.config.region, "us-east4-eqdc4a");

    const vars = gallery.variables;
    if (name === "pr-preview-base-env") {
      assert.match(
        gallery.deploy.startCommand,
        /python scripts\/seed_images\.py start/,
      );
      assert.equal(vars.SEED_ARCHIVE_URL.type, "preserve");
      assert.equal(vars.MY_OPENAI_API_KEY.type, "preserve");
      assert.equal(vars.OPENAI_API_KEY, undefined);
      assert.deepEqual(Object.keys(vars).sort(), [
        "ADMIN_PASSWORD",
        "ADMIN_USERNAME",
        "AI_METADATA_ENABLED",
        "IMAGES_DIR",
        "MY_OPENAI_API_KEY",
        "OPENAI_IMAGE_METADATA_MAX_TOKENS",
        "OPENAI_TIMEOUT_SECONDS",
        "SEED_ARCHIVE_URL",
      ]);
    } else {
      assert.equal(gallery.deploy?.startCommand, undefined);
      assert.equal(vars.SEED_ARCHIVE_URL, undefined);
      assert.equal(vars.AWS_SECRET_ACCESS_KEY.type, "preserve");
      assert.equal(vars.OPENAI_IMAGE_METADATA_TEMPERATURE.type, "preserve");
      assert.equal(vars.MY_OPENAI_API_KEY.type, "preserve");
      assert.equal("CLOUDFLARE_API_TOKEN" in vars, name === "production");
    }
  });
}

test("do not manage individual PR environments", () => {
  assert.throws(() => graph("ArtazzenDotCom-pr-123"), /not a PR/);
});
