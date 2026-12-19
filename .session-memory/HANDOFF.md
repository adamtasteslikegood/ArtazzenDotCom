# Handoff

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

Next: check #332 for outstanding feedback if still open. If merged, sync with `dev` and confirm the next gallery priority with the user.
