"""Local UI preview with two fixed, same-origin Cloudflare AI Search routes."""

import asyncio
import random
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Literal
from urllib.parse import quote, unquote

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

HERE = Path(__file__).parent
HOST = "127.0.0.1"
PORT = 8743
ENDPOINT = "https://find.artazzen.art"
GALLERY = "https://artazzen.com"

app = FastAPI(openapi_url=None)


class GalleryCards(HTMLParser):
    """Extract only artwork links paired with their own public 480px derivative."""

    def __init__(self) -> None:
        super().__init__()
        self.cards: dict[str, dict[str, str]] = {}
        self.href = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "a":
            self.href = values.get("href") or ""
        if tag != "img" or not self.href.startswith("/artwork/"):
            return
        title = (values.get("alt") or "").strip()
        image = values.get("src") or ""
        thumb = re.fullmatch(
            r"/images/(?:v[0-9a-f]+/)?\.derived/([^/]+)\.480\.webp", image
        )
        if not thumb:
            return
        # Older gallery pages used raw filenames for links but quoted derivatives.
        name = unquote(thumb[1])
        target = self.href.removeprefix("/artwork/")
        if (
            not title
            or not name
            or name.startswith(".")
            or re.search(r"[/\\\x00-\x1f]", name)
            or name not in (target, unquote(target))
        ):
            return
        href = GALLERY + "/artwork/" + quote(name, safe="")
        self.cards[href] = {"title": title, "href": href, "image": GALLERY + image}

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self.href = ""


def is_html(response: httpx.Response) -> bool:
    media = response.headers.get("content-type", "").split(";")[0]
    return response.status_code == 200 and media.strip().lower() == "text/html"


async def available(client: httpx.AsyncClient, href: str) -> bool:
    # The gallery detail route supports GET. Check headers without downloading the page.
    try:
        async with client.stream("GET", href) as response:
            return is_html(response)
    except httpx.HTTPError:
        return False


@app.get("/picks")
async def picks(request: Request, response: Response) -> list[dict[str, str]]:
    """Read the public gallery for this preview. Never use these cards as authorization."""
    if (
        request.headers.get("x-find-preview") != "1"
        or request.headers.get("host") != f"{HOST}:{PORT}"
    ):
        raise HTTPException(status_code=403)
    response.headers["Cache-Control"] = "no-store"
    headers = {"Accept": "text/html", "Cache-Control": "no-cache"}
    async with httpx.AsyncClient(
        timeout=5, headers=headers, follow_redirects=False
    ) as client:
        try:
            index = await client.get(GALLERY + "/")
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502) from exc
        if not is_html(index):
            raise HTTPException(status_code=502)
        parser = GalleryCards()
        parser.feed(index.text)
        parser.close()
        selected = random.sample(list(parser.cards), k=min(len(parser.cards), 4))
        checks = await asyncio.gather(*(available(client, url) for url in selected))
        return [
            parser.cards[url] for url, ok in zip(selected, checks, strict=True) if ok
        ]


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=32768)


class Query(BaseModel):
    messages: list[Message] = Field(min_length=1, max_length=13)


@app.post("/search")
@app.post("/chat/completions")
async def query(request: Request, query: Query) -> Response:
    """Send only the messages to the public endpoint, without browser credentials."""
    origin = f"http://{HOST}:{PORT}"
    if request.headers.get("origin") != origin:
        raise HTTPException(status_code=403)
    route = request.scope["route"].path
    try:
        async with httpx.AsyncClient(timeout=25) as client:
            result = await client.post(ENDPOINT + route, json=query.model_dump())
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502) from exc
    return Response(
        result.content,
        media_type="application/json",
        status_code=result.status_code,
        headers={"Cache-Control": "no-store"},
    )


@app.get("/")
@app.get("/{asset}")
def page(asset: str = "index.html") -> FileResponse:
    if asset not in {"index.html", "find.css", "find.js", "blooms.png"}:
        raise HTTPException(status_code=404)
    return FileResponse(HERE / asset)


if __name__ == "__main__":
    uvicorn.run(app, host=HOST, port=PORT, proxy_headers=False)
