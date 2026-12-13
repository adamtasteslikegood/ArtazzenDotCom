# Investigation: production memory on Railway (December 2026)

Status: **open** — evidence gathered from Railway metrics and logs; RSS vs. page-cache split not yet measured on the container.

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

1. **CPU fell about sixfold** with 0.6.0 (0.011 → 0.0018 cores). This is the removed polling.
2. **The "half a GiB" belongs to 0.5.0.** 0.5.0 ran about 85 MB above 0.4.0. 0.6.0 recovered that and idled about 90 MB below 0.4.0 until the event below. What 0.5.0 added that raised memory is still unexplained. That release shipped the 2560 px enlarged-view derivatives, the upscaler link and the AI model catalog.
3. **The first-hour maximum of 691 MB** under 0.6.0 is the one-time WebP regeneration announced in the 0.6.0 changelog rollout notes. Memory was back under 240 MB within three hours.

## The step from ~192 MB to ~289 MB on 2026-12-12

Per-minute maximum memory was flat at 192.36 MB until **18:32 UTC**, then rose to 255 → 277 → 288.67 MB within three minutes, and has stayed between 288 and 293 MB since.

What happened at that time, from the HTTP and runtime logs:

- 18:31:17 UTC: `GET /sitemap.xml`, User-Agent `meta-webindexer/1.1` (Meta's sharing crawler).
- 18:31:32 → 18:33:44 UTC: one `GET /images/v<token>/<original>` about every 2.5 s, covering every approved artwork in the sitemap's `<image:image>` entries. Those entries pointed at the full-size originals.
- Bytes sent by the service between 18:31 and 18:34: **97,719,640** (~97.7 MB). Memory rose by **~96.3 MB**.

`/images` is served by `media.PublicImageFiles`, a Starlette `StaticFiles` subclass. Starlette's `FileResponse` streams a file in chunks and never loads it whole. Streaming 54 files cannot grow the Python heap by about 96 MB, so the metric most likely includes the kernel page cache charged to the container's cgroup, not only process RSS. Supporting observations:

- Later hours with heavy traffic (1,109 requests at 2026-12-13 02:00 UTC, 1,083 at 06:00 UTC) moved memory by 0 MB and +3.6 MB. A repeat read of cached files adds nothing.
- Under 0.4.0, a step from ~280 to ~373 MB held for about 30 hours and then decayed back to ~283 MB. Reclaimable cache behaves this way; a leak does not.

This is an inference. Railway's documentation does not say whether `railway.memory.usage` includes file cache.

## Pending evidence

On the production container (`railway ssh`), capture:

```sh
grep -E 'VmRSS|VmHWM' /proc/1/status          # the app's resident memory (PID 1 may be the shell; use the uvicorn PID)
grep -E '^(anon|file|active_file|inactive_file) ' /sys/fs/cgroup/memory.stat
cat /sys/fs/cgroup/memory.current
```

If `file` accounts for most of the gap between `memory.current` and uvicorn's `VmRSS`, the inference above holds.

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
