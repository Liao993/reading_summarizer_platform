"""Save items exactly as they arrived, safely repeatable (ELT)."""

import contextlib
import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from reading_summarizer import __version__


@dataclass(frozen=True)
class RawItem:
    source: str
    source_item_id: str
    payload: dict[str, Any]

    def content_hash(self) -> str:
        canonical = json.dumps(self.payload, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class RunResult:
    run_id: int
    rows_read: int
    rows_added: int


class LoadError(Exception):
    """A failed load. Carries only ids and the error type, never item content."""

    def __init__(self, run_id: int, error_type: str) -> None:
        super().__init__(f"run {run_id} failed: {error_type}")


def load(
    database_url: str, items: Sequence[RawItem], job: str = "sample_load"
) -> RunResult:
    """Load all items or none, and record the run either way."""
    with psycopg.connect(database_url, autocommit=True) as connection:
        row = connection.execute(
            "INSERT INTO pipeline_runs (job, version, status, rows_read) "
            "VALUES (%s, %s, 'running', %s) RETURNING id",
            (job, __version__, len(items)),
        ).fetchone()
        assert row is not None  # noqa: S101  (RETURNING always gives a row)
        run_id = int(row[0])
        try:
            added = _insert(connection, run_id, items)
        except Exception as error:
            error_type = type(error).__name__
            _record_failure(database_url, run_id, error_type)
            # "from None": the database error quotes the row, which must not be logged.
            raise LoadError(run_id, error_type) from None
    return RunResult(run_id, len(items), added)


def _record_failure(database_url: str, run_id: int, error_type: str) -> None:
    # A new connection, because a lost one is a common reason for failing. If the
    # database is still away, the run stays "running" and the load still fails.
    with (
        contextlib.suppress(psycopg.Error),
        psycopg.connect(database_url, autocommit=True) as connection,
    ):
        connection.execute(
            "UPDATE pipeline_runs SET status = 'failed', finished_at = now(), "
            "error_type = %s WHERE id = %s",
            (error_type, run_id),
        )


def _insert(
    connection: psycopg.Connection, run_id: int, items: Sequence[RawItem]
) -> int:
    added = 0
    with connection.transaction():
        for item in items:
            cursor = connection.execute(
                "INSERT INTO raw_items "
                "(source, source_item_id, content_hash, payload, run_id) "
                "VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (source, source_item_id, content_hash) DO NOTHING",
                (
                    item.source,
                    item.source_item_id,
                    item.content_hash(),
                    Jsonb(item.payload),
                    run_id,
                ),
            )
            added += cursor.rowcount
        connection.execute(
            "UPDATE pipeline_runs SET status = 'succeeded', finished_at = now(), "
            "rows_added = %s WHERE id = %s",
            (added, run_id),
        )
    return added
