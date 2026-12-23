"""7.0H: ponte local, subprocesso isolado para consultas com evidencias."""
from pathlib import Path
import hashlib, json, logging, os, subprocess, sys, threading

RAIZ=Path(__file__).resolve().parent
AMBIENTES=Path.home().resolve()/'Maestro_Ambientes'
ADAPTADORES={
 'langchain_ferramentas_70C/maestro_ferramentas.py':'22ddb0e3631de48af00c184524821cf0ad2a4592f7e5aed7203712c4bb80a75a',
 'langchain_historico_70D/maestro_historico.py':'0f3b934b5195e07ff900373ffdce5ec961323d0067c0dacb7b1dfd81649de02f',
 'langchain_documental_70E/maestro_documental.py':'030f44079f92376dba78199f055e8b6576b2ead6d0993bfe1f418de698c94147',
 'langchain_qwen_70F/maestro_qwen.py':'9e1294434dd7581f10f5fcf053e77921d1833b5da0781dc5bc0f5d8daceeafae'}
LOCK=threading.Lock()
MARCA='Consulta local via LangChain — '

def conferir_adaptadores():
    for n,h in ADAPTADORES.items():
        p=AMBIENTES/n
        if p.resolve(strict=True)!=p or hashlib.sha256(p.read_bytes()).hexdigest()!=h:
            raise RuntimeError('Adaptador divergente: '+n)

def ambiente_limpo():
    e={k:v for k,v in os.environ.items() if not k.upper().startswith(('PYTHON','LANGCHAIN_','LANGSMITH_','PIP_','UV_')) and k.upper() not in {'VIRTUAL_ENV','OPENAI_API_KEY','ANTHROPIC_API_KEY','GOOGLE_API_KEY','GROQ_API_KEY'}}
    e.update(LANGSMITH_TRACING='false',LANGCHAIN_TRACING='false',LANGCHAIN_TRACING_V2='false',LANGSMITH_OTEL_ENABLED='false',LANGSMITH_API_KEY='',LANGCHAIN_API_KEY='')
    return e

def rota(pergunta,modelo,modo):
    if modelo!='qwen3:1.7b' or modo not in ('rapido','detalhado') or not isinstance(pergunta,str):return None
    from ponte_documental_maestro import consulta_documental
    from ponte_memoria_maestro import rota_historica_57a
    q=consulta_documental(pergunta)
    if q is not None:return ('documental',q) if 2<=len(q)<=300 else None
    if 1<=len(pergunta.strip())<=300 and rota_historica_57a(pergunta):return 'historico',pergunta
    return None

