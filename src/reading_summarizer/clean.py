"""Remove what the model does not need: links, email addresses, footers."""

import re

# [text](link) and ![text](link) keep their text.
_MARKDOWN_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
# Notion's own tags carry links in their attributes.
# A tag has a name and quoted attributes only, so "a < 10 and b > 5" stays.
_TAG = re.compile(r"""</?[a-z][a-z0-9_-]*(?:[ \t]+[a-z-]+="[^"\n]*")*[ \t]*/?>""")
_LINK = re.compile(r"(?i)\b(?:https?://|www\.|mailto:)[^\s<>\"']+")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_FOOTER = re.compile(
    r"(?i)unsubscribe|manage (?:your )?(?:preferences|subscription)|"
    r"you(?:'re| are) receiving this|update your preferences|view (?:this )?in"
)


def _without_footer(text: str) -> str:
    """Cut at the first footer line in the second half. Earlier ones are content."""
    lines = text.splitlines(keepends=True)
    for number in range(len(lines) // 2, len(lines)):
        if _FOOTER.search(lines[number]):
            return "".join(lines[:number])
    return text


# What a site shows instead of the article when it refuses a visitor. Notion saves
# it as the page's text.
_CLOUDFLARE = re.compile(
    r"(?is)(?:#+[ \t]*)?why have i been blocked\?.{0,1000}?"
    r"found at the bottom of this page\."
)
_BLOCK_WORDS = re.compile(
    r"(?i)why have i been blocked|just a moment\.\.\.|checking your browser|"
    r"enable javascript and cookies to continue|verify you are (?:a )?human"
)
# A longer text with these words is an article about them.
_BLOCK_PAGE_MAX = 2000


def is_block_page(text: str) -> bool:
    return len(text) < _BLOCK_PAGE_MAX and bool(_BLOCK_WORDS.search(text))


def without_block_page(text: str) -> str:
    """The text without a site's refusal. Anything pasted beside it stays."""
    rest = _CLOUDFLARE.sub("", text)
    return "" if is_block_page(rest) else rest


def clean(text: str, *, newsletter: bool = False) -> str:
    if newsletter:
        text = _without_footer(text)
    text = _MARKDOWN_LINK.sub(r"\1", text)
    text = _TAG.sub("", text)
    text = _LINK.sub("", text)
    return _EMAIL.sub("", text).strip()
