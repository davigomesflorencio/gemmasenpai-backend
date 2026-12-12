import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app import anime_service
from app.main import app

JIKAN_ITEM = {"mal_id": 1, "title": "Cowboy Bebop", "score": 8.7, "images": {"jpg": {"large_image_url": "u"}}}


@pytest.fixture(autouse=True)
def fast():
    anime_service._cache.clear()
    anime_service._MIN_INTERVAL = 0


@respx.mock
def test_chat_streams_sse():
    respx.get("https://api.jikan.moe/v4/anime").mock(return_value=httpx.Response(200, json={"data": [JIKAN_ITEM]}))
    with TestClient(app) as c:
        body = c.get("/chat", params={"prompt": "bebop"}).text
    assert body.count("data: ") == 2 and "createSurface" in body and "updateComponents" in body and "v0.9" in body and "Cowboy Bebop" in body


@respx.mock
def test_streaming_br(monkeypatch):
    monkeypatch.setenv("TMDB_API_KEY", "t")
    respx.get("https://api.jikan.moe/v4/anime/1/full").mock(return_value=httpx.Response(200, json={"data": JIKAN_ITEM}))
    respx.get("https://api.themoviedb.org/3/search/tv").mock(return_value=httpx.Response(200, json={"results": [{"id": 9}]}))
    respx.get("https://api.themoviedb.org/3/tv/9/watch/providers").mock(return_value=httpx.Response(
        200, json={"results": {"BR": {"flatrate": [{"provider_name": "Crunchyroll"}]}, "US": {}}}))
    with TestClient(app) as c:
        assert c.get("/animes/1/streaming").json()["streaming"] == ["Crunchyroll"]


def test_llm_tool_call_drives_search(monkeypatch):
    from types import SimpleNamespace as NS
    from app import llm

    class Conv:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def send_message(self, p):
            return NS(tool_calls=[NS(name="buscar_animes", arguments={"q": "cyberpunk", "limit": 3})])

    monkeypatch.setattr(llm, "_load", lambda: NS(create_conversation=lambda **k: Conv()))
    with respx.mock:
        route = respx.get("https://api.jikan.moe/v4/anime").mock(return_value=httpx.Response(200, json={"data": [JIKAN_ITEM]}))
        with TestClient(app) as c:
            c.get("/chat", params={"prompt": "animes cyberpunk curtos"})
    assert route.calls[0].request.url.params["q"] == "cyberpunk"
