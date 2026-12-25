import asyncio

import asyncpg

from aurora.config import DB_DSN

ESQUEMA = """
CREATE SCHEMA IF NOT EXISTS condominio;

CREATE TABLE IF NOT EXISTS condominio.apartamentos (
    numero  text PRIMARY KEY,
    morador text NOT NULL
);

CREATE TABLE IF NOT EXISTS condominio.areas (
    id   text PRIMARY KEY,
    nome text NOT NULL,
    taxa numeric(10, 2) NOT NULL
);

-- Reserva cancelada não é apagada: fica com status 'cancelada', e o código
-- (chave primária) continua ocupado.
CREATE TABLE IF NOT EXISTS condominio.reservas (
    codigo      text PRIMARY KEY,
    apartamento text NOT NULL REFERENCES condominio.apartamentos (numero),
    area        text NOT NULL REFERENCES condominio.areas (id),
    data        date NOT NULL,
    status      text NOT NULL DEFAULT 'ativa' CHECK (status IN ('ativa', 'cancelada'))
);

-- Uma reserva ativa por área por data, garantida pelo banco no instante da gravação.
CREATE UNIQUE INDEX IF NOT EXISTS reservas_area_data_ativa
    ON condominio.reservas (area, data) WHERE status = 'ativa';

CREATE TABLE IF NOT EXISTS condominio.visitantes (
    id          bigserial PRIMARY KEY,
    apartamento text NOT NULL REFERENCES condominio.apartamentos (numero),
    nome        text NOT NULL,
    data        date NOT NULL
);

-- Fonte dos códigos de reserva novos. A restauração nunca reinicia esta
-- sequence, então um código gerado não se repete nem depois de restaurar.
CREATE SEQUENCE IF NOT EXISTS condominio.codigo_reserva START 10000;
"""

_pool: asyncpg.Pool | None = None
_trava = asyncio.Lock()


async def pool() -> asyncpg.Pool:
    global _pool
    async with _trava:
        if _pool is None:
            _pool = await asyncpg.create_pool(DB_DSN)
    return _pool


async def fechar() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


async def criar_esquema(conn: asyncpg.Connection) -> None:
    await conn.execute(ESQUEMA)


async def gerar_codigo_reserva(conn: asyncpg.Connection) -> str:
    numero = await conn.fetchval("SELECT nextval('condominio.codigo_reserva')")
    return f"RSV-{numero}"
