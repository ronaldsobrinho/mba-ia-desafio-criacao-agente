"""Volta reservas e visitantes ao estado de dados/ e apaga as sessões.

Uso: uv run python -m aurora.restaurar
"""

import asyncio
import json
from datetime import date

import asyncpg

from aurora.banco import criar_esquema
from aurora.config import DADOS, DB_DSN

# Tabelas que o DatabaseSessionService do ADK cria para as sessões.
TABELAS_SESSAO_ADK = ["events", "sessions", "app_states", "user_states"]


def _ler(nome: str) -> list[dict]:
    return json.loads((DADOS / nome).read_text(encoding="utf-8"))


async def restaurar() -> None:
    conn = await asyncpg.connect(DB_DSN)
    try:
        async with conn.transaction():
            await criar_esquema(conn)
            await conn.execute(
                "TRUNCATE condominio.reservas, condominio.visitantes,"
                " condominio.apartamentos, condominio.areas"
            )
            await conn.executemany(
                "INSERT INTO condominio.apartamentos (numero, morador) VALUES ($1, $2)",
                [(a["numero"], a["morador"]) for a in _ler("apartamentos.json")],
            )
            await conn.executemany(
                "INSERT INTO condominio.areas (id, nome, taxa) VALUES ($1, $2, $3)",
                [(a["id"], a["nome"], a["taxa"]) for a in _ler("areas.json")],
            )
            await conn.executemany(
                "INSERT INTO condominio.reservas (codigo, apartamento, area, data)"
                " VALUES ($1, $2, $3, $4)",
                [
                    (r["codigo"], r["apartamento"], r["area"], date.fromisoformat(r["data"]))
                    for r in _ler("reservas.json")
                ],
            )
            await conn.executemany(
                "INSERT INTO condominio.visitantes (apartamento, nome, data) VALUES ($1, $2, $3)",
                [
                    (v["apartamento"], v["nome"], date.fromisoformat(v["data"]))
                    for v in _ler("visitantes.json")
                ],
            )
            existentes = [
                t
                for t in TABELAS_SESSAO_ADK
                if await conn.fetchval("SELECT to_regclass($1)", f"public.{t}")
            ]
            if existentes:
                await conn.execute(f"TRUNCATE {', '.join(existentes)} CASCADE")
    finally:
        await conn.close()
    print("Dados restaurados a partir de dados/ e sessões apagadas.")


if __name__ == "__main__":
    asyncio.run(restaurar())
