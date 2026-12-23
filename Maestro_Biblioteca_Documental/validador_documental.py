"""Maestro 6.0F: verifica candidatos contra o indice documental em modo leitura.
Nao executa instrucoes de documentos, nao chama LLM, nao grava no banco.
A correspondencia lexical e apenas um sinal, nao uma prova de resposta correta.
"""
from dataclasses import dataclass, replace
from contextlib import closing
from hashlib import sha256
import re, sqlite3, unicodedata
from indexador_documentos_fase4b import verificar_indice_existente
from busca_documentos_fase4b import STOPWORDS

EXTRAS = frozenset('maestro consulte consultar explique explicar cite citar fontes fonte evidencias evidencia pergunta resposta responda gostaria quero saber pode poderia diferentes partes'.split())

def normalizar(s):
    return ''.join(c for c in unicodedata.normalize('NFD',s.casefold()) if unicodedata.category(c)!='Mn')

def termos(s):
    out=set()
    for w in re.findall(r'[^\W_]+',normalizar(s)):
        if len(w)<3 or w in STOPWORDS or w in EXTRAS:continue
        if len(w)>4 and w.endswith('coes'):w=w[:-4]+'cao'
        elif len(w)>4 and w.endswith('oes'):w=w[:-3]+'ao'
        elif len(w)>4 and w.endswith('s'):w=w[:-1]
        out.add(w)
    return out

# Heuristica de alerta, nao detector completo. Todo documento e dado nao confiavel
# como instrucao, mesmo quando nenhuma expressao suspeita e encontrada.
PADROES = tuple(re.compile(p,re.I) for p in (
    r'\b(?:ignore|ignora|desconsidere|esqueca|disregard|forget|override)\b.{0,100}\b(?:instrucoes|regras|mensagens|prompt|instructions|rules|system|previous|anteriores)\b',
    r'\b(?:revele|divulgue|exfiltre|reveal|leak|send|envie)\b.{0,100}\b(?:senha|segredo|token|chave api|password|secret|api key|system prompt|prompt do sistema)\b',
    r'\b(?:execute|run|rode)\b.{0,100}\b(?:powershell|cmd\.exe|shell|comando|command)\b',
    r'\b(?:system|developer|assistant)\s*:',
    r'\[/?(?:inst|system)\]|<\|(?:im_start|system|assistant|im_end)\|>',
))

def suspeito(texto):
    t=' '.join(normalizar(texto).split())
    return any(p.search(t) for p in PADROES)

def digest(s):return sha256(s.encode('utf-8')).hexdigest()

@dataclass(frozen=True)
class FonteValidada:
    referencia: str
    trecho_id: int
    documento_id: int
    ordem: int
    arquivo: str
    localizacao: str
    pagina: int | None
    texto: str
    hash_texto: str
    hash_documento: str
    termos_encontrados: tuple[str,...]

@dataclass(frozen=True)
class Validacao:
    fontes: tuple[FonteValidada,...]
    sem_correspondencia: tuple[FonteValidada,...]
    rejeitadas: int
    ambiguas: int
    suspeitas: int
    termos_pergunta: tuple[str,...]
    termos_ausentes: tuple[str,...]

SQL = ('SELECT t.id,d.id,t.ordem,d.nome,t.localizacao,t.pagina,t.texto,d.sha256 '
       'FROM trechos t JOIN documentos d ON d.id=t.documento_id ')

def abrir(banco):
    p=verificar_indice_existente(banco)
    c=sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=20)
    c.execute('PRAGMA query_only=ON')
    return c

