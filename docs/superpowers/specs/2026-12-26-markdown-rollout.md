# Markdown delivery on gallery URLs

**26 Dec 2026 · integration in progress.** A reader should be able to save a
public page as Markdown, follow its links on the same deployment and see only
what a browser can see. Keep HTML cached at the edge. Neither a Worker nor an
AI Search crawl is needed to ship this.

[Edge roadmap](../../edge-architecture-roadmap.md) ·
[Next: AI Search](2026-12-26-ai-search.md) ·
[Paper 07](https://app.paper.design/file/01M9T7CTWE8Q61TPF71PNCDW2V/Pc4)

## Starting point

- [Gallery PR #351](https://github.com/adamtasteslikegood/ArtazzenDotCom/pull/351)
  added `/llms.txt` on `dev`. A staging GET returned `200 text/plain`,
  `Cache-Tag: pages` and `s-maxage=300`. It links to canonical pages under
  `SITE_URL`, not to Markdown files. This proves discovery on staging, not
  negotiation, edge caching or a production release.
- [Gallery PR #348](https://github.com/adamtasteslikegood/ArtazzenDotCom/pull/348)
  is the earlier `0.2.0` integration, open and conflicting at this checkpoint.
  [Gallery PR #352](https://github.com/adamtasteslikegood/ArtazzenDotCom/pull/352)
  is the proposed replacement on current `dev`, not a second layer to install.
- At the start of the trial, [PyPI](https://pypi.org/project/md4a-fastapi/)
  listed `0.2.0`. Upstream [dev at the time](https://github.com/adamtasteslikegood/md4a-fastapi/tree/2d48d4509ab5a2d0da0d7569b9cd3611c64d70da)
  did not include [md4a-fastapi PR #67](https://github.com/adamtasteslikegood/md4a-fastapi/pull/67).
  `0.3.0` is the target, not a guarantee of contents or publication. Resolve
  the refs again before testing; record full revisions with the results.

**Local evidence, not edge evidence.** These checks ran on the unmerged
integration submitted as [PR #352 at `a1f18f0`](https://github.com/adamtasteslikegood/ArtazzenDotCom/commit/a1f18f03d7b7e79b51fe44d36941156516373d60),
not on its `dev` base `5cfd511` alone. Each of two isolated Uvicorn servers
passed 81 GET checks: upstream
`dev` (`2d48d45`) first, then the [#67 candidate](https://github.com/adamtasteslikegood/md4a-fastapi/commit/1d1b00d3460fd876a89f89956c23d39ecdef6ced).
Both served the five page types in both orders and reflected an edit,
withdrawal (404) and restoration (200). Both kept `Content-Signal` and
`Vary: Accept` on repeat requests. HTML carried the `pages` tag; Markdown
was `no-store` and untagged.

The gallery's [synchronous adapter](https://github.com/adamtasteslikegood/ArtazzenDotCom/blob/a1f18f03d7b7e79b51fe44d36941156516373d60/app/markdown.py)
converts each request without a body store. In a **separate middleware-only
control**, the second `dev` request hit the store and lost the origin
policy/cache headers; the candidate ran the origin again and retained them.
Neither test used a released `0.3.0` wheel.

## One renderer, two representations

Keep the decision at the public page boundary in
[`_page`](../../../app/routes_public.py), **after** the normal route has
checked visibility and built its Jinja context. Negotiate only GETs for `/`,
`/collections`, `/collections/{slug}`, `/artwork/{filename}` and `/join`.
Render once. Convert successful HTML in a sync worker thread, not on the
event loop. Keep titles, descriptions, breadcrumbs, series and useful links;
drop scripts, dialogs and repeated controls. Escape catalog text and link
attributes so quotes, brackets or newlines cannot create new links or metadata.
Do not add `.md` paths or assume `rel="alternate"` discovery.

**The gallery owns the headers.** The route sets `Vary` and chooses the
cache policy. [Security middleware](../../../app/security.py) supplies the
configured public `Content-Signal` when absent. Do not set a competing
converter default. [CacheTagMiddleware](../../../app/media.py) can downgrade
a tagged render crossing a change to `no-store` and remove its tag before
headers go out; after that it queues another purge when the body finishes
if purge is configured. Keep these safeguards outside conversion.

The upstream [middleware](https://github.com/adamtasteslikegood/md4a-fastapi/blob/2d48d4509ab5a2d0da0d7569b9cd3611c64d70da/md4a/middleware.py)
looks in its body store, then a provider, then the application. The first two
can skip the route. The public entry points `add_md4a`,
`MarkdownForAgentsMiddleware` and `MarkdownForAgentsWSGIMiddleware` do
**not** export a standalone negotiator/converter. Keep private helper use
inside the pinned adapter and recheck it at every upgrade.

If testing middleware, start with an empty isolated store, no provider and
`cache_responses=False`; disabling writes does not disable reads. Set policy
at the app boundary: `content_signal` is a fallback for converted, provider
and store responses, not native Markdown. The change in #67 skips storing
converted or native responses that carry `Content-Signal`, `Cache-Control` or
`Cache-Tag`. It does not replay arbitrary headers, clear earlier entries or
purge a CDN. Test middleware separately from the gallery.

## Acceptance matrix

Run against approved, hidden, pending and missing fixtures. Compare status,
media type, **body**, headers and links, not just a successful response code.
Use GET, not `curl -I`. For example, from the local checkout under test:

```sh
page=http://127.0.0.1:8000/collections
curl -si -H 'Accept: text/html' "$page"
curl -si -H 'Accept: text/markdown' "$page"
curl -si -H 'Accept: text/markdown' "$page"
curl -si -H 'Accept: text/html' "$page"
```

| Request or change                                                          | Required result                                                                                                                                                                                                                                                                                      |
| -------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Browser `Accept`, absent header, `*/*`, `text/*` or `text/markdown;q=0`    | HTML, including on an artwork URL ending in `.jpg`. No user-agent sniffing.                                                                                                                                                                                                                          |
| `Text/Markdown`, or `text/html, text/markdown;q=0.2`                       | UTF-8 `text/markdown`, no HTML shell. The first explicit Markdown range decides (`q` defaults to 1, must be positive); no preference ranking against HTML. Test repeated fields in order, including a first refusal.                                                                                 |
| Both formats, twice, then alternate                                        | Merge `Accept` into `Vary` on both; keep existing values. HTML retains `public, max-age=0, s-maxage=604800` (300 without purge) and `Cache-Tag: pages` at origin. Markdown: `Cache-Control: no-store`, no page tag or reused HTML validators; byte length correct if present.                        |
| Default, custom and empty `CONTENT_SIGNAL`                                 | Both formats on every read match the site's policy and app `robots.txt` line. Default: `search=yes, ai-input=yes, ai-train=no, use=reference`. Empty omits both. Preserve security headers. No second CDN converter supplying another policy.                                                        |
| Local, preview and release hosts                                           | Internal navigation, images and Markdown frontmatter image resolve on the serving deployment, not a hard-coded production host. Use a trusted origin, encode reserved filename characters once, preserve `?from=` and `#series-…`. Keep HTML canonical metadata and discovery URLs under `SITE_URL`. |
| `/llms.txt`, `/robots.txt`, `/sitemap.xml`, assets, redirects and non-GETs | Native status and media type even with Markdown requested. Discovery lists only eligible entries; check approved membership changes. No conversion of XML, text, JSON, images or errors.                                                                                                             |
| `/admin`, admin originals, unknown or non-public work                      | Admin remains authenticated and `no-store`, never converted. Missing, hidden or pending details return 404 at origin without public page caching. Unknown paths may be blocked at the edge. No successful private response via negotiation.                                                          |
| Public images, including stale tokens and missing previews                 | With public originals disabled, only fresh approved derivatives. An old token may redirect only after approval and freshness checks. Unapproved, missing and original image requests: 404 `no-store` at origin. No fallback to originals in either format.                                           |

## Rollout and stop conditions

1. **Local first.** Pin the latest upstream `dev` commit in an isolated
   environment on current gallery `dev`. Run the gallery tests and the matrix
   on Uvicorn with safe fixtures. Compare any unmerged fix in a **second**
   environment. Repeat after an edit and withdrawal, including a render in
   flight. Record which SHA produced each result; a candidate pass is not a
   pass for `dev`.
2. **New integration PR → Railway preview.** Use the tested immutable pin,
   never a floating branch. Match the deployed commit to the PR head. Follow
   the [preview runbook](../../../.railway/README.md); no production data,
   purge credentials or paid AI calls. Repeat the matrix on populated pages.
   An empty gallery cannot verify image links or removal. Validate origin
   behavior here, not cache hits.
3. **Isolated Cloudflare test, only with approval.** Recheck an unused
   first-level sibling on `artazzen.art`, separate from Search, the apex and
   production. Verify preview ownership, TLS at both hops and no redirect to
   production. Scope the test rules to this host. Reproduce public HTML
   eligibility first, then put **Bypass cache last** for requests to those
   pages where any `Accept` field contains `text/markdown` case-insensitively.
   Bypassing a `q=0` request is harmless; converting it is not.
   [Last matching eligibility wins](https://developers.cloudflare.com/cache/how-to/cache-rules/order/).
   [`Vary` alone is insufficient by default](https://developers.cloudflare.com/cache/concepts/cache-control/):
   `no-store` prevents storing Markdown but cannot undo an earlier HTML hit.
4. **Prove both directions.** At one edge location use the same URL without
   cache busters. From cold, request HTML twice to a HIT, Markdown twice, then
   HTML again. Start cold again with Markdown twice, then HTML twice to a HIT,
   then Markdown. Repeat mixed case, opt-out and a real `?from=` context.
   Record `CF-Cache-Status`, `Age` if present, type, policy and a body marker.
   Require normal HTML hits and Markdown reaching the origin every time.
   Match each Markdown GET to a test-origin count, not a cache label alone. A bypass can
   show [DYNAMIC](https://developers.cloudflare.com/cache/how-to/cache-rules/settings/);
   a MISS alone is not proof. Check tags at origin:
   [Cloudflare strips them](https://developers.cloudflare.com/cache/how-to/purge-cache/purge-by-tags/).
5. **Drill removal.** Warm an approved detail, related lists, discovery and
   previews. Edit, then withdraw via admin. Check fresh Markdown immediately
   and verify the `pages` and affected image purges independently on the
   isolated host. Purges are queued; a successful save is not confirmation.
   Without test purge capability mark this unverified, not passed. Recheck old
   URLs, both formats and delayed fills; deny the old revision in any
   [search index and answer cache](2026-12-26-ai-search.md#publish-and-withdraw).
6. **Release separately.** Verify the published wheel and required behavior,
   replace the temporary pin with the exact PyPI version and repeat local
   and Railway tests. **Do not promote to production unless steps 3–5 pass
   on the isolated Cloudflare host with that release candidate.** A direct
   Railway preview is not a substitute. Require a reviewed production bypass
   **before** exposing negotiation. Purge pre-negotiation pages so old HTML
   without `Vary: Accept` does not survive. Confirm the [originals cutover](../../../Readme.md#environment-variables)
   safeguards. `dev` goes to staging; only a separately approved `main`
   release goes to production. Repeat the public smoke tests after release.

**Hold** if the edge test is not authorized or cache and purge checks remain
unverified. **Stop or roll back** on wrong variants, stale policy, unsafe links
or failed withdrawal. Keep the bypass, block affected reads if necessary, restore the
last safe HTML-only build, discard trial stores and confirm page and affected
image eviction. A policy change also needs the [policy purge](../../../CLAUDE.md#cloudflare-cache-purge).
Verify both request types and withdrawn URLs before relaxing safeguards.
Remove temporary rules, routing and domain bindings when testing ends.
