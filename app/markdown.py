"""Markdown versions of the public pages, negotiated with `Accept` (md4a)."""

from fastapi import FastAPI, Request
from md4a import MarkdownForAgentsMiddleware
from starlette.types import Receive, Scope, Send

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


class _PublicMarkdownMiddleware(MarkdownForAgentsMiddleware):
    """Leave /admin alone: it is a browser interface, not content."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].startswith("/admin"):
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


def add_markdown(app: FastAPI) -> None:
    """Convert public HTML pages for clients that accept text/markdown."""
    app.add_middleware(
        _PublicMarkdownMiddleware,
        # md4a stores bodies without headers and nothing purges its store, so a
        # stored page would lose Content-Signal and outlive catalog changes.
        cache_responses=False,
        content_selector="body",
        strip_selectors=_STRIP_SELECTORS,
        frontmatter=True,
    )


def may_get_markdown(request: Request) -> bool:
    """Whether md4a might convert this response (it also honours `q=0`)."""
    return "text/markdown" in request.headers.get("accept", "").lower()


def absolute_links(html: bytes, base_url: str) -> bytes:
    """Root-relative `href` and `src` made absolute, so saved Markdown works.

    Jinja escapes quotes in page text, so only real attributes match.
    """
    base = base_url.rstrip("/").encode()
    for name in (b"href", b"src"):
        html = html.replace(b" " + name + b'="/', b" " + name + b'="' + base + b"/")
    return html
