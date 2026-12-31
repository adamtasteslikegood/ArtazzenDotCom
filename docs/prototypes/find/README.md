# Artazzen Find

A local design study for artwork discovery. It runs independently of the gallery app.

## Preview

From the root of this worktree, with the gallery requirements installed, run

```sh
python docs/prototypes/find/preview.py
```

Open [the preview](http://127.0.0.1:8743/). Opening the HTML file directly only previews the layout. The page loads public artwork thumbnails and web fonts.

On startup and Shuffle, the loopback-only `GET /picks` handler reads the public gallery and checks up to four randomly selected artwork pages. It only returns entries with a matching thumbnail and a successful HTML detail response. Missing thumbnails lose their link and caption. An unavailable gallery leaves search and chat usable. Opening the page sends no AI Search requests.

This is a monitored development preview. Public gallery responses can be cached. A working detail link cannot establish current publication approval. [ART-9 / #363](https://github.com/adamtasteslikegood/ArtazzenDotCom/issues/363) tracks the release checks for withdrawn artwork, indexed results and prior chat turns. Keep the preview on loopback.

## Review the two flows

- **Search** — Pick “Golden blooms” or type a subject. Each card links to an artwork page. Multiple chunks from the same URL produce one card. Results follow Cloudflare's ranking and exclude non-artwork pages.
- **Chat** — Ask “Which works feature tulips?” and follow up with “What colors do they share?” Each answer shows up to three related works with an option to expand. These are retrieved pages, not verified citations for individual claims.
- **Switch modes** — Check that search results, questions and drafts survive switching. New chat resets the conversation. Reloading drops the page state.
- **Check the layout** — Try a phone width, switch themes and navigate with the keyboard. Each work should open the public gallery in a new tab.

## Live requests

Submitting a prompt or choosing a suggestion sends it to Cloudflare. Search sends a single message. Chat includes up to six preceding exchanges. The preview keeps history in page memory and uses no account token. The Stop control stops the browser waiting for a reply. An upstream request may still finish.

The public search endpoint returned `result.chunks`. Chat returned top-level `choices` and `chunks`. See [Cloudflare's public endpoint reference](https://developers.cloudflare.com/ai-search/api/search/public-endpoint/).

During the preview check, browser preflights lacked `Access-Control-Allow-Origin`. The loopback server relays only `POST /search` and `POST /chat/completions` to `https://find.artazzen.art`. Before publishing, choose the UI origin and verify its browser access. The preview is separate from the production gallery and its API host.

## Offline regression tests

From the repository root, after installing the gallery requirements, run

```sh
python -m playwright install chromium
python -m pytest -q tests/test_find_picks.py tests/test_find_browser.py
```

The tests serve the actual preview files in Chromium and intercept requests before they reach the network. They need no running server or Cloudflare credentials. CI installs Chromium before running pytest. A missing browser skips the browser cases only outside CI.

## Illustration

The built-in imagegen tool produced [blooms.png](blooms.png) as decorative artwork. The gallery cards use the artist's existing public images.

<details>
<summary>Generation prompt</summary>

Use case: illustration-story. Asset type: pair of original botanical margin illustrations for an art gallery search page, on transparent background. A landscape print, two separate botanical elements, one at far left, one at far right, with transparent vertical gutter at least 30% wide down the middle. Left: a huge cropped dahlia in three-quarter view, center facing right, tumbling richly layered sculptural curved petals, slim gracefully curving stem and two serrated leaves sweeping to the bottom left. Right: a striking tall open Japanese poppy in profile tilted up toward the left, flame-like creased petals and delicate stamens, one elegant curling bud on a thin tall arched stem and a couple of very finely dissected poppy leaves descending down to the right. Left and right flowers are different species and poses. Let blooms fill the height, cut off dramatically on outer left and right edges, stems extend off bottom. Clear negative space above. Monumental and graphic, fashion art direction, 19th century scientific botanical copperplate engraving reprinted in a single spot color of intensely saturated vermilion orange (#f05223) ink. Obsessively precise graceful swooping close thin hatched lines describe every curve, airy areas of negative space between the lines, high contrast areas of dense orange ink shadows, tactile engraved texture. Crisp, spare and sophisticated, only vermilion-orange ink on transparency. No white paper or rectangle, no other ink colors, no black, no watercolors, no text or letters or borders, no design mockup, no background.

</details>
