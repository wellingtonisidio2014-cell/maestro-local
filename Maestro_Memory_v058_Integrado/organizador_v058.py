"""Motor local 0.5.8: SUGESTOES de projetos, nunca classificacao automatica.

Consulta somente dados existentes. A funcao de aplicacao e separada e so
pode ser chamada depois de confirmacoes explicitas da interface.
"""

from __future__ import annotations

from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from math import log, sqrt
from pathlib import Path
import re
import sqlite3
import unicodedata

from maestro_memory_v051 import CAMINHO_BANCO
from maestro_memory_v054 import (
    CAMINHO_PROJETOS, _editar, _ler_dados, conversa_existe,
)


MAX_CONVERSAS_ANALISAR = 500
MAX_SUGESTOES = 100
MAX_AMOSTRA_MENSAGENS = 8
MAX_TEXTO_AMOSTRA = 3500

# Palavras comuns nao indicam um assunto para classificacao.
PALAVRAS_IGNORADAS = {
    "a", "as", "o", "os", "de", "do", "da", "dos", "das", "e", "em", "um", "uma",
    "uns", "umas", "por", "para", "com", "sem", "na", "no", "nas", "nos", "que",
    "qual", "quais", "como", "quando", "onde", "se", "eu", "voce", "voces", "me",
    "minha", "meu", "meus", "minhas", "sua", "seu", "suas", "seus", "ao", "aos",
    "tem", "tenho", "ter", "ser", "sao", "esta", "estao", "foi", "mais", "menos",
    "tambem", "isso", "isto", "este", "essa", "esse", "sobre", "quero", "preciso",
    "pode", "fazer", "feito", "saber", "tudo", "aqui", "agora", "hoje", "amanha",
    "obrigado", "sim", "nao", "exemplo", "teste", "demo", "conversa", "conversas",
    "mensagem", "mensagens", "resposta", "responder", "pergunta", "perguntas",
    "the", "and", "for", "with", "from", "this", "that", "you", "your", "are",
    "was", "were", "have", "has", "can", "should", "will", "into", "about",
}

# Categorias opcionais quando nao existe projeto parecido. SAO APENAS
# SUGESTOES de nomes: nenhuma delas e criada automaticamente.
TEMAS_NOVOS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("TDAH e hábitos", ("tdah", "procrastinacao", "habito", "habitos", "ansiedade",
                       "concentracao", "atencao", "rotina", "foco")),
    ("Direito", ("advogado", "advogados", "juridico", "juridica", "tribunal",
                 "peticao", "processo", "recurso", "recursos")),
    ("Energia e motores", ("turbina", "eolica", "eolico", "rotor", "torque",
                          "gerador", "motor", "pa", "pas")),
    ("Finanças", ("financas", "investimento", "investimentos", "carteira",
                  "acoes", "dividendos", "rendimento", "economia")),
    ("Música", ("musica", "suno", "canto", "cantor", "melodia", "instrumento",
               "remix", "harmonia")),
    ("Estudos bíblicos", ("biblia", "biblico", "biblica", "jesus", "romanos",
                         "genesis", "teologia", "adao", "evangelho")),
    ("Preferências", ("preferencias", "preferencia", "estilo", "configuracoes")),
)


@dataclass(frozen=True)
class ConversaAmostra:
    origem: str
    conversa_id: str
    titulo: str
    mensagens: int
    texto: str


@dataclass(frozen=True)
class SugestaoProjeto:
    origem: str
    conversa_id: str
    titulo: str
    mensagens: int
    projeto_nome: str
    projeto_id: int | None
    tipo: str  # 'existente' ou 'novo'
    forca: str  # 'Forte' ou 'Revisar'; nao e probabilidade
    motivo: str
    trecho: str


@dataclass(frozen=True)
class RelatorioSugestoes:
    analisadas: int
    sem_projeto: int
    sugestoes: tuple[SugestaoProjeto, ...]
    sem_sugestao: int
    aviso: str


def _normalizar(texto: str) -> str:
    sem_acentos = "".join(
        c for c in unicodedata.normalize("NFD", texto.casefold())
        if unicodedata.category(c) != "Mn"
    )
    return sem_acentos


