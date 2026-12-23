"""
MAESTRO LOCAL - FASE 5.4
Integracao da memoria unificada.

SEGURANCA
- Desligado por padrao.
- Nao consulta bancos ao ser importado.
- Nao modifica bancos SQLite.
- Nao utiliza internet.
- Nao altera parametros do Ollama.

A consulta real exige ativacao explicita.
"""

from contextlib import ExitStack, closing
from pathlib import Path
import sqlite3

from adaptador_ponte_fase54 import (
    criar_consulta_sqlite,
    recuperar_contexto_experimental
)


PASTA_USUARIO = Path.home()


# Caminhos dos tres bancos utilizados pela busca.
ARQUIVOS = (
    PASTA_USUARIO
    / "OneDrive/Desktop/Esther_Local/esther_memoria.sqlite3",

    PASTA_USUARIO
    / "Maestro_Experimentos/maestro_memory_v051/conversas_importadas.sqlite3",

    PASTA_USUARIO
    / "Downloads/Maestro_RAG_Documentos_Fase4B_Experimental/indice_documentos_fase4b.sqlite3"
)


def abrir_banco_somente_leitura(caminho, pilha):
    """
    Abre um SQLite existente sem permitir gravacoes.

    O modo imutavel pode ignorar alteracoes
    recentes ainda presentes no arquivo WAL.
    """

    caminho = Path(caminho)

    if not caminho.is_file():
        raise FileNotFoundError(
            f"Banco nao encontrado: {caminho.name}"
        )

    endereco = (
        caminho.resolve().as_uri()
        + "?mode=ro&immutable=1"
    )

    conexao = pilha.enter_context(
        closing(
            sqlite3.connect(
                endereco,
                uri=True,
                timeout=2
            )
        )
    )

    conexao.execute("PRAGMA query_only = ON")

    return conexao


def recuperar_contexto_unificado(
    pergunta: str,
    *,
    limite: int = 6,
    conexoes_teste=None,
    permitir_consulta_real: bool = False
) -> str:
    """
    Recupera um contexto para uso futuro pelo Maestro.

    MODOS

    1. Conexoes ficticias fornecidas:
       realiza o teste utilizando essas conexoes.

    2. Consulta real desativada:
       retorna uma string vazia.

    3. Consulta real explicitamente permitida:
       abre os tres bancos somente para leitura.

    Nao modifica bancos de dados.
    """

    if not isinstance(pergunta, str):
        return ""

    pergunta = pergunta.strip()

    if not pergunta or len(pergunta) > 2000:
        return ""

    if type(limite) is not int or not 1 <= limite <= 20:
        return ""

    # MODO EXPERIMENTAL:
    # Utiliza apenas conexoes fornecidas pelo teste.
    if conexoes_teste is not None:

        if (
            not isinstance(conexoes_teste, (tuple, list))
            or len(conexoes_teste) != 3
        ):
            return ""

        try:
            consulta = criar_consulta_sqlite(
                *conexoes_teste
            )

            return recuperar_contexto_experimental(
                pergunta,
                consultar=consulta,
                limite=limite
            )

        except Exception:
            return ""

    # PROTECAO:
    # Nao consulta nenhum banco real por padrao.
    if not permitir_consulta_real:
        return ""

    # MODO REAL:
    # Somente quando houver permissao explicita.
    try:

        with ExitStack() as pilha:

            conexoes = [
                abrir_banco_somente_leitura(
                    caminho,
                    pilha
                )
                for caminho in ARQUIVOS
            ]

            consulta = criar_consulta_sqlite(
                *conexoes
            )

            contexto = recuperar_contexto_experimental(
                pergunta,
                consultar=consulta,
                limite=limite
            )

            return contexto

    except (
        OSError,
        sqlite3.Error,
        ValueError,
        TypeError
    ):
        # Falha recuperavel:
        # nao interrompe o funcionamento do Maestro.
        return ""