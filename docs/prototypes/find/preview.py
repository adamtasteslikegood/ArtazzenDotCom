"""Local UI preview with two fixed, same-origin Cloudflare AI Search routes."""

from pathlib import Path
from typing import Literal

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

HERE = Path(__file__).parent
HOST = "127.0.0.1"
PORT = 8743
ENDPOINT = "https://find.artazzen.art"

app = FastAPI(openapi_url=None)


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
