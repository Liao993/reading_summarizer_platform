from reading_summarizer.clean import clean

MARKER = "ZEBRAMARKER"


def test_addresses_and_links_are_removed() -> None:
    text = clean(
        f"Read [the guide](https://t.example/c?u={MARKER}) or "
        f"https://t.example/{MARKER}, then write to {MARKER}@example.com. "
        f"![chart](https://img.example/{MARKER}.png) www.{MARKER}.com "
        f'<mention-page url="https://app.notion.com/{MARKER}"/>'
    )

    assert MARKER not in text
    assert "the guide" in text


def test_a_newsletter_footer_is_cut() -> None:
    body = "Useful text.\n" * 20 + f"Unsubscribe here\nYou are {MARKER}, 1 Some Road\n"

    text = clean(body, newsletter=True)

    assert "Useful text." in text
    assert MARKER not in text and "Unsubscribe" not in text


def test_the_word_unsubscribe_early_in_an_article_is_kept() -> None:
    body = "How to unsubscribe users safely.\n" + "Useful text.\n" * 20

    assert clean(body, newsletter=True) == body.strip()


def test_comparisons_in_code_are_kept() -> None:
    text = "WHERE a < 10\nAND b > 5 AND x <b and c> d"

    assert clean(text) == text


def test_a_link_with_brackets_loses_its_tracking_code() -> None:
    assert MARKER not in clean(f"see https://x.example/a_(b)?token={MARKER} now")
