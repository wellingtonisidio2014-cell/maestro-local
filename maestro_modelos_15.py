# -*- coding: utf-8 -*-
"""Supervisor 16.4 R1: três modelos, seleção conservadora e execução sequencial."""
import ctypes, json, os, re, threading, time, unicodedata
import urllib.request
import urllib.error
BASE='http://127.0.0.1:11434/api/'
PRIMARY='qwen3:1.7b'
INSTRUCT='qwen3:4b-instruct-2507-q4_K_M'
# 21/12/2026: o qwen3:4b com pensamento gastava os 1024 tokens pensando e entregava resposta vazia
# (medido: 205 s, resposta=0). Raciocínio passa a usar o Instruct, que responde sem pensamento.
ALT=INSTRUCT
MIN_START=5.5; MIN_RUN=1.5; MAX_SECONDS=180; MAX_TOKENS=1024; CHAT_IO_TIMEOUT=60
LOCK=threading.Lock(); LAST='Nenhuma decisão registrada nesta sessão.'
METRICAS_164={}

def politica_164(messages):
    # Apenas a rota explicitamente identificada pelo sistema do Programador 16.3.
    if len(messages)==2 and messages[0].get('role')=='system' and messages[0].get('content','').startswith('Você é o agente Programador. Responda em português do Brasil. Entregue um programa completo') and messages[1].get('role')=='user':
        p=messages[1].get('content','')
        if isinstance(p,str) and 0<len(p)<=1200:
            return ('programação',False,2048 if len(p)>240 else 1536,300 if len(p)>240 else 240)
    return ('original',True,MAX_TOKENS,MAX_SECONDS)

def alvo_164r1(pergunta):
    p=normalized(pergunta.strip())
    return INSTRUCT if re.search(r'\b(crie|escreva|implemente|corrija|refatore|depure|desenvolva)\b.{0,130}\b(python|programa|algoritmo|codigo)\b',p,re.S) else ALT

def diagnostico_164():
    d=dict(METRICAS_164)
    if not d:return 'Nenhuma geração 4B medida nesta sessão.'
    return ('Modelo: {modelo}; perfil: {perfil}; limite: {limite} tokens / {tempo_limite} s cooperativos; think solicitado: {think}; fim: {fim}; tokens informados: {tokens}; caracteres de thinking separado: {thinking_chars}; duração: {segundos} s; menor RAM livre amostrada: {ram} GiB.'.format(**d))
class Cancelado(RuntimeError): pass
class Indisponivel(RuntimeError): pass
class SemRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**k): raise Indisponivel('Redirecionamento recusado.')
OPENER=urllib.request.build_opener(urllib.request.ProxyHandler({}),SemRedirect())
def req(endpoint,payload=None,timeout=15):
    if endpoint not in {'ps','tags','chat','generate'}: raise ValueError('Endpoint não permitido.')
    body=None if payload is None else json.dumps(payload,ensure_ascii=False).encode('utf8')
    return OPENER.open(urllib.request.Request(BASE+endpoint,data=body,headers={'Content-Type':'application/json'}),timeout=timeout)
def api(endpoint,payload=None):
    with req(endpoint,payload) as f:return json.load(f)
def resident():
    return {m.get('name') or m.get('model') for m in api('ps')['models']}
def available():
    return {m.get('name') or m.get('model') for m in api('tags')['models']}
def ram():
    if os.path.isfile('/proc/meminfo'):
        try:
            with open('/proc/meminfo', encoding='ascii') as f:
                for linha in f:
                    if linha.startswith('MemAvailable:'):
                        return int(linha.split()[1])/2**20
        except (OSError, ValueError, IndexError):
            pass
        return None
    if os.name!='nt':return None
    class Mem(ctypes.Structure):
        _fields_=[('length',ctypes.c_uint32),('load',ctypes.c_uint32)]+[(k,ctypes.c_uint64) for k in ('total','avail','page','pageavail','virtual','virtualavail','extended')]
    m=Mem();m.length=ctypes.sizeof(m)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):return None
    return m.avail/2**30
def check(cancel):
    if cancel is not None and cancel.is_set():raise Cancelado('Geração interrompida pelo usuário.')
