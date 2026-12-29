"""Configuration lue depuis les variables d'environnement (et le fichier .env)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    """Paramètres de l'application (surchargés par l'environnement)."""

    tmdb_api_key: str = field(default_factory=lambda: os.getenv("TMDB_API_KEY", "").strip())
    tmdb_language: str = field(
        default_factory=lambda: os.getenv("TMDB_LANGUAGE", "fr-FR").strip() or "fr-FR"
    )
    user_agent: str = "FilmAPI/1.0 (demo)"
    connect_timeout: float = 15.0
    read_timeout: float = 60.0


settings = Settings()
