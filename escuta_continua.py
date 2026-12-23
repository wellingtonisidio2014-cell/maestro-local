"""Escuta contínua local com Vosk e sounddevice.

Apenas recebe áudio pelo microfone, não executa comandos e não salva gravações.
Cada frase reconhecida encerra o stream, para a Maestro poder falar sem eco.
"""

from __future__ import annotations

import json
import queue
import re
import time
import unicodedata
from pathlib import Path

MODELO_PT = Path(__file__).resolve().parent / "modelos" / "vosk-model-small-pt-0.3"


def normalizar(texto: str) -> str:
    sem_acentos = "".join(
        c for c in unicodedata.normalize("NFD", texto.casefold())
        if unicodedata.category(c) != "Mn"
    )
    return " ".join(re.sub(r"[^a-z0-9\s]", " ", sem_acentos).split())


def extrair_apos_ativacao(texto: str) -> str | None:
    """Retorna None quando não há ativação, ou a pergunta após 'Maestro'."""
    palavra = re.search(r"^(?:maestro)(?!\w)", texto, flags=re.I)
    if not palavra:
        return None
    return texto[palavra.end():].strip(" ,.;:!?¡¿\t")


class EscutaContinua:
    def __init__(self, timeout_pergunta: float = 12.0):
        self.timeout_pergunta = timeout_pergunta
        self._modelo = None

    def _carregar_modelo(self):
        try:
            from vosk import Model, SetLogLevel
        except ImportError as erro:
            raise RuntimeError("Biblioteca ausente: instale com python -m pip install vosk") from erro
        if not MODELO_PT.is_dir():
            raise RuntimeError(f"Modelo Vosk não encontrado: {MODELO_PT}")
        if self._modelo is None:
            try:
                SetLogLevel(-1)
                print("Maestro: Carregando modelo de reconhecimento local...")
                self._modelo = Model(str(MODELO_PT))
            except Exception as erro:
                raise RuntimeError(f"Não consegui abrir o modelo Vosk: {erro}") from erro
        return self._modelo

    def aguardar_pergunta(self, exigir_ativacao=False, tempo_max_espera=None):
        import sounddevice as sd
        from vosk import KaldiRecognizer
        modelo = self._carregar_modelo()
        rate = 44100
        inicio = time.monotonic()
        def captar(segundos, vocab=None, livre=True):
            rec = KaldiRecognizer(modelo, rate) if livre else None
            restr = KaldiRecognizer(modelo, rate, json.dumps(vocab, ensure_ascii=False)) if vocab else None
            partes = [[], []]
            with sd.RawInputStream(samplerate=rate, channels=1, dtype='int16', blocksize=4410) as stream:
                for i in range(int(segundos*10)):
                    if tempo_max_espera is not None and time.monotonic()-inicio >= tempo_max_espera:
                        return '', '', True
                    b, perda = stream.read(4410)
                    if perda: return '', '', True
                    for j, r in enumerate((rec, restr)):
                        if r is not None and r.AcceptWaveform(bytes(b)):
                            partes[j].append(json.loads(r.Result()).get('text',''))
                for j,r in enumerate((rec,restr)):
                    if r is not None: partes[j].append(json.loads(r.FinalResult()).get('text',''))
            return ' '.join(filter(None,partes[0])), ' '.join(filter(None,partes[1])), False
        try:
            while True:
                if tempo_max_espera is not None and time.monotonic()-inicio >= tempo_max_espera: return None
                print('Microfone ativo: diga Maestro e sua pergunta.' if exigir_ativacao else 'Microfone ativo: fale sua pergunta.', flush=True)
                livre, restr, perda = captar(7, ['maestro','[unk]'] if exigir_ativacao else None)
                if perda: return None
                if not exigir_ativacao: return livre or None
                livre = corrigir_variante(livre, restr)
                decisao = decidir(livre, restr)
                if decisao == 'rejeitar': continue
                pergunta = extrair_apos_ativacao(livre) if decisao == 'direto' else livre
                if decisao == 'confirmar':
                    confirmado = False
                    for _ in range(2):
                        print('Confirme: diga Maestro ou não.', flush=True)
                        _, resposta, perda = captar(5, ['maestro','não','[unk]'], False)
                        if perda: return None
                        if confirmar(resposta): confirmado = True; break
                        if resposta.strip(): break
                    if not confirmado: continue
                if pergunta: return pergunta
                print('Pode falar sua pergunta.', flush=True)
                pergunta, _, perda = captar(self.timeout_pergunta)
                return pergunta if not perda and pergunta else None
        except KeyboardInterrupt:
            raise
        except Exception as erro:
            raise RuntimeError(f'Falha na escuta do microfone: {erro}') from erro


# 21/12/2026: medido com o microfone real, o reconhecimento livre ouviu "Maestro" como "esta" ou "mestre"
# em 6 de 8 frases, enquanto o reconhecedor restrito acertou "maestro" (a interface pedia confirmação).
VARIANTES_MAESTRO = {"esta", "mestre", "mestra", "maestra", "maistro", "maestru", "maestre"}


def corrigir_variante(livre, restrito):
    """Troca a 1ª palavra do texto livre por 'maestro' só quando o restrito ouviu 'maestro' no início
    e o livre começa com uma variação conhecida. Nos outros casos devolve o texto sem mudança."""
    palavras = (livre or "").split()
    if (palavras and normalizar(palavras[0]) in VARIANTES_MAESTRO
            and (restrito or "").split()[:1] == ["maestro"]):
        return " ".join(["maestro", *palavras[1:]])
    return livre


def decidir(livre, restrito):
    palavras = normalizar(livre).split()
    if palavras[:1] == ['maestro']: return 'direto'
    if 'maestro' in palavras: return 'rejeitar'
    if restrito.split()[:1] == ['maestro']: return 'confirmar'
    return 'rejeitar'


def confirmar(texto):
    palavras = texto.split()
    return bool(palavras) and all(p == 'maestro' for p in palavras)
