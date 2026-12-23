"""Instala e testa a voz brasileira Faber SEM modificar o Maestro em uso.

Uso no terminal do PyCharm, dentro desta pasta de teste:
    python instalar_voz_masculina.py

Cria um ambiente Python separado, baixa a voz pelo IPv4 e executa um teste.
Depois da primeira instalação, o teste de voz funciona sem internet.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import venv
from pathlib import Path


BASE = Path(__file__).resolve().parent
AMBIENTE = BASE / ".venv_voz_faber"
PASTA_MODELO = BASE / "modelos" / "maestro"
MODELO = "pt_BR-faber-medium.onnx"
CONFIG = MODELO + ".json"

# Revisão fixa: o arquivo 'main' foi atualizado e não corresponde ao hash antigo.
REVISAO = "2f358b6a560e3a913ebf509b2f3344f20b367f94"
BASE_URL = (
    "https://huggingface.co/rhasspy/piper-voices/resolve/"
    f"{REVISAO}/pt/pt_BR/faber/medium/"
)
SHA256_MODELO = "75e913eb463db0b6ac7ddf68d3e4c9ac19ace36dc3b710a81039b448352b8ffc"
VERSAO_PIPER = "1.8.0"


def hash_arquivo(caminho: Path) -> str:
    digesto = hashlib.sha256()
    with caminho.open("rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1024 * 1024), b""):
            digesto.update(bloco)
    return digesto.hexdigest()


def config_valida(caminho: Path) -> bool:
    try:
        conteudo = json.loads(caminho.read_text(encoding="utf-8"))
        return (
            isinstance(conteudo, dict)
            and isinstance(conteudo.get("audio"), dict)
            and isinstance(conteudo.get("phoneme_id_map"), dict)
            and conteudo.get("espeak", {}).get("voice") == "pt-br"
        )
    except (OSError, ValueError, AttributeError):
        return False


def baixar(nome: str, sha256: str | None = None) -> None:
    destino = PASTA_MODELO / nome
    if destino.is_file():
        valido = hash_arquivo(destino) == sha256 if sha256 else config_valida(destino)
        if valido:
            print(f"Arquivo ja verificado: {nome}")
            return

    curl = shutil.which("curl.exe")
    if not curl:
        raise RuntimeError("curl.exe nao foi encontrado. Este instalador requer Windows 11.")

    parcial = destino.with_name(nome + ".parcial")
    try:
        print(f"Baixando {nome} pelo IPv4...", flush=True)
        subprocess.run(
            [
                curl, "-4", "-fL", "--retry", "3",
                "--connect-timeout", "20", "--max-time", "600",
                "-o", str(parcial), BASE_URL + nome,
            ],
            check=True,
            timeout=660,
        )
        if sha256 and hash_arquivo(parcial) != sha256:
            raise RuntimeError(f"SHA-256 incorreto para {nome}. Nada foi instalado desse arquivo.")
        if not sha256 and not config_valida(parcial):
            raise RuntimeError(f"Configuracao invalida ou incompleta: {nome}.")
        parcial.replace(destino)
    finally:
        parcial.unlink(missing_ok=True)


def preparar_python_separado() -> Path:
    python_teste = AMBIENTE / "Scripts" / "python.exe"
    if not python_teste.is_file():
        print("Criando ambiente Python exclusivo para o teste de voz...")
        venv.EnvBuilder(with_pip=True).create(AMBIENTE)
    if not python_teste.is_file():
        raise RuntimeError("Nao foi possivel criar o Python separado para o teste.")
    return python_teste


def instalar_piper(python_teste: Path) -> None:
    consulta = subprocess.run(
        [str(python_teste), "-c", "from importlib.metadata import version; print(version('piper-tts'))"],
        capture_output=True,
        text=True,
        check=False,
    )
    if consulta.returncode == 0 and consulta.stdout.strip() == VERSAO_PIPER:
        print(f"Piper {VERSAO_PIPER} ja instalado no ambiente de teste.")
        return

    print(f"Instalando Piper {VERSAO_PIPER} SOMENTE no ambiente de teste...")
    # O pip pode usar IPv6; curl -4 garante IPv4 apenas para os arquivos da voz.
    subprocess.run(
        [str(python_teste), "-m", "pip", "install", f"piper-tts=={VERSAO_PIPER}"],
        check=True,
    )


def main() -> int:
    print("MAESTRO - Teste isolado da voz brasileira Piper Faber")
    print("O Maestro principal, sua memoria e o RAG nao serao modificados.\n")

    if sys.platform != "win32":
        print("ERRO: este instalador de teste foi preparado para Windows 11.")
        return 1

    if sys.version_info < (3, 9):
        print("ERRO: Python 3.9 ou superior e necessario.")
        return 1

    try:
        python_teste = preparar_python_separado()
        instalar_piper(python_teste)
        PASTA_MODELO.mkdir(parents=True, exist_ok=True)
        baixar(MODELO, SHA256_MODELO)
        baixar(CONFIG)
        print("\nGerando e reproduzindo uma frase de teste...")
        subprocess.run(
            [str(python_teste), str(BASE / "testar_voz_faber.py")],
            check=True,
            timeout=180,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired,
            RuntimeError, ValueError) as erro:
        print(f"\nERRO: {erro}")
        print("O Maestro principal continua intacto. Nenhuma alteracao foi feita nele.")
        return 1

    print("\nTeste concluido. A voz AINDA NAO foi conectada ao Maestro principal.")
    print("Conte se gostou da voz antes de fazermos qualquer integracao.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
