"""No test touches the network. Every address and page is invented."""

import httpx
import pytest

from reading_summarizer.webread import NotOpened, ReadFailed, read_page

TEXT = "Invented sentence about partitioning. " * 30
HTML = (
    "<html><head><title>t</title><style>x{}</style></head><body><nav>Menu</nav>"
    f"<article><h1>Heading</h1><p>{TEXT}</p><script>bad()</script></article>"
    "<footer>Footer words</footer></body></html>"
)


class Web:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.routes: dict[str, httpx.Response] = {}
        self.addresses = {"example.com": ["93.184.216.34"]}

    def read(self, url: str) -> str:
        return read_page(
            url,
            transport=httpx.MockTransport(self.handle),
            resolve=lambda host: self.addresses.get(host, ["93.184.216.34"]),
        )

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = f"https://{request.headers['Host']}{request.url.path}"
        if url in self.routes:
            return self.routes[url]
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, html=HTML)


@pytest.fixture
def web() -> Web:
    return Web()


def test_the_article_text_is_kept_without_menus_and_scripts(web: Web) -> None:
    text = web.read("https://example.com/a")

    assert "partitioning" in text and "Heading" in text
    for noise in ("Menu", "Footer words", "bad()", "x{}"):
        assert noise not in text


def test_the_request_goes_to_the_checked_address(web: Web) -> None:
    web.read("https://example.com/a")

    request = web.requests[-1]
    assert request.url.host == "93.184.216.34"
    assert request.headers["Host"] == "example.com"
    assert request.extensions["sni_hostname"] == "example.com"
    assert "reading-summarizer" in request.headers["User-Agent"]


@pytest.mark.parametrize(
    "url",
    [
        "https://medium.com/@a/post",
        "https://blog.medium.com/post",
        "https://MEDIUM.com./post",
        "https://www.linkedin.com/pulse/x",
        "https://lnkd.in/x",
    ],
)
def test_some_sites_are_never_requested(web: Web, url: str) -> None:
    with pytest.raises(NotOpened):
        web.read(url)

    assert web.requests == []


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/a",
        "file:///etc/passwd",
        "https://user:pw@example.com/a",
        "https://example.com:8443/a",
        "not a link",
    ],
)
def test_only_plain_https_links_are_opened(web: Web, url: str) -> None:
    with pytest.raises(NotOpened):
        web.read(url)

    assert web.requests == []


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.0.0.5", "169.254.169.254", "::1", "fd00::1", "100.64.0.1"],
)
def test_private_addresses_are_never_reached(web: Web, address: str) -> None:
    web.addresses["inside.example"] = ["93.184.216.34", address]

    with pytest.raises(ReadFailed):
        web.read("https://inside.example/a")

    assert web.requests == []


@pytest.mark.parametrize(
    "target",
    ["https://medium.com/x", "http://example.com/x", "https://inside.example/"],
)
def test_every_redirect_is_checked(web: Web, target: str) -> None:
    web.addresses["inside.example"] = ["10.0.0.1"]
    web.routes["https://example.com/a"] = httpx.Response(
        302, headers={"Location": target}
    )

    with pytest.raises((NotOpened, ReadFailed)):
        web.read("https://example.com/a")

    assert [r.url.path for r in web.requests] == ["/robots.txt", "/a"]


def test_robots_rules_are_followed(web: Web) -> None:
    web.routes["https://example.com/robots.txt"] = httpx.Response(
        200, text="User-agent: *\nDisallow: /private\n"
    )

    with pytest.raises(NotOpened):
        web.read("https://example.com/private/a")

    assert [r.url.path for r in web.requests] == ["/robots.txt"]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(403),
        httpx.Response(200, html="<html><body><p>Log in to read</p></body></html>"),
        httpx.Response(
            200, content=b"%PDF", headers={"Content-Type": "application/pdf"}
        ),
        httpx.Response(200, html="a" * 3_000_000),
    ],
    ids=["refused", "too-little-text", "not-html", "too-big"],
)
def test_an_unreadable_page_fails(web: Web, response: httpx.Response) -> None:
    web.routes["https://example.com/a"] = response

    with pytest.raises(ReadFailed):
        web.read("https://example.com/a")


def test_robots_rules_hold_after_a_redirect_on_the_same_site(web: Web) -> None:
    web.routes["https://example.com/robots.txt"] = httpx.Response(
        200, text="User-agent: *\nDisallow: /private\n"
    )
    web.routes["https://example.com/a"] = httpx.Response(
        302, headers={"Location": "/private/b"}
    )

    with pytest.raises(NotOpened):
        web.read("https://example.com/a")

    assert [r.url.path for r in web.requests] == ["/robots.txt", "/a"]


def test_a_moved_robots_file_is_followed(web: Web) -> None:
    web.routes["https://example.com/robots.txt"] = httpx.Response(
        301, headers={"Location": "https://www.example.com/robots.txt"}
    )
    web.routes["https://www.example.com/robots.txt"] = httpx.Response(
        200, text="User-agent: *\nDisallow: /\n"
    )

    with pytest.raises(NotOpened):
        web.read("https://example.com/a")


def test_a_broken_redirect_only_fails_that_link(web: Web) -> None:
    web.routes["https://example.com/a"] = httpx.Response(
        302, headers={"Location": "https://["}
    )

    with pytest.raises(ReadFailed):
        web.read("https://example.com/a")


def test_a_block_page_fails(web: Web) -> None:
    web.routes["https://example.com/a"] = httpx.Response(
        200,
        html="<p>Why have I been blocked?</p><p>" + "Invented words. " * 40 + "</p>",
    )

    with pytest.raises(ReadFailed):
        web.read("https://example.com/a")
