"""Notion is faked, the database is real, every title and link is invented."""

import json
import logging
from datetime import datetime, timedelta
from typing import Any

import httpx
import psycopg
import pytest

from reading_summarizer.__main__ import main
from reading_summarizer.collect import collect
from reading_summarizer.db import migrate
from reading_summarizer.load import LoadError
from reading_summarizer.notion import NotionClient

MARKER = "ZEBRAMARKER"
SOURCE_ID = "00000000-0000-0000-0000-00000000aaaa"


def page(page_id: str, **fields: str) -> dict[str, Any]:
    def text(value: str) -> list[dict[str, str]]:
        return [{"plain_text": value}] if value else []

    source = fields.get("source")
    return {
        "object": "page",
        "id": page_id,
        "parent": {"type": "data_source_id", "data_source_id": SOURCE_ID},
        "properties": {
            "Title": {"type": "title", "title": text(fields.get("title", ""))},
            "URL": {"type": "url", "url": fields.get("url") or None},
            "Note": {"type": "rich_text", "rich_text": text(fields.get("note", ""))},
            "Source": {
                "type": "select",
                "select": {"name": source} if source else None,
            },
        },
    }


class FakeNotion:
    def __init__(self) -> None:
        self.pages: list[dict[str, Any]] = []
        self.bodies: dict[str, str] = {}
        self.queries: list[dict[str, Any]] = []
        self.requests: list[httpx.Request] = []
        self.failures: list[int] = []
        self.page_size = 100
        self.incomplete = False
        self.updates: list[tuple[str, dict[str, Any]]] = []
        self.statuses: dict[str, str] = {}
        self.fail_updates = False
        self.gone: set[str] = set()
        self.titles: list[tuple[str, str]] = []

    def client(self) -> NotionClient:
        return NotionClient(
            "secret-token",
            transport=httpx.MockTransport(self.handle),
            sleep=lambda seconds: None,
        )

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.failures:
            return httpx.Response(self.failures.pop(0), json={"message": MARKER})
        parts = request.url.path.split("/")
        if request.method == "POST" and parts[-1] == "query":
            body = json.loads(request.content)
            self.queries.append(body)
            start = int(body.get("start_cursor", 0))
            end = start + self.page_size
            status = "incomplete" if self.incomplete else "complete"
            return httpx.Response(
                200,
                json={
                    "results": self.pages[start:end],
                    "has_more": end < len(self.pages),
                    "next_cursor": str(end) if end < len(self.pages) else None,
                    "request_status": {"type": status},
                },
            )
        if parts[-2] == "pages":
            page_id = parts[-1]
            if page_id in self.gone:
                return httpx.Response(404, json={})
            if request.method == "PATCH":
                if self.fail_updates:
                    return httpx.Response(400, json={"message": MARKER})
                properties = json.loads(request.content)["properties"]
                if "Title" in properties:
                    written = properties["Title"]["title"][0]["text"]["content"]
                    self.titles.append((page_id, written))
                    for saved in self.pages:
                        if saved["id"] == page_id:
                            saved["properties"]["Title"]["title"] = [
                                {"plain_text": written}
                            ]
                else:
                    self.updates.append((page_id, properties))
                return httpx.Response(200, json={})
            chosen = {"name": self.statuses.get(page_id, "New")}
            found = [p for p in self.pages if p["id"] == page_id]
            properties = found[0]["properties"] if found else {}
            return httpx.Response(
                200,
                json={
                    **(found[0] if found else {}),
                    "id": page_id,
                    "properties": {**properties, "Status": {"status": chosen}},
                },
            )
        page_id = parts[-2]
        return httpx.Response(
            200, json={"markdown": self.bodies.get(page_id, ""), "truncated": False}
        )


@pytest.fixture
def url(empty_database_url: str) -> str:
    migrate(empty_database_url)
    return empty_database_url


@pytest.fixture
def notion() -> FakeNotion:
    fake = FakeNotion()
    fake.pages = [
        page("p1", title=f"{MARKER} one", url="https://example.com/1", source="Blog"),
        page("p2", url="https://medium.com/@x/2", note=f"{MARKER} note"),
    ]
    fake.bodies = {"p2": f"{MARKER} pasted text" + " invented" * 30}
    return fake


