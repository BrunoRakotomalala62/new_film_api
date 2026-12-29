"""Recherche et résolution de fichiers sur Internet Archive.

On interroge uniquement la collection ``moviesandfilms`` via l'API publique de
recherche ``advancedsearch.php``. Les affiches sont servies par
``https://archive.org/services/img/<identifiant>``.

Un film n'est marqué ``downloadable`` que si l'élément porte une licence
vérifiée — un acte Creative Commons dans le champ ``licenseurl`` (domaine
public ou licence CC) — en plus d'appartenir à la collection. Les autres
restent consultables mais ne sont pas téléchargeables.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlparse

import httpx

from ..schemas import FilmResult

ARCHIVE_BASE = "https://archive.org"
# Collection d'Internet Archive qui regroupe les films du domaine public / libres.
CATALOG_COLLECTION = "moviesandfilms"

# Un identifiant Archive est un slug : lettres, chiffres, . _ -
IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")

_VIDEO_EXTENSIONS = {"mp4", "mkv", "webm", "ogv", "mpg", "mpeg", "avi", "mov"}
_H264_FORMATS = {"h.264", "mpeg4", "h.264 ia", "mp4"}

_LUCENE_SPECIAL = re.compile(r'([+\-!(){}\[\]^"~*?:\\/&|])')
# Caractères interdits dans un nom de fichier (Linux, macOS, Windows).
_UNSAFE_FILENAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


class ArchiveError(Exception):
    """Erreur métier côté Internet Archive."""


class ArchiveNotFound(ArchiveError):
    """L'identifiant demandé n'existe pas."""


class ArchiveNotAllowed(ArchiveError):
    """L'élément est hors catalogue ou ses droits ne sont pas vérifiés (pas de téléchargement)."""


class ArchiveNoFile(ArchiveError):
    """Aucun fichier vidéo exploitable dans l'élément."""


@dataclass(frozen=True)
class DownloadTarget:
    identifier: str
    title: str
    filename: str
    url: str
    size: int | None


def escape_lucene(query: str) -> str:
    """Neutralise la syntaxe Lucene dans la requête de l'utilisateur."""
    return _LUCENE_SPECIAL.sub(r"\\\1", query.strip())


def build_search_query(query: str) -> str:
    escaped = escape_lucene(query)
    return (
        f"mediatype:movies AND collection:{CATALOG_COLLECTION} "
        f"AND (title:({escaped}) OR description:({escaped}))"
    )


def _year_or_none(value: Any) -> int | None:
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value[:4].isdigit():
        return int(value[:4])
    return None


def verified_license(raw: Any) -> str | None:
    """Renvoie l'URL si l'élément porte un acte Creative Commons (domaine public ou licence CC).

    Internet Archive range cette URL dans le champ ``licenseurl``. On n'accepte
    que les actes servis par creativecommons.org (``/publicdomain/...`` ou
    ``/licenses/...``) : ce sont les seuls droits qu'on peut vérifier
    automatiquement avant de proposer le téléchargement.
    """
    if isinstance(raw, (list, tuple)):
        for item in raw:
            found = verified_license(item)
            if found:
                return found
        return None
    if not isinstance(raw, str):
        return None
    value = raw.strip()
    if not value.startswith(("http://", "https://")):
        return None
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    if host != "creativecommons.org" and not host.endswith(".creativecommons.org"):
        return None
    if not (
        parsed.path.startswith("/licenses/") or parsed.path.startswith("/publicdomain/")
    ):
        return None
    return value


def _to_result(doc: dict[str, Any]) -> FilmResult:
    identifier = str(doc["identifier"])
    license_url = verified_license(doc.get("licenseurl"))
    return FilmResult(
        id=f"archive:{identifier}",
        source="archive",
        title=str(doc.get("title") or identifier),
        year=_year_or_none(doc.get("year")),
        poster=f"{ARCHIVE_BASE}/services/img/{quote(identifier)}",
        page_url=f"{ARCHIVE_BASE}/details/{quote(identifier)}",
        downloadable=license_url is not None,
        license=license_url,
    )


async def search(
    client: httpx.AsyncClient, query: str, page: int, limit: int
) -> tuple[list[FilmResult], int]:
    """Cherche des films sur Internet Archive.

    Retourne (résultats de la page, nombre total annoncé).
    """
    params: list[tuple[str, str]] = [
        ("q", build_search_query(query)),
        ("fl[]", "identifier"),
        ("fl[]", "title"),
        ("fl[]", "year"),
        ("fl[]", "licenseurl"),
        ("sort[]", "downloads desc"),
        ("rows", str(limit)),
        ("page", str(page)),
        ("output", "json"),
    ]
    response = await client.get(f"{ARCHIVE_BASE}/advancedsearch.php", params=params)
    response.raise_for_status()
    payload = response.json()
    body = payload.get("response", {})
    docs = body.get("docs", []) or []
    total = int(body.get("numFound", 0) or 0)
    results: list[FilmResult] = []
    for doc in docs:
        if isinstance(doc, dict) and doc.get("identifier"):
            results.append(_to_result(doc))
    return results, total


