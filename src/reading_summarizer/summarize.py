"""Summarize what is ready, then write the result back to the Reading List.

Each item is saved on its own, so one failure does not undo the others and no
finished summary is asked for twice.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from reading_summarizer import __version__, settings
from reading_summarizer.clean import clean
from reading_summarizer.gemini import (
    PROMPT_VERSION,
    GeminiClient,
    GeminiError,
    QuotaUsedUp,
)
from reading_summarizer.load import RunResult
from reading_summarizer.notion import NotionClient, NotionError, PageGone
from reading_summarizer.webread import NotOpened, ReadFailed, may_open, read_page

JOB = "summarize"
_APP_STATUSES = ("New", "Waiting")
_FROM_WEB = "Summarized from the web page, which may show only part of the article."
_TITLE_ONLY = (
    "Title only: the app did not open this link. Paste the text into this page "
    "to get a summary."
)

# Unsent items whose newest version has no summary yet, oldest first.
_TO_DO = """
SELECT items.id, latest.id, latest.payload, items.url, items.has_text,
    items.fetch_tries,
    EXISTS (SELECT 1 FROM summaries WHERE summaries.item_id = items.id)
FROM items
CROSS JOIN LATERAL (
    SELECT id, payload FROM raw_items
    WHERE source = items.source AND source_item_id = items.source_item_id
    ORDER BY raw_items.id DESC LIMIT 1
) AS latest
WHERE items.status <> 'sent'
  AND NOT EXISTS (
    SELECT 1 FROM summaries
    WHERE raw_item_id = latest.id AND prompt_version = %s
  )
ORDER BY items.id
"""

_READY = """
SELECT count(DISTINCT items.id) FROM items
JOIN summaries ON summaries.item_id = items.id
WHERE NOT EXISTS (SELECT 1 FROM emails WHERE emails.item_id = items.id)
"""

# Waiting items whose page in Notion is older than what the database knows.
_TO_WRITE = """
SELECT items.id, items.source_item_id, latest.result, items.has_text,
    NOT items.has_text AND (items.url IS NULL OR items.fetch_tries >= %s)
