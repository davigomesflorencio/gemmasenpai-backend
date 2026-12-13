"""Orchestrator: prompt -> Gemma (LiteRT-LM) picks the search -> Jikan -> A2UI v0.9 messages (a2ui-agent-sdk)."""
import httpx
from a2ui.builder.v0_9 import Action, ActionEvent, Button, Card, Column, Image, Row, Text
from a2ui.core.schema.v0_9 import CreateSurface, CreateSurfaceMessage, UpdateComponents, UpdateComponentsMessage

from . import anime_service as svc
from . import llm

TOOLS = {
    "buscar_animes": svc.buscar_animes,
    "detalhes_streaming": svc.detalhes_streaming,
    "animes_similares": svc.animes_similares,
}

SURFACE = "main"
CATALOG = "https://a2ui.org/specification/v0_9/catalogs/basic/catalog.json"


def _resumo(text: str | None, limit: int = 200) -> str:
    # shortcut: cuts at `limit` chars on a word boundary; the full synopsis is in /animes/{id}/streaming
    if not text:
        return "Sem sinopse."
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def _card(a: dict) -> Card:
    return Card(child=Row(children=[
        Image(url=a["image"] or "", description=a["title"], variant="smallFeature"),
        Column(children=[
            Text(text=a["title"], variant="h4"),
            Text(text=f"★ {a['score']}" if a.get("score") else "sem nota", variant="caption"),
            Text(text=f"Lançamento: {a.get('release_date') or 'sem data'}", variant="caption"),
            Text(text=_resumo(a.get("synopsis")), variant="caption"),
            Button(child=Text(text="Onde assistir"), action=Action(
                event=ActionEvent(name="detalhes_streaming", context={"anime_id": a["id"]}))),
        ]),
    ]))


def build_ui(animes: list[dict]) -> list:
    root = Column(id="root", children=[_card(a) for a in animes])
    return [
        CreateSurfaceMessage(create_surface=CreateSurface(surface_id=SURFACE, catalog_id=CATALOG)),
        UpdateComponentsMessage(update_components=UpdateComponents(surface_id=SURFACE, components=root.flatten())),
    ]


async def run(prompt: str, client: httpx.AsyncClient):
    args = await llm.extract_search(prompt)
    animes = await TOOLS["buscar_animes"](client, args["q"], limit=int(args.get("limit", 10)))
    for m in build_ui(animes):
        yield m.model_dump(by_alias=True, exclude_none=True)
