"""Voz offline do Windows para Esther Local.

Fala: sintetizador nativo Windows (System.Speech via PowerShell).
Escuta de 8 segundos: Vosk + sounddevice. Nenhum serviço externo.

A fala é executada de modo síncrono, após o microfone parar de gravar,
para evitar que a Esther escute a própria resposta.
"""
from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

PASTA_MODELO = Path(__file__).resolve().parent / "modelos" / "vosk-model-small-pt-0.3"


class VozLocal:
    def __init__(self) -> None:
        self.ativa = False
        self.idioma_pt = False
        self.motor = "windows"
        self._engine = None

    @staticmethod
    def _powershell() -> str:
        programa = shutil.which("powershell.exe") or shutil.which("powershell")
        if programa is None:
            raise RuntimeError("PowerShell do Windows não encontrado para reproduzir a voz.")
        return programa

    @staticmethod
    def _executar_ps(script: str, timeout: int = 75) -> str:
        comando = [VozLocal._powershell(), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script]
        kwargs = {"capture_output": True, "text": True, "timeout": timeout}
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            resultado = subprocess.run(comando, **kwargs)
        except (OSError, subprocess.TimeoutExpired) as erro:
            raise RuntimeError(f"Erro ao iniciar a voz do Windows: {erro}") from erro
        if resultado.returncode != 0:
            detalhe = (resultado.stderr or resultado.stdout or "sem detalhes").strip()
            raise RuntimeError(f"O sintetizador do Windows falhou: {detalhe[:450]}")
        return resultado.stdout.strip()

    def ativar(self) -> None:
        """Liga a voz nativa do Windows; se falhar, usa pyttsx3 como alternativa."""
        if sys.platform != "win32":
            raise RuntimeError("Esta versão da fala foi preparada para Windows 11.")
        script = (
            "$ErrorActionPreference='Stop'; "
            "Add-Type -AssemblyName System.Speech; "
            "$voz=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "($voz.GetInstalledVoices() | ForEach-Object {$_.VoiceInfo.Culture.Name}) -join ','"
        )
        try:
            linguas = self._executar_ps(script, timeout=20).casefold()
        except RuntimeError as erro_windows:
            try:
                self._ativar_alternativa()
            except Exception as erro_alt:
                raise RuntimeError(
                    f"Fala do Windows falhou: {erro_windows}. "
                    f"pyttsx3 também falhou: {erro_alt}"
                ) from erro_alt
            self.ativa = True
            print("Esther: Usando motor de voz alternativo pyttsx3.")
            return
        self.idioma_pt = "pt-br" in linguas or "pt-pt" in linguas
        self.motor = "windows"
        self.ativa = True

    def _ativar_alternativa(self) -> None:
        import pyttsx3
        if self._engine is None:
            self._engine = pyttsx3.init()
            self._engine.setProperty("rate", 170)
        self.motor = "pyttsx3"
        self.idioma_pt = False
        for voz in self._engine.getProperty("voices") or []:
            idiomas = " ".join(str(i) for i in getattr(voz, "languages", []))
            descr = f"{voz.id} {voz.name} {idiomas}".casefold()
            if any(k in descr for k in ("pt-br", "pt_br", "portugu", "brasil", "brazil")):
                self._engine.setProperty("voice", voz.id)
                self.idioma_pt = True
                break

    def desativar(self) -> None:
        self.ativa = False

    def falar(self, texto: str) -> None:
        """Fala a resposta usando o sintetizador de voz local do Windows."""
        if not self.ativa:
            return
        texto = re.sub(r"<think>.*?</think>", "", texto, flags=re.I | re.S)
        texto = re.sub(r"```.*?```", "código omitido na leitura", texto, flags=re.S)
        texto = re.sub(r"[*_#`]+", "", texto).strip()
        if not texto:
            return
        # Base64 torna a entrada segura para aspas, acentos e pontuação.
        # Nenhuma frase do usuário é interpretada como comando PowerShell.
        texto_b64 = base64.b64encode(texto[:1100].encode("utf-8")).decode("ascii")
        script = (
            "$ErrorActionPreference='Stop'; "
            "Add-Type -AssemblyName System.Speech; "
            "$voz=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$pt=$voz.GetInstalledVoices() | Where-Object "
            "{$_.VoiceInfo.Culture.Name -eq 'pt-BR'} | Select-Object -First 1; "
            "if (-not $pt) {$pt=$voz.GetInstalledVoices() | Where-Object "
            "{$_.VoiceInfo.Culture.Name -like 'pt-*'} | Select-Object -First 1}; "
            "if ($pt) {$voz.SelectVoice($pt.VoiceInfo.Name)}; "
            "$voz.Volume=100; $voz.Rate=-1; "
            "$frase=[System.Text.Encoding]::UTF8.GetString("
            f"[Convert]::FromBase64String('{texto_b64}')); "
            "$voz.Speak($frase); $voz.Dispose()"
        )
        if self.motor == "pyttsx3":
            self._falar_alternativa(texto)
            return
        try:
            self._executar_ps(script, timeout=85)
        except RuntimeError as erro_windows:
            try:
                self._ativar_alternativa()
                self._falar_alternativa(texto)
                print("Esther: Voz nativa falhou, mas a voz alternativa funcionou.")
            except Exception as erro_alt:
                raise RuntimeError(
                    f"A voz nativa falhou: {erro_windows}; alternativa: {erro_alt}"
                ) from erro_alt

    def _falar_alternativa(self, texto: str) -> None:
        if self._engine is None:
            self._ativar_alternativa()
        self._engine.say(texto)
        self._engine.runAndWait()

    def ouvir(self, segundos: int = 8) -> str:
        """Ouve um trecho curto e devolve o texto reconhecido pelo Vosk."""
        try:
            import sounddevice as sd
            from vosk import Model, KaldiRecognizer, SetLogLevel
        except ImportError as erro:
            raise RuntimeError(
                "Bibliotecas de microfone ausentes. Use: python -m pip install sounddevice vosk"
            ) from erro
        if not PASTA_MODELO.is_dir():
            raise RuntimeError(f"Modelo de português não encontrado: {PASTA_MODELO}")
        try:
            SetLogLevel(-1)
            modelo = Model(str(PASTA_MODELO))
            dispositivo = sd.query_devices(kind="input")
            frequencia = int(dispositivo["default_samplerate"])
            reconhecedor = KaldiRecognizer(modelo, frequencia)
            print(f"Microfone ligado por {segundos} segundos. Fale agora...", flush=True)
            amostras = sd.rec(
                int(segundos * frequencia),
                samplerate=frequencia,
                channels=1,
                dtype="int16",
            )
            sd.wait()
            reconhecedor.AcceptWaveform(amostras.tobytes())
            return json.loads(reconhecedor.FinalResult()).get("text", "").strip()
        except Exception as erro:
            raise RuntimeError(f"Falha ao usar o microfone: {erro}") from erro


# Maestro Linux 5.1F: preserva a escuta Vosk e delega somente a fala.
if sys.platform == "linux":
    from voz_maestro_piper import VozLocal as _FaberLinux
    _VozLegada = VozLocal

    class VozLocal(_VozLegada):
        def __init__(self):
            super().__init__()
            self._faber = _FaberLinux()
            self.motor = "piper"
            self.nome_voz = self._faber.nome_voz

        def ativar(self):
            self._faber.ativar()
            self.ativa = self._faber.ativa
            self.idioma_pt = self._faber.idioma_pt

        @staticmethod
        def listar_vozes():
            return _FaberLinux.listar_vozes()

        def desativar(self):
            self._faber.desativar()
            self.ativa = False

        def falar(self, texto):
            if self.ativa:
                self._faber.falar(texto)