def sanitize_filename(stem: str, extension: str) -> str:
    """Construit un nom de fichier sûr (sans chemin, ni caractère interdit)."""
    cleaned = _UNSAFE_FILENAME.sub("-", stem)
    cleaned = re.sub(r"\s+", " ", cleaned)
    while ".." in cleaned:
        cleaned = cleaned.replace("..", ".")
    cleaned = cleaned.strip(" .-")
    cleaned = cleaned[:120].rstrip(" .-")
    if not cleaned:
        cleaned = "film"
    ext = extension.lower().lstrip(".")
    if ext not in _VIDEO_EXTENSIONS:
        ext = "mp4"
    return f"{cleaned}.{ext}"


def pick_video_file(files: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Choisit le meilleur fichier vidéo (préférence mp4/h.264, puis le plus lourd)."""
    candidates: list[tuple[int, int, dict[str, Any]]] = []
    for entry in files:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "")
        if "." not in name:
            continue
        ext = name.rsplit(".", 1)[-1].lower()
        if ext not in _VIDEO_EXTENSIONS:
            continue
        fmt = str(entry.get("format") or "").lower()
        if ext == "mp4" and fmt in _H264_FORMATS:
            tier = 3
        elif ext == "mp4":
            tier = 2
        elif ext in {"mkv", "webm"}:
            tier = 1
        else:
            tier = 0
        try:
            size = int(entry.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        candidates.append((tier, size, entry))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return candidates[0][2]


def _collections_of(metadata: dict[str, Any]) -> list[str]:
    raw = metadata.get("collection")
    if isinstance(raw, str):
        return [raw]
    if isinstance(raw, list):
        return [str(item) for item in raw]
    return []


async def _fetch_licensed_metadata(
    client: httpx.AsyncClient, identifier: str
) -> dict[str, Any]:
    """Métadonnées d'un élément du catalogue libre, uniquement si les droits sont vérifiés."""
    if not IDENTIFIER_RE.match(identifier) or ".." in identifier:
        raise ArchiveNotFound("Identifiant invalide")
    response = await client.get(f"{ARCHIVE_BASE}/metadata/{identifier}")
    if response.status_code == 404:
        raise ArchiveNotFound("Film introuvable dans le catalogue")
    response.raise_for_status()
    payload = response.json()
    metadata = payload.get("metadata") or {}
    if not metadata:
        raise ArchiveNotFound("Film introuvable dans le catalogue")
    if CATALOG_COLLECTION not in _collections_of(metadata):
        raise ArchiveNotAllowed("Cet élément n'appartient pas au catalogue libre")
    if verified_license(metadata.get("licenseurl")) is None:
        raise ArchiveNotAllowed(
            "Droits non vérifiés pour ce film (ni domaine public ni licence déclarée) : "
            "lecture refusée"
        )
    return payload


def _size_of(entry: dict[str, Any]) -> int:
    try:
        return int(entry.get("size") or 0)
    except (TypeError, ValueError):
        return 0


def watch_versions(files: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Liste les versions MP4 lisibles dans le navigateur, une par hauteur, de la plus haute à la plus basse."""
    by_height: dict[int, dict[str, Any]] = {}
    for entry in files:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "")
        if not name.lower().endswith(".mp4"):
            continue
        try:
            height = int(str(entry.get("height") or "0"))
        except ValueError:
            continue
        if height < 144 or height > 2160:
            continue
        current = by_height.get(height)
        if current is None or _size_of(entry) > _size_of(current):
            by_height[height] = entry
    return [
        {"height": h, "label": f"{h}p", "file": by_height[h]["name"]}
        for h in sorted(by_height, reverse=True)
    ]


async def resolve_download(client: httpx.AsyncClient, identifier: str) -> DownloadTarget:
    """Résout l'identifiant catalogue en fichier téléchargeable (URL construite côté serveur)."""
    if not IDENTIFIER_RE.match(identifier) or ".." in identifier:
        raise ArchiveNotFound("Identifiant invalide")

    response = await client.get(f"{ARCHIVE_BASE}/metadata/{identifier}")
    if response.status_code == 404:
        raise ArchiveNotFound("Film introuvable dans le catalogue")
    response.raise_for_status()
    payload = response.json()
    metadata = payload.get("metadata") or {}
    if not metadata:
        raise ArchiveNotFound("Film introuvable dans le catalogue")

    if CATALOG_COLLECTION not in _collections_of(metadata):
        raise ArchiveNotAllowed("Cet élément n'appartient pas au catalogue libre")

    if verified_license(metadata.get("licenseurl")) is None:
        raise ArchiveNotAllowed(
            "Droits non vérifiés pour ce film (ni domaine public ni licence déclarée) : "
            "téléchargement refusé"
        )

    files = payload.get("files") or []
    best = pick_video_file(files)
    if best is None:
        raise ArchiveNoFile("Aucun fichier vidéo disponible pour cet élément")

    name = str(best["name"])
    extension = name.rsplit(".", 1)[-1]
    title = str(metadata.get("title") or identifier)
    year = _year_or_none(metadata.get("year"))
    stem = f"{title} ({year})" if year and f"({year})" not in title else title
    filename = sanitize_filename(stem, extension)
    url = f"{ARCHIVE_BASE}/download/{quote(identifier)}/{quote(name)}"
    try:
        size: int | None = int(best.get("size") or 0) or None
    except (TypeError, ValueError):
        size = None
    return DownloadTarget(
        identifier=identifier, title=title, filename=filename, url=url, size=size
    )
