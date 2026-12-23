"""Maestro Local - Fase 4B: indexacao EXPLICITA em SQLite isolado.

Nao importa o Maestro, nao abre suas memorias e nao chama Ollama.
Grava APENAS o indice experimental indicado, com autorizacao por comando.
Testes usam bancos ficticios em uma pasta temporaria.

Exemplo futuro (somente com documento autorizado):
    python -B indexador_documentos_fase4b.py --arquivo "C:\\exemplo.txt" --autorizar-indice
"""

from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import sqlite3
import sys

from extrator_documentos_fase4a import ErroExtracao, extrair_documento, _verificar_arquivo


NOME_INDICE = "documentos_maestro.sqlite3"
MARCADOR_INDICE = "MAESTRO_RAG_DOCUMENTOS_60D_V01"
PASTA_LABORATORIO = Path(__file__).resolve().parent
MAX_TRECHO = 600
SOBREPOSICAO = 80


class ErroIndice(ValueError):
    """Falha controlada; nao deve alterar outros bancos."""


@dataclass(frozen=True)
class TrechoIndexado:
    ordem: int
    localizacao: str
    pagina: int | None
    texto: str


@dataclass(frozen=True)
class ResultadoIndexacao:
    situacao: str
    arquivo: Path
    quantidade: int
    indice: Path
    avisos: tuple[str, ...]


def validar_caminho_indice(indice: str | Path) -> Path:
    """Aceita apenas o nome especifico do DB experimental, nunca outro SQLite."""
    caminho = Path(indice).expanduser()
    if caminho.is_symlink():
        raise ErroIndice("Indice por atalho simbolico nao e permitido.")
    caminho = caminho.resolve()
    if caminho.name != NOME_INDICE:
        raise ErroIndice(f"Nome de indice nao permitido. Use apenas {NOME_INDICE}.")
    if not caminho.parent.is_dir():
        raise ErroIndice("Pasta do indice inexistente; nenhuma pasta sera criada.")
    if caminho.exists() and not caminho.is_file():
        raise ErroIndice("O caminho do indice nao e um arquivo comum.")
    return caminho


def verificar_indice_existente(indice: str | Path) -> Path:
    """Verifica identidade em SOMENTE LEITURA; nao cria banco ausente."""
    caminho = validar_caminho_indice(indice)
    if not caminho.is_file():
        raise ErroIndice("Indice experimental inexistente; consulta nao criou arquivo.")
    try:
        # mode=ro: um SQLite de memoria pessoal nunca sera aberto para escrita.
        with closing(sqlite3.connect(caminho.as_uri() + "?mode=ro", uri=True)) as conexao:
            registro = conexao.execute(
                "SELECT valor FROM controle WHERE chave = ?", ("identificacao",)
            ).fetchone()
            if registro is None or registro[0] != MARCADOR_INDICE:
                raise ErroIndice("O arquivo nao e um indice de documentos da Fase 4B.")
    except sqlite3.Error as erro:
        raise ErroIndice("Indice invalido ou inacessivel; nenhuma alteracao feita.") from erro
    return caminho


