"""Gemini, Notion and the web are faked. The database is real."""

import json
import logging
from typing import Any

import httpx
import psycopg
import pytest

from reading_summarizer.__main__ import main
from reading_summarizer.collect import collect
from reading_summarizer.db import migrate
from reading_summarizer.gemini import GeminiClient
from reading_summarizer.summarize import SummarizeError, summarize
from reading_summarizer.webread import NotOpened, ReadFailed
from tests.test_collect import MARKER, SOURCE_ID, FakeNotion, page

ANSWER = {"summary": "An invented summary.", "key_points": ["One.", "Two."]}


class FakeGemini:
    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.statuses: list[int] = []
        self.text = json.dumps(ANSWER)

    def client(self) -> GeminiClient:
        return GeminiClient(
            "secret-key",
            "gemini-test",
            transport=httpx.MockTransport(self.handle),
        )

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.prompts.append(
            json.loads(request.content)["contents"][0]["parts"][0]["text"]
        )
        status = self.statuses.pop(0) if self.statuses else 200
        return httpx.Response(
            status,
            json={
                "candidates": [{"content": {"parts": [{"text": self.text}]}}],
                "usageMetadata": {"promptTokenCount": 11, "candidatesTokenCount": 7},
            },
        )


FILLER = " More invented words." * 15


class World:
    def __init__(self, url: str) -> None:
        self.url = url
        self.notion = FakeNotion()
        self.gemini = FakeGemini()
        self.opened: list[str] = []
        self.web: dict[str, str] = {}

    def read(self, link: str) -> str:
        if "medium.com" in link:
            raise NotOpened
        self.opened.append(link)
        if link not in self.web:
            raise ReadFailed
        return self.web[link]

    def add(self, page_id: str, body: str = "", **fields: str) -> None:
        self.notion.pages.append(page(page_id, **fields))
        self.notion.bodies[page_id] = body + FILLER if body else ""

    def run(self) -> tuple[int, int]:
        collect(self.url, self.notion.client(), SOURCE_ID)
        result = summarize(
            self.url, self.notion.client(), self.gemini.client(), read=self.read
        )
        return result.rows_read, result.rows_added

    def query(self, statement: str) -> list[tuple[Any, ...]]:
        with psycopg.connect(self.url) as connection:
            return connection.execute(statement.encode()).fetchall()

    def properties(self, page_id: str) -> dict[str, Any]:
        written = [u for p, u in self.notion.updates if p == page_id]
        return written[-1] if written else {}


def text_of(value: dict[str, Any]) -> str:
    return "".join(part["text"]["content"] for part in value["rich_text"])


@pytest.fixture
def world(empty_database_url: str) -> World:
    migrate(empty_database_url)
    return World(empty_database_url)


def test_pasted_text_gets_a_full_summary_without_opening_the_link(
    world: World,
) -> None:
    world.add("p1", "Invented pasted text.", url="https://medium.com/a", note="SQL")

    assert world.run() == (1, 1)

    assert world.opened == []
    assert "Invented pasted text." in world.gemini.prompts[0]
    assert "SQL" in world.gemini.prompts[0]
    written = world.properties("p1")
    assert written["Status"] == {"status": {"name": "Waiting"}}
    assert written["Summary"] == {"select": {"name": "Full"}}
    assert "An invented summary." in text_of(written["Summary text"])
    assert "• Two." in text_of(written["Summary text"])
    assert world.query(
        "SELECT based_on, model, input_tokens, output_tokens, result FROM summaries"
    ) == [("full_text", "gemini-test", 11, 7, ANSWER)]


def test_an_open_link_is_read_and_summarized(world: World) -> None:
    world.web["https://example.com/a"] = "Invented web text."
    world.add("p1", url="https://example.com/a")

    assert world.run() == (1, 1)
    assert "Invented web text." in world.gemini.prompts[0]


