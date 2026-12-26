from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import models  # noqa: F401  (registers tables)
from app.core.config import settings
from app.core.db import init_db
from app.routers.api import health
from app.routers.web import auth, pages

BASE_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not settings.debug and settings.secret_key == "change-me":
        raise RuntimeError("Set a strong SECRET_KEY in .env before running with DEBUG=false")
    init_db()
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)

app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
app.include_router(health.router, prefix="/api/v1")
app.include_router(auth.router)
app.include_router(pages.router)


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    """Served from the site root so the service worker can control every page."""
    return FileResponse(
        BASE_DIR / "static" / "js" / "sw.js",
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/"},
    )
