"""The daily job's database login may add and change rows, and nothing more."""

from collections.abc import Iterator

import psycopg
import pytest
from psycopg import sql

from reading_summarizer.db import UnsafeLogin, migrate, migration_sql
from reading_summarizer.load import load
from reading_summarizer.sample_data import SAMPLE_ITEMS


@pytest.fixture
def job_url(empty_database_url: str) -> Iterator[str]:
    # Roles belong to the whole server, so it is created once and left there.
    with psycopg.connect(empty_database_url, autocommit=True) as server:
        if not server.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = 'reading_job'"
        ).fetchone():
            server.execute(sql.SQL("CREATE ROLE reading_job LOGIN"))
    migrate(empty_database_url)
    yield empty_database_url.replace("//reading@", "//reading_job@")


def test_the_job_login_can_load(job_url: str) -> None:
    assert load(job_url, SAMPLE_ITEMS).rows_added == 5


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM raw_items",
        "DELETE FROM items",
        "UPDATE raw_items SET source = 'x'",
        "TRUNCATE emails",
        "DROP TABLE summaries",
        "CREATE TABLE other (id int)",
    ],
)
def test_the_job_login_cannot(job_url: str, statement: str) -> None:
    with (
        psycopg.connect(job_url) as connection,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        connection.execute(statement.encode())


def test_a_login_with_too_many_rights_stops_the_release(job_url: str) -> None:
    owner_url = job_url.replace("//reading_job@", "//reading@")
    with psycopg.connect(owner_url) as connection:
        connection.execute("GRANT DELETE ON raw_items TO reading_job")

    with pytest.raises(UnsafeLogin):
        migrate(owner_url)


def test_the_release_preview_shows_the_rights() -> None:
    assert "TO reading_job" in migration_sql()
