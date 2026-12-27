# Reading Summarizer Platform

Saves the articles I want to read, scores and summarizes them with a free AI API, and emails me the best ones. A portfolio project in data engineering (ELT) and GenAI.

Status: project setup in progress. No real data is processed yet.

## Run it

Needs Docker and [uv](https://docs.astral.sh/uv/).

```bash
uv sync              # install
uv run just check    # format, lint, types, tests
docker compose up    # throwaway Postgres and the app
```

## Security of the coding agent

`.claude/settings.json` limits Claude Code on the developer's computer: it works only inside this folder, cannot read secret files, cannot use connectors, and asks before network, install and Docker commands. These limits are one layer, not a wall. Cloud threads in a Claude project do not apply them.
