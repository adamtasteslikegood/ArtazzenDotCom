# Progress

## 2026-12-19 · Session memory onboarding

- Started from remote dev b59d703 (release preparation PR #330). GitHub showed no open PRs at baseline. Open issues included #176 and #280 (AI metadata races), #284 (upscaler color conversion) and #305 (seed logs). Recheck before prioritizing.
- Split Pi onboarding from portable memory setup so other harnesses can use the protocol independently. Chose tracked project notes, local Pi notes and a rolling three-to-five-session history rather than raw chat excerpts.
- Added guidance through CLAUDE.md and a pointer from GEMINI.md. Pi's skill loader recognized both local skills without diagnostics. Installation is not part of the repository.
- Checked generated guidance, Markdown formatting, links and Git visibility: the three shared files are visible and only the Pi notes are excluded. No application changes. Before the branch backup, `tests/test_main.py` passed (320 passed, 1 skipped), as did Ruff, Black and registry validation (0 images). The broad Prettier glob flagged only the generated pytest cache.
- Pushed f9340e5 to `docs/session-memory` and opened PR #332 against `dev`. No merge or deployment was requested.