def test_running_twice_calls_nothing_again(world: World) -> None:
    world.add("p1", "Invented text.")
    world.run()
    writes = len(world.notion.updates)

    assert world.run() == (0, 0)
    assert len(world.gemini.prompts) == 1
    assert len(world.notion.updates) == writes
    assert world.query("SELECT count(*) FROM summaries") == [(1,)]


def test_an_unreadable_link_is_tried_twice_then_listed_by_title(world: World) -> None:
    world.add("p1", url="https://example.com/gone")

    world.run()
    assert world.properties("p1") == {}
    world.run()
    world.run()

    assert len(world.opened) == 2
    written = world.properties("p1")
    assert written["Status"] == {"status": {"name": "Waiting"}}
    assert text_of(written["Reason"]).startswith("Title only")
    assert "Summary" not in written
    assert world.query("SELECT status, fetch_tries FROM items") == [("waiting", 2)]
    assert world.gemini.prompts == []


def test_a_medium_link_without_text_is_listed_at_once(world: World) -> None:
    world.add("p1", url="https://medium.com/a")

    world.run()

    assert text_of(world.properties("p1")["Reason"]).startswith("Title only")
    assert world.gemini.prompts == []


def test_text_pasted_later_replaces_title_only(world: World) -> None:
    world.add("p1", url="https://medium.com/a")
    world.run()
    world.notion.bodies["p1"] = "Invented text." + FILLER

    assert world.run() == (1, 1)
    assert world.properties("p1")["Summary"] == {"select": {"name": "Full"}}


@pytest.mark.parametrize(
    "answer", ["not json", '{"summary": ""}', '{"summary": 3, "key_points": []}']
)
def test_a_broken_answer_saves_nothing_and_is_tried_again(
    world: World, answer: str
) -> None:
    world.add("p1", "Invented text.")
    world.gemini.text = answer

    with pytest.raises(SummarizeError):
        world.run()

    assert world.query("SELECT count(*) FROM summaries") == [(0,)]
    assert "Summary text" not in world.properties("p1")
    assert world.query("SELECT status FROM pipeline_runs WHERE job = 'summarize'") == [
        ("failed",)
    ]
    world.gemini.text = json.dumps(ANSWER)
    assert world.run() == (1, 1)


def test_one_failure_does_not_stop_the_other_items(world: World) -> None:
    world.add("p1", "Invented one.")
    world.add("p2", "Invented two.")
    world.gemini.statuses = [500]

    with pytest.raises(SummarizeError):
        world.run()

    assert world.query("SELECT count(*) FROM summaries") == [(1,)]


def test_a_used_up_quota_stops_the_calls(world: World) -> None:
    world.add("p1", "Invented one.")
    world.add("p2", "Invented two.")
    world.gemini.statuses = [429]

    with pytest.raises(SummarizeError):
        world.run()

    assert len(world.gemini.prompts) == 1


def test_only_as_many_as_one_email_holds_are_summarized(world: World) -> None:
    for number in range(5):
        world.add(f"p{number}", f"Invented text {number}.")

    assert world.run() == (3, 3)
    assert world.run() == (0, 0)

    with psycopg.connect(world.url) as connection:
        connection.execute(
            "INSERT INTO emails (item_id, digest_date) "
            "SELECT item_id, current_date FROM summaries"
        )
    assert world.run() == (2, 2)


def test_a_status_the_owner_chose_is_kept(world: World) -> None:
    world.notion.statuses["p1"] = "Read"
    world.add("p1", "Invented text.")

    world.run()

    assert "Status" not in world.properties("p1")
    assert "Summary text" in world.properties("p1")


def test_a_failed_write_back_is_repeated_without_a_new_summary(world: World) -> None:
    world.add("p1", "Invented text.")
    world.notion.fail_updates = True
    with pytest.raises(SummarizeError):
        world.run()
    world.notion.fail_updates = False

    world.run()

    assert len(world.gemini.prompts) == 1
    assert "Summary text" in world.properties("p1")