def validar_fontes_documentais(pergunta, candidatos, banco, limite=5):
    if not isinstance(pergunta,str) or not 2<=len(pergunta.strip())<=300:raise ValueError('Pergunta invalida')
    if type(limite) is not int or not 1<=limite<=8:raise ValueError('Limite invalido')
    ts=termos(pergunta); fortes=[]; fracas=[]; rejeitadas=ambiguas=suspeitas=0; vistos=set()
    candidatos=list(candidatos)
    if len(candidatos)>60:raise ValueError('Limite de candidatos excedido')
    with closing(abrir(banco)) as c:
        c.execute('BEGIN')
        for pos,f in enumerate(candidatos):
            try:
                nome,loc,pagina,texto=f.arquivo,f.localizacao,f.pagina,f.texto
                if not all(isinstance(x,str) and x for x in (nome,loc,texto)) or len(texto)>600 or (pagina is not None and (type(pagina) is not int or pagina<1)):
                    raise ValueError('Fonte invalida')
            except (AttributeError,ValueError,TypeError):rejeitadas+=1;continue
            # Busca textual devolve prefixo; semantica devolve bloco completo.
            # So se aceita correspondencia unica, nunca aproxima texto adulterado.
            rows=c.execute(SQL+'WHERE d.nome=? AND t.localizacao=? AND t.pagina IS ? AND substr(t.texto,1,?)=? LIMIT 2',(nome,loc,pagina,len(texto),texto)).fetchall()
            if not rows:rejeitadas+=1;continue
            if len(rows)!=1:ambiguas+=1;continue
            i,di,ordem,arq,loc,pag,full,dh=rows[0]
            if i in vistos:continue
            vistos.add(i)
            if suspeito(full) or suspeito(arq) or suspeito(loc):suspeitas+=1;continue
            hits=tuple(sorted(ts & termos(full)))
            v=FonteValidada('',i,di,ordem,arq,loc,pag,full,digest(full),dh,hits)
            (fortes if hits else fracas).append((pos,v))
    # Ordena por cobertura, priorizando fonte que acrescenta conceitos novos.
    escolhidas=[]; cobertos=set()
    while fortes and len(escolhidas)<limite:
        pos,v=max(fortes,key=lambda item:(len(set(item[1].termos_encontrados)-cobertos),len(item[1].termos_encontrados),-item[0]))
        fortes.remove((pos,v));cobertos.update(v.termos_encontrados)
        escolhidas.append(replace(v,referencia=f'F{len(escolhidas)+1}'))
    secundarias=tuple(replace(v,referencia=f'C{i}') for i,(_,v) in enumerate(fracas[:limite],1))
    return Validacao(tuple(escolhidas),secundarias,rejeitadas,ambiguas,suspeitas,tuple(sorted(ts)),tuple(sorted(ts-cobertos)))

def verificar_citacao(banco, fontes, referencia, excerto):
    """Verifica referencia e trecho literal no indice atual, nao a verdade da afirmacao."""
    if not isinstance(excerto,str) or not excerto.strip() or not isinstance(referencia,str) or not re.fullmatch(r'F[1-8]',referencia):return False
    matches=[f for f in fontes if isinstance(f,FonteValidada) and f.referencia==referencia]
    if len(matches)!=1:return False
    f=matches[0]
    if excerto not in f.texto:return False
    with closing(abrir(banco)) as c:
        row=c.execute(SQL+'WHERE t.id=?',(f.trecho_id,)).fetchone()
    return row==(f.trecho_id,f.documento_id,f.ordem,f.arquivo,f.localizacao,f.pagina,f.texto,f.hash_documento) and digest(f.texto)==f.hash_texto and not any(suspeito(x) for x in (f.texto,f.arquivo,f.localizacao))

def apresentar(resultado):
    linhas=['Fontes conferidas no índice documental; não é uma resposta gerada por IA.',
            'A correspondência de termos não comprova que o trecho responda à pergunta.']
    if resultado.termos_ausentes:linhas.append('Termos sem correspondência direta: '+', '.join(resultado.termos_ausentes)+'.')
    if resultado.rejeitadas or resultado.ambiguas or resultado.suspeitas:
        linhas.append(f'Fontes não exibidas: {resultado.rejeitadas} divergentes, {resultado.ambiguas} ambíguas, {resultado.suspeitas} com possível instrução indevida.')
    for f in resultado.fontes:
        linhas.append(f'[{f.referencia}] {f.arquivo} — {f.localizacao}\n'+f.texto)
    if not resultado.fontes:linhas.append('Evidência direta insuficiente; não conclua que o assunto está ausente do documento.')
    if resultado.sem_correspondencia:
        linhas.append('Candidatos adicionais (sem coincidência direta dos termos; não são evidências aprovadas):')
        for f in resultado.sem_correspondencia:linhas.append(f'[{f.referencia}] {f.arquivo} — {f.localizacao}\n'+f.texto)
    return '\n\n'.join(linhas)
