import httpx
import respx
from fastapi.testclient import TestClient

from app import anime_service
from app.main import app
from tests.data import ITEM, media, page

ANILIST = anime_service.ANILIST


def setup_function():
    anime_service._cache.clear()
    anime_service._MIN_INTERVAL = 0


@respx.mock
def test_chat_streams_sse():
    respx.post(ANILIST).mock(return_value=httpx.Response(200, json=page(ITEM)))
    with TestClient(app) as c:
        body = c.get("/chat", params={"prompt": "bebop"}).text
    assert body.startswith(": conectado")
    assert body.count("data: ") == 2 and "createSurface" in body and "updateComponents" in body
    assert "v0.9" in body and "Cowboy Bebop" in body


@respx.mock
def test_streaming_br(monkeypatch):
    monkeypatch.setenv("TMDB_API_KEY", "t")
    respx.post(ANILIST).mock(return_value=httpx.Response(200, json=media(ITEM)))
    respx.get("https://api.themoviedb.org/3/search/tv").mock(return_value=httpx.Response(200, json={"results": [{"id": 9}]}))
    respx.get("https://api.themoviedb.org/3/tv/9/watch/providers").mock(return_value=httpx.Response(
        200, json={"results": {"BR": {"flatrate": [{"provider_name": "Crunchyroll"}]}, "US": {}}}))
    with TestClient(app) as c:
        assert c.get("/animes/1/streaming").json()["streaming"] == ["Crunchyroll"]
