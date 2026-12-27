"""Five invented articles for development. Nothing here is a real article."""

from reading_summarizer.load import RawItem

SAMPLE_ITEMS = [
    RawItem(
        "sample",
        "article-1",
        {
            "title": "Partitioning a table without regret",
            "link": "https://example.com/articles/1",
            "text": "Invented text about Data engineering.",
        },
    ),
    RawItem(
        "sample",
        "article-2",
        {
            "title": "What a data analyst learns from a failed pipeline",
            "link": "https://example.com/articles/2",
            "text": "Invented text about Career.",
        },
    ),
    RawItem(
        "sample",
        "article-3",
        {
            "title": "Window functions with a worked example",
            "link": "https://example.com/articles/3",
            "text": "Invented text about SQL.",
        },
    ),
    RawItem(
        "sample",
        "article-4",
        {
            "title": "A plain guide to evaluating summaries",
            "link": "https://example.com/articles/4",
            "text": "Invented text about GenAI.",
        },
    ),
    RawItem(
        "sample",
        "article-5",
        {
            "title": "When a stream is better than a batch",
            "link": "https://example.com/articles/5",
            "text": "Invented text about Data engineering.",
        },
    ),
]
