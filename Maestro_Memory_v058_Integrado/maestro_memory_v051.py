r"""MAESTRO MEMORY 0.5.1 — busca hibrida offline ChatGPT/Claude (laboratorio).

Experimento independente: NAO altera o Maestro, esther_memoria.sqlite3 ou
arquivos originais das exportacoes. Nenhum dado e enviado pela internet.

Bancos de importacao sao criados SOMENTE depois de selecao + confirmacao IMPORTAR:
    %USERPROFILE%\Maestro_Experimentos\maestro_memory_v051\conversas_importadas.sqlite3

ATENCAO: esse banco NAO tem criptografia e pode conter dados pessoais.
Anexos e blocos nao textuais sao ignorados. Busca: palavras (FTS5) +
semantica local (EmbeddingGemma / Ollama), com indice criado somente
mediante confirmacao. Nao copie banco pessoal da v0.3.1 automaticamente.

Uso no PyCharm: python maestro_memory_v051.py
Testes: python testes_maestro_memory_v051.py
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
import sqlite3
import zipfile
from pathlib import Path, PurePosixPath
from contextlib import closing
from typing import Any


@dataclass(frozen=True)
class MensagemUnificada:
    origem: str
    conversa_id: str
    titulo: str
    mensagem_id: str
    papel: str
    data_utc: str
    texto: str
    chave: str


def identificar_formato(objeto: object) -> str:
    """Identifica o formato pelos campos; nao pelo nome do arquivo."""
    if not isinstance(objeto, list):
        raise ValueError("Esperada uma lista de conversas em formato JSON.")
    amostras = [x for x in objeto if isinstance(x, dict)]
    if not amostras:
        raise ValueError("Nao foi possivel reconhecer um formato vazio.")
    chatgpt = any(isinstance(x.get("mapping"), dict) for x in amostras)
    claude = any(isinstance(x.get("chat_messages"), list) for x in amostras)
    if chatgpt and not claude:
        return "ChatGPT"
    if claude and not chatgpt:
        return "Claude"
    raise ValueError("Formato misto ou desconhecido: importacao recusada.")


def normalizar_data(valor: object) -> str:
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        try:
            return datetime.fromtimestamp(valor, tz=timezone.utc).isoformat()
        except (ValueError, OverflowError, OSError):
            return ""
    if isinstance(valor, str) and valor.strip():
        try:
            data = datetime.fromisoformat(valor.strip().replace("Z", "+00:00"))
            if data.tzinfo is None:
                return ""  # Evita inventar fuso horario.
            return data.astimezone(timezone.utc).isoformat()
        except ValueError:
            return ""
    return ""


def texto_chatgpt(conteudo: object) -> str:
    if not isinstance(conteudo, dict):
        return ""
    partes = conteudo.get("parts")
    if not isinstance(partes, list):
        return ""
    blocos = []
    for parte in partes:
        if isinstance(parte, str):
            blocos.append(parte)
        elif isinstance(parte, dict) and parte.get("content_type", parte.get("type")) == "text":
            if isinstance(parte.get("text"), str):
                blocos.append(parte["text"])
    return "\n".join(x.strip() for x in blocos if x.strip()).strip()


def texto_claude(mensagem: dict[str, Any]) -> str:
    conteudo = mensagem.get("content")
    if isinstance(conteudo, list):
        blocos = [p.get("text", "") for p in conteudo if isinstance(p, dict)
                  and p.get("type") == "text" and isinstance(p.get("text"), str)]
        return "\n".join(x.strip() for x in blocos if x.strip()).strip()
    # Compatibilidade com exportacoes que trazem apenas o texto simples.
    texto = mensagem.get("text")
    return texto.strip() if isinstance(texto, str) else ""


def id_estavel(origem: str, conversa: str, mensagem_id: object,
              papel: str, texto: str, data: str, posicao: int) -> tuple[str, str]:
    if isinstance(mensagem_id, str) and mensagem_id.strip():
        ident = mensagem_id.strip()
    else:
        # Identificador substituto deterministico; nao se apoia em hash() do Python.
        base = json.dumps([papel, texto, data, posicao], ensure_ascii=False)
        ident = sha256(base.encode("utf-8")).hexdigest()[:24]
    return ident, f"{origem}:{conversa}:{ident}"


def ramo_ativo(mapping: dict[str, Any], atual: object) -> list[dict[str, Any]]:
    """Prefere a trilha corrente da conversa; impede ciclos em mapping malformado."""
    if isinstance(atual, str) and atual in mapping:
        visitados: set[str] = set()
        trilha: list[dict[str, Any]] = []
        no: object = atual
        while isinstance(no, str) and no in mapping and no not in visitados:
            visitados.add(no)
            valor = mapping[no]
            if not isinstance(valor, dict):
                break
            trilha.append(valor)
            no = valor.get("parent")
        trilha.reverse()
        return trilha
    # Exportacoes sem current_node: nao promete resolver ramos alternativos.
    return [x for x in mapping.values() if isinstance(x, dict)]


def normalizar_chatgpt(conversas: object) -> list[MensagemUnificada]:
    if identificar_formato(conversas) != "ChatGPT":
        raise ValueError("Dados nao reconhecidos como ChatGPT.")
    saida: list[MensagemUnificada] = []
    for indice_c, conversa in enumerate(conversas):
        if not isinstance(conversa, dict) or not isinstance(conversa.get("mapping"), dict):
            continue
        conversa_id = str(conversa.get("id") or conversa.get("conversation_id") or f"sem-id-{indice_c}")
        titulo = str(conversa.get("title") or "Sem titulo")
        nos = ramo_ativo(conversa["mapping"], conversa.get("current_node"))
        for indice_m, no in enumerate(nos):
            mensagem = no.get("message")
            if not isinstance(mensagem, dict):
                continue
            autor = mensagem.get("author") or {}
            papel = autor.get("role") if isinstance(autor, dict) else None
            if papel not in ("user", "assistant"):
                continue
            texto = texto_chatgpt(mensagem.get("content"))
            if not texto:
                continue
            data = normalizar_data(mensagem.get("create_time") or conversa.get("create_time"))
            ident, chave = id_estavel("ChatGPT", conversa_id, mensagem.get("id"), papel,
                                     texto, data, indice_m)
            saida.append(MensagemUnificada("ChatGPT", conversa_id, titulo,
                                           ident, papel, data, texto, chave))
    return saida


def normalizar_claude(conversas: object) -> list[MensagemUnificada]:
    if identificar_formato(conversas) != "Claude":
        raise ValueError("Dados nao reconhecidos como Claude.")
    saida: list[MensagemUnificada] = []
    for indice_c, conversa in enumerate(conversas):
        if not isinstance(conversa, dict) or not isinstance(conversa.get("chat_messages"), list):
            continue
        conversa_id = str(conversa.get("uuid") or conversa.get("id") or f"sem-id-{indice_c}")
        titulo = str(conversa.get("name") or conversa.get("title") or "Sem titulo")
        for indice_m, mensagem in enumerate(conversa["chat_messages"]):
            if not isinstance(mensagem, dict):
                continue
            autor = mensagem.get("sender")
            papel = {"human": "user", "user": "user", "assistant": "assistant"}.get(autor)
            if not papel:
                continue
            texto = texto_claude(mensagem)
            if not texto:
                continue
            data = normalizar_data(mensagem.get("created_at") or conversa.get("created_at"))
            ident, chave = id_estavel("Claude", conversa_id, mensagem.get("uuid") or mensagem.get("id"),
                                     papel, texto, data, indice_m)
            saida.append(MensagemUnificada("Claude", conversa_id, titulo,
                                           ident, papel, data, texto, chave))
    return saida


def reunir_sem_duplicatas(*colecoes: list[MensagemUnificada]) -> list[MensagemUnificada]:
    registros: dict[str, MensagemUnificada] = {}
    for colecao in colecoes:
        for item in colecao:
            registros.setdefault(item.chave, item)
    return list(registros.values())


def criar_indice_temporario(registros: list[MensagemUnificada]) -> sqlite3.Connection:
    """Nunca cria .db no disco: database_list registra o caminho como vazio."""
    conexao = sqlite3.connect(":memory:")
    try:
        conexao.execute("CREATE VIRTUAL TABLE pesquisa USING fts5(chave UNINDEXED, origem UNINDEXED, titulo, texto)")
        conexao.executemany(
            "INSERT INTO pesquisa(chave, origem, titulo, texto) VALUES (?, ?, ?, ?)",
            [(r.chave, r.origem, r.titulo, r.texto) for r in registros],
        )
    except Exception:
        conexao.close()
        raise
    return conexao


def pesquisar(conexao: sqlite3.Connection, consulta: str) -> list[tuple[str, str]]:
    palavras = re.findall(r"[^\W_]+", consulta, flags=re.UNICODE)
    if not palavras:
        return []
    # Construcao segura da expressao FTS: tokens normalizados, sem operadores do usuario.
    expressao = " OR ".join('"' + p.replace('"', '') + '"' for p in palavras[:12])
    return conexao.execute(
        "SELECT origem, titulo FROM pesquisa WHERE pesquisa MATCH ? ORDER BY bm25(pesquisa) LIMIT 10",
        (expressao,),
    ).fetchall()




# ---------- Leitura controlada de JSON / ZIP, sem extracao ----------
MAX_JSON_BYTES = 60 * 1024 * 1024
MAX_ZIP_BYTES = 250 * 1024 * 1024
MAX_TOTAL_JSON_BYTES = 180 * 1024 * 1024
MAX_JSON_NO_ZIP = 30
MAX_CONVERSAS = 15_000
MAX_MENSAGENS = 250_000
CAMINHO_BANCO = Path(__file__).resolve().parent.parent / "Maestro_Dados" / "conversas_importadas.sqlite3"


@dataclass(frozen=True)
class ConversaPrevia:
    origem: str
    conversa_id: str
    titulo: str
    data_utc: str
    mensagens: tuple[MensagemUnificada, ...]

    @property
    def chave(self) -> str:
        return f"{self.origem}:{self.conversa_id}"


def _nome_json_conversa(nome: str) -> bool:
    """Apenas JSONs com nome relacionado a conversas; nao confia no nome do ZIP."""
    normal = nome.replace("\\", "/")
    if normal.startswith("/") or ".." in PurePosixPath(normal).parts:
        return False
    base = PurePosixPath(normal).name.lower()
    return base.endswith(".json") and "conversation" in base


def _json_texto(blob: bytes, origem: str) -> object:
    try:
        return json.loads(blob.decode("utf-8-sig"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"JSON invalido em {origem}: {exc}") from exc


def _ler_json_individual(caminho: Path) -> list[object]:
    if caminho.stat().st_size > MAX_JSON_BYTES:
        raise ValueError(f"JSON grande demais para esta versao (limite {MAX_JSON_BYTES // 1024**2} MiB).")
    with caminho.open("rb") as arquivo:
        conteudo = arquivo.read(MAX_JSON_BYTES + 1)
    if len(conteudo) > MAX_JSON_BYTES:
        raise ValueError("Limite de seguranca do JSON excedido.")
    return [_json_texto(conteudo, caminho.name)]


def _ler_zip(caminho: Path) -> list[object]:
    if caminho.stat().st_size > MAX_ZIP_BYTES:
        raise ValueError("ZIP maior que 250 MiB; use um arquivo menor neste laboratorio.")
    documentos = []
    total_descompactado = 0
    try:
        with zipfile.ZipFile(caminho, "r") as zipf:
            if len(zipf.infolist()) > 5000:
                raise ValueError("ZIP com quantidade excessiva de arquivos; importacao recusada.")
            candidatas = [info for info in zipf.infolist()
                          if not info.is_dir() and _nome_json_conversa(info.filename)]
            if not candidatas:
                raise ValueError("Nenhum JSON de conversas encontrado no ZIP.")
            if len(candidatas) > MAX_JSON_NO_ZIP:
                raise ValueError("ZIP contem muitos JSONs de conversas; importacao recusada.")
            for info in candidatas:
                if info.flag_bits & 1:
                    raise ValueError("ZIP criptografado nao e aceito nesta versao.")
                if info.file_size > MAX_JSON_BYTES:
                    raise ValueError(f"Arquivo interno grande demais: {info.filename}")
                total_descompactado += info.file_size
                if total_descompactado > MAX_TOTAL_JSON_BYTES:
                    raise ValueError("Limite total de JSONs dentro do ZIP excedido.")
                # Protecao simples contra compressao anormal; sem descompactar em disco.
                if info.file_size > 1024 * 1024 and info.file_size / max(1, info.compress_size) > 500:
                    raise ValueError("ZIP com taxa de compressao suspeita; recusado.")
                with zipf.open(info, "r") as entrada:
                    conteudo = entrada.read(MAX_JSON_BYTES + 1)
                if len(conteudo) > MAX_JSON_BYTES or len(conteudo) != info.file_size:
                    raise ValueError("Tamanho do JSON interno inesperado.")
                obj = _json_texto(conteudo, info.filename)
                # Outros arquivos com nome 'conversation' podem ser metadados.
                try:
                    identificar_formato(obj)
                except ValueError:
                    continue
                documentos.append(obj)
    except (zipfile.BadZipFile, EOFError, RuntimeError) as exc:
        raise ValueError(f"ZIP invalido ou danificado: {exc}") from exc
    if not documentos:
        raise ValueError("Nenhuma conversa ChatGPT/Claude reconhecida no ZIP.")
    return documentos


def carregar_documentos(caminho: Path) -> list[object]:
    if not caminho.is_file():
        raise ValueError("Arquivo nao encontrado. Confira o caminho informado.")
    if caminho.suffix.lower() == ".json":
        return _ler_json_individual(caminho)
    if caminho.suffix.lower() == ".zip":
        return _ler_zip(caminho)
    raise ValueError("Formato nao aceito: escolha um arquivo .json ou .zip.")


def _id_conversa_fallback(raw: dict[str, Any]) -> str:
    """Identificador deterministico para exportacoes sem ID: evita colisoes."""
    serial = json.dumps(raw, sort_keys=True, ensure_ascii=False)
    return "sem-id-" + sha256(serial.encode("utf-8")).hexdigest()[:24]


def preparar_conversas(documentos: list[object]) -> list[ConversaPrevia]:
    """Normaliza, une exportacoes fragmentadas e evita conversas duplicadas."""
    agrupadas: dict[str, ConversaPrevia] = {}
    total = 0
    for documento in documentos:
        origem = identificar_formato(documento)
        for raw in documento:
            if not isinstance(raw, dict):
                continue
            if origem == "ChatGPT":
                if not isinstance(raw.get("mapping"), dict):
                    continue
                ident = str(raw.get("id") or raw.get("conversation_id") or _id_conversa_fallback(raw))
                titulo = str(raw.get("title") or "Sem titulo")
                data = normalizar_data(raw.get("create_time"))
                convertido = {**raw, "id": ident}
                mensagens = normalizar_chatgpt([convertido])
            else:
                if not isinstance(raw.get("chat_messages"), list):
                    continue
                ident = str(raw.get("uuid") or raw.get("id") or _id_conversa_fallback(raw))
                titulo = str(raw.get("name") or raw.get("title") or "Sem titulo")
                data = normalizar_data(raw.get("created_at"))
                convertido = {**raw, "uuid": ident}
                mensagens = normalizar_claude([convertido])
            if not mensagens:
                continue
            total += len(mensagens)
            if total > MAX_MENSAGENS:
                raise ValueError("Quantidade de mensagens excede o limite do laboratorio.")
            chave = f"{origem}:{ident}"
            if chave in agrupadas:
                antiga = agrupadas[chave]
                unicas = reunir_sem_duplicatas(list(antiga.mensagens), mensagens)
                agrupadas[chave] = ConversaPrevia(origem, ident, antiga.titulo,
                                                    antiga.data_utc or data, tuple(unicas))
            else:
                agrupadas[chave] = ConversaPrevia(origem, ident, titulo, data, tuple(mensagens))
                if len(agrupadas) > MAX_CONVERSAS:
                    raise ValueError("Quantidade de conversas excede o limite do laboratorio.")
    return list(agrupadas.values())


# ---------- Banco experimental: criado so APOS escolha e confirmacao ----------
def abrir_banco_laboratorio(caminho: Path) -> sqlite3.Connection:
    """Caminho fixo fora do Maestro. Parametro so para facilitar testes em tmpdir."""
    caminho.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(caminho))
    try:
        con.execute("""CREATE TABLE IF NOT EXISTS mensagens (
          chave TEXT PRIMARY KEY, origem TEXT NOT NULL, conversa_id TEXT NOT NULL,
          titulo TEXT NOT NULL, mensagem_id TEXT NOT NULL, papel TEXT NOT NULL,
          data_utc TEXT NOT NULL, texto TEXT NOT NULL
        )""")
        con.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS pesquisa USING fts5(
          chave UNINDEXED, titulo, texto, tokenize='unicode61 remove_diacritics 2'
        )""")
        con.execute("""CREATE TRIGGER IF NOT EXISTS mensagens_inseridas
          AFTER INSERT ON mensagens BEGIN
            INSERT INTO pesquisa(chave, titulo, texto)
            VALUES (new.chave, new.titulo, new.texto);
          END""")
        con.execute("""CREATE TRIGGER IF NOT EXISTS mensagens_atualizadas
          AFTER UPDATE OF titulo, texto ON mensagens BEGIN
            DELETE FROM pesquisa WHERE chave=old.chave;
            INSERT INTO pesquisa(chave, titulo, texto)
            VALUES (new.chave, new.titulo, new.texto);
          END""")
        con.commit()
    except Exception:
        con.close()
        raise
    return con


