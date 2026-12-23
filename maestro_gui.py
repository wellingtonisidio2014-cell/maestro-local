"""Maestro Local 1.1 — assistente gráfica com ativação por voz.

Instale este arquivo na MESMA pasta de esther.py, voz_local.py e
escuta_continua.py da versão 0.8. Não modifica esses arquivos nem o banco.

Processos longos (Ollama, microfone e fala) rodam fora da thread da janela.
Toda a leitura e escrita do banco SQLite ocorre na thread de trabalho.
"""
from __future__ import annotations

import json
import queue
import re
import subprocess
import threading
import time
from datetime import datetime
from tkinter import messagebox
import tkinter as tk
from tkinter import ttk


# Remove emojis das respostas sem alterar as mensagens do usuário.
_EMOJI = re.compile(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D\u20E3]")

def remover_emojis(texto: str) -> str:
    sem_emojis = _EMOJI.sub("", texto)
    # 21/12/2026: era "\\n" (barra + n literal), o que achatava respostas de várias linhas.
    return "\n".join(linha.rstrip() for linha in sem_emojis.splitlines()).strip()


import esther as _base_local
import maestro_avaliacoes_11i as _avaliacao_11i

# Aplica a nova identidade apenas nesta interface. O arquivo esther.py original
# e as memórias já salvas permanecem intactos.
if hasattr(_base_local, "PERSONALIDADE"):
    _base_local.PERSONALIDADE = _base_local.PERSONALIDADE.replace("Esther", "Maestro").replace("ESTHER", "MAESTRO")
    _base_local.PERSONALIDADE += "\nNão use emojis nem emoticons nas respostas.\n"

from esther import (
    APLICATIVOS_PERMITIDOS,
    MODELO,
    Memoria,
    pergunta_sobre_horas,
    perguntar_ao_modelo,
    resposta_de_horas,
)
from escuta_continua import EscutaContinua, normalizar
from voz_local import VozLocal
from maestro_chats_11c import MemoriaChats

# FASE11_0J: consulta extrativa explicita; fluxos anteriores intactos.
def _perguntar_11j(pergunta, memoria, modo="rapido", ao_trecho=None,
                   ao_iniciar_stream=None, cancelar_stream=None):
    m = re.fullmatch(r"/fontes(?:\s+(.*))?", pergunta.strip(), flags=re.I | re.S)
    if m is None:
        return perguntar_ao_modelo(pergunta, memoria, modo=modo,
            ao_trecho=ao_trecho, ao_iniciar_stream=ao_iniciar_stream,
            cancelar_stream=cancelar_stream)
    def conferir_cancelamento():
        if cancelar_stream is not None and cancelar_stream.is_set():
            raise RuntimeError("Consulta interrompida pelo usuário.")
    conferir_cancelamento()
    assunto = (m.group(1) or "").strip()
    if not 2 <= len(assunto) <= 300:
        return "Use /fontes seguido de um assunto de 2 a 300 caracteres."
    def ordem_local(_pergunta, fontes, _modelo, _modo):
        conferir_cancelamento()
        return json.dumps({"ordem": [f.referencia for f in fontes]})
    try:
        from ponte_documental_maestro import responder_documentos
        resposta = responder_documentos(assunto, MODELO, modo, ordenar=ordem_local)
        if not isinstance(resposta, str) or not resposta.strip():
            raise ValueError("Retorno documental inválido")
    except Exception:
        conferir_cancelamento()
        return "Não consegui consultar o índice documental local. Nenhuma fonte será inventada. Confira a biblioteca e tente novamente."
    conferir_cancelamento()
    return "Consulta de fontes — ordem local, sem redação pelo modelo.\n\n" + resposta


def extrair_pergunta_apos_chamada(texto: str) -> str | None:
    """Extrai a pergunta depois de Maestro ou grafias reconhecidas pelo Vosk.

    None: não detectou chamada; "": chamou sem fazer pergunta.
    O reconhecimento é propositalmente restrito para não ativar toda hora.
    """
    padrao = re.search(
        r"(?<!\w)(?:maestro|maestra|maistro|maestru|mais\s+tro)(?!\w)",  # "mestre" removido em 21/12/2026: ativava com palavras comuns
        texto, flags=re.I,
    )
    if padrao is None:
        return None
    return texto[padrao.end():].strip(" ,.;:!?¡¿\t")


# Paleta da interface. Não exige bibliotecas gráficas extras.
BG = "#121212"
SIDE = "#101010"
PANEL = "#242424"
BUBBLE_IA = BG
BUBBLE_USER = "#2F2F2F"
TEAL = "#5EEAD4"
WHITE = "#F2F2F2"
MUTED = "#B8B8B8"
RED = "#FCA5A5"
BUTTON = "#272727"
FONT = "Segoe UI"


