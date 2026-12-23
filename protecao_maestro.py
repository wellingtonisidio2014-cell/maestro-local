#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Backup e conferencia do Maestro Local (Python padrao, sem dependencias extras).

Nunca altera o projeto original. O comando 'recuperar' extrai para uma nova
pasta e NAO substitui a instalacao em uso. Para restaurar o projeto em uso,
obtenha primeiro autorizacao especifica do proprietario.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

FORMATO = "maestro-local-backup-v1"
MANIFESTO = "MANIFESTO_MAESTRO.json"
EXCLUIR_PASTAS = {
    ".venv", "venv", "__pycache__", ".git", ".idea", ".pytest_cache",
    ".mypy_cache", "node_modules", "Maestro_Backups",
    # 22/12/2026: modelo Whisper (464 MB) fica fora do backup; pode ser baixado de novo
    # (Systran/faster-whisper-small) e quase triplicaria cada ZIP.
    "faster-whisper-small",
}
EXTENSOES_BANCO = {".sqlite", ".sqlite3", ".db", ".db3"}
EXTENSOES_TRANSITORIAS = ("-wal", "-shm", "-journal")
TAMANHO_BLOCO = 1024 * 1024


def sha256_arquivo(arquivo: Path) -> str:
    digest = hashlib.sha256()
    with arquivo.open("rb") as origem:
        for bloco in iter(lambda: origem.read(TAMANHO_BLOCO), b""):
            digest.update(bloco)
    return digest.hexdigest()


def caminhos_do_projeto(projeto: Path):
    for pasta, subpastas, arquivos in os.walk(projeto, topdown=True, followlinks=False):
        subpastas[:] = sorted(
            nome for nome in subpastas
            if nome not in EXCLUIR_PASTAS
            and not (Path(pasta) / nome).is_symlink()
        )
        for nome in sorted(arquivos):
            arquivo = Path(pasta) / nome
            if arquivo.is_symlink() or nome.endswith(EXTENSOES_TRANSITORIAS):
                continue
            if arquivo.is_file():
                yield arquivo


def adicionar_arquivo(zip_saida: zipfile.ZipFile, origem: Path, nome_interno: str):
    """Inclui arquivo e calcula hash ao mesmo tempo, detectando escrita concorrente."""
    inicial = origem.stat()
    sha = hashlib.sha256()
    tamanho = 0
    with origem.open("rb") as leitura, zip_saida.open(nome_interno, "w") as destino:
        while bloco := leitura.read(TAMANHO_BLOCO):
            destino.write(bloco)
            sha.update(bloco)
            tamanho += len(bloco)
    final = origem.stat()
    if (inicial.st_size, inicial.st_mtime_ns) != (final.st_size, final.st_mtime_ns):
        raise RuntimeError(f"O arquivo mudou durante o backup: {origem.name}. Feche o Maestro e tente novamente.")
    return {"caminho": nome_interno, "tamanho": tamanho, "sha256": sha.hexdigest()}


