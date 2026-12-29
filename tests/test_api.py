"""Tests rapides de l'API (sans réseau : les appels distants sont simulés)."""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.providers import archive, tmdb
from app.schemas import FilmResult


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload
        self.status_code = 200

    def json(self):
        return self._payload

    def raise_for_status(self):
        return None


class FakeHttpClient:
    def __init__(self, payload):
        self.payload = payload

    async def get(self, url, **kwargs):
        return FakeResponse(self.payload)


def test_resolve_download_builds_safe_target():
    payload = {
        "metadata": {
            "title": "Mon film",
            "year": "1950",
            "collection": ["moviesandfilms"],
            "licenseurl": "https://creativecommons.org/publicdomain/mark/1.0/",
        },
        "files": [
            {"name": "film.mpg", "format": "MPEG2", "size": "999999999"},
            {"name": "film.mp4", "format": "h.264", "size": "1000"},
        ],
    }
    target = asyncio.run(archive.resolve_download(FakeHttpClient(payload), "mon-film"))
    assert target.filename == "Mon film (1950).mp4"
    assert target.url == "https://archive.org/download/mon-film/film.mp4"


def test_resolve_download_unknown_item():
    with pytest.raises(archive.ArchiveNotFound):
        asyncio.run(archive.resolve_download(FakeHttpClient({}), "inconnu"))


def test_resolve_download_outside_catalogue():
    payload = {
        "metadata": {"title": "X", "collection": ["opensource_movies"]},
        "files": [{"name": "x.mp4", "format": "h.264", "size": "1000"}],
    }
    with pytest.raises(archive.ArchiveNotAllowed):
        asyncio.run(archive.resolve_download(FakeHttpClient(payload), "x"))


def test_resolve_download_refuses_unverified_rights():
    payload = {
        "metadata": {"title": "X", "collection": ["moviesandfilms"]},
        "files": [{"name": "x.mp4", "format": "h.264", "size": "1000"}],
    }
    with pytest.raises(archive.ArchiveNotAllowed):
        asyncio.run(archive.resolve_download(FakeHttpClient(payload), "x"))


