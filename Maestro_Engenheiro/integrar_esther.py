"""Integra /engenheiro ao esther.py com backup e patch ancorado."""
from __future__ import annotations
import argparse
import ast
import os
import tempfile
import time
from pathlib import Path

ANCHOR = "    # FASE18_3: consulta documental explícita/natural, antes das rotas anteriores."
MARKER = "    # MAESTRO_ENGENHEIRO_FASE1: comandos da equipe de engenharia."
INSERT = '''    # MAESTRO_ENGENHEIRO_FASE1: comandos da equipe de engenharia.\n    if pergunta.strip().split(maxsplit=1)[:1] and pergunta.strip().split(maxsplit=1)[0].casefold() == "/engenheiro":\n        try:\n            from Maestro_Engenheiro.interface import responder as _engenheiro_responder\n            _retorno_engenheiro = _engenheiro_responder(pergunta, MODELO, modo, cancelar_stream, ao_iniciar_stream)\n        except Exception:\n            _retorno_engenheiro = "Maestro Engenheiro indisponível; nenhuma ação fora do fluxo autorizado foi executada."\n        _verificar_cancelamento_11f(cancelar_stream)\n        return _retorno_engenheiro or "Use /engenheiro para consultar a ajuda."\n\n'''


def aplicar(target: Path | None = None, dry_run: bool = False) -> str:
    target = Path(target) if target else Path(__file__).resolve().parent.parent / "esther.py"
    target = target.absolute()
    if target.is_symlink() or not target.is_file() or target.resolve() != target:
        raise ValueError("esther.py ausente ou caminho redirecionado.")
    source = target.read_text(encoding="utf-8")
    if MARKER in source:
        return "Integração /engenheiro já está presente; nenhum arquivo alterado."
    if source.count(ANCHOR) != 1:
        raise ValueError("Ponto de integração não encontrado de forma única; arquivo preservado.")
    updated = source.replace(ANCHOR, INSERT + ANCHOR, 1)
    ast.parse(updated, filename=str(target))
    if dry_run:
        return "Pré-verificação aprovada; patch sintático válido. Nenhum arquivo alterado."
    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup = target.with_name(target.name + ".backup_maestro_engenheiro_" + stamp)
    if backup.exists():
        raise FileExistsError("Backup de destino já existe; arquivo preservado.")
    with target.open("rb") as src, backup.open("xb") as dst:
        dst.write(src.read())
        dst.flush()
        os.fsync(dst.fileno())
    os.chmod(backup, target.stat().st_mode & 0o777)
    fd, tmpname = tempfile.mkstemp(prefix=".esther_engenheiro_", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(updated)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmpname, target.stat().st_mode & 0o777)
        ast.parse(Path(tmpname).read_text(encoding="utf-8"), filename=str(target))
        os.replace(tmpname, target)
    finally:
        if os.path.exists(tmpname):
            os.unlink(tmpname)
    return "Integração aplicada. Backup: " + backup.name


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    print(aplicar(dry_run=args.dry_run))


if __name__ == "__main__":
    main()
