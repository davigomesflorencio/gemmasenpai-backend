# gemmasenpai-backend

Back-end em Python (FastAPI) de um app de animes. O app mobile (Android/iOS, KMP) envia um pedido em linguagem natural. O Gemma, rodando com LiteRT-LM, interpreta o pedido. O back-end busca os dados reais (AniList e TMDB) e devolve a interface em JSON A2UI v0.9 por SSE.

## Fluxo

```mermaid
sequenceDiagram
    autonumber
    participant App as App KMP (Android/iOS)
    participant API as FastAPI (/chat)
    participant LLM as Gemma (LiteRT-LM)
    participant AniList as AniList (GraphQL)
    participant TMDB as TMDB (Watch Providers)

    App->>API: GET /chat?prompt="animes cyberpunk curtos"
    API->>LLM: prompt + tool buscar_animes(q, limit)
    LLM-->>API: tool call {q: "cyberpunk", limit: 10}
    Note over API,LLM: sem modelo ou sem tool call, o prompt vira a busca
    API->>AniList: POST search(q=cyberpunk) (cache + throttle 1 req/2s)
    AniList-->>API: lista de animes
    API->>API: a2ui-agent-sdk monta Cards (Image, Text, Button)
    API-->>App: SSE: createSurface
    API-->>App: SSE: updateComponents
    App->>App: renderer A2UI desenha Material 3 / SwiftUI

    Note over App,TMDB: Clique em "Onde assistir" (ainda sem rota no back-end)
    App->>API: GET /animes/{id}/streaming?region=BR
    API->>AniList: POST Media(id)
    API->>TMDB: search/tv + tv/{id}/watch/providers
    TMDB-->>API: Crunchyroll, Netflix, ... (BR)
    API-->>App: JSON com anime + streaming
```

## Arquitetura

```mermaid
flowchart LR
    App[App KMP] -->|SSE| Main[app/main.py<br/>FastAPI]
    Main --> Agent[app/agent.py<br/>orquestrador + builder A2UI]
    Agent --> LLM[app/llm.py<br/>Gemma / LiteRT-LM]
    Agent --> Svc[app/anime_service.py<br/>httpx + cache + throttle]
    Svc --> AniList[(AniList)]
    Svc --> TMDB[(TMDB)]
```

O Gemma só escolhe a busca (intenção). A UI é montada pelo builder do `a2ui-agent-sdk` com dados reais, porque um modelo pequeno erra o schema A2UI com frequência.

## Endpoints

| Rota | Descrição |
|------|-----------|
| `GET /chat?prompt=...` | Stream SSE. Cada `data:` é uma mensagem A2UI v0.9 (`createSurface`, depois `updateComponents`). Erros de rede chegam como `event: error`. |
| `GET /animes/{id}/streaming?region=BR` | Detalhes do anime (AniList) mais os streamings da região (TMDB). |

Cada card do `/chat` mostra título, nota, **data de lançamento** (`dd/mm/aaaa`; datas parciais saem como `mm/aaaa` ou `aaaa`; sem data: "sem data") e o **resumo** (primeiros 200 caracteres, cortado em palavra inteira). O `/animes/{id}/streaming` traz a sinopse completa em `synopsis` e a data em `release_date`. A sinopse vem da AniList em inglês.

## Como rodar

