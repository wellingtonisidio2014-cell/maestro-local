"""
MAESTRO LOCAL - FASE 5.3
Busca unificada experimental.

Pesquisa por palavra-chave em:
1. Memoria pessoal
2. Conversas importadas
3. Documentos RAG

Recebe conexoes SQLite prontas.
Nao abre arquivos reais automaticamente.
Nao grava dados.
Nao utiliza Ollama ou internet.
"""

import sqlite3

from consulta_unificada_fase5 import (
    Fonte,
    unificar_resultados
)


def buscar_unificada(
    termo: str,
    conexao_pessoal: sqlite3.Connection,
    conexao_importada: sqlite3.Connection,
    conexao_documentos: sqlite3.Connection,
    limite: int = 6
) -> dict:
    """
    Pesquisa um termo nas tres fontes.

    As conexoes sao fornecidas pelo programa de teste.
    Todas as consultas utilizam SELECT.
    """

    if not isinstance(termo, str) or not termo.strip():
        raise ValueError("Informe uma palavra para pesquisar.")

    if type(limite) is not int or not 1 <= limite <= 20:
        raise ValueError("Limite invalido.")

    termo = termo.strip()

    memorias = []
    documentos = []

    # 1. FATOS DA MEMORIA PESSOAL

    registros = conexao_pessoal.execute(
        """
        SELECT id, texto
        FROM fatos
        WHERE instr(lower(texto), lower(?)) > 0
        ORDER BY id
        LIMIT ?
        """,
        (termo, limite)
    ).fetchall()

    for identificador, texto in registros:

        if not isinstance(texto, str) or not texto.strip():
            continue

        memorias.append(
            Fonte(
                identificador=f"fato:{identificador}",
                origem="memoria_pessoal",
                titulo="Fato da memoria pessoal",
                texto=texto[:1500],
                pontuacao=0.5
            )
        )

    # 2. HISTORICO DA MEMORIA PESSOAL

    registros = conexao_pessoal.execute(
        """
        SELECT id, conteudo
        FROM conversas
        WHERE instr(lower(conteudo), lower(?)) > 0
        ORDER BY id
        LIMIT ?
        """,
        (termo, limite)
    ).fetchall()

    for identificador, texto in registros:

        if not isinstance(texto, str) or not texto.strip():
            continue

        memorias.append(
            Fonte(
                identificador=f"conversa:{identificador}",
                origem="memoria_pessoal",
                titulo="Historico de conversa",
                texto=texto[:1500],
                pontuacao=0.5
            )
        )

    # 3. CONVERSAS IMPORTADAS

    registros = conexao_importada.execute(
        """
        SELECT chave, titulo, texto
        FROM mensagens
        WHERE instr(lower(texto), lower(?)) > 0
          -- Excluir titulos de demonstracao ANTES do LIMIT.
          -- Assim uma DEMO nao ocupa a vaga de uma conversa verdadeira.
          AND NOT (
              lower(trim(coalesce(titulo, ''))) = 'demo'
              OR lower(trim(coalesce(titulo, ''))) LIKE 'demo %'
              OR lower(trim(coalesce(titulo, ''))) LIKE 'demo:%'
              OR lower(trim(coalesce(titulo, ''))) LIKE 'demo-%'
          )
        ORDER BY chave
        LIMIT ?
        """,
        (termo, limite)
    ).fetchall()

    for identificador, titulo, texto in registros:

        if not isinstance(texto, str) or not texto.strip():
            continue

        if not isinstance(titulo, str) or not titulo.strip():
            titulo = "Conversa importada"

        memorias.append(
            Fonte(
                identificador=f"importada:{identificador}",
                origem="conversa_importada",
                titulo=titulo,
                texto=texto[:1500],
                pontuacao=0.5
            )
        )

    # 4. DOCUMENTOS RAG

    registros = conexao_documentos.execute(
        """
        SELECT
            trechos.id,
            documentos.nome,
            trechos.texto,
            trechos.pagina
        FROM trechos
        JOIN documentos
            ON trechos.documento_id = documentos.id
        WHERE instr(lower(trechos.texto), lower(?)) > 0
        ORDER BY trechos.id
        LIMIT ?
        """,
        (termo, limite)
    ).fetchall()

    for identificador, titulo, texto, pagina in registros:

        if not isinstance(texto, str) or not texto.strip():
            continue

        if not isinstance(titulo, str) or not titulo.strip():
            titulo = "Documento sem titulo"

        if type(pagina) is not int or pagina < 1:
            pagina = None

        documentos.append(
            Fonte(
                identificador=f"trecho:{identificador}",
                origem="documento",
                titulo=titulo,
                texto=texto[:1500],
                pontuacao=0.5,
                pagina=pagina
            )
        )

    # 5. REUNIR OS RESULTADOS

    return unificar_resultados(
        pergunta=termo,
        memorias=memorias,
        documentos=documentos,
        limite=limite
    )
