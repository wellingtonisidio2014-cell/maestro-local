"""Transcrição local com Whisper small (faster-whisper, CPU, int8) para a escuta da janela do Maestro.

22/12/2026: medido com o microfone real, no mesmo áudio das mesmas 10 frases:
Vosk pequeno 9/10 certas (só 2 ativações diretas), Whisper small 10/10 (8/8 diretas), ~2,4 s por frase.
Tudo local: o modelo fica em modelos/faster-whisper-small e nada é enviado à internet.
Desligar: MAESTRO_WHISPER=0. Qualquer falha devolve None e a janela usa o texto do Vosk.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

MODELO_WHISPER = Path(__file__).resolve().parent / "modelos" / "faster-whisper-small"
TAXA_WHISPER = 16000


def habilitado() -> bool:
    return os.environ.get("MAESTRO_WHISPER", "1").strip() != "0" and MODELO_WHISPER.is_dir()


def para_16k(pcm: bytes, taxa: int):
    """int16 mono na taxa do microfone -> float32 16 kHz (interpolação linear)."""
    import numpy as np
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    if taxa == TAXA_WHISPER or len(x) == 0:
        return x
    passos = np.arange(0, len(x), taxa / TAXA_WHISPER)
    return np.interp(passos, np.arange(len(x)), x).astype(np.float32)


class TranscritorWhisper:
    """Carrega o modelo em segundo plano; transcrever() nunca trava a janela por mais que o limite."""

    def __init__(self, carregar_agora: bool = True) -> None:
        self._modelo = None
        self.erro: Exception | None = None
        self._pronto = threading.Event()
        self._uso = threading.Lock()
        if not habilitado():
            self._pronto.set()
        elif carregar_agora:
            threading.Thread(target=self._carregar, daemon=True, name="MaestroWhisper").start()

    def _carregar(self) -> None:
        try:
            os.environ.setdefault("HF_HUB_OFFLINE", "1")  # nunca baixar nada em uso normal
            from faster_whisper import WhisperModel
            self._modelo = WhisperModel(str(MODELO_WHISPER), device="cpu", compute_type="int8",
                                        cpu_threads=min(4, os.cpu_count() or 2))
        except Exception as erro:  # biblioteca ausente, modelo corrompido etc.
            self.erro = erro
        finally:
            self._pronto.set()

    @property
    def pronto(self) -> bool:
        return self._pronto.is_set() and self._modelo is not None

    def _executar(self, audio) -> str:
        segmentos, _ = self._modelo.transcribe(audio, language="pt", beam_size=1, vad_filter=False,
                                               condition_on_previous_text=False)
        return " ".join(s.text.strip() for s in segmentos).strip()

    def transcrever(self, pcm: bytes, taxa: int, limite_s: float = 15.0) -> str | None:
        if not self.pronto or not pcm or not self._uso.acquire(blocking=False):
            return None
        resultado: list[str] = []

        def tarefa() -> None:
            try:
                resultado.append(self._executar(para_16k(pcm, taxa)))
            except Exception as erro:
                self.erro = erro
            finally:
                self._uso.release()

        t = threading.Thread(target=tarefa, daemon=True, name="MaestroWhisperFrase")
        t.start()
        t.join(limite_s)
        return (resultado[0] or None) if resultado else None


def escolher_frase(frase_vosk: str, texto_whisper: str | None) -> str:
    """Usa o Whisper quando ele devolveu texto; senão, o Vosk (comportamento anterior)."""
    return texto_whisper.strip() if texto_whisper and texto_whisper.strip() else frase_vosk