class ResultadoImportacao(tuple):
    """Compativel com o retorno antigo (novas,total), mas informa edicoes."""
    def __new__(cls, novas: int, total: int, atualizadas: int):
        obj = super().__new__(cls, (novas, total))
        obj.atualizadas = atualizadas
        return obj


def importar_selecionadas(con: sqlite3.Connection, conversas: list[ConversaPrevia]) -> ResultadoImportacao:
    """Inclui novas mensagens e atualiza SOMENTE registros selecionados alterados.

    A janela exige IMPORTAR antes de chamar esta funcao. Sem mudanca,
    nao regrava a mensagem; o indice semantico e atualizado separadamente.
    """
    todas = reunir_sem_duplicatas(*(list(c.mensagens) for c in conversas))
    novas = atualizadas = 0
    with con:
        for m in todas:
            linha = con.execute("""SELECT titulo, papel, data_utc, texto FROM mensagens
                                      WHERE chave=?""", (m.chave,)).fetchone()
            if linha is None:
                con.execute("""INSERT INTO mensagens
                  (chave, origem, conversa_id, titulo, mensagem_id, papel, data_utc, texto)
                  VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                  (m.chave, m.origem, m.conversa_id, m.titulo, m.mensagem_id,
                   m.papel, m.data_utc, m.texto))
                novas += 1
            elif linha != (m.titulo, m.papel, m.data_utc, m.texto):
                con.execute("""UPDATE mensagens SET titulo=?, papel=?, data_utc=?, texto=?
                               WHERE chave=?""",
                            (m.titulo, m.papel, m.data_utc, m.texto, m.chave))
                atualizadas += 1
    return ResultadoImportacao(novas, contar_registros(con), atualizadas)


def contar_registros(con: sqlite3.Connection) -> int:
    return int(con.execute("SELECT COUNT(*) FROM mensagens").fetchone()[0])


def pesquisar_laboratorio(con: sqlite3.Connection, consulta: str) -> list[tuple[str, str]]:
    palavras = re.findall(r"[^\W_]+", consulta, flags=re.UNICODE)[:12]
    if not palavras:
        return []
    expressao = " OR ".join('"' + p.replace('"', '') + '"' for p in palavras)
    return con.execute("""SELECT m.origem, m.titulo FROM pesquisa p
        JOIN mensagens m ON m.chave = p.chave
        WHERE pesquisa MATCH ? ORDER BY bm25(pesquisa) LIMIT 10""", (expressao,)).fetchall()



# ---------- Interface grafica independente (Windows / Tkinter) ----------
import threading
import queue
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog


def pesquisar_com_detalhes(caminho: Path, consulta: str, limite: int = 60) -> list[dict[str, str]]:
    """Somente leitura: nunca cria banco se a importacao nao tiver ocorrido."""
    if not caminho.is_file():
        return []
    palavras = re.findall(r"[^\W_]+", consulta, flags=re.UNICODE)[:12]
    if not palavras:
        return []
    expressao = " OR ".join('"' + p + '"' for p in palavras)
    # as_uri() tambem e valido para o Windows: file:///C:/Users/...
    uri = caminho.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as con:
        linhas = con.execute("""
          SELECT m.origem, m.titulo, m.papel, m.data_utc, m.texto, m.conversa_id
          FROM pesquisa p JOIN mensagens m ON m.chave = p.chave
          WHERE pesquisa MATCH ? ORDER BY bm25(pesquisa) LIMIT ?
        """, (expressao, max(1, min(limite, 100)))).fetchall()
    return [dict(zip(("origem", "titulo", "papel", "data", "texto", "conversa_id"), x))
            for x in linhas]




# ---------- Biblioteca (consultas SOMENTE leitura, mesmo banco experimental) ----------
def listar_conversas_importadas(caminho: Path, limite: int = 2000) -> list[dict[str, object]]:
    """Retorna os grupos de mensagens existentes; nunca cria banco novo."""
    if not caminho.is_file():
        return []
    uri = caminho.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as con:
        registros = con.execute("""
            SELECT origem, conversa_id, MAX(titulo), COUNT(*), MIN(data_utc)
            FROM mensagens
            GROUP BY origem, conversa_id
            ORDER BY MAX(data_utc) DESC, MAX(titulo) COLLATE NOCASE
            LIMIT ?
        """, (max(1, min(limite, 5000)),)).fetchall()
    return [dict(zip(("origem", "conversa_id", "titulo", "mensagens", "data"), item))
            for item in registros]


def obter_mensagens_importadas(caminho: Path, origem: str, conversa_id: str,
                               limite: int = 500) -> list[dict[str, str]]:
    """Consulta parametrizada, em modo somente leitura, da conversa escolhida."""
    if not caminho.is_file():
        return []
    uri = caminho.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as con:
        registros = con.execute("""
            SELECT papel, data_utc, texto FROM mensagens
            WHERE origem = ? AND conversa_id = ?
            ORDER BY data_utc, rowid LIMIT ?
        """, (origem, conversa_id, max(1, min(limite, 1000)))).fetchall()
    return [dict(zip(("papel", "data", "texto"), item)) for item in registros]


# ---------- MAESTRO MEMORY 0.5.1: busca semantica LOCAL e explicita ----------
# O modelo embeddinggemma precisa estar instalado no Ollama. Nenhum download automatico.
# As bases v0.3.1 e v0.4 NAO sao acessadas nem alteradas pela v0.5.1.
import math
import unicodedata
import struct
import urllib.error
import urllib.request

MODELO_SEMANTICO = "embeddinggemma:latest"
URL_OLLAMA_LOCAL = "http://127.0.0.1:11434/api/embed"
CAMINHO_INDICE = CAMINHO_BANCO.parent / "indice_semantico.sqlite3"
MAX_MENSAGENS_INDEXAR = 20000  # teto explicito da versao experimental; lotes retomaveis
MAX_BLOCOS_MENSAGEM = 20
TAMANHO_BLOCO = 850
SOBREPOSICAO_BLOCO = 100
LIMIAR_SEMELHANCA = 0.35  # criterio de exibicao, nao probabilidade de acerto


def blocos_texto(texto: str) -> list[str]:
    """Divide mensagens longas em blocos sobrepostos, sem sair da memoria RAM."""
    texto = texto.strip()
    if not texto:
        return []
    blocos: list[str] = []
    inicio = 0
    while inicio < len(texto) and len(blocos) < MAX_BLOCOS_MENSAGEM:
        fim = min(len(texto), inicio + TAMANHO_BLOCO)
        blocos.append(texto[inicio:fim])
        if fim == len(texto):
            break
        inicio = fim - SOBREPOSICAO_BLOCO
    return blocos


def requisitar_embeddings(textos: list[str], modelo: str = MODELO_SEMANTICO,
                          timeout: int = 90) -> list[list[float]]:
    """Chama APENAS o Ollama em 127.0.0.1; nunca envia conversas a uma API externa."""
    if not textos:
        return []
    carga = json.dumps({"model": modelo, "input": textos}, ensure_ascii=False).encode("utf-8")
    pedido = urllib.request.Request(URL_OLLAMA_LOCAL, data=carga,
                                     headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(pedido, timeout=timeout) as resposta:
            dados = json.load(resposta)
    except (urllib.error.URLError, TimeoutError, OSError) as erro:
        raise RuntimeError("Nao foi possivel acessar o Ollama local. "
                           "Confirme que o Ollama esta ativo e embeddinggemma instalado. "
                           f"Detalhe: {erro}") from erro
    vetores = dados.get("embeddings") if isinstance(dados, dict) else None
    if not isinstance(vetores, list) or len(vetores) != len(textos):
        raise ValueError("Resposta invalida da API local de embeddings (quantidade diferente).")
    dimensao = None
    resultado = []
    for vetor in vetores:
        if not isinstance(vetor, list) or not vetor or len(vetor) > 8192:
            raise ValueError("O Ollama retornou um vetor invalido.")
        if not all(type(x) in (int, float) and math.isfinite(x) for x in vetor):
            raise ValueError("O Ollama retornou valores numericos invalidos.")
        if dimensao is None:
            dimensao = len(vetor)
        elif len(vetor) != dimensao:
            raise ValueError("O Ollama retornou vetores com dimensoes diferentes.")
        resultado.append([float(x) for x in vetor])
    return resultado


def serializar_vetor(vetor: list[float]) -> bytes:
    if not vetor or not all(math.isfinite(x) for x in vetor):
        raise ValueError("Vetor vazio ou invalido.")
    return struct.pack(f"<{len(vetor)}f", *vetor)


def desserializar_vetor(dados: bytes) -> list[float]:
    if not dados or len(dados) % 4:
        raise ValueError("Registro de vetor corrompido.")
    return list(struct.unpack(f"<{len(dados) // 4}f", dados))


def similaridade_cosseno(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    numerador = sum(x * y for x, y in zip(a, b))
    norma_a = math.sqrt(sum(x * x for x in a))
    norma_b = math.sqrt(sum(x * x for x in b))
    return numerador / (norma_a * norma_b) if norma_a and norma_b else 0.0


def _abrir_somente_leitura(caminho: Path) -> sqlite3.Connection:
    return sqlite3.connect(caminho.resolve().as_uri() + "?mode=ro", uri=True)


def _abrir_indice_para_escrita(caminho: Path) -> sqlite3.Connection:
    """So chamar apos confirmacao do usuario na interface."""
    caminho.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(caminho), timeout=20)
    try:
        con.execute("""CREATE TABLE IF NOT EXISTS vetores (
            chave TEXT NOT NULL,
            bloco INTEGER NOT NULL,
            modelo TEXT NOT NULL,
            hash_texto TEXT NOT NULL,
            dimensoes INTEGER NOT NULL,
            vetor BLOB NOT NULL,
            PRIMARY KEY(chave, bloco, modelo)
        )""")
        con.commit()
        return con
    except Exception:
        con.close()
        raise


def backup_laboratorio(*caminhos: Path, pasta: Path | None = None) -> list[Path]:
    """Backup seguro usando API SQLite; somente arquivos existentes da v0.5.1.

    Os backups NAO sao criptografados. Use apenas apos confirmacao IMPORTAR/INDEXAR.
    Nunca remove nem restaura arquivos automaticamente.
    """
    from datetime import datetime
    import secrets
    destino = pasta or (CAMINHO_BANCO.parent / "backups")
    fontes = [Path(c) for c in caminhos if Path(c).is_file()]
    if not fontes:
        return []
    destino.mkdir(parents=True, exist_ok=True)
    saida = []
    for fonte in fontes:
        marcador = datetime.now().strftime("%Y%m%d_%H%M%S_%f") + "_" + secrets.token_hex(3)
        copia = destino / f"{fonte.stem}_{marcador}.sqlite3"
        try:
            with closing(sqlite3.connect(fonte.resolve().as_uri() + "?mode=ro", uri=True)) as origem:
                with closing(sqlite3.connect(str(copia))) as grava:
                    origem.backup(grava)
                    if grava.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        raise RuntimeError("Backup experimental nao passou na verificacao de integridade.")
            soma = sha256(copia.read_bytes()).hexdigest()
            (copia.with_suffix(copia.suffix + ".sha256")).write_text(soma + "  " + copia.name + "\n", encoding="utf-8")
            saida.append(copia)
        except Exception:
            if copia.exists():
                copia.unlink()
            raise
    return saida


def _indexar_incremental_impl(banco: Path, indice: Path, *,
                       modelo: str = MODELO_SEMANTICO, gerador=None,
                       tamanho_lote: int = 8, max_lotes: int | None = None,
                       cancelar=None, progresso=None) -> dict[str, int | bool]:
    """Indexacao retomavel: transacao por lote; mensagens e vetores separados.

    Calcula hash por trecho; so grava vetores de blocos novos/modificados.
    Alteracoes durante a indexacao sao detectadas antes da gravacao.
    Nao modifica bancos v0.4.1 nem do Maestro principal.
    """
    if not banco.is_file():
        raise FileNotFoundError("Importe conversas ficticias na v0.5.1 antes de indexar.")
    if banco.resolve() == indice.resolve():
        raise ValueError("O indice nao pode sobrescrever o banco das mensagens.")
    if not (1 <= tamanho_lote <= 32):
        raise ValueError("Use lotes entre 1 e 32.")
    if max_lotes is not None and max_lotes < 0:
        raise ValueError("max_lotes invalido.")
    gerador = gerador or requisitar_embeddings
    with closing(_abrir_somente_leitura(banco)) as con:
        total = int(con.execute("SELECT COUNT(*) FROM mensagens").fetchone()[0])
        if total > MAX_MENSAGENS_INDEXAR:
            raise ValueError("Limite de 20.000 mensagens nesta versao experimental. Nenhum indice atualizado.")
        if total == 0:
            raise ValueError("Banco vazio.")
        registros = con.execute("SELECT chave, texto FROM mensagens ORDER BY rowid").fetchall()
    tarefas = []
    atuais = {}
    for chave, texto in registros:
        for bloco, trecho in enumerate(blocos_texto(texto)):
            digest = sha256(trecho.encode("utf-8")).hexdigest()
            atuais[(chave, bloco)] = digest
            tarefas.append((chave, bloco, digest, trecho))
    existentes = {}
    if indice.is_file():
        with closing(_abrir_somente_leitura(indice)) as con:
            try:
                existentes = {(chave, bloco): digest for chave, bloco, digest in con.execute(
                    "SELECT chave, bloco, hash_texto FROM vetores WHERE modelo=?", (modelo,))}
            except sqlite3.DatabaseError as exc:
                raise ValueError("Indice existente nao reconhecido; sera preservado.") from exc
    pendentes = [t for t in tarefas if existentes.get((t[0], t[1])) != t[2]]
    if not pendentes and set(existentes).issubset(atuais):
        return {"mensagens": total, "blocos": len(tarefas), "novos": 0,
                "pendentes": 0, "lotes": 0, "interrompido": False}
    if max_lotes == 0 or (cancelar is not None and cancelar.is_set()):
        return {"mensagens": total, "blocos": len(tarefas), "novos": 0,
                "pendentes": len(pendentes), "lotes": 0, "interrompido": True}
    novos = lotes = 0
    with closing(_abrir_indice_para_escrita(indice)) as con:
        dimensoes = con.execute("SELECT dimensoes FROM vetores WHERE modelo=? LIMIT 1", (modelo,)).fetchone()
        dimensao = dimensoes[0] if dimensoes else None
        for pos in range(0, len(pendentes), tamanho_lote):
            if (max_lotes is not None and lotes >= max_lotes) or (cancelar is not None and cancelar.is_set()):
                break
            grupo = pendentes[pos:pos + tamanho_lote]
            vetores = gerador([x[3] for x in grupo], modelo)
            if not isinstance(vetores, list) or len(vetores) != len(grupo):
                raise ValueError("Resposta do Ollama incompatível com o lote.")
            codificados = []
            for tarefa, vetor in zip(grupo, vetores):
                blob = serializar_vetor(vetor)
                if dimensao is None:
                    dimensao = len(vetor)
                if len(vetor) != dimensao:
                    raise ValueError("Dimensoes do modelo mudaram: indice preservado.")
                codificados.append((tarefa, blob, len(vetor)))
            # Confirma os hashes com o banco de origem antes de gravar o lote.
            with closing(_abrir_somente_leitura(banco)) as original:
                aptos = []
                for (chave, bloco, digest, _), blob, dim in codificados:
                    row = original.execute("SELECT texto FROM mensagens WHERE chave=?", (chave,)).fetchone()
                    if row is None:
                        continue
                    trechos = blocos_texto(row[0])
                    if bloco >= len(trechos) or sha256(trechos[bloco].encode("utf-8")).hexdigest() != digest:
                        continue
                    aptos.append((chave, bloco, modelo, digest, blob, dim))
            with con:
                con.executemany("""INSERT INTO vetores
                    (chave, bloco, modelo, hash_texto, vetor, dimensoes)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(chave,bloco,modelo) DO UPDATE SET
                      hash_texto=excluded.hash_texto, vetor=excluded.vetor,
                      dimensoes=excluded.dimensoes""", aptos)
            novos += len(aptos)
            lotes += 1
            if progresso is not None:
                progresso(lotes, (len(pendentes) + tamanho_lote - 1) // tamanho_lote, novos)
        interrompido = (novos < len(pendentes))
        # Limpa vetores de blocos antigos SOMENTE apos indexacao completa;
        # resultados obsoletos nunca serao exibidos em busca, mesmo se interrompido.
        if not interrompido:
            velhos = [(chave, bloco, modelo) for (chave, bloco), digest in existentes.items()
                      if atuais.get((chave, bloco)) != digest and (chave, bloco) not in
                      {(t[0], t[1]) for t in pendentes}]
            if velhos:
                with con:
                    con.executemany("DELETE FROM vetores WHERE chave=? AND bloco=? AND modelo=?", velhos)
    return {"mensagens": total, "blocos": len(tarefas), "novos": novos,
            "pendentes": max(0, len(pendentes) - novos), "lotes": lotes,
            "interrompido": interrompido}


def indexar_semantica(banco: Path, indice: Path, *,
                       modelo: str = MODELO_SEMANTICO, gerador=None,
                       tamanho_lote: int = 8, max_lotes: int | None = None,
                       cancelar=None, progresso=None) -> dict[str, int | bool]:
    """Protege indice novo vazio caso primeira chamada de embedding falhe."""
    indice_existia = indice.is_file()
    try:
        return _indexar_incremental_impl(banco, indice, modelo=modelo, gerador=gerador,
                tamanho_lote=tamanho_lote, max_lotes=max_lotes, cancelar=cancelar,
                progresso=progresso)
    except Exception:
        if not indice_existia and indice.is_file():
            try:
                with closing(_abrir_somente_leitura(indice)) as con:
                    quantidade = con.execute("SELECT COUNT(*) FROM vetores").fetchone()[0]
                if quantidade == 0:
                    indice.unlink()
            except (OSError, sqlite3.DatabaseError):
                pass
        raise


# Lista pequena de conectivos frequentes em perguntas de pesquisa em pt-BR.
# NAO removemos negacoes (nao/sem), numeros, siglas ou termos de assunto.
# O filtro se aplica SOMENTE a tokens da CONSULTA para a pesquisa FTS5:
# nunca remove nem altera as mensagens importadas, o indice ou os embeddings.
PALAVRAS_COMUNS = frozenset({
    "a", "as", "o", "os", "um", "uma", "uns", "umas", "ao", "aos", "aquela", "aquele",
    "com", "como", "de", "da", "das", "do", "dos", "e", "em", "na", "nas", "no", "nos",
    "para", "por", "pela", "pelo", "pelas", "pelos", "que", "qual", "quais", "quem", "se",
    "ser", "sobre", "me", "minha", "meu", "minhas", "meus", "eu", "voce", "voces",
    "quero", "gostaria", "pode", "poderia", "fazer", "onde", "quando", "porque", "porquê",
    "isto", "isso", "esta", "esse", "este", "essa", "esses", "estas", "estes", "tambem",
})


def _sem_acentos(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto.casefold())
                   if unicodedata.category(c) != "Mn")


def extrair_termos_busca(consulta: str, limite: int = 12) -> list[str]:
    """Tokens relevantes, sem palavras de ligacao e sem repeticoes.

    Preserva tokens na grafia original para o FTS5 unicode61 e descarta apenas
    palavras vazias; um identificador isolado de 1 letra fica disponivel.
    """
    vistos: set[str] = set()
    saida: list[str] = []
    for termo in re.findall(r"[^\W_]+", consulta, flags=re.UNICODE):
        chave = _sem_acentos(termo)
        if chave in PALAVRAS_COMUNS or chave in vistos:
            continue
        vistos.add(chave)
        saida.append(termo)
        if len(saida) >= limite:
            break
    return saida


def _sobreposicao_lexical(consulta: str, titulo: str, texto: str) -> int:
    """Contagem de termos expressivos da pergunta presentes no titulo ou texto."""
    alvos = {_sem_acentos(t) for t in extrair_termos_busca(consulta)}
    encontrados = {_sem_acentos(t) for t in re.findall(r"[^\W_]+", titulo + " " + texto)}
    return len(alvos & encontrados)


def _busca_exata(con: sqlite3.Connection, consulta: str, limite: int = 100):
    palavras = extrair_termos_busca(consulta)
    if not palavras:
        return []
    # Compatibilidade entre wifi, wi-fi e wi fi no tokenizer unicode61.
    expressoes = ['"' + palavra + '"' for palavra in palavras]
    normalizada = _sem_acentos(consulta)
    if re.search(r"\bwifi\b", normalizada):
        expressoes.append('"wi fi"')
    elif re.search(r"\bwi[\s-]+fi\b", normalizada):
        expressoes.append('"wifi"')
    fts = " OR ".join(dict.fromkeys(expressoes))
    return con.execute("""SELECT m.chave, m.origem, m.titulo, m.papel, m.data_utc,
                                m.texto, m.conversa_id
            FROM pesquisa p JOIN mensagens m ON m.chave = p.chave
            WHERE pesquisa MATCH ? ORDER BY bm25(pesquisa) LIMIT ?""",
            (fts, limite)).fetchall()


def _titulo_demo(titulo: object) -> bool:
    """Ignora apenas titulos que comecam pelo marcador DEMO."""
    nome = str(titulo or "").strip().casefold()
    return nome == "demo" or nome.startswith(("demo ", "demo:", "demo-"))


def pesquisar_hibrido(banco: Path, indice: Path, consulta: str, *,
                      modo: str = "hibrida", modelo: str = MODELO_SEMANTICO,
                      gerador=None, limite: int = 60, limiar: float = LIMIAR_SEMELHANCA
                      ) -> dict[str, object]:
    """Pesquisa read-only, sem criar bancos ou gerar indices automaticamente."""
    if modo not in ("palavras", "semantica", "hibrida"):
        raise ValueError("Modo de busca desconhecido.")
    if not banco.is_file() or not consulta.strip():
        return {"resultados": [], "aviso": "Nao ha mensagens importadas neste laboratorio."}
    if gerador is None:
        gerador = requisitar_embeddings
    with closing(_abrir_somente_leitura(banco)) as con:
        exatos = _busca_exata(con, consulta) if modo != "semantica" else []
        semanticos: list[tuple[str, float]] = []
        indice_consultado = False
        aviso = ""
        if modo != "palavras":
            if not indice.is_file():
                if modo == "semantica":
                    raise ValueError("Indice nao existe. Clique em 'Criar/atualizar indice semantico'.")
                aviso = "Indice semantico ainda nao criado; somente busca por palavras."
            else:
                with closing(_abrir_somente_leitura(indice)) as db_indice:
                    try:
                        linhas_brutas = db_indice.execute(
                            "SELECT chave, bloco, hash_texto, vetor FROM vetores WHERE modelo = ?",
                            (modelo,)).fetchall()
                        textos_atuais = dict(con.execute("SELECT chave, texto FROM mensagens").fetchall())
                        hash_atual = {}
                        for chave, texto in textos_atuais.items():
                            hash_atual[chave] = {n: sha256(t.encode("utf-8")).hexdigest()
                                for n, t in enumerate(blocos_texto(texto))}
                        linhas = [(chave, blob) for chave, bloco, digest, blob in linhas_brutas
                                  if hash_atual.get(chave, {}).get(bloco) == digest]
                    except sqlite3.OperationalError as erro:
                        raise ValueError("Indice semantico incompatível com a versao atual.") from erro
                if not linhas:
                    if modo == "semantica" and linhas_brutas:
                        return {"resultados": [], "aviso":
                                "Indice desatualizado. Use 'Indexar apenas mudanças' para atualizar."}
                    if modo == "semantica":
                        raise ValueError("Indice vazio para o modelo selecionado. Crie o indice.")
                    aviso = "Indice semantico vazio/desatualizado; somente busca por palavras."
                else:
                    vetor_pergunta = gerador([consulta], modelo)[0]
                    indice_consultado = True
                    melhores: dict[str, float] = {}
                    for chave, dados in linhas:
                        valor = similaridade_cosseno(vetor_pergunta, desserializar_vetor(dados))
                        if valor >= limiar:
                            melhores[chave] = max(valor, melhores.get(chave, -1.0))
                    semanticos = sorted(melhores.items(), key=lambda x: x[1], reverse=True)[:100]
        # No modo hibrido, uma coincidencia lexical isolada em uma pergunta
        # com varios termos pode ser fraca demais para exibir o resultado,
        # SE houver indice semantico confiavel e efetivamente consultado.
        # Por exemplo: "Como evitar carinhas nas respostas?" nao deve trazer
        # "Como praticar Python todos os dias?" apenas por causa de "Como".
        # Com consulta de um unico termo ("Python"), preservamos o exato.
        # Sem indice, preservamos o fallback por palavras, com stopwords filtradas.
        if modo == "hibrida" and indice_consultado:
            palavras_chave = extrair_termos_busca(consulta)
            chaves_semanticas = {chave for chave, _ in semanticos}
            if len(palavras_chave) > 1:
                exatos = [item for item in exatos
                          if item[0] in chaves_semanticas or
                          _sobreposicao_lexical(consulta, item[2], item[5]) >= 2]

        # Ranking Reciprocal Rank Fusion: pesos favorecem a semelhanca sem perder FTS.
        pontos: dict[str, float] = {}
        informacoes: dict[str, tuple] = {}
        exatas_chaves = set()
        for pos, item in enumerate(exatos):
            chave = item[0]
            informacoes[chave] = item
            exatas_chaves.add(chave)
            pontos[chave] = pontos.get(chave, 0.0) + 1.0 / (60 + pos + 1)
        semanticas_chaves = set()
        valores_semanticos: dict[str, float] = {}
        for pos, (chave, valor) in enumerate(semanticos):
            semanticas_chaves.add(chave)
            valores_semanticos[chave] = valor
            pontos[chave] = pontos.get(chave, 0.0) + 1.2 / (60 + pos + 1)
        for chave in semanticas_chaves - exatas_chaves:
            item = con.execute("""SELECT chave, origem, titulo, papel, data_utc, texto,
                                 conversa_id FROM mensagens WHERE chave = ?""", (chave,)).fetchone()
            if item:
                informacoes[chave] = item
            else:
                pontos.pop(chave, None)  # dados antigos removidos do banco, nao exibir
        saida = []
        chaves_permitidas = [
            chave for chave in sorted(pontos, key=lambda c: pontos[c], reverse=True)
            if chave in informacoes and not _titulo_demo(informacoes[chave][2])
        ]
        for chave in chaves_permitidas[:max(1, min(limite, 100))]:
            if chave not in informacoes:
                continue
            _, origem, titulo, papel, data, texto, conversa_id = informacoes[chave]
            origens = ("Palavras + significado" if chave in exatas_chaves and chave in semanticas_chaves
                       else "Significado" if chave in semanticas_chaves else "Palavras")
            saida.append({"chave": chave, "origem": origem, "titulo": titulo,
                          "papel": papel, "data": data, "texto": texto,
                          "conversa_id": conversa_id, "tipo_busca": origens,
                          "semelhanca": valores_semanticos.get(chave)})
    return {"resultados": saida, "aviso": aviso}


class JanelaMaestroMemory:
    """Tres paginas independentes; a area de pesquisa nao compete com importacao."""
    PAGINA = 100

    def __init__(self, raiz: tk.Tk):
        self.raiz = raiz
        raiz.title("Maestro Memory 0.5.1 — Pesquisa inteligente")
        raiz.geometry("1060x670")
        raiz.minsize(820, 540)
        self.conversas: list[ConversaPrevia] = []
        self.marcadas: set[str] = set()
        self.visiveis: list[ConversaPrevia] = []
        self.ids_pagina: dict[str, ConversaPrevia] = {}
        self.resultados: dict[str, dict[str, str]] = {}
        self.itens_biblioteca: dict[str, dict[str, object]] = {}
        self.pagina = 0
        self.ocupado = False
        self._indexacao_ativa = False
        self.parar_indexacao = threading.Event()
        self.fila: queue.Queue = queue.Queue()
        self.arquivo_var = tk.StringVar(value="Nenhum arquivo aberto")
        self.filtro_var = tk.StringVar()
        self.busca_var = tk.StringVar()
        self.contagem_var = tk.StringVar(value="Abra um ZIP ou JSON para visualizar suas conversas")
        self.pagina_var = tk.StringVar(value="Página 0/0")
        self.estado_var = tk.StringVar(value="Laboratório local • nenhum dado enviado pela internet")
        self.achados_var = tk.StringVar(value="Digite uma palavra e clique em Pesquisar.")
        self.biblioteca_var = tk.StringVar(value="Biblioteca experimental; somente leitura nesta aba")
        self._after_id = None
        self._montar()
        self._after_id = raiz.after(120, self._consultar_fila)
        raiz.protocol("WM_DELETE_WINDOW", self._fechar)

    @staticmethod
    def _campo_texto(pai: tk.Widget, altura: int = 8) -> tuple[ttk.Frame, tk.Text]:
        area = ttk.Frame(pai)
        txt = tk.Text(area, wrap="word", font=("Consolas", 10), height=altura,
                      state="disabled", padx=9, pady=8)
        rolagem = ttk.Scrollbar(area, command=txt.yview)
        txt.configure(yscrollcommand=rolagem.set)
        txt.pack(side="left", fill="both", expand=True)
        rolagem.pack(side="right", fill="y")
        return area, txt

    @staticmethod
    def _escrever(texto_widget: tk.Text, conteudo: str):
        texto_widget.configure(state="normal")
        texto_widget.delete("1.0", "end")
        texto_widget.insert("1.0", conteudo)
        texto_widget.configure(state="disabled")

    @staticmethod
    def _criar_tabela(pai: tk.Widget, campos: tuple[tuple[str, str, int], ...],
                      *, altura: int = 8) -> tuple[ttk.Frame, ttk.Treeview]:
        area = ttk.Frame(pai)
        arvore = ttk.Treeview(area, columns=[x[0] for x in campos],
                              show="headings", selectmode="browse", height=altura)
        for nome, rotulo, largura in campos:
            arvore.heading(nome, text=rotulo)
            arvore.column(nome, width=largura, minwidth=45,
                          stretch=(nome == campos[-1][0]),
                          anchor="center" if nome in ("marcada", "mensagens") else "w")
        barra = ttk.Scrollbar(area, orient="vertical", command=arvore.yview)
        arvore.configure(yscrollcommand=barra.set)
        arvore.pack(side="left", fill="both", expand=True)
        barra.pack(side="right", fill="y")
        return area, arvore

    def _montar(self):
        estilo = ttk.Style(self.raiz)
        estilo.configure("TituloMaestro.TLabel", font=("Segoe UI", 16, "bold"))
        estilo.configure("SubtituloMaestro.TLabel", font=("Segoe UI", 9))
        estilo.configure("GuiMaestro.TNotebook.Tab", padding=(20, 9), font=("Segoe UI", 10, "bold"))
        corpo = ttk.Frame(self.raiz, padding=(14, 10))
        corpo.pack(fill="both", expand=True)
        ttk.Label(corpo, text="MAESTRO MEMORY 0.5.1", style="TituloMaestro.TLabel").pack(anchor="w")
        ttk.Label(corpo, text="ChatGPT + Claude  •  Busca por palavras e significado  •  Offline",
                  style="SubtituloMaestro.TLabel").pack(anchor="w", pady=(0, 8))

        self.abas = ttk.Notebook(corpo, style="GuiMaestro.TNotebook")
        self.abas.pack(fill="both", expand=True)
        self.aba_importar = ttk.Frame(self.abas, padding=10)
        self.aba_biblioteca = ttk.Frame(self.abas, padding=10)
        self.aba_pesquisar = ttk.Frame(self.abas, padding=10)
        self.abas.add(self.aba_importar, text="  Importar  ")
        self.abas.add(self.aba_biblioteca, text="  Biblioteca  ")
        self.abas.add(self.aba_pesquisar, text="  Pesquisar  ")
        self.abas.bind("<<NotebookTabChanged>>", self._mudou_aba)
        self._montar_importar()
        self._montar_biblioteca()
        self._montar_pesquisar()
        ttk.Label(corpo, textvariable=self.estado_var, anchor="w").pack(fill="x", pady=(7, 0))
        self._atualizar_botoes()
        # Se houver banco deste laboratorio 0.5.1, abrir diretamente na busca.
        if CAMINHO_BANCO.is_file():
            self.abas.select(self.aba_pesquisar)

    def _montar_importar(self):
        aba = self.aba_importar
        barra = ttk.LabelFrame(aba, text="1. Escolher arquivo ZIP / JSON", padding=8)
        barra.pack(fill="x", pady=(0, 8))
        self.botao_abrir = ttk.Button(barra, text="Abrir arquivo", command=self._abrir_arquivo)
        self.botao_abrir.pack(side="left")
        ttk.Label(barra, textvariable=self.arquivo_var).pack(side="left", fill="x", expand=True, padx=12)

        filtro = ttk.Frame(aba)
        filtro.pack(fill="x", pady=(0, 7))
        ttk.Label(filtro, text="Filtrar título ou origem:").pack(side="left")
        campo = ttk.Entry(filtro, textvariable=self.filtro_var, width=30)
        campo.pack(side="left", padx=8)
        campo.bind("<KeyRelease>", self._alterou_filtro)
        ttk.Label(filtro, textvariable=self.contagem_var).pack(side="left", padx=4)

        divisor = ttk.Panedwindow(aba, orient="vertical")
        divisor.pack(fill="both", expand=True)
        superior = ttk.Frame(divisor)
        inferior = ttk.LabelFrame(divisor, text="Pré-visualização: até 12 mensagens da conversa", padding=5)
        divisor.add(superior, weight=3)
        divisor.add(inferior, weight=2)
        area, self.arvore = self._criar_tabela(superior, (
            ("marcada", "Sel.", 48), ("origem", "Origem", 90), ("data", "Data", 110),
            ("mensagens", "Msgs.", 62), ("titulo", "Título", 550)), altura=8)
        area.pack(fill="both", expand=True)
        self.arvore.bind("<<TreeviewSelect>>", self._mostrar_conversa)
        self.arvore.bind("<Double-1>", self._alternar_conversa)
        controles = ttk.Frame(superior)
        controles.pack(fill="x", pady=(5, 7))
        self.botao_marcar = ttk.Button(controles, text="Marcar página", command=self._marcar_pagina)
        self.botao_marcar.pack(side="left")
        self.botao_limpar = ttk.Button(controles, text="Desmarcar todas", command=self._desmarcar)
        self.botao_limpar.pack(side="left", padx=5)
        self.botao_proxima = ttk.Button(controles, text="Próxima ›", command=lambda: self._mudar_pagina(1))
        self.botao_proxima.pack(side="right", padx=4)
        self.botao_anterior = ttk.Button(controles, text="‹ Anterior", command=lambda: self._mudar_pagina(-1))
        self.botao_anterior.pack(side="right")
        ttk.Label(controles, textvariable=self.pagina_var).pack(side="right", padx=10)
        quadro, self.previa = self._campo_texto(inferior, altura=6)
        quadro.pack(fill="both", expand=True)
        self._texto_previa("Abra uma exportação para visualizar. Nenhum dado é salvo nesta etapa.")
        rodape = ttk.Frame(aba)
        rodape.pack(fill="x", pady=(7, 0))
        self.botao_importar = ttk.Button(rodape, text="IMPORTAR CONVERSAS MARCADAS",
                                         command=self._confirmar_importacao)
        self.botao_importar.pack(side="left")
        ttk.Label(rodape, text="Gravação exige confirmação • sem criptografia • anexos ignorados").pack(side="left", padx=10)

    def _montar_biblioteca(self):
        aba = self.aba_biblioteca
        topo = ttk.Frame(aba)
        topo.pack(fill="x", pady=(0, 8))
        ttk.Label(topo, text="Conversas já importadas no banco experimental").pack(side="left")
        self.botao_atualizar = ttk.Button(topo, text="Atualizar biblioteca", command=self._atualizar_biblioteca)
        self.botao_atualizar.pack(side="right")
        ttk.Label(aba, textvariable=self.biblioteca_var).pack(anchor="w", pady=(0, 6))
        divisor = ttk.Panedwindow(aba, orient="vertical")
        divisor.pack(fill="both", expand=True)
        superior = ttk.LabelFrame(divisor, text="Conversas armazenadas (clique para ler)", padding=5)
        inferior = ttk.LabelFrame(divisor, text="Mensagens da conversa escolhida", padding=5)
        divisor.add(superior, weight=2)
        divisor.add(inferior, weight=3)
        area, self.tabela_biblioteca = self._criar_tabela(superior, (
            ("origem", "Origem", 90), ("data", "Data", 120),
            ("mensagens", "Msgs.", 70), ("titulo", "Título", 620)), altura=8)
        area.pack(fill="both", expand=True)
        self.tabela_biblioteca.bind("<<TreeviewSelect>>", self._abrir_conversa_biblioteca)
        quadro, self.texto_biblioteca = self._campo_texto(inferior, altura=9)
        quadro.pack(fill="both", expand=True)
        self._escrever(self.texto_biblioteca, "Selecione uma conversa para ler as mensagens armazenadas.")

    def _montar_pesquisar(self):
        aba = self.aba_pesquisar
        topo = ttk.LabelFrame(aba, text="Pesquisar em ChatGPT + Claude", padding=9)
        topo.pack(fill="x", pady=(0, 7))
        busca_linha = ttk.Frame(topo)
        busca_linha.pack(fill="x")
        self.busca_entry = ttk.Entry(busca_linha, textvariable=self.busca_var, font=("Segoe UI", 11))
        self.busca_entry.pack(side="left", fill="x", expand=True)
        self.busca_entry.bind("<Return>", lambda _: self._pesquisar())
        self.botao_buscar = ttk.Button(busca_linha, text="Pesquisar", command=self._pesquisar)
        self.botao_buscar.pack(side="left", padx=(8, 0))
        modos = ttk.Frame(aba)
        modos.pack(fill="x", pady=(0, 7))
        ttk.Label(modos, text="Tipo de busca:").pack(side="left")
        self.modo_busca_var = tk.StringVar(value="Híbrida (recomendada)")
        self.modo_busca_combo = ttk.Combobox(modos, textvariable=self.modo_busca_var,
            values=("Por palavras", "Por significado", "Híbrida (recomendada)"),
            width=25, state="readonly")
        self.modo_busca_combo.pack(side="left", padx=7)
        self.botao_indexar = ttk.Button(modos, text="Indexar apenas mudanças",
                                        command=self._confirmar_indexacao)
        self.botao_indexar.pack(side="right")
        self.botao_parar = ttk.Button(modos, text="Parar após o lote", command=self._solicitar_parada)
        self.botao_parar.pack(side="right", padx=7)
        ttk.Label(aba, text="Índice experimental v0.5.1 separado. Pesquisa híbrida ignora conectivos comuns.",
                  foreground="#555555").pack(anchor="w", pady=(0, 4))
        ttk.Label(aba, textvariable=self.achados_var).pack(anchor="w", pady=(0, 7))
        divisor = ttk.Panedwindow(aba, orient="vertical")
        divisor.pack(fill="both", expand=True)
        superior = ttk.LabelFrame(divisor, text="Resultados — clique para ler a mensagem", padding=5)
        inferior = ttk.LabelFrame(divisor, text="Conteúdo da mensagem selecionada", padding=5)
        divisor.add(superior, weight=3)
        divisor.add(inferior, weight=2)
        area, self.tabela_resultados = self._criar_tabela(superior, (
            ("origem", "Origem", 90), ("titulo", "Conversa", 240),
            ("metodo", "Encontrado por", 160), ("trecho", "Trecho encontrado", 410)), altura=11)
        area.pack(fill="both", expand=True)
        self.tabela_resultados.bind("<<TreeviewSelect>>", self._detalhar_resultado)
        quadro, self.detalhe_busca = self._campo_texto(inferior, altura=8)
        quadro.pack(fill="both", expand=True)
        self._escrever(self.detalhe_busca, "Pesquise uma palavra. Clique em um resultado para ler a mensagem completa.")

    def _mudou_aba(self, _evento=None):
        if self.abas.select() == str(self.aba_biblioteca) and not self.ocupado:
            self._atualizar_biblioteca()

    def _texto_previa(self, conteudo: str):
        self._escrever(self.previa, conteudo)

    def _atualizar_botoes(self):
        estado = "disabled" if self.ocupado else "normal"
        self.botao_abrir.configure(state=estado)
        self.botao_importar.configure(state="normal" if self.marcadas and not self.ocupado else "disabled")
        self.botao_marcar.configure(state="normal" if self.ids_pagina and not self.ocupado else "disabled")
        self.botao_limpar.configure(state="normal" if self.marcadas and not self.ocupado else "disabled")
        self.botao_buscar.configure(state=estado)
        self.botao_indexar.configure(state=estado)
        self.botao_parar.configure(state="normal" if self._indexacao_ativa else "disabled")
        self.botao_atualizar.configure(state=estado)
        self.botao_anterior.configure(state="normal" if self.pagina > 0 and not self.ocupado else "disabled")
        paginas = (len(self.visiveis) + self.PAGINA - 1) // self.PAGINA
        self.botao_proxima.configure(state="normal" if self.pagina + 1 < paginas and not self.ocupado else "disabled")

    def _trabalho(self, nome: str, func):
        if self.ocupado:
            return
        self.ocupado = True
        self._indexacao_ativa = nome == "indexação"
        self.estado_var.set(f"Processando {nome}...")
        self._atualizar_botoes()
        def executar():
            try:
                resultado = func()
                self.fila.put((nome, True, resultado))
            except Exception as erro:
                self.fila.put((nome, False, str(erro)))
        threading.Thread(target=executar, name=f"maestro-memory-{nome}", daemon=True).start()

    def _consultar_fila(self):
        try:
            while True:
                nome, ok, valor = self.fila.get_nowait()
                if nome == "progresso":
                    self.estado_var.set(f"Indexação: lote {valor[0]}/{valor[1]}; {valor[2]} vetores novos.")
                    continue
                self.ocupado = False
                self._indexacao_ativa = False
                if not ok:
                    self.estado_var.set(f"Falha em {nome}. Se houve indexação, os lotes concluídos foram mantidos.")
                    messagebox.showerror("Maestro Memory", f"Não foi possível concluir {nome}:\n\n{valor}")
                elif nome == "leitura":
                    self.conversas = valor
                    self.marcadas.clear()
                    self.filtro_var.set("")
                    self.pagina = 0
                    self._atualizar_lista()
                    self.estado_var.set(f"{len(valor)} conversas identificadas. Nenhuma mensagem gravada.")
                elif nome == "importação":
                    inseridas, total = valor
                    alteradas = getattr(valor, "atualizadas", 0)
                    self.estado_var.set(f"Importação: {inseridas} novas, {alteradas} atualizadas; {total} no laboratório.")
                    messagebox.showinfo("Importação concluída",
                                        f"{inseridas} mensagens novas; {alteradas} atualizadas.\n{total} mensagens no banco experimental.\n\n"
                                        f"Local: {CAMINHO_BANCO}\n\nAbra a aba Pesquisar para encontrá-las.")
                    self.abas.select(self.aba_pesquisar)
                    self.busca_entry.focus_set()
                elif nome == "pesquisa":
                    self._mostrar_resultados(valor["resultados"])
                    aviso = valor.get("aviso", "")
                    if aviso:
                        self.achados_var.set(self.achados_var.get() + "  " + aviso)
                    self.estado_var.set(f"Pesquisa concluída: {len(valor['resultados'])} mensagem(ns). " + aviso)
                elif nome == "indexação":
                    situacao = "interrompida, retome quando desejar" if valor['interrompido'] else "concluída"
                    self.estado_var.set(f"Indexação {situacao}: {valor['novos']} blocos gravados; "
                                        f"{valor['pendentes']} pendentes.")
                    messagebox.showinfo("Indexação incremental",
                                        f"{valor['mensagens']} mensagens analisadas.\n"
                                        f"{valor['novos']} vetores gravados em {valor['lotes']} lotes.\n"
                                        f"Pendentes: {valor['pendentes']}.\n\n"
                                        f"Índice: {CAMINHO_INDICE}\n"
                                        "Não alteramos a memória original do Maestro.")
                elif nome == "biblioteca":
                    self._mostrar_biblioteca(valor)
                    self.estado_var.set(f"Biblioteca: {len(valor)} conversas exibidas em modo somente leitura.")
                elif nome == "mensagens_biblioteca":
                    self._mostrar_mensagens_biblioteca(valor)
                self._atualizar_botoes()
        except queue.Empty:
            pass
        self._after_id = self.raiz.after(120, self._consultar_fila)

    def _abrir_arquivo(self):
        if self.ocupado:
            return
        escolhido = filedialog.askopenfilename(title="Escolher exportação de conversas",
                       filetypes=[("Conversas JSON / ZIP", "*.zip *.json"), ("ZIP", "*.zip"), ("JSON", "*.json")])
        if not escolhido:
            return
        caminho = Path(escolhido)
        self.arquivo_var.set(str(caminho))
        self.conversas = []
        self.marcadas.clear()
        self._atualizar_lista()
        self._texto_previa("Lendo arquivo. Nenhuma informação será gravada na pré-visualização.")
        self._trabalho("leitura", lambda: preparar_conversas(carregar_documentos(caminho)))

    def _alterou_filtro(self, _evento=None):
        self.pagina = 0
        self._atualizar_lista()

    def _atualizar_lista(self):
        filtro = self.filtro_var.get().strip().casefold()
        self.visiveis = [c for c in self.conversas if filtro in c.titulo.casefold()
                         or filtro in c.origem.casefold()]
        paginas = (len(self.visiveis) + self.PAGINA - 1) // self.PAGINA
        self.pagina = min(self.pagina, max(0, paginas - 1))
        inicio = self.pagina * self.PAGINA
        self.ids_pagina = {}
        self.arvore.delete(*self.arvore.get_children())
        for i, conversa in enumerate(self.visiveis[inicio:inicio + self.PAGINA]):
            iid = f"linha{i}"
            self.ids_pagina[iid] = conversa
            self.arvore.insert("", "end", iid=iid, values=(
                "✓" if conversa.chave in self.marcadas else "",
                conversa.origem, conversa.data_utc[:10] or "sem data",
                len(conversa.mensagens), conversa.titulo.replace("\n", " ")[:220]))
        self.pagina_var.set(f"Página {self.pagina + 1}/{paginas}" if paginas else "Página 0/0")
        self.contagem_var.set(f"{len(self.visiveis)} visíveis | {len(self.marcadas)} marcadas")
        self._atualizar_botoes()

    def _mudar_pagina(self, delta: int):
        paginas = (len(self.visiveis) + self.PAGINA - 1) // self.PAGINA
        self.pagina = max(0, min(max(0, paginas - 1), self.pagina + delta))
        self._atualizar_lista()

    def _mostrar_conversa(self, _evento=None):
        selecionados = self.arvore.selection()
        if not selecionados or selecionados[0] not in self.ids_pagina:
            return
        conv = self.ids_pagina[selecionados[0]]
        linhas = [f"{conv.origem} | {conv.titulo}",
                  f"Data: {conv.data_utc or 'não disponível'} | Mensagens: {len(conv.mensagens)}", ""]
        for m in conv.mensagens[:12]:
            linhas.append(f"[{m.papel}] {m.texto[:1500]}")
            linhas.append("─" * 45)
        if len(conv.mensagens) > 12:
            linhas.append("Prévia limitada às primeiras 12 mensagens.")
        self._texto_previa("\n".join(linhas))

    def _alternar_conversa(self, _evento=None):
        if self.ocupado:
            return
        selecionados = self.arvore.selection()
        if not selecionados or selecionados[0] not in self.ids_pagina:
            return
        chave = self.ids_pagina[selecionados[0]].chave
        if chave in self.marcadas:
            self.marcadas.remove(chave)
        else:
            self.marcadas.add(chave)
        self._atualizar_lista()

    def _marcar_pagina(self):
        self.marcadas.update(c.chave for c in self.ids_pagina.values())
        self._atualizar_lista()

    def _desmarcar(self):
        self.marcadas.clear()
        self._atualizar_lista()

    def _solicitar_parada(self):
        if self._indexacao_ativa:
            self.parar_indexacao.set()
            self.estado_var.set("Interrupção solicitada; concluindo o lote atual...")

    def _confirmar_importacao(self):
        if self.ocupado:
            return
        escolhidas = [c for c in self.conversas if c.chave in self.marcadas]
        if not escolhidas:
            messagebox.showwarning("Maestro Memory", "Marque uma ou mais conversas primeiro.")
            return
        total = sum(len(c.mensagens) for c in escolhidas)
        aviso = (f"Você selecionou {len(escolhidas)} conversas e até {total} mensagens.\n\n"
                 f"Destino: {CAMINHO_BANCO}\n\n"
                 "Mensagens existentes com o mesmo ID serão atualizadas apenas se o conteúdo mudou.\n"
                 "Será guardado backup do banco experimental antes da alteração.\n"
                 "O banco e seus backups não são criptografados. "
                 "O Maestro atual NÃO será modificado.\n\nDeseja continuar?")
        if not messagebox.askyesno("Confirmar destino e privacidade", aviso):
            return
        resposta = simpledialog.askstring("Confirmar gravação", "Para importar, digite exatamente IMPORTAR:",
                                          parent=self.raiz)
        if resposta != "IMPORTAR":
            self.estado_var.set("Importação cancelada. Nenhum dado gravado por esta operação.")
            return
        def gravar():
            backup_laboratorio(CAMINHO_BANCO)
            con = abrir_banco_laboratorio(CAMINHO_BANCO)
            try:
                return importar_selecionadas(con, escolhidas)
            finally:
                con.close()
        self._trabalho("importação", gravar)

    def _confirmar_indexacao(self):
        if self.ocupado:
            return
        if not CAMINHO_BANCO.is_file():
            messagebox.showwarning("Índice semântico", "Importe primeiro conversas fictícias na versão 0.5.1.")
            return
        aviso = ("Isso usará o EmbeddingGemma no Ollama local e poderá consumir RAM/CPU.\n\n"
                 f"Origem (somente leitura): {CAMINHO_BANCO}\n"
                 f"Destino (criado/atualizado): {CAMINHO_INDICE}\n\n"
                 "No máximo 20.000 mensagens por operação, em lotes retomáveis.\n"
                 "Um backup do índice existente será criado antes da alteração.\n"
                 "É possível parar após o lote atual e retomar depois.\n"
                 "Nenhum dado será enviado à internet.\n"
                 "A memória do Maestro e a versão 0.3.1 não serão alteradas.\n\n"
                 "Deseja continuar?")
        if not messagebox.askyesno("Confirmar índice experimental", aviso):
            return
        resposta = simpledialog.askstring("Confirmar gravação do índice",
                    "Digite exatamente INDEXAR para criar/atualizar o índice:", parent=self.raiz)
        if resposta != "INDEXAR":
            self.estado_var.set("Indexação cancelada. Nenhum vetor gravado.")
            return
        self.parar_indexacao.clear()
        def indexar():
            backup_laboratorio(CAMINHO_INDICE)
            return indexar_semantica(
                CAMINHO_BANCO, CAMINHO_INDICE, cancelar=self.parar_indexacao,
                progresso=lambda n, t, v: self.fila.put(("progresso", True, (n, t, v))))
        self._trabalho("indexação", indexar)

    def _pesquisar(self):
        if self.ocupado:
            return
        termo = self.busca_var.get().strip()
        if not termo:
            messagebox.showinfo("Pesquisa", "Digite uma palavra ou assunto para pesquisar.")
            return
        if not CAMINHO_BANCO.is_file():
            messagebox.showinfo("Pesquisa", "Ainda não existe banco 0.5.1. Importe as conversas fictícias primeiro.")
            return
        tipos = {"Por palavras": "palavras", "Por significado": "semantica",
                 "Híbrida (recomendada)": "hibrida"}
        modo = tipos.get(self.modo_busca_var.get(), "hibrida")
        self._trabalho("pesquisa", lambda: pesquisar_hibrido(CAMINHO_BANCO, CAMINHO_INDICE,
                                                                termo, modo=modo))

    def _mostrar_resultados(self, linhas: list[dict[str, str]]):
        self.tabela_resultados.delete(*self.tabela_resultados.get_children())
        self.resultados = {}
        for i, item in enumerate(linhas):
            iid = f"r{i}"
            self.resultados[iid] = item
            trecho = item["texto"].replace("\n", " ").replace("\r", " ")[:240]
            self.tabela_resultados.insert("", "end", iid=iid,
                                          values=(item["origem"], item["titulo"][:130],
                                                  item.get("tipo_busca", "Palavras"), trecho))
        if linhas:
            self.achados_var.set(f"{len(linhas)} mensagem(ns) encontrada(s). Selecione um resultado para ler.")
            primeiro = self.tabela_resultados.get_children()[0]
            self.tabela_resultados.selection_set(primeiro)
            self._detalhar_resultado()
        else:
            self.achados_var.set("Nenhum resultado. Tente mudar o modo de busca ou criar o índice.")
            self._escrever(self.detalhe_busca, "Não encontramos essa palavra nas mensagens armazenadas.")

    def _detalhar_resultado(self, _evento=None):
        selecionados = self.tabela_resultados.selection()
        if not selecionados or selecionados[0] not in self.resultados:
            return
        item = self.resultados[selecionados[0]]
        valor = item.get("semelhanca")
        nota = f" | Semelhança: {valor:.3f} (não é probabilidade)" if valor is not None else ""
        self._escrever(self.detalhe_busca,
                       f"Origem: {item['origem']} | Título: {item['titulo']}\n"
                       f"Autor: {item['papel']} | Data: {item['data'] or 'não disponível'}\n"
                       f"Encontrado por: {item.get('tipo_busca', 'Palavras')}{nota}\n\n"
                       f"{item['texto'][:30000]}")

    def _atualizar_biblioteca(self):
        if self.ocupado:
            return
        self._trabalho("biblioteca", lambda: listar_conversas_importadas(CAMINHO_BANCO))

    def _mostrar_biblioteca(self, linhas: list[dict[str, object]]):
        self.tabela_biblioteca.delete(*self.tabela_biblioteca.get_children())
        self.itens_biblioteca = {}
        for i, item in enumerate(linhas):
            iid = f"b{i}"
            self.itens_biblioteca[iid] = item
            self.tabela_biblioteca.insert("", "end", iid=iid,
                values=(item["origem"], str(item["data"])[:10] or "sem data",
                        item["mensagens"], str(item["titulo"])[:150]))
        self.biblioteca_var.set(f"{len(linhas)} conversas no banco experimental (máximo 2.000 na lista)")
        if not linhas:
            self._escrever(self.texto_biblioteca, "Ainda não há conversas importadas.")

    def _abrir_conversa_biblioteca(self, _evento=None):
        selecionados = self.tabela_biblioteca.selection()
        if self.ocupado or not selecionados or selecionados[0] not in self.itens_biblioteca:
            return
        item = self.itens_biblioteca[selecionados[0]]
        self._trabalho("mensagens_biblioteca",
                      lambda: (item, obter_mensagens_importadas(CAMINHO_BANCO,
                                  str(item["origem"]), str(item["conversa_id"]))))

    def _mostrar_mensagens_biblioteca(self, resultado):
        item, linhas = resultado
        conteudo = [f"{item['origem']} | {item['titulo']} | {item['mensagens']} mensagens", ""]
        for msg in linhas:
            conteudo.extend([f"[{msg['papel']}]  {msg['data']}", msg['texto'], "─" * 52, ""])
        if int(item["mensagens"]) > len(linhas):
            conteudo.append("Exibição limitada às primeiras 500 mensagens.")
        self._escrever(self.texto_biblioteca, "\n".join(conteudo))

    def _fechar(self):
        if self.ocupado:
            messagebox.showwarning("Maestro Memory", "Há uma operação em andamento. "
                                   "Conclua a operação antes de fechar esta janela.")
            return
        if self._after_id is not None:
            self.raiz.after_cancel(self._after_id)
            self._after_id = None
        self.raiz.destroy()


def iniciar_gui():
    janela = tk.Tk()
    JanelaMaestroMemory(janela)
    janela.mainloop()


if __name__ == "__main__":
    iniciar_gui()
