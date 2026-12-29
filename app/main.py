"""Point d'entrée FastAPI : Film API."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from .config import settings
from .routers import download, search, watch

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    timeout = httpx.Timeout(
        connect=settings.connect_timeout, read=settings.read_timeout, write=30.0, pool=15.0
    )
    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=True,
        headers={"User-Agent": settings.user_agent},
    ) as client:
        app.state.http = client
        yield


app = FastAPI(
    title="Film API",
    version="1.0.0",
    description=(
        "API REST de recherche de films (titre, année, affiche) et de téléchargement "
        "en flux direct vers le navigateur du client (téléphone ou PC). Sources : "
        "Internet Archive (licence vérifiée) et TMDB en option."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)

app.include_router(search.router)
app.include_router(download.router)
app.include_router(watch.router)


@app.get("/api/health", tags=["système"], summary="État du service")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
async def demo_page() -> FileResponse:
    """Petite page de démonstration (recherche + téléchargement)."""
    return FileResponse(STATIC_DIR / "index.html")
