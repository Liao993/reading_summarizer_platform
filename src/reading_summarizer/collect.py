"""Copy new and changed Reading List pages into raw_items, then into items."""

import contextlib
from typing import Any

import psycopg

from reading_summarizer import settings
from reading_summarizer.load import RawItem, RunResult, load
from reading_summarizer.notion import NotionClient, PageGone

JOB = "collect"
# Only what the owner or the newsletter script writes. The app's own fields stay
# out, so writing a summary back never creates a new raw row.
PROPERTIES = ["Title", "URL", "Note", "Source"]
# Notion rounds edit times, so each run reads a little further back.
OVERLAP = "1 hour"
# At most this many pages without text are read again on each run.
REREAD = 50
_STILL_EMPTY = """
SELECT source_item_id FROM items
WHERE source = 'notion' AND NOT has_text AND status <> 'sent'
ORDER BY id DESC LIMIT %s
"""

# Rebuilt from the newest raw row of every item, so a rerun changes nothing.
_ITEMS_FROM_RAW = """
INSERT INTO items (source, source_item_id, url, title, has_text)
WITH latest AS (
    SELECT DISTINCT ON (source, source_item_id)
        source,
        source_item_id,
        payload->>'url' AS url,
        payload->>'title' AS title,
        coalesce(payload->>'body', '') AS body
    FROM raw_items
    WHERE source = 'notion'
    ORDER BY source, source_item_id, id DESC
), judged AS (
    SELECT *,
        -- Links, images and Notion's tags (an empty line is one) are not an article.
        length(regexp_replace(
            body,
            '!?\\[[^]]*\\]\\([^)]*\\)|<[^<>]*>|https?://\\S+|www\\.\\S+|\\s', '', 'g'
        )) >= %(min_text)s AS has_text
    FROM latest
)
SELECT
    source,
    source_item_id,
    url,
    -- Without a title, the words in the link stand in: ".../a-plain-guide-1a2b3c4d5e".
    coalesce(
        nullif(regexp_replace(coalesce(title, ''), '</?[a-z]+>', '', 'g'), ''),
        replace(regexp_replace(
            substring(url FROM '/([a-z0-9]+(?:-[a-z0-9]+)+)/?(?:[?#].*)?$'),
            '-[0-9a-f]{8,}$', ''
        ), '-', ' ')
    ),
    has_text
FROM (
    SELECT
        source,
        source_item_id,
        -- "Share link via" saves a line of text with the link and no URL.
        coalesce(
            nullif(url, ''),
            substring(body FROM 'on Medium: \\[?(https://[^\\s)<>"\\]]+)'),
            CASE WHEN NOT has_text THEN substring(
                regexp_replace(body, '!\\[[^]]*\\]\\([^)]*\\)|<[^<>]*>', ' ', 'g')
                FROM 'https://[^\\s)<>"\\]]+'
            ) END
        ) AS url,
        title,
        has_text
    FROM judged
) AS linked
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


def _in_list(page: dict[str, Any], data_source_id: str) -> bool:
    parent = str(page.get("parent", {}).get("data_source_id", ""))
    return parent.replace("-", "") == data_source_id.replace("-", "")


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
        pages = list(notion.query(data_source_id, PROPERTIES, since))
        # Writing on a subpage may leave the page's edit time as it was, so
        # pages that still have no text are read again.
        listed = {page["id"] for page in pages}
        for (page_id,) in connection.execute(_STILL_EMPTY, (REREAD,)).fetchall():
            if page_id in listed:
                continue
            with contextlib.suppress(PageGone):
                page = notion.page(page_id)
                # Skip a page the owner has since moved out of the list.
                if _in_list(page, data_source_id):
                    pages.append(page)
        return [_raw_item(page, notion.page_markdown(page["id"])) for page in pages]

    def transform(connection: psycopg.Connection) -> None:
        connection.execute(
            _ITEMS_FROM_RAW,
            {"min_text": settings.MIN_PASTED_CHARACTERS},
        )

    return load(database_url, fetch, job=JOB, transform=transform)
