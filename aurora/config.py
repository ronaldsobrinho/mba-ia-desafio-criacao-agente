from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
DADOS = RAIZ / "dados"

load_dotenv(RAIZ / ".env")

# Banco do condomínio e das sessões do ADK (Postgres do compose.yaml).
DB_DSN = "postgresql://aurora:aurora@localhost:5433/aurora"
DB_URL_ADK = "postgresql+asyncpg://aurora:aurora@localhost:5433/aurora"

MODELO = "gemini-3.5-flash-lite"

APP_NAME = "residencial_aurora"
# Toda sessão é criada com o mesmo user_id; o morador da sessão é o
# apartamento gravado no state na criação.
USER_ID = "morador"
