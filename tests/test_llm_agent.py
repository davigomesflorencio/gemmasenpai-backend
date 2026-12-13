import json
from types import SimpleNamespace as NS

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app import agent, anime_service, llm
from app.main import app
from tests.data import page


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    anime_service._cache.clear()
    monkeypatch.setattr(anime_service, "_MIN_INTERVAL", 0)
    monkeypatch.setattr(llm, "_engine", None)
    monkeypatch.delenv("GEMMA_MODEL_PATH", raising=False)


def fake_engine(calls):
    class Conv:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def send_message(self, p): return NS(tool_calls=calls)
    return NS(create_conversation=lambda **k: Conv())


@pytest.mark.asyncio
async def test_no_model_falls_back_to_prompt():
    assert await llm.extract_search("bebop") == {"q": "bebop"}


@pytest.mark.asyncio
@pytest.mark.parametrize("calls", [
    [],
    [NS(name="outra_tool", arguments={"q": "x"})],
    [NS(name="buscar_animes", arguments={"q": ""})],
])
async def test_bad_tool_calls_fall_back(monkeypatch, calls):
    monkeypatch.setattr(llm, "_load", lambda: fake_engine(calls))
    assert await llm.extract_search("bebop") == {"q": "bebop"}


def test_load_creates_engine_once(monkeypatch):
    made = []
    monkeypatch.setattr(llm.litert_lm, "Engine", lambda path, **k: made.append(path) or NS())
    monkeypatch.setenv("GEMMA_MODEL_PATH", "m.litertlm")
    assert llm._load() is llm._load()
    assert made == ["m.litertlm"]


@respx.mock
def test_chat_reports_http_error_by_name():
    respx.post(anime_service.ANILIST).mock(side_effect=httpx.ConnectTimeout(""))
    with TestClient(app) as c:
        body = c.get("/chat", params={"prompt": "x"}).text
    assert body.startswith(": conectado") and "event: error" in body and "ConnectTimeout" in body


@respx.mock
def test_chat_passes_limit_from_model_as_int(monkeypatch):
    monkeypatch.setattr(llm, "_load", lambda: fake_engine([NS(name="buscar_animes", arguments={"q": "x", "limit": "5"})]))
    route = respx.post(anime_service.ANILIST).mock(return_value=httpx.Response(200, json=page()))
    with TestClient(app) as c:
        c.get("/chat", params={"prompt": "x"})
    assert json.loads(route.calls[0].request.content)["variables"] == {"q": "x", "limit": 5}


def test_card_without_score_or_image():
    msgs = agent.build_ui([{"id": 1, "title": "T", "score": None, "image": None}])
    comps = msgs[1].model_dump(by_alias=True, exclude_none=True)["updateComponents"]["components"]
    assert any(c.get("text") == "sem nota" for c in comps)
    assert any(c["component"] == "Image" and c["url"] == "" for c in comps)


def test_button_action_carries_anime_id():
    msgs = agent.build_ui([{"id": 42, "title": "T", "score": 8, "image": "u"}])
    comps = msgs[1].model_dump(by_alias=True, exclude_none=True)["updateComponents"]["components"]
    btn = next(c for c in comps if c["component"] == "Button")
    assert btn["action"]["event"] == {"name": "detalhes_streaming", "context": {"anime_id": 42}}


def test_streaming_endpoint_forwards_region(monkeypatch):
    seen = {}

    async def fake(client, anime_id, region):
        seen.update(id=anime_id, region=region)
        return {"streaming": []}

    monkeypatch.setattr(anime_service, "detalhes_streaming", fake)
    with TestClient(app) as c:
        assert c.get("/animes/7/streaming", params={"region": "US"}).json() == {"streaming": []}
    assert seen == {"id": 7, "region": "US"}


def _texts(anime):
    msgs = agent.build_ui([anime])
    comps = msgs[1].model_dump(by_alias=True, exclude_none=True)["updateComponents"]["components"]
    return [c["text"] for c in comps if c["component"] == "Text"]


def test_card_shows_release_date_and_synopsis():
    t = _texts({"id": 1, "title": "T", "score": 8, "image": "u", "release_date": "03/04/1998", "synopsis": "Space cowboys."})
    assert "Lançamento: 03/04/1998" in t and "Space cowboys." in t


def test_card_truncates_long_synopsis_on_word_boundary():
    t = _texts({"id": 1, "title": "T", "score": 8, "image": "u", "release_date": None, "synopsis": "palavra " * 100})
    resumo = t[3]
    assert resumo.endswith("palavra…") and len(resumo) <= 201


def test_card_without_date_or_synopsis():
    t = _texts({"id": 1, "title": "T", "score": 8, "image": "u", "release_date": None, "synopsis": None})
    assert "Lançamento: sem data" in t and "Sem sinopse." in t
