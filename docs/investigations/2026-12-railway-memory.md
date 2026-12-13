# Investigation: production memory on Railway (December 2026)

Status: **page-cache explanation confirmed on the container (2026-12-13 ~16:05 UTC)**. Open: why 0.5.0's baseline sat ~85 MB above 0.4.0's.

## Question

The production service has held roughly half a GiB of memory. Release 0.6.0 (deployed 2026-12-11 21:44 UTC) removed the five-second gallery polling and the embedded EXIF/IPTC/XMP reads. Did that change memory or CPU measurably?

## Sources

- Railway project `ArtazZen.com` (`182bb54e-88dc-4026-97ed-cffc1d3c1f33`), service `ArtazzenDotCom` (`91768ac6-edc1-4eb9-846f-2d32d2daeebf`), environment `production` (`54b8b12f-df88-47f7-aef4-3cd356770e1a`).
- RailQL queries (Railway observability), run 2026-12-13 about 13:30 UTC. The queries are listed at the end so they can be re-run.

## Per-release baselines

| Release | Deployment  | Live                    | `railway.memory.usage`                            | CPU (cores, daily mean) |
| ------- | ----------- | ----------------------- | ------------------------------------------------- | ----------------------- |
| 0.4.0   | `94c63107…` | 2026-11-09 → 2026-12-06 | ~280 MB steady (one 30 h step to ~373 MB)         | ~0.009                  |
| 0.5.0   | `343b19f9…` | 2026-12-06 → 2026-12-11 | 330–456 MB (3 h means), mean ~365 MB              | ~0.011                  |
| 0.6.0   | `2adef256…` | 2026-12-11 21:44 → now  | 180–192 MB for 21 h, then ~289–293 MB (see below) | ~0.0018                 |

Findings:

