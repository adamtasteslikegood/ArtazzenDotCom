# TODOs

## Open

- **Apply `.railway/railway.ts` to `staging-dev`, then production.** High,
  infrastructure. `railway.json` is replaced by Railway Infrastructure as Code
  (way (b) of the earlier plan: the seeding start command moves to
  `staging-dev`, which previews copy, with a Procfile fallback). Railway never
  reads `.railway/` on deploy, so nothing changes until `railway config plan`
  and `railway config apply` are run by hand. Apply `staging-dev` before the
  change that deletes `railway.json` is merged, or previews opened in between
  start empty. Steps and what the plan should show are in `.railway/README.md`.
  `SEED_ARCHIVE_URL` is not set on `staging-dev` (checked 2026-11-30), so
  previews seed nothing until it is.

- **Move originals to Cloudflare R2 or use Cloudflare Image Transformations.**
  Trigger: web egress from Railway above 10 GB/month after the image caching
  and thumbnail work. Until then pre-generated WebP derivatives and edge
  caching are enough. See the 2026-10-09 engineering review (decision D7).
- **Replace the placeholder copy on `/join`.** High, content. Four benefit
  lines and the terms line still carry bracketed drafts (`[price]`,
  `[Members-only updates]`, and so on) in `templates/join.html`. Needs the
  real benefits, price and early-access terms before the page is promoted.
  From the 2026-11-22 design QA.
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