def query(url: str, statement: str) -> list[tuple[Any, ...]]:
    with psycopg.connect(url) as connection:
        return connection.execute(statement.encode()).fetchall()


def run(url: str, notion: FakeNotion) -> tuple[int, int]:
    result = collect(url, notion.client(), SOURCE_ID)
    return result.rows_read, result.rows_added


def items(url: str) -> list[tuple[Any, ...]]:
    return query(
        url,
        "SELECT source_item_id, url, title, has_text, status FROM items "
        "ORDER BY source_item_id",
    )


def test_pages_become_raw_rows_and_items(url: str, notion: FakeNotion) -> None:
    assert run(url, notion) == (2, 2)

    assert query(url, "SELECT source, payload FROM raw_items ORDER BY id")[1] == (
        "notion",
        {
            "url": "https://medium.com/@x/2",
            "title": "Saved link from medium.com",
            "note": f"{MARKER} note",
            "source": None,
            "body": f"{MARKER} pasted text" + " invented" * 30,
        },
    )
    assert items(url) == [
        ("p1", "https://example.com/1", f"{MARKER} one", False, "new"),
        ("p2", "https://medium.com/@x/2", "Saved link from medium.com", True, "new"),
    ]
    assert query(url, "SELECT job, status FROM pipeline_runs") == [
        ("collect", "succeeded")
    ]


def test_running_twice_adds_nothing(url: str, notion: FakeNotion) -> None:
    run(url, notion)

    assert run(url, notion) == (2, 0)
    assert query(url, "SELECT count(*) FROM items") == [(2,)]


def test_the_second_run_asks_only_for_recent_edits(
    url: str, notion: FakeNotion
) -> None:
    run(url, notion)
    run(url, notion)

    first, second = notion.queries
    assert "filter" not in first
    assert second["filter"]["timestamp"] == "last_edited_time"
    since = second["filter"]["last_edited_time"]["on_or_after"]
    started = query(url, "SELECT min(started_at) FROM pipeline_runs")[0][0]
    assert started - datetime.fromisoformat(since) == timedelta(hours=1)


def test_all_result_pages_are_read(url: str, notion: FakeNotion) -> None:
    notion.page_size = 1

    assert run(url, notion) == (2, 2)


def test_only_the_properties_it_needs_are_requested(
    url: str, notion: FakeNotion
) -> None:
    run(url, notion)

    params = notion.requests[0].url.params.get_list("filter_properties")
    assert params == ["Title", "URL", "Note", "Source"]
    assert notion.requests[0].headers["Notion-Version"] == "2026-12-01"


def test_text_pasted_later_keeps_the_status(url: str, notion: FakeNotion) -> None:
    run(url, notion)
    with psycopg.connect(url) as connection:
        connection.execute("UPDATE items SET status = 'sent'")
    notion.bodies["p1"] = "Invented text." * 30

    assert run(url, notion) == (2, 1)
    assert items(url)[0][3:] == (True, "sent")


def test_empty_lines_are_not_pasted_text(url: str, notion: FakeNotion) -> None:
    notion.bodies["p1"] = "<empty-block/>\n<empty-block/>"

    run(url, notion)

    assert items(url)[0][3] is False


def test_a_changed_link_is_tried_again(url: str, notion: FakeNotion) -> None:
    run(url, notion)
    with psycopg.connect(url) as connection:
        connection.execute("UPDATE items SET fetch_tries = 2")
    notion.pages[0]["properties"]["URL"]["url"] = "https://example.com/new"

    run(url, notion)

    assert query(url, "SELECT fetch_tries FROM items ORDER BY source_item_id") == [
        (0,),
        (2,),
    ]


def test_a_new_signature_on_an_uploaded_file_is_not_a_change(
    url: str, notion: FakeNotion
) -> None:
    file = "![a](https://files.s3.us-west-2.amazonaws.com/a.png?X-Amz-Signature={})"
    notion.bodies["p1"] = file.format("one")
    run(url, notion)
    notion.bodies["p1"] = file.format("two")

    assert run(url, notion) == (2, 0)


def test_a_busy_notion_is_asked_again(url: str, notion: FakeNotion) -> None:
    notion.failures = [429, 529]

    assert run(url, notion) == (2, 2)


