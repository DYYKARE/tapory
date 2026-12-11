import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from api.routers import admin, agents, audit, auth, conversations, entries, grants, live, users
from auth.roles import sync_super_admins
from core.config import settings
from core.db import SessionLocal, engine
from core.migrations import run_migrations
from services.audit import purge_old

log = logging.getLogger("tap")


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.jwt_secret.startswith(("dev-secret", "change-me")):
        if not settings.database_url.startswith("sqlite"):
            raise RuntimeError("TAP_JWT_SECRET is a placeholder. Set a real secret, e.g. `openssl rand -hex 32`.")
        log.warning("TAP_JWT_SECRET is a placeholder: fine for local development, never for a real deployment.")
    run_migrations(engine)
    with SessionLocal() as db:
        purge_old(db)
        sync_super_admins(db)
    if settings.oidc_enabled and not settings.super_admins:
        log.warning("OIDC is on but TAP_SUPER_ADMIN_EMAILS is empty: nobody will be an admin.")
    if settings.oidc_enabled and not settings.allowed_domains:
        log.warning("OIDC is on but TAP_OIDC_ALLOWED_DOMAINS is empty: every sign-in will be refused.")
    yield


app = FastAPI(title="tapshoulder", version="0.1.0", lifespan=lifespan)
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(entries.router)
app.include_router(agents.router)
app.include_router(audit.router)
app.include_router(admin.router)
app.include_router(grants.router)
app.include_router(conversations.router)
app.include_router(live.router)


@app.get("/health")
def health():
    return {"status": "ok"}


def _web_dir() -> Path | None:
    d = Path(settings.web_dir) if settings.web_dir else Path(__file__).parents[1] / "web" / "dist"
    return d if (d / "index.html").exists() else None


if (web := _web_dir()) is not None:
    # The panel uses hash routing, so only "/" and its assets need serving.
    app.mount("/assets", StaticFiles(directory=web / "assets"), name="assets")

    # Logo / favicon copied from web/public by the build. Served from a fixed allow-list built at
    # startup, so no part of the request ever reaches a file path.
    _svgs = {f.name: f for f in web.glob("*.svg")}

    @app.get("/{name}.svg", include_in_schema=False)
    def root_svg(name: str):
        f = _svgs.get(f"{name}.svg")
        if f is None:
            raise HTTPException(404)
        return FileResponse(f, media_type="image/svg+xml")

    @app.get("/", include_in_schema=False)
    def panel():
        return FileResponse(web / "index.html")
