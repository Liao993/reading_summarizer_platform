"""The promises of the two workflows that handle secrets."""

from pathlib import Path

WORKFLOWS = Path(__file__).parents[1] / ".github" / "workflows"


def read(name: str) -> str:
    return (WORKFLOWS / name).read_text()


def test_the_job_runs_only_the_released_image() -> None:
    job = read("job.yml")

    assert "environment: production-job" in job
    assert ":released" in job
    # No code from the repository, so a merge changes nothing until a release.
    for unwanted in ("actions/checkout", "docker build", "pull_request"):
        assert unwanted not in job


def test_an_image_is_released_only_after_the_migration_and_signing() -> None:
    release = read("release.yml")

    assert (
        release.index("check-tables")
        < release.index("actions/attest@")
        < release.index('docker push "$IMAGE:released"')
    )


def test_the_job_checks_who_built_the_image_before_it_gets_secrets() -> None:
    job = read("job.yml")

    assert "--source-ref refs/heads/main" in job
    assert "release.yml" in job
    assert job.index("gh attestation verify") < job.index("secrets.")