Requer [uv](https://docs.astral.sh/uv/).

```bash
uv sync
cp .env.example .env     # depois edite o .env com suas chaves (veja abaixo)
uv run --env-file .env uvicorn app.main:app --reload
```

O servidor sobe em `http://localhost:8000`.

## Variáveis de ambiente

O app lê as variáveis do ambiente do processo. A forma mais simples é o arquivo `.env` na raiz, que o `uv run --env-file .env` carrega. O `.env` está no `.gitignore`: **nunca** faça commit dele nem cole a chave em issues ou no README.

| Variável | Para que serve | Se faltar |
|----------|----------------|-----------|
| `TMDB_API_KEY` | Chave do TMDB para descobrir onde o anime passa no Brasil. | `/animes/{id}/streaming` responde com a lista de streamings vazia. |
| `GEMMA_MODEL_PATH` | Caminho do modelo `.litertlm`. | O Gemma não é usado e o prompt vira a busca direto. |

### TMDB_API_KEY

1. Crie uma conta em themoviedb.org e abra Configurações, API.
2. Copie a **chave de API (v3)**, 32 caracteres hexadecimais, ou o **token de leitura (v4)**, que é um JWT longo com pontos. O app aceita os dois e detecta o formato sozinho.
3. Coloque no `.env`:
   ```
   TMDB_API_KEY=sua_chave_aqui
   ```

Para testar só a chave, sem subir o servidor:

```bash
curl -s "https://api.themoviedb.org/3/search/tv?query=cowboy+bebop&api_key=$TMDB_API_KEY" | head -c 300
```

Um `200` com resultados significa que a chave vale. Um `401` significa chave errada.

### GEMMA_MODEL_PATH

Baixe o modelo (público, ~2,6 GB) para `models/`, que também está no `.gitignore`:

```bash
mkdir -p models
curl -L -o models/gemma-4-E2B-it.litertlm \
  https://huggingface.co/litert-community/gemma-4-E2B-it-litert-lm/resolve/main/gemma-4-E2B-it.litertlm
```

E no `.env`:

```
GEMMA_MODEL_PATH=models/gemma-4-E2B-it.litertlm
```

### Outras formas de definir

```bash
# só nesta execução
TMDB_API_KEY=... GEMMA_MODEL_PATH=models/gemma-4-E2B-it.litertlm uv run uvicorn app.main:app

# na sessão do terminal
export TMDB_API_KEY=...
```

## Como testar

Com o servidor rodando, em outro terminal:

```bash
# 1. Fluxo completo: Gemma interpreta, AniList busca, A2UI sai por SSE
curl -N "localhost:8000/chat?prompt=animes cyberpunk curtos"

# 2. Onde assistir no Brasil (usa a TMDB_API_KEY). O 1 é o id do anime na AniList (Cowboy Bebop).
curl "localhost:8000/animes/1/streaming?region=BR"
```

O que esperar:

- **`/chat`**: dois eventos `data:`, `createSurface` e `updateComponents`, com os Cards dos animes. Se aparecer `event: error`, veja o nome da exceção. `ConnectTimeout` indica que a AniList não respondeu em 5 s. A resposta já começa com um comentário SSE (`: conectado`) para o cliente não ficar mudo enquanto o modelo trabalha.
- **`/animes/1/streaming`**: JSON com o anime e a lista `streaming`, por exemplo `["Netflix", "Crunchyroll"]`. A lista vazia indica `TMDB_API_KEY` ausente ou anime fora do catálogo do TMDB no Brasil.
- **Sem modelo:** o `/chat` ainda funciona, só que com o prompt usado como busca em vez da tradução do Gemma.
- **Primeira chamada com modelo:** demora alguns segundos, porque carrega o modelo. As seguintes são rápidas.

## Testes

```bash
uv run pytest                                   # 23 testes
uv run pytest --cov=app --cov-report=term-missing   # com cobertura
```

Os testes usam as APIs mockadas e um Engine falso. Nenhum teste roda o modelo real.

## Limitações conhecidas

- A action do botão "Onde assistir" ainda não tem rota que a receba.
- O TMDB usa o primeiro resultado da busca por título e pode apontar para a série errada.
- A AniList limita a 90 req/min, mas costuma operar degradada a 30 (o throttle usa 1 req a cada 2 s) e responde 429 quando limita; o `/chat` devolve isso como `event: error`.
- Os ids dos animes são os da AniList, não os do MyAnimeList.
- Cache e throttle são em memória, de um processo só. Com vários workers, use Redis.
- A inferência é serializada: uma requisição por vez usa o modelo.
