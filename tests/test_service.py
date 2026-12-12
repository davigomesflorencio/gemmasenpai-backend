import time

import httpx
import pytest
import pytest_asyncio
import respx

from app import anime_service as svc

ITEM = {"mal_id": 1, "title": "Cowboy Bebop", "title_english": None, "score": 8.7,
        "images": {"jpg": {"large_image_url": "u"}}}
TMDB_BR = {"results": {"BR": {"flatrate": [{"provider_name": "Netflix"}]}}}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    svc._cache.clear()
    monkeypatch.setattr(svc, "_MIN_INTERVAL", 0)
    monkeypatch.delenv("TMDB_API_KEY", raising=False)


@pytest_asyncio.fixture
async def client():
    async with httpx.AsyncClient() as c:
        yield c


@pytest.mark.asyncio
@respx.mock
async def test_cache_avoids_second_request(client):
    route = respx.get(f"{svc.JIKAN}/anime").mock(return_value=httpx.Response(200, json={"data": [ITEM]}))
    await svc.buscar_animes(client, "bebop")
    await svc.buscar_animes(client, "bebop")
    assert route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_throttle_spaces_jikan_calls(client, monkeypatch):
    monkeypatch.setattr(svc, "_MIN_INTERVAL", 0.2)
    respx.get(f"{svc.JIKAN}/anime").mock(return_value=httpx.Response(200, json={"data": []}))
    await svc.buscar_animes(client, "a")
    t = time.monotonic()
    await svc.buscar_animes(client, "b")
    assert time.monotonic() - t >= 0.15


@pytest.mark.asyncio
@respx.mock
async def test_buscar_sends_genres_and_slims_result(client):
    route = respx.get(f"{svc.JIKAN}/anime").mock(return_value=httpx.Response(200, json={"data": [ITEM]}))
    out = await svc.buscar_animes(client, "x", genres="1,2", limit=3)
    p = route.calls[0].request.url.params
    assert p["genres"] == "1,2" and p["limit"] == "3" and p["sfw"] == "true"
    assert out[0]["title"] == "Cowboy Bebop" and out[0]["image"] == "u" and out[0]["trailer"] is None


@pytest.mark.asyncio
@respx.mock
async def test_buscar_without_genres_omits_param(client):
    route = respx.get(f"{svc.JIKAN}/anime").mock(return_value=httpx.Response(200, json={"data": []}))
    await svc.buscar_animes(client, "x")
    assert "genres" not in route.calls[0].request.url.params


@pytest.mark.asyncio
@respx.mock
async def test_similares_maps_entries(client):
    entry = {"entry": {"mal_id": 5, "title": "Trigun", "images": {"jpg": {"large_image_url": "t"}}}}
    respx.get(f"{svc.JIKAN}/anime/1/recommendations").mock(return_value=httpx.Response(200, json={"data": [entry] * 12}))
    out = await svc.animes_similares(client, 1)
    assert len(out) == 10 and out[0] == {"id": 5, "title": "Trigun", "image": "t"}


@pytest.mark.asyncio
@respx.mock
async def test_rate_limit_raises(client):
    respx.get(f"{svc.JIKAN}/anime").mock(return_value=httpx.Response(429, json={"status": 429}))
    with pytest.raises(httpx.HTTPStatusError):
        await svc.buscar_animes(client, "x")


@pytest.mark.asyncio
@respx.mock
async def test_streaming_without_tmdb_key_skips_tmdb(client):
    respx.get(f"{svc.JIKAN}/anime/1/full").mock(return_value=httpx.Response(200, json={"data": ITEM}))
    tmdb = respx.get(url__startswith=svc.TMDB).mock(return_value=httpx.Response(500))
    out = await svc.detalhes_streaming(client, 1)
    assert out["streaming"] == [] and not tmdb.called


@pytest.mark.asyncio
@respx.mock
async def test_v3_key_goes_in_query(client, monkeypatch):
    monkeypatch.setenv("TMDB_API_KEY", "abc123")
    respx.get(f"{svc.JIKAN}/anime/1/full").mock(return_value=httpx.Response(200, json={"data": ITEM}))
    s = respx.get(f"{svc.TMDB}/search/tv").mock(return_value=httpx.Response(200, json={"results": [{"id": 9}]}))
    respx.get(f"{svc.TMDB}/tv/9/watch/providers").mock(return_value=httpx.Response(200, json=TMDB_BR))
    out = await svc.detalhes_streaming(client, 1)
    req = s.calls[0].request
    assert req.url.params["api_key"] == "abc123" and "authorization" not in req.headers
    assert out["streaming"] == ["Netflix"]


@pytest.mark.asyncio
@respx.mock
async def test_v4_jwt_goes_in_header(client, monkeypatch):
    monkeypatch.setenv("TMDB_API_KEY", "aaa.bbb.ccc")
    respx.get(f"{svc.JIKAN}/anime/1/full").mock(return_value=httpx.Response(200, json={"data": ITEM}))
    s = respx.get(f"{svc.TMDB}/search/tv").mock(return_value=httpx.Response(200, json={"results": [{"id": 9}]}))
    respx.get(f"{svc.TMDB}/tv/9/watch/providers").mock(return_value=httpx.Response(200, json=TMDB_BR))
    await svc.detalhes_streaming(client, 1)
    req = s.calls[0].request
    assert req.headers["authorization"] == "Bearer aaa.bbb.ccc" and "api_key" not in req.url.params


@pytest.mark.asyncio
@respx.mock
async def test_tmdb_no_match_or_no_region_gives_empty_list(client, monkeypatch):
    monkeypatch.setenv("TMDB_API_KEY", "abc123")
    respx.get(f"{svc.JIKAN}/anime/1/full").mock(return_value=httpx.Response(200, json={"data": ITEM}))
    respx.get(f"{svc.TMDB}/search/tv").mock(return_value=httpx.Response(200, json={"results": []}))
    assert (await svc.detalhes_streaming(client, 1))["streaming"] == []
    svc._cache.clear()
    respx.get(f"{svc.TMDB}/search/tv").mock(return_value=httpx.Response(200, json={"results": [{"id": 9}]}))
    respx.get(f"{svc.TMDB}/tv/9/watch/providers").mock(return_value=httpx.Response(200, json={"results": {"US": {}}}))
    assert (await svc.detalhes_streaming(client, 1))["streaming"] == []
