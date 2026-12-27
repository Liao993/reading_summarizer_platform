"""The few Notion calls the job makes."""

import re
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx

from reading_summarizer.clean import without_block_page

API = "https://api.notion.com/v1"
VERSION = "2026-12-01"
_TRY_AGAIN = {429, 500, 502, 503, 504, 529}
_TRIES = 5
# A subpage inside a page body. Its 32 characters of id end the link.
_SUBPAGE = re.compile(r'<page url="[^"]*?([0-9a-f]{32})[^"/]*"')
_MAX_SUBPAGES = 3


class NotionError(Exception):
    """Carries a status code only, never what Notion sent back."""


class PageGone(NotionError):
    """The page was deleted or moved out of reach."""


class NotionClient:
    def __init__(
        self,
        token: str,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = httpx.Client(
            headers={"Authorization": f"Bearer {token}", "Notion-Version": VERSION},
            transport=transport,
            timeout=30,
        )
        self._sleep = sleep
        #: Page bodies that Notion returned only in part.
        self.truncated = 0

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        for attempt in range(1, _TRIES + 1):
            try:
                response = self._client.request(method, f"{API}{path}", **kwargs)
            except httpx.HTTPError:
                raise NotionError("Notion did not answer") from None
            if response.status_code not in _TRY_AGAIN or attempt == _TRIES:
                break
            self._sleep(float(response.headers.get("Retry-After", 2**attempt)))
        if response.status_code == 404:
            raise PageGone("Notion answered 404")
        if response.status_code != 200:
            raise NotionError(f"Notion answered {response.status_code}")
        result: dict[str, Any] = response.json()
        return result

    def query(
        self, data_source_id: str, properties: list[str], edited_since: str | None
    ) -> Iterator[dict[str, Any]]:
        """Every page of a data source, or those edited since a time."""
        body: dict[str, Any] = {
            "page_size": 100,
            "sorts": [{"timestamp": "created_time", "direction": "ascending"}],
        }
        if edited_since:
            body["filter"] = {
                "timestamp": "last_edited_time",
                "last_edited_time": {"on_or_after": edited_since},
            }
        while True:
            answer = self._request(
                "POST",
                f"/data_sources/{data_source_id}/query",
                # Without this list, Notion returns the title only.
                params={"filter_properties": properties},
                json=body,
            )
            if answer.get("request_status", {}).get("type") == "incomplete":
                # Carrying on would skip the rest for good.
                raise NotionError("Notion returned part of the list")
            yield from answer["results"]
            if not answer["has_more"]:
                return
            body = {**body, "start_cursor": answer["next_cursor"]}

    def page_markdown(self, page_id: str) -> str:
        """The page's text, followed by the text of its first subpages.

        A site's "you are blocked" message is left out of each of them.
        """
        body = self._markdown(page_id)
        parts = [body]
        for subpage in _SUBPAGE.findall(body)[:_MAX_SUBPAGES]:
            try:
                parts.append(self._markdown(subpage))
            except PageGone:
                continue
        return "\n\n".join(without_block_page(part) for part in parts).strip()

    def _markdown(self, page_id: str) -> str:
        answer = self._request("GET", f"/pages/{page_id}/markdown")
        self.truncated += bool(answer.get("truncated"))
        return str(answer["markdown"])

    def page(self, page_id: str) -> dict[str, Any]:
        page = self._request("GET", f"/pages/{page_id}")
        if page.get("in_trash"):
            raise PageGone("in the trash")
        return page

    def status(self, page_id: str) -> str:
        page = self.page(page_id)
        return str(page["properties"]["Status"]["status"]["name"])

    def update(self, page_id: str, properties: dict[str, Any]) -> None:
        self._request("PATCH", f"/pages/{page_id}", json={"properties": properties})

    def set_title(self, page_id: str, title: str) -> None:
        self.update(page_id, {"Title": {"title": [{"text": {"content": title}}]}})