def normalized(s):return ''.join(c for c in unicodedata.normalize('NFD',s.casefold()) if not unicodedata.combining(c))
def classificar(pergunta,modo):
    p=normalized(pergunta.strip())
    if not p or p.startswith('/') or modo!='detalhado':return False
    if re.search(r'\b(historico|memoria|conversa anterior|documento|pdf|arquivo local|meus dados|minhas conversas|ontem|noticias|internet)\b',p):return False
    # 21/12/2026: ligado por padrão após medição (detalhado 18/20 em 6,5 s com o 1.7b; 20/20 em 17,6 s com o
    # Instruct). Perguntas gerais do modo detalhado vão ao Instruct; pessoais, de memória e muito curtas
    # continuam no principal. Para desligar: MAESTRO_DETALHADO_4B=0.
    if (os.environ.get('MAESTRO_DETALHADO_4B','1').strip()=='1' and 8<=len(p)<=400
            and not re.search(r'\b(eu|me|meu|meus|minha|minhas|nosso|nossos|nossa|nossas|lembre|lembra|maestro|esther|oi|ola|obrigad[oa])\b',p)):
        return True
    return bool(re.search(r'\b(crie|escreva|implemente|corrija|refatore|depure|desenvolva)\b.{0,130}\b(python|programa|algoritmo|codigo)\b',p,re.S) or re.search(r'\b(resolva|demonstre|analise)\b.{0,100}\b(problema de logica|problema matematico|equacao|raciocinio logico)\b',p,re.S))
def clean(text):
    # Só remove prefixo quando existe delimitador literal inequívoco.
    if '</think>' in text:text=text.rsplit('</think>',1)[1]
    text=text.strip()
    if not text or '<think>' in text or '</think>' in text or re.match(r"(?i)^(okay[,!. ]|let me think|let's see|hmm[,!. ]|wait[,!. ])",text):raise Indisponivel('Resposta final ausente ou raciocínio não separado.')
    return text
def unload(model,cancel=None):
    check(cancel)
    if model not in resident():return
    api('generate',{'model':model,'keep_alive':0,'stream':False})
    until=time.monotonic()+10
    while model in resident():
        check(cancel)
        if time.monotonic()>until:raise Indisponivel('Descarregamento não confirmado.')
        time.sleep(.25)
def gerar(messages,cancel=None,alvo=None):
    # Buffer privado: não envia raciocínio ao GUI/TTS. Tempo total cooperativo + timeout de leitura.
    global METRICAS_164
    perfil,think,limite,tempo_limite=politica_164(messages)
    if alvo is None:alvo=alvo_164r1(messages[-1].get('content','')) if messages else ALT
    if alvo not in {PRIMARY,ALT,INSTRUCT}:raise ValueError('Modelo não permitido.')
    if alvo!=ALT:think=False
    msg=[dict(m) for m in messages]
    # 21/12/2026: raciocínio no Instruct estourou 180 s com 1024 tokens (medido). Mesmo modelo da
    # programação, que já usa 240-300 s; aqui 300 s e pedido de resposta direta para gastar menos tokens.
    if perfil=='original' and alvo==INSTRUCT:
        perfil,tempo_limite='raciocínio',300
        concisao='Responda de forma direta: no máximo 10 linhas, só os passos essenciais e a conclusão.'
        if msg and msg[0].get('role')=='system':msg[0]['content'] += '\n'+concisao
        else:msg.insert(0,{'role':'system','content':concisao})
    if perfil=='programação':
        msg[0]['content'] += '\nPriorize o bloco Python completo logo no início. Seja conciso; evite planejamento repetitivo e exemplos longos. Explique apenas depois do código.'
        if alvo==PRIMARY:msg[-1]['content'] += '\n/no_think'
    payload={'model':alvo,'messages':msg,'stream':True,'keep_alive':'0s','options':{'num_ctx':4096,'num_predict':limite,'temperature':0.1}}
    # Instruct não oferece modo thinking; não enviar esse parâmetro.
    if alvo!=INSTRUCT:payload['think']=think
    start=time.monotonic()
    METRICAS_164={'modelo':alvo,'perfil':perfil,'limite':limite,'tempo_limite':tempo_limite,'think':('não enviado (Instruct)' if alvo==INSTRUCT else think),'fim':'em andamento','tokens':'não informado','thinking_chars':0,'segundos':0,'ram':'não medida'}
    try:
        check(cancel)
        _res=receber_164(payload,cancel,start,tempo_limite)
        METRICAS_164['fim']='stop'
        return _res
    except Cancelado:
        METRICAS_164['fim']='cancelado';raise
    except Exception as exc:
        METRICAS_164['fim']=motivo_seguro(exc);raise
    finally:
        METRICAS_164['segundos']=round(time.monotonic()-start,2)

