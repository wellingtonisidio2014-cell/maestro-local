"""8.0H: comandos explicitamente solicitados, somente consultas auditadas."""
import json, os, re, subprocess, sys, threading, hashlib, contextlib, types
from pathlib import Path
RAIZ=Path(__file__).resolve().parent
BASE=Path.home().resolve()/'Maestro_Ambientes'
MARCA='Tarefa local via LangGraph'
LOCK=threading.Lock()
AJUDA=('Use: Maestro, tarefa: projetos; histórico: PERGUNTA; documental: PERGUNTA; geral: PERGUNTA. '
       'De 1 a 4 consultas. Para pausar após uma etapa, use tarefa 1: ...; '
       'para listar, Maestro, tarefas; para continuar, Maestro, retomar: ID. Somente consultas.')

def interpretar(pergunta,modo):
    if not isinstance(pergunta,str):return None
    q=re.sub(r'^\s*maestro\s*[, :]\s*','',pergunta.strip(),flags=re.I)
    if not re.match(r'^/?(?:tarefa(?:s)?|retomar)(?:\s|:|$)',q,re.I):return None
    # Frases comuns como "tarefas de casa" não são comandos.
    if q.lower().lstrip('/')=='tarefas':return {'acao':'listar'}
    m=re.fullmatch(r'/?retomar\s*:\s*([a-f0-9]{32})',q,re.I)
    if m:return {'acao':'retomar','id':m[1].lower(),'limite':4}
    m=re.fullmatch(r'/?tarefa(?:\s+([1-4]))?\s*:\s*(.+)',q,re.I|re.S)
    if not m:
        if re.match(r'^/?(?:tarefa|retomar)\s*:',q,re.I) or q.startswith('/'):raise ValueError(AJUDA)
        return None
    if modo not in ('rapido','detalhado'):raise ValueError('Modo inválido.')
    ts=[]
    for item in m[2].split(';'):
        if item.strip().lower()=='projetos':ts.append({'tipo':'projetos','modo':modo});continue
        a=re.fullmatch(r'\s*(histórico|historico|documental|geral)\s*:\s*(.+?)\s*',item,re.I|re.S)
        if not a or not 1<=len(a[2].strip())<=300:raise ValueError(AJUDA)
        t=a[1].lower().replace('ó','o');ts.append({'tipo':t,'pergunta':a[2].strip(),'modo':modo})
    if not 1<=len(ts)<=4:raise ValueError(AJUDA)
    return {'acao':'consultar','tarefas':ts,'limite':int(m[1] or 4)}

def ambiente():
    from ponte_langchain_maestro import ambiente_limpo
    return ambiente_limpo()

