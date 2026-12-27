# ADR-004: The daily job runs a released image with its own limited secrets

Status: Accepted, Dec 27, 2026

## Context
The job must run every day without a click, while nothing new may reach production without the owner's approval. The repository and its logs are public.

## Decision
- A release, approved in the `production` environment, migrates the database and then tags the image `released` in GitHub's container registry.
- The job runs that image in a second environment, `production-job`, which has no reviewer and allows only `main`. It checks out no code.
- Any workflow in the repository can ask for the right to push images, also one on a branch. So the release signs the image (a GitHub artifact attestation), and the job runs it only when the release workflow on `main` signed that exact image.
- It holds a limited database login, the Notion token and the Gemini key. The login, `reading_job`, reads, adds and changes rows. It cannot delete, change tables or edit raw rows. It must be created with SQL, and the migration fails if it has more rights.
- To go back, the release workflow is started with the commit id of an earlier release, and waits for approval like any release. Tables are not changed back.

## Alternatives
The owner copies the image digest into a setting after each release: no signing, one more manual step each time. Trusting the `released` tag alone: a branch could replace the image and read the job's secrets. Approve every run: nothing arrives unless the owner clicks each day. Build from `main` at each run: a merge would reach production without a release.

## Consequences
A changed workflow file on `main` could read the job's secrets, so the owner merges every pull request that touches `.github/`. A migration must stay usable by the image before it, or going back breaks the job.