def copiar_sqlite_consistente(origem: Path, destino: Path):
    """Abre o banco de origem somente para leitura e produz um snapshot SQLite."""
    conexao_origem = sqlite3.connect(origem.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    try:
        conexao_origem.execute("PRAGMA query_only=ON")
        conexao_destino = sqlite3.connect(str(destino))
        try:
            conexao_origem.backup(conexao_destino)
            verificacao = conexao_destino.execute("PRAGMA quick_check(1)").fetchone()
            if not verificacao or verificacao[0] != "ok":
                raise RuntimeError(f"O banco {origem.name} nao passou na verificacao de integridade.")
        finally:
            conexao_destino.close()
    finally:
        conexao_origem.close()


def verificar(arquivo_zip: Path, silencioso: bool = False) -> dict:
    """Confere estrutura e SHA256 de cada arquivo do backup, sem extrair nada."""
    with zipfile.ZipFile(arquivo_zip, "r") as arquivo:
        membros = arquivo.namelist()
        if len(membros) != len(set(membros)) or MANIFESTO not in membros:
            raise RuntimeError("Backup sem manifesto ou com nomes duplicados.")
        manifesto = json.loads(arquivo.read(MANIFESTO).decode("utf-8"))
        if manifesto.get("formato") != FORMATO:
            raise RuntimeError("Formato de backup desconhecido.")
        itens = manifesto.get("arquivos")
        if not isinstance(itens, list) or not itens:
            raise RuntimeError("Manifesto sem arquivos.")
        esperados = set()
        for item in itens:
            nome = item["caminho"]
            nome_puro = PurePosixPath(nome)
            if (nome_puro.is_absolute() or ".." in nome_puro.parts
                    or "\\" in nome or ":" in nome or nome == MANIFESTO):
                raise RuntimeError(f"Caminho nao permitido no backup: {nome}")
            if nome in esperados or nome not in membros:
                raise RuntimeError(f"Arquivo duplicado ou ausente: {nome}")
            esperados.add(nome)
            sha = hashlib.sha256()
            tamanho = 0
            with arquivo.open(nome) as entrada:
                while bloco := entrada.read(TAMANHO_BLOCO):
                    sha.update(bloco)
                    tamanho += len(bloco)
            if sha.hexdigest() != item["sha256"] or tamanho != item["tamanho"]:
                raise RuntimeError(f"Arquivo com conteudo divergente: {nome}")
        if set(membros) != esperados | {MANIFESTO}:
            raise RuntimeError("Existem arquivos no ZIP nao descritos no manifesto.")
    if not silencioso:
        print(f"[OK] Backup integro: {arquivo_zip}")
        print(f"[OK] {len(itens)} arquivos conferidos com SHA-256.")
        print("Nenhum arquivo do Maestro foi modificado.")
    return manifesto


def criar_backup(projeto: Path, pasta_backups: Path) -> Path:
    projeto = projeto.resolve()
    pasta_backups = pasta_backups.resolve()
    if not projeto.is_dir():
        raise RuntimeError(f"Pasta do projeto nao encontrada: {projeto}")
    if pasta_backups == projeto or projeto in pasta_backups.parents:
        raise RuntimeError("O destino do backup deve ficar FORA da pasta do projeto.")
    arquivos = list(caminhos_do_projeto(projeto))
    bancos = [item for item in arquivos if item.suffix.lower() in EXTENSOES_BANCO]
    if not bancos:
        raise RuntimeError(
            "Nenhum banco SQLite (.sqlite3/.sqlite/.db) encontrado. "
            "Pare para conferir a pasta antes de fazer um backup incompleto."
        )
    # Backup e' uma operacao explicitamente solicitada: cria SOMENTE pasta de destino e ZIP.
    pasta_backups.mkdir(parents=True, exist_ok=True)
    marcador = datetime.now().strftime("%Y%m%d_%H%M%S")
    destino = pasta_backups / f"Maestro_Referencia_{marcador}.zip"
    indice = 1
    while destino.exists():
        destino = pasta_backups / f"Maestro_Referencia_{marcador}_{indice:02d}.zip"
        indice += 1
    parcial = destino.with_suffix(".zip.parcial")
    registro = []
    try:
        with tempfile.TemporaryDirectory(prefix="maestro_backup_") as temp:
            with zipfile.ZipFile(parcial, mode="w", compression=zipfile.ZIP_DEFLATED,
                                 compresslevel=6, allowZip64=True) as zip_saida:
                for arquivo in arquivos:
                    nome_relativo = arquivo.relative_to(projeto).as_posix()
                    origem_para_zip = arquivo
                    if arquivo in bancos:
                        snapshot = Path(temp) / f"banco_{len(registro)}.sqlite3"
                        copiar_sqlite_consistente(arquivo, snapshot)
                        origem_para_zip = snapshot
                    registro.append(adicionar_arquivo(zip_saida, origem_para_zip, nome_relativo))
                manifesto = {
                    "formato": FORMATO,
                    "data_criacao": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "nome_pasta_original": projeto.name,
                    "arquivos": registro,
                    "bancos_sqlite": [item.relative_to(projeto).as_posix() for item in bancos],
                    "observacao": "Ollama e ambientes virtuais ficam fora do ZIP. Contem dados privados."
                }
                zip_saida.writestr(MANIFESTO, json.dumps(manifesto, ensure_ascii=False, indent=2))
        verificar(parcial, silencioso=True)
        os.replace(parcial, destino)
    finally:
        if parcial.exists():
            parcial.unlink()
    print(f"[OK] BACKUP VERIFICADO: {destino}")
    print(f"[OK] {len(registro)} arquivos, incluindo {len(bancos)} banco(s) SQLite consistente(s).")
    print("[OK] Nenhum arquivo original foi modificado.")
    print("ATENCAO: Este ZIP contem memoria e possivelmente credenciais. Nao compartilhe publicamente.")
    print("NOTA: modelos gerenciados pelo Ollama, .venv, caches e o modelo Whisper (modelos/faster-whisper-small) nao foram incluidos.")
    return destino


def preparar_recuperacao(arquivo_zip: Path, destino: Path):
    """Extrai em diretório NOVO; nunca modifica a instalacao em uso."""
    verificar(arquivo_zip, silencioso=True)
    destino = destino.resolve()
    if destino.exists():
        raise RuntimeError("Destino ja existe. Escolha uma pasta NOVA para evitar sobrescrita.")
    destino.mkdir(parents=True)
    try:
        with zipfile.ZipFile(arquivo_zip, "r") as entrada:
            for item in entrada.infolist():
                nome = item.filename
                # A funcao verificar() rejeita traversal e nomes fora do manifesto.
                if nome == MANIFESTO:
                    continue
                saida = destino / Path(*PurePosixPath(nome).parts)
                saida.parent.mkdir(parents=True, exist_ok=True)
                with entrada.open(item) as origem, saida.open("xb") as arquivo:
                    shutil.copyfileobj(origem, arquivo, length=TAMANHO_BLOCO)
        print(f"[OK] Arquivos recuperados em uma pasta separada: {destino}")
        print("O Maestro em uso NAO foi modificado.")
        print("Nao substitua arquivos do projeto atual sem nova autorizacao.")
    except Exception:
        # Nao excluir arquivos parcialmente extraidos automaticamente: evitar dano imprevisto.
        print(f"[ATENCAO] Extracao interrompida. Confira a pasta separada: {destino}")
        raise


def executar():
    pasta_padrao = Path(__file__).resolve().parent
    backups_padrao = Path.home() / "Maestro_Backups"
    parser = argparse.ArgumentParser(
        description="Protecao de dados do Maestro: backup, verificacao e extracao isolada."
    )
    operacao = parser.add_subparsers(dest="acao", required=True)
    novo = operacao.add_parser("backup", help="cria ZIP fora do projeto sem alterar originais")
    novo.add_argument("--projeto", type=Path, default=pasta_padrao)
    novo.add_argument("--destino", type=Path, default=backups_padrao)
    confere = operacao.add_parser("verificar", help="verifica hash de um ZIP existente")
    confere.add_argument("zip", type=Path)
    extrair = operacao.add_parser("preparar-recuperacao", help="extrai em pasta NOVA; nao restaura projeto em uso")
    extrair.add_argument("zip", type=Path)
    extrair.add_argument("--destino", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.acao == "backup":
            criar_backup(args.projeto, args.destino)
        elif args.acao == "verificar":
            verificar(args.zip)
        elif args.acao == "preparar-recuperacao":
            preparar_recuperacao(args.zip, args.destino)
    except (OSError, ValueError, sqlite3.Error, zipfile.BadZipFile, RuntimeError, KeyError, json.JSONDecodeError) as erro:
        print(f"[ERRO] {erro}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(executar())