1. **CPU fell about sixfold** with 0.6.0 (0.011 → 0.0018 cores). This is consistent with the removed polling, and that is the likely cause: 0.5.0 scanned the image directory every five seconds whether or not anyone visited. It is not proven. The comparison is between releases, not a controlled run: the daily means are not normalized for traffic, 0.6.0 removed the embedded EXIF/IPTC/XMP reads in the same release, and each release's days include different one-time work (deploy-time derivative builds, crawls of the originals). Comparing CPU in hours with no requests under each release, or running both builds against the same image set with no traffic, would isolate the polling.
2. **The "half a GiB" belongs to 0.5.0.** 0.5.0 ran about 85 MB above 0.4.0. 0.6.0 recovered that and idled about 90 MB below 0.4.0 until the event below. What 0.5.0 added that raised memory is still unexplained. That release shipped the 2560 px enlarged-view derivatives, the upscaler link and the AI model catalog.
3. **Correction: there was no 691 MB peak.** That figure (and 0.5.0's 725 MB first bucket) came from summing two containers. During each deploy the old and new deployments overlap for a few minutes (2026-12-11 21:40–21:45: 0.5.0 at ~358 MB plus 0.6.0 starting). Per deployment, 0.6.0 peaked at ~310 MB in its first five minutes, during the one-time WebP regeneration, and was under 260 MB within an hour.

## The step from ~192 MB to ~289 MB on 2026-12-12

Per-minute maximum memory was flat at 192.36 MB until **18:32 UTC**, then rose to 255 → 277 → 288.67 MB within three minutes, and has stayed between 288 and 293 MB since.

What happened at that time, from the HTTP and runtime logs:

- 18:31:17 UTC: `GET /sitemap.xml`, User-Agent `meta-webindexer/1.1` (Meta's sharing crawler).
- 18:31:32 → 18:33:44 UTC: one `GET /images/v<token>/<original>` about every 2.5 s, covering every approved artwork in the sitemap's `<image:image>` entries. Those entries pointed at the full-size originals.
- Bytes sent by the service between 18:31 and 18:34: **97,719,640** (~97.7 MB). Memory rose by **~96.3 MB**.

`/images` is served by `media.PublicImageFiles`, a Starlette `StaticFiles` subclass. Starlette's `FileResponse` streams a file in chunks and never loads it whole. Streaming 54 files cannot grow the Python heap by about 96 MB, so the metric most likely includes the kernel page cache charged to the container's cgroup, not only process RSS. Supporting observations:

- Later hours with heavy traffic (1,109 requests at 2026-12-13 02:00 UTC, 1,083 at 06:00 UTC) moved memory by 0 MB and +3.6 MB. A repeat read of cached files adds nothing.
- Under 0.4.0, a step from ~280 to ~373 MB held for about 30 hours and then decayed back to ~283 MB. Reclaimable cache behaves this way; a leak does not.

The container measurement below confirms it.

## 0.5.0: the enlarged viewer versus the sitemap originals

Release 0.5.0 added two things that read large image files on request. One is the in-page enlarged viewer: a click opens the image full-window from the 1600 or 2560 px WebP (`srcset`), and "Full size" then loads the original. The other is `<image:image>` sitemap entries pointing at each original. HTTP logs from 2026-12-06 21:50 to 2026-12-13 14:30 UTC (Railway keeps seven days) separate their effects:

| Requests                                              | Count  | Bytes sent    | Who                                                                                                          |
| ----------------------------------------------------- | ------ | ------------- | ------------------------------------------------------------------------------------------------------------ |
| 2560 px WebP (`*.2560.webp`), used only by the viewer | 1      | 447 KB        | iPad Safari, 2026-12-08 13:51; the same device fetched that image's original 24 s later (one viewer session) |
| Originals, full sitemap crawls                        | 2 × 54 | ~97.7 MB each | `meta-webindexer/1.1`, 2026-12-07 18:08 and 2026-12-12 18:31 UTC                                             |
| Originals, other crawlers                             | 10     | ~22 MB        | `meta-webindexer` (unversioned URLs, likely `og:image`), `Claude-SearchBot/1.0`                              |
| Originals, browser user agents (could be "Full size") | 3      | ~3.9 MB       | iPad Safari 2026-12-08, Chrome 130 2026-12-09 (unversioned URL), Chrome 115 2026-12-12                       |
| Originals, `curl`                                     | 2      | ~2.2 MB       | 2026-12-07 04:13, likely a manual check                                                                      |

Under 0.5.0, the 2026-12-07 crawl moved memory (3 h maxima) from ~370 MB to ~457 MB. It stayed there about 15 hours, then fell back to ~362 MB. That is the same signature as 2026-12-12 under 0.6.0.

Findings:

- **The viewer barely ran and cannot explain the memory.** The viewer runs in the visitor's browser. The server only sees the files it requests: in a week, one confirmed viewer session (one 2560 px copy, then its original) and at most two more originals.
- **The sitemap change is 0.5.0's link to memory.** It turned every crawl that follows sitemap images into a full download of all originals. PR #303 points those entries at the 1600 px WebP.
- **Still unexplained:** 0.5.0's baseline (~362 MB) was ~85 MB above 0.4.0's (~280 MB) from its first hours, before the first crawl. The watcher loop barely changed between 0.4.0 and 0.5.0, and both builds ran derivatives in-process. Candidates are the deploy-time backfill of 2560 px copies (decoding every large original once: a Python heap high-water mark the allocator keeps, plus page cache of every original read), and 0.5.0's larger `config`, `ai_metadata` and admin code. Repeating the container measurement for v0.4.0, v0.5.0 and v0.6.0 against the same image set would attribute the difference.

## Measurement on the production container

Taken 2026-12-13 about 16:05 UTC over `railway ssh` (the image has no `ps`; a short Python script read `/proc/*/status` and the cgroup v2 files). Railway's metric read ~354 MB in the same ten-minute window. That is about 12 MB (4%) above the 341.6 MB `memory.current` sample taken inside the container, and about 160 MB above uvicorn's RSS, so **`railway.memory.usage` tracks the cgroup's `memory.current`**: process memory plus page cache plus kernel memory. The two readings were not taken at the same instant, which leaves the 12 MB unexplained.

| Component                          | MB    | Notes                                                                     |
| ---------------------------------- | ----- | ------------------------------------------------------------------------- |
| `memory.current` (whole container) | 341.6 | Includes the ssh session itself                                           |
| `anon` (process memory)            | 189.3 | uvicorn (PID 1): RSS 194.4 MB, high-water 259.9 MB since the 0.6.0 deploy |
| `file` (page cache)                | 110.5 | 97.3 MB `inactive_file`, 13.2 MB `active_file`                            |
| `kernel` (mostly `slab`)           | 41.6  | `slab` 40.2 MB                                                            |
| `memory.max` (limit)               | 7,629 | ~7.45 GiB; nothing forces the kernel to drop cache                        |
| `memory.peak`                      | 459.6 | Container peak since start, including cache                               |
| ssh session processes              | ~30   | ssh agent 8.8, bash 3.5, the script's Python 15.9, `tee` 1.2 (RSS)        |

Findings:

- **The app itself holds about 190 MB** and has never exceeded 260 MB since 0.6.0 started. That is the number to track for the app.
- **About 97 MB is inactive page cache**, the same size as the 97.7 MB of originals each crawl downloads. Inactive cache is reclaimable: the kernel drops it as soon as anything needs the memory. With a 7.45 GiB limit nothing does, so it stays and shows in Railway's graph.
- **About 40 MB is kernel slab** (inode and directory caches and similar), which also counts toward `memory.current`.
- Railway's metric fell from ~293 MB to ~219 MB between 13:40 and 15:50 UTC with no deploy, before the ssh session. That is consistent with cache being dropped; it was not measured directly.

Whether Railway bills on `memory.current` (cache included) or on process memory is not stated in its docs. The `railway.memory.byte_seconds` metric is described as "memory usage integrated over time, as billed", which suggests the former.

## Related observations

- **Log levels:** Python's `logging.basicConfig` writes to stderr, and Railway marks stderr lines as `level=error`. Every `INFO:app.*` line (for example, three per gallery page view) therefore appears as an error in the Railway log view.
- **Original images in public metadata:** besides the sitemap, the artwork page's `og:image` (`app/routes_public.py`, `media.public_url`) also points at the full-size original, so link-preview crawlers fetch originals too.

## Queries

```text
# memory, 3 h means, per deployment (2026-11-29 → now, step 10800)
metric railway.memory.usage{service=ArtazzenDotCom} rollup avg | sum by deployment

# memory, per-minute maximum around the step (2026-12-12 17:50 → 19:10, step 60)
metric railway.memory.usage{service=ArtazzenDotCom} rollup max | sum

# CPU, daily mean per deployment (step 86400)
metric railway.cpu.time{service=ArtazzenDotCom} | sum by deployment | rate

# requests per hour, and bytes sent during the crawl (2026-12-12 18:31 → 18:34, step 0)
http{service=ArtazzenDotCom} rollup count
http{service=ArtazzenDotCom} rollup sum(tx_bytes)

# the crawler's sitemap request
http{service=ArtazzenDotCom path=/sitemap.xml}
```
