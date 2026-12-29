"""Route de téléchargement : GET /api/download/{id}.

Le film est transmis en flux au navigateur du client (téléphone ou PC) avec
l'en-tête ``Content-Disposition: attachment`` : le fichier se retrouve dans le
dossier de téléchargement de l'appareil, rien n'est écrit sur la machine qui
héberge l'API.

Le client ne transmet qu'un identifiant du catalogue (``archive:<identifiant>``) :
l'URL du fichier est résolue côté serveur à partir des métadonnées Internet
Archive, jamais fournie par le client.
"""

from __future__ import annotations

from urllib.parse import quote

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from ..providers import archive

router = APIRouter(prefix="/api", tags=["téléchargement"])

_CHUNK_SIZE = 256 * 1024


def parse_film_id(film_id: str) -> tuple[str, str]:
    """Sépare ``source:identifiant``. Sans préfixe, la source est ``archive``."""
    if ":" in film_id:
        source, identifier = film_id.split(":", 1)
        return source.lower(), identifier
    return "archive", film_id


def content_disposition(filename: str) -> str:
    """En-tête Content-Disposition : nom ASCII simple + nom UTF-8 complet."""
    ascii_name = filename.encode("ascii", "replace").decode("ascii").replace('"', "_")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


@router.get(
    "/download/{film_id}",
    summary="Télécharger un film (flux vers le navigateur)",
    description=(
        "Renvoie le film en flux avec Content-Disposition: attachment. Le navigateur "
        "l'enregistre dans le dossier de téléchargement de l'appareil (téléphone ou PC) ; "
        "aucun fichier n'est écrit sur le serveur qui héberge l'API."
    ),
    response_class=StreamingResponse,
)
async def download_film(request: Request, film_id: str) -> StreamingResponse:
    source, identifier = parse_film_id(film_id)

    if source != "archive":
        raise HTTPException(
            status_code=400,
            detail=(
                "Cette source ne fournit pas de fichier téléchargeable "
                "(TMDB = métadonnées seulement). Utilisez un id archive:<identifiant>."
            ),
        )

    if not archive.IDENTIFIER_RE.match(identifier) or ".." in identifier:
        raise HTTPException(status_code=422, detail="Identifiant de film invalide.")

    client: httpx.AsyncClient = request.app.state.http
    try:
        target = await archive.resolve_download(client, identifier)
    except archive.ArchiveNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except archive.ArchiveNotAllowed as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except archive.ArchiveNoFile as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except httpx.HTTPError:
        raise HTTPException(
            status_code=502, detail="Internet Archive est injoignable pour le moment."
        ) from None

    upstream_request = client.build_request("GET", target.url)
    try:
        upstream = await client.send(upstream_request, stream=True)
    except httpx.HTTPError:
        raise HTTPException(
            status_code=502, detail="Téléchargement impossible : Internet Archive ne répond pas."
        ) from None

    if upstream.status_code != 200:
        status_code = upstream.status_code
        await upstream.aclose()
        raise HTTPException(
            status_code=502, detail=f"Téléchargement impossible (HTTP {status_code})."
        )

    headers = {
        "Content-Disposition": content_disposition(target.filename),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    }
    content_length = upstream.headers.get("content-length") or (
        str(target.size) if target.size else None
    )
    if content_length:
        headers["Content-Length"] = content_length

    async def stream_body():
        try:
            async for chunk in upstream.aiter_bytes(_CHUNK_SIZE):
                if chunk:
                    yield chunk
        finally:
            await upstream.aclose()

    return StreamingResponse(stream_body(), media_type="video/mp4", headers=headers)
