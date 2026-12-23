"""
MAESTRO LOCAL - FASE 5.4
Adaptador experimental da ponte de memoria.

Conecta a busca unificada ao preparador de contexto.

Nao abre bancos automaticamente.
Nao modifica arquivos.
Nao utiliza internet ou Ollama.

Os testes fornecem conexoes SQLite ficticias.
"""

import sqlite3
from collections.abc import Callable

from busca_unificada_fase53 import buscar_unificada
from contexto_maestro_fase54 import preparar_contexto


def criar_consulta_sqlite(
    conexao_pessoal: sqlite3.Connection,
    conexao_importada: sqlite3.Connection,
    conexao_documentos: sqlite3.Connection
) -> Callable:
    """
    Prepara uma funcao de consulta.

    Recebe conexoes ja abertas.
    Nao cria nem modifica bancos SQLite.
    """

    def consultar(
        pergunta: str,
        *,
        limite: int = 6
    ) -> dict:

        return buscar_unificada(
            termo=pergunta,
            conexao_pessoal=conexao_pessoal,
            conexao_importada=conexao_importada,
            conexao_documentos=conexao_documentos,
            limite=limite
        )

    return consultar


def recuperar_contexto_experimental(
    pergunta: str,
    *,
    consultar: Callable | None = None,
    limite: int = 6
) -> str:
    """
    Simula o retorno da ponte de memoria do Maestro.

    Recebe uma pergunta e uma funcao de consulta.

    Retorna:
    - Contexto JSON quando encontra fontes validas.
    - String vazia quando nao encontra resultados
      ou quando ocorre uma falha recuperavel.

    Nao executa Ollama.
    Nao modifica bancos de dados.
    """

    if not isinstance(pergunta, str):
        return ""

    pergunta = pergunta.strip()

    if not pergunta or len(pergunta) > 2000:
        return ""

    if type(limite) is not int or not 1 <= limite <= 20:
        return ""

    if not callable(consultar):
        return ""

    try:

        # 1. Recuperar informacoes.
        resultado = consultar(
            pergunta,
            limite=limite
        )

        # 2. Preparar o contexto.
        contexto = preparar_contexto(
            resultado,
            limite_fontes=limite
        )

        # 3. Garantir um retorno seguro.
        if not isinstance(contexto, str):
            return ""

        return contexto

    except Exception:
        # Mantem o comportamento de fallback:
        # uma falha na recuperacao nao interrompe o chat.
        return ""