def receber_164(payload,cancel,start,tempo_limite):
    last_ram=start;parts=[];done=False;reason=None;total_chars=0
    with req('chat',payload,timeout=CHAT_IO_TIMEOUT) as response:
        for line in response:
            check(cancel)
            now=time.monotonic()
            if now-start>tempo_limite:raise Indisponivel('Tempo máximo experimental atingido.')
            if now-last_ram>=2:
                livre=ram();last_ram=now
                if livre is not None:
                    anterior=METRICAS_164['ram'];METRICAS_164['ram']=round(livre if not isinstance(anterior,(int,float)) else min(anterior,livre),2)
                if livre is None or livre<MIN_RUN:raise Indisponivel('RAM abaixo do limite experimental.')
            if not line.strip():continue
            row=json.loads(line)
            if row.get('error'):raise Indisponivel('Erro do Ollama.')
            content=row.get('message',{}).get('content','')
            thinking=row.get('message',{}).get('thinking','')
            if isinstance(thinking,str):METRICAS_164['thinking_chars']+=len(thinking)
            count=row.get('eval_count')
            if type(count) is int and 0<=count<=1000000:METRICAS_164['tokens']=count
            if not isinstance(content,str):raise Indisponivel('Resposta inválida.')
            parts.append(content)
            total_chars+=len(content);METRICAS_164['resposta_chars']=total_chars
            if total_chars>65536:raise Indisponivel('Resposta excedeu limite.')
            if row.get('done') is True:done=True;reason=row.get('done_reason');break
    check(cancel)
    if not done or reason!='stop':
        tipo = 'limite de tokens' if reason=='length' else 'fim não confirmado'
        raise Indisponivel('Resposta incompleta: '+tipo+'.')
    return clean(''.join(parts))
def status():
    return ('Supervisor 16.4 R1 experimental\nPrincipal: '+PRIMARY+'\nProgramação: '+INSTRUCT+' (modo detalhado)\nRaciocínio: '+ALT+' (modo detalhado)\nÚltima decisão do supervisor no chat comum: '+LAST+'\nMétricas da última tentativa 4B (não necessariamente da última pergunta): '+diagnostico_164()+'\nSkills, RAG e agentes mantêm as rotas anteriores (Programador individual 16.3 preservado).\nUse MAESTRO_MODELOS_15=0 antes de abrir para desativar.')
def motivo_seguro(exc):
    # Não divulga corpo HTTP, prompt, mensagens, caminhos ou dados pessoais.
    if isinstance(exc, urllib.error.HTTPError):return 'HTTP '+str(exc.code)
    if isinstance(exc, TimeoutError):return 'tempo de espera da comunicação local excedido'
    if isinstance(exc, urllib.error.URLError):
        if isinstance(exc.reason, TimeoutError):return 'tempo de espera da comunicação local excedido'
        return 'falha de conexão local ('+type(exc.reason).__name__+')'
    if isinstance(exc, Indisponivel):
        permitidos = {'Redirecionamento recusado.', 'Descarregamento não confirmado.',
            'Tempo máximo experimental atingido.', 'RAM abaixo do limite experimental.',
            'Erro do Ollama.', 'Resposta inválida.', 'Resposta excedeu limite.',
            'Resposta incompleta: limite de tokens.', 'Resposta incompleta: fim não confirmado.',
            'Resposta final ausente ou raciocínio não separado.',
            'Estado do Ollama não exclusivo após teste.', 'Modelo especializado já residente; feche outros clientes.'}
        if str(exc) in permitidos:return str(exc)
    return type(exc).__name__