class MicrofoneGUI:
    """Ouve a frase inteira, mesmo que o Vosk a divida em vários segmentos.

    O reconhecimento e a síntese continuam locais. Nada é enviado à internet.
    A pausa para concluir a frase pode ser ajustada em PAUSA_FIM_FRASE.
    """

    PAUSA_FIM_FRASE = 2.8
    ESPERA_PERGUNTA_APOS_NOME = 12.0

    def __init__(self) -> None:
        self.backend = EscutaContinua()
        # 22/12/2026: Whisper small transcreve cada frase completa (Vosk segue marcando início e fim).
        try:
            from voz_whisper_local import TranscritorWhisper
            self.whisper = TranscritorWhisper()
        except Exception:
            self.whisper = None

    def ouvir(self, parar: threading.Event, ativacao: bool = False,
              tempo_max: float | None = None, ao_ativar=None,
              ao_reconhecer=None, ao_parcial=None, ao_ignorar=None,
              ao_abertura=None) -> str | None:
        try:
            import sounddevice as sd
            from vosk import KaldiRecognizer
        except ImportError as erro:
            raise RuntimeError(
                "Bibliotecas de microfone ausentes. Instale vosk e sounddevice "
                "no Python usado para executar o Maestro."
            ) from erro

        modelo = self.backend._carregar_modelo()
        try:
            dispositivo = sd.query_devices(kind="input")
            amostragem = int(dispositivo["default_samplerate"])
            if amostragem <= 0:
                raise ValueError("Frequência de áudio inválida")
            reconhecedor = KaldiRecognizer(modelo, amostragem)
        except Exception as erro:
            raise RuntimeError(f"Microfone indisponível: {erro}") from erro

        fila: queue.Queue[bytes] = queue.Queue(maxsize=40)
        from collections import deque
        blocos_por_s = max(1, amostragem // 4000)
        # 3 s antes do 1º texto do Vosk: ele costuma não transcrever "Maestro" e só "começa" depois (medido 22/12/2026).
        prerrolo: deque[bytes] = deque(maxlen=int(3.0 * blocos_por_s) + 1)
        audio_frase: list[bytes] | None = None
        maximo_blocos = 30 * blocos_por_s

        def capturar(dados, _quadros, _tempo, _status) -> None:
            try:
                fila.put_nowait(bytes(dados))
            except queue.Full:
                try:
                    fila.get_nowait()
                except queue.Empty:
                    pass
                try:
                    fila.put_nowait(bytes(dados))
                except queue.Full:
                    pass

        inicio = time.monotonic()
        ultimo_texto_em: float | None = None
        ultima_parcial = ""
        ultimo_diagnostico = 0.0
        partes: list[str] = []
        aguardando_pergunta = False
        limite_pergunta: float | None = None

        def juntar(fragmentos: list[str]) -> str:
            """Une transcrições completas, preservando a ordem das palavras."""
            return " ".join(p.strip() for p in fragmentos if p.strip()).strip()

        def reiniciar() -> None:
            nonlocal reconhecedor, ultimo_texto_em, ultima_parcial, audio_frase
            reconhecedor = KaldiRecognizer(modelo, amostragem)
            partes.clear()
            ultimo_texto_em = None
            ultima_parcial = ""
            audio_frase = None

        def marcar_inicio_frase() -> None:
            nonlocal audio_frase
            if audio_frase is None:
                audio_frase = list(prerrolo)

        try:
            with sd.RawInputStream(
                samplerate=amostragem, channels=1, dtype="int16",
                blocksize=4000, callback=capturar,
            ):
                if ao_abertura:
                    ao_abertura(
                        f"Microfone aberto: {dispositivo['name']} ({amostragem} Hz)"
                    )
                while not parar.is_set():
                    agora = time.monotonic()
                    if tempo_max is not None and agora - inicio >= tempo_max:
                        return None
                    if limite_pergunta is not None and agora >= limite_pergunta:
                        # A chamada foi reconhecida, mas a pergunta não veio.
                        return None

                    # Encerrar apenas após uma pausa maior, e não a cada Result().
                    if (ultimo_texto_em is not None
                            and agora - ultimo_texto_em >= self.PAUSA_FIM_FRASE):
                        final = json.loads(reconhecedor.FinalResult()).get("text", "").strip()
                        frase = juntar([*partes, final])
                        if not frase:
                            reiniciar()
                            continue
                        if self.whisper is not None and audio_frase:
                            from voz_whisper_local import escolher_frase
                            frase = escolher_frase(frase, self.whisper.transcrever(b"".join(audio_frase), amostragem))
                        if ao_reconhecer:
                            ao_reconhecer(frase)

                        if not ativacao:
                            return frase

                        if aguardando_pergunta:
                            # Aceita a pergunta sem repetir o nome, ou com ele.
                            apos_nome = extrair_pergunta_apos_chamada(frase)
                            pergunta = frase if apos_nome is None else apos_nome
                            if pergunta:
                                return pergunta
                            reiniciar()
                            continue

                        apos_nome = extrair_pergunta_apos_chamada(frase)
                        if apos_nome is None:
                            if ao_ignorar:
                                ao_ignorar(frase)
                            reiniciar()
                            continue
                        if ao_ativar:
                            ao_ativar()
                        if apos_nome:
                            return apos_nome
                        aguardando_pergunta = True
                        limite_pergunta = time.monotonic() + self.ESPERA_PERGUNTA_APOS_NOME
                        reiniciar()
                        continue

                    try:
                        dados = fila.get(timeout=0.15)
                    except queue.Empty:
                        continue
                    if audio_frase is None:
                        prerrolo.append(dados)
                    elif len(audio_frase) < maximo_blocos:
                        audio_frase.append(dados)
                    if reconhecedor.AcceptWaveform(dados):
                        trecho = json.loads(reconhecedor.Result()).get("text", "").strip()
                        ultima_parcial = ""
                        if trecho:
                            partes.append(trecho)
                            marcar_inicio_frase()
                            ultimo_texto_em = time.monotonic()
                            if ao_parcial:
                                ao_parcial(juntar(partes))
                    else:
                        parcial = json.loads(reconhecedor.PartialResult()).get("partial", "").strip()
                        if parcial and parcial != ultima_parcial:
                            ultima_parcial = parcial
                            marcar_inicio_frase()
                            ultimo_texto_em = time.monotonic()
                            if ao_parcial and ultimo_texto_em - ultimo_diagnostico >= 0.25:
                                ao_parcial(juntar([*partes, parcial]))
                                ultimo_diagnostico = ultimo_texto_em
        except Exception as erro:
            if parar.is_set():
                return None
            raise RuntimeError(f"Falha ao captar a voz: {erro}") from erro
        return None

class MotorMaestro(threading.Thread):
    """Thread única de I/O, áudio e SQLite; Tkinter fica na thread principal."""

    def __init__(self, entrada: queue.Queue, saida: queue.Queue) -> None:
        super().__init__(daemon=True, name="MaestroMotor")
        self.entrada = entrada
        self.saida = saida
        self.parar_escuta = threading.Event()
        # FASE11_0F: cancelamento independente do microfone e da fila de tarefas.
        self._lock_stream_11f = threading.Lock()
        self._cancelar_stream_11f = None
        self.encerrar = threading.Event()
        self.continuo = False
        self.ativacao = False
        self.modo = "rapido"
        self.medir = False
        self.memoria: Memoria | None = None
        self.voz: VozLocal | None = None
        self.voz_desligada_pelo_usuario = False
        self.microfone = MicrofoneGUI()

    def _iniciar_stream_11f(self, evento):
        with self._lock_stream_11f:
            self._cancelar_stream_11f = evento
            if self.encerrar.is_set():
                evento.set()
        self.enviar("stream_inicio_11f", evento)

    def solicitar_parada_11f(self, alvo=None):
        with self._lock_stream_11f:
            evento = self._cancelar_stream_11f
            if evento is None or evento.is_set() or (alvo is not None and evento is not alvo):
                return False
            evento.set()
            return True

    def enviar(self, tipo: str, dado=None) -> None:
        self.saida.put((tipo, dado))

    def run(self) -> None:
        try:
            self.memoria = MemoriaChats()
            self.voz = VozLocal()
            self._historico_11g()
            self.enviar("chats_lateral_11d", self.memoria.resumo_chats_11d())
            try:
                self.voz.ativar()
                self.enviar("voz", self.voz.ativa)
                if not self.voz.idioma_pt:
                    self.enviar("aviso", "Nenhuma voz em português foi detectada no sistema.")
            except Exception as erro:
                self.enviar("voz", False)
                self.enviar("aviso", f"A voz não pôde ser ativada: {erro}")
            self.enviar("estado", "Pronta para conversar")
            while not self.encerrar.is_set():
                # Processa os comandos da janela antes da próxima escuta.
                try:
                    tarefa = self.entrada.get_nowait()
                except queue.Empty:
                    if self.continuo:
                        self._capturar(continuo=True)
                        continue
                    try:
                        tarefa = self.entrada.get(timeout=0.15)
                    except queue.Empty:
                        continue
                self._executar_tarefa(tarefa)
        except Exception as erro:
            self.enviar("erro", f"Não foi possível iniciar o Maestro: {erro}")
        finally:
            if self.memoria is not None:
                self.memoria.fechar()

    def _historico_11g(self):
        try:
            itens = _avaliacao_11i.mensagens_avaliaveis(self.memoria)
        except Exception:
            itens = self.memoria.historico_recente(limite=40)
        self.enviar("historico", itens)
        self.enviar("par_11g", self.memoria.ultimo_par_11g())

    def _executar_11g(self, tarefa):
        self.continuo = False
        self.parar_escuta.clear()
        self.enviar("modo_escuta", "desligado")
        mensagem = "Pronta para conversar"
        try:
            par = tarefa["par"]
            contexto = self.memoria.contexto_11g(par)
            if tarefa["tipo"] == "versoes_11g":
                self.enviar("versoes_11g", self.memoria.versoes_11g(par))
                return
            self.enviar("estado", "Gerando outra versão...")
            cancelar = threading.Event()
            self._iniciar_stream_11f(cancelar)
            try:
                nova = _perguntar_11j(par[3], contexto, modo=self.modo,
                    ao_trecho=lambda parcial: self.enviar("stream_11e", parcial),
                    cancelar_stream=cancelar)
            except Exception:
                if not cancelar.is_set():
                    raise
            finally:
                with self._lock_stream_11f:
                    self._cancelar_stream_11f = None
                    cancelada = cancelar.is_set()
                self.enviar("stream_fim_11e")
            if cancelada or self.encerrar.is_set():
                mensagem = "Geração interrompida. Versão anterior preservada."
                return
            mudou = self.memoria.salvar_versao_11g(par, nova)
            self._historico_11g()
            mensagem = "Nova versão salva." if mudou else "O modelo retornou a mesma resposta."
        except Exception as erro:
            mensagem = "Operação não concluída. " + str(erro)
        finally:
            self.enviar("fim_11g", mensagem)

    def _executar_tarefa(self, tarefa: dict) -> None:
        tipo = tarefa["tipo"]
        if tipo in ("regenerar_11g", "versoes_11g"):
            self._executar_11g(tarefa)
            return
        if tipo == "fechar":
            self.continuo = False
            self.encerrar.set()
            self.parar_escuta.set()
            return
        if tipo == "parar":
            self.continuo = False
            self.parar_escuta.clear()
            self.enviar("continuo", False)
            self.enviar("modo_escuta", "desligado")
            self.enviar("estado", "Microfone desligado")
            return
        if tipo == "continuo":
            self.continuo = True
            self.ativacao = bool(tarefa.get("ativacao", False))
            self.parar_escuta.clear()
            self.enviar("continuo", True)
            self.enviar("modo_escuta", "nome" if self.ativacao else "livre")
            self.enviar("estado", "Aguardando 'Maestro'..." if self.ativacao
                        else "Ouvindo continuamente...")
            return
        if tipo == "ouvir":
            self.parar_escuta.clear()
            self._capturar(continuo=False)
            return
        if tipo == "texto":
            self._processar(tarefa["texto"], origem="texto",
                           confirmado=tarefa.get("confirmado", False))
            return
        if tipo == "modo":
            self.modo = tarefa["valor"]
            self.enviar("estado", "Modo detalhado" if self.modo == "detalhado" else "Modo rápido")
            return
        if tipo == "alternar_voz":
            assert self.voz is not None
            if self.voz.ativa:
                self.voz.desativar()
                self.voz_desligada_pelo_usuario = True
            else:
                try:
                    self.voz.ativar()
                    self.voz_desligada_pelo_usuario = False
                except Exception as erro:
                    self.enviar("erro", f"Falha ao ativar a voz: {erro}")
            self.enviar("voz", self.voz.ativa)
            return
        # FASE10_0J: reproduzir resposta existente, sem chamar IA ou gravar dados.
        if tipo == "ler_resposta":
            if self.voz is None or not self.voz.ativa:
                self.enviar("aviso", "Ative a voz para ouvir a resposta.")
                return
            self.enviar("estado", "Lendo resposta...")
            try:
                self.voz.falar(tarefa["texto"])
            except Exception as erro:
                self.enviar("aviso", f"Falha ao ler resposta: {erro}")
            else:
                self.enviar("estado", "Pronta para conversar")
            return
        # FASE11_0C: troca serializada na mesma thread do motor.
        if tipo in ("chats_listar", "chat_novo", "chat_abrir", "chat_renomear_11d", "chat_excluir_11d"):
            self.continuo = False
            self.parar_escuta.clear()
            self.enviar("modo_escuta", "desligado")
            anterior = self.memoria.chat_id
            try:
                if tipo == "chats_listar":
                    self.enviar("chats_lista", self.memoria.listar_chats())
                elif tipo in ("chat_renomear_11d", "chat_excluir_11d"):
                    if tipo == "chat_renomear_11d":
                        self.memoria.renomear_11d(tarefa["id"], tarefa["titulo"])
                    else:
                        self.memoria.excluir_11d(tarefa["id"])
                    self.enviar("chat_atual", self.memoria.abrir_chat(self.memoria.chat_id))
                else:
                    atual = (self.memoria.novo_chat() if tipo == "chat_novo"
                             else self.memoria.abrir_chat(tarefa["id"]))
                    self._historico_11g()
                    self.enviar("chat_atual", atual)
            except (OSError, ValueError, __import__("sqlite3").Error) as erro:
                self.memoria.chat_id = anterior
                self.enviar("chat_falha", str(erro))
            self.enviar("chats_lateral_11d", self.memoria.resumo_chats_11d())
            self.enviar("modo", self.modo)
            return
        if tipo == "historico":
            assert self.memoria is not None
            self._historico_11g()
            return
        if tipo == "memorias":
            assert self.memoria is not None
            self.enviar("memorias", self.memoria.listar_fatos())
            return

    def _capturar(self, continuo: bool) -> None:
        self.enviar("estado", "Ouvindo..." + (" diga Maestro" if self.ativacao and continuo else ""))
        try:
            frase = self.microfone.ouvir(
                self.parar_escuta,
                ativacao=self.ativacao if continuo else False,
                tempo_max=None if continuo else 20.0,
                ao_ativar=(lambda: self.enviar("estado", "Nome reconhecido: diga sua pergunta..."))
                if continuo and self.ativacao else None,
                ao_reconhecer=(lambda texto: self.enviar("escuta_diagnostico", texto))
                if continuo and self.ativacao else None,
                ao_parcial=(lambda texto: self.enviar("escuta_parcial", texto))
                if continuo and self.ativacao else None,
                ao_ignorar=(lambda texto: self.enviar("escuta_ignorada", texto))
                if continuo and self.ativacao else None,
                ao_abertura=(lambda texto: self.enviar("microfone_aberto", texto))
                if continuo and self.ativacao else None,
            )
        except RuntimeError as erro:
            self.enviar("erro", str(erro))
            self.continuo = False
            self.enviar("continuo", False)
            self.enviar("modo_escuta", "desligado")
            self.enviar("estado", "Microfone indisponível")
            return
        if self.parar_escuta.is_set():
            self.enviar("estado", "Microfone desligado")
            return
        if frase:
            self.enviar("mensagem", ("Você", frase))
            self._processar(frase, origem="voz")
        else:
            self.enviar("estado", "Ouvindo..." if continuo else "Pronta para conversar")

    def _responder(self, texto: str, avaliacao_11i=None) -> float:
        texto = remover_emojis(texto)
        self.enviar("mensagem", ("Maestro", texto, avaliacao_11i))
        assert self.voz is not None
        if not self.voz.ativa and not self.voz_desligada_pelo_usuario:
            try:
                self.voz.ativar()
                self.enviar("voz", self.voz.ativa)
            except Exception as erro:
                self.enviar("aviso", f"A resposta apareceu, mas a voz não iniciou: {erro}")
        if not self.voz.ativa:
            self.enviar("estado", "Voz desligada — resposta somente em texto")
            return 0.0
        self.enviar("estado", "Falando...")
        inicio = time.perf_counter()
        try:
            self.voz.falar(texto)
        except Exception as erro:
            self.enviar("aviso", f"Não consegui reproduzir a voz: {erro}")
        self.enviar("estado", "Pronta para conversar")
        return time.perf_counter() - inicio

    def _processar(self, texto: str, origem: str, confirmado: bool = False) -> None:
        # FASE90I_AULA
        if origem == "texto" and texto.strip().casefold().split(maxsplit=1)[:1] == ["/aula"]:
            from pathlib import Path as _Path
            import subprocess as _sp
            import json as _json
            partes = texto.strip().split(maxsplit=1)
            if len(partes) == 1 or len(partes[1]) > 300:
                self._responder("Use /aula seguido de um tema curto, por exemplo /aula print.")
                return
            self.enviar("estado", "Preparando aula com a sua biblioteca...")
            base = _Path.home() / "Maestro_Ambientes"
            try:
                processo = _sp.run(
                    [str((Path.home() / "Maestro_Ambiente_Linux" / "venv" / "bin" / "python")), "-I", "-B", "-X", "utf8",
                     str(base / "langgraph_chat_90I" / "aula90i.py"), str(_Path(__file__).resolve().parent)],
                    input=_json.dumps(partes[1]), capture_output=True, encoding="utf-8",
                    errors="replace", timeout=360, creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0))
                if processo.returncode:
                    raise RuntimeError("Falha na consulta local")
                resposta = _json.loads(processo.stdout.strip().splitlines()[-1])
                if not isinstance(resposta, str) or not resposta.strip():
                    raise ValueError("Resposta inválida")
            except Exception:
                resposta = "A aula não pôde ser preparada. Confira o Ollama local e tente novamente."
            self._responder(resposta)
            return
        assert self.memoria is not None
        assert self.voz is not None
        texto = texto.strip()
        if not texto:
            return
        # Aceita perguntas como 'Maestro, que horas são?'.
        texto = re.sub(r"^maestro[\s,:;.!?]+", "", texto,
                       flags=re.IGNORECASE).strip()
        if not texto:
            return
        comando = normalizar(texto)
        comando_bruto = texto.casefold()
        if comando in ("pare de ouvir", "para de ouvir", "parar de ouvir",
                       "desligar microfone", "desligue o microfone") or comando_bruto in ("/parar", "/escuta off"):
            self.continuo = False
            self.enviar("continuo", False)
            self.enviar("modo_escuta", "desligado")
            self._responder("Escuta contínua desligada.")
            return
        if comando_bruto in ("/continuo", "/maestro"):
            self.continuo = True
            self.ativacao = comando_bruto == "/maestro"
            self.enviar("continuo", True)
            self.enviar("modo_escuta", "nome" if self.ativacao else "livre")
            self._responder("Escuta por nome ativada. Diga Maestro e faça a pergunta."
                           if self.ativacao else "Escuta contínua ativada.")
            return
        if comando_bruto in ("/rapido", "/rápido", "/detalhado"):
            self.modo = "detalhado" if comando_bruto == "/detalhado" else "rapido"
            self.enviar("modo", self.modo)
            self._responder("Modo detalhado ativado." if self.modo == "detalhado" else "Modo rápido ativado.")
            return
        if comando_bruto == "/testevoz":
            if not self.voz.ativa:
                try:
                    self.voz.ativar()
                    self.voz_desligada_pelo_usuario = False
                    self.enviar("voz", self.voz.ativa)
                except Exception as erro:
                    self.enviar("erro", f"Não consegui ativar a voz: {erro}")
                    return
            self._responder("Teste de voz. Agora você deve me ouvir falando.")
            return
        if comando_bruto in ("/voz", "/voz on"):
            if not self.voz.ativa:
                try:
                    self.voz.ativar()
                    self.voz_desligada_pelo_usuario = False
                except Exception as erro:
                    self.enviar("erro", f"Não consegui ativar a voz: {erro}")
            else:
                self.voz_desligada_pelo_usuario = False
            self.enviar("voz", self.voz.ativa)
            self._responder("Voz ativada.")
            return
        if comando_bruto in ("/voz off", "/voz desligar"):
            self.voz.desativar()
            self.voz_desligada_pelo_usuario = True
            self.enviar("voz", False)
            self._responder("Voz desativada.")
            return
        if comando_bruto == "/desempenho":
            self.medir = not self.medir
            self._responder("Medição de desempenho ligada." if self.medir else "Medição de desempenho desligada.")
            return
        if comando_bruto == "/status":
            self._responder(
                f"Modelo {MODELO}; modo {self.modo}; voz "
                f"{'ligada' if self.voz.ativa else 'desligada'}; "
                f"escuta {'contínua' if self.continuo else 'desligada'}."
            )
            return
        if comando_bruto == "/ajuda":
            self._responder("Digite sua pergunta ou use os botões Microfone e Escuta contínua. "
                            "Também aceito /rapido, /detalhado, /memorias e /testevoz.")
            return
        if comando_bruto == "/memorias":
            self.enviar("memorias", self.memoria.listar_fatos())
            self._responder("Abri sua lista de memórias.")
            return
        if comando_bruto == "/ouvir":
            self.entrada.put({"tipo": "ouvir"})
            return
        if comando.startswith("lembre que "):
            # Corte no texto original, preservando acentos da memória.
            fato = re.sub(r"^lembre que\s+", "", texto, flags=re.IGNORECASE).strip()
            if 1 <= len(fato) <= 300:
                self.memoria.guardar_fato(fato)
                self._responder("Guardei essa informação na memória local.")
            else:
                self._responder("A lembrança deve ter até 300 caracteres.")
            return
        if comando_bruto.startswith("/apagar "):
            if not confirmado or origem != "texto":
                self._responder("Para apagar uma memória, confirme a operação na janela.")
                return
            try:
                numero = int(texto.split(maxsplit=1)[1])
            except ValueError:
                self._responder("Informe o número da memória, por exemplo /apagar 3.")
                return
            ok = self.memoria.apagar_fato(numero)
            self._responder("Memória apagada." if ok else "Não encontrei essa memória.")
            return
        if comando_bruto in ("/esquecer tudo", "/limpar historico"):
            if not confirmado or origem != "texto":
                self._responder("Para apagar dados, confirme a operação na janela.")
                return
            if comando_bruto == "/esquecer tudo":
                self.memoria.apagar_fatos()
                self._responder("Memórias apagadas.")
            else:
                self.memoria.limpar_historico()
                self._responder("Histórico de conversas apagado.")
            return
        if pergunta_sobre_horas(texto):
            self._responder(resposta_de_horas())
            return
        # Mantém a lista restrita de programas permitidos da 0.8.
        conversoes = {
            "abra o bloco de notas": "abrir bloco de notas",
            "abra a calculadora": "abrir calculadora",
            "abra o explorador": "abrir explorador",
        }
        chave = conversoes.get(comando, comando)
        if chave in APLICATIVOS_PERMITIDOS:
            try:
                subprocess.Popen(APLICATIVOS_PERMITIDOS[chave])
                self._responder("Solicitei a abertura do aplicativo ao sistema.")
            except OSError as erro:
                self._responder(f"Não consegui abrir o aplicativo: {erro}")
            return
        if comando_bruto in ("/sair", "sair", "tchau"):
            self._responder("Até logo! Para fechar a janela, clique no X.")
            return

        self.enviar("estado", "Pensando...")
        inicio = time.perf_counter()
        cancelar = threading.Event()
        self._iniciar_stream_11f(cancelar)
        try:
            try:
                resposta = _perguntar_11j(texto, self.memoria, modo=self.modo,
                    ao_trecho=lambda parcial: self.enviar("stream_11e", parcial),
                    cancelar_stream=cancelar)
            finally:
                # Fecha a janela de cancelamento antes de gravar o par no banco.
                with self._lock_stream_11f:
                    self._cancelar_stream_11f = None
                    cancelada = cancelar.is_set()
                self.enviar("stream_fim_11e")
        except (RuntimeError, ValueError, json.JSONDecodeError) as erro:
            if not cancelada:
                self.enviar("erro", str(erro))
                self.enviar("estado", "Pronta para conversar")
                return
        if cancelada:
            # Não grava nem reproduz uma prévia cancelada. Desliga escuta automática.
            self.continuo = False
            self.enviar("continuo", False)
            self.enviar("modo_escuta", "desligado")
            self.enviar("mensagem", ("Maestro", "Geração interrompida. Resposta incompleta não salva."))
            self.enviar("estado", "Pronta para conversar")
            return
        tempo_ia = time.perf_counter() - inicio
        # Mantém histórico, avaliações, exibição e fala com o mesmo texto.
        resposta = remover_emojis(resposta)
        self.memoria.guardar_par(texto, resposta)
        self.enviar("chats_lateral_11d", self.memoria.resumo_chats_11d())
        par_avaliacao = None
        try:
            itens = _avaliacao_11i.mensagens_avaliaveis(self.memoria, limite=2)
            candidato = itens[-1].get('avaliacao_11i') if itens else None
            if candidato and candidato[3:] == (texto, resposta):
                par_avaliacao = candidato
        except Exception:
            pass  # Avaliações jamais impedem a resposta principal.
        tempo_fala = self._responder(resposta, par_avaliacao)
        self.enviar("par_11g", self.memoria.ultimo_par_11g())
        if self.medir:
            self.enviar("desempenho", f"IA: {tempo_ia:.1f}s  •  Fala: {tempo_fala:.1f}s")


