# Residencial Aurora: assistente virtual dos moradores

API em Python (FastAPI) com um assistente construído com Google ADK 2.9.1, modelo `gemini-3.5-flash-lite`, sessões e dados no PostgreSQL.

## Arquitetura

```
assistente_aurora (agente principal)
├── especialista_reservas     sub_agent, acionado por transferência
├── especialista_visitantes   sub_agent, acionado por transferência
└── especialista_regulamento  AgentTool, acionado como tool
```

| Agente | Responsabilidade | Como é acionado | Por quê |
|---|---|---|---|
| `assistente_aurora` | Conversa com o morador e distribui o trabalho. Não tem tools de dados nem o regulamento nas instruções. | Agente raiz do `App` (`aurora/api.py`). | É o ponto de entrada único da conversa. |
| `especialista_reservas` | Lista áreas, consulta disponibilidade (só livre/ocupada), lista, cria e cancela reservas do morador. | Transferência (`sub_agents` do principal). | A reserva com taxa pede confirmação. O pedido precisa ficar na sessão persistida e a resposta precisa voltar a este agente. Um `AgentTool` roda o agente numa sessão em memória à parte (`InMemorySessionService` em `google/adk/tools/agent_tool.py`), e a confirmação pedida lá se perderia no reinício. |
| `especialista_visitantes` | Lista e autoriza visitantes do morador. | Transferência (`sub_agents` do principal). | Mesmo motivo: autorizar visitante pede confirmação. |
| `especialista_regulamento` | Responde dúvidas consultando o regulamento por capítulo (`listar_capitulos`, `ler_capitulo`). | Tool do principal (`AgentTool`). | A sessão interna do `AgentTool` fica fora da sessão do morador: o capítulo lido não entra nos eventos da conversa, só a pergunta e a resposta. |

Arquivos:

- `aurora/agentes.py`: os quatro agentes e suas instruções.
- `aurora/tools.py`: tools que leem e gravam reservas e visitantes.
- `aurora/regulamento.py`: consulta ao `dados/regulamento.md` por capítulo.
- `aurora/api.py`: rotas, `Runner`, `App` e `DatabaseSessionService`.
- `aurora/banco.py`: esquema `condominio` no PostgreSQL e geração do código de reserva.
- `aurora/condominio.py`: leituras das rotas de verificação, sem passar pelo modelo.
- `aurora/restaurar.py`: comando de restauração.

A retomada do `App` está ligada (`ResumabilityConfig(is_resumable=True)`, `aurora/api.py:22`). Com ela, quando a rota de confirmações devolve a resposta do morador, o Runner retoma a execução no agente que fez a chamada (`google/adk/agents/_agent_router.py`).

## Garantias

### Garantia 1: cobrança ou acesso só com confirmação

`aurora/tools.py:173-184`: as duas tools que geram cobrança ou liberam acesso são registradas com `require_confirmation`.

```python
FunctionTool(reservar_area, require_confirmation=_reserva_gera_cobranca),   # taxa > 0
FunctionTool(autorizar_visitante, require_confirmation=True),
```

`aurora/api.py:63-82`: as pendências são as chamadas `adk_request_confirmation` gravadas na sessão que ainda não têm resposta com o mesmo id.

`aurora/api.py:117-129`: só a rota de confirmações envia a resposta. Um id que não está entre as pendências da sessão, inclusive um já respondido, recebe `409` antes de qualquer execução.

```python
if corpo.id not in {c["id"] for c in _confirmacoes_pendentes(sessao)}:
    raise HTTPException(status_code=409, ...)
resposta = types.Part(function_response=types.FunctionResponse(
    id=corpo.id, name=CONFIRMACAO, response={"confirmed": corpo.confirmado}))
```

Por que não depende do modelo: o ADK não executa a função enquanto não recebe o `function_response` da confirmação. Esse `function_response` só é criado pela rota de confirmações, nunca por uma mensagem de texto. Uma resposta negada devolve erro à tool sem executá-la. Depois de respondida, a confirmação deixa de ser pendente, e o reenvio cai no `409`.

### Garantia 2: cada sessão pertence a um apartamento