def responder(pergunta,messages,modelo,modo,cancel=None,iniciar=None):
    global LAST
    check(cancel)
    if os.environ.get('MAESTRO_MODELOS_15','1').strip().lower() in {'0','false','off'}:
        LAST='Principal: supervisor desativado.';return None
    if modelo!=PRIMARY:
        LAST='Rota original: modelo principal diferente do esperado.';return None
    if modo!='detalhado':
        LAST='Principal: modo não detalhado.';return None
    if not classificar(pergunta,modo):
        LAST='Principal: pergunta fora dos critérios de especialização.';return None
    if sum(len(str(m.get('content',''))) for m in messages)>8500:
        LAST='Principal: contexto longo.';return None
    if not LOCK.acquire(blocking=False):raise Indisponivel('Outra consulta especializada em andamento.')
    alvo=alvo_164r1(pergunta)
    attempted=False
    bloquear=False
    etapa="verificação inicial"
    try:
        try:
            check(cancel)
            outros=resident()-{PRIMARY}
            if outros & {ALT,INSTRUCT}:
                bloquear=True
                raise Indisponivel('Modelo especializado já residente; feche outros clientes.')
            if alvo not in available() or outros:
                LAST='Principal: modelo alternativo ausente ou outro modelo residente.';return None
            etapa="descarregar principal"
            unload(PRIMARY,cancel)
            etapa="verificar RAM e exclusividade"
            livre=ram()
            if livre is None:
                LAST='Principal: medição de RAM indisponível.';return None
            if livre<MIN_START:
                LAST=f'Principal: RAM livre {livre:.2f} GiB; mínimo {MIN_START:.2f} GiB.';return None
            restantes=resident()
            if restantes & {ALT,INSTRUCT}:
                bloquear=True
                raise Indisponivel('Modelo especializado já residente; feche outros clientes.')
            if restantes:
                LAST='Principal: outro modelo residente após descarregamento.';return None
            check(cancel)
            etapa="iniciar geração na interface"
            if iniciar is not None:iniciar()
            attempted=True
            etapa="geração do 4B"
            result=gerar(messages,cancel,alvo)
            etapa="descarregar 4B"
            unload(alvo)
            etapa="confirmar exclusividade"
            if resident():raise Indisponivel('Estado do Ollama não exclusivo após teste.')
            check(cancel)
            LAST=alvo+': resposta completa; modelo descarregado.';return result
        except Cancelado:
            LAST='4B: cancelado; sem nova tentativa.'
            if attempted:
                try:unload(alvo)
                except Exception:pass
            raise
        except Exception as falha:
            detalhe=etapa+": "+motivo_seguro(falha)
            if bloquear:
                LAST='4B: retorno automático bloqueado. '+detalhe
                raise
            # Se o cancelamento chegou junto a uma falha de transporte,
            # tente liberar o modelo e nunca inicie fallback.
            if cancel is not None and cancel.is_set():
                LAST='4B: cancelado; sem nova tentativa.'
                if attempted:
                    try:unload(alvo)
                    except Exception:pass
                check(cancel)
            if attempted:
                try:
                    unload(alvo)
                    if resident():raise Indisponivel('Ollama ocupado.')
                except Exception as exc:
                    LAST='4B: falha; retorno automático bloqueado. '+detalhe+'; limpeza: '+motivo_seguro(exc)
                    raise Indisponivel('Não foi possível confirmar a liberação do Ollama; nenhuma nova geração iniciada.') from exc
            LAST='Principal: especialização indisponível; retorno seguro. '+detalhe;return None
    finally:LOCK.release()


# MAESTRO_LINUX_47E: opt-in, somente chat comum, sob lock externo 46E.
_responder_anterior_47e = responder
_status_anterior_47e = status
def responder(pergunta,messages,modelo,modo,cancel=None,iniciar=None):
    global LAST, METRICAS_164
    if os.environ.get('MAESTRO_LINUX_47E_ATIVO')!='1':
        return _responder_anterior_47e(pergunta,messages,modelo,modo,cancel,iniciar)
    if os.environ.get('MAESTRO_LINUX_46E_ATIVO')!='1':
        raise Indisponivel('Ative o bloqueio 46E antes do supervisor 47E.')
    check(cancel)
    if os.environ.get('MAESTRO_MODELOS_15','1').strip().lower() in {'0','false','off'} or modelo!=PRIMARY:
        return None
    from maestro_selecao_linux_47c import selecionar
    from maestro_recursos_linux_47d import verificar, aguardar_vazio, ram as ram47, api
    if sum(len(str(m.get('content',''))) for m in messages)>8500:
        raise Indisponivel('Contexto excede limite experimental 47E.')
    alvo=selecionar(pergunta,{x['name'] for x in api('tags')['models']},ram47(),modo=modo)
    if not alvo:raise Indisponivel('Nenhum modelo elegivel com a RAM disponivel.')
    verificar(alvo)
    check(cancel)
    if iniciar is not None:iniciar()
    check(cancel)
    limite=1024 if modo=='detalhado' else 512
    payload={'model':alvo,'messages':messages,'stream':True,'keep_alive':0,'options':{'num_ctx':4096,'num_predict':limite,'temperature':0.1}}
    if alvo==PRIMARY:payload['think']=False
    METRICAS_164={'modelo':alvo,'perfil':'47E','limite':limite,'tempo_limite':180,'think':False,'fim':'em andamento','tokens':'não informado','thinking_chars':0,'segundos':0,'ram':'não medida'}
    start=time.monotonic()
    try:
        result=receber_164(payload,cancel,start,180)
        METRICAS_164['fim']='stop'
    finally:
        METRICAS_164['segundos']=round(time.monotonic()-start,2)
        aguardar_vazio()
    check(cancel)
    LAST=alvo+': resposta completa; descarregamento confirmado.'
    return result
def status():
    return _status_anterior_47e()+'\nSupervisor Linux 47E: '+('ativo' if os.environ.get('MAESTRO_LINUX_47E_ATIVO')=='1' else 'desativado')
