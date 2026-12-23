#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ativação por voz (21/12/2026): pares (texto livre, texto restrito) ouvidos de verdade no microfone
do Usuario em 21/12/2026 22:32 (teste_voz_real). Sem microfone, sem modelo, sem bancos."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from escuta_continua import corrigir_variante, decidir, extrair_apos_ativacao  # noqa: E402

REAIS = [  # (livre, restrito, decisão esperada, pergunta esperada)
    ("maestro que horas são", "maestro", "direto", "que horas são"),
    ("qual é a capital do brasil", "maestro [unk]", "confirmar", None),
    ("esta lembre que eu gosto de café", "maestro [unk]", "direto", "lembre que eu gosto de café"),
    ("esta abrir calculadora", "maestro [unk]", "direto", "abrir calculadora"),
    ("esta explica o pai", "maestro", "direto", "explica o pai"),
    ("maestro quanto é dez mais cinco", "maestro [unk]", "direto", "quanto é dez mais cinco"),
    ("mestre liste três frutas", "maestro [unk]", "direto", "liste três frutas"),
    ("esta qual é a minha cor favorita", "maestro [unk]", "direto", "qual é a minha cor favorita"),
    ("bom dia tudo bem com você", "[unk]", "rejeitar", None),
    ("eu conversei com o mestre", "[unk] maestro", "rejeitar", None),
]


class TesteAtivacaoPorVoz(unittest.TestCase):
    def test_pares_reais_do_microfone(self):
        diretos = 0
        for livre, restr, esperado, pergunta in REAIS:
            corrigido = corrigir_variante(livre, restr)
            self.assertEqual(decidir(corrigido, restr), esperado, livre)
            if pergunta:
                self.assertEqual(extrair_apos_ativacao(corrigido), pergunta, livre)
            diretos += esperado == "direto"
        self.assertEqual(diretos, 7)

    def test_variante_sem_restrito_nao_ativa(self):
        for livre, restr in (("esta casa é bonita", "[unk]"), ("esta casa é bonita", ""),
                             ("mestre mandou", "[unk] maestro")):
            self.assertEqual(corrigir_variante(livre, restr), livre)
            self.assertEqual(decidir(corrigir_variante(livre, restr), restr), "rejeitar")

    def test_palavra_comum_nao_e_variante(self):
        self.assertEqual(corrigir_variante("mais uma vez", "maestro"), "mais uma vez")
        self.assertEqual(corrigir_variante("", "maestro"), "")


class TesteWhisperNaJanela(unittest.TestCase):
    """22/12/2026: a janela usa o Whisper small para a frase inteira; o Vosk só marca início e fim."""

    def test_desligado_pela_variavel(self):
        import os
        from unittest import mock
        import voz_whisper_local as vw
        with mock.patch.dict(os.environ, {"MAESTRO_WHISPER": "0"}):
            self.assertFalse(vw.habilitado())
            self.assertIsNone(vw.TranscritorWhisper().transcrever(b"\x00\x00" * 100, 44100))

    def test_escolher_frase_e_conversao(self):
        import voz_whisper_local as vw
        self.assertEqual(vw.escolher_frase("esta que horas são", "Maestro, que horas são?"), "Maestro, que horas são?")
        self.assertEqual(vw.escolher_frase("esta que horas são", None), "esta que horas são")
        self.assertEqual(vw.escolher_frase("esta que horas são", "  "), "esta que horas são")
        self.assertEqual(len(vw.para_16k(b"\x00\x00" * 44100, 44100)), 16000)

    def _janela(self, resposta_whisper):
        import json, os, threading, time
        from unittest import mock
        with mock.patch.dict(os.environ, {"MAESTRO_WHISPER": "0"}):
            import maestro_gui
            mic = maestro_gui.MicrofoneGUI()
        mic.PAUSA_FIM_FRASE = 0.05
        recebido = []

        class WhisperFalso:
            def transcrever(self, pcm, taxa):
                recebido.append((len(pcm), taxa)); return resposta_whisper

        class Fluxo:
            def __init__(self, samplerate, channels, dtype, blocksize, callback):
                self.cb = callback
            def __enter__(self):
                def tocar():
                    for _ in range(30):
                        self.cb(b"\x01\x00" * 4000, 4000, None, None); time.sleep(0.003)
                threading.Thread(target=tocar, daemon=True).start(); return self
            def __exit__(self, *a):
                return False

        class Reconhecedor:
            def __init__(self, *a):
                self.n = 0
            def AcceptWaveform(self, d):
                self.n += 1; return self.n == 8
            def Result(self):
                return json.dumps({"text": "esta que horas são"})
            def PartialResult(self):
                return json.dumps({"partial": ""})
            def FinalResult(self):
                return json.dumps({"text": ""})

        mic.whisper = WhisperFalso()
        ignorados = []
        with mock.patch("sounddevice.RawInputStream", Fluxo), \
             mock.patch("sounddevice.query_devices", return_value={"default_samplerate": 44100, "name": "falso"}), \
             mock.patch("vosk.KaldiRecognizer", Reconhecedor), \
             mock.patch.object(mic.backend, "_carregar_modelo", return_value=object()):
            r = mic.ouvir(threading.Event(), ativacao=True, tempo_max=1.5, ao_ignorar=ignorados.append)
        return r, recebido, ignorados

    def test_janela_ativa_com_texto_do_whisper(self):
        r, recebido, _ = self._janela("Maestro, que horas são?")
        self.assertEqual(r, "que horas são")
        self.assertTrue(recebido and recebido[0][1] == 44100 and recebido[0][0] >= 8 * 8000)

    def test_janela_volta_ao_vosk_se_whisper_falhar(self):
        r, recebido, ignorados = self._janela(None)
        self.assertIsNone(r)
        self.assertTrue(recebido)
        self.assertEqual(ignorados[0], "esta que horas são")


if __name__ == "__main__":
    unittest.main(verbosity=2)