def transporte(tipo,q,modo):
    if tipo=="historico" and os.environ.get("MAESTRO_LINUX_46A_ATIVO")=="1":
        from maestro_langchain_linux_46a import transporte as linux_transporte
        return linux_transporte(tipo,q,modo)
    if tipo=="documental" and os.environ.get("MAESTRO_LINUX_46B_ATIVO")=="1":
        from maestro_langchain_linux_46b import transporte as linux_documental
        return linux_documental(tipo,q,modo)
    exe=(Path.home() / "Maestro_Ambiente_Linux" / "venv" / "bin" / "python")
    if exe.resolve(strict=True)!=exe:raise RuntimeError('Ambiente redirecionado')
    with LOCK:
        p=subprocess.run([str(exe),'-I','-B','-X','utf8',str(Path(__file__).resolve()),'--worker'],input=json.dumps({'tipo':tipo,'pergunta':q,'modo':modo},ensure_ascii=False),encoding='utf8',errors='strict',stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=ambiente_limpo(),cwd=RAIZ,timeout=360,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if p.returncode or len(p.stdout)>100000:raise RuntimeError('Worker indisponivel')
    r=json.loads(p.stdout)
    if set(r)!={'ok','resposta','tipo'} or r['ok'] is not True or r['tipo']!=tipo or not isinstance(r['resposta'],str) or not 1<=len(r['resposta'])<=30000:raise RuntimeError('Retorno invalido')
    return r['resposta']

def responder_langchain(pergunta,modelo,modo,*,enviar=None):
    """None significa que o fluxo original deve continuar; nunca grava no banco."""
    try:
        if os.environ.get('MAESTRO_LANGCHAIN_ATIVO','1')=='0':return None
        r=rota(pergunta,modelo,modo)
        if r is None:return None
        texto=(enviar or transporte)(*r,modo)
        if not isinstance(texto,str) or not texto.strip():raise ValueError('Resposta vazia')
        return MARCA+('documentos' if r[0]=='documental' else 'memória histórica')+'\n\n'+texto
    except Exception as e:
        logging.getLogger(__name__).warning('LangChain indisponivel (%s); fluxo original preservado.',type(e).__name__)
        return None

def rede(evento,args):
    if evento in {'subprocess.Popen','os.system','socket.sendto'}:raise RuntimeError('Processo/rede bloqueado')
    if evento in {'socket.connect','socket.connect_ex'}:
        a=args[1]
        if not isinstance(a,tuple) or a[:2]!=('127.0.0.1',11434):raise RuntimeError('Somente Ollama local')
    if evento=='socket.getaddrinfo' and (args[0]!='127.0.0.1' or str(args[1])!='11434'):raise RuntimeError('DNS externo bloqueado')
    if evento in {'socket.gethostbyname','socket.gethostbyaddr'}:raise RuntimeError('DNS bloqueado')

def worker():
    import contextlib, importlib.metadata as md, types
    # Isolamento do processo: somente o endpoint local do Ollama; nao e sandbox geral.
    sys.addaudithook(rede)
    if md.version('langchain-core')!='1.8.4' or Path(sys.prefix).resolve()!=AMBIENTES/'langchain_env':raise RuntimeError('Venv incompativel')
    conferir_adaptadores()
    raw=sys.stdin.read(16000)
    d=json.loads(raw)
    if set(d)!={'tipo','pergunta','modo'} or d['tipo'] not in ('historico','documental') or d['modo'] not in ('rapido','detalhado') or not isinstance(d['pergunta'],str) or not 1<=len(d['pergunta'].strip())<=300:raise ValueError('Entrada invalida')
    p=AMBIENTES/'langchain_qwen_70F'/'maestro_qwen.py';data=p.read_bytes()
    if hashlib.sha256(data).hexdigest()!=ADAPTADORES['langchain_qwen_70F/maestro_qwen.py']:raise RuntimeError('Adaptador mudou')
    q=types.ModuleType('_maestro_qwen_70h');q.__file__=str(p)
    with contextlib.redirect_stdout(sys.stderr):
        exec(compile(data,str(p),'exec'),q.__dict__)
        x=q.Integracao(RAIZ,AMBIENTES/'langchain_ferramentas_70C',AMBIENTES/'langchain_historico_70D',AMBIENTES/'langchain_documental_70E')
        r=x.cadeia(d['tipo']).invoke({'pergunta':d['pergunta'],'modo':d['modo'],'busca':'hibrida'})
        fs=r['fontes'];refs=[f['referencia'] for f in fs];texto=r['resposta']
        if sorted(refs)!=sorted(r['ordem']) or any(f['texto'] not in texto or '['+f['referencia']+']' not in texto for f in fs):raise RuntimeError('Conferencia final falhou')
        if fs and not r['ordem_qwen']:texto='Ordenação pelo modelo indisponível ou inválida; exibindo fontes verificadas.\n\n'+texto
    print(json.dumps({'ok':True,'resposta':texto,'tipo':d['tipo']},ensure_ascii=True),flush=True)

if __name__=='__main__':
    if sys.argv[1:]!=['--worker']:sys.exit(2)
    try:worker()
    except Exception as e:
        print(type(e).__name__,file=sys.stderr);sys.exit(1)
