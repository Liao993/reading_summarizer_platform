# Reading Summarizer Platform

Saves the articles I want to read, scores and summarizes them with a free AI API, and emails me the best ones. A portfolio project in data engineering (ELT) and GenAI.

Status: project setup in progress. No real data is processed yet.

## Run it

Needs Docker and [uv](https://docs.astral.sh/uv/).

```bash
uv sync                             # install
docker compose up -d --wait db      # throwaway Postgres
uv run just check                   # format, lint, types, tests
docker compose up --build app       # create the tables, load five invented articles
docker compose down                 # throw the database away
```

Running the load again adds nothing:

```bash
docker compose run --rm app
```

## Collect from Notion

`collect` copies new and changed pages of the Reading List into `raw_items`, then rebuilds `items` from the newest row of each page. A second run adds nothing. It needs `DATABASE_URL`, `NOTION_TOKEN` and `NOTION_READING_LIST_ID`, and prints counts and ids only.

A page saved without a title gets one made from its link. The app copes with what phones and browsers save: text on a subpage is read, a shared line of text gives the link, and the message a site shows when it blocks a visitor is dropped before the page is stored.

## Summarize

`summarize` asks Gemini for a summary of up to three items that are ready, and writes it back to the Reading List. `run` does `collect` and then `summarize`. Both also need `GEMINI_API_KEY`.

- Pasted text of at least 200 characters, links aside, is used. Without it, a public web page is opened: https only, following `robots.txt`, never `medium.com` or `linkedin.com`. After two failed tries the item is listed by its title.
- Links and email addresses are removed from the text before it is sent.

## Release to production

A merge that changes the app starts the **Release** workflow. It first shows the SQL, then waits. Nothing changes until the owner chooses **Review deployments** and approves the `production` environment. It then updates the tables, checks that they exist and publishes the image as `released`.

- The production password lives only in Neon and in that protected environment.
- The workflow refuses to release if the environment has no required reviewer.
- A migration runs in one transaction, so a failed release leaves no half change.
- To go back, start **Release** by hand with the full commit id of an earlier release in `go_back_to`. Tables stay until a new migration removes them.

## The job

The **Job** workflow runs `run` from the released image. It is started by hand for now. It uses the `production-job` environment, which holds `DATABASE_URL` (the limited `reading_job` login), `GEMINI_API_KEY`, `NOTION_TOKEN` and `NOTION_READING_LIST_ID`. See `docs/decisions/ADR-004-scheduled-job-and-release.md`.

## Security of the coding agent

`.claude/settings.json` and `.claude/hooks/guard.py` limit Claude Code on the developer's computer: no reading secret files or folders outside this one, no connectors, no push to `main` or force push, and a question before network, install and Docker commands.

Know what these limits do not do:

- `uv`, `just`, `docker`, `gh` and git network commands run **outside the sandbox**, because they need files in the home folder or the network. Each asks first. Approving `just check` or `uv run` runs whatever code is in the repo with your full access, so look at the changes before you approve.
- The rules match the text of a command, so an unusual spelling can get past them. The protection on `main` in GitHub and a production password the agent never sees are the real limits.
- Cloud threads in a Claude project do not apply these files.
