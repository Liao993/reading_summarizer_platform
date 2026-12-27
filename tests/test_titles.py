import pytest

from reading_summarizer.titles import saved_link, title_from_link


@pytest.mark.parametrize(
    ("url", "title"),
    [
        ("https://medium.com/x/a-plain-guide-31e9974ed20c", "A plain guide"),
        ("https://blog.example/posts/window-functions/?utm=1", "Window functions"),
        ("https://example.com/p/gC25ZmK9", "Saved link from example.com"),
        ("https://[", None),
        ("not a link", None),
    ],
)
def test_a_title_is_made_from_the_link(url: str, title: str | None) -> None:
    assert title_from_link(url) == title


def test_a_link_inside_a_long_article_is_not_its_address() -> None:
    body = "See https://other.example/page " + "Invented words. " * 100

    assert saved_link(None, body) is None


def test_links_of_subpages_and_images_are_not_the_address() -> None:
    body = (
        '<page url="https://app.notion.com/p/abc">Content</page> '
        "![x](https://img.example/a-b.png)"
    )

    assert saved_link(None, body) is None


@pytest.mark.parametrize(
    ("body", "title"),
    [
        ("![](https://img.example/a.png)", "LinkedIn post, Dec 26, 2026"),
        (
            "## Invented words about a pipeline that broke on a quiet Friday",
            "Invented words about a pipeline that broke on",
        ),
    ],
)
def test_a_linkedin_post_is_named_by_its_text_or_date(body: str, title: str) -> None:
    link = "https://lnkd.in/p/gC25ZmK9"

    # 02:00 UTC is still the evening before for the owner.
    assert title_from_link(link, body, "2026-12-27T02:00:00.000Z") == title