def _termos(texto: str) -> list[str]:
    return [x for x in re.findall(r"[a-z0-9]{2,}", _normalizar(texto))
            if x not in PALAVRAS_IGNORADAS]


def _pesos(titulo: str, corpo: str) -> Counter[str]:
    pesos = Counter(_termos(corpo[:MAX_TEXTO_AMOSTRA]))
    for termo in _termos(titulo):
        pesos[termo] += 4
    return pesos


def _ler_conversas(banco: Path, limite: int) -> tuple[list[ConversaAmostra], bool]:
    """Uma unica conexao SQLite em modo ro. Nao cria schemas nem indices."""
    if not banco.is_file():
        return [], False
    uri = banco.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as con:
        registros = con.execute("""
            SELECT origem, conversa_id, MAX(titulo), COUNT(*), MAX(data_utc)
            FROM mensagens
            GROUP BY origem, conversa_id
            ORDER BY MAX(data_utc) DESC, MAX(titulo) COLLATE NOCASE
            LIMIT ?
        """, (limite + 1,)).fetchall()
        excedeu = len(registros) > limite
        saida = []
        for origem, conversa_id, titulo, quantidade, _data in registros[:limite]:
            amostras = con.execute("""
                SELECT substr(texto, 1, 550) FROM mensagens
                WHERE origem=? AND conversa_id=?
                ORDER BY data_utc, rowid LIMIT ?
            """, (origem, conversa_id, MAX_AMOSTRA_MENSAGENS)).fetchall()
            texto = " ".join(str(item[0] or "") for item in amostras)
            saida.append(ConversaAmostra(
                str(origem), str(conversa_id), str(titulo), int(quantidade),
                texto[:MAX_TEXTO_AMOSTRA],
            ))
    return saida, excedeu


def _similaridade(a: Counter[str], b: Counter[str], idf: dict[str, float]) -> float:
    comuns = a.keys() & b.keys()
    if not comuns:
        return 0.0
    produto = sum(a[t] * b[t] * idf.get(t, 1.0) ** 2 for t in comuns)
    norma_a = sqrt(sum((v * idf.get(t, 1.0)) ** 2 for t, v in a.items()))
    norma_b = sqrt(sum((v * idf.get(t, 1.0)) ** 2 for t, v in b.items()))
    return produto / (norma_a * norma_b) if norma_a and norma_b else 0.0


def _perfis_projetos(
    projetos: list[dict],
    conversas: list[ConversaAmostra],
    classificacoes: dict[tuple[str, str], int],
) -> dict[int, Counter[str]]:
    exemplos: dict[int, list[ConversaAmostra]] = {}
    for conversa in conversas:
        projeto_id = classificacoes.get((conversa.origem, conversa.conversa_id))
        if projeto_id is not None:
            grupo = exemplos.setdefault(projeto_id, [])
            if len(grupo) < 12:
                grupo.append(conversa)

    perfis = {}
    for projeto in projetos:
        ident = int(projeto["id"])
        perfil: Counter[str] = Counter()
        for termo in _termos(str(projeto["nome"])):
            perfil[termo] += 7
        grupo = exemplos.get(ident, [])
        for exemplo in grupo:
            for termo, quantidade in _pesos(exemplo.titulo, exemplo.texto).items():
                perfil[termo] += min(quantidade, 8) / max(1, len(grupo))
        perfis[ident] = perfil
    return perfis


def _nome_novo(titulo: str, texto: str) -> tuple[str, str] | None:
    tokens_titulo = set(_termos(titulo))
    tokens_corpo = set(_termos(texto))
    resultados = []
    for nome, chaves in TEMAS_NOVOS:
        encontradas_titulo = tokens_titulo.intersection(chaves)
        encontradas_corpo = tokens_corpo.intersection(chaves)
        pontuacao = 2 * len(encontradas_titulo) + len(encontradas_corpo)
        if pontuacao >= 2:
            termos = ", ".join(sorted(encontradas_titulo | encontradas_corpo)[:4])
            resultados.append((pontuacao, nome, termos))
    if not resultados:
        return None
    resultados.sort(reverse=True)
    _, nome, termos = resultados[0]
    return nome, f"Assunto reconhecido no titulo/texto: {termos}. Revise antes de criar projeto."


