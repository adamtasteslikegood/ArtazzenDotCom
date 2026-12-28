# Plan: stop serving full-size originals, then tighten AI-crawler rules

> Status: **draft for review**. Confirm the [decisions](#decisions) before rollout.
> Date: 2026-12-13 | Branch: `docs/originals-and-ai-crawler-plan` | Evidence: `docs/investigations/2026-12-railway-memory.md` (PR #303)
>
> Update 2026-12-14: PR #308 (`159b903`, `dev` only) implemented the delivery changes in A1 and A3–A5 and A2's first-frame stills and tests. The Part A checklist is historical; `derivatives --check`, `CONTENT_SIGNAL`, `purge-originals` and production cutover remain outstanding.
>
> Update 2026-12-16: the private-originals release (0.7.0) is in production, and the old edge copies were purged the same day. PR #328 implements A6 with the decision 5 values as the default when `CONTENT_SIGNAL` is unset; empty still sends neither. Progress is tracked in the [edge roadmap](../../edge-architecture-roadmap.md).
>
> Update 2026-12-19: 0.8.0 is in production with the decision 5 values. `ai_user` is now `disabled` (Allow), the agent half of decision 6. Training is still `disallow`, and AI Labyrinth reads `enabled` although decision 6 proposed leaving it off.

**Goal:** The public site serves only resized copies of each artwork. Full-size originals are reachable only through the authenticated admin. Cloudflare's AI-crawler controls then enforce what `robots.txt` already declares.

**Why now:** On 2026-12-12 a crawler read the sitemap and downloaded every original (about 98 MB). Production memory rose by the same amount and stayed there, most likely as page cache. PR #303 moved the sitemap to the 1600 px WebP. Originals are still public at `/images/<name>` and linked from every artwork page.

**Relation to the zen-stack roadmap:** the [on-upload pipeline and agentic gateway plan](https://claude.ai/artifact/CnKsD5GRem2wP43nRRzsBN) puts "stop serving full-resolution originals" in phase 4, behind the x402 licence endpoint. This plan pulls that one row forward on its own. Nothing in phase 4 depends on originals staying public, and selling the original later needs them private anyway. It also covers issue #261 (the app's `robots.txt` line and `Content-Signal` response header) and the phase 4 row "AI Crawl Control rules in Cloudflare".

---

## Where things stand (2026-12-13)

### Every place an original is exposed

| #   | Where                                                                                         | What a visitor or crawler gets                                          |
| --- | --------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------- |
| 1   | `og:image`, `twitter:image`, JSON-LD `image` (`app/routes_public.py:225`, `media.public_url`) | The original. Chosen on purpose: some link-preview crawlers reject WebP |
| 2   | Artwork image link `href` (`templates/artwork_detail.html:25`)                                | The original, opened in a new tab                                       |
| 3   | Zoom dialog `data-full` and its "full size" script (`artwork_detail.html:79`, `:113–150`)     | The original, fetched when the visitor asks for full size               |
| 4   | `media.add_urls` and `media.derivative_url` fallbacks                                         | The original wherever a WebP has not been built yet                     |
| 5   | `/images/v<token>/<name>` and `/images/<name>` (`media.PublicImageFiles`)                     | Any approved original, to anyone who knows or guesses the name          |
| 6   | Sitemap `<image:image>`                                                                       | PR #303 prefers the 1600 px WebP but still falls back to the original   |

Admin detail pages use `/admin/image/{name}` behind Basic Auth (`media.admin_url`). The dashboard routes `admin_home`, `review_added_files` and `/admin/api/new-files` still build approved rows through public `media.list_artworks`; their refresh script falls back through `item.thumb_url || item.url`. Part A must give those routes a dedicated admin URL projection before the public `url` fallback is removed.

Sizes: derivatives are 480, 1600 and 2560 px WebP. The 2560 px copy is built only when the source is wider than 1600 px, so for smaller sources the 1600 px copy is already the full image.

### Cloudflare zone `artazzen.com` (Free plan)

| Setting                                             | Now                                                   | Meaning                                                                                                                                                          |
| --------------------------------------------------- | ----------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Managed `robots.txt` (`is_robots_txt_managed`)      | on                                                    | Prepends `Content-Signal: search=yes,ai-train=no,use=reference` and `Disallow: /` for about 30 training crawlers                                                 |
| AI training (`ai_training`)                         | `disallow`                                            | `robots.txt` only with sync off; with sync on, also blocks Training at the edge except mixed Search/Training bots                                                |
| Bot Preference Sync (`bot_preference_sync_enabled`) | on (read 2026-12-16)                                  | With `ai_training=disallow`, also blocks Training crawlers at the edge, except mixed Search/Training bots                                                        |
| Block AI bots (`ai_bots_protection`)                | `disabled`                                            | The older single rule for all AI scrapers and crawlers is off                                                                                                    |
| AI search (`ai_search`)                             | `disabled`                                            | Cloudflare's managed block adds no AI-search directives; the app still publishes `ai-input=yes`                                                                  |
| AI assistants and agents (`ai_user`)                | `disabled` (set 2026-12-19)                           | Allowed. Until then `only_on_ad_pages` blocked nothing at the edge but added `Disallow: /` for about 15 assistant agents to `robots.txt`, against `ai-input=yes` |
| Personal AI agents (`ai_agents`)                    | all `disabled`                                        | Not blocked                                                                                                                                                      |
| AI Labyrinth (`crawler_protection`)                 | `enabled` (read 2026-12-19; `disabled` on 2026-12-13) | Link maze for crawlers that ignore the rules                                                                                                                     |
| Bot Fight Mode (`fight_mode`)                       | on                                                    | Challenges detected bots site-wide                                                                                                                               |
| Rate limiting rules                                 | 1 of 1 used ("Leaked credential check")               | The Free plan allows one rule, so a new one replaces it                                                                                                          |
| Custom WAF rules, Cache Rules                       | none                                                  | Free allows custom rules and 10 Cache Rules                                                                                                                      |
| Image transformations                               | off                                                   |                                                                                                                                                                  |

The app's own `robots.txt` (after Cloudflare's block) allows everything except `/admin` and, since 0.8.0, adds decision 5's `Content-Signal` line. Public responses outside `/admin` carry the same `Content-Signal` header. `meta-webindexer`, the crawler of 2026-12-12, is not in Cloudflare's training list, and on the Free plan crawlers are identified by user agent only.

---

## Decisions

Your calls, with my suggestion in brackets.

1. **What replaces "full size" for visitors.** (The 2560 px WebP where it exists, else the 1600 px copy. The zoom link and the dialog's full-size step point there.)
2. **Social preview image.** WebP previews work on Facebook, X, Slack and Discord, but LinkedIn's preview guidance lists only JPG, PNG and GIF. (Add a 1200 px JPEG derivative used only for `og:image`, `twitter:image` and JSON-LD.)
3. **Cutover switch.** (Private by default from the first release. Only the literal `PUBLIC_ORIGINALS=true` enables approved originals temporarily during backfill. Remove the compatibility code one release after cutover.)
4. **Missing derivative.** (Show a neutral static placeholder on pages, never queue work on reads. Omit missing images from the sitemap. Repair through intake, not visitors.)
5. **Content-Signal values.** (Set `CONTENT_SIGNAL=search=yes, ai-train=no, use=reference, ai-input=yes` to add AI answers to Cloudflare's current policy. Match the managed policy in B2.)
6. **Enforcement in Cloudflare.** (Training: block, not just disallow. Agents and AI assistants: allow. AI search: allow. Leave AI Labyrinth off until block-mode logs show crawlers ignoring the rules.)
7. **`meta-webindexer` and other link-preview crawlers.** (Allow. After cutover they get resized copies only.)
8. **The one rate-limiting rule.** It now runs "Leaked credential check". The site has no password form except admin Basic Auth. (Keep it. After cutover, `/images` serves small files and needs no rate limit.)
9. **Cloudflare image transformations instead of in-app WebP.** They would replace `ensure_derivatives`, but the resizer needs to fetch the original from the origin, which conflicts with decision 3 unless the origin serves originals only to Cloudflare. (Out of scope here. Revisit with the SQLite/journal work in `docs/backend-refactor-roadmap.md`.)
10. **Animated artwork.** (Use the first rendered frame for all public previews, including zoom and social cards. Motion stays admin-only. Get artist approval for the stills before cutover.)

---

## Tasks

Part A is an implementation PR to `dev`. Prepare C2 monitoring before cutover; Part B waits for Part A to reach production.

### Part A — the app serves no public originals

**Prerequisite:** PR #303 merged into `dev` at `702926b`. Require its `sitemap_xml` → `media.display_asset` path in the release (port it if absent). It still returns the original on a miss; A4 must remove that fallback.

**Files:** `app/config.py`, `app/media.py`, `app/routes_public.py`, `app/routes_admin.py`, `app/security.py`, `app/seo.py`, `manage_sidecars.py`, `templates/artwork_detail.html`, `templates/reviewAddedFiles.html`, `Static/artwork-placeholder.svg`, `tests/test_main.py`, `.env.example`, `CHANGELOG.md`, `CLAUDE.md` (then regenerate `AGENTS.md`).

- [ ] **A1. Build and serve the social JPEG.** Add `<filename>.1200.jpg` under `.derived/` (maximum width 1200 px, never upscale). In `artwork_detail`, replace the direct `media.public_url` call with the `social_url` from `media.add_urls` for `og:image`, `twitter:image` and JSON-LD `image`. Keep zoom separate (A3).
  - Apply EXIF orientation, convert color to sRGB, composite alpha (including palette transparency) onto Parchment (`#F9F7F2`) and save RGB with only a compatible sRGB profile. Preserve transparency in WebP. Build before shrinking to thumbnail size; write atomically under the derivative lock.
  - Key manifest entries by nominal width **and format** (e.g. `1200.jpg`), retaining actual width, file signature and the manifest's source signature. Rebuild old records on intake. Include JPEG in freshness checks, the early return, forced rebuilds and cleanup on failure, replacement or deletion.
  - Extend `_source_filename` and `PublicImageFiles._allowed` to accept only the existing WebP sizes and this exact JPEG suffix under `.derived/`. Require an approved source and fresh matching entry. Use `_derived_url` with the JPEG's version token, the source's cache tag and existing derivative cache rules.
  - Test oriented RGB, RGBA PNG, transparent WebP and palette transparency. Decode outputs with Pillow; assert JPEG/RGB, dimensions and expected background/blended pixels with lossy tolerance. All three metadata URLs must match and GET as `200 image/jpeg` with immutable caching and the correct tag. Test stale token → 308 to fresh URL; stale files, wrong format/width pairs and hidden or pending sources → 404/no-store.
- [ ] **A2. Inventory and backfill.** Add a read-only `python manage_sidecars.py derivatives --check`. Inventory approved animations separately. First-frame stills and their GIF/WebP tests are already in `dev` (#308); artist approval is still required.
  - Require fresh 480 and 1600 WebPs, 2560 WebP if oriented width exceeds 1600, and the social JPEG for every approved source. Report repairable missing/stale assets separately from unsupported or undecodable sources. Exit nonzero for either. Run authenticated `POST /admin/reconcile`, wait for intake, then recheck. Replace or explicitly withdraw unsupported works with the artist's approval; retries alone won't fix them. **No cutover until both counts are zero and stills are approved.**
- [ ] **A3. Largest copy for "full size".** Add `media.largest_url(filename)` (fresh 2560 WebP, else 1600, else placeholder). Point the artwork link and dialog's `data-full` at it, not the social card.
- [ ] **A4. Read-only public URLs.** Remove original URLs from `add_urls` (including `url`), `derivative_url` and public metadata even during backfill. Add a neutral `Static/artwork-placeholder.svg` and a versioned `placeholder_url` for missing grid, detail and zoom sources; omit unavailable image fields from social/structured metadata instead of pointing them at the SVG. Emit only a rate-limited warning or bounded counter. No enqueueing, generation or writes from request helpers.
  - On a missing/stale display WebP, have `display_asset` return no sitemap image URL or image timestamp. Keep the artwork page entry in `/sitemap.xml` but omit `<image:image>`; retain derivative-based `lastmod` when available. Keep the page-facing `thumb_url`, `display_url` and largest/zoom URL on the static placeholder, with an empty `srcset`, so templates never render an empty `src` or request the HTML document as an image. Update #303's fallback tests.
  - Keep `list_artworks` public-only. Add an admin projection for `admin_home`, `review_added_files` and `/admin/api/new-files` whose original and thumbnail fallbacks use authenticated `admin_url` values, and update the refresh script to consume those fields rather than a public `url`.
  - Repeat anonymous gallery, collection, detail and sitemap GETs with each required derivative removed. Assert no intake calls, queue changes or sidecar/derivative writes, no original links or empty image sources, and the expected placeholder/metadata omission. Verify the three authenticated admin views still fetch the original preview, then verify authenticated reconcile restores the public asset and links. Repairs belong to startup, committed admin mutations or explicit reconcile.
- [ ] **A5. Deny originals at the mount.** Before token redirects or file serving, reject non-derivative paths in `PublicImageFiles` unless compatibility is explicitly enabled. Test unset, empty, invalid and `false` → 404 with `Cache-Control: no-store` for bare, current and stale versioned original URLs (GET and HEAD). Only `true` permits approved originals; pending and hidden remain denied. Verify authenticated admin access still works.
- [ ] **A6. Configurable content signals (#261).** Read `CONTENT_SIGNAL` once in `app/config.py`. When nonblank, put the trimmed value under `User-agent: *` as `Content-Signal:` in the app's `robots.txt` and send that same header value via `app/security.py` on public HTML, artwork Markdown (`.md`) and all `/images/` responses. Exclude `/admin` and its subtree. Unset, empty or whitespace-only means omit both the app line and header.
  - Test a custom value and the omission cases at the origin: robots, home, approved detail, artwork Markdown, JPEG/WebP, image 304/404 and admin. There is no artwork Markdown route yet: exercise middleware with a test-only artwork `.md` route and require an integration check when it ships. Don't count a 404 as Markdown coverage.
- [ ] **A7. Docs.** Document both settings, update the CLAUDE.md image delivery, SEO and route sections, regenerate AGENTS.md and record the rollout order in the changelog.

#### Verification and cutover

1. Run `pytest`. Rehearse on staging with originals disabled. Crawl the public pages and check HTML, structured data and zoom targets for original URLs. Check social previews on Facebook, LinkedIn and X. After A2, parse `/sitemap.xml` against the approved inventory: require exactly one versioned 1600 WebP per approved artwork and GET every `<image:loc>` without redirects. Fail on omissions, originals, placeholders or anything other than a fresh `200 image/webp`.
2. In production explicitly set `PUBLIC_ORIGINALS=true` **only** for the compatibility deployment. Complete A2, pause artwork changes, repeat the inventory and sitemap checks and start C2 monitoring in observation mode. Capture known bare and versioned original URLs, including cached examples.
3. **Prevent refills before purging.** Temporarily block original paths at Cloudflare before cache lookup; verify the block on both URL forms and continued derivative access. Drain in-flight requests before purging. Add a strict operator command (`python manage_sidecars.py purge-originals`), not the best-effort `purge_public` helper. Build its purge set from every currently or historically public filename, including pending/hidden files, `.trash/` entries and names retained in deployment records or logs, not only the approved inventory. Batch every recoverable `cache_tag` through Cloudflare. If historical coverage cannot be proved, a zone-wide purge is mandatory; if it is not approved or does not succeed, **hold the switch**. Record inventory sources, tag counts and per-batch results without secrets. Test hidden, unapproved, renamed/trashed and deleted historical names plus missing credentials, timeouts, HTTP errors and API `success: false`: exit nonzero on any failure or incomplete coverage.
4. Only after confirmed purge, set `PUBLIC_ORIGINALS=false` and verify 404/no-store directly on every origin replica. Arm the C2 alert, lift the temporary block and repeat through Cloudflare on the captured URLs without cache busters. Require **404/no-store, no redirects or original bytes** and repeat the derivative/sitemap checks before declaring success or resuming changes. A blocked request alone doesn't prove eviction.
5. **Rollback:** if verification fails, reinstate the edge block, keep originals private, repair or roll back to a private-capable build and repeat purge and probes. A flag flip cannot undo a purge or revoke browser copies. Watch C2 for a week. One release later delete the compatibility branch and variable; test that even a leftover `true` cannot reopen originals.

### Part B — Cloudflare enforces the policy (dashboard or API, no code)

- [ ] **B1. AI Crawler and Agent access policies.** Before describing current enforcement or making changes, `GET /zones/{zone_id}/bot_management`. Record `bot_preference_sync_enabled` and the five AI settings below in this file. If sync is unknown, stop. With sync on, `disallow` already blocks Training at the edge but exempts mixed Search/Training crawlers.
  - [Cloudflare's Training block](https://developers.cloudflare.com/bots/additional-configurations/block-ai-bots/) includes mixed Search/Training crawlers regardless of sync. Confirm that scope against decisions 6 and 7 before proceeding; hold if a crawler that must stay allowed would be blocked.
  - If decision 6 is approved as proposed, use the [JSON fields](https://developers.cloudflare.com/api/bot-management/methods/update/) of `PUT /zones/{zone_id}/bot_management`: set `ai_training=block` (from `disallow`) and `ai_user=disabled` (Allow, from `only_on_ad_pages`). Keep `ai_search=disabled` (Allow) and the broad `ai_bots_protection=disabled`. Preserve `ai_agents` and `bot_preference_sync_enabled` exactly as read. Repeat the GET, record the results and require all six values to match these targets.
  - 2026-12-19: `ai_user=disabled` is set and read back, with the other fields unchanged. The managed block now lists only training crawlers. Spoofed-user-agent probes got 200 for `ChatGPT-User`, `Claude-User`, `Perplexity-User` and `OAI-SearchBot`, and 403 on `/` for `GPTBot` and `ClaudeBot`. `ai_training=block` is still open.
- [ ] **B2. Content signals.** Compare the managed `robots.txt` block with the configured origin line and headers. Match decision 5; if the managed block cannot express it, resolve the policy difference before rollout rather than publishing conflicting directives.
- [ ] **B3. One custom rule for stragglers.** If logs after A5 still show non-verified bots requesting `/images/` paths outside `.derived/`, block that pattern (`not cf.client.bot and starts_with(http.request.uri.path, "/images/") and not http.request.uri.path contains "/.derived/"`). Skip it if the 404s are rare.
- [ ] **B4. Check caching.** Confirm `cf-cache-status: HIT` on versioned `/.derived/` URLs. JPEG and WebP are cached by default, and the app already sends `immutable`, so no Cache Rule should be needed. Add one only if this check fails.

Verification: use `curl -A GPTBot https://artazzen.com/` only to probe the Free-plan user-agent block. A spoofed Googlebot is not a verified crawler. Use Search Console live inspection to check fetchability and Cloudflare logs to confirm a genuine verified Googlebot fetch (200). Record timestamps, paths, verification status, matched behavior, rule/action and response for that allow, for one genuine allowed AI Search or Agent request and for one blocked Training crawler. Distinguish B1 from Bot Fight Mode challenges; don't exempt clients by user agent.

### Part C — measure

- [ ] **C1.** One week after A5: compare memory, CPU and egress with the baselines in `docs/investigations/2026-12-railway-memory.md`, and close that investigation.
- [ ] **C2. Before A5 cutover**, save and validate these RailQL panels for production. Track total legacy requests, counts and bytes by status (including 206, redirects, 404 and errors), and crawler traffic by user agent. Compare with Cloudflare edge status, bytes, cache hits and block counts: origin logs cannot see edge hits or blocks. Report missing edge coverage as unknown, not zero.

```text
http{service=ArtazzenDotCom path=/images/* -path=*/.derived/*} rollup count by http_status
http{service=ArtazzenDotCom path=/images/* -path=*/.derived/*} rollup sum(tx_bytes) by http_status
http{service=ArtazzenDotCom path=/images/* -path=*/.derived/* http_status>=200 http_status<300} rollup count
```

**Invariant after cutover: zero successful original responses and zero original-image bytes served.** Alert on any 2xx at origin or edge; investigate redirects and 304s separately. Old links generating 404s or blocks are expected. Their response bodies are not original-image bytes. Test the panels and alert with staged 200/206, 404 and blocked requests.

---

## Issues to file

| Title                                                                       | Covers    |
| --------------------------------------------------------------------------- | --------- |
| Serve a 1200 px JPEG social card instead of the original for previews       | A1        |
| Stop serving full-size originals publicly (`PUBLIC_ORIGINALS` cutover)      | A2–A5, A7 |
| Enforce AI-crawler policy in Cloudflare (AI Crawl Control, content signals) | B1–B4     |

#261 (Content-Signal) gets A6. #264 (sitemap image entries) is closed; PR #303 changed its URLs to WebP.

## Risks

- A derivative that failed to build becomes a placeholder on a public page after cutover. A2 catches existing gaps; A4 reports new misses for authenticated repair.
- Old links to originals (shared on social media, indexed by image search) start returning 404. Image search re-indexes from the sitemap's WebP entries; social posts keep their cached preview image.
- The Free plan detects AI crawlers by user agent only, so a crawler that lies about its user agent is not caught by B1. Hiding originals (Part A) is what limits what such a crawler can take.
- Bot Fight Mode is already on and can challenge good automated clients. Nothing here changes it, but it should be in mind when reading B1's logs.