FROM items
LEFT JOIN LATERAL (
    SELECT result FROM summaries WHERE item_id = items.id ORDER BY id DESC LIMIT 1
) AS latest ON true
WHERE items.status = 'waiting' AND items.synced_at IS NULL
ORDER BY items.id
"""


@dataclass
class _Counts:
    considered: int = 0
    added: int = 0


class SummarizeError(Exception):
    """Carries the run id and counts of error types only."""


def _rich_text(text: str) -> dict[str, Any]:
    # Notion takes at most 2000 characters in one piece.
    return {
        "rich_text": [
            {"text": {"content": text[start : start + 2000]}}
            for start in range(0, len(text), 2000)
        ]
    }


def _properties(
    result: dict[str, Any] | None, pasted: bool, unreadable: bool
) -> dict[str, Any]:
    if result is None:
        # Without a summary and still readable: only its status changes.
        return {"Reason": _rich_text(_TITLE_ONLY)} if unreadable else {}
    points = "".join(f"\n• {point}" for point in result["key_points"])
    return {
        "Summary": {"select": {"name": "Full"}},
        "Summary text": _rich_text(result["summary"] + points),
        "Reason": _rich_text("" if pasted else _FROM_WEB),
    }


def _waiting(connection: psycopg.Connection, item_id: int) -> None:
    connection.execute(
        "UPDATE items SET status = 'waiting', synced_at = NULL, updated_at = now() "
        "WHERE id = %s",
        (item_id,),
    )


class _Summarizer:
    def __init__(
        self,
        connection: psycopg.Connection,
        run_id: int,
        gemini: GeminiClient,
        read: Callable[[str], str],
    ) -> None:
        self.connection = connection
        self.run_id = run_id
        self.gemini = gemini
        self.read = read
        self.counts = _Counts()
        self.errors: list[str] = []
        self.failed_calls = 0
        self.quota_left = True
        row = connection.execute(_READY).fetchone()
        self.room = settings.PICKS - (row[0] if row else 0)

    def run(self) -> None:
        for item in self.connection.execute(_TO_DO, (PROMPT_VERSION,)).fetchall():
            try:
                self._item(*item)
            except Exception as error:
                # One strange item must not stop the others on every run.
                self.errors.append(type(error).__name__)

    def _unreadable(self, item_id: int) -> None:
        self.connection.execute(
            "UPDATE items SET fetch_tries = %s WHERE id = %s",
            (settings.FETCH_TRIES, item_id),
        )
        _waiting(self.connection, item_id)

    def _item(
        self,
        item_id: int,
        raw_id: int,
        payload: dict[str, Any],
        url: str | None,
        has_text: bool,
        tries: int,
        summarized: bool,
    ) -> None:
        # Listed by its title at once, whatever room or quota is left.
        if not has_text and (
            url is None or tries >= settings.FETCH_TRIES or not may_open(url)
        ):
            if not summarized:
                self.connection.execute(
                    "UPDATE items SET fetch_tries = %s WHERE id = %s",
                    (settings.FETCH_TRIES, item_id),
                )
                self.connection.execute(
                    "UPDATE items SET status = 'waiting', synced_at = NULL "
                    "WHERE id = %s AND status = 'new'",
                    (item_id,),
                )
            return
        # A new version of an item that is already ready takes no extra room.
        takes_room = not summarized
        if not self.quota_left or self.failed_calls >= settings.PICKS:
            return
        if takes_room and self.room <= 0:
            return
        self.counts.considered += 1
        if has_text:
            text = payload["body"]
        else:
            assert url is not None  # noqa: S101  (handled above)
            try:
                text = self.read(url)
            except NotOpened:
                self._unreadable(item_id)
                return
            except ReadFailed:
                self.connection.execute(
                    "UPDATE items SET fetch_tries = fetch_tries + 1 WHERE id = %s",
                    (item_id,),
                )
                if tries + 1 >= settings.FETCH_TRIES:
                    _waiting(self.connection, item_id)
                return
        newsletter = payload.get("source") == "Newsletter"
        try:
            summary = self.gemini.summarize(
                clean(payload["title"]),
                clean(payload["note"]),
                clean(text, newsletter=newsletter),
            )
        except GeminiError as error:
            self.errors.append(type(error).__name__)
            self.failed_calls += 1
            self.quota_left = not isinstance(error, QuotaUsedUp)
            _waiting(self.connection, item_id)
            return
        with self.connection.transaction():
            self.connection.execute(
                "INSERT INTO summaries (item_id, raw_item_id, model, "
                "prompt_version, based_on, result, input_tokens, output_tokens, "
                "run_id) VALUES (%s, %s, %s, %s, 'full_text', %s, %s, %s, %s) "
                "ON CONFLICT (raw_item_id, prompt_version) DO NOTHING",
                (
                    item_id,
                    raw_id,
                    self.gemini.model,
                    PROMPT_VERSION,
                    Jsonb(summary.result),
                    summary.input_tokens,
                    summary.output_tokens,
                    self.run_id,
                ),
            )
            _waiting(self.connection, item_id)
        self.counts.added += 1
        self.room -= takes_room


def _write_back(
    connection: psycopg.Connection, notion: NotionClient, errors: list[str]
) -> None:
    rows = connection.execute(_TO_WRITE, (settings.FETCH_TRIES,)).fetchall()
    for item_id, page_id, result, pasted, unreadable in rows:
        try:
            properties = _properties(result, pasted, unreadable)
            # A status the owner chose, such as Read, stays.
            if notion.status(page_id) in _APP_STATUSES:
                properties["Status"] = {"status": {"name": "Waiting"}}
            notion.update(page_id, properties)
        except PageGone:
            pass  # Deleted by the owner: nothing to write to.
        except NotionError as error:
            errors.append(type(error).__name__)
            continue
        connection.execute(
            "UPDATE items SET synced_at = now() WHERE id = %s", (item_id,)
        )


def summarize(
    database_url: str,
    notion: NotionClient,
    gemini: GeminiClient,
    read: Callable[[str], str] = read_page,
) -> RunResult:
    with psycopg.connect(database_url, autocommit=True) as connection:
        row = connection.execute(
            "INSERT INTO pipeline_runs (job, version, status) "
            "VALUES (%s, %s, 'running') RETURNING id",
            (JOB, __version__),
        ).fetchone()
        assert row is not None  # noqa: S101  (RETURNING always gives a row)
        run_id = int(row[0])
        summarizer = _Summarizer(connection, run_id, gemini, read)
        errors, counts = summarizer.errors, summarizer.counts
        try:
            summarizer.run()
            _write_back(connection, notion, errors)
        except Exception as error:
            errors.append(type(error).__name__)
        connection.execute(
            "UPDATE pipeline_runs SET status = %s, finished_at = now(), "
            "rows_read = %s, rows_added = %s, error_type = %s WHERE id = %s",
            (
                "failed" if errors else "succeeded",
                counts.considered,
                counts.added,
                errors[0] if errors else None,
                run_id,
            ),
        )
    if errors:
        kinds = ", ".join(f"{errors.count(e)} {e}" for e in sorted(set(errors)))
        raise SummarizeError(f"run {run_id} failed: {kinds}")
    return RunResult(run_id, counts.considered, counts.added)
