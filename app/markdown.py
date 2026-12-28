"""Markdown versions of the public pages, negotiated with `Accept` (md4a)."""

import re

from bs4 import BeautifulSoup
from fastapi import Request

# md4a's middleware converts on the event loop, which would hold up every other
# request while a large gallery is parsed. These are the functions it uses; they
# are not public API, so md4a-fastapi stays pinned and the tests cover them.
from md4a._negotiation import accepts_markdown, html_to_markdown

from app import config

CONTENT_TYPE = "text/markdown; charset=utf-8"

# Page controls that only help someone looking at the page. The breadcrumb's
# links stay: they lead from a nested collection to its parent.
_STRIP_SELECTORS = (
    "script",
    "footer",
    "dialog",
    ".site-nav",
    ".artwork-pager",
    ".breadcrumb [aria-hidden]",
    ".breadcrumb [aria-current]",
)

_ALT_SPECIALS = re.compile(r"([\\\[\]`*_<>&!])")


def wanted(request: Request) -> bool:
    """Whether the client accepts text/markdown (`q=0` refuses it)."""
    return accepts_markdown(", ".join(request.headers.getlist("accept")))


def from_html(html: str, base_url: str) -> str:
    """Convert a rendered page. CPU-bound: call it from a sync route."""
    soup = BeautifulSoup(html, "html.parser")
    origin = base_url.rstrip("/")
    # Saved Markdown has no page address to resolve a relative link against.
    for name in ("href", "src"):
        for tag in soup.select(f'[{name}^="/"]'):
            tag[name] = origin + str(tag[name])
    if image := soup.select_one('meta[property="og:image"][content]'):
        url = str(image["content"])
        if url.startswith(f"{config.SITE_URL}/"):
            image["content"] = origin + url.removeprefix(config.SITE_URL)
    # `escape_misc` covers page text but not attributes, where a title such as
    # "Study](https://..." would end the link early.
    for tag in soup.select("[alt]"):
        tag["alt"] = _ALT_SPECIALS.sub(r"\\\1", " ".join(str(tag["alt"]).split()))
    for tag in soup.select("[title]"):
        tag["title"] = " ".join(str(tag["title"]).split()).replace("\\", "\\\\")
    return html_to_markdown(
        str(soup),
        content_selector="body",
        strip_selectors=_STRIP_SELECTORS,
        escape_misc=True,
        frontmatter=True,
    )
