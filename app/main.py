import json
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

from . import agent
from . import anime_service as svc


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with httpx.AsyncClient(timeout=httpx.Timeout(15, connect=5)) as app.state.client:
        yield


app = FastAPI(lifespan=lifespan)


@app.get("/animes/{anime_id}/streaming")
async def streaming(anime_id: int, request: Request, region: str = "BR"):
    return await svc.detalhes_streaming(request.app.state.client, anime_id, region)


@app.get("/chat")
async def chat(prompt: str, request: Request):
    async def sse():
        yield ": conectado\n\n"  # comentário SSE: libera os headers já, o cliente ignora
        try:
            async for msg in agent.run(prompt, request.app.state.client):
                yield f"data: {json.dumps(msg, ensure_ascii=False)}\n\n"
        except httpx.HTTPError as e:
            yield f"event: error\ndata: {json.dumps({'error': str(e) or type(e).__name__})}\n\n"

    return StreamingResponse(sse(), media_type="text/event-stream")
