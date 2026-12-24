"""Application factory: lifespan, mounts, middleware, routers."""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import config, curation, markdown, media, sidecars, watcher
from app.routes_admin import router as admin_router
from app.routes_public import router as public_router
from app.security import _SecurityHeadersMiddleware

logger = logging.getLogger(__name__)


def _prepare_volume() -> None:
    media.recover_purges()
    config.runtime_ai_config = config._load_ai_config()
    sidecars._validate_and_migrate_sidecars()
    curation.ensure_registries()
    curation.migrate_legacy_collections()
    curation.sync_series_mirrors()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(_prepare_volume)
    if not media.purge_configured():
        logger.warning(
            "CLOUDFLARE_API_TOKEN or CLOUDFLARE_ZONE_ID is unset: nothing is "
            "purged, so edge copies of images are capped at 1 day and of public "
            "pages at 5 minutes"
        )
    # A deploy can change templates. The volume keeps the previous deployment
    # from overlapping this one, so no page from it is cached after this purge.
    media.purge_pages()
    intake = app.state.intake = watcher.Intake()
    await intake.start()
    try:
        yield
    finally:
        await intake.close()
        await asyncio.to_thread(media.flush_purges, drain=True)


def create_app() -> FastAPI:
    # The schema lists every /admin route. Nothing reads it over HTTP, and with
    # no schema URL FastAPI also leaves out /docs and /redoc.
    app = FastAPI(title="Artwork Gallery", openapi_url=None, lifespan=lifespan)
    config.templates.env.globals["static_url"] = media.static_url
    app.mount("/static", media.VersionedStaticFiles(), name="static")
    app.mount(config.IMAGES_URL_PREFIX, media.PublicImageFiles(), name="images")
    # Added first, so it runs inside the others and their headers also reach
    # the Markdown responses.
    markdown.add_markdown(app)
    app.add_middleware(_SecurityHeadersMiddleware)
    app.add_middleware(media.CacheTagMiddleware)
    app.include_router(admin_router)
    app.include_router(public_router)
    return app
