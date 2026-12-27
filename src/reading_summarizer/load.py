"""Save items exactly as they arrived, safely repeatable (ELT)."""

import contextlib
import hashlib
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from reading_summarizer import __version__

# Notion signs links to uploaded files anew on every read. Only the signature
# changes, so it is left out of the hash.
_SIGNATURE = re.compile(r'(amazonaws\.com/[^?\s)"\\]+)\?X-Amz-[^\s)"\\]*')

# One load at a time, so two runs can't add the same row or an older one last.
_LOCK = 8_150_001

Source = Sequence["RawItem"] | Callable[[psycopg.Connection], Sequence["RawItem"]]
Transform = Callable[[psycopg.Connection], None]


@dataclass(frozen=True)
class RawItem:
    source: str
    source_item_id: str
    payload: dict[str, Any]

    def content_hash(self) -> str:
        canonical = json.dumps(self.payload, sort_keys=True, ensure_ascii=False)
        stable = _SIGNATURE.sub(r"\1", canonical)
        return hashlib.sha256(stable.encode()).hexdigest()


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
    database_url: str,
    source: Source,
    job: str = "sample_load",
    transform: Transform | None = None,
) -> RunResult:
    """Load all items or none, and record the run either way.

    "source" is the items, or a function that fetches them once the run has
    started. "transform" runs in the same transaction as the insert.
    """
    with psycopg.connect(database_url, autocommit=True) as connection:
        row = connection.execute(
            "INSERT INTO pipeline_runs (job, version, status) "
            "VALUES (%s, %s, 'running') RETURNING id",
            (job, __version__),
        ).fetchone()
        assert row is not None  # noqa: S101  (RETURNING always gives a row)
        run_id = int(row[0])
        try:
            with connection.transaction():
                # A transaction lock also holds through Neon's pooled connection,
                # where a session lock does not. Fetching may take minutes, so
                # the database must not close the idle transaction.
                connection.execute("SET LOCAL idle_in_transaction_session_timeout = 0")
                connection.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK,))
                items = source(connection) if callable(source) else source
                added = _insert(connection, run_id, items, transform)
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
    connection: psycopg.Connection,
    run_id: int,
    items: Sequence[RawItem],
    transform: Transform | None,
) -> int:
    added = 0
    for item in items:
        content_hash = item.content_hash()
        # Added when it differs from the newest row of this item (ADR-003).
        cursor = connection.execute(
            "INSERT INTO raw_items "
            "(source, source_item_id, content_hash, payload, run_id) "
            "SELECT %s, %s, %s, %s, %s WHERE %s::text IS DISTINCT FROM ("
            "SELECT content_hash FROM raw_items "
            "WHERE source = %s AND source_item_id = %s ORDER BY id DESC LIMIT 1)",
            (
                item.source,
                item.source_item_id,
                content_hash,
                Jsonb(item.payload),
                run_id,
                content_hash,
                item.source,
                item.source_item_id,
            ),
        )
        added += cursor.rowcount
    if transform:
        transform(connection)
    connection.execute(
        "UPDATE pipeline_runs SET status = 'succeeded', finished_at = now(), "
        "rows_read = %s, rows_added = %s WHERE id = %s",
        (len(items), added, run_id),
    )
    return added
