import asyncio
import json
import os
import re

import httpx
from cachetools import TTLCache

ANILIST = "https://graphql.anilist.co"
TMDB = "https://api.themoviedb.org/3"

_cache: TTLCache = TTLCache(maxsize=512, ttl=600)
_lock = asyncio.Lock()
# AniList allows 90 req/min but is often degraded to 30: 1 req / 2s is safe either way.
# shortcut: single-process throttle, swap for Redis if running several workers
_MIN_INTERVAL = 2.0
_last = 0.0

_MEDIA = """id title { romaji english } description(asHtml: false) averageScore episodes startDate { year month day }
  coverImage { extraLarge } trailer { id site }"""
_SEARCH = f"""query ($q: String, $limit: Int) {{
  Page(perPage: $limit) {{ media(search: $q, type: ANIME, isAdult: false) {{ {_MEDIA} }} }} }}"""
_DETAILS = f"query ($id: Int) {{ Media(id: $id, type: ANIME) {{ {_MEDIA} }} }}"
_SIMILAR = """query ($id: Int) { Media(id: $id, type: ANIME) { recommendations(perPage: 10, sort: RATING_DESC) {
  nodes { mediaRecommendation { id title { romaji english } coverImage { extraLarge } } } } } }"""


async def _gql(client: httpx.AsyncClient, query: str, variables: dict) -> dict:
    global _last
    key = (query, json.dumps(variables, sort_keys=True))
    if key in _cache:
        return _cache[key]
    async with _lock:  # serializes AniList calls so the throttle holds
        wait = _MIN_INTERVAL - (asyncio.get_running_loop().time() - _last)
        if wait > 0:
            await asyncio.sleep(wait)
        r = await client.post(ANILIST, json={"query": query, "variables": variables})
        _last = asyncio.get_running_loop().time()
    r.raise_for_status()
    _cache[key] = r.json()["data"]
    return _cache[key]


async def _tmdb(client: httpx.AsyncClient, path: str, auth: tuple[dict, dict], **params) -> dict:
    headers, extra = auth
    key = (path, tuple(sorted({**params, **extra}.items())), bool(headers))
    if key not in _cache:
        r = await client.get(f"{TMDB}{path}", params={**params, **extra}, headers=headers)
        r.raise_for_status()
        _cache[key] = r.json()
    return _cache[key]


def _title(m: dict) -> str:
    return m["title"].get("english") or m["title"]["romaji"]


def _date_br(d: dict | None) -> str | None:
    """AniList start date -> dd/mm/aaaa; partial dates degrade to mm/aaaa or aaaa."""
    d = d or {}
    if not d.get("year"):
        return None
    return "/".join(f"{v:02d}" if i < 2 else str(v) for i, v in enumerate((d.get("day"), d.get("month"), d["year"])) if v)


def _slim(m: dict) -> dict:
    t = m.get("trailer") or {}
    return {
        "id": m["id"],
        "title": _title(m),
        "synopsis": re.sub(r"<[^>]+>", " ", m["description"]).strip() if m.get("description") else None,
        "score": m["averageScore"] / 10 if m.get("averageScore") else None,  # AniList is 0-100
        "episodes": m.get("episodes"),
        "release_date": _date_br(m.get("startDate")),
        "image": (m.get("coverImage") or {}).get("extraLarge"),
        "trailer": f"https://www.youtube.com/watch?v={t['id']}" if t.get("site") == "youtube" else None,
    }


async def buscar_animes(client: httpx.AsyncClient, q: str, limit: int = 10) -> list[dict]:
    data = await _gql(client, _SEARCH, {"q": q, "limit": limit})
    return [_slim(m) for m in data["Page"]["media"]]


async def animes_similares(client: httpx.AsyncClient, anime_id: int) -> list[dict]:
    data = await _gql(client, _SIMILAR, {"id": anime_id})
    return [
        {"id": m["id"], "title": _title(m), "image": m["coverImage"]["extraLarge"]}
        for n in data["Media"]["recommendations"]["nodes"] if (m := n["mediaRecommendation"])
    ]


async def detalhes_streaming(client: httpx.AsyncClient, anime_id: int, region: str = "BR") -> dict:
    """AniList details + TMDB watch providers for `region` (needs TMDB_API_KEY: v3 key or v4 read token)."""
    anime = _slim((await _gql(client, _DETAILS, {"id": anime_id}))["Media"])
    token = os.getenv("TMDB_API_KEY")
    providers: list[str] = []
    if token:
        # v4 read token is a JWT (has dots) and goes in a header; v3 key is plain hex and goes in the query
        auth = ({"Authorization": f"Bearer {token}"}, {}) if "." in token else ({}, {"api_key": token})
        found = (await _tmdb(client, "/search/tv", auth, query=anime["title"]))["results"]
        if found:  # shortcut: first title match, can pick the wrong show; refine with year if it bites
            wp = await _tmdb(client, f"/tv/{found[0]['id']}/watch/providers", auth)
            providers = [p["provider_name"] for p in wp["results"].get(region, {}).get("flatrate", [])]
    return {**anime, "streaming": providers}
