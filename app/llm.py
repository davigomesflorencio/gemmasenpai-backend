"""Gemma via LiteRT-LM: turns the user prompt into a `buscar_animes` call (intent extraction).

The model only picks the tool and its arguments. The UI is built from real data by the
A2UI builder, because a small on-device model is unreliable at emitting valid A2UI JSON.
"""
import asyncio
import os

import litert_lm

SYSTEM = (
    "Você ajuda a encontrar animes. Para qualquer pedido do usuário, chame a função "
    "buscar_animes com termos de busca curtos em inglês (gêneros, temas, títulos)."
)

_engine: litert_lm.Engine | None = None


def buscar_animes(q: str, limit: int = 10):
    """Busca animes por título, gênero ou tema.

    Args:
        q: termos de busca curtos em inglês, ex: "cyberpunk" ou "time travel".
        limit: quantidade de resultados.
    """


def _load() -> litert_lm.Engine | None:
    global _engine
    path = os.getenv("GEMMA_MODEL_PATH")
    if _engine is None and path:  # shortcut: CPU only, add Backend.GPU() where supported
        _engine = litert_lm.Engine(path, max_num_tokens=2048)
    return _engine


def _extract_sync(prompt: str) -> dict | None:
    engine = _load()
    if engine is None:
        return None
    # one Conversation per request; the Engine is shared and the C++ side is not asked to be thread-safe
    with engine.create_conversation(tools=[buscar_animes], system_message=SYSTEM,
                                    automatic_tool_calling=False) as conv:
        msg = conv.send_message(prompt)
    for call in msg.tool_calls:
        if call.name == "buscar_animes" and call.arguments.get("q"):
            return call.arguments
    return None


_gate = asyncio.Lock()  # one inference at a time


async def extract_search(prompt: str) -> dict:
    """Returns buscar_animes args; falls back to the raw prompt if there is no model or no tool call."""
    async with _gate:
        args = await asyncio.to_thread(_extract_sync, prompt)
    return args or {"q": prompt}
