# Agent Handbook

This guide summarizes how autonomous coding agents should work inside the ArtazzenDotCom repository. Keep it handy while you collaborate with the human maintainers.

## Mission Profile

- Deliver well-explained code or documentation improvements without breaking existing flows.
- Respect the FastAPI + Jinja2 architecture in the `app/` package (`main.py` is a thin entrypoint shim).
- Treat sidecar JSON files next to each image as the source of truth—the schema lives in `ImageSidecar.schema.json`.
- Preserve `Static/` capitalization; FastAPI mounts it at `/static`.

## Project tracking

For requested Atlassian work, use [Jira `ART` · board 34](https://artazzen-dev.atlassian.net/jira/software/projects/ART/boards/34) and [ArtaZzen Confluence `ART`](https://artazzen-dev.atlassian.net/wiki/spaces/ART). Atlassian/Jira connectors, MCP or Rovo MCP may show only one organization. If access fails or only `RCP`, `KAN`, `PLZG` and `CURS` appear, check Artazzen's ignored `.atlassian/.env` and root `.env` in a trusted local session for direct API credentials before reporting unavailable. Verify the site and key first. Never expose secrets or load them in untrusted PR jobs. See the **Atlassian** section of the repository's `CLAUDE.md` or generated `AGENTS.md` for the read-only checks.

## Daily Workflow

1. **Understand the request.** Confirm whether it is a code change, doc update, or review. Ask clarifying questions only when truly needed.
2. **Check the repo state.** Assume the working tree may be dirty—never revert changes you did not introduce.
3. **Plan first.** Use the planning tool for any non-trivial task (multi-file edits, new features, refactors). Skip it only for the simplest 1–2 step requests.
4. **Work incrementally.** Prefer `apply_patch` for manual edits. Do not run destructive git commands or rely on global `cd`; set `workdir` on shell calls.
5. **Validate.** Run targeted commands when possible (formatters, scripts, manual curl checks). If sandboxing blocks a critical command, request approval with a clear justification.

## Coding Standards

- Python code follows PEP 8, uses type hints, and logs through `logging.getLogger(__name__)`.
- Functions use `snake_case`; classes use `PascalCase`.
- Sidecar files must conform to `ImageSidecar.schema.json` (the authoritative source). Required fields: `title`, `description`, `ai_generated`, `ai_details`, `status`, `detected_at`.
- Template filenames stay aligned with existing naming (`index.html`, `reviewAddedFiles.html`, etc.).

## Documentation & Communication

- Write concise, actionable commit-ready descriptions even if you are not creating the commit.
- In final responses: lead with the change explanation, cite files as `path:line`, and offer natural next steps (tests, review reminders) when relevant.
- Summaries should be informative yet brief; avoid dumping entire file contents.

## Tooling Expectations

- Python ≥3.11 required (virtual env: `python -m venv .venv` → `source .venv/bin/activate`).
- Install dependencies with `pip install -r requirements.txt`.
- Set `ADMIN_PASSWORD` in the ignored local `.env`, start `uvicorn main:app --reload --env-file .env` and visit `http://127.0.0.1:8000/`.
- Local admin probes require HTTP Basic authentication. Use `curl --user admin http://127.0.0.1:8000/admin/api/new-files`, replacing `admin` if the server uses a different `ADMIN_USERNAME`. Enter the password at the prompt. See **Testing** in `CLAUDE.md` for the upload and config checks.
- Sidecar management CLI: `python manage_sidecars.py validate`.

## Testing & Quality

- Run `pytest` for the automated test suite; CI also runs `ruff check`, `black --check`, and `npx prettier --check`.
- When adding tests, prefer `pytest` + `httpx` in `tests/test_*.py`, keeping runs fast and isolated.
- Watch for regressions in gallery view (`/`), admin dashboard (`/admin`), upload flow, metadata persistence, and SEO output (`/robots.txt`, `/sitemap.xml`, `/llms.txt`, canonical/OG/Twitter tags, JSON-LD).

## Sandbox & Approvals

- Check the active session's filesystem, network and approval settings. Request escalation only when necessary and supported, with a one-sentence justification.
- Never execute GUI apps or destructive commands without explicit user direction.
- If unexpected repo changes appear mid-task, stop and ask how to proceed.

Stay deliberate, keep communication tight, and ensure each hand-off leaves the repository healthier than you found it.