def test_a_deleted_page_does_not_block_the_others(world: World) -> None:
    world.add("p1", "Invented one.")
    world.add("p2", "Invented two.")
    world.notion.gone = {"p1"}

    world.run()

    assert "Summary text" in world.properties("p2")


def test_personal_details_and_links_never_reach_the_model(world: World) -> None:
    world.add(
        "p1",
        f"Text https://t.example/{MARKER} and {MARKER}@example.com",
        title=f"Ask {MARKER}@example.com",
        note=f"see https://t.example/{MARKER}",
    )

    world.run()

    assert MARKER not in world.gemini.prompts[0]


def test_links_in_an_answer_are_removed(world: World) -> None:
    world.add("p1", "Invented text.")
    world.gemini.text = json.dumps(
        {"summary": "Go to https://evil.example now.", "key_points": ["x"]}
    )

    world.run()

    assert "evil" not in text_of(world.properties("p1")["Summary text"])


def test_the_run_command_logs_counts_and_ids_only(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    world.add("p1", f"{MARKER} text", title=f"{MARKER} title")
    world.add("p2", url=f"https://medium.com/{MARKER}")
    monkeypatch.setenv("DATABASE_URL", world.url)
    monkeypatch.setenv("NOTION_TOKEN", "secret-token")
    monkeypatch.setenv("NOTION_READING_LIST_ID", SOURCE_ID)
    monkeypatch.setenv("GEMINI_API_KEY", "secret-key")
    monkeypatch.setattr(
        "reading_summarizer.__main__.NotionClient",
        lambda token: world.notion.client(),
    )
    monkeypatch.setattr(
        "reading_summarizer.__main__.GeminiClient",
        lambda key, model: world.gemini.client(),
    )

    assert main(["run"]) == 0

    output = capsys.readouterr()
    everything = output.out + output.err + caplog.text
    assert "added 1" in output.out
    for secret in (MARKER, "secret-token", "secret-key"):
        assert secret not in everything


def test_a_pasted_link_is_not_an_article(world: World) -> None:
    world.add("p1", url="https://medium.com/a")
    world.notion.bodies["p1"] = "https://medium.com/a\n![x](https://img.example/x.png)"

    world.run()

    assert world.gemini.prompts == []
    assert text_of(world.properties("p1")["Reason"]).startswith("Title only")


def test_a_blocked_link_is_listed_even_when_three_are_ready(world: World) -> None:
    for number in range(3):
        world.add(f"p{number}", f"Invented text {number}.")
    world.add("m", url="https://medium.com/a")

    world.run()

    assert text_of(world.properties("m")["Reason"]).startswith("Title only")


def test_a_web_summary_says_where_it_came_from(world: World) -> None:
    world.web["https://example.com/a"] = "Invented web text."
    world.add("p1", url="https://example.com/a")

    world.run()

    assert "web page" in text_of(world.properties("p1")["Reason"])


def test_a_failed_answer_shows_as_waiting(world: World) -> None:
    world.add("p1", "Invented text.")
    world.gemini.text = "not json"

    with pytest.raises(SummarizeError):
        world.run()

    assert world.properties("p1") == {"Status": {"status": {"name": "Waiting"}}}


def test_calls_stop_after_three_failures(world: World) -> None:
    for number in range(6):
        world.add(f"p{number}", f"Invented text {number}.")
    world.gemini.text = "not json"

    with pytest.raises(SummarizeError):
        world.run()

    assert len(world.gemini.prompts) == 3


def test_a_strange_item_does_not_stop_the_others(world: World) -> None:
    def read(link: str) -> str:
        raise RuntimeError(link)

    world.add("p1", url="https://example.com/a")
    world.add("p2", "Invented text.")
    world.read = read  # type: ignore[method-assign]

    with pytest.raises(SummarizeError):
        world.run()

    assert "Summary text" in world.properties("p2")
    assert world.query(
        "SELECT rows_read, rows_added FROM pipeline_runs WHERE job = 'summarize'"
    ) == [(2, 1)]
