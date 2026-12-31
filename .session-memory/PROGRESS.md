# Progress

## 2026-12-31 · Jira Docs linked

- The user confirmed the [ART board](https://artazzen-dev.atlassian.net/jira/software/projects/ART/boards/34) Docs tab links to [ArtaZzen](https://artazzen-dev.atlassian.net/wiki/spaces/ART). Rechecked the board, space, three folders, live Jira macros and backlinks from ART-1 and ART-5. The graph query returned no space relationship even after UI confirmation. An empty result alone cannot establish the Docs tab state.

## 2026-12-30 · ArtaZzen Confluence and API access

- Added an [optional template](../.atlassian/.env.example) so project API credentials can live in an ignored `.atlassian/.env` separate from the gallery's runtime environment. Existing root `.env` settings remain supported. Both paths are ignored in the original and documentation checkouts.
- After reconnection, the connector granted Jira and Confluence access to `artazzen-dev.atlassian.net`. Verified company-managed Kanban board 34 and created [ArtaZzen](https://artazzen-dev.atlassian.net/wiki/spaces/ART). Read back the homepage, GitHub documentation, Delivery and Design and architecture folders, five repository guides and [Garden Ink reference](https://artazzen-dev.atlassian.net/wiki/spaces/ART/pages/3997726).
- [ART delivery review](https://artazzen-dev.atlassian.net/wiki/spaces/ART/pages/3866625) and [Find checks](https://artazzen-dev.atlassian.net/wiki/spaces/ART/pages/3801092) are live docs with Jira macros. The queries returned 52 and seven items respectively. Verified eleven distinct Jira work items link back to the docs, plus a Confluence board shortcut.

## 2026-12-29 · ART guidance and Confluence preparation

- Used a separate worktree from `origin/dev`. Preserved the other checkout's Find review notes. The [PR #332 preview thread](https://github.com/adamtasteslikegood/ArtazzenDotCom/pull/332#discussion_r5061277585) was resolved and the PR merged.
- Reviewed the active instruction files, confirmed that Codex reads generated `AGENTS.md`, added site and credential checks in the sources and regenerated the snapshot. Checked the GitHub rulesets and event-driven intake against current code.
- Verified the Find palette on [Paper page 09](https://app.paper.design/file/01M9T7CTWE8Q61TPF71PNCDW2V/Pa6). The connector did not grant the Artazzen site. No Confluence creation, Jira link or theme was verified.
- Prepared `ArtaZzen-Confluence.zip` outside the repo with a homepage, five GitHub guides, two Jira review drafts and the design reference. Verified the archive, repository links and two ART query definitions offline. The [guidance audit](../docs/agent-guidance-reconciliation-plan.md) records remaining review-policy and design discrepancies.
- Moved the gallery architecture reference to an import after the Claude validator flagged the entry point length. Verified generation, formatting and the complete inlined reference.
- Checked the Atlassian content format guide and added native HTML fragments to the local package in `confluence-drafts.json`. Confirmed two Jira query macros and 11 distinct issue targets offline. The Find UI uses ART-5. ART-6 compares Paper boards 06–08 with the edge roadmap. The gallery publishes on **Approve & Save**. The edge guide now covers both cache warm-up orders. Recheck the space instructions and published links once signed in.

## 2026-12-26 · Cloudflare AI Search UI

- Confirmed the public domain `find.artazzen.art` points to the `artazzen.com` crawler. Interpreted `/searc` as `/search`. Public search returned `result.chunks` with duplicate gallery hits. Chat returned top-level `choices` and `chunks`. Use unique artwork page metadata for image links.
- Built a standalone prototype on `feat/find-ui`. Search groups chunks by artwork URL. Chat supports follow-ups, expandable related works and a reset. The opening picks use eight public thumbnails. The gallery app and Cloudflare configuration were unchanged.
- Both live POST routes worked through the local preview server. Headless checks covered nine viewport widths, duplicate and off-site links, switching modes, chat reset, empty results, rate limits and malformed responses. Fixed a duplicate Shuffle ID. Ruff, Black, JavaScript syntax and README formatting passed.
- At handoff, `origin/dev` had advanced three documentation commits to `81ecf96`. The [AI Search proposal](https://github.com/adamtasteslikegood/ArtazzenDotCom/blob/81ecf96/docs/superpowers/specs/2026-12-26-ai-search.md) describes a separate retrieval trial. The UI checks did not measure retrieval quality or establish image indexing.
- Committed the prototype locally as `175d0e3` on `feat/find-ui`. Kept the Jira history through ART-52 and the UI handoff together on `docs/session-memory` as requested.
- Pushed both branches, opened [draft PR #354](https://github.com/adamtasteslikegood/ArtazzenDotCom/pull/354) against `dev` and verified [#332](https://github.com/adamtasteslikegood/ArtazzenDotCom/pull/332) was open. Updated the resume instructions for a fresh checkout. At `175d0e3` the [upscaler test](https://github.com/adamtasteslikegood/ArtazzenDotCom/actions/runs/51966079145/job/160670021752) found a file left in staging. Railway skipped the preview after CI failed.
- Added [Find in Garden Ink](https://app.paper.design/file/01M9T7CTWE8Q61TPF71PNCDW2V/Pa6) with light and dark layouts, 12 artboards and six reusable components. Verified component variants and corrected dark text contrast. The public thumbnails and detail pages for Ghost Pipe and Sunlit Stems Against Blue returned 404 during review.

## 2026-12-25 · Artazzen.com Jira space

- Created `ART` on artazzen-dev.atlassian.net. Verified the company-managed software type in Jira's directory and opened [Kanban board 34](https://artazzen-dev.atlassian.net/jira/software/projects/ART/boards/34) with Jira's default columns. Skipped invitations, agents and integrations.
- First batch (ART-1–20) grouped work under [Markdown and AI Search](https://artazzen-dev.atlassian.net/browse/ART-1), [navigation and discovery](https://artazzen-dev.atlassian.net/browse/ART-2) and [intake and print](https://artazzen-dev.atlassian.net/browse/ART-3).
- Checked merged [PR #268](https://github.com/adamtasteslikegood/ArtazzenDotCom/pull/268) for fresh preview #317 and [PR #350](https://github.com/adamtasteslikegood/ArtazzenDotCom/pull/350) for Dec 17–23 measurements. [PR #319](https://github.com/adamtasteslikegood/ArtazzenDotCom/pull/319) addressed #305. Skipped these completed items.
- Second batch (ART-21–52) compared GitHub dev `5cfd511`, active proposals and all 11 open issues with existing ART work. GitHub #46 → ART-24, #121 → ART-21, #129 → ART-19/20, #173 → ART-15, #174 → ART-14/22/23, #176 and #280 → ART-16, #226 → ART-18, #262 → ART-13, #284 → ART-17. No new ticket for #305.
- ART-25 covers agent instructions, [ART-26](https://artazzen-dev.atlassian.net/browse/ART-26) and ART-27–33 cover the backend proposal, ART-34–39 cover prompt guidance and upscaler checks, ART-40–44 cover gallery design and deferred reader errors, ART-45–52 cover edge, search, release and memory follow-ups. Verified all 52 titles, types, Backlog states and unassigned fields against Jira's project list.

## 2026-12-19 · Session memory onboarding

- Started from remote dev b59d703 (release preparation PR #330). GitHub showed no open PRs at baseline. Open issues included #176 and #280 (AI metadata races), #284 (upscaler color conversion) and #305 (seed logs). Recheck before prioritizing.
- Split Pi onboarding from portable memory setup so other harnesses can use the protocol independently. Chose tracked project notes, local Pi notes and a rolling three-to-five-session history rather than raw chat excerpts.
- Added guidance through CLAUDE.md and a pointer from GEMINI.md. Pi's skill loader recognized both local skills without diagnostics. Installation is not part of the repository.
- Checked generated guidance, Markdown formatting, links and Git visibility: the three shared files are visible and only the Pi notes are excluded. No application changes. Before the branch backup, `tests/test_main.py` passed (320 passed, 1 skipped), as did Ruff, Black and registry validation (0 images). The broad Prettier glob flagged only the generated pytest cache.
- Pushed f9340e5 to `docs/session-memory` and opened PR #332 against `dev`. No merge or deployment was requested.