def sugerir_projetos(
    *,
    banco: Path = CAMINHO_BANCO,
    projetos_db: Path = CAMINHO_PROJETOS,
    limite_conversas: int = MAX_CONVERSAS_ANALISAR,
    limite_sugestoes: int = MAX_SUGESTOES,
) -> RelatorioSugestoes:
    """Somente leitura; nao usa Ollama, Internet nem API externa.

    Similaridade lexical local com exemplos ja classificados. Nomes novos
    vem de um vocabulario fechado e nao sao criados por esta rotina.
    """
    limite_conversas = max(1, min(int(limite_conversas), MAX_CONVERSAS_ANALISAR))
    limite_sugestoes = max(1, min(int(limite_sugestoes), MAX_SUGESTOES))
    conversas, excedeu = _ler_conversas(banco, limite_conversas)
    if not conversas:
        return RelatorioSugestoes(
            0, 0, (), 0, "Nenhuma conversa importada. Nenhum arquivo foi criado.")

    projetos, classificacoes = _ler_dados(projetos_db)
    pendentes = [
        c for c in conversas
        if (c.origem, c.conversa_id) not in classificacoes
    ]
    if not pendentes:
        return RelatorioSugestoes(
            len(conversas), 0, (), 0,
            "Todas as conversas analisadas ja possuem projeto.",
        )

    pesos = [_pesos(c.titulo, c.texto) for c in conversas]
    documentos = [set(p) for p in pesos] + [
        set(_termos(str(p["nome"]))) for p in projetos]
    frequencias = Counter(t for documento in documentos for t in documento)
    total_docs = max(1, len(documentos))
    idf = {t: log((1 + total_docs) / (1 + df)) + 1
           for t, df in frequencias.items()}
    perfis = _perfis_projetos(projetos, conversas, classificacoes)
    nomes = {_normalizar(str(p["nome"])): p for p in projetos}
    sugestoes: list[SugestaoProjeto] = []
    encontradas = 0
    sem_sugestao = 0
    for item in pendentes:
        vetor = _pesos(item.titulo, item.texto)
        titulo_tokens = set(_termos(item.titulo))
        texto_tokens = set(_termos(item.texto))
        escores = []
        for projeto in projetos:
            nome = str(projeto["nome"])
            id_proj = int(projeto["id"])
            nome_tokens = set(_termos(nome))
            sobreposicao_titulo = (
                len(titulo_tokens & nome_tokens) / len(nome_tokens)
                if nome_tokens else 0.0)
            sobreposicao_texto = (
                len(texto_tokens & nome_tokens) / len(nome_tokens)
                if nome_tokens else 0.0)
            bruto = _similaridade(vetor, perfis[id_proj], idf)
            escore = min(1.0, bruto + 0.38 * sobreposicao_titulo
                         + 0.10 * sobreposicao_texto)
            escores.append((escore, projeto, nome_tokens))
        escores.sort(key=lambda x: x[0], reverse=True)

        sugestao = None
        if escores:
            melhor, projeto, nome_tokens = escores[0]
            segundo = escores[1][0] if len(escores) > 1 else 0.0
            if melhor >= 0.42 and (melhor - segundo >= 0.1 or melhor >= 0.83):
                relacionados = (vetor.keys() & perfis[int(projeto["id"])].keys())
                termos = ", ".join(sorted(relacionados,
                                          key=lambda t: idf.get(t, 1.0),
                                          reverse=True)[:5])
                motivo = ("Termos relacionados: " + (termos or "titulo e historico")
                          + ". Sugestao por similaridade local, nao e certeza.")
                sugestao = SugestaoProjeto(
                    item.origem, item.conversa_id, item.titulo, item.mensagens,
                    str(projeto["nome"]), int(projeto["id"]), "existente",
                    "Forte" if melhor >= 0.65 else "Revisar", motivo,
                    item.texto[:380],
                )

        if sugestao is None:
            novo = _nome_novo(item.titulo, item.texto)
            if novo is not None:
                nome, motivo = novo
                existente = nomes.get(_normalizar(nome))
                sugestao = SugestaoProjeto(
                    item.origem, item.conversa_id, item.titulo, item.mensagens,
                    str(existente["nome"]) if existente else nome,
                    int(existente["id"]) if existente else None,
                    "existente" if existente else "novo",
                    "Revisar", motivo, item.texto[:380],
                )

        if sugestao is None:
            sem_sugestao += 1
        else:
            encontradas += 1
            if len(sugestoes) < limite_sugestoes:
                sugestoes.append(sugestao)

    avisos = [
        "Analise local, sem gravacao; sugestoes nao sao certezas.",
        "Selecione manualmente apenas as sugestoes corretas.",
    ]
    if excedeu:
        avisos.append(f"Analise limitada as {limite_conversas} conversas mais recentes.")
    if encontradas > len(sugestoes):
        avisos.append(
            f"Mostrando {len(sugestoes)} de {encontradas} sugestoes; refine por etapas.")
    if not sugestoes:
        avisos.append("Nenhuma sugestao com indicios suficientes foi encontrada.")
    return RelatorioSugestoes(
        analisadas=len(conversas), sem_projeto=len(pendentes),
        sugestoes=tuple(sugestoes), sem_sugestao=sem_sugestao,
        aviso=" ".join(avisos),
    )


