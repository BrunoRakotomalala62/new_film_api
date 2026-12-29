"""Route de lecture : GET /api/watch/{id}.

Renvoie les versions MP4 (360p, 720p, 1080p...) disponibles pour un film du
catalogue libre. Comme pour le téléchargement, les URL sont construites côté
serveur à partir des métadonnées Internet Archive, jamais fournies par le client.
Seuls les éléments dont les droits sont vérifiés sont concernés.
"""

from __future__ import annotations

from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Request

from ..providers import archive
from .download import parse_film_id

router = APIRouter(prefix="/api", tags=["lecture"])


@router.get(
    "/watch/{film_id}",
    summary="Versions de lecture d'un film (360p, 720p, 1080p...)",
)
async def watch_film(request: Request, film_id: str) -> dict:
    source, identifier = parse_film_id(film_id)
    if source != "archive":
        raise HTTPException(status_code=400, detail="Lecture disponible seulement pour archive:<identifiant>.")

    client: httpx.AsyncClient = request.app.state.http
    try:
        payload = await archive._fetch_licensed_metadata(client, identifier)
    except archive.ArchiveNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except archive.ArchiveNotAllowed as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except httpx.HTTPError:
        raise HTTPException(status_code=502, detail="Internet Archive est injoignable pour le moment.") from None

    versions = archive.watch_versions(payload.get("files") or [])
    if not versions:
        raise HTTPException(status_code=404, detail="Aucune version MP4 lisible pour cet élément.")

    base = f"{archive.ARCHIVE_BASE}/download/{quote(identifier)}/"
    return {
        "id": f"archive:{identifier}",
        "title": str((payload.get("metadata") or {}).get("title") or identifier),
        "versions": [
            {"label": v["label"], "height": v["height"], "url": base + quote(v["file"])}
            for v in versions
        ],
    }
