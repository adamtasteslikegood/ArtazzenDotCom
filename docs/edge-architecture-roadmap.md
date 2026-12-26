# Edge Architecture Roadmap

**26 December 2026 (UTC). Keep FastAPI on Railway.** First prove that a
browser and a Markdown client can safely share a URL. Then evaluate Cloudflare
AI Search against the same approved works. Neither needs a Worker cutover.

| Status       | Evidence or next decision                                                                                                                                                                          |
| ------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Measured     | The share reaching Railway fell from about 82% to 6% (1,637 of 27,210 requests, 17–23 Dec). Of page hits plus origin responses, 88% were hits. Compute was about $0.75/month at that week's usage. |
| Live         | Step 0 and [move A](#move-a-close-the-door), the fourth WAF rule. The [purge after 0.8.0](#progress-on-step-0) is still unconfirmed.                                                               |
| Staging only | [PR #351](https://github.com/adamtasteslikegood/ArtazzenDotCom/pull/351) added `/llms.txt` to `dev` (`5cfd511`). Verified `200 text/plain` on `staging-dev`. Not in production `main` (0.8.0).     |
| In progress  | [Markdown delivery](superpowers/specs/2026-12-26-markdown-rollout.md): local integration first, then a Railway PR preview. A preview response alone cannot prove Cloudflare cache safety.          |
| Proposed     | [AI Search evaluation](superpowers/specs/2026-12-26-ai-search.md): compare HTML, the gallery's Markdown and approved derivatives. Start with retrieval, not generated answers.                     |
| Gated        | [Moves B and C](#proposed-next): test stale HTML separately; require evidence and explicit decisions before changing public serving or moving originals.                                           |

The illustrated version lives in Paper, "garden ink":
[Architecture roadmap](https://app.paper.design/file/01M9T7CTWE8Q61TPF71PNCDW2V/Pa3)
(boards 01–04, 14 Dec; 05 "Step 0 results" and 06 "What next", 24 Dec),
[07 · Markdown delivery](https://app.paper.design/file/01M9T7CTWE8Q61TPF71PNCDW2V/Pc4)
and [08 · AI Search](https://app.paper.design/file/01M9T7CTWE8Q61TPF71PNCDW2V/Pc5).
Keep the boards and text in step. The application's internal layers are a separate plan:
[backend-refactor-roadmap.md](backend-refactor-roadmap.md).

## Progress on step 0

| Part                                                | State                                                                                                    |
| --------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| Smart Tiered Cache                                  | On since 2026-12-14                                                                                      |
| Scanner block (WAF custom rules)                    | On since 2026-12-15; see [The scanner rules](#the-scanner-rules)                                         |
| Cache headers, `Cache-Tag: pages`, purge on changes | In production since 0.7.0 (2026-12-16)                                                                   |
| Purge everything once after 0.7.0                   | Done 2026-12-16; no preview image cached before the release was left                                     |
| Cache Rule for public pages                         | On since 2026-12-16; see below                                                                           |
| AI policy (`Content-Signal`)                        | In production since 0.8.0 (2026-12-16). The purge after it is not confirmed; see below                   |
| Measure for a week                                  | Done, 17 to 23 December 2026; see [The week after step 0](#the-week-after-step-0-17-to-23-december-2026) |

The Cache Rule matches `/`, `/collections`, `/join`, `/sitemap.xml` and
everything under `/collections/` and `/artwork/` on `artazzen.com`, never
`/admin`. Both TTLs follow the app's headers, and a response without a
`Cache-Control` header is not cached under that rule. **Check two lists before
shipping a new route:** the WAF must allow it; only public, cacheable pages
belong in the Cache Rule. `/llms.txt` is allowed but not in that Cache Rule.
Caching it is a separate decision. See [Cloudflare cache purge](../CLAUDE.md#cloudflare-cache-purge).

**Still to confirm: purge everything once after 0.8.0.** `CLAUDE.md` asks for it
after any change of the `Content-Signal` value, because a copy already at the
edge keeps its old headers, for up to a year for images. No record of that purge
was found while this file was updated. A spot check of the live site on
2026-12-24, separate from the week's measurement, found the header on the home
page and on four cached images. A sample cannot show that every older copy is
gone, so run the purge, or confirm that it was run, before treating this row as
done.

## Where we started: 7 to 14 December 2026

Cloudflare logged about 23,200 requests in seven days. 1,636 of them (7%) were
cache hits; by day the rate ranged from 0.3% to 17%. About 19,000 requests
reached Railway, one every 32 seconds, day and night.

| Requests | Share | What happened                                             |
| -------: | ----: | --------------------------------------------------------- |
|   13,565 |   58% | Scanner probes, sent to Railway, answered 404             |
|    2,993 |   13% | Cacheable, but missed or expired, so fetched from Railway |
|    2,493 |   11% | Answered by Cloudflare itself: redirects and blocks       |
|    1,839 |    8% | Pages and admin calls, never eligible for the cache       |
|    1,636 |    7% | Cache hits                                                |
|      719 |    3% | Admin image previews, uncached on purpose                 |

The hit rate swings because it tracks who is visiting, not how well caching
works:

1. **People load images; bots load pages.** One gallery view is 1 page and about
   30 thumbnails. The thumbnails were cached and the page was not.
2. **Every location started cold.** Tiered Cache was off, so each of 21
   Cloudflare locations fetched its own copy. Images hit 85% in Seattle and 44%
   elsewhere.
3. **Curating is uncacheable by design.** Admin previews are `no-store`, and each
   edited image gets a new versioned address with no cached copy.

One bug turned up on the way: artwork pages end in an image extension
(`/artwork/IMG_0122.jpeg`), so Cloudflare cached that HTML as if it were an
image, and nothing purged it. PR #315 fixes this.

## The week after step 0: 17 to 23 December 2026

This was the first full week with every part of step 0 live. Cloudflare logged
27,210 requests in seven UTC days and passed 1,637 of them (6%) to Railway. That
is about 234 a day, between 125 and 338, or one every 6 minutes where it had
been one every 32 seconds.

|                                    | 7 to 14 Dec        | 17 to 23 Dec           |
| ---------------------------------- | ------------------ | ---------------------- |
| Requests logged by Cloudflare      | about 23,200       | 27,210                 |
| Reached Railway                    | about 19,000 (82%) | 1,637 (6%)             |
| Railway requests per day           | about 2,700        | about 234              |
| Cache hits                         | 1,636 (7%)         | 4,034 (15%)            |
| Image hit rate, Seattle            | 85%                | 77% (274 of 354)       |
| Image hit rate, elsewhere          | 44%                | 97% (922 of 955)       |
| Railway memory, average            | 0.33 GB            | about 72 MiB (0.07 GB) |
| Railway CPU, average               | under 1% of a core | 0.17% of a core        |
| Compute a month at Railway's rates | about $3.45        | about $0.75            |

Railway's rates here are $10 for a GB of memory and $20 for a vCPU, each per
month. The daily memory averages ran from 62.6 to 77.3 MiB. Memory fell in the
same week that 0.7.0 shipped, so how much of the drop belongs to step 0 is not
known.

Railway's own HTTP log agrees with Cloudflare: 1,473 requests against 1,419 for
18 to 23 December, within 4%. Railway keeps that log for seven days, so 17
December was already incomplete when it was read.

### Where the requests went

| Requests | Share | What happened                                                                  |
| -------: | ----: | ------------------------------------------------------------------------------ |
|   18,626 |   68% | Scanner probes, blocked by Cloudflare with a 403                               |
|    4,034 |   15% | Cache hits: 2,677 pages, 1,196 images, 158 static files, 3 other               |
|    2,913 |   11% | Answered by Cloudflare itself: 2,533 redirects, 302 under `/cdn-cgi`, 78 other |
|    1,156 |    4% | Probes the rules miss, sent to Railway, answered 404 or 405                    |
|      315 |    1% | Fetched from Railway, then cached: 225 pages, 89 images, 1 static file         |
|      166 |    1% | Admin, uncached on purpose                                                     |

In the baseline week 13,565 scanner probes reached Railway. Now 18,626 are
answered at the edge and 1,156 get through. The cache-hit share looks small only
because two thirds of all requests are blocked before the cache is asked. Of
3,565 requests for pages, 2,677 were cache hits and 359 reached Railway, so 88%
of those two came from the cache. Before step 0 only artwork pages were cached,
and by accident.

Seven requests ended in a 520, 522 or 530 at the edge.

### What still reaches Railway

| Requests | Share of the 1,637 | What                                             |
| -------: | -----------------: | ------------------------------------------------ |
|    1,156 |                71% | Probes the three rules miss                      |
|      225 |                14% | Pages fetched because the edge had no fresh copy |
|      166 |                10% | Admin                                            |
|       89 |                 5% | Images fetched from Railway                      |
|        1 |           under 1% | A static file                                    |

- **Probes.** These use addresses the rules exempt or names with no telltale
  ending, and Railway answers each with a 404 or 405. The most frequent were
  `/admin/config.js` (78), `/admin/env.js` (75), `/core` (63),
  `/app/etc/local.xml` (52), `/openapi.json` (44), `/favicon.ico` (35),
  `/.well-known/openid-configuration` (34), `/schema.prisma` (33), `/llms.txt`
  (32), `/license.txt` (32) and `/env` (32). 153 of the 1,156 are shaped like
  admin addresses, and 134 are page addresses that do not exist.
- **Pages.** 157 of the 225 were `/robots.txt`. It is outside the Cache Rule and
  the app sends it without a `Cache-Control` header. The live response showed
  `max-age=14400` (4 hours) for client caching. The edge retention time was not
  measured; it cannot be read from that header.
- **Admin.** Admin pages and previews are never cached, which is correct.
- **Images.** A new version of an image has to be fetched before it can be
  cached, and the upper tier can then share that copy with other locations. An
  evicted, expired or purged copy is fetched again, so these are fetches, not a
  count of new images.

### Quiet time at Railway

These figures are estimates. They come from Cloudflare's analytics, not from
Railway's log: the requests that reached Railway, grouped by minute, for all
seven UTC days. A minute is the finest step. The data is sampled: 36 of the 484
active minutes had a sample interval above 1, up to 7.9, and they hold 649 of
the 1,637 requests, so they are the busy minutes. The other 448 had an interval
of 1. A request dropped by sampling could hide an active minute, so the quiet
time below is an upper estimate.

Cloudflare sent Railway at least one request in 484 of the week's 10,080
minutes. There were 272 gaps of 10 minutes or more, counting the quiet spells at
the start and end of the week. Together they cover 9,197 minutes, 91% of the
week; the longest ran 149 minutes and the median 25.

If sleep began 10 minutes into each gap, Railway would have been asleep for
6,477 minutes, 64% of the week, and woken about 272 times, about 39 a day.

Which request ended each gap was not counted. Probes are 71% of what reaches
Railway, but that does not show what share of the wake-ups they would cause.

This counts incoming requests only. Calls the app makes on its own, such as AI
retries, also reset Railway's sleep clock and were not measured.

### Settings read back on 2026-12-24

- Smart Tiered Cache is on.
- Three custom rules are on (see [The scanner rules](#the-scanner-rules)), last
  changed 2026-12-16. Two of the Free plan's five are unused.
- One Cache Rule, "Cache public pages (app headers decide)", last changed
  2026-12-16, as described under [Progress on step 0](#progress-on-step-0).
- No Worker routes.
- Pages are sent with `Cache-Control: public, max-age=0, s-maxage=604800`.

No purge on change was exercised as part of this measurement.

## The steps

These are the original options, not a deployment schedule. Only step 0 is
live. Steps 1–3 describe possible end states, not guarantees. For a future
Worker, prefer [move C](#move-c-publish-snapshots) to a second renderer.

| Step                           | Estimate      | Public pages come from         | Images come from  | Railway                |
| ------------------------------ | ------------- | ------------------------------ | ----------------- | ---------------------- |
| 0. Edge rules                  | Half a day    | Edge cache, then FastAPI       | Edge, then volume | Always on, less busy   |
| 1. Thin Worker                 | A few days    | Worker cache, then FastAPI     | Edge, then volume | Always on              |
| 2. Images in object storage    | 1 to 2 weeks  | Worker cache, then FastAPI     | R2                | Always on, tiny volume |
| 3. SQLite catalog, no volume   | 2 to 4 weeks  | Worker, from D1 or stored HTML | R2                | Asleep unless curating |
| **Recommended instead of 1-3** | Not estimated | Published HTML and Markdown    | Private R2        | Sleep optional         |

The estimates are guesses from reading the code, not from a spike.

### Step 0: edge rules

Settings in Cloudflare, plus a cache tag and a wider purge in FastAPI. This is
most of the cache win: Railway traffic was expected to fall from about 2,700
requests a day to a few hundred, and it measured about 234 the week after. A
deploy or crash on Railway still takes the site down once cached copies expire.

### Step 1: thin Worker

A Cloudflare Worker could cache the HTML that Jinja already renders, without
rebuilding the templates in JavaScript. Move A already stops unknown paths
at the apex. A last good copy helps only while one is available and safe to
serve. A cold miss, including a bypassed Markdown request, still needs Railway.
This option would require separate approval for origin lockdown. Before calling it done,
disable the Railway-provided domain and put a dedicated proxied origin hostname
behind Cloudflare. The Worker strips any client-supplied origin credential and
injects a secret stored only in Cloudflare; an edge rule rejects origin requests
without it before they reach Railway. Verify that the Railway hostname is
unavailable, the origin rejects a credential-less request at Cloudflare, and
random direct probes produce no Railway request or log activity. Railway still
runs all day and owns the only copy of the images.

### Step 2: images in object storage

`app/media.py` reads and writes a bucket in place of a folder, and the Worker
serves images from it. The approved-only rule moves into the Worker, so the
Worker needs the list of approved works. Image misses stop reaching Railway and
image bytes stop counting as Railway egress. PR previews would still need
[isolated, preview-safe seeds](../.railway/README.md), not access to production
objects. A small volume remains for sidecars and registries.

### Step 3: SQLite catalog, no volume

Sidecars and both registries become tables, and the volume goes away. The goal
would be to serve public reads independently of Railway. That needs an outage
test, not just a database migration. It is the biggest rewrite here, and with
sleep enabled the first admin click after a quiet spell waits for a cold start.

```mermaid
flowchart LR
  subgraph visit["A visitor opens the gallery (Railway asleep)"]
    V[Visitor] --> W1["Worker: allowed and not revoked?"] --> C["Cache by representation and revision"]
    C -- miss --> P["Page from D1 or stored representation"]
    W1 --> R1[("R2: approved previews")]
  end
  subgraph curate["You approve an image (Railway awake)"]
    A["/admin"] --> W2["Worker passes it through"] --> F["FastAPI: resize, AI title, checks"]
    F --> S[("R2 and catalog")] --> X["Purge by cache tag"]
  end
```

What would leave the volume in the original steps 2–3 (1.26 GB, nearly all images):

| What                          | Today                         | After                                  | Watch for                                                                  |
| ----------------------------- | ----------------------------- | -------------------------------------- | -------------------------------------------------------------------------- |
| Original images               | `/data/images/*`              | R2, private (step 2)                   | Only `/admin` and intake may read them                                     |
| Resized previews              | `.derived/*`                  | R2, served by the Worker (step 2)      | The Worker must refuse previews of unapproved works, as `/images` does now |
| Title, description, status    | One `.json` sidecar per image | Artworks table (step 3)                | The sidecar schema becomes the column list; keep a JSON export as backup   |
| Collections and series        | `.curation/*.json`            | Tables with join rows (step 3)         | The code that re-syncs sidecars with the registry can be deleted           |
| Work waiting to be processed  | In memory, rebuilt at start   | A status column or jobs table (step 3) | Sleep must not strand a half-processed upload                              |
| Import folder (`IMPORT_ROOT`) | On the volume                 | Upload only, or an inbox prefix in R2  | With no disk, "import from a server path" has nothing to read              |

Step 3 forces two decisions:

- **Who builds a public page while Railway sleeps?** Either the Worker renders it
  from the database, which means a second copy of every template in JavaScript,
  or FastAPI renders each affected page after a committed public-state change
  and stores the HTML. The second keeps one set of templates (idea B below).
- **How does Python reach a Cloudflare database?** D1 is built for Workers.
  FastAPI on Railway can reach it only over HTTP, so every admin save becomes a
  network call. Idea D lists SQLite hosts Python can talk to directly.

## Before Railway can sleep

Railway sleeps a service after about 10 minutes without outbound traffic.

**What sleep is worth now.** In the week after step 0 the service cost about
$0.75 a month in compute, down from about $3.45. Sleep can save at most that.
In the same week, sleep on a 10-minute timer would have covered an estimated
64% of the time at most, with about 39 wake-ups a day, counting incoming
requests only (see [Quiet time at Railway](#quiet-time-at-railway)). The
conditions below are unchanged.

- **No stray request may reach it.** Every answer is outbound traffic, so
  scanners, public pages and images must all stop at Cloudflare.
- **Nothing inside may call out on a timer.** Retryable AI failures that leave
  fields empty may retry according to the deployed `AI_MAX_RETRIES` and
  `AI_RETRY_DELAY_SECONDS` values (defaults: 5 retries and 60 seconds; the delay
  has a 5-second minimum). Timeouts and incomplete responses remain blocked
  while their request settings are unchanged, and disabled AI or a missing key
  also prevents later dispatches. Before enabling sleep, inspect the deployed
  values and exercise one retryable and one blocked failure while watching
  outbound traffic. Error reporting may send heartbeats, and calls over
  Railway's private network count too.
- **Waking must be fast and lose nothing.** Each start validates and migrates
  sidecars, ensures the registry files exist, migrates legacy collections and
  re-syncs series mirrors. It does not run the full registry schema and
  referential validation from `manage_sidecars.py validate`; run that check
  before enabling sleep, and add it to startup if recovery depends on it.
  Startup intake re-finds unfinished work, so nothing is lost, but the first
  admin click pays for it.
- **The volume may block it.** The dashboard reportedly disables the Serverless
  switch for a service with a volume, though sleep may still be possible another
  way. Not confirmed: test it in `staging-dev`. If the switch is
  the only route, the volume has to go first; if another route works, sleep could
  come as early as step 1.

## Alternatives, and the recommendation

**If we move public reads off Railway, publish a complete public snapshot
on every public-state change and skip the database for now.** This combines
ideas B and C below into board 06's **move C**, replacing steps 1–3.
After an approve, public edit,
unapprove, hide, delete, or collection or series change, FastAPI renders or
removes every affected page and public preview. It uploads versioned HTML,
Markdown, previews and a public catalog to private storage, then publishes
an approved-key manifest last. Keep sidecars and registries outside the
public serving and indexing paths. The Worker serves only keys in that manifest and
sends `/admin` to Railway. A failed addition or edit leaves the previous complete
manifest active. A withdrawal is fail-closed: before it is committed or reported
successful, publish a new revocation generation for every affected route and
preview, then purge those cache keys. The Worker checks revocations before both
cache lookup and bucket access, so a failed snapshot can keep unrelated content
available from the old manifest without exposing the withdrawn work. Fold the
revocations into the next complete manifest before removing them. Test this by
warming page and preview caches, hiding a work, forcing the snapshot upload to
fail, and verifying both old URLs are unavailable while unrelated works still
load. This keeps one set of templates without first migrating the catalog
to a database. Add SQLite only if an application feature needs it; AI Search
can consume published artifacts without it.

| Idea                            | What it is                                                                        | The catch                                                                                                                                      | Verdict                                |
| ------------------------------- | --------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------- |
| A. Stop at step 0               | Cache rules, tiered cache, scanner block, page purge                              | Railway stays the single point of failure; cached pages cover short outages only                                                               | Done; retain as baseline               |
| B. Publish public snapshots     | Render or remove affected pages and public assets after every public-state change | Revoke withdrawals before acknowledgement; upload versioned outputs, then swap the approved-key manifest last                                  | **Recommended**                        |
| C. No database yet              | Sidecar JSON stays the source of truth in the private bucket beside the images    | Publish one catalog plus the public-key manifest; the Worker must never serve private objects, and bucket writes have no registry file lock    | **Recommended, with B**                |
| D. SQLite that Python can reach | A hosted SQLite such as Turso, or a file copied to the bucket by Litestream       | One more vendor, or a restore on every wake; a Worker cannot query either as cheaply as D1                                                     | Prefer over D1 if the app stays Python |
| E. Let Cloudflare resize        | Store originals only; Image Transformations makes each size on first request      | Billed per unique size past an allowance; originals must be readable by Cloudflare yet closed to visitors. `TODOS.md` lists it as decision D7  | Cost it before step 2                  |
| F. All of it on Cloudflare      | Run the Python app as a Python Worker or a container                              | Pillow, AI calls that run for minutes and background intake each need proving inside Worker limits; leaves the upscaler behind                 | Not now                                |
| G. Do not chase sleep           | After step 0: about 72 MiB of memory, 0.17% of a CPU, about $0.75 a month         | Sleeping saves at most that, so judge steps 2 and 3 by what else they buy: surviving a Railway outage, faster pages, originals not on one disk | Keep in mind throughout                |

Idea G's figures were measured in the week after step 0. Before it the service
averaged 0.33 GB of memory and under 1% of a CPU, about $3.45 a month.

## Proposed next

Board 06 proposed three moves. A is live. B and C remain experiments or
decisions for later, not prerequisites for Markdown or Search.

### Move A: close the door

**Live since 25 Dec, `artazzen.com` apex only.** The fourth custom WAF rule
blocks unknown paths with 403. It allows the gallery, collection, artwork,
image, static and admin routes, both `/join` and `/join/`, discovery files,
`/favicon.ico`, `/.well-known/` and `/cdn-cgi/`. It does not check that an
artwork exists, replace authentication or override other blocks. A new path
outside the list needs review **before** release.

**Deployment check:** of 81 paths checked before and after, 79 were unchanged
and two unknown paths went from 404 to 403. Separately, `/llms.txt` was a known
path returning 404, allowed through this rule before the app route shipped.

**Earlier forecast, not a result:** replaying the draft list on 17–23 Dec
would have stopped 754 origin 404s, suggesting about 126 instead of 234 origin
requests a day. The live exceptions differ, including `/llms.txt`.

**Early comparison, not a daily rate:** Cloudflare's estimated zone totals in
two matched 18-hour windows, excluding the rollout (UTC, December 2026):

| Window                      | Requests | Nonzero origin status | Of those, 404/405 | Cache hits |
| --------------------------- | -------: | --------------------: | ----------------: | ---------: |
| 24 Dec 08:00 → 25 Dec 02:00 |    1,255 |                   175 |               154 |        249 |
| 25 Dec 08:00 → 26 Dec 02:00 |    1,328 |                    77 |                63 |        423 |

Origin responses fell by 56%. The traffic mix changed and the aggregate
doesn't identify individual rules. This is neither a causal estimate of
rule four nor a comparison with the full weeks above.

### Move B: stay up on stale

**Test only; expect no extension.** Cloudflare's
[Cache-Control reference](https://developers.cloudflare.com/cache/concepts/cache-control/)
says `stale-if-error` is ignored with an applicable `s-maxage`. Our HTML
carries `s-maxage`. Do not remove it or count on stale serving for uptime.

On an isolated test host only, compare the current headers with a bounded
`stale-if-error` alongside `s-maxage`, shortening the test TTL. Warm HTML to a
hit, let it expire, then simulate a 503 or unreachable test origin. Record
status, body revision and cache status inside and beyond the stale window.
Repeat cold and after a hard purge: neither has a copy to serve. Fresh hits
prove nothing about expiry. Exclude Markdown, images, discovery files,
admin and search answers. Do not take the live origin down.

Test withdrawals before enabling any bounded stale window. Warm a detail page,
its collection and the sitemap, withdraw the work, and verify after a hard purge
that an origin failure does not bring back the old metadata. Page purges are
queued, not confirmed synchronously. Also exercise an unconfirmed purge; if
withdrawn content can still be served beyond the current freshness limit, do not
enable stale serving until the withdrawal path can fail closed.

### Move C: publish snapshots

**Proposed, not deployed.** Four independently testable steps; only the last
would change the public origin:

1. **Build locally.** From one approved revision, render HTML and Markdown
   with their headers, valid `?from=` contexts, discovery files, public
   catalog and derivative inventory. Compare the manifest against FastAPI,
   including removals and [variant tests](superpowers/specs/2026-12-26-markdown-rollout.md#acceptance-matrix).
   No live uploads. Keep the search export tied to the same revision.
2. **Private R2 and revocation.** Stage immutable artifacts, verify them, then
   switch the manifest last. Revoke both representations, aliases, summaries
   and derivatives before acknowledging a withdrawal. Purge page and image
   tags; deny stale search results and answers independently. Publish only
   the active revision to the [index](superpowers/specs/2026-12-26-ai-search.md#publish-and-withdraw).
   Prove interrupted uploads, out-of-order retries and a failed purge cannot
   re-expose a work. No public bucket or access to originals.
3. **Worker on a test hostname.** Check the current manifest and revocations
   before any cache or object read. Deny unknown or unverifiable keys. Keep
   HTML and Markdown distinct by host, route, allowed context, format and
   revision; retain Markdown bypass until variant caching is separately
   proven. Send admin to authenticated FastAPI uncached. Test cold and warm
   reads with the test origin unavailable, and repeat withdrawal mid-publish.
4. **Decide twice.** Only after parity, revocation, origin lockdown and a
   rollback drill, decide whether to switch public reads. Roll back routing
   only to a source enforcing the latest withdrawals; never restore an old
   manifest or index blindly. Separately approve any move of originals to
   private storage. Verify backup, restore, uploads and intake before retiring
   any volume; sidecars and registries still need durable storage.

At 1.26 GB, one month's volume alone fits the
[R2 Standard free storage allowance](https://developers.cloudflare.com/r2/pricing/).
Count other usage, retained revisions, operations and search costs separately.

### Recommendation

Drop sleep as a goal: the measured compute rate leaves at most about $0.75 a
month to save. Test B before investing in C, but judge C by cold misses,
eviction, safe withdrawal and resilience, not just warm HTML. Even if B worked,
it could not serve a purged page or an uncached image.

## The scanner rules

The three original custom rules on the `artazzen.com` zone block secret and
exploit scanners with a 403 before they reach Railway. With [move A](#move-a-close-the-door)
there are now four of five in use. They are in Cloudflare under Security →
Security rules; nothing in this repo creates them.

| Rule         | Blocks                                                                           |
| ------------ | -------------------------------------------------------------------------------- |
| Hidden files | Dotfiles and dot-folders such as `.env` and `.git`                               |
| File types   | Script, config, key, dump and archive extensions, including `.json`              |
| Probe names  | WordPress, `phpinfo`, `actuator`, credential and secret names; stray `.js` files |

The site's own addresses are exempt where they need to be, so an artwork or
collection called "Secret Garden" is not blocked. The exact expressions are in
Cloudflare.

**Before adding a public `.json` or `.js` address outside `/static/`**, such as
`/manifest.json`, add an exception to these rules or it will answer 403.

A near-identical draft, replayed on the week before, matched 94% of the 18,644
requests that ended in 403, 404 or 405, and none that had ever been answered
with a page.

## Still unknown

- Whether a Railway service with a volume can sleep (test in `staging-dev`).
- How long this app takes to wake.
- What Image Transformations would cost (idea E).
- The outcome of the isolated move B test. The documented expectation beside
  `s-maxage` is **no** stale extension.
- What the app calls on its own while idle. The quiet-time figures count
  incoming requests only.
- Which requests would wake Railway. What ended each quiet gap was not counted.
- How long the edge keeps `/robots.txt`. Only its 4-hour browser lifetime was
  observed.
- Whether "purge everything" was run after 0.8.0.
- Whether a stale window can be kept from showing a withdrawn work (move B).
- How much of the memory drop is step 0 and how much is 0.7.0. Both shipped in
  the same week.
- How purge on change behaves in production. No purge was exercised as part of
  the week's measurement.

The first two stop mattering if sleep is dropped as a goal, which is one of the
questions under [Proposed next](#proposed-next).

Settled since the boards were drawn: the Free plan allows 5 custom WAF rules, 10
Cache Rules, and 5 tag purges a minute for the whole account.

## Sources

Cloudflare analytics for the zone, 7 to 14 December 2026 (request counts, cache
status, per-location hit rates) and the week to 15 December (scanner rules);
response headers from the live site; Cloudflare and Railway documentation;
Railway's service metrics over seven days.

For the week after step 0: Cloudflare GraphQL analytics for the zone
(`httpRequestsAdaptiveGroups`, eyeball requests only), one query for each UTC
day from 17 to 23 December 2026, grouped by cache status, edge and origin
response status and path, with no day reaching the 10,000-row limit; "reached
Railway" means the origin returned a status. For the quiet-time figures, the
same data for the same seven days, limited to requests that reached Railway and
grouped by minute with each minute's sample interval, read again on 2026-12-24.
This data set is sampled, so every count from it is Cloudflare's estimate.
Railway's HTTP log count for 18 to
23 December and its memory and CPU metrics for 17 to 23 December, for the
production deployment of 0.8.0. Zone settings and rules read from the Cloudflare
API and page headers read from the live site, both on 2026-12-24. Cloudflare's
documentation on serving stale content
([Invalidate Cache](https://developers.cloudflare.com/cache/guides/invalidate-cache/)).
For move A: deployment checks on 25 Dec, zone rules read back on 26 Dec,
and Cloudflare `httpRequestsAdaptiveGroups` for the two UTC windows above
(eyeball requests, same origin definition). A zero origin status does not
exclude a failed attempt. Only aggregate counts are recorded here.