def aplicar_sugestoes_em_lote(
    sugestoes: list[SugestaoProjeto], *,
    banco: Path = CAMINHO_BANCO,
    projetos_db: Path = CAMINHO_PROJETOS,
) -> int:
    """Escreve SOMENTE projetos, com backup unico e transacao atomica.

    Esta funcao nao faz confirmacao: a GUI exige SIM + CLASSIFICAR ANTES
    de chama-la. Verifica referencias, estado atual e repeticoes novamente.
    """
    if not sugestoes:
        raise ValueError("Selecione pelo menos uma sugestao para classificar.")
    if not projetos_db.is_file():
        raise ValueError("Banco de projetos nao existe. Nenhum dado foi alterado.")
    projetos, classificacoes = _ler_dados(projetos_db)
    validos = {(int(p["id"]), str(p["nome"])) for p in projetos}
    vistas: set[tuple[str, str]] = set()
    for s in sugestoes:
        chave = (s.origem, s.conversa_id)
        if chave in vistas:
            raise ValueError("Conversa repetida na selecao. Classificacao cancelada.")
        vistas.add(chave)
        if s.tipo != "existente" or s.projeto_id is None:
            raise ValueError("Primeiro crie o projeto sugerido na aba Projetos.")
        if (s.projeto_id, s.projeto_nome) not in validos:
            raise ValueError("Projeto de destino alterado ou removido. Analise novamente.")
        if chave in classificacoes:
            raise ValueError("Uma conversa ja tem projeto. Analise novamente.")
        if not conversa_existe(s.origem, s.conversa_id, banco):
            raise ValueError("Uma conversa nao existe mais no banco. Classificacao cancelada.")

    def gravar(con: sqlite3.Connection) -> int:
        agora = datetime.now(timezone.utc).isoformat()
        for s in sugestoes:
            if con.execute(
                "SELECT 1 FROM classificacoes WHERE origem=? AND conversa_id=?",
                (s.origem, s.conversa_id)
            ).fetchone():
                raise ValueError("Conversa classificada durante a operacao. Lote cancelado.")
            if not con.execute(
                "SELECT 1 FROM projetos WHERE id=? AND nome=?",
                (s.projeto_id, s.projeto_nome)
            ).fetchone():
                raise ValueError("Projeto mudou durante a operacao. Lote cancelado.")
            con.execute("""
                INSERT INTO classificacoes
                (origem, conversa_id, projeto_id, atualizado_utc)
                VALUES (?, ?, ?, ?)
            """, (s.origem, s.conversa_id, s.projeto_id, agora))
        return len(sugestoes)

    # Rotina original 0.5.4: backup da base de projetos existente, BEGIN
    # IMMEDIATE, commit integral ou rollback integral; nao muda mensagens.
    return _editar(projetos_db, gravar)
