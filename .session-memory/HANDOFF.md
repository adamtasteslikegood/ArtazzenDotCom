# Handoff

## 2026-12-26 · Artazzen search and chat

The user asked to start designing the interface for [ART-5](https://artazzen-dev.atlassian.net/browse/ART-5). The connected Jira site doesn't include this board. Use the user's request and the confirmed public API for this pass.

Work is in the sibling `ArtazzenDotCom-find` worktree on `feat/find-ui`, from `origin/dev` 5cfd511. That base lacks shared notes, so keep the existing session history here. The design is a local prototype. Keep hosting, gallery navigation and Cloudflare configuration unchanged.

The Search and Chat prototype is ready for local review. Commit `175d0e3` on `feat/find-ui` contains all six files under `docs/prototypes/find/`. The Jira updates and UI handoff are tracked separately on `docs/session-memory`. Neither update was pushed or deployed.

Next, from `ArtazzenDotCom-find`, run `../ArtazzenDotCom/.venv/bin/python docs/prototypes/find/preview.py` and open [the preview](http://127.0.0.1:8743/). See `docs/prototypes/find/README.md` there for the review steps. The local server handles browser requests because the API preflight omitted `Access-Control-Allow-Origin`. Hosting and browser access for a public UI remain undecided.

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
