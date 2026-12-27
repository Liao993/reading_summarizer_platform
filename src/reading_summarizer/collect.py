"""Copy new and changed Reading List pages into raw_items, then into items."""

import contextlib
from typing import Any

import psycopg

from reading_summarizer import settings
from reading_summarizer.load import RawItem, RunResult, load
from reading_summarizer.notion import NotionClient, NotionError, PageGone
from reading_summarizer.titles import saved_link, title_from_link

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
WHERE source = 'notion' AND status <> 'sent' AND (
    NOT has_text
    OR title IS NULL
    AND NOT EXISTS (SELECT 1 FROM summaries WHERE item_id = items.id)
)
ORDER BY id DESC LIMIT %s
"""
_SUMMARIZED = """
SELECT 1 FROM summaries JOIN items ON items.id = summaries.item_id
WHERE items.source = 'notion' AND items.source_item_id = %s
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
    nullif(regexp_replace(coalesce(title, ''), '</?[a-z]+>', '', 'g'), ''),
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


def _named(
    connection: psycopg.Connection,
    notion: NotionClient,
    item: RawItem,
    added: str | None,
) -> RawItem:
    """Give a page without a title one made from its link, in Notion too.

    The title goes into the raw row as well, so the next read finds nothing new.
    A summarized page is left alone: a new title would ask for a second summary.
    """
    payload = item.payload
    if payload["title"]:
        return item
    link = saved_link(payload["url"], payload["body"])
    title = title_from_link(link, payload["body"], added) if link else None
    if not title or connection.execute(_SUMMARIZED, (item.source_item_id,)).fetchone():
        return item
    try:
        # Looked up again just before writing: the owner may have typed one since.
        now = notion.page(item.source_item_id)
        typed = _text(now["properties"]["Title"]["title"])
        if typed:
            title = typed
        else:
            notion.set_title(item.source_item_id, title)
    except NotionError:
        return item  # Tried again on the next run.
    return RawItem(item.source, item.source_item_id, {**payload, "title": title})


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
        return [
            _named(
                connection,
                notion,
                _raw_item(page, notion.page_markdown(page["id"])),
                page.get("created_time"),
            )
            for page in pages
        ]

    def transform(connection: psycopg.Connection) -> None:
        connection.execute(
            _ITEMS_FROM_RAW,
            {"min_text": settings.MIN_PASTED_CHARACTERS},
        )

    return load(database_url, fetch, job=JOB, transform=transform)
