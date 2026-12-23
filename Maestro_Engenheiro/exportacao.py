"""Exporta para uma pasta nova os arquivos de um projeto já entregue.

Só aceita projeto com estado "entregue" (plano, auditoria e aprovação humana final).
Nunca sobrescreve, nunca executa e nunca marca arquivos como executáveis.
O banco é apenas lido.
"""
from __future__ import annotations
import hashlib
import os
import re
import shutil
import tempfile
import unicodedata
from pathlib import Path

PASTA_PADRAO = "Maestro_Projetos"
RESUMO = "LEIA_PRIMEIRO_MAESTRO.txt"


class ExportacaoRecusada(Exception):
    """Recusa com motivo que pode ser mostrado ao usuário."""


def _nome_pasta(nome: str, projeto_id: str) -> str:
    base = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9]+", "_", base).strip("_")[:50] or "projeto"
    return f"{base}_{projeto_id}"


def _destinos(artefatos: list[dict]) -> list[tuple[Path, str]]:
    saida, vistos = [], {RESUMO.casefold()}
    for a in artefatos:
        rel = Path(*Path(a["caminho_relativo"]).parts[1:])  # sem o prefixo "staging"
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in str(rel)):
            raise ExportacaoRecusada("há nome de arquivo com caractere de controle.")
        chave = str(rel).casefold()
        if chave in vistos:
            raise ExportacaoRecusada(f"há dois arquivos com o mesmo caminho: {rel}")
        vistos.add(chave)
        saida.append((rel, a["conteudo"]))
    return saida


def _gravar(caminho: Path, conteudo: str):
    dados = conteudo.encode("utf-8")
    fd = os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(dados)
    if hashlib.sha256(caminho.read_bytes()).digest() != hashlib.sha256(dados).digest():
        raise ExportacaoRecusada(f"o arquivo gravado não confere: {caminho.name}")


def _resumo(st: dict, arquivos: list[tuple[Path, str]]) -> str:
    c = st["construcao"]

    def lista(itens):
        return "\n".join("- " + x for x in itens) or "- nenhum"

    hashes = [f"{hashlib.sha256(t.encode('utf-8')).hexdigest()}  {rel}" for rel, t in arquivos]
    return (
        f"Projeto: {st['nome']} ({st['id']})\nObjetivo: {st['objetivo']}\n\n"
        "Estes arquivos foram escritos por um modelo local e aprovados por você.\n"
        "O Maestro NÃO executou nada daqui. Leia o código antes de rodar.\n\n"
        f"Dependências informadas pelo agente:\n{lista(c['dependencias'])}\n\n"
        f"Comandos propostos pelo agente (nenhum foi executado):\n{lista(c['comandos_propostos'])}\n\n"
        f"Riscos informados:\n{lista(c['riscos'])}\n\n"
        "SHA-256 dos arquivos:\n" + "\n".join(hashes) + "\n"
    )


def exportar(orch, projeto_id: str, base: str | Path | None = None) -> tuple[Path, list[Path]]:
    st = orch.estado(projeto_id)
    if st["estado"] != "entregue":
        raise ExportacaoRecusada(
            f"o projeto está em '{st['estado']}'. Só é possível exportar depois de aprovar a entrega.")
    orch._validar_artefatos(st["construcao"]["artefatos"])  # confere caminhos e hashes de novo
    arquivos = _destinos(st["construcao"]["artefatos"])
    base = Path(base) if base is not None else Path.home() / PASTA_PADRAO
    if base.is_symlink():
        raise ExportacaoRecusada("a pasta de destino é um atalho (link); exportação bloqueada.")
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix=".exportando_", dir=base))
    try:
        for rel, conteudo in arquivos:
            (temp / rel).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            _gravar(temp / rel, conteudo)
        _gravar(temp / RESUMO, _resumo(st, arquivos))
        nome = _nome_pasta(st["nome"], st["id"])
        final, n = base / nome, 2
        while os.path.lexists(final):
            final, n = base / f"{nome}_{n}", n + 1
        temp.rename(final)
    except (FileExistsError, NotADirectoryError, IsADirectoryError) as exc:
        raise ExportacaoRecusada("um caminho é arquivo e pasta ao mesmo tempo.") from exc
    finally:
        if temp.exists():
            shutil.rmtree(temp)  # só a pasta temporária criada acima
    return final, [rel for rel, _ in arquivos]
