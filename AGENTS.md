# Reading Summarizer Platform

Saves the articles one person wants to read, scores and summarizes them, and emails the best ones. A portfolio project in data engineering (ELT) and GenAI.

## Commands
- `uv sync`: install.
- `just check` (or `uv run just check`): format, lint, types, tests. The tests need the dev database: `docker compose up -d --wait db`. Run it once before each pull request.
- `docker compose up`: the throwaway dev database and the app.

## Workflow
- Every feature goes through three skills: `feature-plan` until the owner approves the Pre-plan, then `feature-build`, then `feature-review`. A message that is only a link to a Pre-plan means: use `feature-build`.
- Build only from a Pre-plan page in Notion that the owner approved. No approval: stop and say so.
- Claude Code on the owner's computer has no connectors, so it cannot open Notion. Build in a cloud thread, or ask the owner to paste the approved Pre-plan.
- Small differences between plan and code: fix and note them. A change to scope, architecture, security, cost or production setup: stop and ask.
- New branch, tests first, pull request. Merge it yourself when CI is green and the independent review has no open finding, unless that would release unfinished work.
- Say "it works" only after checking the diff and the test results. Link both.
- Keep command output short.
- Important decisions go in `docs/decisions/` as ADRs.
- If only the owner can do a step, print the exact steps, where to do them, how to check them and how to resume.

## Safety rules
- This repo and its logs are public. Never commit or log article text, titles, email addresses, passwords or local folder paths. Jobs log only counts and ids.
- Development uses invented data only. Never use a production login, and never approve a release.
- Never ask for a secret in chat, and never write one in Notion or in code.
- No direct push to `main`, no force push, no table drops by hand.
- `.claude/settings.json` and `.claude/hooks/guard.py` enforce part of this in Claude Code on the owner's computer. A cloud thread in a Claude project does not apply them, so follow the rules above yourself.
- Only the owner changes the files under `.claude/`.
