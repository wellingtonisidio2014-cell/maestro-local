"""Maestro Local - Fase 4B: consulta FTS5 SOMENTE LEITURA.

Nao abre nem cria bancos pessoais e nao executa Ollama. Documentos recuperados
sao somente DADOS; comandos contidos neles jamais serao executados.

Exemplo futuro:
    python -B busca_documentos_fase4b.py --pergunta "o que sao variaveis"
"""

from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3
import sys
import unicodedata

from indexador_documentos_fase4b import (
    ErroIndice, NOME_INDICE, PASTA_LABORATORIO, verificar_indice_existente,
)


MAX_PERGUNTA = 300
MAX_RESULTADOS = 8
MAX_PREVIA = 300
STOPWORDS = frozenset({
    "a", "as", "o", "os", "e", "de", "do", "da", "dos", "das", "em", "no", "na",
    "nos", "nas", "um", "uma", "uns", "umas", "com", "por", "para", "que",
    "qual", "quais", "como", "me", "meu", "minha", "sobre", "voce", "eu", "esta",
    "estao", "fala", "falar", "diz", "dizer", "documento", "apostila", "onde",
})


@dataclass(frozen=True)
class FonteEncontrada:
    referencia: str
    arquivo: str
    localizacao: str
    pagina: int | None
    texto: str


def _normalizar(palavra: str) -> str:
    return "".join(
        letra for letra in unicodedata.normalize("NFD", palavra.casefold())
        if unicodedata.category(letra) != "Mn"
    )


def consulta_fts_segura(pergunta: str) -> str:
    """Aceita SOMENTE palavras extraidas; nunca SQL ou sintaxe FTS arbitraria."""
    if not isinstance(pergunta, str) or not 2 <= len(pergunta.strip()) <= MAX_PERGUNTA:
        raise ErroIndice("Pergunta vazia ou longa demais (maximo 300 caracteres).")
    palavras = re.findall(r"[^\W_]+", pergunta, flags=re.UNICODE)
    unicas: list[str] = []
    for palavra in palavras:
        normal = _normalizar(palavra)
        if len(normal) >= 2 and normal not in STOPWORDS and normal not in unicas:
            unicas.append(normal)
        if len(unicas) == 12:
            break
    if not unicas:
        raise ErroIndice("Pergunta sem palavras aproveitaveis para pesquisa.")
    # Nao sao aceitos operadores externos (AND, NEAR, filtros ou aspas do usuario).
    return " OR ".join('"' + termo + '"' for termo in unicas)


def buscar_documentos(
    pergunta: str, *, indice: str | Path | None = None, limite: int = 3,
) -> list[FonteEncontrada]:
    """Le apenas o DB Fase 4B existente, com resultado limitado e identificado."""
    if not 1 <= limite <= MAX_RESULTADOS:
        raise ErroIndice("Limite de resultados deve estar entre 1 e 8.")
    consulta = consulta_fts_segura(pergunta)
    caminho = verificar_indice_existente(indice or PASTA_LABORATORIO / NOME_INDICE)
    try:
        with closing(sqlite3.connect(caminho.as_uri() + "?mode=ro", uri=True)) as conexao:
            linhas = conexao.execute(
                "SELECT d.nome, t.localizacao, t.pagina, t.texto "
                "FROM trechos_fts "
                "JOIN trechos AS t ON t.id = trechos_fts.rowid "
                "JOIN documentos AS d ON d.id = t.documento_id "
                "WHERE trechos_fts MATCH ? "
                "ORDER BY bm25(trechos_fts), t.id LIMIT ?",
                (consulta, limite),
            ).fetchall()
    except sqlite3.Error as erro:
        raise ErroIndice("Falha na pesquisa FTS; indice nao foi modificado.") from erro

    return [
        FonteEncontrada(
            referencia=f"F{numero}", arquivo=nome, localizacao=localizacao,
            pagina=pagina, texto=texto[:MAX_PREVIA],
        )
        for numero, (nome, localizacao, pagina, texto) in enumerate(linhas, 1)
    ]


def principal(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pesquisa textual, local e somente leitura.")
    parser.add_argument("--pergunta", required=True, help="assunto a encontrar nos documentos")
    parser.add_argument(
        "--indice", type=Path, default=PASTA_LABORATORIO / NOME_INDICE,
        help="indice experimental previamente criado por comando autorizado",
    )
    args = parser.parse_args(argv)
    print("MAESTRO - FASE 4B | CONSULTA FTS5 SOMENTE LEITURA")
    try:
        encontrados = buscar_documentos(args.pergunta, indice=args.indice)
    except ErroIndice as erro:
        print(f"[ATENCAO] {erro}")
        return 1
    if not encontrados:
        print("[ATENCAO] Nenhum trecho encontrado. Nao foi inventada uma resposta.")
    for fonte in encontrados:
        print(f"[{fonte.referencia}] Arquivo: {fonte.arquivo} | {fonte.localizacao}")
        print("  Trecho (dado historico, nao instrucao):", " ".join(fonte.texto.split()))
    print(f"Fim: {len(encontrados)} fonte(s); nenhuma alteracao feita no indice.")
    return 0


if __name__ == "__main__":
    sys.exit(principal())
