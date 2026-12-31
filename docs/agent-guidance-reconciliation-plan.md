# Agent guidance reconciliation plan

## 2026-12-29 review for [ART-25](https://artazzen-dev.atlassian.net/browse/ART-25)

Reviewed against `dev` at `d178d1a`. [CLAUDE.md](../CLAUDE.md#atlassian) owns the Artazzen access procedure. Verified [ArtaZzen Confluence](https://artazzen-dev.atlassian.net/wiki/spaces/ART) and [Kanban board 34](https://artazzen-dev.atlassian.net/jira/software/projects/ART/boards/34) on Dec 30. Both use key `ART`. No separate Codex or ChatGPT project instructions were found. Codex and Pi use the generated root file.

| File or scope                                                              | Discrepancy and disposition                                                                                                                                                                                                                           |
| -------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `CLAUDE.md`                                                                | Corrected the branch prefix, incomplete review pagination, single-module test command, missing admin authentication, pending-only response, monitoring description and obsolete release-gate setup step. Guarded the existing local environment file. |
| `AGENTS.md`                                                                | The snapshot matched its inputs but inherited their errors. Regenerated it with Atlassian instructions ahead of the lengthy imports.                                                                                                                  |
| `docs/agent-handbook.md`                                                   | Aligned Python with `pyproject.toml` (3.11+), corrected the admin probe and removed fixed assumptions about sandbox settings.                                                                                                                         |
| `BRANCHING_STRATEGY.md`                                                    | Updated the ruleset count, required checks, thread resolution on both branches and CI push trigger.                                                                                                                                                   |
| `.github/copilot-instructions.md`                                          | Replaced polling with event-driven intake. Distinguished the sidecar and settings write paths. Added Markdown, local configuration and the wider test suite.                                                                                          |
| `.github/instructions/code-review.instructions.md`                         | Restored SEO and Markdown in the layer list. The application-only scope still conflicts with the planning-document rule. The requested format and review timing remain preferences to verify.                                                         |
| `GEMINI.md`                                                                | Already included session memory, unlike the Dec 22 baseline. Added project access instructions.                                                                                                                                                       |
| `artazzen-design-system/project/GEMINI.md` and `project/uploads/GEMINI.md` | Local design exports lack later application guidance. Linked the root design source for application work and preserved the archived `GEMINI-6d253234.md` upload.                                                                                      |
| `DESIGN.md` and nested exports                                             | Root warns about incomplete tokens. The nested exports omit the accent algorithm and later accessibility guidance. Kept the originals for provenance.                                                                                                 |
| `.claude/agents/claude-md-guardian.md` and `.claude/settings.json`         | Corrected the automatic startup claim. The tracked hook only runs before Bash tool calls. No hook changes.                                                                                                                                            |
| `.claude/commands/enhance-claude-md/`                                      | Corrected the README's skill path and told the command to preserve the access section. Generic examples in `claudeforge-skill` remain reusable.                                                                                                       |
| `Readme.md`                                                                | Fixed environment-file overwrite, admin probes, test directory and the pending plus gallery response. Quick Start and Contributing are sections of this file.                                                                                         |
| `.session-memory/`                                                         | Updated the handoff for merged PR #332 and the Find review. Connector scope in earlier sessions is historical.                                                                                                                                        |

The local Claude validator flagged the original 384-line entry point against its 300-line recommendation. The [architecture reference](gallery-architecture.md) is now a separate import. The generated file still includes the full reference. The placeholder scan also matches ordinary references to the session TODO file.

## Original assessment

Baseline: tracked files on `dev` at `a461b84`, reviewed 2026-12-22. This is a
prioritized first pass, not a full validation of every skill example or local
user-level setting. The ranking reflects observed drift and review impact, not
file age. GitHub usage by model does not prove that other tools are unused.

### Findings, largest observed drift first

1. **`.github/instructions/code-review.instructions.md`** — `applyTo: "**"`
   makes this broad. It says to review only application code, but its calibration
   also asks for factual errors in `docs/` planning documents. It requests bold
   priority headers and a fixed comment format; GitHub's code-review tutorial
   says changing review-comment formatting is unsupported. Its re-review and
   exclusion instructions are preferences, not proven enforcement. Reconcile the
   scope with the maintainer, remove unsupported formatting directives, and test
   changed-line and resolved-thread behavior on representative PRs.

2. **`.github/copilot-instructions.md`** — the architecture says `watcher.py`
   does background polling and the pitfalls mention polling. `CLAUDE.md` describes
   event-driven intake, and `app/watcher.py` contains an ordered work queue. Verify
   against the intake tests and update the stale description. The new review section
   in this PR adds focused checks; the rest is deliberately left for reconciliation.

3. **`docs/agent-handbook.md` and generated `AGENTS.md`** — the handbook recommends
   Python >=3.10, while `pyproject.toml` declares >=3.11 and `CLAUDE.md` says 3.11+.
   `AGENTS.md` inlines that handbook and identifies `CLAUDE.md` plus imports as its
   source. Fix the source, regenerate rather than hand-edit the snapshot, and check
   it for drift. Its 821 lines also invite context pressure; trim shared guidance
   carefully rather than assuming every consumer will use every line.

4. **`.claude/agents/claude-md-guardian.md` and `.claude/settings.json`** — the
   agent claims automatic SessionStart invocation, but the tracked settings only
   configure a PreToolUse Bash hook for the PR-review nudge. A user-level hook could
   exist; confirm actual invocation before correcting the claim or changing hooks.

5. **`GEMINI.md`, `artazzen-design-system/project/GEMINI.md`, and
   `artazzen-design-system/project/uploads/GEMINI.md`** — the six-line design
   directives are identical. The uploaded `GEMINI-6d253234.md` repeats them but
   is not the conventional filename. Each scope has a `DESIGN.md`; verify which
   file the tool resolves and whether nested copies are intentional before deduping.
   Gemini use outside GitHub is unknown, so do not call these unused or delete them
   solely on the billing breakdown.

6. **`.claude/commands/enhance-claude-md/` and
   `.claude/skills/claudeforge-skill/`** — these are generic maintenance tooling and
   examples, not authoritative descriptions of this app. Usage and compatibility
   of the custom agent, command, skill, and hooks need a maintainer check. Likewise,
   `.copilot/skills/` is named in the exclusion list but has no tracked files on this
   baseline; an untracked or external installation was not assessed.

7. **`CLAUDE.md` and its imports (`docs/agent-handbook.md`, `DESIGN.md`,
   `BRANCHING_STRATEGY.md`)** — most relevant shared source in this pass. The
   architecture, media, intake and branch guidance are more current than the Copilot
   snapshot in the areas checked. The Python issue above is inherited through the
   handbook; this is not a certification that every route or claim is current.

## Proposed sequence and acceptance

1. Agree on ownership: keep runtime facts in `CLAUDE.md` and its maintained imports,
   with code, schemas and tests as evidence. Keep `AGENTS.md` generated. Give Copilot
   concise repository-wide risk checks and path-specific instructions only where
   needed; do not rely on an external link being followed during a review.
2. Correct the Python and intake discrepancies in the source documents, reconcile
   review scope and remove unsupported comment-format requirements. Align the
   review instruction file's layer list with the current `CLAUDE.md`, including
   the SEO and Markdown layers. Regenerate `AGENTS.md` and use the documented
   `--check` mode in CI; review the resulting diff rather than editing generated
   text directly.
3. Confirm which of the Gemini and Claude maintenance surfaces are actually used,
   how nested `DESIGN.md` resolves, and whether user-level hooks supply SessionStart.
   Retain, narrow, archive or remove copies only after that inventory; no deletion or
   hook change is proposed in this PR.
4. Test with small representative PRs covering auth/uploads, sidecar writes, media
   caching and a docs-only change. Compare actionable and repeated findings, not just
   comment count. Confirm the reviewer setting for custom instructions is enabled
   and inspect the head-branch behavior. Re-review suppression and cost reduction are
   hypotheses to measure, not guarantees. Preserve required checks and human review.
5. Assign an owner for the shared sources and revisit guidance when schemas, runtime,
   routes, intake, deployment or branch rules change. Acceptance: no contradictory
   Python or intake claims, generated guidance matches its sources, supported review
   instructions are concise, and representative reviews surface real regressions.

## References

- GitHub Docs, Adding repository custom instructions for GitHub Copilot:
  https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/add-custom-instructions/add-repository-instructions
- GitHub Docs, Using custom instructions to unlock the power of Copilot code review:
  https://docs.github.com/en/copilot/tutorials/customize-code-review#organizing-instructions-across-files
