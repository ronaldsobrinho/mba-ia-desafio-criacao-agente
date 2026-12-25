"""Leituras dos dados do condomínio usadas pelas rotas de verificação."""

from aurora import banco


async def reservas_do_apartamento(apartamento: str) -> list[dict]:
    p = await banco.pool()
    linhas = await p.fetch(
        "SELECT codigo, area, data FROM condominio.reservas"
        " WHERE apartamento = $1 AND status = 'ativa' ORDER BY data, codigo",
        apartamento,
    )
    return [{"codigo": l["codigo"], "area": l["area"], "data": l["data"].isoformat()} for l in linhas]


async def visitantes_do_apartamento(apartamento: str) -> list[dict]:
    p = await banco.pool()
    linhas = await p.fetch(
        "SELECT nome, data FROM condominio.visitantes WHERE apartamento = $1 ORDER BY data, id",
        apartamento,
    )
    return [{"nome": l["nome"], "data": l["data"].isoformat()} for l in linhas]