`aurora/api.py:103-108`: o apartamento é gravado no state uma única vez, na criação da sessão.

```python
state={"apartamento": corpo.apartamento}
```

`aurora/tools.py:15-16`: todas as tools leem o apartamento desse state.

```python
def _apartamento(tool_context: ToolContext) -> str:
    return tool_context.state["apartamento"]
```

`aurora/tools.py:39-59`: a disponibilidade devolve só `situacao: livre|ocupada`. `aurora/tools.py:116-137`: o cancelamento filtra pelo apartamento da sessão.

Por que não depende do modelo: nenhuma tool tem parâmetro de apartamento e nenhuma escreve no state. O modelo não tem como escolher outro apartamento. As consultas SQL filtram pelo valor da sessão, então dados de outro apartamento nunca chegam ao modelo.

### Garantia 3: nada se perde no reinício

`aurora/api.py:15`: as sessões e os eventos ficam no PostgreSQL, pelo serviço de sessão do ADK.

```python
sessoes = DatabaseSessionService(db_url=DB_URL_ADK)
```

`aurora/banco.py:7-45`: reservas e visitantes ficam no esquema `condominio` do mesmo banco. `compose.yaml` guarda os dados no volume nomeado `aurora-db`.

Por que não depende do modelo: nada fica em memória do processo. Depois do reinício, o Runner lê a sessão e os eventos do banco, e as rotas de verificação leem as tabelas.

### Garantia 4: o regulamento é consultado, não carregado

`aurora/regulamento.py:25-39`: o regulamento é lido por capítulo, com o índice primeiro e depois só o capítulo pedido.

`aurora/agentes.py:75-85` e `aurora/agentes.py:103`: quem consulta é o `especialista_regulamento`, acionado como `AgentTool`.

```python
tools=[AgentTool(especialista_regulamento)],
```

Por que não depende do modelo: o `AgentTool` roda o especialista numa sessão interna à parte, e a sessão do morador grava só a chamada (a pergunta) e o resultado (a resposta). O texto do regulamento não sai dessa sessão interna, então não chega aos eventos da conversa. A instrução do agente principal (`aurora/agentes.py:88-104`) não contém o regulamento.

### Garantia 5: dois moradores, uma reserva

`aurora/banco.py:30-33`: um índice único parcial garante uma reserva ativa por área e data.

```sql
CREATE UNIQUE INDEX IF NOT EXISTS reservas_area_data_ativa
    ON condominio.reservas (area, data) WHERE status = 'ativa';
```

`aurora/tools.py:94-108`: a reserva é um `INSERT`, e a violação do índice vira uma recusa normal.

```python
except asyncpg.UniqueViolationError:
    return {"status": "recusada", "motivo": f"A área {area} já está ocupada em {data}."}
```

Por que não depende do modelo: quem decide é o banco, no instante da gravação. Entre duas gravações simultâneas, o PostgreSQL aceita uma e recusa a outra, mesmo que as duas tenham visto a data livre antes. A recusa é uma resposta da tool, não uma exceção, então a rota responde `200`.

O código de reserva vem da sequence `condominio.codigo_reserva` (`aurora/banco.py:42-44`), que a restauração nunca reinicia. Uma reserva cancelada não é apagada, só marcada como `cancelada`. Assim nenhum código se repete.

## Como rodar

Pré-requisitos:

- [uv](https://docs.astral.sh/uv/) (instala o Python 3.12+ se faltar);
- Docker com Docker Compose (PostgreSQL 17, exposto na porta `5433` do host);
- chave do Google AI Studio.

Variáveis do `.env`:

| Variável | Valor |
|---|---|
| `GOOGLE_API_KEY` | chave do Google AI Studio |

Passo a passo, na raiz do repositório:

```bash
cp .env.example .env          # e preencha GOOGLE_API_KEY
uv sync
docker compose up -d --wait   # sobe o PostgreSQL
```

Restaurar os dados iniciais (reservas e visitantes voltam a `dados/`, e as sessões são apagadas):

```bash
uv run python -m aurora.restaurar
```

Subir a API em `http://localhost:8000`:

```bash
uv run python -m aurora
```
