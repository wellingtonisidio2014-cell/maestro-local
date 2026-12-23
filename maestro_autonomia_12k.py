# -*- coding: utf-8 -*-
"""Planos locais de consulta, sem ferramentas de escrita ou execução de código."""
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, replace
from collections import OrderedDict
from maestro_auto_12h import selecionar, normal, responder as responder_auto

TTL = 600
LIMITE = 20
LOCK = threading.Lock()
PLANOS = OrderedDict()
AJUDA = ('Autonomia 12.0K — planejamento de consultas.\n'
         '/autonomia planejar Crie uma calculadora em Python e me ensine como funciona.\n'
         '/autonomia aprovar ID — autoriza uma consulta proposta, uma vez.\n'
         '/autonomia cancelar ID — cancela um plano pendente.\n'
         '/autonomia status — decisões desta sessão.\n'
         'Nenhuma operação de escrita ou execução de código é oferecida por esta rota.')
RISCO = re.compile(r'\b(?:apag\w*|exclu\w*|delet\w*|remov\w*|format\w*|instal\w*|desinstal\w*|execut\w*|rodar|rode|salv\w*|grav\w*|alter\w*|modific\w*|baix\w*|envi\w*|public\w*|compre|comprar|pagar|senha\w*|credencia\w*|powershell|terminal|registro|arquivos?|pastas?|computador|windows|cmd|shell)\b')
DESLIGADO = {'0','false','off','nao','não','desligado'}

@dataclass(frozen=True)
class Plano:
    id: str
    objetivo: str
    rota: tuple
    modo: str
    modelo: str
    vence: float
    estado: str = 'pendente'

def ativo():
    return not any(os.environ.get(k,'1').strip().casefold() in DESLIGADO for k in ('MAESTRO_AUTO_AGENTES','MAESTRO_LANGCHAIN_ATIVO','MAESTRO_LANGGRAPH_ATIVO'))

def proposta(texto):
    if not 1 <= len(texto) <= 280 or any(c in texto for c in '\r\n;') or texto.startswith('/'):
        return None
    if RISCO.search(normal(texto)):
        return None
    rota = selecionar(texto)
    if not rota or not rota[0].startswith(('/agente programador ','/agente redator ','/equipe programacao: ','/equipe analise: ')):
        return None
    return rota

def cancelar_se(evento):
    if evento is not None and evento.is_set():
        raise RuntimeError('Geração interrompida pelo usuário.')

def expirar():
    agora = time.monotonic()
    for ident,p in list(PLANOS.items()):
        if p.estado == 'pendente' and agora >= p.vence:
            PLANOS[ident] = replace(p, estado='expirado')

def responder(pergunta, modelo, modo, cancelar=None, executor=None):
    partes = pergunta.strip().split(maxsplit=2)
    if not partes or partes[0].casefold() != '/autonomia':
        return None
    cancelar_se(cancelar)
    if len(partes) == 1:
        return AJUDA
    acao = partes[1].casefold()
    arg = partes[2].strip() if len(partes)==3 else ''
    if acao == 'status' and not arg:
        with LOCK:
            expirar()
            linhas = [f'{p.id} | {p.estado} | {p.rota[1]}' for p in reversed(tuple(PLANOS.values()))]
        return 'Decisões desta sessão (até 20):\n' + ('\n'.join(linhas) if linhas else 'Nenhum plano registrado.')
    if acao == 'planejar':
        if not ativo() or modelo != 'qwen3:1.7b' or modo not in ('rapido','detalhado'):
            return 'Planejamento indisponível: modelo, modo ou integração desativada.'
        rota = proposta(arg)
        if rota is None:
            return ('Plano não autorizado: solicitação fora do conjunto de consultas reconhecidas ou com possível ação externa. '
                    'Nenhuma tarefa executada. Alterações no computador não são oferecidas nem liberadas por este comando.')
        with LOCK:
            expirar()
            if len(PLANOS) >= LIMITE:
                antigo = next((k for k,p in PLANOS.items() if p.estado not in ('pendente','em consulta')),None)
                if antigo is None:
                    return 'Limite de planos pendentes. Cancele um plano ou aguarde a expiração.'
                del PLANOS[antigo]
            ident = secrets.token_hex(6)
            while ident in PLANOS:
                ident = secrets.token_hex(6)
            PLANOS[ident] = Plano(ident,arg,rota,modo,modelo,time.monotonic()+TTL)
        return (f'Plano {ident} — aguardando autorização (10 minutos).\nObjetivo: {arg}\n'
                f'Especialistas: {rota[1]}\nModo: {modo}\nEscopo: somente resposta textual, até duas etapas sequenciais.\n'
                f'Consulta proposta: {rota[0]}\nNenhum código será executado.\n'
                f'Para autorizar: /autonomia aprovar {ident}\nPara cancelar: /autonomia cancelar {ident}')
    if acao not in ('aprovar','cancelar') or not re.fullmatch(r'[0-9a-f]{12}',arg):
        return AJUDA
    with LOCK:
        expirar()
        p = PLANOS.get(arg)
        if p is None or p.estado != 'pendente':
            return 'Plano inexistente, expirado ou já decidido. Nenhuma nova consulta iniciada.'
        if acao == 'cancelar':
            PLANOS[arg] = replace(p,estado='cancelado')
            return 'Plano cancelado. Nenhuma consulta iniciada.'
        if not ativo() or p.modelo != modelo or p.modo != modo or proposta(p.objetivo)!=p.rota:
            return 'Autorização recusada: configuração ou escopo divergente. Nenhuma consulta iniciada.'
        if any(x.estado=='em consulta' for x in PLANOS.values()):
            return 'Já existe uma consulta autorizada em andamento.'
        cancelar_se(cancelar)
        PLANOS[arg] = replace(p,estado='em consulta')
    estado = 'falha ou retorno ausente'
    try:
        cancelar_se(cancelar)
        r = (executor or responder_auto)(p.objetivo,p.modelo,p.modo,cancelar)
        cancelar_se(cancelar)
        if isinstance(r,str) and r.strip():
            estado = 'retorno recebido (qualidade não validada)'
            return f'Plano {arg}: autorização consumida.\n\n'+r
        return 'Consulta sem retorno. A autorização foi consumida.'
    except Exception:
        if cancelar is not None and cancelar.is_set():
            estado = 'interrompido'
            raise RuntimeError('Geração interrompida pelo usuário.')
        return 'Falha na consulta. A autorização foi consumida; nenhuma nova tentativa automática.'
    finally:
        with LOCK:
            PLANOS[arg] = replace(p,estado=estado)
