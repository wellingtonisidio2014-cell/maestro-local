# -*- coding: utf-8 -*-
"""12.0H: seleção lexical conservadora. Não executa ações externas."""
import os
import re
import unicodedata

DESLIGADO = {'0', 'false', 'off', 'nao', 'não', 'desligado'}
# Apenas solicitações completas e autocontidas. Preserve o chat para contexto pessoal,
# documentos, comandos existentes, ações locais e intenções não reconhecidas.
CONTEXTO = re.compile(r'\b(?:meus?|minhas?|nossos?|nossas?|maestro|esther|historico|memoria|rag|langchain|langgraph|biblioteca|documentos?|pdf|anexos?|arquivos?|conversas?|projetos?|anterior(?:es)?|acima|abaixo|aquele|aquela|isso|isto|instal\w*|apag\w*|exclu\w*|execut\w*|salv\w*|alter\w*|modific\w*|baix\w*|envi\w*)\b')
# Só reconhece a combinação com um pedido de explicação sobre o próprio código.
ENSINO = re.compile(r'\s+(?:e|depois)\s+(?:me\s+)?(?:ensine|explique|mostre)\s+(?:me\s+)?(?:como\s+(?:ele\s+)?funciona|(?:o|esse|este)\s+c[oó]digo|a\s+(?:revis[aã]o|solu[cç][aã]o)|(?:o\s+)?funcionamento)(?:\s+passo\s+a\s+passo)?[.!?]?$', re.I)
RELATORIO = re.compile(r'\s+(?:e|depois)\s+(?:escreva|redija|produza|fa[cç]a)\s+(?:um\s+)?(?:pequeno\s+|breve\s+)?relat[oó]rio(?:\s+(?:sobre\s+isso|com\s+os\s+resultados))?[.!?]?$', re.I)

def normal(texto):
    return ''.join(c for c in unicodedata.normalize('NFD', texto.casefold()) if not unicodedata.combining(c))

def programacao(texto):
    t=normal(texto)
    return bool(re.fullmatch(r'(?:crie|escreva|desenvolva|faca|gere)\s+.{1,200}\s+em\s+python[.!?]?',t) or
                re.match(r'^(?:revise|corrija|analise)\s+(?:este|esse|o)\s+codigo\s*:',t))

def analise(texto):
    return bool(re.match(r'^(?:compare|analise)\s+\S',normal(texto)))

def selecionar(pergunta):
    """Retorna (comando, especialistas) ou None. Não usa o Qwen para classificar."""
    if not isinstance(pergunta,str) or not 1<=len(pergunta.strip())<=280 or any(c in pergunta for c in '\r\n;'):
        return None
    s=pergunta.strip(); n=normal(s)
    if s.startswith('/') or CONTEXTO.search(n):return None
    e=ENSINO.search(s)
    if e and programacao(s[:e.start()]):
        a=s[:e.start()].strip(); b='Use a solução da etapa anterior. '+re.sub(r'^(?:e|depois)\s+', '', s[e.start():].strip(), flags=re.I)
        if len(b)<=300:return ('/equipe programacao: '+a+'; ensino: '+b,'Programador → Professor')
    r=RELATORIO.search(s)
    if r and analise(s[:r.start()]):
        a=s[:r.start()].strip(); b='Use a análise da etapa anterior. '+re.sub(r'^(?:e|depois)\s+', '', s[r.start():].strip(), flags=re.I)
        return ('/equipe analise: '+a+'; redacao: '+b,'Analista → Redator')
    # Não dividir pedidos compostos não reconhecidos, nem substituir o chat simples.
    if re.search(r'\b(?:e|depois|tambem)\s+(?:me\s+)?(?:explique|ensine|mostre|escreva|redija|produza|faca|crie|compare|analise)\b',n):return None
    if programacao(s):return ('/agente programador '+s,'Programador')
    if re.fullmatch(r'(?:escreva|redija)\s+(?:um\s+)?convite\s+.{1,220}',n):return ('/agente redator '+s,'Redator')
    return None

def responder(pergunta, modelo, modo, cancelar=None, individual=None, equipe=None):
    if any(os.environ.get(k,'1').strip().casefold() in DESLIGADO for k in ('MAESTRO_AUTO_AGENTES','MAESTRO_LANGCHAIN_ATIVO','MAESTRO_LANGGRAPH_ATIVO')):
        return None
    if modelo!='qwen3:1.7b' or modo not in ('rapido','detalhado'):return None
    rota=selecionar(pergunta)
    if rota is None:return None
    if cancelar is not None and cancelar.is_set():raise RuntimeError('Geração interrompida pelo usuário.')
    comando, nomes=rota
    try:
        if comando.startswith('/equipe '):
            if equipe is None:
                from maestro_equipe_12g import responder as equipe
            resposta=equipe(comando,modelo,modo)
        else:
            if individual is None:
                from maestro_agentes_12f import responder as individual
            resposta=individual(comando,modelo,modo)
    except Exception:
        resposta=None
    if cancelar is not None and cancelar.is_set():raise RuntimeError('Geração interrompida pelo usuário.')
    if not isinstance(resposta,str) or not resposta.strip():
        resposta='Não foi possível concluir a consulta dos especialistas.'
    return 'Seleção automática: '+nomes+'\n\n'+resposta
