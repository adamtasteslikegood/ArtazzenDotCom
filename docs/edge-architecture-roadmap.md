# Edge Architecture Roadmap

Status: step 0 is nearly finished; nothing after it has started. Last updated
2026-12-16.

This is the repo copy of the four boards on the "Architecture roadmap" page of
the Paper file "garden ink". Paper's free plan limits tool calls per month, so
**this file is the one to read and update**; the boards are the illustrated
version of 2026-12-14, and this copy was checked against them on 2026-12-15.

It covers how the public site is cached and served, and how Railway could lose
its volume and sleep. The application's internal layers are a separate plan:
[backend-refactor-roadmap.md](backend-refactor-roadmap.md).

## Progress on step 0

| Part                                                | State                                                                                                          |
| --------------------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| Smart Tiered Cache                                  | On since 2026-12-14                                                                                            |
| Scanner block (WAF custom rules)                    | On since 2026-12-15; see [The scanner rules](#the-scanner-rules)                                               |
| Cache headers, `Cache-Tag: pages`, purge on changes | In production since 0.7.0 (2026-12-16)                                                                         |
| Purge everything once after 0.7.0                   | Not done on 2026-12-16: images cached before the release were still served. Old copies of originals may be too |
| Cache Rule for public pages                         | Not created; ready to add after the purge below                                                                |
| AI policy (`Content-Signal`)                        | PR #328. After it reaches production, purge everything once more                                               |
| Measure for a week                                  | After the Cache Rule                                                                                           |

The Cache Rule must match the public paths only, never `/admin`, and leave both
Edge TTL and Browser TTL on "respect origin". The Browser TTL part matters: the
zone's default of 4 hours replaces the app's `max-age=0` on artwork pages today,
so a visitor's browser can show an old page for that long after an edit. Details are in `CLAUDE.md` under
"Cloudflare cache purge".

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

## The steps

Each step ships on its own and makes the next one smaller.

| Step                           | Estimate      | Public pages come from          | Images come from  | Railway                |
| ------------------------------ | ------------- | ------------------------------- | ----------------- | ---------------------- |
| 0. Edge rules                  | Half a day    | Edge cache, then FastAPI        | Edge, then volume | Always on, less busy   |
| 1. Thin Worker                 | A few days    | Worker cache, then FastAPI      | Edge, then volume | Always on              |
| 2. Images in object storage    | 1 to 2 weeks  | Worker cache, then FastAPI      | R2                | Always on, tiny volume |
| 3. SQLite catalog, no volume   | 2 to 4 weeks  | Worker, from D1 or stored HTML  | R2                | Asleep unless curating |
| **Recommended instead of 1-3** | Not estimated | Stored HTML, written on publish | R2                | Asleep unless curating |

The estimates are guesses from reading the code, not from a spike.

### Step 0: edge rules

Settings in Cloudflare, plus a cache tag and a wider purge in FastAPI. This is
most of the cache win: Railway traffic should fall from about 2,700 requests a
day to a few hundred. A deploy or crash on Railway still takes the site down
once cached copies expire.

### Step 1: thin Worker

A Cloudflare Worker with a list of known routes, a page cache and
stale-on-error. It caches the HTML that Jinja already renders; it does not
rebuild the templates in JavaScript. Unknown paths stop at the edge, and
visitors keep getting the last good page while Railway deploys or is down.
Railway accepts requests only through the Worker. Before calling this done,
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
image bytes stop counting as Railway egress. PR previews can read one shared seed
bucket. A small volume remains for sidecars and registries.

### Step 3: SQLite catalog, no volume

Sidecars and both registries become tables, and the volume goes away. Railway
runs only while someone curates, the public site works with Railway off, and
deploys cause no downtime. It is the biggest rewrite here, and the first admin
click after a quiet spell waits for a cold start.

```mermaid
flowchart LR
  subgraph visit["A visitor opens the gallery (Railway asleep)"]
    V[Browser] --> W1["Worker: known route?"] --> C["Edge cache"]
    C -- miss --> P["Page from D1 or stored HTML"]
    W1 --> R1[("R2: approved previews")]
  end
  subgraph curate["You approve an image (Railway awake)"]
    A["/admin"] --> W2["Worker passes it through"] --> F["FastAPI: resize, AI title, checks"]
    F --> S[("R2 and catalog")] --> X["Purge by cache tag"]
  end
```

What leaves the volume (1.26 GB, nearly all images):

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

**Recommended: publish a complete public snapshot on every public-state
change, and skip the database for now.** Finish step 0 and measure for a week.
Then do ideas B and C in place of steps 1 to 3. After an approve, public edit,
unapprove, hide, delete, or collection or series change, FastAPI renders or
removes every affected page and public preview. It uploads versioned HTML and
previews, private sidecar JSON and one catalog to a private bucket, then publishes
an approved-key manifest last. The Worker serves only keys in that manifest and
sends `/admin` to Railway. A failed addition or edit leaves the previous complete
manifest active. A withdrawal is fail-closed: before it is committed or reported
successful, publish a new revocation generation for every affected route and
preview, then purge those cache keys. The Worker checks revocations before both
cache lookup and bucket access, so a failed snapshot can keep unrelated content
available from the old manifest without exposing the withdrawn work. Fold the
revocations into the next complete manifest before removing them. Test this by
warming page and preview caches, hiding a work, forcing the snapshot upload to
fail, and verifying both old URLs are unavailable while unrelated works still
load. The end state matches step 3 with one set of templates and no data
migration. Add SQLite later, when a feature such as search needs queries.

| Idea                            | What it is                                                                        | The catch                                                                                                                                      | Verdict                                |
| ------------------------------- | --------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------- |
| A. Stop at step 0               | Cache rules, tiered cache, scanner block, page purge                              | Railway stays the single point of failure; cached pages cover short outages only                                                               | Do first, whatever comes next          |
| B. Publish public snapshots     | Render or remove affected pages and public assets after every public-state change | Revoke withdrawals before acknowledgement; upload versioned outputs, then swap the approved-key manifest last                                  | **Recommended**                        |
| C. No database yet              | Sidecar JSON stays the source of truth in the private bucket beside the images    | Publish one catalog plus the public-key manifest; the Worker must never serve private objects, and bucket writes have no registry file lock    | **Recommended, with B**                |
| D. SQLite that Python can reach | A hosted SQLite such as Turso, or a file copied to the bucket by Litestream       | One more vendor, or a restore on every wake; a Worker cannot query either as cheaply as D1                                                     | Prefer over D1 if the app stays Python |
| E. Let Cloudflare resize        | Store originals only; Image Transformations makes each size on first request      | Billed per unique size past an allowance; originals must be readable by Cloudflare yet closed to visitors. `TODOS.md` lists it as decision D7  | Cost it before step 2                  |
| F. All of it on Cloudflare      | Run the Python app as a Python Worker or a container                              | Pillow, AI calls that run for minutes and background intake each need proving inside Worker limits; leaves the upscaler behind                 | Not now                                |
| G. Do not chase sleep           | The service averages 0.33 GB of memory and under 1% of a CPU, about $3.45 a month | Sleeping saves at most that, so judge steps 2 and 3 by what else they buy: surviving a Railway outage, faster pages, originals not on one disk | Keep in mind throughout                |

## The scanner rules

Three custom rules on the `artazzen.com` zone block secret and exploit scanners
with a 403 before they reach Railway. They are in Cloudflare under Security →
Security rules; nothing in this repo creates them. The Free plan allows five.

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

Settled since the boards were drawn: the Free plan allows 5 custom WAF rules, 10
Cache Rules, and 5 tag purges a minute for the whole account.

## Sources

Cloudflare analytics for the zone, 7 to 14 December 2026 (request counts, cache
status, per-location hit rates) and the week to 15 December (scanner rules);
response headers from the live site; Cloudflare and Railway documentation;
Railway's service metrics over seven days.
