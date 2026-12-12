import asyncio
import os

import httpx
from cachetools import TTLCache

JIKAN = "https://api.jikan.moe/v4"
TMDB = "https://api.themoviedb.org/3"

_cache: TTLCache = TTLCache(maxsize=512, ttl=600)
_lock = asyncio.Lock()
# Jikan allows 3 req/s and 60 req/min: 1 req/s satisfies both.
# shortcut: single-process throttle, swap for Redis if running several workers
_MIN_INTERVAL = 1.0
_last = 0.0


async def _get(client: httpx.AsyncClient, url: str, **kw) -> dict:
    global _last
    key = (url, tuple(sorted(kw.get("params", {}).items())), bool(kw.get("headers")))
    if key in _cache:
        return _cache[key]
    if url.startswith(JIKAN):
        async with _lock:  # serializes Jikan calls so the throttle holds
            wait = _MIN_INTERVAL - (asyncio.get_running_loop().time() - _last)
            if wait > 0:
                await asyncio.sleep(wait)
            r = await client.get(url, **kw)
            _last = asyncio.get_running_loop().time()
    else:
        r = await client.get(url, **kw)
    r.raise_for_status()
    _cache[key] = r.json()
    return _cache[key]


def _slim(a: dict) -> dict:
    return {
        "id": a["mal_id"],
        "title": a.get("title_english") or a["title"],
        "synopsis": a.get("synopsis"),
        "score": a.get("score"),
        "episodes": a.get("episodes"),
        "image": a.get("images", {}).get("jpg", {}).get("large_image_url"),
        "trailer": (a.get("trailer") or {}).get("url"),
    }


async def buscar_animes(client: httpx.AsyncClient, q: str, genres: str = "", limit: int = 10) -> list[dict]:
    params = {"q": q, "limit": limit, "sfw": "true", "order_by": "score", "sort": "desc"}
    if genres:  # comma-separated MAL genre ids
        params["genres"] = genres
    data = await _get(client, f"{JIKAN}/anime", params=params)
    return [_slim(a) for a in data["data"]]


async def animes_similares(client: httpx.AsyncClient, anime_id: int) -> list[dict]:
    data = await _get(client, f"{JIKAN}/anime/{anime_id}/recommendations")
    return [
        {"id": e["entry"]["mal_id"], "title": e["entry"]["title"],
         "image": e["entry"]["images"]["jpg"]["large_image_url"]}
        for e in data["data"][:10]
    ]


async def detalhes_streaming(client: httpx.AsyncClient, anime_id: int, region: str = "BR") -> dict:
    """Jikan details + TMDB watch providers for `region` (needs TMDB_API_KEY: v3 key or v4 read token)."""
    anime = _slim((await _get(client, f"{JIKAN}/anime/{anime_id}/full"))["data"])
    token = os.getenv("TMDB_API_KEY")
    providers: list[str] = []
    if token:
        # v4 read token is a JWT (has dots) and goes in a header; v3 key is plain hex and goes in the query
        h = {"Authorization": f"Bearer {token}"} if "." in token else {}
        auth = {} if h else {"api_key": token}
        found = (await _get(client, f"{TMDB}/search/tv", params={"query": anime["title"], **auth}, headers=h))["results"]
        if found:  # shortcut: first title match, can pick the wrong show; refine with year if it bites
            wp = await _get(client, f"{TMDB}/tv/{found[0]['id']}/watch/providers", params=auth, headers=h)
            providers = [p["provider_name"] for p in wp["results"].get(region, {}).get("flatrate", [])]
    return {**anime, "streaming": providers}