def dividir_texto(texto: str) -> list[str]:
    """Partes de no maximo 600 caracteres, com ate 80 sobrepostos."""
    texto = texto.strip()
    if not texto:
        return []
    partes: list[str] = []
    inicio = 0
    while inicio < len(texto):
        fim = min(inicio + MAX_TRECHO, len(texto))
        if fim < len(texto):
            espaco = texto.rfind(" ", inicio + MAX_TRECHO // 2, fim)
            if espaco > inicio:
                fim = espaco + 1
        atual = texto[inicio:fim].strip()
        if atual:
            partes.append(atual)
        if fim == len(texto):
            break
        inicio = max(inicio + 1, fim - SOBREPOSICAO)
    return partes


def gerar_trechos(documento) -> list[TrechoIndexado]:
    trechos: list[TrechoIndexado] = []
    for parte in documento.trechos:
        encontrou = re.fullmatch(r"Pagina (\d+)", parte.localizacao)
        pagina = int(encontrou.group(1)) if encontrou else None
        for texto in dividir_texto(parte.texto):
            trechos.append(TrechoIndexado(len(trechos) + 1, parte.localizacao, pagina, texto))
    return trechos


ESQUEMA = """
CREATE TABLE controle (
    chave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);
CREATE TABLE documentos (
    id INTEGER PRIMARY KEY,
    caminho TEXT NOT NULL UNIQUE,
    nome TEXT NOT NULL,
    formato TEXT NOT NULL,
    sha256 TEXT NOT NULL
);
CREATE TABLE trechos (
    id INTEGER PRIMARY KEY,
    documento_id INTEGER NOT NULL REFERENCES documentos(id) ON DELETE CASCADE,
    ordem INTEGER NOT NULL,
    localizacao TEXT NOT NULL,
    pagina INTEGER,
    texto TEXT NOT NULL,
    UNIQUE(documento_id, ordem)
);
CREATE VIRTUAL TABLE trechos_fts USING fts5(
    texto, content='trechos', content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER trechos_ai AFTER INSERT ON trechos BEGIN
    INSERT INTO trechos_fts(rowid, texto) VALUES (new.id, new.texto);
END;
CREATE TRIGGER trechos_ad AFTER DELETE ON trechos BEGIN
    INSERT INTO trechos_fts(trechos_fts, rowid, texto)
    VALUES ('delete', old.id, old.texto);
END;
CREATE TRIGGER trechos_au AFTER UPDATE ON trechos BEGIN
    INSERT INTO trechos_fts(trechos_fts, rowid, texto)
    VALUES ('delete', old.id, old.texto);
    INSERT INTO trechos_fts(rowid, texto) VALUES (new.id, new.texto);
END;
INSERT INTO controle(chave, valor)
VALUES ('identificacao', 'MAESTRO_RAG_DOCUMENTOS_60D_V01');
"""


def indexar_documento(
    arquivo: str | Path, *,
    indice: str | Path | None = None,
    autorizar_gravacao: bool = False,
) -> ResultadoIndexacao:
    """Escreve apenas no SQLite Fase 4B indicado, se explicitamente permitido."""
    if not autorizar_gravacao:
        raise ErroIndice("Indexacao bloqueada: faltou autorizacao explicita.")
    caminho_indice = validar_caminho_indice(indice or PASTA_LABORATORIO / NOME_INDICE)
    ja_existia = caminho_indice.exists()
    if ja_existia:
        verificar_indice_existente(caminho_indice)

    try:
        origem = _verificar_arquivo(arquivo)
        conteudo_hash = hashlib.sha256(origem.read_bytes()).hexdigest()
        if ja_existia:
            with closing(sqlite3.connect(caminho_indice.as_uri() + "?mode=ro", uri=True)) as leitura:
                anterior = leitura.execute("SELECT id, sha256 FROM documentos WHERE caminho=?", (str(origem),)).fetchone()
                if anterior and anterior[1] == conteudo_hash:
                    quantidade = leitura.execute("SELECT COUNT(*) FROM trechos WHERE documento_id=?", (anterior[0],)).fetchone()[0]
                    return ResultadoIndexacao("inalterado", origem, quantidade, caminho_indice, ("Conteudo identico; extracao dispensada. Avisos da importacao anterior nao sao repetidos.",))
        documento = extrair_documento(origem)
        if hashlib.sha256(origem.read_bytes()).hexdigest() != conteudo_hash:
            raise ErroIndice("Documento mudou durante a leitura; tente novamente.")
    except OSError as erro:
        raise ErroIndice(f"Nao foi possivel ler o arquivo escolhido: {erro}") from erro

    try:
        with closing(sqlite3.connect(str(caminho_indice))) as conexao:
            conexao.execute("PRAGMA foreign_keys=ON")
            if not ja_existia:
                conexao.executescript(ESQUEMA)
            with conexao:
                anterior = conexao.execute(
                    "SELECT id, sha256 FROM documentos WHERE caminho = ?",
                    (str(documento.arquivo),),
                ).fetchone()
                if anterior and anterior[1] == conteudo_hash:
                    quantidade = conexao.execute(
                        "SELECT COUNT(*) FROM trechos WHERE documento_id = ?", (anterior[0],)
                    ).fetchone()[0]
                    return ResultadoIndexacao(
                        "inalterado", documento.arquivo, quantidade,
                        caminho_indice, documento.avisos,
                    )

                partes = gerar_trechos(documento)
                if not partes:
                    raise ErroIndice("Documento sem trechos indexaveis.")

                if anterior:
                    documento_id = anterior[0]
                    # Remove SOMENTE os registros antigos deste documento no
                    # indice experimental, mantendo o arquivo original intacto.
                    conexao.execute("DELETE FROM trechos WHERE documento_id = ?", (documento_id,))
                    conexao.execute(
                        "UPDATE documentos SET nome=?, formato=?, sha256=? WHERE id=?",
                        (documento.arquivo.name, documento.formato, conteudo_hash, documento_id),
                    )
                    situacao = "atualizado"
                else:
                    cursor = conexao.execute(
                        "INSERT INTO documentos(caminho, nome, formato, sha256) VALUES(?,?,?,?)",
                        (str(documento.arquivo), documento.arquivo.name, documento.formato, conteudo_hash),
                    )
                    documento_id = cursor.lastrowid
                    situacao = "novo"

                conexao.executemany(
                    "INSERT INTO trechos(documento_id, ordem, localizacao, pagina, texto) "
                    "VALUES (?, ?, ?, ?, ?)",
                    [(documento_id, p.ordem, p.localizacao, p.pagina, p.texto) for p in partes],
                )
                return ResultadoIndexacao(
                    situacao, documento.arquivo, len(partes), caminho_indice, documento.avisos,
                )
    except sqlite3.Error as erro:
        raise ErroIndice(f"Falha no indice experimental: {type(erro).__name__}.") from erro


def principal(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fase 4B: indexacao experimental AUTORIZADA.")
    parser.add_argument("--arquivo", required=True, help="documento escolhido pelo usuario")
    parser.add_argument(
        "--indice", type=Path, default=PASTA_LABORATORIO / NOME_INDICE,
        help="indice experimental (nome fixo; nunca o banco do Maestro)",
    )
    parser.add_argument(
        "--autorizar-indice", action="store_true",
        help="necessario para permitir a gravacao de trechos no indice isolado",
    )
    args = parser.parse_args(argv)
    print("MAESTRO - FASE 4B | INDICE ISOLADO DE DOCUMENTOS")
    print("Nao altera documentos originais ou memorias do Maestro.")
    try:
        resultado = indexar_documento(
            args.arquivo, indice=args.indice, autorizar_gravacao=args.autorizar_indice,
        )
    except (ErroIndice, ErroExtracao) as erro:
        print(f"[ATENCAO] {erro}")
        return 1
    print(f"[OK] Documento: {resultado.arquivo.name}")
    print(f"[OK] Situacao: {resultado.situacao}")
    print(f"[OK] Trechos no indice: {resultado.quantidade}")
    print(f"[OK] Banco experimental: {resultado.indice}")
    for aviso in resultado.avisos:
        print(f"[ATENCAO] {aviso}")
    print("Fim: somente o indice experimental foi utilizado.")
    return 0


if __name__ == "__main__":
    sys.exit(principal())
