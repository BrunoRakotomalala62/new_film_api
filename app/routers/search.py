"""Route de recherche : GET /api/search."""

from __future__ import annotations

from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Query, Request

from ..providers import archive, tmdb
from ..schemas import FilmResult, SearchResponse

router = APIRouter(prefix="/api", tags=["films"])


@router.get(
    "/search",
    response_model=SearchResponse,
    summary="Rechercher des films (titre, année, affiche)",
)
async def search_films(
    request: Request,
    q: str = Query(..., min_length=1, max_length=120, description="Titre ou mot-clé"),
    page: int = Query(1, ge=1, le=100, description="Numéro de page (commence à 1)"),
    limit: int = Query(20, ge=1, le=50, description="Résultats par source et par page"),
    source: Literal["auto", "archive", "tmdb"] = Query(
        "auto",
        description="auto = archive (+ TMDB si une clé est configurée)",
    ),
) -> SearchResponse:
    query = " ".join(q.split())
    if not query:
        raise HTTPException(status_code=422, detail="La recherche est vide.")

    client: httpx.AsyncClient = request.app.state.http

    if source == "tmdb" and not tmdb.is_configured():
        raise HTTPException(
            status_code=503,
            detail="TMDB n'est pas configuré : renseignez TMDB_API_KEY dans le fichier .env.",
        )

    results: list[FilmResult] = []
    total = 0
    failures: list[str] = []

    # 1) Internet Archive : films du domaine public, téléchargeables tout de suite.
    if source in ("auto", "archive"):
        try:
            archive_results, archive_total = await archive.search(client, query, page, limit)
            results.extend(archive_results)
            total += archive_total
        except httpx.HTTPError:
            failures.append("Internet Archive")
            if source == "archive":
                raise HTTPException(
                    status_code=502,
                    detail="Internet Archive est injoignable pour le moment.",
                ) from None

    # 2) TMDB (optionnel) : métadonnées et affiches de tous les films.
    if source in ("auto", "tmdb") and tmdb.is_configured():
        try:
            tmdb_results, tmdb_total = await tmdb.search(client, query, page, limit)
            results.extend(tmdb_results)
            total += tmdb_total
        except (httpx.HTTPError, tmdb.TmdbNotConfigured):
            failures.append("TMDB")
            if source == "tmdb":
                raise HTTPException(
                    status_code=502, detail="TMDB est injoignable pour le moment."
                ) from None

    if failures and not results:
        raise HTTPException(
            status_code=502,
            detail="Source indisponible : " + ", ".join(failures),
        )

    return SearchResponse(
        query=query,
        page=page,
        limit=limit,
        count=len(results),
        total=total,
        results=results,
    )
