"""Produz uma amostra WAV usando exclusivamente o Piper do ambiente de teste."""

from __future__ import annotations

import sys
import wave
from pathlib import Path

from piper import PiperVoice


BASE = Path(__file__).resolve().parent
MODELO = BASE / "modelos" / "maestro" / "pt_BR-faber-medium.onnx"
AMOSTRA = BASE / "teste_voz_faber.wav"


def main() -> int:
    if not MODELO.is_file() or not MODELO.with_suffix(".onnx.json").is_file():
        print("Faltam os arquivos da voz. Execute primeiro instalar_voz_masculina.py.")
        return 1

    voz = PiperVoice.load(str(MODELO))
    frase = (
        "Ola. Eu sou o Maestro. "
        "Esta e uma demonstracao da minha voz brasileira. "
        "A memoria e o RAG continuam preservados."
    )
    with wave.open(str(AMOSTRA), "wb") as arquivo:
        voz.synthesize_wav(frase, arquivo)

    print(f"Audio de teste salvo em: {AMOSTRA}")
    if sys.platform == "win32":
        try:
            import winsound

            winsound.PlaySound(str(AMOSTRA), winsound.SND_FILENAME)
        except RuntimeError as erro:
            print(f"Nao foi possivel reproduzir automaticamente: {erro}")
            print("Abra o WAV pelo Explorador de Arquivos para ouvir a voz.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
