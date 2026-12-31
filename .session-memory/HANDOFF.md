# Handoff

## 2026-12-31 · Artazzen guidance and Confluence

The [ART-25](https://artazzen-dev.atlassian.net/browse/ART-25) branch `docs/ART-25-artazzen-atlassian` starts from `dev` at `d178d1a`. It updates the [agent guidance](../CLAUDE.md#atlassian) for the published [ArtaZzen space](https://artazzen-dev.atlassian.net/wiki/spaces/ART). The connector covers Jira and Confluence. The local credential fallback remains optional. The [ART board](https://artazzen-dev.atlassian.net/jira/software/projects/ART/boards/34) has a shortcut in Confluence and Jira work items link back to the live docs.

The user confirmed that Jira's **Docs** tab links to ArtaZzen. The connector returned both resources and the live Jira macros but did not expose the tab setting. Use the existing connection. See the [agent guidance audit](../docs/agent-guidance-reconciliation-plan.md) for unrelated review and design discrepancies.

## 2026-12-26 · Artazzen search and chat

The user asked to start designing the interface for [ART-5](https://artazzen-dev.atlassian.net/browse/ART-5). The connector was scoped to another site during that session.

[PR #354](https://github.com/adamtasteslikegood/ArtazzenDotCom/pull/354) carries the prototype on `feat/find-ui`. The Dec 29 review handoff reports six unresolved threads at `a08708f`. Compare the user's Cloudflare evidence before drafting replies. [PR #332](https://github.com/adamtasteslikegood/ArtazzenDotCom/pull/332) merged the Jira and UI handoff.

The Artazzen.com design file is [Garden Ink · 09 · Find](https://app.paper.design/file/01M9T7CTWE8Q61TPF71PNCDW2V/Pa6). Compare the light and dark screens with the [preview README](https://github.com/adamtasteslikegood/ArtazzenDotCom/blob/feat/find-ui/docs/prototypes/find/README.md). Paper uses Archivo for the unavailable Clash Grotesk. Two saved picks at `175d0e3` returned 404, so the canvas uses current gallery works.

Next, check out `feat/find-ui` or PR #354. In that checkout, activate its virtual environment, run `python -m pip install -r requirements.txt`, then `python docs/prototypes/find/preview.py`. Open [the local preview](http://127.0.0.1:8743/). The local server relays browser requests because the API preflight omitted `Access-Control-Allow-Origin`. Hosting and browser access for a public UI remain undecided.

## 2026-12-25 · Jira setup complete

The requested [Artazzen.com Kanban board](https://artazzen-dev.atlassian.net/jira/software/projects/ART/boards/34) uses key `ART` and company-managed software settings. The pre-existing team-managed space `ARTZN` remains separate. No migration was requested.

The [ART backlog](https://artazzen-dev.atlassian.net/issues/?jql=project%20%3D%20ART%20ORDER%20BY%20key%20ASC) now covers ART-1 through ART-52. Both batches were for tracking only. Before adding items, compare with [the issue mapping](PROGRESS.md) and recheck changes since GitHub dev `5cfd511`. The backend proposal and edge trials still need decisions. No search trial or deployment was run.

## 2026-12-19 · docs/session-memory · base b59d703 (origin/dev)

The goal is to resume after time away without reconstructing a conversation from GitHub. This session established the shared notes and agent guidance, not a new gallery feature. No product priority was chosen.

- Keep useful planning, side questions and reversals even without code changes. ~~Require a planning interview after setup~~ → onboarding should end at a useful stopping point. A failed run must not replace good context with errors.
- The portable setup skill owns the three shared files. Pi onboarding calls it. Both skills are user-installed outside this repo; [the protocol](../AGENTS.md#session-memory) works without them.
- The original checkout was on `chore/add_DS_Store_2gitignore`. Local `dev` also contained 4f76139, not in the fetched remote base. Its ignore change and the resulting untracked Finder files are unrelated; leave them alone.

## Where to resume

- Gallery: [Readme](../Readme.md), `app/factory.py`, `app/routes_public.py`, `app/routes_admin.py`. Artwork metadata lives in JSON sidecars. The [upscaler](../services/upscaler/README.md) runs separately.
- [Edge roadmap](../docs/edge-architecture-roadmap.md) records step 0 measurement starting Dec 16. GitHub published v0.8.0, but a release does not prove deployment or cache purge. [Backend roadmap](../docs/backend-refactor-roadmap.md) is a proposal; [PLAN.md](../PLAN.md) is historical.
- [Project backlog](../TODOS.md) lists a preview setup deadline. Its Dec 16 status may be stale. No infrastructure was inspected or changed. See [TODO](TODO.md) for follow-ups, not authorization to act.

Shared memory was submitted to `dev` in [PR #332](https://github.com/adamtasteslikegood/ArtazzenDotCom/pull/332). Tooling development continues separately, not in this gallery repo.

The earlier session memory review is tracked in [TODO](TODO.md).
