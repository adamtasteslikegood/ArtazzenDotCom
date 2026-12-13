# Plan: stop serving full-size originals, then tighten AI-crawler rules

> Status: **draft for review**. The decisions in [Decisions](#decisions) come first; no task starts until they are made.
> Date: 2026-12-13 | Branch: `docs/originals-and-ai-crawler-plan` | Evidence: `docs/investigations/2026-12-railway-memory.md` (PR #303)

**Goal:** The public site serves only resized copies of each artwork. Full-size originals are reachable only through the authenticated admin. Cloudflare's AI-crawler controls then enforce what `robots.txt` already declares.

**Why now:** On 2026-12-12 a crawler read the sitemap and downloaded every original (about 98 MB). Production memory rose by the same amount and stayed there, most likely as page cache. PR #303 moved the sitemap to the 1600 px WebP. Originals are still public at `/images/<name>` and linked from every artwork page.

**Relation to the zen-stack roadmap:** the [on-upload pipeline and agentic gateway plan](https://claude.ai/artifact/CnKsD5GRem2wP43nRRzsBN) puts "stop serving full-resolution originals" in phase 4, behind the x402 licence endpoint. This plan pulls that one row forward on its own. Nothing in phase 4 depends on originals staying public, and selling the original later needs them private anyway. It also finishes the remaining half of issue #261 (the `Content-Signal` response header) and the phase 4 row "AI Crawl Control rules in Cloudflare".

---

## Where things stand (2026-12-13)

### Every place an original is exposed

| #   | Where                                                                                         | What a visitor or crawler gets                                          |
| --- | --------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------- |
| 1   | `og:image`, `twitter:image`, JSON-LD `image` (`app/routes_public.py:217`, `media.public_url`) | The original. Chosen on purpose: some link-preview crawlers reject WebP |
| 2   | Artwork image link `href` (`templates/artwork_detail.html:25`)                                | The original, opened in a new tab                                       |
| 3   | Zoom dialog `data-full` and its "full size" script (`artwork_detail.html:79`, `:113–150`)     | The original, fetched when the visitor asks for full size               |
| 4   | `media.add_urls` and `media.derivative_url` fallbacks                                         | The original wherever a WebP has not been built yet                     |
| 5   | `/images/v<token>/<name>` and `/images/<name>` (`media.PublicImageFiles`)                     | Any approved original, to anyone who knows or guesses the name          |
| 6   | Sitemap `<image:image>`                                                                       | Fixed in PR #303 (1600 px WebP; original only until that is built)      |

Admin pages use `/admin/image/{name}` behind Basic Auth (`media.admin_url`). The one admin fallback to a public URL is `reviewAddedFiles.html:415` (`item.thumb_url || item.url`).

Sizes: derivatives are 480, 1600 and 2560 px WebP. The 2560 px copy is built only when the source is wider than 1600 px, so for smaller sources the 1600 px copy is already the full image.

### Cloudflare zone `artazzen.com` (Free plan)

| Setting                                        | Now                                     | Meaning                                                                                                          |
| ---------------------------------------------- | --------------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| Managed `robots.txt` (`is_robots_txt_managed`) | on                                      | Prepends `Content-Signal: search=yes,ai-train=no,use=reference` and `Disallow: /` for about 30 training crawlers |
| AI training (`ai_training`)                    | `disallow`                              | `robots.txt` only. A crawler that ignores it is not stopped                                                      |
| Block AI bots (`ai_bots_protection`)           | `disabled`                              | The enforcing toggle is off                                                                                      |
| AI search (`ai_search`)                        | `disabled`                              | No `robots.txt` policy for AI search bots, so no `ai-input` signal is sent                                       |
| AI assistants and agents (`ai_user`)           | `only_on_ad_pages`                      | The site shows no ads, so in effect not blocked                                                                  |
| Personal AI agents (`ai_agents`)               | all `disabled`                          | Not blocked                                                                                                      |
| AI Labyrinth (`crawler_protection`)            | `disabled`                              | No link maze for crawlers that ignore the rules                                                                  |
| Bot Fight Mode (`fight_mode`)                  | on                                      | Challenges detected bots site-wide                                                                               |
| Rate limiting rules                            | 1 of 1 used ("Leaked credential check") | The Free plan allows one rule, so a new one replaces it                                                          |
| Custom WAF rules, Cache Rules                  | none                                    | Free allows custom rules and 10 Cache Rules                                                                      |
| Image transformations                          | off                                     |                                                                                                                  |

The app's own `robots.txt` (after Cloudflare's block) allows everything except `/admin`. No response sends a `Content-Signal` header. `meta-webindexer`, the crawler of 2026-12-12, is not in Cloudflare's training list, and on the Free plan crawlers are identified by user agent only.

---

## Decisions

Your calls, with my suggestion in brackets.

1. **What replaces "full size" for visitors.** (The 2560 px WebP where it exists, else the 1600 px copy. The zoom link and the dialog's full-size step point there.)
2. **Social preview image.** WebP previews work on Facebook, X, Slack and Discord, but LinkedIn's preview guidance lists only JPG, PNG and GIF. (Add a 1200 px JPEG derivative used only for `og:image`, `twitter:image` and JSON-LD.)
3. **Cutover switch.** (An environment variable, `PUBLIC_ORIGINALS`, default on until the backfill check passes, then off. Remove it one release later.)
4. **What a page shows when a derivative is missing after cutover.** (A neutral placeholder, and queue the image for intake. Never the original.)
5. **Content-Signal values.** Cloudflare currently sends `search=yes, ai-train=no, use=reference` with no `ai-input`. The roadmap suggested search yes, AI answers yes, training no. (Keep Cloudflare's line and add `ai-input=yes`. Send the same values as a response header from the app, issue #261.)
6. **Enforcement in Cloudflare.** (Training: block, not just disallow. Agents and AI assistants: allow. AI search: allow. Leave AI Labyrinth off until block-mode logs show crawlers ignoring the rules.)
7. **`meta-webindexer` and other link-preview crawlers.** (Allow. After cutover they get resized copies only.)
8. **The one rate-limiting rule.** It now runs "Leaked credential check". The site has no password form except admin Basic Auth. (Keep it. After cutover, `/images` serves small files and needs no rate limit.)
9. **Cloudflare image transformations instead of in-app WebP.** They would replace `ensure_derivatives`, but the resizer needs to fetch the original from the origin, which conflicts with decision 3 unless the origin serves originals only to Cloudflare. (Out of scope here. Revisit with the SQLite/journal work in `docs/backend-refactor-roadmap.md`.)

---

## Tasks

Each part is one pull request to `dev` and leaves the site releasable. Part B waits for Part A to reach production.

### Part A — the app serves no public originals

**Files:** `app/config.py`, `app/media.py`, `app/routes_public.py`, `app/seo.py`, `templates/artwork_detail.html`, `templates/reviewAddedFiles.html`, `tests/test_main.py`, `CHANGELOG.md`, `CLAUDE.md` (then regenerate `AGENTS.md`)

- [ ] **A1. Social-card JPEG.** Add a 1200 px JPEG to `ensure_derivatives` (never upscaled) and a `social_url` from `media.add_urls`. Use it for `og:image`, `twitter:image` and JSON-LD `image`. Tests: the artwork page's three image fields end in `.jpg` under `/.derived/`.
- [ ] **A2. Backfill check.** Add `python manage_sidecars.py derivatives --check` (or an admin JSON endpoint) that lists approved images missing any derivative they should have. Run it in production and backfill through `POST /admin/reconcile` until it reports none. This is the gate for A5.
- [ ] **A3. Largest copy for "full size".** Add `media.largest_url(filename)` (2560 if built, else 1600). Point the image link `href` and the dialog's `data-full` at it. Keep the dialog script; only its source changes.
- [ ] **A4. No original fallbacks on public pages.** `add_urls` and `derivative_url` return the placeholder (decision 4) instead of the original when `PUBLIC_ORIGINALS` is off, and the miss is queued for intake. The admin review card uses `admin_url` instead of `item.url`.
- [ ] **A5. Close `/images` to originals.** With `PUBLIC_ORIGINALS` off, `PublicImageFiles` answers 404 with `no-store` for anything outside `.derived/`, as it already does for pending images. Purge the originals' cache tags once at cutover.
- [ ] **A6. `Content-Signal` header.** Send the decision 5 values on HTML responses (middleware in `app/security.py`). Closes #261.
- [ ] **A7. Docs.** Update the CLAUDE.md "Image delivery" and "SEO metadata" paragraphs and the route table, and add a changelog entry with the rollout order.

Verification: `pytest`, then on staging with `PUBLIC_ORIGINALS=false`: no artwork page HTML contains an original's URL (`curl` every sitemap page and grep), `/images/<original>` is 404, link previews render (Facebook Sharing Debugger, a LinkedIn post preview, an X card).

Rollout: deploy with `PUBLIC_ORIGINALS=true`, run A2 until clean, set it to `false`, purge, watch for a week.

### Part B — Cloudflare enforces the policy (dashboard or API, no code)

- [ ] **B1. AI Crawl Control.** Apply decision 6: `ai_bots_protection=block` (training), `ai_search` and `ai_user` allowed, `ai_agents` unchanged. Record the before and after values in this file.
- [ ] **B2. Content signals.** Apply decision 5 so the managed `robots.txt` line and the app's header agree.
- [ ] **B3. One custom rule for stragglers.** If logs after A5 still show non-verified bots requesting `/images/` paths outside `.derived/`, block that pattern (`not cf.client.bot and starts_with(http.request.uri.path, "/images/") and not http.request.uri.path contains "/.derived/"`). Skip it if the 404s are rare.
- [ ] **B4. Check caching.** Confirm `cf-cache-status: HIT` on versioned `/.derived/` URLs. JPEG and WebP are cached by default, and the app already sends `immutable`, so no Cache Rule should be needed. Add one only if this check fails.

Verification: `curl -A GPTBot https://artazzen.com/` is blocked, `curl -A Googlebot` is not (verified-bot rules aside), and AI Crawl Control's dashboard shows the expected allowed and blocked counts after a few days.

### Part C — measure

- [ ] **C1.** One week after A5: compare memory, CPU and egress with the baselines in `docs/investigations/2026-12-railway-memory.md`, and close that investigation.
- [ ] **C2.** Count requests to `/images/` outside `.derived/` (should be about zero) and crawler requests by user agent (RailQL `http` source).

---

## Issues to file

| Title                                                                       | Covers    |
| --------------------------------------------------------------------------- | --------- |
| Serve a 1200 px JPEG social card instead of the original for previews       | A1        |
| Stop serving full-size originals publicly (`PUBLIC_ORIGINALS` cutover)      | A2–A5, A7 |
| Enforce AI-crawler policy in Cloudflare (AI Crawl Control, content signals) | B1–B4     |

#261 (Content-Signal) gets A6. #264 (sitemap image entries) is closed; PR #303 changed its URLs to WebP.

## Risks

- A derivative that failed to build becomes a placeholder on a public page after cutover. A2's gate and A4's queueing cover this; the admin review page shows the miss.
- Old links to originals (shared on social media, indexed by image search) start returning 404. Image search re-indexes from the sitemap's WebP entries; social posts keep their cached preview image.
- The Free plan detects AI crawlers by user agent only, so a crawler that lies about its user agent is not caught by B1. Hiding originals (Part A) is what limits what such a crawler can take.
- Bot Fight Mode is already on and can challenge good automated clients. Nothing here changes it, but it should be in mind when reading B1's logs.
