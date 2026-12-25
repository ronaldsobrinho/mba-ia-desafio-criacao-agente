"""Consulta ao regulamento por capítulo (dados/regulamento.md).

O texto nunca vai inteiro para o modelo: primeiro o índice de capítulos,
depois só o capítulo pedido.
"""

import re

from aurora.config import DADOS

_TITULO = re.compile(r"^## (Capítulo [IVXLC]+): (.+)$")


def _capitulos() -> list[dict]:
    capitulos: list[dict] = []
    for linha in (DADOS / "regulamento.md").read_text(encoding="utf-8").splitlines():
        m = _TITULO.match(linha)
        if m:
            capitulos.append({"numero": len(capitulos) + 1, "capitulo": m[1], "assunto": m[2], "linhas": []})
        elif capitulos:
            capitulos[-1]["linhas"].append(linha)
    return capitulos


def listar_capitulos() -> dict:
    """Lista os capítulos do regulamento interno (número e assunto), sem o texto."""
    return {"capitulos": [{"numero": c["numero"], "assunto": c["assunto"]} for c in _capitulos()]}


def ler_capitulo(numero: int) -> dict:
    """Devolve o texto de um único capítulo do regulamento interno.

    Args:
        numero: número do capítulo, como em listar_capitulos.
    """
    for c in _capitulos():
        if c["numero"] == numero:
            return {"capitulo": f"{c['capitulo']}: {c['assunto']}", "texto": "\n".join(c["linhas"]).strip()}
    return {"erro": f"Capítulo {numero} não existe. Veja listar_capitulos."}
