"""Source de données optionnelle : TMDB (métadonnées et affiches de tous les films).

Nécessite une clé API TMDB (variable d'environnement ``TMDB_API_KEY``).
TMDB ne fournit que des métadonnées : les films TMDB ne sont pas téléchargeables.
"""

from __future__ import annotations

from typing import Any

import httpx

from ..config import settings
from ..schemas import FilmResult

TMDB_BASE = "https://api.themoviedb.org/3"
IMAGE_BASE = "https://image.tmdb.org/t/p/w780"


class TmdbNotConfigured(Exception):
    """Aucune clé TMDB n'est configurée."""


def is_configured() -> bool:
    return bool(settings.tmdb_api_key)


def _auth() -> dict[str, Any]:
    """Supporte la clé v3 (paramètre api_key) et le jeton de lecture v4 (Bearer)."""
    key = settings.tmdb_api_key
    if key.startswith("eyJ"):
        return {"headers": {"Authorization": f"Bearer {key}"}}
    return {"params": {"api_key": key}}


def _to_result(movie: dict[str, Any]) -> FilmResult:
    poster_path = movie.get("poster_path")
    release_date = str(movie.get("release_date") or "")
    year = int(release_date[:4]) if release_date[:4].isdigit() else None
    tmdb_id = movie.get("id")
    return FilmResult(
        id=f"tmdb:{tmdb_id}",
        source="tmdb",
        title=str(movie.get("title") or movie.get("original_title") or f"tmdb:{tmdb_id}"),
        year=year,
        poster=f"{IMAGE_BASE}{poster_path}" if poster_path else None,
        page_url=f"https://www.themoviedb.org/movie/{tmdb_id}",
        downloadable=False,
    )


async def search(
    client: httpx.AsyncClient, query: str, page: int, limit: int
) -> tuple[list[FilmResult], int]:
    """Recherche des films sur TMDB. Nécessite TMDB_API_KEY."""
    if not is_configured():
        raise TmdbNotConfigured("Clé TMDB absente (TMDB_API_KEY)")

    auth = _auth()
    params = {
        "query": query,
        "language": settings.tmdb_language,
        "page": page,
        "include_adult": "false",
    }
    params.update(auth.get("params", {}))
    response = await client.get(
        f"{TMDB_BASE}/search/movie", params=params, headers=auth.get("headers")
    )
    if response.status_code == 401:
        raise TmdbNotConfigured("Clé TMDB refusée (401)")
    response.raise_for_status()
    payload = response.json()
    movies = payload.get("results", []) or []
    total = int(payload.get("total_results", 0) or 0)
    results = [_to_result(movie) for movie in movies[:limit] if isinstance(movie, dict)]
    return results, total
