from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from google.adk.apps import App, ResumabilityConfig
from google.adk.events import Event
from google.adk.runners import Runner
from google.adk.sessions import DatabaseSessionService, Session
from google.genai import types
from pydantic import BaseModel

from aurora import banco, condominio
from aurora.agentes import agente_principal
from aurora.config import APP_NAME, DB_URL_ADK, USER_ID

sessoes = DatabaseSessionService(db_url=DB_URL_ADK)
# Retomada ligada: na resposta a uma confirmação, o Runner devolve a execução
# ao agente que fez a chamada (google/adk/agents/_agent_router.py).
runner = Runner(
    app=App(
        name=APP_NAME,
        root_agent=agente_principal,
        resumability_config=ResumabilityConfig(is_resumable=True),
    ),
    session_service=sessoes,
)


@asynccontextmanager
async def ciclo_de_vida(_: FastAPI):
    p = await banco.pool()
    async with p.acquire() as conn:
        await banco.criar_esquema(conn)
    yield
    await banco.fechar()


app = FastAPI(title="Residencial Aurora", lifespan=ciclo_de_vida)


class NovaSessao(BaseModel):
    apartamento: str


class Mensagem(BaseModel):
    texto: str


class RespostaConfirmacao(BaseModel):
    id: str
    confirmado: bool


async def _sessao(session_id: str) -> Session:
    sessao = await sessoes.get_session(app_name=APP_NAME, user_id=USER_ID, session_id=session_id)
    if sessao is None:
        raise HTTPException(status_code=404, detail="Sessão não encontrada")
    return sessao


CONFIRMACAO = "adk_request_confirmation"


def _confirmacoes_pendentes(sessao: Session) -> list[dict]:
    """Pedidos de confirmação gravados na sessão que ainda não receberam resposta.

    O pedido é a chamada `adk_request_confirmation` que o ADK grava quando uma
    tool com require_confirmation é chamada; a resposta é o function_response
    com o mesmo id, que só a rota de confirmações envia.
    """
    respondidas = {
        fr.id for ev in sessao.events for fr in ev.get_function_responses() if fr.name == CONFIRMACAO
    }
    pendentes = []
    for ev in sessao.events:
        for fc in ev.get_function_calls():
            if fc.name != CONFIRMACAO or fc.id in respondidas:
                continue
            original = (fc.args or {}).get("originalFunctionCall") or {}
            pendentes.append(
                {"id": fc.id, "acao": original.get("name", ""), "detalhes": original.get("args") or {}}
            )
    return pendentes


def _texto_final(eventos: list[Event]) -> str:
    textos = []
    for ev in eventos:
        if ev.author == "user" or not ev.is_final_response() or not ev.content or not ev.content.parts:
            continue
        textos += [p.text for p in ev.content.parts if p.text and not p.thought]
    return "\n".join(t.strip() for t in textos if t.strip())


async def _executar(session_id: str, mensagem: types.Content) -> dict:
    eventos = [
        ev
        async for ev in runner.run_async(user_id=USER_ID, session_id=session_id, new_message=mensagem)
    ]
    sessao = await _sessao(session_id)
    return {"resposta": _texto_final(eventos), "confirmacoes_pendentes": _confirmacoes_pendentes(sessao)}


@app.post("/sessoes", status_code=201)
async def criar_sessao(corpo: NovaSessao):
    sessao = await sessoes.create_session(
        app_name=APP_NAME, user_id=USER_ID, state={"apartamento": corpo.apartamento}
    )
    return {"session_id": sessao.id}


@app.post("/sessoes/{session_id}/mensagens")
async def enviar_mensagem(session_id: str, corpo: Mensagem):
    await _sessao(session_id)
    return await _executar(session_id, types.Content(role="user", parts=[types.Part(text=corpo.texto)]))


@app.post("/sessoes/{session_id}/confirmacoes")
async def responder_confirmacao(session_id: str, corpo: RespostaConfirmacao):
    sessao = await _sessao(session_id)
    if corpo.id not in {c["id"] for c in _confirmacoes_pendentes(sessao)}:
        raise HTTPException(status_code=409, detail="Não existe confirmação pendente com esse id nesta sessão")
    # A resposta do morador volta ao ADK como function_response do pedido de
    # confirmação; o Runner retoma a execução no agente que pediu.
    resposta = types.Part(
        function_response=types.FunctionResponse(
            id=corpo.id, name=CONFIRMACAO, response={"confirmed": corpo.confirmado}
        )
    )
    return await _executar(session_id, types.Content(role="user", parts=[resposta]))


@app.get("/sessoes/{session_id}/eventos")
async def listar_eventos(session_id: str):
    sessao = await _sessao(session_id)
    return [ev.model_dump(mode="json", exclude_none=True) for ev in sessao.events]


@app.get("/apartamentos/{numero}/reservas")
async def reservas(numero: str):
    return await condominio.reservas_do_apartamento(numero)


@app.get("/apartamentos/{numero}/visitantes")
async def visitantes(numero: str):
    return await condominio.visitantes_do_apartamento(numero)
