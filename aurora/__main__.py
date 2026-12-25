"""Sobe a API em http://localhost:8000.

Uso: uv run python -m aurora
"""

import uvicorn

if __name__ == "__main__":
    uvicorn.run("aurora.api:app", host="0.0.0.0", port=8000)
