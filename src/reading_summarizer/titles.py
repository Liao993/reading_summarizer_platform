"""A title made from the link, for a page saved without one. Nothing is fetched."""

import re
from urllib.parse import urlsplit

# "Share link via" saves a line of text with the link and leaves the URL empty.
_SHARED = re.compile(r"on Medium: \[?(https://[^\s)<>\"\]]+)")
_ANY = re.compile(r"https://[^\s)<>\"\]]+")
# A longer body is an article, whose links are not the article's own address.
_SHORT_BODY = 500
# Images and Notion's tags, such as a subpage, carry links that are not the article.
_NOT_TEXT = re.compile(r"!\[[^\]]*\]\([^)]*\)|<[^<>]*>")
_WORDS = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)+")
# Medium ends a link with an id.
_ID = re.compile(r"-[0-9a-f]{8,}$")


def saved_link(url: str | None, body: str) -> str | None:
    if url:
        return url
    body = _NOT_TEXT.sub(" ", body)
    found = _SHARED.search(body)
    if found:
        return found[1]
    found = _ANY.search(body) if len(body) < _SHORT_BODY else None
    return found[0] if found else None


def title_from_link(url: str) -> str | None:
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    last = parts.path.rstrip("/").rsplit("/", 1)[-1]
    if _WORDS.fullmatch(last):
        return _ID.sub("", last).replace("-", " ").capitalize()[:200]
    return f"Saved link from {parts.hostname}" if parts.hostname else None
