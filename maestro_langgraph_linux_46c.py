from pathlib import Path
import hashlib,json,os,subprocess,fcntl,sqlite3,contextlib
R=Path(__file__).resolve().parent
G='Maestro_LangGraph_Linux_45B'; EXPECTED={'maestro_autorizacao.py': '02531750d109fd0c0215c8857dbc98d5cabf9a9270508d92eaf6bfe1860a703f', 'maestro_estado.py': '28f855e3aa12d4058a68da1d5fb2e4617b2b37841465dec753a7f6c30db532b5', 'maestro_auditoria.py': '84ac6f6bbc76e2338af714a3f0f54e20a5f301b50aa719f7953e225812ef92d8', 'maestro_retomada.py': '3a1b6a3339d042b90b56d3c4b9d9d9e0ffe1daf8e94a70dcc5fe930a8c4c6c0b', 'maestro_coordenador.py': 'a3fd2da844ebf634593532799671a5d7da732ed9733b08eb824ae6c8e882441b', 'teste.py': '14a5985a51d355af8b52703f55bfc61de9d9e8539c1be2524eacad79741fb5f0'}
WORKER=r"""
import sys,json,pathlib,sqlite3,contextlib,fcntl,os
r=pathlib.Path(sys.argv[1]); state=pathlib.Path(sys.argv[2]); sys.path[:0]=[str(r/'Maestro_LangGraph_Linux_45B'),str(r)]
from maestro_coordenador import Coordenador
from maestro_estado import EstadoSQLite
from maestro_auditoria import Auditoria
from ponte_langgraph_maestro import formatar
from maestro_autorizacao import preparar
req=json.loads(sys.stdin.read(16000))
# Only fixed trusted adapters may launch their own isolated workers.
with contextlib.redirect_stdout(sys.stderr), (state/'lock').open('a') as lock:
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    for n in ('estado.db','audit.db','lock'):
        p=state/n
        if p.is_symlink() or (p.exists() and (not p.is_file() or p.stat().st_nlink!=1)): raise RuntimeError('Estado inseguro')
    db=EstadoSQLite(state/'estado.db'); audit=Auditoria(state/'audit.db')
    def executar(t):
        tipo=t['tipo']
        if tipo=='historico':
            from maestro_langchain_linux_46a import transporte
        elif tipo=='documental':
            from maestro_langchain_linux_46b import transporte
        else: raise ValueError('Rota ainda indisponivel')
        return {'resposta':transporte(tipo,t['pergunta'],t['modo'])}
    # Recuperacao sob o lock exclusivo; somente mediante retomada explicita.
    if req.get('acao')=='retomar' and set(req)=={'acao','id','limite'} and __import__('re').fullmatch('[a-f0-9]{32}',str(req['id'])) and type(req['limite']) is int and 1<=req['limite']<=4:
        registro=db.obter(req['id'])
        if registro['situacao']=='executando':
            etapa=registro['etapa']
            if type(etapa) is not int or not 0<=etapa<len(registro['plano']) or len(registro['resultados'])!=etapa or any(t['tipo'] not in ('historico','documental') for t in registro['plano']): raise ValueError('Estado inconsistente')
            registro['situacao']='pausado'
            audit.registrar(dict(registro,situacao='recuperacao_solicitada'))
            db.salvar(registro)
    c=Coordenador(executar,db,audit)
    ac=req.get('acao')
    if ac=='listar' and set(req)=={'acao'}:
        with contextlib.closing(sqlite3.connect(state/'estado.db')) as con:
            rows=con.execute('SELECT dados FROM tarefas ORDER BY rowid DESC LIMIT 20').fetchall()
        out='Tarefas locais (4.6C)\n'+'\n'.join(x['tarefa_id']+' — '+x['situacao'] for x in (json.loads(row[0]) for row in rows))
    elif ac=='consultar' and set(req)=={'acao','tarefas','limite'}:
        preparar(req['tarefas'])
        if any(t['tipo'] not in ('historico','documental') for t in req['tarefas']): raise ValueError('Rota ainda indisponivel')
        out=formatar(c.consultar(req['tarefas'],req['limite'],True))
    elif ac=='retomar' and set(req)=={'acao','id','limite'}:
        out=formatar(c.retomar(req['id'],req['limite'],True))
    else: raise ValueError('Comando invalido')
print(json.dumps(out,ensure_ascii=True))
"""
def transporte(req,*,state=None):
    for n,h in EXPECTED.items():
        p=R/G/n
        if p.resolve()!=p or hashlib.sha256(p.read_bytes()).hexdigest()!=h: raise RuntimeError('Hash divergente')
    state=Path(state) if state is not None else R/'Maestro_Tarefas_Linux_46C'
    if state.resolve()!=state: raise RuntimeError('Estado redirecionado')
    state.mkdir(mode=0o700,exist_ok=True)
    if state.stat().st_uid!=os.getuid() or state.stat().st_mode & 0o077: raise RuntimeError('Permissoes inseguras')
    for n in ('lock','estado.db','audit.db'):
        p=state/n
        if p.is_symlink() or (p.exists() and (not p.is_file() or p.stat().st_nlink!=1)): raise RuntimeError('Estado inseguro')
    e=Path.home()/'Maestro_Ambiente_Linux/venv/bin/python'
    env={'HOME':str(Path.home()),'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','LANGSMITH_TRACING':'false','LANGCHAIN_TRACING_V2':'false'}
    p=subprocess.run([str(e),'-I','-B','-c',WORKER,str(R),str(state)],input=json.dumps(req),text=True,capture_output=True,env=env,cwd=R,timeout=1800)
    if p.returncode or len(p.stdout)>180000: raise RuntimeError('Worker LangGraph indisponivel')
    out=json.loads(p.stdout)
    if not isinstance(out,str) or not 1<=len(out)<=150000: raise ValueError('Resposta invalida')
    return out
