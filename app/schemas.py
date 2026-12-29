"""Schémas de réponse de l'API (Pydantic)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SourceName = Literal["archive", "tmdb"]


class FilmResult(BaseModel):
    """Un film renvoyé par la recherche."""

    id: str = Field(description="Identifiant catalogue, à passer à /api/download/{id}")
    source: SourceName
    title: str
    year: int | None = None
    poster: str | None = Field(default=None, description="URL de l'affiche (thumbnail)")
    page_url: str | None = None
    downloadable: bool = Field(
        default=False,
        description="true seulement si une licence ou un domaine public vérifié autorise le téléchargement",
    )
    license: str | None = Field(
        default=None, description="URL de la licence vérifiée (Creative Commons / domaine public)"
    )


class SearchResponse(BaseModel):
    query: str
    page: int
    limit: int
    count: int = Field(description="Nombre de résultats dans cette page")
    total: int = Field(description="Nombre total de résultats annoncé par la source")
    results: list[FilmResult]
