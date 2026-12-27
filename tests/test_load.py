import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psycopg
import pytest

from reading_summarizer.__main__ import main
from reading_summarizer.db import migrate
from reading_summarizer.load import LoadError, RawItem, load
from reading_summarizer.sample_data import SAMPLE_ITEMS

MARKER = "ZEBRAMARKER"


@pytest.fixture
def url(empty_database_url: str) -> str:
    migrate(empty_database_url)
    return empty_database_url


def query(url: str, statement: str) -> list[tuple[Any, ...]]:
    with psycopg.connect(url) as connection:
        return connection.execute(statement.encode()).fetchall()


def count_items(url: str) -> int:
    return int(query(url, "SELECT count(*) FROM raw_items")[0][0])


def test_loading_twice_adds_nothing(url: str) -> None:
    first = load(url, SAMPLE_ITEMS)
    second = load(url, SAMPLE_ITEMS)

    assert (first.rows_read, first.rows_added) == (5, 5)
    assert (second.rows_read, second.rows_added) == (5, 0)
    assert count_items(url) == 5
    assert query(
        url, "SELECT status, rows_read, rows_added FROM pipeline_runs ORDER BY id"
    ) == [("succeeded", 5, 5), ("succeeded", 5, 0)]


def test_text_pasted_later_adds_one_new_row(url: str) -> None:
    link = RawItem("sample", "a1", {"link": "https://example.com/a1"})
    with_text = RawItem("sample", "a1", {**link.payload, "text": "Invented text."})

    load(url, [link])
    result = load(url, [with_text])

    assert result.rows_added == 1
    assert count_items(url) == 2


def test_the_payload_is_stored_as_it_arrived(url: str) -> None:
    payload = {"title": "Invented", "tags": ["a", "b"], "note": None, "ü": "é"}

    load(url, [RawItem("sample", "a1", payload)])

    assert query(url, "SELECT payload FROM raw_items") == [(payload,)]


# Postgres refuses a zero byte, so the second item fails inside the database.
BROKEN = [
    RawItem("sample", "good", {"title": f"{MARKER} fine"}),
    RawItem("sample", "bad", {"title": f"{MARKER} \x00"}),
]


def test_a_failed_run_is_recorded_and_nothing_stays_behind(url: str) -> None:
    with pytest.raises(LoadError):
        load(url, BROKEN)

    assert count_items(url) == 0
    status, added, error_type, finished = query(
        url,
        "SELECT status, rows_added, error_type, finished_at IS NOT NULL "
        "FROM pipeline_runs",
    )[0]
    assert (status, added, finished) == ("failed", 0, True)
    assert error_type


def test_a_lost_connection_still_records_the_failure(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def lose_the_connection(connection: psycopg.Connection, *args: object) -> int:
        query(url, f"SELECT pg_terminate_backend({connection.info.backend_pid})")
        connection.execute("SELECT 1")
        return 0

    monkeypatch.setattr("reading_summarizer.load._insert", lose_the_connection)

    with pytest.raises(LoadError):
        load(url, SAMPLE_ITEMS)

    assert query(url, "SELECT status FROM pipeline_runs") == [("failed",)]


@pytest.mark.parametrize("items", [BROKEN, BROKEN[:1]], ids=["failing", "working"])
def test_logs_contain_no_titles_or_text(
    url: str,
    items: list[RawItem],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr("reading_summarizer.__main__.SAMPLE_ITEMS", items)
    monkeypatch.setattr("reading_summarizer.__main__.LOCAL_HOSTS", {"127.0.0.1"})

    exit_code = main(["sample-load"])

    output = capsys.readouterr()
    assert exit_code == (1 if len(items) > 1 else 0)
    assert "run" in output.out + output.err
    assert MARKER not in output.out + output.err + caplog.text


def test_invented_articles_never_go_to_a_remote_database(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db.example.com/reading")

    assert main(["sample-load"]) == 2
    assert "p@" not in capsys.readouterr().err


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://u@localhost/reading?host=db.example.com",
        "postgresql://u@localhost,db.example.com/reading",
        "postgresql://u@localhost/reading?hostaddr=203.0.113.5",
    ],
)
def test_a_url_cannot_smuggle_in_a_remote_host(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", url)

    assert main(["sample-load"]) == 2


def test_text_that_changes_back_adds_a_third_row(url: str) -> None:
    first = RawItem("sample", "a1", {"text": "Invented A."})
    second = RawItem("sample", "a1", {"text": "Invented B."})

    added = [load(url, [item]).rows_added for item in (first, second, first)]

    assert added == [1, 1, 1]
    assert count_items(url) == 3


def test_a_second_load_waits_for_the_first(url: str) -> None:
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: load(url, SAMPLE_ITEMS), range(8)))

    assert sum(result.rows_added for result in results) == 5
    assert count_items(url) == 5
