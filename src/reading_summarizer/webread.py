"""Open a public web page and return its text, carefully."""

import ipaddress
import socket
import time
from collections.abc import Callable
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from reading_summarizer.clean import is_block_page

AGENT = "reading-summarizer/0.1 (personal reading list)"
# Never requested: these sites do not allow automatic collection.
BLOCKED = ("medium.com", "linkedin.com", "lnkd.in")
MAX_BYTES = 2_000_000
MAX_SECONDS = 30.0
MIN_CHARACTERS = 500
_REDIRECTS = 5
_MOVED = (301, 302, 303, 307, 308)

Resolve = Callable[[str], list[str]]


class NotOpened(Exception):
    """The app does not open this link. Trying again would not help."""


class ReadFailed(Exception):
    """The page could not be read this time."""


def _resolve(host: str) -> list[str]:
    return [str(info[4][0]) for info in socket.getaddrinfo(host, 443)]


def _host_of(url: str) -> str:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise NotOpened from None
    host = (parts.hostname or "").rstrip(".")
    plain = parts.scheme == "https" and port in (None, 443) and not parts.username
    if not host or not plain:
        raise NotOpened
    if any(host == site or host.endswith(f".{site}") for site in BLOCKED):
        raise NotOpened
    return host


def _get(client: httpx.Client, url: str, resolve: Resolve) -> tuple[int, str, bytes]:
    """One request, to an address that was checked. Returns status, location, body."""
    host = _host_of(url)
    try:
        addresses = resolve(host)
        # Every address must be public, and the request goes to the checked one,
        # so a name cannot change its answer between the check and the request.
        if not all(ipaddress.ip_address(a).is_global for a in addresses):
            raise ReadFailed
        target = httpx.URL(url).copy_with(host=addresses[0])
        deadline = time.monotonic() + MAX_SECONDS
        with client.stream(
            "GET",
            target,
            headers={"Host": host},
            extensions={"sni_hostname": host},
        ) as response:
            body = bytearray()
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > MAX_BYTES or time.monotonic() > deadline:
                    raise ReadFailed
            kind = response.headers.get("Content-Type", "")
            if response.status_code == 200 and not kind.startswith("text/"):
                raise ReadFailed
            location = response.headers.get("Location", "")
            return response.status_code, location, bytes(body)
    except (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError, IndexError):
        raise ReadFailed from None


def may_open(url: str) -> bool:
    """False for a link the app never requests."""
    try:
        _host_of(url)
    except NotOpened:
        return False
    return True


def _next(url: str, location: str) -> str:
    try:
        return urljoin(url, location)
    except ValueError:
        raise ReadFailed from None


def _robots(client: httpx.Client, url: str, resolve: Resolve) -> RobotFileParser:
    """The rules of the site, following its redirects. No file allows everything."""
    robots = urljoin(url, "/robots.txt")
    rules = RobotFileParser()
    for _ in range(_REDIRECTS):
        status, location, body = _get(client, robots, resolve)
        if status in _MOVED and location:
            robots = _next(robots, location)
            continue
        if status >= 500 or status == 429:
            raise ReadFailed
        lines = body.decode("utf-8", "replace").splitlines() if status == 200 else []
        rules.parse(lines)
        return rules
    raise ReadFailed


class _Text(HTMLParser):
    """Text of <article> or <main>, else of the whole page, without menus."""

    _SKIP = {"script", "style", "nav", "header", "footer", "aside", "form", "svg"}
    _BLOCKS = {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "pre", "tr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skipping = 0
        self.inside = 0
        self.all: list[str] = []
        self.main: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # A page's own header holds its title, so it is kept inside an article.
        if tag in self._SKIP and not (tag == "header" and self.inside):
            self.skipping += 1
        elif tag in ("article", "main"):
            self.inside += 1
        if tag in self._BLOCKS:
            self.handle_data("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP and self.skipping:
            self.skipping -= 1
        elif tag in ("article", "main") and self.inside:
            self.inside -= 1

    def handle_data(self, data: str) -> None:
        if not self.skipping:
            self.all.append(data)
            if self.inside:
                self.main.append(data)

    def text(self) -> str:
        chosen = "".join(self.main)
        if len(chosen.strip()) < MIN_CHARACTERS:
            chosen = "".join(self.all)
        lines = (" ".join(line.split()) for line in chosen.splitlines())
        return "\n".join(line for line in lines if line)


def read_page(
    url: str,
    transport: httpx.BaseTransport | None = None,
    resolve: Resolve = _resolve,
) -> str:
    with httpx.Client(
        headers={"User-Agent": AGENT},
        transport=transport,
        timeout=15,
        follow_redirects=False,
        # A proxy from the environment would undo the address check.
        trust_env=False,
    ) as client:
        rules: dict[str, RobotFileParser] = {}
        for _ in range(_REDIRECTS):
            host = _host_of(url)
            if host not in rules:
                rules[host] = _robots(client, url, resolve)
            # Asked for every address, also after a redirect on the same site.
            if not rules[host].can_fetch(AGENT, url):
                raise NotOpened
            status, location, body = _get(client, url, resolve)
            if status in _MOVED and location:
                url = _next(url, location)
                continue
            if status != 200:
                raise ReadFailed
            parser = _Text()
            parser.feed(body.decode("utf-8", "replace"))
            text = parser.text()
            # A login wall or a page built by scripts has next to no text.
            if len(text) < MIN_CHARACTERS or is_block_page(text):
                raise ReadFailed
            return text
    raise ReadFailed
