from pathlib import Path
import hashlib,json,sqlite3,contextlib,tempfile,subprocess,threading
R=Path(__file__).resolve().parent
D='Maestro_LangChain_Linux_45A'; EXPECTED={'maestro_ferramentas.py': 'bcbde3fc9b877e0bdd7ce7a1b28dffa5e8017905394cb681007bb5205abbf010', 'maestro_historico.py': 'a8d85ba16b3cd585ae41412808885bbffe8d1198ee110e8ed69a95cf87637e06', 'maestro_documental.py': 'f61e552701fad53a382a3c2748f92a1e3b8ab4cfdcc3f7f76ee5269fe731125d', 'maestro_qwen.py': '7ad81434b0b338b3da9c119599e431c9725bf766cdb30fd55de5317f735f5f77'}; LOCK=threading.Lock()
WORKER=r"""
import sys,json,pathlib,contextlib,re
r=pathlib.Path(sys.argv[1]); sys.path[:0]=[str(r/'Maestro_LangChain_Linux_45A'),str(r)]
def guard(event,args):
    if event in ('subprocess.Popen','os.system','socket.sendto','socket.gethostbyname','socket.gethostbyaddr'): raise RuntimeError('Operacao bloqueada')
    if event in ('socket.connect','socket.connect_ex') and args[1]!=('127.0.0.1',11434): raise RuntimeError('Rede bloqueada')
    if event=='socket.getaddrinfo' and (args[0]!='127.0.0.1' or str(args[1])!='11434'): raise RuntimeError('DNS bloqueado')
sys.addaudithook(guard)
d=json.loads(sys.stdin.read(16000)); meta={}
with contextlib.redirect_stdout(sys.stderr):
    import ponte_documental_maestro as doc
    original=doc.responder_documentos
    def checked(q,modelo,modo): return original(q,modelo,modo,metadados=meta)
    doc.responder_documentos=checked
    from maestro_qwen import cadeia
    out=cadeia('documental').invoke(d)
    if not isinstance(out,str) or not out.strip(): raise ValueError('Resposta invalida')
    if meta.get('exibidas',0)!=len(re.findall(r'^\[F\d+\]',out,re.M)): raise ValueError('Contagem de fontes divergente')
print(json.dumps({'texto':out,'meta':meta},ensure_ascii=True))
"""
def transporte(tipo,q,modo,*,diagnostico=False):
    if tipo!='documental' or not isinstance(q,str) or not 2<=len(q.strip())<=300 or modo not in ('rapido','detalhado'): raise ValueError('Entrada invalida')
    e=Path.home()/'Maestro_Ambiente_Linux/venv/bin/python'
    if not e.is_file() or not (e.parent.parent/'pyvenv.cfg').is_file(): raise RuntimeError('Ambiente ausente')
    with LOCK,tempfile.TemporaryDirectory(prefix='maestro46b-') as tmp:
        t=Path(tmp)
        for folder in (D,'Maestro_Dados','Maestro_Biblioteca_Documental'): (t/folder).mkdir()
        def copy(rel,h=None):
            p=R/rel
            if p.resolve()!=p or not p.is_file(): raise RuntimeError('Arquivo inseguro')
            b=p.read_bytes()
            if h and hashlib.sha256(b).hexdigest()!=h: raise RuntimeError('Hash divergente')
            (t/rel).write_bytes(b)
        for n,h in EXPECTED.items(): copy(D+'/'+n,h)
        copy('ponte_documental_maestro.py')
        for p in (R/'Maestro_Biblioteca_Documental').glob('*.py'): copy(str(p.relative_to(R)))
        for n in ('documentos_maestro.sqlite3','vetores_documentos_maestro.sqlite3'):
            p=R/'Maestro_Dados'/n
            if p.resolve()!=p or not p.is_file(): raise RuntimeError('Banco inseguro')
            with contextlib.closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)) as s,contextlib.closing(sqlite3.connect(t/'Maestro_Dados'/n)) as dst: s.backup(dst)
        env={'HOME':str(Path.home()),'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','LANGSMITH_TRACING':'false','LANGCHAIN_TRACING_V2':'false','MAESTRO_RAG_ATIVO':'1'}
        p=subprocess.run([str(e),'-I','-B','-c',WORKER,str(t)],input=json.dumps(dict(pergunta=q,modo=modo,busca='hibrida')),text=True,capture_output=True,env=env,cwd=t,timeout=360)
        if p.returncode or len(p.stdout)>100000: raise RuntimeError('Worker documental indisponivel')
        out=json.loads(p.stdout)
        if not isinstance(out['texto'],str) or not 1<=len(out['texto'])<=30000: raise ValueError('Resposta invalida')
        return out if diagnostico else out['texto']
