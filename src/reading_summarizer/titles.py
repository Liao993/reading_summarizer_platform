"""A title made from the link, for a page saved without one. Nothing is fetched."""

import re
from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from reading_summarizer.clean import clean

# Links of a LinkedIn post carry no words to make a title from.
_LINKEDIN = ("linkedin.com", "lnkd.in")
_OWNER_TIME = ZoneInfo("America/New_York")
_FIRST_WORDS = 8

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


def _linkedin_title(body: str, added: str | None) -> str:
    words = clean(body).replace("#", " ").replace("*", " ").split()
    words = [word for word in words if any(c.isalnum() for c in word)]
    if words:
        return " ".join(words[:_FIRST_WORDS])[:200]
    if not added:
        return "LinkedIn post"
    day = datetime.fromisoformat(added).astimezone(_OWNER_TIME)
    return f"LinkedIn post, {day:%b} {day.day}, {day.year}"


def title_from_link(url: str, body: str = "", added: str | None = None) -> str | None:
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    host = parts.hostname or ""
    if any(host == site or host.endswith(f".{site}") for site in _LINKEDIN):
        return _linkedin_title(body, added)
    last = parts.path.rstrip("/").rsplit("/", 1)[-1]
    if _WORDS.fullmatch(last):
        return _ID.sub("", last).replace("-", " ").capitalize()[:200]
    return f"Saved link from {parts.hostname}" if parts.hostname else None
