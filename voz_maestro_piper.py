"""Voz masculina brasileira Faber via Piper TTS; sem System.Speech.

Não substitui voz_local.py, que continua a ser usado pelo microfone Vosk.
O modelo de fala e dependências são instalados uma vez, depois opera offline.
"""
from __future__ import annotations

import re
import sys
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

PASTA = Path(__file__).resolve().parent
MODELO = PASTA / "modelos" / "maestro" / "pt_BR-faber-medium.onnx"
CONFIG = PASTA / "modelos" / "maestro" / "pt_BR-faber-medium.onnx.json"


class VozLocal:
    def __init__(self) -> None:
        self.ativa = False
        self.idioma_pt = True
        self.nome_voz = "Faber (masculina pt-BR, Piper)"
        self.motor = "piper"
        self._voice = None

    @staticmethod
    def listar_vozes() -> list[dict[str, str]]:
        if MODELO.is_file() and CONFIG.is_file():
            return [{"nome": "Faber", "idioma": "pt-BR", "genero": "masculina"}]
        return []

    def ativar(self) -> None:
        if not MODELO.is_file() or not CONFIG.is_file():
            raise RuntimeError(f"Modelo ou configuração Piper não encontrados: {MODELO}")
        try:
            from piper import PiperVoice
            self._voice = PiperVoice.load(
                str(MODELO), config_path=str(CONFIG), use_cuda=False
            )
            self.ativa = True
            self.idioma_pt = True
        except Exception as erro:
            self.ativa = False
            self._voice = None
            raise RuntimeError(f"Não foi possível carregar a voz Faber: {erro}") from erro

    def desativar(self) -> None:
        self.ativa = False

    def falar(self, texto: str) -> None:
        if not self.ativa:
            return
        if self._voice is None:
            raise RuntimeError("Motor Piper não carregado.")
        texto = re.sub(r"<think>.*?</think>", "", texto, flags=re.I | re.S)
        texto = re.sub(r"```.*?```", "código omitido na leitura", texto, flags=re.S)
        texto = re.sub(r"[*_#`]+", "", texto).strip()
        if not texto:
            return
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", prefix="maestro_", delete=False) as arquivo:
                nome = Path(arquivo.name)
            try:
                with wave.open(str(nome), "wb") as wav:
                    self._voice.synthesize_wav(texto[:1400], wav)
                # Bloqueia até terminar: a escuta não capta a própria voz do Maestro.
                if sys.platform == "win32":
                    import winsound
                    winsound.PlaySound(str(nome), winsound.SND_FILENAME)
                else:
                    player = next((shutil.which(p) for p in ("pw-play", "paplay", "aplay") if shutil.which(p)), None)
                    if not player:
                        raise RuntimeError("Nenhum reprodutor de áudio local encontrado.")
                    subprocess.run([player, str(nome)], check=True, timeout=300)
            finally:
                try:
                    nome.unlink(missing_ok=True)
                except OSError:
                    pass
        except Exception as erro:
            raise RuntimeError(f"Erro na reprodução da voz masculina Faber: {erro}") from erro
