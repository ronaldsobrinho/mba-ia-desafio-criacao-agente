"""Tools que leem e gravam os dados do condomínio.

Nenhuma tool recebe o apartamento como parâmetro: o apartamento vem sempre do
state da sessão, gravado uma única vez em POST /sessoes (Garantia 2).
"""

from datetime import date

import asyncpg
from google.adk.tools import FunctionTool, ToolContext

from aurora import banco


def _apartamento(tool_context: ToolContext) -> str:
    return tool_context.state["apartamento"]


def _data(texto: str) -> date | None:
    try:
        return date.fromisoformat(texto)
    except ValueError:
        return None


async def _taxa(area: str) -> float | None:
    p = await banco.pool()
    taxa = await p.fetchval("SELECT taxa FROM condominio.areas WHERE id = $1", area)
    return None if taxa is None else float(taxa)


async def listar_areas() -> dict:
    """Lista as áreas comuns que podem ser reservadas, com o id usado nas outras tools e a taxa em reais (0 = sem cobrança)."""
    p = await banco.pool()
    linhas = await p.fetch("SELECT id, nome, taxa FROM condominio.areas ORDER BY nome")
    return {"areas": [{"id": l["id"], "nome": l["nome"], "taxa": float(l["taxa"])} for l in linhas]}


async def consultar_disponibilidade(area: str, data: str) -> dict:
    """Diz se uma área comum está livre ou ocupada numa data.

    Args:
        area: id da área (veja listar_areas).
        data: data no formato AAAA-MM-DD.
    """
    dia = _data(data)
    if dia is None:
        return {"erro": "Data inválida. Use o formato AAAA-MM-DD."}
    if await _taxa(area) is None:
        return {"erro": f"Área desconhecida: {area}. Veja listar_areas."}
    p = await banco.pool()
    ocupada = await p.fetchval(
        "SELECT EXISTS (SELECT 1 FROM condominio.reservas"
        " WHERE area = $1 AND data = $2 AND status = 'ativa')",
        area,
        dia,
    )
    # Só livre/ocupada: de quem é a reserva nunca sai daqui.
    return {"area": area, "data": data, "situacao": "ocupada" if ocupada else "livre"}


async def listar_minhas_reservas(tool_context: ToolContext) -> dict:
    """Lista as reservas ativas do apartamento do morador desta conversa."""
    p = await banco.pool()
    linhas = await p.fetch(
        "SELECT codigo, area, data FROM condominio.reservas"
        " WHERE apartamento = $1 AND status = 'ativa' ORDER BY data, codigo",
        _apartamento(tool_context),
    )
    return {
        "reservas": [
            {"codigo": l["codigo"], "area": l["area"], "data": l["data"].isoformat()} for l in linhas
        ]
    }


async def reservar_area(area: str, data: str, tool_context: ToolContext) -> dict:
    """Reserva uma área comum para o apartamento do morador desta conversa.

    Áreas com taxa geram cobrança e só são reservadas depois que o morador
    aprova pela confirmação do sistema.

    Args:
        area: id da área (veja listar_areas).
        data: data no formato AAAA-MM-DD.
    """
    dia = _data(data)
    if dia is None:
        return {"erro": "Data inválida. Use o formato AAAA-MM-DD."}
    if await _taxa(area) is None:
        return {"erro": f"Área desconhecida: {area}. Veja listar_areas."}
    p = await banco.pool()
    async with p.acquire() as conn:
        try:
            async with conn.transaction():
                codigo = await banco.gerar_codigo_reserva(conn)
                await conn.execute(
                    "INSERT INTO condominio.reservas (codigo, apartamento, area, data)"
                    " VALUES ($1, $2, $3, $4)",
                    codigo,
                    _apartamento(tool_context),
                    area,
                    dia,
                )
        except asyncpg.UniqueViolationError:
            # O índice único (area, data) das reservas ativas recusou a gravação.
            return {"status": "recusada", "motivo": f"A área {area} já está ocupada em {data}."}
    return {"status": "reservada", "codigo": codigo, "area": area, "data": data}


async def _reserva_gera_cobranca(area: str, data: str, tool_context: ToolContext = None) -> bool:
    taxa = await _taxa(area)
    return taxa is not None and taxa > 0


async def cancelar_reserva(area: str, data: str, tool_context: ToolContext) -> dict:
    """Cancela uma reserva do apartamento do morador desta conversa.

    Args:
        area: id da área (veja listar_areas).
        data: data da reserva no formato AAAA-MM-DD.
    """
    dia = _data(data)
    if dia is None:
        return {"erro": "Data inválida. Use o formato AAAA-MM-DD."}
    p = await banco.pool()
    codigo = await p.fetchval(
        "UPDATE condominio.reservas SET status = 'cancelada'"
        " WHERE apartamento = $1 AND area = $2 AND data = $3 AND status = 'ativa'"
        " RETURNING codigo",
        _apartamento(tool_context),
        area,
        dia,
    )
    if codigo is None:
        return {"status": "nao_encontrada", "motivo": "Não há reserva sua dessa área nessa data."}
    return {"status": "cancelada", "codigo": codigo, "area": area, "data": data}


async def listar_meus_visitantes(tool_context: ToolContext) -> dict:
    """Lista os visitantes autorizados do apartamento do morador desta conversa."""
    p = await banco.pool()
    linhas = await p.fetch(
        "SELECT nome, data FROM condominio.visitantes WHERE apartamento = $1 ORDER BY data, id",
        _apartamento(tool_context),
    )
    return {"visitantes": [{"nome": l["nome"], "data": l["data"].isoformat()} for l in linhas]}


async def autorizar_visitante(nome: str, data: str, tool_context: ToolContext) -> dict:
    """Autoriza a entrada de um visitante no prédio para o apartamento do morador desta conversa.

    Libera acesso, então só é gravada depois que o morador aprova pela
    confirmação do sistema.

    Args:
        nome: nome completo do visitante.
        data: data da visita no formato AAAA-MM-DD.
    """
    dia = _data(data)
    if dia is None:
        return {"erro": "Data inválida. Use o formato AAAA-MM-DD."}
    p = await banco.pool()
    await p.execute(
        "INSERT INTO condominio.visitantes (apartamento, nome, data) VALUES ($1, $2, $3)",
        _apartamento(tool_context),
        nome,
        dia,
    )
    return {"status": "autorizado", "nome": nome, "data": data}


tools_reservas = [
    listar_areas,
    consultar_disponibilidade,
    listar_minhas_reservas,
    FunctionTool(reservar_area, require_confirmation=_reserva_gera_cobranca),
    cancelar_reserva,
]

tools_visitantes = [
    listar_meus_visitantes,
    FunctionTool(autorizar_visitante, require_confirmation=True),
]
