"""Copy new and changed Reading List pages into raw_items, then into items."""

from typing import Any

import psycopg

from reading_summarizer import settings
from reading_summarizer.load import RawItem, RunResult, load
from reading_summarizer.notion import NotionClient

JOB = "collect"
# Only what the owner or the newsletter script writes. The app's own fields stay
# out, so writing a summary back never creates a new raw row.
PROPERTIES = ["Title", "URL", "Note", "Source"]
# Notion rounds edit times, so each run reads a little further back.
OVERLAP = "1 hour"

# Rebuilt from the newest raw row of every item, so a rerun changes nothing.
_ITEMS_FROM_RAW = """
INSERT INTO items (source, source_item_id, url, title, has_text)
SELECT DISTINCT ON (source, source_item_id)
    source,
    source_item_id,
    nullif(payload->>'url', ''),
    nullif(payload->>'title', ''),
    -- Links, images and Notion's tags (an empty line is one) are not an article.
    length(regexp_replace(
        coalesce(payload->>'body', ''),
        '!?\\[[^]]*\\]\\([^)]*\\)|<[^<>]*>|https?://\\S+|www\\.\\S+|\\s', '', 'g'
    )) >= %s
FROM raw_items
WHERE source = 'notion'
ORDER BY source, source_item_id, id DESC
ON CONFLICT (source, source_item_id) DO UPDATE SET
    url = excluded.url,
    title = excluded.title,
    has_text = excluded.has_text,
    fetch_tries = CASE
        WHEN items.url IS DISTINCT FROM excluded.url THEN 0
        ELSE items.fetch_tries
    END,
    updated_at = now(),
    synced_at = NULL
WHERE (items.url, items.title, items.has_text)
    IS DISTINCT FROM (excluded.url, excluded.title, excluded.has_text)
"""


def _text(parts: list[dict[str, Any]]) -> str:
    return "".join(part["plain_text"] for part in parts)


def _raw_item(page: dict[str, Any], body: str) -> RawItem:
    properties = page["properties"]
    source = properties["Source"]["select"]
    payload = {
        "url": properties["URL"]["url"],
        "title": _text(properties["Title"]["title"]),
        "note": _text(properties["Note"]["rich_text"]),
        "source": source["name"] if source else None,
        "body": body,
    }
    return RawItem("notion", page["id"], payload)


def collect(database_url: str, notion: NotionClient, data_source_id: str) -> RunResult:
    def fetch(connection: psycopg.Connection) -> list[RawItem]:
        row = connection.execute(
            "SELECT max(started_at) - %s::interval FROM pipeline_runs "
            "WHERE job = %s AND status = 'succeeded'",
            (OVERLAP, JOB),
        ).fetchone()
        since = row[0].isoformat() if row and row[0] else None
        return [
            _raw_item(page, notion.page_markdown(page["id"]))
            for page in notion.query(data_source_id, PROPERTIES, since)
        ]

    def transform(connection: psycopg.Connection) -> None:
        connection.execute(_ITEMS_FROM_RAW, (settings.MIN_PASTED_CHARACTERS,))

    return load(database_url, fetch, job=JOB, transform=transform)