def transporte(req):
    if os.environ.get("MAESTRO_LINUX_46C_ATIVO")=="1":
        from maestro_langgraph_linux_46c import transporte as linux_graph
        return linux_graph(req)
    exe=(Path.home() / "Maestro_Ambiente_Linux" / "venv" / "bin" / "python")
    if exe.resolve(strict=True)!=exe:raise RuntimeError('Ambiente redirecionado')
    with LOCK:
        p=subprocess.run([str(exe),'-I','-B','-X','utf8',str(Path(__file__).resolve()),'--worker'],input=json.dumps(req,ensure_ascii=False),encoding='utf8',stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=ambiente(),cwd=RAIZ,timeout=1800,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if p.returncode or len(p.stdout)>180000:raise RuntimeError('Worker indisponível')
    r=json.loads(p.stdout)
    if set(r)!={'resposta'} or not isinstance(r['resposta'],str) or not 1<=len(r['resposta'])<=150000:raise ValueError('Resposta inválida')
    return r['resposta']

def responder_langgraph(pergunta,modelo,modo,*,enviar=None):
    try:req=interpretar(pergunta,modo)
    except ValueError as e:return str(e)
    if req is None:return None
    if modelo!='qwen3:1.7b' or os.environ.get('MAESTRO_LANGGRAPH_ATIVO','1')=='0':return 'Rota LangGraph desativada ou modelo incompatível. Nenhuma tarefa iniciada.'
    try:return (enviar or transporte)(req)
    except Exception:return 'LangGraph indisponível ou tarefa interrompida. Não reinicie a mesma tarefa às cegas. Use Maestro, tarefas para consultar o estado; as consultas simples continuam disponíveis.'

def formatar(r):
    s=[MARCA, 'ID: '+r['tarefa_id'], 'Situação: '+r['situacao']+' | etapas: '+str(r['etapa'])+'/'+str(len(r['plano']))]
    for i,v in enumerate(r['resultados'],1):
        d=v['dados']; s.append(f'Etapa {i} — {v["tipo"]} ({v["estado"]})')
        if v['tipo']=='projetos':s.append('\n'.join(str(p['id'])+' — '+p['nome'] for p in d['projetos']) or 'Nenhum projeto.')
        else:
            if v['tipo']=='geral':s.append('Consulta geral, sem fontes verificadas.')
            if v['tipo'] in ('historico','documental') and d.get('fontes') and not d.get('ordem_qwen'):s.append('Ordenação alternativa; fontes verificadas.')
            s.append(d['resposta'])
    if r['situacao']=='pausado':s.append('Para continuar: Maestro, retomar: '+r['tarefa_id'])
    if r['situacao']=='falha':s.append('Tarefa interrompida por falha. Etapas restantes não executadas.')
    return '\n\n'.join(s)

def conferir_arquivos(base):
    for n,h in HASHES.items():
        p=base/n
        if p.resolve(strict=True)!=p or hashlib.sha256(p.read_bytes()).hexdigest()!=h:raise RuntimeError('Módulo divergente: '+n)

def executar(req,root,base,estado,audit):
    # O chamador de produção fornece caminhos fixos. Testes usam bancos temporários.
    import importlib.metadata as md
    if md.version('langgraph')!='1.2.24' or md.version('langchain-core')!='1.8.4' or Path(sys.prefix).resolve()!=base/'langgraph_env':raise RuntimeError('Ambiente incompatível')
    conferir_arquivos(base)
    sys.path[:0]=[str(base/n) for n in ('langgraph_auditoria_80G','langgraph_retomada_80E','langgraph_estado_80D','langgraph_coordenador_80C')]
    from maestro_auditoria import Auditoria, CoordenadorAuditado
    from maestro_estado import EstadoSQLite
    from maestro_coordenador import executor_integracao, preparar
    db=EstadoSQLite(estado); a=Auditoria(audit)
    ac=req.get('acao')
    if ac=='listar' and set(req)=={'acao'}:
        rows=[]
        with a.conexao(False) as c: ids={r[0] for r in c.execute('SELECT id FROM tarefas')}
        for x in db.listar():
            if x['id'] in ids:rows.append(x['id']+' — '+x['estado'])
            if len(rows)==20:break
        return MARCA+' — últimas tarefas\n'+('\n'.join(rows) or 'Nenhuma tarefa auditada.')
    if ac=='consultar' and set(req)=={'acao','tarefas','limite'}:preparar(req['tarefas'])
    elif ac=='retomar' and set(req)=={'acao','id','limite'}:a.exigir(req['id'])
    else:raise ValueError('Comando inválido')
    if type(req['limite'])!=int or not 1<=req['limite']<=4:raise ValueError('Limite inválido')
    p=base/'langchain_qwen_70F'/'maestro_qwen.py';raw=p.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=HASHES['langchain_qwen_70F/maestro_qwen.py']:raise RuntimeError('Adaptador mudou')
    m=types.ModuleType('_qwen_80h');m.__file__=str(p);exec(compile(raw,str(p),'exec'),m.__dict__)
    x=m.Integracao(root,base/'langchain_ferramentas_70C',base/'langchain_historico_70D',base/'langchain_documental_70E')
    c=CoordenadorAuditado(executor_integracao(x),db,a)
    r=c.consultar(req['tarefas'],req['limite']) if ac=='consultar' else c.retomar(req['id'],req['limite'])
    return formatar(r)

def worker():
    sys.path.insert(0,str(RAIZ))
    from ponte_langchain_maestro import rede
    sys.addaudithook(rede)
    req=json.loads(sys.stdin.read(16000))
    with contextlib.redirect_stdout(sys.stderr):
        texto=executar(req,RAIZ,BASE,BASE/'langgraph_estado_80D'/'maestro_tarefas.sqlite3',BASE/'langgraph_auditoria_80G'/'maestro_auditoria.sqlite3')
    print(json.dumps({'resposta':texto},ensure_ascii=True),flush=True)

HASHES={'langchain_ferramentas_70C/maestro_ferramentas.py': '22ddb0e3631de48af00c184524821cf0ad2a4592f7e5aed7203712c4bb80a75a', 'langchain_historico_70D/maestro_historico.py': '0f3b934b5195e07ff900373ffdce5ec961323d0067c0dacb7b1dfd81649de02f', 'langchain_documental_70E/maestro_documental.py': '030f44079f92376dba78199f055e8b6576b2ead6d0993bfe1f418de698c94147', 'langchain_qwen_70F/maestro_qwen.py': '9e1294434dd7581f10f5fcf053e77921d1833b5da0781dc5bc0f5d8daceeafae', 'langgraph_coordenador_80C/maestro_coordenador.py': '9f4006a6768d3ad1ce10469884cb99f7082df3dd9e6c227f60165893b8313e3e', 'langgraph_estado_80D/maestro_estado.py': '7cb9168538802dc4590ed3fab072613a5fe0c8337e168f91ccb714bc4867611e', 'langgraph_retomada_80E/maestro_retomada.py': '3f4af3aa7a4381142dc6099c1dee1c0fe104a4a50669ef8c8bc5e0a8582919de', 'langgraph_autorizacao_80F/maestro_autorizacao.py': '1bf5807596825b2fd3310cab8be961ed98e1db6cd8854f0c55e9110d6badd957', 'langgraph_auditoria_80G/maestro_auditoria.py': '61ad5739ab39699acd417a80d7545e7f45bd8b6f82ee8115b2d26ef7436eb934'}

if __name__=='__main__':
    if sys.argv[1:]!=['--worker']:sys.exit(2)
    try:worker()
    except Exception as e:print(type(e).__name__,file=sys.stderr);sys.exit(1)