def test_verified_license():
    ok = archive.verified_license("https://creativecommons.org/publicdomain/mark/1.0/")
    assert ok == "https://creativecommons.org/publicdomain/mark/1.0/"
    assert archive.verified_license("http://creativecommons.org/licenses/by-sa/4.0/")
    assert archive.verified_license("http://creativecommons.org/licenses/publicdomain/")
    assert archive.verified_license(None) is None
    assert archive.verified_license("https://example.com/licence") is None
    assert archive.verified_license("https://creativecommons.org/about/") is None
    assert archive.verified_license(["https://creativecommons.org/publicdomain/zero/1.0/"])


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_demo_page(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Film API" in response.text


def test_search_requires_query(client):
    assert client.get("/api/search").status_code == 422


def test_search_query_is_escaped():
    query = archive.build_search_query("a(b)c")
    assert "a\\(b\\)c" in query
    assert "collection:moviesandfilms" in query


def test_search_response_shape(client, monkeypatch):
    async def fake_search(http_client, query, page, limit):
        return (
            [
                FilmResult(
                    id="archive:demo",
                    source="archive",
                    title="Demo film",
                    year=1950,
                    poster="https://archive.org/services/img/demo",
                    page_url="https://archive.org/details/demo",
                    downloadable=True,
                )
            ],
            1,
        )

    monkeypatch.setattr(archive, "search", fake_search)
    monkeypatch.setattr(tmdb, "is_configured", lambda: False)

    response = client.get("/api/search", params={"q": "demo", "limit": 5})
    assert response.status_code == 200
    body = response.json()
    assert body["query"] == "demo"
    assert body["count"] == 1
    assert body["results"][0]["id"] == "archive:demo"
    assert body["results"][0]["poster"].startswith("https://")


def test_search_tmdb_without_key(client, monkeypatch):
    monkeypatch.setattr(tmdb, "is_configured", lambda: False)
    response = client.get("/api/search", params={"q": "demo", "source": "tmdb"})
    assert response.status_code == 503


def test_sanitize_filename():
    assert archive.sanitize_filename("Monstres / gentils", "mp4") == "Monstres - gentils.mp4"


def test_sanitize_filename_blocks_traversal():
    name = archive.sanitize_filename("../../etc/passwd", "mp4")
    assert "/" not in name and ".." not in name
    assert archive.sanitize_filename("..", "mp4") == "film.mp4"


def test_pick_video_prefers_h264_mp4():
    files = [
        {"name": "film.mpg", "format": "MPEG2", "size": "9999999999"},
        {"name": "film.mp4", "format": "h.264", "size": "1000"},
        {"name": "film.ogv", "format": "Ogg Video", "size": "500"},
    ]
    assert archive.pick_video_file(files)["name"] == "film.mp4"
    assert archive.pick_video_file([{"name": "lisezmoi.txt", "format": "Text"}]) is None


def test_download_rejects_tmdb_id(client):
    response = client.get("/api/download/tmdb:550")
    assert response.status_code == 400


def test_download_rejects_bad_identifier(client):
    # un chemin glissé dans l'id est refusé (404 route ou 422 validation)
    assert client.get("/api/download/archive:..%2F..%2Fetc%2Fpasswd").status_code in (404, 422)
    assert client.get("/api/download/archive:..").status_code == 422
    assert client.get("/api/download/archive:has%20space").status_code == 422


def test_download_route_is_get_only(client):
    assert client.post("/api/download/archive:demo").status_code == 405


class FakeUpstream:
    status_code = 200
    headers = {"content-length": "10"}

    async def aiter_bytes(self, size):
        yield b"hello"
        yield b"world"

    async def aclose(self):
        return None


class FakeStreamClient:
    def __init__(self):
        self.request = None

    def build_request(self, method, url):
        self.request = (method, url)
        return {"method": method, "url": url}

    async def send(self, request, stream=False):
        return FakeUpstream()


def test_download_streams_to_client(client, monkeypatch):
    async def fake_resolve(http_client, identifier):
        return archive.DownloadTarget(
            identifier=identifier,
            title="Demo",
            filename="Demo (1950).mp4",
            url="https://archive.org/download/demo/demo.mp4",
            size=10,
        )

    monkeypatch.setattr(archive, "resolve_download", fake_resolve)
    fake_client = FakeStreamClient()
    monkeypatch.setattr(client.app.state, "http", fake_client, raising=False)

    response = client.get("/api/download/archive:demo")
    assert response.status_code == 200
    assert response.content == b"helloworld"
    assert response.headers["content-type"].startswith("video/mp4")
    assert "attachment" in response.headers["content-disposition"]
    assert "Demo (1950).mp4" in response.headers["content-disposition"]
    assert response.headers["content-length"] == "10"
    assert fake_client.request[1] == "https://archive.org/download/demo/demo.mp4"


def test_content_disposition_handles_unicode():
    from app.routers.download import content_disposition

    header = content_disposition('Été 2024 "test".mp4')
    assert header.startswith("attachment;")
    assert "filename*=UTF-8''" in header
    assert "%C3%89" in header


def test_watch_versions_one_per_height_sorted():
    files = [
        {"name": "a.mp4", "height": "360", "size": "100"},
        {"name": "a_hd.mp4", "height": "720", "size": "900"},
        {"name": "b.mp4", "height": "720", "size": "50"},
        {"name": "c.ogv", "height": "360", "size": "1"},
        {"name": "d.mp4", "height": "", "size": "1"},
        {"name": "e.mp4", "height": "1080", "size": "x"},
    ]
    versions = archive.watch_versions(files)
    assert [v["label"] for v in versions] == ["1080p", "720p", "360p"]
    assert versions[1]["file"] == "a_hd.mp4"
