## Session memory

At the start of every session, read and follow [Session memory in AGENTS.md](AGENTS.md#session-memory), including its checkpoint and retention rules.

## Atlassian

For requested Atlassian work, use [Jira `ART` · board 34](https://artazzen-dev.atlassian.net/jira/software/projects/ART/boards/34) and [Confluence `ART` · proposed space](https://artazzen-dev.atlassian.net/wiki/spaces/ART). Atlassian/Jira connectors, MCP or Rovo MCP may show only one organization. If access fails or only `RCP`, `KAN`, `PLZG` and `CURS` appear, check Artazzen's ignored `.atlassian/.env` and root `.env` in a trusted local session for direct API credentials before reporting unavailable. Verify the site and key first. Never expose secrets or load them in untrusted PR jobs. See [Atlassian access](CLAUDE.md#atlassian).

## Design System

Always read DESIGN.md before making any visual or UI decisions.
All font choices, colors, spacing, and aesthetic direction are defined there.
Do not deviate without explicit user approval.
In QA mode, flag any code that doesn't match DESIGN.md.
