# -*- coding: utf-8 -*-
"""Telemetria volátil 17.3. Somente eventos reais, sem texto do usuário e sem I/O."""
import ast
import os
import re
import threading
import time
from decimal import Decimal

_LOCK=threading.Lock()
_LOCAL=threading.local()
_STATE={'estado':'ocioso','etapas':(), 'modelo':'', 'ultimo_modelo':'', 'habilidade':'', 'inicio':0., 'fim':0.}
_ALLOWED={'Supervisor','Memória','Segurança','Planejador','Programador','Analista','Professor','Redator','Verificador','Registro','Pesquisador'}
_MODELS={'qwen3:1.7b','qwen3:4b','qwen3:4b-instruct-2507-q4_K_M'}

def enabled():
    return os.environ.get('MAESTRO_PROGRESSO_173','1').strip().casefold() not in {'0','off','false','nao','não'}

def begin():
    if not enabled():return
    with _LOCK:
        if _STATE['estado']=='ativo':return
        _LOCAL.active=True
        _STATE.update(estado='ativo',etapas=('Supervisor',),modelo='',ultimo_modelo='',habilidade='',inicio=time.monotonic(),fim=0.)

def step(role,model=None):
    if not getattr(_LOCAL,'active',False) or role not in _ALLOWED:return
    with _LOCK:
        if _STATE['estado']!='ativo':return
        if not _STATE['etapas'] or _STATE['etapas'][-1]!=role:
            _STATE['etapas']=(_STATE['etapas']+(role,))[-24:]
            _STATE['modelo']=''
        if model is not None:
            _STATE['modelo']=model if model in _MODELS else ''
            if _STATE['modelo']:_STATE['ultimo_modelo']=_STATE['modelo']

def skill(key):
    if not getattr(_LOCAL,'active',False):return
    from maestro_habilidades_174 import CAT
    if key not in CAT:return
    with _LOCK:
        if _STATE['estado']=='ativo':_STATE['habilidade']=CAT[key][0]

def finish(state):
    if not getattr(_LOCAL,'active',False):return
    with _LOCK:
        _STATE.update(estado=state if state in {'concluída','revisar','cancelada','falha'} else 'falha',fim=time.monotonic(),modelo='')
        _LOCAL.active=False

def snapshot():
    with _LOCK:return dict(_STATE)

def display(s,now=None):
    if s['estado']=='ocioso':return 'Equipe 17.5 | aguardando tarefa elegível'
    elapsed=max(0,int((s['fim'] or (time.monotonic() if now is None else now))-s['inicio']))
    path=' > '.join(s['etapas']);model=' | Modelo: '+s['modelo'] if s['modelo'] else (' | Último modelo: '+s.get('ultimo_modelo','') if s.get('ultimo_modelo') else '')
    prefix='Equipe 17.5' if s['estado']=='ativo' else 'Última tarefa da equipe'
    rule=' | Habilidade: '+s['habilidade'] if s.get('habilidade') else ''
    return f"{prefix} | {s['estado']} | {elapsed}s{model}{rule}\n{path}"

def attach(root):
    """Tk somente na thread gráfica. Falha visual não impede abrir o chat."""
    if not enabled() or getattr(root,'_painel_173',None) is not None:return
    try:
        import tkinter as tk
        packed=root.pack_slaves()
        if not packed:return
        label=tk.Label(root,text=display(snapshot()),bg='#151515',fg='#d4b66c',font=('Segoe UI',11),wraplength=950,anchor='w',justify='left',padx=12,pady=8)
        label.pack(side='top',fill='x',before=packed[0]);root._painel_173=label
        def tick():
            try:
                width=root.winfo_width()
                opts={'text':display(snapshot())}
                if isinstance(width,int) and width>100:opts['wraplength']=max(80,width-24)
                label.configure(**opts)
                root.after(200,tick)
            except tk.TclError:pass
        root.after(200,tick)
    except Exception:
        # Não interfere em chat, áudio, cancelamento ou histórico.
        return

# Conferência adicional: somente print(f"{inteiro:.Nf}") e saída numérica explícita.
# AST é lida; nunca compila para executar, eval ou importa o código recebido.
def formatted_example(answer):
    if not isinstance(answer,str) or len(answer)>50000:return None
    blocks=re.findall(r'^```([^\n]*)\n(.*?)^```[ \t]*$',answer,re.M|re.S)
    if len(re.findall(r'^```',answer,re.M))!=4 or len(blocks)!=2 or blocks[0][0].strip().lower() not in {'python','py','python3'} or blocks[1][0].strip().lower() not in {'text','txt','output','plaintext'}:return None
    code=blocks[0][1];output=blocks[1][1].strip()
    if len(code)>300 or not re.fullmatch(r'-?\d{1,15}(?:\.\d{1,6})?',output):return None
    try:tree=ast.parse(code)
    except (SyntaxError,ValueError,RecursionError):return None
    if len(tree.body)!=1 or not isinstance(tree.body[0],ast.Expr):return None
    c=tree.body[0].value
    if not isinstance(c,ast.Call) or not isinstance(c.func,ast.Name) or c.func.id!='print' or c.keywords or len(c.args)!=1:return None
    f=c.args[0]
    if not isinstance(f,ast.JoinedStr) or len(f.values)!=1:return None
    x=f.values[0]
    if not isinstance(x,ast.FormattedValue) or x.conversion!=-1 or not isinstance(x.value,ast.Constant) or type(x.value.value) is not int or abs(x.value.value)>10**12:return None
    fmt=x.format_spec
    if not isinstance(fmt,ast.JoinedStr) or len(fmt.values)!=1 or not isinstance(fmt.values[0],ast.Constant):return None
    s=fmt.values[0].value
    if not isinstance(s,str) or not re.fullmatch(r'\.[0-6]f',s):return None
    expected=format(Decimal(x.value.value),s)
    return output==expected,expected
