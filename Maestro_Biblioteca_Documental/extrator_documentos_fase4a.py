"""Maestro Local - Fase 4A: leitura isolada de documentos, sem escrita.

Uso no terminal do PyCharm (na pasta deste arquivo):
    python -B extrator_documentos_fase4a.py --arquivo "C:\\caminho\\apostila.pdf"

Este modulo nao altera documentos, nao cria indices ou bancos, nao chama
Ollama, nao utiliza rede e nao importa qualquer codigo do Maestro principal.
TXT e MD usam apenas Python. PDF e DOCX exigem bibliotecas ja instaladas.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import sys
from zipfile import BadZipFile, ZipFile


FORMATOS = frozenset({".txt", ".md", ".pdf", ".docx"})
LIMITE_ARQUIVO_BYTES = 10 * 1024 * 1024
LIMITE_PAGINAS_PDF = 100
LIMITE_CARACTERES = 200_000
LIMITE_DOCX_DESCOMPACTADO = 40 * 1024 * 1024
LIMITE_ENTRADAS_DOCX = 1000


class ErroExtracao(ValueError):
    """Falha explicavel na leitura de um documento selecionado."""


@dataclass(frozen=True)
class Trecho:
    localizacao: str
    texto: str


@dataclass(frozen=True)
class ResultadoExtracao:
    arquivo: Path
    formato: str
    trechos: tuple[Trecho, ...]
    avisos: tuple[str, ...] = ()

    @property
    def total_caracteres(self) -> int:
        return sum(len(item.texto) for item in self.trechos)


def _verificar_arquivo(caminho: str | Path) -> Path:
    original = Path(caminho).expanduser()
    if original.is_symlink():
        raise ErroExtracao("Atalho simbolico nao permitido; selecione o arquivo original.")
    try:
        arquivo = original.resolve(strict=True)
        if not arquivo.is_file():
            raise ErroExtracao("O caminho informado nao e um arquivo.")
        if arquivo.suffix.lower() not in FORMATOS:
            raise ErroExtracao("Formato nao aceito. Use TXT, MD, PDF ou DOCX.")
        tamanho = arquivo.stat().st_size
    except (OSError, RuntimeError) as erro:
        raise ErroExtracao(f"Nao foi possivel acessar o arquivo: {erro}") from erro
    if tamanho == 0:
        raise ErroExtracao("O arquivo esta vazio.")
    if tamanho > LIMITE_ARQUIVO_BYTES:
        raise ErroExtracao("Arquivo maior que 10 MiB; limite de seguranca da Fase 4A.")
    return arquivo


def _texto_limpo(texto: str) -> str:
    return texto.replace("\r\n", "\n").replace("\r", "\n").strip()


def _ler_texto(arquivo: Path) -> tuple[list[Trecho], list[str]]:
    dados = arquivo.read_bytes()
    avisos: list[str] = []
    try:
        conteudo = dados.decode("utf-8-sig")
    except UnicodeDecodeError:
        # Arquivos de texto antigos do Windows podem estar em Windows-1252.
        try:
            conteudo = dados.decode("cp1252")
        except UnicodeDecodeError as erro:
            raise ErroExtracao("Codificacao de texto nao reconhecida.") from erro
        avisos.append("Texto lido como Windows-1252, nao UTF-8.")
    if "\x00" in conteudo:
        raise ErroExtracao("O arquivo parece binario, nao um texto simples.")
    return [Trecho("Documento completo", _texto_limpo(conteudo))], avisos


def _ler_pdf(arquivo: Path) -> tuple[list[Trecho], list[str]]:
    try:
        from pypdf import PdfReader
    except ImportError as erro:
        raise ErroExtracao(
            "PDF precisa da biblioteca opcional 'pypdf'. Nada foi instalado."
        ) from erro

    try:
        leitor = PdfReader(str(arquivo), strict=False)
        if leitor.is_encrypted:
            raise ErroExtracao("PDF protegido por senha nao sera aberto nesta fase.")
        paginas = len(leitor.pages)
        avisos = []
        if paginas > LIMITE_PAGINAS_PDF:
            avisos.append("Apenas as primeiras 100 paginas foram examinadas.")
        trechos: list[Trecho] = []
        for indice in range(min(paginas, LIMITE_PAGINAS_PDF)):
            texto = _texto_limpo(leitor.pages[indice].extract_text() or "")
            if texto:
                trechos.append(Trecho(f"Pagina {indice + 1}", texto))
    except ErroExtracao:
        raise
    except Exception as erro:
        raise ErroExtracao(f"Falha na leitura do PDF: {type(erro).__name__}.") from erro
    if not trechos:
        raise ErroExtracao(
            "Nenhum texto selecionavel no PDF. Se for digitalizado, exigira OCR futuro."
        )
    return trechos, avisos


def _verificar_docx_zip(arquivo: Path) -> None:
    """Barreira basica contra DOCX malformado ou extremamente comprimido."""
    try:
        with ZipFile(arquivo) as pacote:
            entradas = pacote.infolist()
            if len(entradas) > LIMITE_ENTRADAS_DOCX:
                raise ErroExtracao("DOCX com entradas demais; leitura recusada.")
            if sum(item.file_size for item in entradas) > LIMITE_DOCX_DESCOMPACTADO:
                raise ErroExtracao("DOCX expandido muito grande; leitura recusada.")
            for item in entradas:
                if item.file_size > 1_000_000 and item.file_size > 250 * max(1, item.compress_size):
                    raise ErroExtracao("DOCX suspeito de compactacao excessiva.")
    except BadZipFile as erro:
        raise ErroExtracao("DOCX nao e um arquivo Word valido.") from erro


def _ler_docx(arquivo: Path) -> tuple[list[Trecho], list[str]]:
    _verificar_docx_zip(arquivo)
    try:
        from docx import Document
    except ImportError as erro:
        raise ErroExtracao(
            "Word precisa da biblioteca opcional 'python-docx'. Nada foi instalado."
        ) from erro

    try:
        documento = Document(str(arquivo))
        # Em versoes anteriores da biblioteca, a ordem entre tabelas e
        # paragrafos nao pode ser garantida usando somente estas colecoes.
        ordenacao_aproximada = not hasattr(documento, "iter_inner_content")
        blocos = (
            documento.iter_inner_content()
            if not ordenacao_aproximada
            else iter([*documento.paragraphs, *documento.tables])
        )
        trechos: list[Trecho] = []
        paragrafos = 0
        tabelas = 0
        for bloco in blocos:
            if hasattr(bloco, "rows"):
                tabelas += 1
                for numero_linha, linha in enumerate(bloco.rows, start=1):
                    texto = _texto_limpo(" | ".join(celula.text for celula in linha.cells))
                    if texto:
                        trechos.append(Trecho(f"Tabela {tabelas}, linha {numero_linha}", texto))
            else:
                paragrafos += 1
                texto = _texto_limpo(bloco.text)
                if texto:
                    trechos.append(Trecho(f"Paragrafo {paragrafos}", texto))
    except Exception as erro:
        raise ErroExtracao(f"Falha na leitura do Word: {type(erro).__name__}.") from erro
    avisos = ["Versao antiga do python-docx: ordem de paragrafos e tabelas aproximada."] if ordenacao_aproximada else []
    return trechos, avisos


def extrair_documento(caminho: str | Path) -> ResultadoExtracao:
    """Extrai texto em memoria, sem criar arquivos, indices ou consultas externas."""
    arquivo = _verificar_arquivo(caminho)
    formato = arquivo.suffix.lower()
    try:
        if formato in (".txt", ".md"):
            trechos, avisos = _ler_texto(arquivo)
        elif formato == ".pdf":
            trechos, avisos = _ler_pdf(arquivo)
        else:
            trechos, avisos = _ler_docx(arquivo)
    except OSError as erro:
        raise ErroExtracao(f"Falha de leitura: {erro}") from erro

    if not trechos or not any(t.texto for t in trechos):
        raise ErroExtracao("Nao foi encontrado texto aproveitavel no arquivo.")

    # A fase 4A limita a memoria utilizada por extracoes acidentais extensas.
    limitados: list[Trecho] = []
    restante = LIMITE_CARACTERES
    for trecho in trechos:
        if restante <= 0:
            break
        texto = trecho.texto[:restante]
        if texto:
            limitados.append(Trecho(trecho.localizacao, texto))
            restante -= len(texto)
    if sum(len(t.texto) for t in trechos) > LIMITE_CARACTERES:
        avisos.append("Texto limitado a 200 mil caracteres nesta fase.")
    return ResultadoExtracao(arquivo, formato.lstrip("."), tuple(limitados), tuple(avisos))


def principal(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Maestro Fase 4A: leitura isolada, sem escrita.")
    parser.add_argument("--arquivo", required=True, help="arquivo escolhido por voce")
    parser.add_argument(
        "--mostrar-trechos", action="store_true",
        help="mostra no terminal ate dois pequenos trechos do documento",
    )
    opcoes = parser.parse_args(argv)

    print("MAESTRO LOCAL - FASE 4A | SOMENTE LEITURA")
    print("Nenhum indice, banco, memoria ou arquivo do Maestro sera alterado.")
    try:
        resultado = extrair_documento(opcoes.arquivo)
    except ErroExtracao as erro:
        print(f"[ATENCAO] {erro}")
        return 1

    print(f"[OK] Arquivo: {resultado.arquivo}")
    print(f"[OK] Formato: {resultado.formato.upper()}")
    print(f"[OK] Partes lidas: {len(resultado.trechos)}")
    print(f"[OK] Caracteres extraidos: {resultado.total_caracteres}")
    for aviso in resultado.avisos:
        print(f"[ATENCAO] {aviso}")
    if opcoes.mostrar_trechos:
        for trecho in resultado.trechos[:2]:
            previa = " ".join(trecho.texto.split())[:180]
            print(f"  {trecho.localizacao}: {previa}")
    print("Fim: nenhuma gravacao foi feita.")
    return 0


if __name__ == "__main__":
    sys.exit(principal())