class _PainelCurvo11K1(tk.Frame):
    """Fundo arredondado, mantendo widgets Tk nativos e selecionaveis."""
    def __init__(self, parent, cor, raio=16, borda=None, **kwargs):
        super().__init__(parent, bg=cor, bd=0, highlightthickness=0, **kwargs)
        self._cor_curva = cor
        self._raio_curva = raio
        self._borda_curva = borda
        self._fundo_curva = tk.Canvas(self, bg=parent.cget("bg"), bd=0,
                                     highlightthickness=0, takefocus=False)
        self._fundo_curva.place(x=0, y=0, relwidth=1, relheight=1, bordermode="outside")
        self.tk.call("lower", self._fundo_curva._w)
        self.bind("<Configure>", self._desenhar_curva, add="+")

    def _desenhar_curva(self, evento):
        c = self._fundo_curva
        w, h = evento.width, evento.height
        if w < 4 or h < 4:
            return
        r = min(self._raio_curva, w/2-1, h/2-1)
        x1, y1, x2, y2 = 1, 1, w-1, h-1
        c.delete("curva")
        c.create_polygon(x1+r,y1, x1+r,y1, x2-r,y1, x2-r,y1, x2,y1,
                         x2,y1+r, x2,y1+r, x2,y2-r, x2,y2-r, x2,y2,
                         x2-r,y2, x2-r,y2, x1+r,y2, x1+r,y2, x1,y2,
                         x1,y2-r, x1,y2-r, x1,y1+r, x1,y1+r, x1,y1,
                         smooth=True, splinesteps=24, fill=self._cor_curva,
                         outline=self._borda_curva or self._cor_curva,
                         width=1, tags="curva")
        self.tk.call("lower", c._w)


