# TODOs

## Open

- **Apply `.railway/railway.ts` to `pr-preview-base-env` before 2027-01-01.**
  High, infrastructure. `railway.json` is replaced by Railway Infrastructure as
  Code: the seeding start command moves to `pr-preview-base-env`, the base
  environment that previews copy, with a Procfile fallback. Railway never
  reads `.railway/` on deploy, so nothing changes until `railway config plan`
  and `railway config apply` are run by hand. Apply it before the change that
  deletes `railway.json` is merged, or previews opened in between start
  without seeding. Steps and what the plan should show are in
  `.railway/README.md`. As of 2026-12-16 `pr-preview-base-env` has an
  unsealed `SEED_ARCHIVE_URL` and no bucket keys, but no start command yet.
  Require a new preview with a nonzero seed count and the expected artwork
  before merging.

- **Move originals to Cloudflare R2 or use Cloudflare Image Transformations.**
  Trigger: web egress from Railway above 10 GB/month after the image caching
  and thumbnail work. Until then pre-generated WebP derivatives and edge
  caching are enough. See the 2026-10-09 engineering review (decision D7).
- **Make breadcrumb links easier to tap on a phone.** Medium, interaction.
  They are 18px tall; DESIGN.md asks for 44px touch targets. Taller links
  make a wrapped three-line trail much taller, so the layout needs a decision.
- **Link the title under each grid thumbnail to the artwork, and mark it up
  as a heading.** Medium, interaction. Only the image is a link today, and
  the titles are `<p>` elements, so they are missing from heading navigation.
- **Give the artwork page image `width` and `height`.** Polish, performance.
  Without them the details below the image can shift on a phone as it loads.
- **Theme the keyboard focus ring.** Polish. It is the browser default.

## Completed

- **Replaced `railway.json` with `.railway/railway.ts`** (2026-11-30). Railway's
  docs give 2027-01-01 as the hard cutoff for Config as Code; the date this file
  used to give was 2026-12-01.
- **Replace the placeholder copy on `/join`.** Done on 2026-12-06: the
  bracketed drafts in `templates/join.html` were replaced with the membership
  copy, and a test fails if a bracketed placeholder comes back.
