"""Migração explícita do banco do Maestro Engenheiro: versão 1 -> versão 2.

Regras:
- só roda com confirmação literal;
- recusa bancos pessoais e bancos que contenham o projeto protegido;
- faz backup consistente (API de backup do SQLite) e verifica o backup antes;
- migra numa única transação; em erro, nada muda;
- reversão (v2 -> v1) também faz backup antes.
"""
from __future__ import annotations
import argparse
import sqlite3
import time
from pathlib import Path

from .orquestrador import APP_ID, SQL_V2, OBJETOS_V2

BANCOS_PROTEGIDOS = {
    "esther_memoria.sqlite3",
    "maestro_chats_11c.sqlite3",
    "maestro_avaliacoes_11i.sqlite3",
    "conversas_importadas.sqlite3",
    "engenheiro.sqlite3",  # banco principal do Maestro Engenheiro (projeto 5554cc4bfbac)
}
PROJETOS_PROTEGIDOS = {"5554cc4bfbac"}
TABELAS_V1 = ("projetos", "eventos", "skills")


def frase_migrar(db: Path) -> str:
    return f"MIGRAR {Path(db).name} PARA V2"


def frase_reverter(db: Path) -> str:
    return f"REVERTER {Path(db).name} PARA V1"


def _caminho_seguro(db) -> Path:
    p = Path(db).absolute()
    if p.is_symlink() or not p.is_file() or p.resolve() != p:
        raise ValueError("Banco ausente ou caminho redirecionado.")
    if p.name in BANCOS_PROTEGIDOS:
        raise PermissionError("Banco protegido: a migração só é permitida no banco de testes.")
    return p


def _ro(p: Path):
    return sqlite3.connect(p.as_uri() + "?mode=ro", uri=True, timeout=2)


def inspecionar(db) -> dict:
    p = Path(db).absolute()
    c = _ro(p)
    try:
        info = {
            "caminho": str(p),
            "application_id": c.execute("PRAGMA application_id").fetchone()[0],
            "user_version": c.execute("PRAGMA user_version").fetchone()[0],
            "integridade": c.execute("PRAGMA integrity_check").fetchone()[0],
            "objetos": sorted(c.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()),
        }
        contagens = {}
        for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall():
            contagens[t] = c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        info["contagens"] = contagens
        return info
    finally:
        c.close()


def _assinatura(p: Path) -> list[str]:
    c = _ro(p)
    try:
        return list(c.iterdump())
    finally:
        c.close()


def _backup(p: Path, pasta: Path, rotulo: str) -> Path:
    pasta = Path(pasta).absolute()
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f"{p.stem}_{rotulo}_{time.strftime('%Y%m%d_%H%M%S')}.sqlite3"
    if destino.exists():
        raise FileExistsError("Backup de destino já existe: " + destino.name)
    src = _ro(p)
    dst = sqlite3.connect(str(destino))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    # Verificação do backup: integridade e conteúdo idêntico ao original.
    b = _ro(destino)
    try:
        if b.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("Backup com integridade inválida.")
    finally:
        b.close()
    if _assinatura(destino) != _assinatura(p):
        raise ValueError("Backup diverge do original.")
    return destino


def _verificar_origem(p: Path, versao_esperada: int):
    info = inspecionar(p)
    if info["application_id"] != APP_ID:
        raise ValueError("Banco não pertence ao Maestro Engenheiro.")
    if info["user_version"] != versao_esperada:
        raise ValueError(f"Banco está na versão {info['user_version']}, esperado {versao_esperada}.")
    if info["integridade"] != "ok":
        raise ValueError("Integridade do banco inválida.")
    c = _ro(p)
    try:
        ids = {r[0] for r in c.execute("SELECT id FROM projetos")}
    finally:
        c.close()
    if ids & PROJETOS_PROTEGIDOS:
        raise PermissionError("Banco contém projeto protegido; migração recusada.")
    return info


def migrar_v1_para_v2(db, pasta_backups, confirmacao: str) -> dict:
    p = _caminho_seguro(db)
    if confirmacao != frase_migrar(p):
        raise PermissionError("Confirmação literal ausente: " + frase_migrar(p))
    antes = _verificar_origem(p, 1)
    backup = _backup(p, pasta_backups, "pre_migracao_v2")
    c = sqlite3.connect(str(p), timeout=3, isolation_level=None)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            if c.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("Versão mudou durante a migração.")
            for sql in SQL_V2:
                c.execute(sql)
            c.execute("PRAGMA user_version=2")
            objetos = set(c.execute("SELECT type,name FROM sqlite_master WHERE name LIKE '%execucoes%'").fetchall())
            if objetos != OBJETOS_V2:
                raise ValueError("Estrutura v2 incompleta após migração.")
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    depois = inspecionar(p)
    if depois["integridade"] != "ok" or depois["user_version"] != 2:
        raise ValueError("Verificação pós-migração falhou. Restaure o backup: " + str(backup))
    for t in TABELAS_V1:
        if depois["contagens"].get(t) != antes["contagens"].get(t):
            raise ValueError("Contagem divergente após migração na tabela " + t)
    return {"backup": str(backup), "antes": antes, "depois": depois}


def reverter_v2_para_v1(db, pasta_backups, confirmacao: str, descartar_execucoes: bool = False) -> dict:
    p = _caminho_seguro(db)
    if confirmacao != frase_reverter(p):
        raise PermissionError("Confirmação literal ausente: " + frase_reverter(p))
    antes = _verificar_origem(p, 2)
    if antes["contagens"].get("execucoes_agentes", 0) and not descartar_execucoes:
        raise PermissionError("Há execuções registradas; use descartar_execucoes (o backup as preserva).")
    backup = _backup(p, pasta_backups, "pre_reversao_v1")
    c = sqlite3.connect(str(p), timeout=3, isolation_level=None)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            for tipo, nome in sorted(OBJETOS_V2, key=lambda x: {"trigger": 0, "index": 1, "table": 2}[x[0]]):
                c.execute(f'DROP {tipo.upper()} "{nome}"')
            c.execute("PRAGMA user_version=1")
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    depois = inspecionar(p)
    if depois["integridade"] != "ok" or depois["user_version"] != 1:
        raise ValueError("Verificação pós-reversão falhou. Restaure o backup: " + str(backup))
    return {"backup": str(backup), "antes": antes, "depois": depois}


def main():
    ap = argparse.ArgumentParser(description="Migração do banco de testes do Maestro Engenheiro")
    ap.add_argument("acao", choices=("status", "migrar", "reverter"))
    ap.add_argument("--db", required=True)
    ap.add_argument("--backups", help="Pasta de backups (padrão: <pasta do banco>/backups)")
    ap.add_argument("--confirmar", default="")
    ap.add_argument("--descartar-execucoes", action="store_true")
    a = ap.parse_args()
    db = Path(a.db).expanduser()
    pasta = Path(a.backups).expanduser() if a.backups else db.parent / "backups"
    if a.acao == "status":
        info = inspecionar(db)
        print(f"Banco: {info['caminho']}")
        print(f"application_id={info['application_id']} user_version={info['user_version']} integridade={info['integridade']}")
        print("Contagens:", info["contagens"])
        return
    if a.acao == "migrar":
        r = migrar_v1_para_v2(db, pasta, a.confirmar)
    else:
        r = reverter_v2_para_v1(db, pasta, a.confirmar, a.descartar_execucoes)
    print("Concluído. Backup verificado:", r["backup"])
    print("Versão agora:", r["depois"]["user_version"], "| Contagens:", r["depois"]["contagens"])


if __name__ == "__main__":
    main()