class _HistoricoCurvo11K2(tk.Canvas):
    """Lista de chats com selecao arredondada, rolagem e teclado."""
    def __init__(self, parent):
        super().__init__(parent, bg=SIDE, bd=0, highlightthickness=0,
                         height=132, width=1, yscrollincrement=22, takefocus=True)
        self._itens = []
        self._sel = None
        self._redesenho = None
        self._altura = 22
        self.bind("<Configure>", lambda e: self._agendar())
        self.bind("<Button-1>", self._clicar)
        self.bind("<Up>", lambda e: self._mover(-1))
        self.bind("<Down>", lambda e: self._mover(1))
        for evento in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind(evento, self._rodar)

    def delete(self, primeiro, ultimo=None):
        if primeiro == 0 and ultimo == "end":
            self._itens.clear(); self._sel = None; self.yview_moveto(0)
            self._agendar()
        else:
            return super().delete(primeiro)

    def insert(self, indice, texto):
        self._itens.append({"texto": texto, "fg": WHITE, "bg": SIDE})
        self._agendar()

    def itemconfig(self, indice, **kwargs):
        i = len(self._itens)-1 if indice == "end" else int(indice)
        self._itens[i].update(kwargs)
        self._agendar()

    def curselection(self):
        return () if self._sel is None else (self._sel,)

    def _agendar(self):
        if self._redesenho is None:
            self._redesenho = self.after_idle(self._desenhar)

    def _desenhar(self):
        from tkinter import font as tkfont
        self._redesenho = None
        super().delete("linhas")
        w = max(20, self.winfo_width())
        f = tkfont.Font(root=self, font=(FONT, 10))
        for i, item in enumerate(self._itens):
            y = i*self._altura
            cor = "#303030" if i == self._sel else item["bg"]
            if cor != SIDE:
                r=8; x=1; z=w-2; a=y+1; b=y+self._altura-1
                self.create_polygon(x+r,a,x+r,a,z-r,a,z-r,a,z,a,z,a+r,z,a+r,
                    z,b-r,z,b-r,z,b,z-r,b,z-r,b,x+r,b,x+r,b,x,b,x,b-r,x,b-r,
                    x,a+r,x,a+r,x,a,smooth=True,splinesteps=16,fill=cor,outline="",tags="linhas")
            texto=item["texto"]
            if f.measure(texto)>w-14:
                while texto and f.measure(texto+"…")>w-14:
                    texto=texto[:-1]
                texto += "…"
            self.create_text(8,y+self._altura/2,text=texto,anchor="w",fill=item["fg"],font=(FONT,10),tags="linhas")
        self.configure(scrollregion=(0,0,w,max(self.winfo_height(),len(self._itens)*self._altura)))

    def _clicar(self, evento):
        self.focus_set()
        i=int(self.canvasy(evento.y)//self._altura)
        if 0<=i<len(self._itens):
            self._sel=i; self._agendar()

    def _mover(self, passo):
        if self._itens:
            self._sel=max(0,min(len(self._itens)-1,(self._sel if self._sel is not None else -1)+passo))
            total=max(self.winfo_height(),len(self._itens)*self._altura)
            y=self._sel*self._altura
            inicio=self.canvasy(0)
            if y<inicio: self.yview_moveto(y/total)
            elif y+self._altura>inicio+self.winfo_height():
                self.yview_moveto((y+self._altura-self.winfo_height())/total)
            self._agendar()
        return "break"

    def _rodar(self, evento):
        delta=getattr(evento,"delta",0)
        num=getattr(evento,"num",0)
        passo=(-max(1,abs(delta)//120) if delta>0 else max(1,abs(delta)//120)) if delta else (-1 if num==4 else 1)
        self.yview_scroll(passo*2,"units")
        return "break"


class MaestroGUI(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Maestro Local — IA personalizada")
        self.geometry("1080x730")
        self.minsize(800, 570)
        self.configure(bg=BG)
        self.protocol("WM_DELETE_WINDOW", self.fechar)

        self.entrada_worker: queue.Queue = queue.Queue()
        self.eventos: queue.Queue = queue.Queue()
        self.motor = MotorMaestro(self.entrada_worker, self.eventos)
        self.escuta_ativa = False
        self.modo_escuta = "desligado"  # desligado, livre, nome
        self.voz_ativa = False
        self.status = tk.StringVar(value="Iniciando o Maestro...")
        self.modo_var = tk.StringVar(value="rapido")
        self.diagnostico_voz = tk.StringVar(value="Ative Chamar Maestro e diga: Maestro, que horas são?")

        self._chat_pendente = False
        self._par_11g = None
        self._botoes_11g = None
        self.chat_titulo = tk.StringVar(value="Histórico original")
        self._construir_interface()
        self.after_idle(self._titulo_escuro_11k2)
        self.motor.start()
        self.after(100, self._verificar_eventos)
        # FASE17_3_PAINEL: somente telemetria volátil, na thread Tk.
        from maestro_progresso_173 import attach as _attach_173
        _attach_173(self)

    def _titulo_escuro_11k2(self):
        # DWM opcional; nao substitui a janela nativa nem seus controles.
        import sys
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes
            get_parent = ctypes.windll.user32.GetParent
            get_parent.argtypes = [wintypes.HWND]
            get_parent.restype = wintypes.HWND
            hwnd = get_parent(self.winfo_id()) or self.winfo_id()
            valor = ctypes.c_int(1)
            dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute
            dwm.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
            dwm.restype = ctypes.c_long
            if dwm(hwnd,20,ctypes.byref(valor),ctypes.sizeof(valor)) != 0:
                dwm(hwnd,19,ctypes.byref(valor),ctypes.sizeof(valor))
        except Exception:
            pass

    def _icone_lateral_11k2(self, tipo):
        # Pequenos icones de linha, gerados localmente; sem fonte de simbolos.
        if not hasattr(self,"_icones_11k2"): self._icones_11k2={}
        if tipo in self._icones_11k2: return self._icones_11k2[tipo]
        f=tk.PhotoImage(master=self,width=18,height=18)
        def linha(a,b):
            x,y=a; u,v=b; n=max(abs(u-x),abs(v-y),1)
            for i in range(n+1):
                f.put("#D4AF37",(round(x+(u-x)*i/n),round(y+(v-y)*i/n)))
        formas={
          "novo":[[(3,9),(15,9)],[(9,3),(9,15)]],
          "chat":[[(3,3),(15,3),(15,12),(8,12),(4,15),(4,12),(3,12),(3,3)]],
          "projeto":[[(2,5),(7,5),(8,7),(16,7),(15,14),(2,14),(2,5)]],
          "livro":[[(2,4),(8,5),(8,14),(2,13),(2,4)],[(9,5),(15,4),(15,13),(9,14)]],
          "busca":[[(5,3),(10,3),(13,6),(13,10),(10,13),(5,13),(2,10),(2,6),(5,3)],[(12,12),(16,16)]],
          "aula":[[(2,7),(9,3),(16,7),(9,11),(2,7)],[(5,9),(5,13),(9,15),(13,13),(13,9)]],
          "agentes":[[(9,2),(15,6),(9,10),(3,6),(9,2)],[(3,10),(9,14),(15,10)]],
          "estrela":[[(9,2),(11,7),(16,7),(12,10),(14,15),(9,12),(4,15),(6,10),(2,7),(7,7),(9,2)]]}
        for caminho in formas[tipo]:
            for a,b in zip(caminho,caminho[1:]): linha(a,b)
        self._icones_11k2[tipo]=f
        return f

    def _botao(self, parent, texto, comando, cor=BUTTON, **kwargs):
        lateral = getattr(parent, "_menu_11k", False)
        if lateral and cor == BUTTON:
            cor = SIDE
        b = tk.Button(parent, text=texto, command=comando, bg=cor,
                      fg=WHITE, activebackground="#303030", activeforeground=WHITE,
                      font=(FONT, 10) if lateral else (FONT, 10, "bold"), borderwidth=0,
                      highlightthickness=0, cursor="hand2", relief="flat", padx=10,
                      pady=4 if lateral else 7, **kwargs)
        if lateral:
            nomes={"Novo chat":"novo", "Conversas salvas":"chat", "Projetos":"projeto", "Biblioteca":"livro",
                   "Consultar fontes RAG":"busca", "Aula com IA":"aula", "Agentes e integrações":"agentes", "Avaliações":"estrela"}
            for nome, tipo in nomes.items():
                if texto.endswith(nome):
                    b.configure(text="  "+nome, image=self._icone_lateral_11k2(tipo), compound="left")
                    break
            def entrar(_e):
                b._fundo_hover_11k1 = b.cget("bg")
                if b.cget("state") != "disabled" and b.cget("bg") == SIDE:
                    b.configure(bg="#242424")
            def sair(_e):
                if b.cget("bg") == "#242424":
                    b.configure(bg=getattr(b,"_fundo_hover_11k1",SIDE))
            b.bind("<Enter>", entrar, add="+")
            b.bind("<Leave>", sair, add="+")
        return b

    def _icone_compositor_11k1(self, parent, tipo, comando):
        # Imagens locais em memoria, sem fontes ou bibliotecas adicionais.
        tamanho = 34
        foto = tk.PhotoImage(master=self, width=tamanho, height=tamanho)
        fundo = PANEL
        preenchimento = "#EEEEEE" if tipo != "anexo" else "#303030"
        tinta = "#161616" if tipo != "anexo" else WHITE
        for y in range(tamanho):
            for x in range(tamanho):
                if (x-16.5)**2+(y-16.5)**2 <= 15.7**2:
                    foto.put(preenchimento, (x,y))
        def ponto(x,y):
            foto.put(tinta,(x,y,x+2,y+2))
        if tipo == "enviar":
            for y in range(10,24): ponto(16,y)
            for i in range(7):
                ponto(16-i,10+i); ponto(16+i,10+i)
        elif tipo == "parar":
            foto.put(tinta,(11,11,23,23))
        else:
            for i in range(10,24): ponto(16,i); ponto(i,16)
        b=tk.Button(parent,image=foto,command=comando,bg=fundo,activebackground=fundo,
                    bd=0,highlightthickness=0,relief="flat",cursor="hand2",takefocus=True)
        b._imagem_11k1=foto
        b._acao_visual_11k1=tipo
        return b

    def _estado_parar_11k1(self, estado):
        self.btn_parar_11f.configure(state=estado)
        if estado == "normal":
            self._btn_enviar_11k1.pack_forget()
            self.btn_parar_11f.pack(side="right")
        else:
            self.btn_parar_11f.pack_forget()
            self._btn_enviar_11k1.pack(side="right")

    def _placeholder_11k1(self):
        if self.campo.get("1.0", "end-1c"):
            self._dica_campo_11k1.place_forget()
        else:
            self._dica_campo_11k1.place(x=10,y=6)
            self._dica_campo_11k1.lift()

    def _construir_interface(self) -> None:
        # FASE10_0C: tema escuro local, sem alterar o motor.
        estilo = ttk.Style(self)
        estilo.theme_use("clam")
        estilo.configure("Maestro.TCombobox", fieldbackground=PANEL, background=BUTTON,
                         foreground=WHITE, arrowcolor=WHITE, bordercolor="#414141",
                         lightcolor=BUTTON, darkcolor=BUTTON, insertcolor=WHITE)
        estilo.map("Maestro.TCombobox", fieldbackground=[("readonly", PANEL)],
                   foreground=[("readonly", WHITE)],
                   selectbackground=[("readonly", PANEL)], selectforeground=[("readonly", WHITE)])
        self.option_add("*TCombobox*Listbox.background", PANEL)
        self.option_add("*TCombobox*Listbox.foreground", WHITE)
        self.option_add("*TCombobox*Listbox.selectBackground", "#444444")
        self.option_add("*TCombobox*Listbox.selectForeground", WHITE)
        estilo.configure("Maestro.Vertical.TScrollbar", background="#555555",
                         troughcolor=BG, bordercolor=BG, arrowcolor=WHITE,
                         lightcolor="#555555", darkcolor="#555555")
        estilo.map("Maestro.Vertical.TScrollbar", background=[("active", "#666666")])
        estilo.configure("Maestro.Vertical.TScrollbar", arrowsize=5, width=5,
                         background="#353535", lightcolor="#353535", darkcolor="#353535",
                         gripcount=0, borderwidth=0)
        estilo.layout("Maestro.Vertical.TScrollbar", [
            ("Vertical.Scrollbar.trough", {"sticky":"ns", "children":[
                ("Vertical.Scrollbar.thumb", {"expand":"1", "sticky":"nswe"})]})])
        base = tk.Frame(self, bg=BG)
        base.pack(fill="both", expand=True)

        # FASE10_0D: menu lateral com rolagem independente.
        moldura_lateral = tk.Frame(base, bg=SIDE, width=270)
        moldura_lateral.pack(side="left", fill="y")
        moldura_lateral.pack_propagate(False)
        self.canvas_lateral = tk.Canvas(moldura_lateral, bg=SIDE, bd=0, highlightthickness=0)
        barra_lateral = ttk.Scrollbar(moldura_lateral, orient="vertical",
                                    command=self.canvas_lateral.yview,
                                    style="Maestro.Vertical.TScrollbar")
        barra_lateral.pack(side="right", fill="y")
        self.canvas_lateral.pack(side="left", fill="both", expand=True)
        self.canvas_lateral.configure(yscrollcommand=barra_lateral.set)
        lateral = tk.Frame(self.canvas_lateral, bg=SIDE)
        lateral._menu_11k = True
        janela_lateral = self.canvas_lateral.create_window((0, 0), window=lateral, anchor="nw")
        lateral.bind("<Configure>", lambda _e: self.canvas_lateral.configure(
            scrollregion=self.canvas_lateral.bbox("all")))
        self.canvas_lateral.bind("<Configure>", lambda e: self.canvas_lateral.itemconfigure(
            janela_lateral, width=e.width))
        # FASE10_0B: identidade visual; sem alteracoes no motor.
        from pathlib import Path
        marca = tk.Frame(lateral, bg=SIDE)
        marca.pack(fill="x", padx=12, pady=(12, 10))
        self.logo_maestro = tk.PhotoImage(
            master=self, file=str(Path(__file__).resolve().with_name("maestro_logo_10_0b.png")))
        tk.Label(marca, image=self.logo_maestro, bg=SIDE, bd=0).pack(
            side="left", padx=(0, 6))
        assinatura = tk.Frame(marca, bg=SIDE)
        assinatura.pack(side="left", fill="x", expand=True)
        tk.Label(assinatura, text="Maestro", bg=SIDE, fg="#D9B65C",
                 font=("Segoe Script", 16, "bold"), bd=0).pack(anchor="w")
        tk.Label(assinatura, text="IA personalizada", bg=SIDE, fg=MUTED,
                 font=(FONT, 9), bd=0).pack(anchor="w")

        # FASE11_0D: historico lateral, sem consultar SQLite na thread Tk.
        self._chats_11d = []
        self._ativo_11d = 0
        self._linhas_11d = []
        self._botao(lateral, "＋  Novo chat", self._novo_chat_11c, anchor="w").pack(fill="x", padx=12, pady=2)
        self._busca_11d = tk.StringVar()
        tk.Label(lateral, text="⌕  Buscar conversas salvas", bg=SIDE, fg=MUTED, font=(FONT, 10)).pack(anchor="w", padx=12, pady=(10, 3))
        busca_curva = _PainelCurvo11K1(lateral, "#202020", raio=12, padx=11, pady=5)
        busca_curva.pack(fill="x", padx=12)
        tk.Entry(busca_curva, textvariable=self._busca_11d, bg="#202020", fg=WHITE,
                 insertbackground=WHITE, relief="flat", bd=0, highlightthickness=0,
                 font=(FONT, 10)).pack(fill="x")
        area_chats = tk.Frame(lateral, bg=SIDE)
        area_chats.pack(fill="x", padx=12, pady=6)
        self._lista_11d = _HistoricoCurvo11K2(area_chats)
        barra_chats = ttk.Scrollbar(area_chats, command=self._lista_11d.yview, orient="vertical", style="Maestro.Vertical.TScrollbar")
        self._lista_11d.configure(yscrollcommand=barra_chats.set)
        barra_chats.pack(side="right", fill="y")
        self._lista_11d.pack(side="left", fill="both", expand=True)
        self._lista_11d.bind("<Double-Button-1>", self._abrir_11d)
        self._lista_11d.bind("<Return>", self._abrir_11d)
        acoes = tk.Frame(lateral, bg=SIDE)
        acoes.pack(fill="x", padx=12, pady=(0, 8))
        for nome, funcao in (("Abrir", self._abrir_11d), ("Renomear", self._renomear_11d), ("Excluir", self._excluir_11d)):
            tk.Button(acoes, text=nome, command=funcao, bg=SIDE, fg=MUTED, activebackground="#303030", activeforeground=WHITE, bd=0, highlightthickness=0, relief="flat", font=(FONT, 9), padx=5, pady=3).pack(side="left", expand=True, fill="x", padx=1)
        self._busca_11d.trace_add("write", lambda *_: self._renderizar_chats_11d())
        tk.Frame(lateral, bg="#343434", height=1).pack(fill="x", padx=12, pady=(5, 8))
        tk.Label(lateral, text="FERRAMENTAS", bg=SIDE, fg=MUTED,
                 font=(FONT, 9, "bold")).pack(anchor="w", padx=14, pady=(0, 4))
        # FASE10_0K: atalhos para os recursos locais existentes.
        for rotulo, acao in (
            ("▤  Conversas salvas", self._listar_chats_11c),
            ("▣  Projetos", self._abrir_projetos_k),
            ("▤  Biblioteca", self._abrir_biblioteca_k),
            ("⌕  Consultar fontes RAG", self._painel_rag_11j),
            ("▸  Aula com IA", self._aula_k),
            ("◈  Agentes e integrações", self._integracoes_k),
            ("★  Avaliações", self._avaliacoes_11i),
        ):
            self._botao(lateral, rotulo, acao, anchor="w").pack(fill="x", padx=12, pady=0)
        tk.Frame(lateral, bg="#343434", height=1).pack(fill="x", padx=16, pady=6)
        tk.Label(lateral, text="TAMANHO DAS RESPOSTAS", bg=SIDE, fg=MUTED,
                 font=(FONT, 9, "bold")).pack(anchor="w", padx=16, pady=(0, 7))
        modo_curvo = _PainelCurvo11K1(lateral, "#242424", raio=12, padx=10, pady=3)
        modo_curvo.pack(fill="x", padx=12)
        modo_rotulo = tk.StringVar(value="Rápido")
        def sincronizar_modo(*_):
            modo_rotulo.set("Detalhado" if self.modo_var.get()=="detalhado" else "Rápido")
        def escolher_modo(valor):
            self.modo_var.set(valor)
            self.alterar_modo()
        self.modo_var.trace_add("write", sincronizar_modo)
        combo = tk.Menubutton(modo_curvo, textvariable=modo_rotulo, bg="#242424", fg=WHITE,
                 activebackground="#303030", activeforeground=WHITE, bd=0, highlightthickness=0,
                 relief="flat", font=(FONT,10), anchor="w", indicatoron=True, takefocus=True)
        menu = tk.Menu(combo, tearoff=False, bg=PANEL, fg=WHITE, activebackground="#404040", activeforeground=WHITE)
        menu.add_command(label="Rápido", command=lambda: escolher_modo("rapido"))
        menu.add_command(label="Detalhado", command=lambda: escolher_modo("detalhado"))
        combo.configure(menu=menu)
        combo.pack(fill="x", ipady=3)
        sincronizar_modo()
        # FASE10_0E: mesmos comandos e estados, agora no menu lateral.
        self.btn_ouvir = self._botao(lateral, "🎙  Ouvir uma pergunta", self.ouvir_uma, anchor="w")
        self.btn_ouvir.pack(fill="x", padx=12, pady=(10, 3))
        self.btn_continuo = self._botao(lateral, "◉  Escuta contínua: DESL.", self.alternar_continuo, anchor="w")
        self.btn_continuo.pack(fill="x", padx=12, pady=3)
        self.btn_voz = self._botao(lateral, "◖  Voz: iniciando", self.alternar_voz, anchor="w")
        self.btn_voz.pack(fill="x", padx=12, pady=3)
        self.btn_nome = self._botao(lateral, "✦  Chamar Maestro: DESL.", self.alternar_ativacao, anchor="w")
        self.btn_nome.pack(fill="x", padx=12, pady=3)
        tk.Label(lateral, textvariable=self.diagnostico_voz,
                 bg=SIDE, fg=MUTED, font=(FONT, 9), anchor="w", justify="left",
                 wraplength=210).pack(fill="x", padx=15, pady=(4, 6))
        self._botao(lateral, "▤  Histórico", self.recarregar_historico, anchor="w").pack(
            fill="x", padx=12, pady=3)
        self._botao(lateral, "⌕  Buscar na conversa", self._buscar_conversa, anchor="w").pack(
            fill="x", padx=12, pady=3)
        self._botao(lateral, "◈  Minhas memórias", self.mostrar_memorias, anchor="w").pack(
            fill="x", padx=12, pady=3)
        self._botao(lateral, "?  Comandos", self.mostrar_ajuda, anchor="w").pack(
            fill="x", padx=12, pady=3)

        self._botao(lateral, "⚙  Configurações", self._configuracoes_k, anchor="w").pack(
            fill="x", padx=12, pady=(10, 3))
        self._botao(lateral, "ⓘ  Sobre", self._sobre_interface, anchor="w").pack(
            fill="x", padx=12, pady=(12, 3))
        tk.Label(lateral, text="Modelo: " + MODELO, bg=SIDE, fg=MUTED,
                 font=(FONT, 9), wraplength=220).pack(padx=12, pady=(5, 15))

        corpo = tk.Frame(base, bg=BG)
        corpo.pack(side="left", fill="both", expand=True)
        # FASE11_0K: cabecalho adaptavel e menu recolhivel.
        cab = tk.Frame(corpo, bg=BG)
        cab.pack(fill="x", padx=18, pady=(10, 8))
        self._lateral_11k = moldura_lateral
        self._corpo_11k = corpo
        self._menu_aberto_11k = True
        self._btn_menu_11k = self._botao(cab, "☰  Menu", self._alternar_menu_11k, cor=BG)
        self._btn_menu_11k.pack(side="left", anchor="n", padx=(0, 12))
        titulos = tk.Frame(cab, bg=BG)
        titulos.pack(side="left", fill="both", expand=True)
        titulo = tk.Label(titulos, textvariable=self.chat_titulo, bg=BG, fg=WHITE,
                          font=(FONT, 15, "bold"), anchor="w", justify="left")
        titulo.pack(fill="x", anchor="w")
        self.status_label = tk.Label(titulos, textvariable=self.status, bg=BG,
                                     fg=TEAL, font=(FONT, 9), anchor="w", justify="left")
        self.status_label.pack(fill="x", anchor="w", pady=(2, 0))
        def largura_cab(e):
            largura = max(80, e.width - 6)
            for item in (titulo, self.status_label):
                if int(item.cget("wraplength")) != largura:
                    item.configure(wraplength=largura)
        titulos.bind("<Configure>", largura_cab)

        divisao = tk.Frame(corpo, height=1, bg="#303030")
        divisao.pack(fill="x")
        conversa = tk.Frame(corpo, bg=BG)
        conversa.pack(fill="both", expand=True, padx=(14, 10), pady=(10, 6))
        self.canvas = tk.Canvas(conversa, bg=BG, highlightthickness=0, bd=0)
        barra = ttk.Scrollbar(conversa, orient="vertical", command=self._rolar_chat_barra,
                              style="Maestro.Vertical.TScrollbar")
        self.canvas.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.msgs = tk.Frame(self.canvas, bg=BG)
        self.janela_msgs = self.canvas.create_window((0, 0), window=self.msgs, anchor="nw")
        self.msgs.bind("<Configure>", lambda _e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        # FASE10_0FG: texto selecionavel e rolagem por area.
        self._seguir_chat = True
        self._layout_chat_id = None
        self.canvas.bind("<Configure>", self._ao_redimensionar_chat)
        for widget in (conversa, barra, self.canvas, self.msgs):
            self._vincular_rolagem_chat(widget)
        self._mensagem("Maestro", "Olá! Sou o Maestro. Digite uma mensagem, use o microfone "
                       "ou ative o botão Chamar Maestro. Funciono localmente.")

        controle = tk.Frame(corpo, bg=BG)
        controle.pack(fill="x", padx=18, pady=(2, 8))
        # FASE10_0H: compositor multilinha, sem alterar o motor.
        controle_in = _PainelCurvo11K1(controle, PANEL, raio=26, borda="#383838", padx=19, pady=12)
        controle_in.pack(fill="x")
        self._campo_layout_id = None
        self.campo = tk.Text(controle_in, bg=PANEL, fg=WHITE,
                             insertbackground=WHITE, relief="flat", bd=0,
                             font=(FONT, 12), wrap="word", height=2, width=1,
                             padx=10, pady=7, undo=True, highlightthickness=0,
                             selectbackground="#555555", selectforeground=WHITE)
        self.campo.pack(fill="x", expand=True)
        self._dica_campo_11k1 = tk.Label(self.campo, text="Pergunte ao Maestro...", bg=PANEL,
                                        fg=MUTED, font=(FONT, 12), cursor="xterm", bd=0)
        self._dica_campo_11k1.bind("<Button-1>", lambda _e: self.campo.focus_set())
        self._placeholder_11k1()
        acoes = tk.Frame(controle_in, bg=PANEL)
        acoes.pack(fill="x", padx=4, pady=(0, 1))
        # FASE11_0A: anexos de texto revisaveis antes do envio.
        self._btn_anexo_11k1 = self._icone_compositor_11k1(acoes, "anexo", self._anexar_arquivo_11a)
        self._btn_anexo_11k1.pack(side="left")
        self._btn_enviar_11k1 = self._icone_compositor_11k1(acoes, "enviar", self.enviar_texto)
        self.btn_parar_11f = self._icone_compositor_11k1(acoes, "parar", self._parar_geracao_11f)
        self._estado_parar_11k1("disabled")
        self.campo.bind("<Return>", self._enviar_por_enter)
        self.campo.bind("<Shift-Return>", self._nova_linha_campo)
        self.campo.bind("<KP_Enter>", self._enviar_por_enter)
        self.campo.bind("<Shift-KP_Enter>", self._nova_linha_campo)
        self.campo.bind("<<Modified>>", self._campo_modificado)
        self.campo.bind("<Configure>", self._agendar_campo, add="+")
        self.campo.edit_modified(False)
        tk.Label(corpo, text="Enter: enviar  |  Shift+Enter: nova linha",
                 bg=BG, fg=MUTED, font=(FONT, 9)).pack(pady=(0, 3))
        tk.Label(corpo, text="Conversas armazenadas localmente",
                 bg=BG, fg=MUTED, font=(FONT, 9)).pack(pady=(0, 8))
        self._ativar_rolagem_lateral(self.canvas_lateral)
        self.campo.focus_set()

    def _alternar_menu_11k(self):
        if self._menu_aberto_11k:
            self._lateral_11k.pack_forget()
            self._menu_aberto_11k = False
            self._btn_menu_11k.configure(text="☰  Menu")
        else:
            self._lateral_11k.pack(side="left", fill="y", before=self._corpo_11k)
            self._menu_aberto_11k = True
            self._btn_menu_11k.configure(text="☰  Menu")
        self._agendar_layout_chat()

    @staticmethod
    def _ler_arquivo_11a(caminho):
        from pathlib import Path
        p = Path(caminho)
        if p.suffix.lower() in {".pdf", ".docx"}:
            return MaestroGUI._ler_documento_11b(p)
        if p.suffix.lower() not in {".txt", ".md", ".csv", ".json", ".py", ".log"}:
            raise ValueError("Formato não aceito. Escolha um arquivo de texto ou código.")
        if not p.is_file():
            raise ValueError("Escolha um arquivo regular.")
        with p.open("rb") as f:
            dados = f.read(24001)
        if len(dados) > 24000:
            raise ValueError("Arquivo acima de 24 KB. Escolha um trecho menor.")
        if dados.startswith((b"\xff\xfe", b"\xfe\xff")):
            texto = dados.decode("utf-16")
        else:
            texto = dados.decode("utf-8-sig")
        if any(ord(c) < 32 and c not in "\r\n\t" for c in texto):
            raise ValueError("O arquivo contém caracteres de controle não aceitos.")
        texto = texto.replace("\r\n", "\n").replace("\r", "\n")
        if not texto.strip():
            raise ValueError("O arquivo está vazio.")
        if len(texto) > 6000:
            raise ValueError("Arquivo acima de 6.000 caracteres. Escolha um trecho menor.")
        return texto

    @staticmethod
    def _ler_documento_11b(p):
        import io
        import zipfile
        import xml.etree.ElementTree as ET
        if not p.is_file():
            raise ValueError("Escolha um arquivo regular.")
        with p.open("rb") as f:
            dados = f.read(5 * 1024 * 1024 + 1)
        if len(dados) > 5 * 1024 * 1024:
            raise ValueError("Documento acima de 5 MiB. Separe um trecho menor.")
        partes = []
        if p.suffix.lower() == ".pdf":
            try:
                from pypdf import PdfReader
            except ImportError:
                try:
                    from PyPDF2 import PdfReader
                except ImportError as erro:
                    raise ValueError("Leitor PDF ausente no Python do Maestro (pypdf ou PyPDF2). Nenhuma instalação automática foi feita.") from erro
            try:
                leitor = PdfReader(io.BytesIO(dados))
                if leitor.is_encrypted:
                    raise ValueError("PDF protegido por senha não aceito.")
                if len(leitor.pages) > 20:
                    raise ValueError("PDF acima de 20 páginas. Separe um trecho menor.")
                for i, pagina in enumerate(leitor.pages, 1):
                    conteudo = (pagina.extract_text() or "").strip()
                    if not conteudo:
                        conteudo = "[Página sem texto extraível; imagens não foram lidas.]"
                    partes.append(f"[Página {i}]\n{conteudo}")
                    if sum(len(t) + 2 for t in partes) > 6000:
                        raise ValueError("Texto acima de 6.000 caracteres. Separe páginas menores.")
                if not partes or all("[Página sem texto extraível; imagens não foram lidas.]" in t for t in partes):
                    raise ValueError("PDF sem texto extraível. OCR ainda não está disponível.")
            except ValueError:
                raise
            except Exception as erro:
                raise ValueError("Não foi possível extrair o texto do PDF.") from erro
        else:
            try:
                with zipfile.ZipFile(io.BytesIO(dados)) as z:
                    info = z.getinfo("word/document.xml")
                    if info.file_size > 2 * 1024 * 1024:
                        raise ValueError("Conteúdo interno do Word acima de 2 MiB.")
                    with z.open(info) as f:
                        xml = f.read(2 * 1024 * 1024 + 1)
                if len(xml) > 2 * 1024 * 1024 or b"\x00" in xml or b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
                    raise ValueError("XML interno não aceito.")
                raiz = ET.fromstring(xml)
                ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
                corpo = raiz.find(ns + "body")
                if corpo is None:
                    raise ValueError("Documento Word sem corpo reconhecível.")
                for par in corpo.iter(ns + "p"):
                    itens = []
                    for item in par.iter():
                        if item.tag == ns + "t":
                            itens.append(item.text or "")
                        elif item.tag == ns + "tab":
                            itens.append("\t")
                        elif item.tag in {ns + "br", ns + "cr"}:
                            itens.append("\n")
                    texto = "".join(itens)
                    partes.append(texto)
                    if sum(len(t) + 1 for t in partes) > 6001:
                        raise ValueError("Texto acima de 6.000 caracteres. Separe um trecho menor.")
            except (zipfile.BadZipFile, ET.ParseError, KeyError, RuntimeError, NotImplementedError) as erro:
                raise ValueError("Não foi possível ler o documento Word.") from erro
        texto = ("\n\n" if p.suffix.lower() == ".pdf" else "\n").join(partes).strip()
        if not texto or len(texto) > 6000:
            raise ValueError("Documento vazio ou acima de 6.000 caracteres.")
        if any(ord(c) < 32 and c not in "\r\n\t" for c in texto):
            raise ValueError("Documento contém caracteres de controle não aceitos.")
        return texto

    def _anexar_arquivo_11a(self):
        if self._chat_pendente:
            return
        from tkinter import filedialog
        from pathlib import Path
        caminho = filedialog.askopenfilename(parent=self, title="Anexar documento ao rascunho",
            filetypes=[("Arquivos aceitos", "*.pdf *.docx *.txt *.md *.csv *.json *.py *.log"), ("PDF", "*.pdf"), ("Word", "*.docx"), ("Texto e código", "*.txt *.md *.csv *.json *.py *.log")])
        if not caminho:
            return
        try:
            texto = self._ler_arquivo_11a(caminho)
        except (OSError, UnicodeError, ValueError) as erro:
            messagebox.showwarning("Anexar arquivo", "Não foi possível ler o arquivo: " + str(erro), parent=self)
            return
        nome = Path(caminho).name.replace("\n", " ").replace("\r", " ")
        if not messagebox.askyesno("Anexar arquivo", f"Incluir {nome} ({len(texto)} caracteres) no rascunho?\n\nNada será enviado automaticamente. Ao enviar, o conteúdo poderá ficar no histórico local. Não inclua senhas, chaves de API ou informações confidenciais.", parent=self):
            return
        rascunho = self.campo.get("1.0", "end-1c")
        if not rascunho.strip():
            rascunho = "Analise o arquivo de referência abaixo."
        novo = "Pedido sobre arquivo:\n" + rascunho + "\n\nArquivo de referência: " + nome + "\n--- INÍCIO DO CONTEÚDO ---\n" + texto + "\n--- FIM DO CONTEÚDO ---\n"
        if len(novo) > 8000:
            messagebox.showwarning("Anexar arquivo", "O rascunho ficaria acima de 8.000 caracteres. Reduza o texto antes de anexar.", parent=self)
            return
        self.campo.edit_separator()
        self.campo.delete("1.0", "end")
        self.campo.insert("1.0", novo)
        self.campo.edit_separator()
        self.campo.mark_set("insert", "1.0")
        self.campo.focus_set()
        self._agendar_campo()

    def _renderizar_chats_11d(self):
        from datetime import date, timedelta
        busca = self._busca_11d.get().strip().casefold()
        self._lista_11d.delete(0, "end")
        self._linhas_11d = []
        grupo = None
        hoje = date.today()
        for ident, titulo, data in self._chats_11d:
            if busca and busca not in titulo.casefold():
                continue
            if ident == 0:
                secao = "Histórico preservado"
            else:
                try:
                    dia = date.fromisoformat(data)
                    secao = ("Hoje" if dia == hoje else "Ontem" if dia == hoje - timedelta(days=1) else "Últimos 7 dias" if hoje - timedelta(days=6) <= dia <= hoje else "Anteriores")
                except (ValueError, TypeError):
                    secao = "Anteriores"
            if secao != grupo:
                self._lista_11d.insert("end", secao)
                self._lista_11d.itemconfig("end", fg=MUTED)
                self._linhas_11d.append(None)
                grupo = secao
            self._lista_11d.insert("end", ("● " if ident == self._ativo_11d else "   ") + titulo)
            self._linhas_11d.append((ident, titulo))
            if ident == self._ativo_11d:
                self._lista_11d.itemconfig("end", fg="#D9B65C", bg="#242424")
                self.chat_titulo.set(titulo)
        if not self._linhas_11d:
            self._lista_11d.insert("end", "Nenhuma conversa encontrada")

    def _selecionado_11d(self):
        sel = self._lista_11d.curselection()
        return self._linhas_11d[sel[0]] if sel and sel[0] < len(self._linhas_11d) else None

    def _abrir_11d(self, _evento=None):
        item = self._selecionado_11d()
        if item and item[0] != self._ativo_11d:
            self._solicitar_chat_11c("chat_abrir", id=item[0])
        return "break"

    def _renomear_11d(self):
        from tkinter import simpledialog
        item = self._selecionado_11d()
        if not item or self._chat_pendente:
            return
        if item[0] == 0:
            messagebox.showinfo("Conversas", "O histórico original é protegido.", parent=self)
            return
        titulo = simpledialog.askstring("Renomear", "Novo título (até 80 caracteres):", initialvalue=item[1], parent=self)
        if titulo is not None:
            self._solicitar_chat_11c("chat_renomear_11d", id=item[0], titulo=titulo)

    def _excluir_11d(self):
        item = self._selecionado_11d()
        if not item or self._chat_pendente:
            return
        if item[0] == 0 or item[0] == self._ativo_11d:
            messagebox.showinfo("Conversas", "O histórico original é protegido. Para excluir outro chat, abra uma conversa diferente primeiro.", parent=self)
            return
        if messagebox.askyesno("Excluir conversa", "Excluir permanentemente este chat e suas mensagens?\n\n" + item[1] + "\n\nAs memórias pessoais e outras conversas não serão apagadas.", parent=self):
            self._solicitar_chat_11c("chat_excluir_11d", id=item[0])

    def _solicitar_chat_11c(self, tipo, **kwargs):
        if self._chat_pendente:
            return
        if not self.motor.is_alive():
            messagebox.showwarning("Conversas", "Motor indisponível. Reinicie o Maestro.", parent=self)
            return
        if self.campo.get("1.0", "end-1c").strip():
            messagebox.showinfo("Conversas", "Envie ou copie e limpe seu rascunho antes de trocar de chat.", parent=self)
            return
        self._chat_pendente = True
        self.campo.configure(state="disabled")
        self.motor.parar_escuta.set()
        self.entrada_worker.put({"tipo": tipo, **kwargs})
        self.status.set("Aguardando troca de conversa...")

    def _novo_chat_11c(self):
        self._solicitar_chat_11c("chat_novo")

    def _listar_chats_11c(self):
        self._solicitar_chat_11c("chats_listar")

    def _liberar_chat_11c(self):
        self._chat_pendente = False
        self.campo.configure(state="normal")
        self.status.set("Pronta para conversar")
        self.campo.focus_set()

    def _janela_chats_11c(self, registros):
        janela = tk.Toplevel(self)
        janela.title("Conversas salvas — Maestro")
        janela.geometry("440x420")
        janela.configure(bg=BG)
        janela.transient(self)
        tk.Label(janela, text="Escolha uma conversa", bg=BG, fg=WHITE, font=(FONT, 14, "bold")).pack(pady=12)
        area = tk.Frame(janela, bg=BG)
        area.pack(fill="both", expand=True, padx=16, pady=8)
        lista = tk.Listbox(area, bg=PANEL, fg=WHITE, font=(FONT, 11), selectbackground="#555555", exportselection=False)
        barra = ttk.Scrollbar(area, command=lista.yview, orient="vertical")
        lista.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        lista.pack(side="left", fill="both", expand=True)
        for ident, titulo in registros:
            lista.insert("end", titulo)
        def abrir(_evento=None):
            sel = lista.curselection()
            if sel:
                ident = registros[sel[0]][0]
                janela.destroy()
                self._solicitar_chat_11c("chat_abrir", id=ident)
        lista.bind("<Double-Button-1>", abrir)
        self._botao(janela, "Abrir conversa", abrir).pack(pady=6)
        self._botao(janela, "Fechar", janela.destroy).pack(pady=(0, 10))
        janela.grab_set()
        lista.focus_set()

    def _limpar_tela_k(self):
        if not messagebox.askyesno("Limpar tela", "Limpar apenas as mensagens visíveis? O histórico e o contexto da IA permanecem. Use Histórico para recarregar.", parent=self):
            return
        for filho in self.msgs.winfo_children():
            filho.destroy()
        self._seguir_chat = True
        self._mensagem("Maestro", "Tela limpa. Seu histórico e contexto continuam preservados.")
        self.campo.focus_set()

    def _abrir_modulo_k(self, relativo, titulo):
        from pathlib import Path
        import sys
        raiz = Path(__file__).resolve().parent
        alvo = raiz / relativo
        if not alvo.is_file() or not alvo.resolve().is_relative_to(raiz):
            messagebox.showwarning(titulo, "Módulo não encontrado no caminho auditado. Nenhuma instalação foi realizada.", parent=self)
            return
        processos = getattr(self, "_processos_k", {})
        self._processos_k = processos
        existente = processos.get(relativo)
        if existente is not None and existente.poll() is None:
            messagebox.showinfo(titulo, "O módulo já está aberto.", parent=self)
            return
        if not messagebox.askyesno(titulo, "Abrir o módulo local existente em outra janela? Ele usará os recursos e dados que já possui.", parent=self):
            return
        # Não instala dependências nem usa shell. Preferir o ambiente do módulo.
        local_python = Path.home() / "Maestro_Ambiente_Linux" / "venv" / "bin" / "python" if sys.platform.startswith("linux") else alvo.parent / ".venv" / "Scripts" / "python.exe"
        interprete = str(local_python) if local_python.is_file() else sys.executable
        try:
            processo = subprocess.Popen([interprete, "-B", str(alvo)], cwd=str(alvo.parent))
        except OSError as erro:
            messagebox.showerror(titulo, "Não foi possível abrir o módulo: " + str(erro), parent=self)
            return
        processos[relativo] = processo
        def verificar():
            codigo = processo.poll()
            if codigo is not None and codigo != 0:
                messagebox.showwarning(titulo, f"O módulo terminou com código {codigo}. Confira o terminal do Maestro.", parent=self)
        self.after(1500, verificar)

    def _abrir_biblioteca_k(self):
        self._abrir_modulo_k("Maestro_Biblioteca_Documental/biblioteca_maestro.py", "Biblioteca documental")

    def _abrir_projetos_k(self):
        self._abrir_modulo_k("Maestro_Memory_v058_Integrado/maestro_memory_v058.py", "Maestro Memory — Projetos")

    def _painel_rag_11j(self):
        if self._chat_pendente:
            return
        janela = tk.Toplevel(self)
        janela.title("Maestro — Consulta RAG")
        janela.configure(bg=BG)
        janela.geometry("630x460")
        janela.minsize(460, 380)
        tk.Label(janela, text="Biblioteca e fontes", bg=BG, fg="#D4AF37",
                 font=(FONT, 17, "bold")).pack(anchor="w", padx=16, pady=(16, 6))
        tk.Label(janela, text="Escolha o tipo de consulta. O comando será preparado no campo do chat; você revisa e envia.",
                 bg=BG, fg=WHITE, justify="left", wraplength=410).pack(anchor="w", padx=16, pady=(0, 10))
        def preparar(prefixo):
            if self._chat_pendente:
                return
            janela.destroy()
            self._reutilizar_pergunta(prefixo)
        for titulo, desc, prefixo in (
            ("Fontes rápidas", "Trechos validados no índice, na ordem da busca. Sem redação nem ordenação pelo Qwen. A busca semântica pode usar embeddings locais.", "/fontes "),
            ("Consulta documental", "Rota LangChain com alternativa documental existente.", "/documentos "),
            ("Consulta com LangGraph", "Executa a rota auditada de consulta documental.", "Maestro, tarefa: documental: "),
            ("Aula com fontes", "Usa a rota de aula existente dos agentes.", "/aula "),
        ):
            linha = tk.Frame(janela, bg=PANEL)
            linha.pack(fill="x", padx=16, pady=3)
            self._botao(linha, titulo, lambda p=prefixo: preparar(p), anchor="w").pack(side="left", padx=4, pady=4)
            tk.Label(linha, text=desc, bg=PANEL, fg=WHITE, justify="left", wraplength=230).pack(side="left", fill="x", expand=True, padx=6, pady=4)
        tk.Label(janela, text="As referências são conferidas no índice, não necessariamente no arquivo atual. Nenhuma reindexação automática.", bg=BG, fg=MUTED, wraplength=410, justify="left").pack(anchor="w", padx=16, pady=8)
        self._botao(janela, "Fechar", janela.destroy).pack(anchor="e", padx=16, pady=4)

    def _aula_k(self):
        # Apenas prepara o comando. O usuário escolhe o tema e envia.
        self._reutilizar_pergunta("/aula ")

    def _configuracoes_k(self):
        janela = tk.Toplevel(self)
        janela.title("Configurações — Maestro")
        janela.configure(bg=BG)
        janela.geometry("420x300")
        tk.Label(janela, text="Configurações atuais", bg=BG, fg=WHITE, font=(FONT, 15, "bold")).pack(padx=15, pady=12)
        for texto in ("Modelo: " + MODELO, "Tamanho: " + self.modo_var.get(),
                      "Voz: " + ("ligada" if self.voz_ativa else "desligada"),
                      "Escuta: " + self.modo_escuta, "Interface: Tkinter local"):
            tk.Label(janela, text=texto, bg=BG, fg=WHITE, wraplength=380, justify="left").pack(anchor="w", padx=18, pady=5)
        tk.Label(janela, text="Para mudar voz e tamanho, use os controles do menu lateral.", bg=BG, fg=MUTED, wraplength=380).pack(padx=15, pady=10)
        self._botao(janela, "Fechar", janela.destroy).pack(pady=5)

    def _integracoes_k(self):
        # FASE11_0H: painel informativo, sem executar agentes ou alterar dados.
        import hashlib
        from pathlib import Path
        ambiente = Path.home() / "Maestro_Ambientes"
        raiz = Path(__file__).resolve().parent
        janela = tk.Toplevel(self)
        janela.title("Maestro — Central de agentes")
        janela.geometry("820x660")
        janela.minsize(570, 420)
        janela.configure(bg=BG)
        tk.Label(janela, text="Central de agentes", bg=BG, fg="#D4AF37",
                 font=(FONT, 20, "bold")).pack(anchor="w", padx=20, pady=(16, 3))
        tk.Label(janela, text="10 funções especializadas • Diagnóstico local",
                 bg=BG, fg=MUTED, font=(FONT, 11)).pack(anchor="w", padx=20)
        catalogo = ("langgraph_agentes_90A/maestro_agentes.py", "20854b31f80462e9f351c99e360847b9f6791ce110337a4fc9d02f286d93618f")
        planejar = ("langgraph_planejamento_90B/maestro_planejamento.py", "7126a8b8187f878358144933bda8252d74507b7813d52e251f8d366f018de350")
        rag = ("langgraph_especialistas_rag_90C/maestro_especialistas_rag.py", "01737ec1a77f54f7df3ee0f5228e6f973f3ec7eb59fbc4437ea697cadca2bdeb")
        codigo = ("langgraph_programador_analista_90D/maestro_programador_analista.py", "137dbceab526d1a2f7b8b3589da5d610d15f327309c3287e707535f21d694574")
        ensino = ("langgraph_professor_redator_90E/maestro_professor_redator.py", "c16e5a1a6d988756c159fce15b182d0a1baebf4e8f36ce78af63dee6fbb87aa5")
        seguranca = ("langgraph_verificador_seguranca_90F/maestro_verificador_seguranca.py", "abfc75883c21d3e90a60c44024f60287ab36803f2b877ed07be2012d1bb0d643")
        papeis = (
            ("Supervisor", "Coordenação de etapas e delegação", planejar),
            ("Planejador", "Organização e validação de tarefas", planejar),
            ("Memória", "Recuperação de informações locais", rag),
            ("Pesquisador", "Busca e consulta de fontes locais", rag),
            ("Programador", "Produção de código como texto", codigo),
            ("Analista", "Análise de informações", codigo),
            ("Professor", "Explicações e aulas", ensino),
            ("Redator", "Produção e organização de textos", ensino),
            ("Verificador", "Conferência de evidências", seguranca),
            ("Segurança", "Conferência de permissões", seguranca),
        )
        aula = ("langgraph_chat_90I/aula90i.py", "b9477394e7e2e475e8fd03814af49e17cf5299576cfd9af7a472acf4e43bf724")
        def estado(item):
            relativo, esperado = item
            try:
                p = ambiente / relativo
                if not p.is_file() or not p.resolve().is_relative_to(ambiente.resolve()):
                    return "Ausente"
                if p.stat().st_size > 4_000_000:
                    return "Não verificado: tamanho"
                atual = hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
                return "Hash conferido" if atual == esperado else "Arquivo alterado"
            except OSError:
                return "Não acessível"
        import sys, os, ast
        if sys.platform.startswith("linux"):
            adaptador = ("maestro_agentes_linux_46d.py", "1eb8ca2b98b6411b1760814f9f0febec904c8f43bf4a553af1b9b234795dcaa0")
            catalogo = adaptador
            papeis = tuple((nome, funcao, adaptador) for nome, funcao, _ in papeis)
            estado_legado = estado
            def estado(item):
                if item != adaptador:
                    return estado_legado(item)
                try:
                    p = raiz / item[0]
                    if not p.is_file() or p.resolve() != p:
                        return "Ausente ou redirecionado"
                    if p.stat().st_size > 4000000 or hashlib.sha256(p.read_bytes()).hexdigest() != item[1]:
                        return "Arquivo alterado"
                    arvore = ast.parse(p.read_bytes())
                    esperado = next(ast.literal_eval(n.value) for n in arvore.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "EXPECTED" for t in n.targets))
                    for nome, h in esperado.items():
                        q = raiz / "Maestro_Agentes_Linux_45C" / nome
                        if not q.is_file() or q.resolve() != q or q.stat().st_size > 4000000 or hashlib.sha256(q.read_bytes()).hexdigest() != h:
                            return "Dependência não conferida"
                    return "Hash conferido"
                except (OSError, ValueError, SyntaxError, StopIteration):
                    return "Não conferido"
        status = tk.StringVar(janela)
        tk.Label(janela, textvariable=status, bg=BG, fg=MUTED, wraplength=530,
                 justify="left").pack(anchor="w", padx=20, pady=8)
        botoes = tk.Frame(janela, bg=BG)
        botoes.pack(side="bottom", fill="x", padx=16, pady=12)
        area = tk.Frame(janela, bg=BG)
        area.pack(fill="both", expand=True, padx=16, pady=4)
        barra = ttk.Scrollbar(area, orient="vertical")
        barra.pack(side="right", fill="y")
        lista = ttk.Treeview(area, columns=("funcao", "estado"), show="tree headings",
                             selectmode="browse", yscrollcommand=barra.set, height=10)
        lista.heading("#0", text="Agente")
        lista.heading("funcao", text="Especialidade")
        lista.heading("estado", text="Módulo local")
        lista.column("#0", width=118, minwidth=95, stretch=False)
        lista.column("funcao", width=315, minwidth=170)
        lista.column("estado", width=140, minwidth=110, stretch=False)
        lista.pack(side="left", fill="both", expand=True)
        barra.configure(command=lista.yview)
        detalhes = tk.StringVar(janela, value="Selecione um agente para consultar seus detalhes.")
        tk.Label(janela, textvariable=detalhes, bg=BG, fg=WHITE, justify="left",
                 anchor="w", wraplength=530, font=(FONT, 10)).pack(fill="x", padx=20, pady=8)
        def selecionar(_evento=None):
            selecao = lista.selection()
            if not selecao:
                return
            nome, funcao, item = papeis[int(selecao[0])]
            detalhes.set(nome + " — " + funcao + "\n" + item[0] + "\n" +
                         "Estado: " + estado(item) + ". Execução individual não validada.")
        lista.bind("<<TreeviewSelect>>", selecionar)
        def copiar():
            linhas = ["MAESTRO 11.0H — diagnóstico estático", "Catálogo: " + estado(catalogo)]
            linhas += [nome + ": " + estado(item) for nome, _, item in papeis]
            linhas += ["Fluxo /aula: " + estado(aula), "Execução não testada por este painel."]
            janela.clipboard_clear()
            janela.clipboard_append("\n".join(linhas))
        def preparar_aula():
            if estado(aula) != "Hash conferido" or not ((Path.home() / "Maestro_Ambiente_Linux" / "venv" / "bin" / "python")).is_file():
                messagebox.showwarning("Aula", "Fluxo ou ambiente não conferido. Nenhum comando enviado.", parent=janela)
                return
            if not messagebox.askyesno("Aula", "Preencher o campo com /aula? Nenhuma tarefa será executada até você enviar a mensagem.", parent=janela):
                return
            # Reutiliza o comando já existente, sem mudar motor ou permissões.
            self._aula_k()
            janela.destroy()
        def atualizar():
            antiga = lista.selection()
            lista.delete(*lista.get_children())
            estados = [estado(item) for _, _, item in papeis]
            for i, (nome, funcao, _) in enumerate(papeis):
                lista.insert("", "end", iid=str(i), text=nome, values=(funcao, estados[i]))
            if antiga:
                lista.selection_set(antiga[0])
                selecionar()
            status.set("Catálogo: " + estado(catalogo) + " | " + str(estados.count("Hash conferido")) +
                       "/10 funções com módulo conferido (módulos compartilhados).\n" +
                       "Presença e hash não provam execução. Nenhum agente iniciado." +
                       ("\nRota Linux: " + ("habilitada por configuração" if os.environ.get("MAESTRO_LINUX_46D_ATIVO") == "1" and os.environ.get("MAESTRO_LANGGRAPH_ATIVO", "1") != "0" and os.environ.get("MAESTRO_LANGCHAIN_ATIVO", "1") != "0" and MODELO == "qwen3:1.7b" else "não habilitada nesta sessão") if sys.platform.startswith("linux") else ""))
            btn_aula.configure(state="normal" if estado(aula) == "Hash conferido" and
                               ((Path.home() / "Maestro_Ambiente_Linux" / "venv" / "bin" / "python")).is_file() else "disabled")
        for texto, acao in (("Atualizar", atualizar), ("Copiar diagnóstico", copiar)):
            self._botao(botoes, texto, acao).pack(side="left", padx=3)
        btn_aula = self._botao(botoes, "Preparar /aula", preparar_aula)
        btn_aula.pack(side="left", padx=3)
        self._botao(botoes, "Fechar", janela.destroy).pack(side="right", padx=3)
        atualizar()


    def _buscar_conversa(self) -> None:
        from tkinter import simpledialog
        termo = simpledialog.askstring("Buscar na conversa", "Palavra ou frase:", parent=self)
        if not termo or not termo.strip():
            return
        encontrados = []
        for linha in self.msgs.winfo_children():
            partes = []
            for balao in linha.winfo_children():
                for widget in balao.winfo_children():
                    if isinstance(widget, tk.Label):
                        partes.append(str(widget.cget("text")))
                    elif isinstance(widget, tk.Text):
                        partes.append(widget.get("1.0", "end-1c"))
            if termo.strip().casefold() in " ".join(partes).casefold():
                encontrados.append((linha, " — ".join(partes)))
        if not encontrados:
            messagebox.showinfo("Busca", "Nenhum resultado nas mensagens carregadas.", parent=self)
            return
        janela = tk.Toplevel(self)
        janela.title("Resultados na conversa carregada")
        janela.geometry("560x380")
        janela.configure(bg=BG)
        tk.Label(janela, text=f"{len(encontrados)} resultado(s) — selecione e abra", bg=BG,
                 fg=WHITE, font=(FONT, 11)).pack(padx=12, pady=10)
        quadro = tk.Frame(janela, bg=BG)
        quadro.pack(fill="both", expand=True, padx=12)
        lista = tk.Listbox(quadro, bg=PANEL, fg=WHITE, selectbackground="#555555",
                           selectforeground=WHITE, font=(FONT, 10))
        barra = ttk.Scrollbar(quadro, orient="vertical", command=lista.yview)
        lista.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        lista.pack(side="left", fill="both", expand=True)
        for _, texto in encontrados:
            lista.insert("end", " ".join(texto.split())[:160])
        lista.selection_set(0)
        def abrir(_evento=None):
            selecao = lista.curselection()
            if not selecao:
                return
            linha = encontrados[selecao[0]][0]
            if not linha.winfo_exists():
                janela.destroy()
                return
            self.update_idletasks()
            regiao = self.canvas.bbox("all")
            if regiao and regiao[3] > regiao[1]:
                self._rolar_chat_barra("moveto", max(0, (linha.winfo_y()-regiao[1])/(regiao[3]-regiao[1])))
            janela.destroy()
        lista.bind("<Double-Button-1>", abrir)
        lista.bind("<Return>", abrir)
        self._botao(janela, "Abrir mensagem", abrir).pack(pady=10)

    def _sobre_interface(self) -> None:
        messagebox.showinfo("Sobre o Maestro", "Maestro — IA personalizada\nInterface local Modern UI\nModelo: " + MODELO,
                            parent=self)

    def _ativar_rolagem_lateral(self, widget) -> None:
        def rolar(evento):
            delta = getattr(evento, "delta", 0)
            num = getattr(evento, "num", 0)
            if delta or num in (4, 5):
                passos = (-max(1, abs(delta)//120) if delta > 0 else max(1, abs(delta)//120)) if delta else (-1 if num == 4 else 1)
                self.canvas_lateral.yview_scroll(passos * 3, "units")
            return "break"
        if not isinstance(widget, (ttk.Combobox, tk.Listbox, _HistoricoCurvo11K2)):
            widget.bind("<MouseWheel>", rolar, add="+")
            widget.bind("<Button-4>", rolar, add="+")
            widget.bind("<Button-5>", rolar, add="+")
        for filho in widget.winfo_children():
            self._ativar_rolagem_lateral(filho)

    def _rolar_chat_barra(self, *args):
        self._seguir_chat = False
        self.canvas.yview(*args)

    def _rolar_chat_mouse(self, evento):
        delta = getattr(evento, "delta", 0)
        num = getattr(evento, "num", 0)
        if delta or num in (4, 5):
            passos = (-max(1, abs(delta)//120) if delta > 0 else max(1, abs(delta)//120)) if delta else (-1 if num == 4 else 1)
            self._rolar_chat_barra("scroll", passos * 3, "units")
        return "break"

    def _vincular_rolagem_chat(self, widget):
        for evento in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            widget.bind(evento, self._rolar_chat_mouse)

    def _ao_redimensionar_chat(self, evento):
        if self.canvas.yview()[1] >= 0.999:
            self._seguir_chat = True
        self.canvas.itemconfigure(self.janela_msgs, width=evento.width)
        self._agendar_layout_chat()

    def _agendar_layout_chat(self):
        if self._layout_chat_id is None:
            self._layout_chat_id = self.after(25, self._ajustar_layout_chat)

    def _ajustar_layout_chat(self):
        from tkinter import font as tkfont
        # A largura em caracteres usa a mesma metrica do widget Text.
        largura_char = max(1, tkfont.Font(root=self, font=(FONT, 11)).measure("0"))
        colunas = max(8, min(88, (self.canvas.winfo_width() - 96)//largura_char))
        textos = [w for linha in self.msgs.winfo_children()
                  for bal in linha.winfo_children() for w in bal.winfo_children()
                  if isinstance(w, tk.Text)]
        for w in textos:
            if getattr(w.master, "_usuario_11k1", False):
                maior = max((len(t.expandtabs(4)) for t in w.get("1.0", "end-1c").splitlines()), default=1)
                limite = max(8, min(68, int(colunas * .82)))
                w.configure(width=min(limite, max(22, maior+1)))
            else:
                w.configure(width=colunas)
        self.update_idletasks()
        for w in textos:
            # Conta linhas visuais (inclusive as quebradas automaticamente).
            n = int(w.tk.call(w._w, "count", "-update", "-displaylines", "1.0", "end-1c") or 0) + 1
            w.configure(height=max(1, n))
        self.update_idletasks()
        regiao = self.canvas.bbox("all")
        if regiao:
            self.canvas.configure(scrollregion=regiao)
        if self._seguir_chat:
            self.canvas.yview_moveto(1.0)
        self._seguir_chat = False
        self._layout_chat_id = None

    def _copiar_chat(self, widget, tudo=False):
        try:
            texto = widget.get("1.0", "end-1c") if tudo else widget.get("sel.first", "sel.last")
        except tk.TclError:
            return "break"
        self.clipboard_clear()
        self.clipboard_append(texto)
        return "break"

    def _menu_texto_chat(self, evento):
        widget = evento.widget
        self._seguir_chat = False
        widget.focus_set()
        anterior = getattr(self, "_menu_chat", None)
        if anterior is not None:
            anterior.destroy()
        menu = self._menu_chat = tk.Menu(self, tearoff=False, bg=PANEL, fg=WHITE)
        menu.add_command(label="Copiar seleção", command=lambda: self._copiar_chat(widget),
                         state="normal" if widget.tag_ranges("sel") else "disabled")
        menu.add_command(label="Copiar mensagem inteira", command=lambda: self._copiar_chat(widget, True))
        menu.add_command(label="Selecionar mensagem", command=lambda: widget.tag_add("sel", "1.0", "end-1c"))
        for n, (_, _, codigo) in enumerate(getattr(widget, "_blocos_codigo", []), 1):
            def copiar_codigo(conteudo=codigo):
                self.clipboard_clear()
                self.clipboard_append(conteudo)
            menu.add_command(label=f"Copiar código {n}", command=copiar_codigo)
        try:
            menu.tk_popup(evento.x_root, evento.y_root)
        finally:
            menu.grab_release()
        return "break"

    def _formatar_resposta_chat(self, campo, texto):
        """Markdown local limitado, sem executar codigo ou interpretar HTML."""
        import io
        import keyword
        import tokenize
        import builtins
        campo.tag_configure("md_negrito", font=(FONT, 11, "bold"))
        campo.tag_configure("md_titulo", font=(FONT, 11, "bold"), foreground="#E5C56D")
        campo.tag_configure("md_inline", font="TkFixedFont", foreground="#E3C78A", background="#181818")
        campo.tag_configure("md_code", font="TkFixedFont", background="#171717", foreground="#E6E6E6", wrap="char")
        campo.tag_configure("md_cab", background="#383838", foreground="#E5C56D", font=(FONT, 11, "bold"))
        for tag, cor in (("md_kw", "#C586C0"), ("md_str", "#CE9178"),
                         ("md_num", "#B5CEA8"), ("md_comment", "#83B77C"),
                         ("md_builtin", "#DCDCAA")):
            campo.tag_configure(tag, foreground=cor)
        campo._blocos_codigo = []
        # Excertos documentais desta rota permanecem literais, sem Markdown.
        if texto.startswith("Consulta de fontes — ordem local, sem redação pelo modelo.\n\n"):
            campo.insert("end-1c", texto)
            campo.tag_raise("sel")
            return
        def inserir(s, tags=()):
            campo.insert("end-1c", s, tags)
        def inline(s, base=()):
            # Sem interpretar o interior de codigo inline como Markdown.
            pos = 0
            for m in re.finditer(r"`([^`\n]+)`|\*\*([^*\n]+)\*\*|__([^_\n]+)__", s):
                inserir(s[pos:m.start()], base)
                inserir(m.group(1) if m.group(1) is not None else (m.group(2) or m.group(3)),
                        base + (("md_inline",) if m.group(1) is not None else ("md_negrito",)))
                pos = m.end()
            inserir(s[pos:], base)
        def codigo(lng, raw):
            label = {"python": "Python", "py": "Python"}.get(lng.lower(), lng or "Código")
            tag = "md_copiar_" + str(len(campo._blocos_codigo))
            inserir(label + "  |  ", ("md_cab",))
            inserir("Copiar código", ("md_cab", tag))
            inserir("\n", ("md_cab",))
            campo.tag_configure(tag, underline=True)
            def copiar(_evento=None, conteudo=raw):
                if campo.tag_ranges("sel"):
                    return
                self.clipboard_clear()
                self.clipboard_append(conteudo)
            campo.tag_bind(tag, "<ButtonRelease-1>", copiar)
            inicio = campo.index("end-1c")
            inserir(raw, ("md_code",))
            fim = campo.index("end-1c")
            campo._blocos_codigo.append((inicio, fim, raw))
            if lng.lower() in ("python", "py", "python3"):
                try:
                    for t in tokenize.generate_tokens(io.StringIO(raw).readline):
                        estilo = {tokenize.STRING: "md_str", tokenize.NUMBER: "md_num",
                                  tokenize.COMMENT: "md_comment"}.get(t.type)
                        if t.type == tokenize.NAME:
                            if keyword.iskeyword(t.string):
                                estilo = "md_kw"
                            elif hasattr(builtins, t.string):
                                estilo = "md_builtin"
                        if estilo:
                            def indice(p):
                                return f"{inicio} + {p[0]-1} lines linestart + {p[1]} chars"
                            campo.tag_add(estilo, indice(t.start), indice(t.end))
                except (tokenize.TokenError, SyntaxError, IndentationError, UnicodeError, tk.TclError):
                    pass  # Codigo incompleto continua visivel e copiavel.
            if not raw.endswith("\n"):
                inserir("\n", ("md_code",))
        linhas = texto.splitlines(keepends=True)
        i = 0
        while i < len(linhas):
            s = linhas[i]
            abertura = re.fullmatch(r"[ \t]*(`{3,}|~{3,})[ \t]*([\w.+#-]*)[ \t]*(?:\r?\n)?", s)
            if abertura:
                cerca, lng = abertura.groups()
                i += 1
                partes = []
                while i < len(linhas) and not re.fullmatch(r"[ \t]*" + re.escape(cerca[0]) + "{" + str(len(cerca)) + r",}[ \t]*(?:\r?\n)?", linhas[i]):
                    partes.append(linhas[i]); i += 1
                codigo(lng, "".join(partes))
                if i < len(linhas):
                    i += 1
                continue
            titulo = re.match(r"^[ \t]{0,3}#{1,6}[ \t]+", s)
            lista = re.match(r"^([ \t]*)[-+*][ \t]+", s)
            if titulo:
                inline(s[titulo.end():], ("md_titulo",))
            elif lista:
                inserir(lista.group(1) + "• ")
                inline(s[lista.end():])
            else:
                inline(s)
            i += 1
        campo.tag_raise("sel")

    def _copiar_resposta_original(self, texto):
        self.clipboard_clear()
        self.clipboard_append(texto)

    def _ler_resposta_chat(self, texto):
        if self._chat_pendente:
            return
        if not self.voz_ativa:
            messagebox.showinfo("Ouvir resposta", "Ative a voz no menu lateral.", parent=self)
            return
        if self.escuta_ativa:
            messagebox.showinfo("Ouvir resposta", "Desligue a escuta contínua ou Chamar Maestro primeiro.", parent=self)
            return
        self._tarefa("ler_resposta", texto=texto)

    def _reutilizar_pergunta(self, texto):
        if self._chat_pendente:
            return
        if self.campo.get("1.0", "end-1c").strip():
            if not messagebox.askyesno("Reutilizar pergunta", "Substituir o rascunho atual?", parent=self):
                return
        self.campo.delete("1.0", "end")
        self.campo.insert("1.0", texto)
        self.campo.mark_set("insert", "end-1c")
        self.campo.focus_set()
        self._agendar_campo()

    def _acoes_mensagem(self, bal, campo, texto, eh_usuario, cor, avaliacao_11i=None):
        acoes = tk.Frame(bal, bg=cor)
        acoes.pack(anchor="w", pady=(8, 0))
        def botao(rotulo, acao):
            b = tk.Button(acoes, text=rotulo, command=acao, bg=cor, fg=MUTED,
                          activebackground=BUTTON, activeforeground=WHITE,
                          font=(FONT, 9), bd=0, highlightthickness=0, relief="flat", padx=6, pady=4,
                          cursor="hand2", takefocus=True)
            b.pack(side="left", padx=(0, 2))
            self._vincular_rolagem_chat(b)
            return b
        botao("▢ Copiar", lambda: self._copiar_resposta_original(texto))
        if eh_usuario:
            botao("✎ Reutilizar", lambda: self._reutilizar_pergunta(texto))
        else:
            botao("◖ Ouvir", lambda: self._ler_resposta_chat(texto))
            def avaliar(valor):
                try:
                    voto = _avaliacao_11i.alternar(avaliacao_11i, valor)
                    self._atualizar_votos_11i(k, voto)
                    self.status.set('Avaliação removida.' if voto is None else 'Avaliação salva no banco local.')
                except Exception as erro:
                    messagebox.showerror('Avaliações', str(erro), parent=self)
            gostei = botao('Gostei', lambda: avaliar(True))
            nao_gostei = botao('Não gostei', lambda: avaliar(False))
            if avaliacao_11i is None:
                gostei.configure(state='disabled'); nao_gostei.configure(state='disabled')
            else:
                try:
                    k = _avaliacao_11i.chave(avaliacao_11i)
                    voto = _avaliacao_11i.consultar(avaliacao_11i)
                    self._votos_11i = [(ch,b1,b2) for ch,b1,b2 in getattr(self,'_votos_11i',[]) if b1.winfo_exists() and b2.winfo_exists()]
                    self._votos_11i.append((k,gostei,nao_gostei))
                    self._atualizar_votos_11i(k,voto)
                except Exception:
                    gostei.configure(state='disabled'); nao_gostei.configure(state='disabled')
                    self.status.set('Banco de avaliações indisponível.')
            # Segunda linha evita estourar a largura do balão em janelas pequenas.
            extras = tk.Frame(bal, bg=cor)
            extras.pack(anchor="w")
            gerar = tk.Button(extras, text="↻ Gerar novamente", state="disabled", bg=cor, fg=MUTED,
                activebackground=BUTTON, activeforeground=WHITE, font=(FONT, 9), bd=0, highlightthickness=0,
                relief="flat", command=lambda: self._acao_11g("regenerar_11g"))
            versoes = tk.Button(extras, text="Versões anteriores", state="disabled", bg=cor, fg=MUTED,
                activebackground=BUTTON, activeforeground=WHITE, font=(FONT, 9), bd=0, highlightthickness=0,
                relief="flat", command=lambda: self._acao_11g("versoes_11g"))
            # Só aparecem na última resposta confirmada pelo banco.
            self._botoes_11g = (extras, gerar, versoes, texto)
            for w in (extras, gerar, versoes):
                self._vincular_rolagem_chat(w)
            extras.pack_forget()
        self._vincular_rolagem_chat(acoes)

    def _desativar_11g(self):
        self._par_11g = None
        dados = self._botoes_11g
        if dados and dados[0].winfo_exists():
            dados[1].configure(state="disabled")
            dados[2].configure(state="disabled")
            dados[0].pack_forget()
        self._botoes_11g = None

    def _ativar_11g(self, par):
        self._par_11g = None
        dados = self._botoes_11g
        if not par or not dados or not dados[0].winfo_exists() or dados[3] != par[4]:
            return
        self._par_11g = par
        dados[0].pack(anchor="w")
        for b in dados[1:3]:
            b.configure(state="normal")
            b.pack(side="left", padx=(0, 6), pady=3)
        self._agendar_layout_chat()

    def _acao_11g(self, tipo):
        par = self._par_11g
        if self._chat_pendente or par is None or par[0] != self._ativo_11d:
            return
        self._solicitar_chat_11c(tipo, par=par)

    def _mostrar_versoes_11g(self, registros):
        janela = tk.Toplevel(self)
        janela.title("Versões anteriores — última resposta")
        janela.geometry("680x460")
        janela.configure(bg=BG)
        campo = tk.Text(janela, bg=PANEL, fg=WHITE, wrap="word", font=(FONT, 11), padx=12, pady=12)
        barra = ttk.Scrollbar(janela, orient="vertical", command=campo.yview)
        campo.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        campo.pack(fill="both", expand=True, padx=12, pady=12)
        if not registros:
            campo.insert("end", "Ainda não há versões anteriores desta resposta.")
        for indice, (data, texto) in enumerate(registros, 1):
            campo.insert("end", f"Versão anterior {indice} — {data} (UTC)\n\n{texto}\n\n")
        campo.configure(state="disabled")
        self._botao(janela, "Fechar", janela.destroy).pack(pady=6)

    def _parar_geracao_11f(self):
        alvo = getattr(self, "_alvo_parar_11f", None)
        if alvo is not None and self.motor.solicitar_parada_11f(alvo):
            self._estado_parar_11k1("disabled")
            self.status.set("Interrupção solicitada; aguardando o motor...")

    def _fim_stream_11e(self):
        self._alvo_parar_11f = None
        self._estado_parar_11k1("disabled")
        linha = getattr(self, "_linha_stream_11e", None)
        if linha is not None and linha.winfo_exists():
            linha.destroy()
        self._linha_stream_11e = None
        self._campo_stream_11e = None
        self._agendar_layout_chat()

    def _mostrar_stream_11e(self, parcial):
        if self.canvas.yview()[1] >= 0.999:
            self._seguir_chat = True
        linha = getattr(self, "_linha_stream_11e", None)
        if linha is None or not linha.winfo_exists():
            linha = self._linha_stream_11e = tk.Frame(self.msgs, bg=BG)
            linha.pack(fill="x", padx=16, pady=10)
            bal = tk.Frame(linha, bg=BUBBLE_IA, padx=16, pady=11)
            bal.pack(side="left", padx=4)
            cab = tk.Label(bal, text="Maestro — gerando (prévia não verificada)",
                           bg=BUBBLE_IA, fg="#D4AF37", font=(FONT, 9, "bold"))
            cab.pack(anchor="w")
            campo = self._campo_stream_11e = tk.Text(bal, bg=BUBBLE_IA, fg=WHITE,
                font=(FONT, 11), wrap="word", relief="flat", bd=0,
                highlightthickness=0, width=1, height=1, takefocus=False)
            campo.pack(anchor="w")
            for widget in (linha, bal, cab, campo):
                self._vincular_rolagem_chat(widget)
        campo = self._campo_stream_11e
        campo.configure(state="normal")
        campo.delete("1.0", "end")
        campo.insert("1.0", parcial)
        campo.configure(state="disabled")
        self._agendar_layout_chat()

    def _atualizar_votos_11i(self, chave, voto):
        ativos = []
        for k, b1, b2 in getattr(self, '_votos_11i', []):
            if not b1.winfo_exists() or not b2.winfo_exists():
                continue
            ativos.append((k,b1,b2))
            if k == chave:
                b1.configure(fg='#D4AF37' if voto is True else MUTED, relief='sunken' if voto is True else 'flat')
                b2.configure(fg='#D4AF37' if voto is False else MUTED, relief='sunken' if voto is False else 'flat')
        self._votos_11i = ativos

    def _avaliacoes_11i(self):
        janela = tk.Toplevel(self)
        janela.title('Maestro — Avaliações')
        janela.geometry('760x560')
        janela.minsize(540, 420)
        janela.configure(bg=BG)
        tk.Label(janela, text='Avaliações das respostas', bg=BG, fg='#D4AF37', font=(FONT,18,'bold')).pack(anchor='w', padx=16, pady=(12,4))
        status = tk.StringVar(janela)
        tk.Label(janela, textvariable=status, bg=BG, fg=WHITE, wraplength=520, justify='left').pack(anchor='w', padx=16, pady=4)
        tk.Label(janela, text='Últimas 100 avaliações. As cópias avaliadas ficam neste banco mesmo se o chat for excluído. Remova-as aqui quando desejar.', bg=BG, fg=MUTED, wraplength=500, justify='left').pack(anchor='w', padx=16)
        area = tk.Frame(janela,bg=BG)
        area.pack(fill='both',expand=True,padx=16,pady=8)
        lista = ttk.Treeview(area, columns=('voto','data','chat','pergunta'),show='headings',selectmode='browse',height=6)
        for coluna, titulo, largura in (('voto','Avaliação',85),('data','Data UTC',145),('chat','Chat',65),('pergunta','Pergunta',270)):
            lista.heading(coluna,text=titulo)
            lista.column(coluna,width=largura,minwidth=50,stretch=coluna=='pergunta')
        barra = ttk.Scrollbar(area,orient='vertical',command=lista.yview)
        lista.configure(yscrollcommand=barra.set)
        barra.pack(side='right',fill='y')
        lista.pack(side='left',fill='both',expand=True)
        detalhe = tk.Text(janela,height=7,bg=PANEL,fg=WHITE,wrap='word',font=(FONT,10),state='disabled')
        detalhe.pack(fill='both',expand=True,padx=16,pady=4)
        def mostrar(texto):
            detalhe.configure(state='normal'); detalhe.delete('1.0','end'); detalhe.insert('1.0',texto); detalhe.configure(state='disabled')
        def atualizar():
            try:
                pos,neg,rows = _avaliacao_11i.resumo()
            except Exception as erro:
                messagebox.showerror('Avaliações',str(erro),parent=janela); return
            lista.delete(*lista.get_children())
            total = pos+neg
            taxa = f'{100*pos/total:.1f}%' if total else 'sem dados'
            status.set(f'Total: {total}  |  Gostei: {pos}  |  Não gostei: {neg}  |  Positivas: {taxa}')
            for k,chat,voto,data,pergunta in rows:
                lista.insert('','end',iid=k,values=('Gostei' if voto else 'Não gostei',data,str(chat) if chat else 'Original',pergunta))
            mostrar('Selecione uma avaliação para ler a pergunta e a resposta.')
        def selecionar(_evento=None):
            sel=lista.selection()
            if not sel: return
            try:
                par = _avaliacao_11i.detalhes(sel[0])
                cod = _avaliacao_11i.motivo(sel[0])
                sufixo = '\n\nMotivo: '+_avaliacao_11i.MOTIVOS[cod][0] if cod is not None else ''
                mostrar('Pergunta:\n'+par[0]+'\n\nResposta avaliada:\n'+par[1]+sufixo if par else 'Avaliação removida.')
            except Exception as erro:
                messagebox.showerror('Avaliações',str(erro),parent=janela)
        def excluir():
            sel=lista.selection()
            if not sel or not messagebox.askyesno('Remover avaliação','Remover a avaliação e sua cópia da pergunta/resposta? O chat original não será alterado.',parent=janela): return
            try:
                _avaliacao_11i.excluir(sel[0])
                self._atualizar_votos_11i(sel[0],None)
                atualizar()
            except Exception as erro:
                messagebox.showerror('Avaliações',str(erro),parent=janela)
        def informar_motivo():
            from tkinter import simpledialog
            sel = lista.selection()
            if not sel:
                messagebox.showinfo('Avaliações', 'Selecione uma avaliação negativa.', parent=janela); return
            if lista.item(sel[0], 'values')[0] != 'Não gostei':
                messagebox.showinfo('Avaliações', 'O motivo é destinado às avaliações negativas.', parent=janela); return
            try:
                atual = _avaliacao_11i.motivo(sel[0])
                opcoes = '\n'.join(f'{k}. {v[0]}' for k,v in _avaliacao_11i.MOTIVOS.items())
                escolha = simpledialog.askinteger('Motivo da avaliação', 'Escolha um motivo:\n'+opcoes, minvalue=1, maxvalue=6, initialvalue=atual or 1, parent=janela)
                if escolha is None: return
                if not messagebox.askyesno('Salvar motivo', 'Salvar este motivo na avaliação selecionada?', parent=janela): return
                _avaliacao_11i.registrar_motivo(sel[0], escolha)
                atualizar()
                if lista.exists(sel[0]):
                    lista.selection_set(sel[0]); selecionar()
            except Exception as erro:
                messagebox.showerror('Avaliações',str(erro),parent=janela)
        def analisar():
            try:
                rel, sugestoes = _avaliacao_11i.relatorio_12j()
                mostrar(rel)
                if sugestoes and messagebox.askyesno('Sugestões de melhoria', 'Copiar recomendações para usar em perguntas futuras? Nenhuma mudança automática será feita.', parent=janela):
                    janela.clipboard_clear(); janela.clipboard_append(sugestoes)
            except Exception as erro:
                messagebox.showerror('Avaliações',str(erro),parent=janela)
        linha_12j = tk.Frame(janela,bg=BG); linha_12j.pack(fill='x',padx=12,pady=4)
        self._botao(linha_12j,'Registrar motivo',informar_motivo).pack(side='left',padx=4)
        self._botao(linha_12j,'Analisar qualidade',analisar).pack(side='left',padx=4)
        lista.bind('<<TreeviewSelect>>',selecionar)
        botoes=tk.Frame(janela,bg=BG); botoes.pack(fill='x',padx=12,pady=8)
        for nome, acao in (('Atualizar',atualizar),('Remover avaliação',excluir),('Fechar',janela.destroy)):
            self._botao(botoes,nome,acao).pack(side='left',padx=4)
        atualizar()

    def _mensagem(self, autor: str, texto: str, avaliacao_11i=None) -> None:
        self._desativar_11g()
        # Só segue as novas mensagens se o usuário já estava no final.
        if self.canvas.yview()[1] >= 0.999:
            self._seguir_chat = True
        eh_usuario = autor == "Você"
        linha = tk.Frame(self.msgs, bg=BG)
        linha.pack(fill="x", padx=16, pady=10)
        cor = BUBBLE_USER if eh_usuario else BUBBLE_IA
        bal = (_PainelCurvo11K1(linha, cor, raio=25, padx=22, pady=15)
               if eh_usuario else tk.Frame(linha, bg=cor, padx=16, pady=11))
        bal._usuario_11k1 = eh_usuario
        bal.pack(side="right" if eh_usuario else "left", padx=4)
        if eh_usuario:
            self._vincular_rolagem_chat(bal._fundo_curva)
        cab = tk.Label(bal, text=autor, fg=WHITE if eh_usuario else "#D4AF37",
                       bg=cor, font=(FONT, 9, "bold"), anchor="w")
        cab.pack(anchor="w", pady=(0, 4))
        campo = tk.Text(bal, bg=cor, fg=WHITE, font=(FONT, 11), wrap="word",
                        relief="flat", bd=0, highlightthickness=0, padx=0, pady=0,
                        width=1, height=1, cursor="xterm", takefocus=True,
                        selectbackground="#585858", selectforeground=WHITE,
                        exportselection=False)
        if eh_usuario:
            campo.insert("1.0", texto)
        else:
            self._formatar_resposta_chat(campo, texto)
        campo.configure(state="disabled")
        campo.pack(anchor="w")
        def selecionar(_evento):
            self._seguir_chat = False
            campo.focus_set()
        campo.bind("<Button-1>", selecionar, add="+")
        campo.bind("<Control-c>", lambda _e: self._copiar_chat(campo))
        campo.bind("<Control-C>", lambda _e: self._copiar_chat(campo))
        def selecionar_tudo(_evento):
            campo.tag_add("sel", "1.0", "end-1c")
            return "break"
        campo.bind("<Control-a>", selecionar_tudo)
        campo.bind("<Button-3>", self._menu_texto_chat)
        self._acoes_mensagem(bal, campo, texto, eh_usuario, cor, avaliacao_11i)
        for widget in (linha, bal, cab, campo):
            self._vincular_rolagem_chat(widget)
        self._agendar_layout_chat()

    def _tarefa(self, tipo: str, **kwargs) -> None:
        if self._chat_pendente and tipo != "fechar":
            return
        self.entrada_worker.put({"tipo": tipo, **kwargs})

    def _enviar_por_enter(self, _evento):
        self.enviar_texto()
        return "break"

    def _nova_linha_campo(self, _evento):
        if self._chat_pendente:
            return "break"
        if self.campo.tag_ranges("sel"):
            self.campo.delete("sel.first", "sel.last")
        self.campo.insert("insert", "\n")
        self.campo.see("insert")
        self._agendar_campo()
        return "break"

    def _campo_modificado(self, _evento=None):
        if self.campo.edit_modified():
            self.campo.edit_modified(False)
            self._agendar_campo()

    def _agendar_campo(self, _evento=None):
        if self._campo_layout_id is None:
            self._campo_layout_id = self.after_idle(self._ajustar_campo)

    def _ajustar_campo(self):
        self._campo_layout_id = None
        self._placeholder_11k1()
        n = int(self.campo.tk.call(self.campo._w, "count", "-update", "-displaylines",
                                  "1.0", "end-1c") or 0) + 1
        altura = max(2, min(6, n))
        if int(self.campo.cget("height")) != altura:
            self.campo.configure(height=altura)
        self.campo.see("insert")

    def enviar_texto(self) -> None:
        if self._chat_pendente:
            return
        texto = self.campo.get("1.0", "end-1c").strip()
        if not texto:
            return
        confirmado = False
        if texto.casefold() in ("/esquecer tudo", "/limpar historico") or texto.casefold().startswith("/apagar "):
            confirmado = messagebox.askyesno(
                "Confirmar exclusão", "Excluir o histórico do chat ativo ou as memórias pessoais, conforme o comando digitado?"
            )
            if not confirmado:
                return
        self.campo.delete("1.0", "end")
        self.campo.edit_reset()
        self._agendar_campo()
        self._mensagem("Você", texto)
        if self.escuta_ativa:
            self.motor.parar_escuta.set()
            self._tarefa("parar")
            self._mostrar_modo_escuta("desligado")
        self._tarefa("texto", texto=texto, confirmado=confirmado)

    def ouvir_uma(self) -> None:
        if self._chat_pendente:
            return
        if self.escuta_ativa:
            self._parar_escuta()
        self._tarefa("ouvir")

    def _mostrar_modo_escuta(self, modo: str) -> None:
        """Atualiza somente a GUI; não altera o estado do motor diretamente."""
        self.modo_escuta = modo
        self.escuta_ativa = modo != "desligado"
        self.btn_continuo.configure(
            text="◉  Escuta contínua: LIGADA" if modo == "livre"
            else "◉  Escuta contínua: DESL.",
            bg="#0D9488" if modo == "livre" else SIDE)
        self.btn_nome.configure(
            text="✦  Chamar Maestro: LIGADO" if modo == "nome"
            else "✦  Chamar Maestro: DESL.",
            bg="#0D9488" if modo == "nome" else SIDE)

    def _parar_escuta(self) -> None:
        self.motor.parar_escuta.set()  # Interrompe o microfone imediatamente.
        self._tarefa("parar")
        self._mostrar_modo_escuta("desligado")

    def _iniciar_escuta(self, modo: str) -> None:
        if self.escuta_ativa:
            self._parar_escuta()
        self._tarefa("continuo", ativacao=(modo == "nome"))
        self._mostrar_modo_escuta(modo)
        if modo == "nome":
            self.diagnostico_voz.set("Microfone ligado. Diga 'Maestro, que horas são?' e faça uma pausa.")

    def alternar_continuo(self) -> None:
        if self._chat_pendente:
            return
        if self.modo_escuta == "livre":
            self._parar_escuta()
        else:
            self._iniciar_escuta("livre")

    def alternar_ativacao(self) -> None:
        if self._chat_pendente:
            return
        if self.modo_escuta == "nome":
            self._parar_escuta()
        else:
            self._iniciar_escuta("nome")

    def alternar_voz(self) -> None:
        self._tarefa("alternar_voz")

    def alterar_modo(self) -> None:
        if self._chat_pendente:
            return
        self._tarefa("modo", valor=self.modo_var.get())

    def mostrar_memorias(self) -> None:
        self._tarefa("memorias")

    def recarregar_historico(self) -> None:
        self._tarefa("historico")

    def mostrar_ajuda(self) -> None:
        messagebox.showinfo(
            "Comandos Maestro 1.1",
            "Você pode digitar ou falar perguntas.\n\n"
            "• 'Que horas são?' consulta o relógio do computador.\n"
            "• 'Abrir calculadora', 'Abrir bloco de notas', 'Abrir explorador'.\n"
            "• 'Lembre que ...' grava uma lembrança.\n"
            "• /memorias mostra o que foi salvo.\n"
            "• /maestro ativa a escuta por nome.\n"
            "• /rapido e /detalhado alteram a extensão da resposta.\n"
            "• /testevoz testa o áudio.\n"
            "• /desempenho mostra duração da IA e da fala.\n"
            "• /apagar N, /esquecer tudo e /limpar historico exigem confirmação.\n"
            "• /agente professor|programador|analista|redator|memoria ... consulta um agente "
            "(digite /agente para ver todos).\n"
            "• /status mostra modelo, modo, voz e escuta.\n\n"
            "Guia completo: GUIA_MAESTRO_LINUX.md, na pasta do Maestro.\n\n"
            "O botão 'Chamar Maestro' ativa a escuta por nome. "
            "Diga 'Maestro, que horas são?' ou diga só 'Maestro', "
            "faça uma pausa e pergunte em até 12 segundos.\n\n"
            "Use o botão novamente para desligar o microfone. "
            "Enquanto o Maestro fala, o microfone fica fechado. "
            "A escuta ocorre localmente com Vosk; o nome pode ser reconhecido "
            "de maneira imperfeita em ambientes com ruído."
        )

    def _janela_memorias(self, fatos: list[tuple[int, str]]) -> None:
        janela = tk.Toplevel(self)
        janela.title("Memórias locais do Maestro")
        janela.geometry("620x420")
        janela.configure(bg=BG)
        tk.Label(janela, text="Minhas memórias", bg=BG, fg=TEAL,
                 font=(FONT, 17, "bold")).pack(anchor="w", padx=22, pady=(18, 10))
        txt = tk.Text(janela, bg=PANEL, fg=WHITE, font=(FONT, 11),
                      relief="flat", wrap="word", padx=14, pady=12)
        txt.pack(fill="both", expand=True, padx=22, pady=(0, 20))
        if not fatos:
            txt.insert("end", "Nenhuma memória salva até o momento.")
        for identificador, fato in fatos:
            txt.insert("end", f"[{identificador}] {fato}\n\n")
        txt.configure(state="disabled")

    def _verificar_eventos(self) -> None:
        try:
            while True:
                tipo, valor = self.eventos.get_nowait()
                if tipo == "stream_inicio_11f":
                    self._alvo_parar_11f = valor
                    self._estado_parar_11k1("disabled" if valor.is_set() else "normal")
                elif tipo == "stream_11e":
                    alvo = getattr(self, "_alvo_parar_11f", None)
                    if alvo is not None and not alvo.is_set():
                        self._mostrar_stream_11e(valor)
                elif tipo == "stream_fim_11e":
                    self._fim_stream_11e()
                elif tipo == "mensagem":
                    self._mensagem(*valor)
                elif tipo == "par_11g":
                    self._ativar_11g(valor)
                elif tipo == "versoes_11g":
                    self._mostrar_versoes_11g(valor)
                elif tipo == "fim_11g":
                    self._liberar_chat_11c()
                    self.status.set(valor)
                elif tipo == "historico":
                    self._desativar_11g()
                    self._seguir_chat = True
                    for filho in self.msgs.winfo_children():
                        filho.destroy()
                    if not valor:
                        self._mensagem("Maestro", "Histórico vazio. Pode começar a conversar!")
                    else:
                        for item in valor:
                            self._mensagem("Você" if item["role"] == "user" else "Maestro",
                                           item["content"], item.get("avaliacao_11i"))
                elif tipo == "chats_lateral_11d":
                    self._ativo_11d, self._chats_11d = valor
                    for ident, titulo, _data in self._chats_11d:
                        if ident == self._ativo_11d:
                            self.chat_titulo.set(titulo)
                            break
                    self._renderizar_chats_11d()
                elif tipo == "chat_atual":
                    self.chat_titulo.set(valor[1])
                    self._liberar_chat_11c()
                elif tipo == "chats_lista":
                    self._liberar_chat_11c()
                    self._janela_chats_11c(valor)
                elif tipo == "chat_falha":
                    self._liberar_chat_11c()
                    messagebox.showerror("Conversas", valor, parent=self)
                elif tipo == "estado":
                    self.status.set(valor)
                elif tipo == "aviso":
                    self.status.set("Aviso: " + valor[:100])
                elif tipo == "erro":
                    self.status.set("Erro")
                    self._mensagem("Maestro", "Aviso: " + valor)
                elif tipo == "voz":
                    self.voz_ativa = bool(valor)
                    self.btn_voz.configure(text="◖  Voz: LIGADA" if valor else "◖  Voz: DESL.",
                                           bg="#0D9488" if valor else SIDE)
                elif tipo == "continuo":
                    if not valor:
                        self._mostrar_modo_escuta("desligado")
                elif tipo == "modo_escuta":
                    self._mostrar_modo_escuta(valor)
                elif tipo == "escuta_diagnostico":
                    self.diagnostico_voz.set("Vosk reconheceu: " + valor[:160])
                elif tipo == "escuta_parcial":
                    self.diagnostico_voz.set("Ouvindo: " + valor[:160])
                elif tipo == "escuta_ignorada":
                    self.diagnostico_voz.set("Ignorado: " + valor[:160])
                elif tipo == "microfone_aberto":
                    self.diagnostico_voz.set(valor[:160])
                elif tipo == "memorias":
                    self._janela_memorias(valor)
                elif tipo == "modo":
                    self.modo_var.set(valor)
                elif tipo == "desempenho":
                    self.status.set(valor)
        except queue.Empty:
            pass
        self.after(100, self._verificar_eventos)

    def fechar(self) -> None:
        self.motor.parar_escuta.set()
        self.motor.encerrar.set()
        self.motor.solicitar_parada_11f()
        self._tarefa("fechar")
        self.destroy()


def main() -> None:
    MaestroGUI().mainloop()


if __name__ == "__main__":
    main()