@pytest.mark.parametrize("problem", ["refused", "incomplete"])
def test_a_failed_read_is_recorded_and_the_next_run_reads_again(
    url: str, notion: FakeNotion, problem: str
) -> None:
    if problem == "refused":
        notion.failures = [401]
    else:
        notion.incomplete = True

    with pytest.raises(LoadError):
        run(url, notion)

    assert query(url, "SELECT status FROM pipeline_runs") == [("failed",)]
    assert query(url, "SELECT count(*) FROM raw_items") == [(0,)]
    notion.incomplete = False
    assert run(url, notion) == (2, 2)
    assert "filter" not in notion.queries[-1]


@pytest.mark.parametrize("failures", [[], [401]], ids=["working", "failing"])
def test_the_command_logs_counts_and_ids_only(
    url: str,
    notion: FakeNotion,
    failures: list[int],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    notion.failures = list(failures)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("NOTION_TOKEN", "secret-token")
    monkeypatch.setenv("NOTION_READING_LIST_ID", SOURCE_ID)
    monkeypatch.setattr(
        "reading_summarizer.__main__.NotionClient", lambda token: notion.client()
    )

    assert main(["collect"]) == (1 if failures else 0)

    output = capsys.readouterr()
    everything = output.out + output.err + caplog.text
    assert "run" in output.out + output.err
    for secret in (MARKER, "secret-token", "example.com", "medium.com"):
        assert secret not in everything


def test_collect_says_which_setting_is_missing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@localhost/reading")
    monkeypatch.delenv("NOTION_TOKEN", raising=False)

    assert main(["collect"]) == 2
    assert "NOTION_TOKEN" in capsys.readouterr().err


# What the phone and browser really save, rebuilt with invented words.
BLOCKED = (
    "## Why have I been blocked?\n\nThis website is using a security service to "
    "protect itself from online attacks. " + "Invented words. " * 20
)
CHILD = "0123456789abcdef0123456789abcdef"


def test_a_block_page_is_not_the_article(url: str, notion: FakeNotion) -> None:
    notion.bodies["p1"] = BLOCKED

    run(url, notion)

    assert items(url)[0][3] is False


def test_a_long_article_about_blocking_is_kept(url: str, notion: FakeNotion) -> None:
    notion.bodies["p1"] = "Why have I been blocked? " + "Invented words. " * 300

    run(url, notion)

    assert items(url)[0][3] is True


def test_a_shared_line_gives_the_link(url: str, notion: FakeNotion) -> None:
    notion.pages[0]["properties"]["URL"]["url"] = None
    notion.bodies["p1"] = (
        "Read \u201cInvented title\u201c by A on Medium: https://blog.example/post-1\n"
    )

    run(url, notion)

    assert items(url)[0][1] == "https://blog.example/post-1"


def test_tags_are_taken_out_of_a_title(url: str, notion: FakeNotion) -> None:
    notion.pages[0] = page("p1", title="<b>Invented title</b>")

    run(url, notion)

    assert items(url)[0][2] == "Invented title"


def test_text_on_a_subpage_is_read(url: str, notion: FakeNotion) -> None:
    notion.bodies["p1"] = f'<page url="https://app.notion.com/p/{CHILD}">Content</page>'
    notion.bodies[CHILD] = "Invented article. " * 30

    run(url, notion)

    assert items(url)[0][3] is True
    body = query(url, "SELECT payload->>'body' FROM raw_items ORDER BY id")[0][0]
    assert "Invented article." in body


def test_a_page_still_without_text_is_read_again(url: str, notion: FakeNotion) -> None:
    run(url, notion)
    # Filling a subpage may not change the edit time, so Notion lists nothing.
    pages, notion.pages = notion.pages, []
    original = notion.handle

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith("/pages/p1"):
            return httpx.Response(200, json=pages[0])
        return original(request)

    notion.handle = handle  # type: ignore[method-assign]
    notion.bodies["p1"] = "Invented article. " * 30

    assert run(url, notion) == (1, 1)
    assert items(url)[0][3] is True


def test_a_missing_title_is_written_from_the_link_once(
    url: str, notion: FakeNotion
) -> None:
    notion.pages = [
        page("p1", url="https://medium.com/x/a-plain-guide-31e9974ed20c"),
        page("p2", title="Typed by the owner", url="https://example.com/a-b"),
        page("p3"),
    ]

    run(url, notion)

    assert notion.titles == [("p1", "A plain guide")]
    assert run(url, notion) == (3, 0)
    assert len(notion.titles) == 1
    assert [item[2] for item in items(url)] == [
        "A plain guide",
        "Typed by the owner",
        None,
    ]


def test_a_title_that_cannot_be_written_is_tried_again(
    url: str, notion: FakeNotion
) -> None:
    notion.fail_updates = True
    assert run(url, notion) == (2, 2)
    notion.fail_updates = False

    assert run(url, notion) == (2, 1)
    assert notion.titles == [("p2", "Saved link from medium.com")]


CLOUDFLARE = (
    "## Why have I been blocked?\n\nThis website is using a security service.\n\n"
    "Include the Cloudflare Ray ID found at the bottom of this page."
)


@pytest.mark.parametrize("length", [10, 300], ids=["short", "long"])
def test_an_article_beside_a_block_page_is_kept_without_it(
    url: str, notion: FakeNotion, length: int
) -> None:
    child = f'<page url="https://app.notion.com/p/{CHILD}">Content</page>'
    notion.bodies["p1"] = f"{CLOUDFLARE}\n\n{child}"
    notion.bodies[CHILD] = "Invented article. " * length

    run(url, notion)

    body = query(url, "SELECT payload->>'body' FROM raw_items ORDER BY id")[0][0]
    assert "Invented article." in body and "blocked" not in body


def test_a_block_page_gives_no_link(url: str, notion: FakeNotion) -> None:
    notion.pages[0]["properties"]["URL"]["url"] = None
    notion.bodies["p1"] = CLOUDFLARE.replace(
        "security service", "security service (https://help.example/blocked)"
    )

    run(url, notion)

    assert items(url)[0][1] is None


def test_the_shared_link_stays_when_text_is_added(url: str, notion: FakeNotion) -> None:
    notion.pages[0]["properties"]["URL"]["url"] = None
    notion.bodies["p1"] = (
        "Read \u201cT\u201c by A on Medium: https://blog.example/post-1\n\n"
        + "Invented article. " * 30
    )

    run(url, notion)

    assert items(url)[0][1] == "https://blog.example/post-1"


def test_a_page_moved_out_of_the_list_is_left_alone(
    url: str, notion: FakeNotion
) -> None:
    run(url, notion)
    moved = {"id": "p1", "parent": {"type": "page_id"}, "properties": {}}
    original = notion.handle

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith("/pages/p1"):
            return httpx.Response(200, json=moved)
        return original(request)

    notion.handle = handle  # type: ignore[method-assign]
    notion.pages = []

    assert run(url, notion) == (0, 0)


def test_a_title_typed_in_the_meantime_is_kept(url: str, notion: FakeNotion) -> None:
    notion.pages = [page("p1", url="https://example.com/a-b")]
    typed = page("p1", title="Typed just now")
    original = notion.handle

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith("/pages/p1"):
            return httpx.Response(200, json=typed)
        return original(request)

    notion.handle = handle  # type: ignore[method-assign]

    run(url, notion)

    assert notion.titles == []
    assert items(url)[0][2] == "Typed just now"


def test_a_lost_connection_on_the_title_does_not_stop_the_run(
    url: str, notion: FakeNotion
) -> None:
    original = notion.handle

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "PATCH":
            raise httpx.ReadTimeout("slow")
        return original(request)

    notion.handle = handle  # type: ignore[method-assign]

    assert run(url, notion) == (2, 2)


def test_a_summarized_page_is_not_renamed(url: str, notion: FakeNotion) -> None:
    notion.fail_updates = True
    run(url, notion)
    with psycopg.connect(url) as connection:
        connection.execute(
            "INSERT INTO summaries (item_id, raw_item_id, model, prompt_version, "
            "based_on, result, run_id) SELECT items.id, raw_items.id, 'm', '1', "
            "'full_text', '{}', raw_items.run_id FROM items JOIN raw_items "
            "USING (source, source_item_id)"
        )
    notion.fail_updates = False

    assert run(url, notion) == (2, 0)
    assert notion.titles == []
