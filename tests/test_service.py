import json
import time

import httpx
import pytest
import pytest_asyncio
import respx

from app import anime_service as svc
from tests.data import ITEM, media, page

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


def sent(route, i=0):
    return json.loads(route.calls[i].request.content)["variables"]


@pytest.mark.asyncio
@respx.mock
async def test_cache_avoids_second_request(client):
    route = respx.post(svc.ANILIST).mock(return_value=httpx.Response(200, json=page(ITEM)))
    await svc.buscar_animes(client, "bebop")
    await svc.buscar_animes(client, "bebop")
    assert route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_throttle_spaces_anilist_calls(client, monkeypatch):
    monkeypatch.setattr(svc, "_MIN_INTERVAL", 0.2)
    respx.post(svc.ANILIST).mock(return_value=httpx.Response(200, json=page()))
    await svc.buscar_animes(client, "a")
    t = time.monotonic()
    await svc.buscar_animes(client, "b")
    assert time.monotonic() - t >= 0.15


@pytest.mark.asyncio
@respx.mock
async def test_buscar_sends_variables_and_slims_result(client):
    route = respx.post(svc.ANILIST).mock(return_value=httpx.Response(200, json=page(ITEM)))
    out = await svc.buscar_animes(client, "x", limit=3)
    assert sent(route) == {"q": "x", "limit": 3}
    a = out[0]
    assert a["title"] == "Cowboy Bebop" and a["image"] == "u" and a["episodes"] == 26
    assert a["score"] == 8.7 and a["trailer"] == "https://www.youtube.com/watch?v=abc"
    assert "<" not in a["synopsis"] and a["release_date"] == "03/04/1998"


@pytest.mark.asyncio
@respx.mock
async def test_missing_fields_become_none(client):
    bare = {"id": 2, "title": {"romaji": "R", "english": "E"}}
    respx.post(svc.ANILIST).mock(return_value=httpx.Response(200, json=page(bare)))
    a = (await svc.buscar_animes(client, "x"))[0]
    assert a["title"] == "E" and a["score"] is None and a["image"] is None
    assert a["synopsis"] is None and a["trailer"] is None and a["release_date"] is None


@pytest.mark.asyncio
@respx.mock
async def test_non_youtube_trailer_is_dropped(client):
    item = {**ITEM, "trailer": {"id": "z", "site": "dailymotion"}}
    respx.post(svc.ANILIST).mock(return_value=httpx.Response(200, json=page(item)))
    assert (await svc.buscar_animes(client, "x"))[0]["trailer"] is None


@pytest.mark.asyncio
@respx.mock
async def test_similares_maps_and_skips_null_recommendations(client):
    node = {"mediaRecommendation": {"id": 5, "title": {"romaji": "Trigun", "english": None},
                                    "coverImage": {"extraLarge": "t"}}}
    data = {"data": {"Media": {"recommendations": {"nodes": [node, {"mediaRecommendation": None}]}}}}
    respx.post(svc.ANILIST).mock(return_value=httpx.Response(200, json=data))
    assert await svc.animes_similares(client, 1) == [{"id": 5, "title": "Trigun", "image": "t"}]


@pytest.mark.asyncio
@respx.mock
async def test_rate_limit_raises(client):
    respx.post(svc.ANILIST).mock(return_value=httpx.Response(429, json={}))
    with pytest.raises(httpx.HTTPStatusError):
        await svc.buscar_animes(client, "x")


@pytest.mark.asyncio
@respx.mock
async def test_streaming_without_tmdb_key_skips_tmdb(client):
    respx.post(svc.ANILIST).mock(return_value=httpx.Response(200, json=media(ITEM)))
    tmdb = respx.get(url__startswith=svc.TMDB).mock(return_value=httpx.Response(500))
    out = await svc.detalhes_streaming(client, 1)
    assert out["streaming"] == [] and not tmdb.called


def mock_tmdb(search_json, providers_json=None):
    s = respx.get(f"{svc.TMDB}/search/tv").mock(return_value=httpx.Response(200, json=search_json))
    if providers_json is not None:
        respx.get(f"{svc.TMDB}/tv/9/watch/providers").mock(return_value=httpx.Response(200, json=providers_json))
    return s


@pytest.mark.asyncio
@respx.mock
async def test_v3_key_goes_in_query(client, monkeypatch):
    monkeypatch.setenv("TMDB_API_KEY", "abc123")
    respx.post(svc.ANILIST).mock(return_value=httpx.Response(200, json=media(ITEM)))
    s = mock_tmdb({"results": [{"id": 9}]}, TMDB_BR)
    out = await svc.detalhes_streaming(client, 1)
    req = s.calls[0].request
    assert req.url.params["api_key"] == "abc123" and "authorization" not in req.headers
    assert req.url.params["query"] == "Cowboy Bebop" and out["streaming"] == ["Netflix"]


@pytest.mark.asyncio
@respx.mock
async def test_v4_jwt_goes_in_header(client, monkeypatch):
    monkeypatch.setenv("TMDB_API_KEY", "aaa.bbb.ccc")
    respx.post(svc.ANILIST).mock(return_value=httpx.Response(200, json=media(ITEM)))
    s = mock_tmdb({"results": [{"id": 9}]}, TMDB_BR)
    await svc.detalhes_streaming(client, 1)
    req = s.calls[0].request
    assert req.headers["authorization"] == "Bearer aaa.bbb.ccc" and "api_key" not in req.url.params


@pytest.mark.asyncio
@respx.mock
async def test_tmdb_no_match_or_no_region_gives_empty_list(client, monkeypatch):
    monkeypatch.setenv("TMDB_API_KEY", "abc123")
    respx.post(svc.ANILIST).mock(return_value=httpx.Response(200, json=media(ITEM)))
    mock_tmdb({"results": []})
    assert (await svc.detalhes_streaming(client, 1))["streaming"] == []
    svc._cache.clear()
    mock_tmdb({"results": [{"id": 9}]}, {"results": {"US": {}}})
    assert (await svc.detalhes_streaming(client, 1))["streaming"] == []


@pytest.mark.parametrize("d,expected", [
    ({"year": 2026, "month": 1, "day": 9}, "09/01/2026"),
    ({"year": 2026, "month": 10, "day": None}, "10/2026"),
    ({"year": 2026, "month": None, "day": None}, "2026"),
    ({"year": None, "month": None, "day": None}, None),
    (None, None),
])
def test_date_br(d, expected):
    assert svc._date_br(d) == expected
