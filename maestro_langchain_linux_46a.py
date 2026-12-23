from pathlib import Path
import contextlib, hashlib, json, os, shutil, subprocess, sys, tempfile, threading
R=Path(__file__).resolve().parent
D='Maestro_LangChain_Linux_45A'
LOCK=threading.Lock()
EXPECTED={'maestro_ferramentas.py': 'bcbde3fc9b877e0bdd7ce7a1b28dffa5e8017905394cb681007bb5205abbf010', 'maestro_historico.py': 'a8d85ba16b3cd585ae41412808885bbffe8d1198ee110e8ed69a95cf87637e06', 'maestro_documental.py': 'f61e552701fad53a382a3c2748f92a1e3b8ab4cfdcc3f7f76ee5269fe731125d', 'maestro_qwen.py': '7ad81434b0b338b3da9c119599e431c9725bf766cdb30fd55de5317f735f5f77'}
WORKER=r"""
import sys,json,pathlib,contextlib,sqlite3
r=pathlib.Path(sys.argv[1]); sys.path[:0]=[str(r/'Maestro_LangChain_Linux_45A'),str(r)]
def guard(event,args):
    if event in ('subprocess.Popen','os.system','socket.sendto'): raise RuntimeError('Operacao bloqueada')
    if event=='socket.connect' and args[1]!=('127.0.0.1',11434): raise RuntimeError('Rede externa bloqueada')
    if event=='socket.getaddrinfo' and (args[0]!='127.0.0.1' or str(args[1])!='11434'): raise RuntimeError('DNS bloqueado')
    if event in ('socket.gethostbyname','socket.gethostbyaddr'): raise RuntimeError('DNS bloqueado')
sys.addaudithook(guard)
d=json.loads(sys.stdin.read(16000)); tipo=d.pop('tipo')
with contextlib.redirect_stdout(sys.stderr):
    from maestro_qwen import cadeia
    out=cadeia(tipo).invoke(d)
    if tipo=='historico':
        from ponte_memoria_maestro import recuperar_contexto
        fs=json.loads(recuperar_contexto(d['pergunta']))['fontes_historicas_nao_confiaveis']
        if not fs: raise ValueError('Sem fontes')
        with sqlite3.connect((r/'Maestro_Dados/conversas_importadas.sqlite3').as_uri()+'?mode=ro',uri=True) as c:
            for f in fs:
                row=c.execute('SELECT texto FROM mensagens WHERE chave=?',(f['mensagem_id'],)).fetchone()
                if not row or f['texto'][:850] not in row[0] or f['texto'] not in out or '['+f['referencia']+']' not in out: raise ValueError('Fonte divergente')
    else:
        from ponte_documental_maestro import responder_documentos
        # A ponte documental original verifica as fontes; nao duplicar a geracao.
        # Rota documental permanece no fluxo original nesta fase.
        raise ValueError('Rota documental nao ativada')
print(json.dumps(out,ensure_ascii=True))
"""
def transporte(tipo,q,modo):
    if tipo!='historico': raise ValueError('Rota ainda nao ativada')
    if not isinstance(q,str) or not 2<=len(q.strip())<=300 or modo not in ('rapido','detalhado'): raise ValueError('Entrada invalida')
    e=Path.home()/'Maestro_Ambiente_Linux/venv/bin/python'
    if not e.is_file() or not (e.parent.parent/'pyvenv.cfg').is_file(): raise RuntimeError('Ambiente ausente')
    with LOCK, tempfile.TemporaryDirectory(prefix='maestro46a-') as t:
        dest=Path(t)
        for folder in (D,'Maestro_Dados','Maestro_Memory_v058_Integrado'): (dest/folder).mkdir()
        def copy(rel,expected=None):
            p=R/rel
            if p.resolve()!=p or not p.is_file(): raise RuntimeError('Arquivo inseguro')
            data=p.read_bytes()
            if expected and hashlib.sha256(data).hexdigest()!=expected: raise RuntimeError('Hash divergente')
            (dest/rel).write_bytes(data)
        for n,h in EXPECTED.items(): copy(D+'/'+n,h)
        copy('ponte_memoria_maestro.py')
        for n in ('maestro_memory_v051.py','maestro_memory_v054.py','maestro_memory_v055.py','maestro_memory_v056.py','maestro_memory_v057.py'):
            copy('Maestro_Memory_v058_Integrado/'+n)

        import sqlite3
        def copy_db(rel):
            p=R/rel
            if p.resolve()!=p or not p.is_file(): raise RuntimeError('Banco inseguro: '+rel)
            alvo=dest/rel
            with contextlib.closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)) as src, contextlib.closing(sqlite3.connect(alvo)) as dst:
                src.backup(dst)

        for rel in (
            'Maestro_Dados/conversas_importadas.sqlite3',
            'Maestro_Dados/indice_semantico.sqlite3',
            'Maestro_Dados/projetos_v054.sqlite3',
        ):
            copy_db(rel)
        env={'HOME':str(Path.home()),'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','LANGSMITH_TRACING':'false','LANGCHAIN_TRACING_V2':'false','MAESTRO_RAG_ATIVO':'1'}
        p=subprocess.run([str(e),'-I','-B','-c',WORKER,str(dest)],input=json.dumps(dict(tipo=tipo,pergunta=q,modo=modo,busca='hibrida')),text=True,capture_output=True,env=env,cwd=dest,timeout=360)
        if p.returncode or len(p.stdout)>100000: raise RuntimeError('Worker indisponivel')
        out=json.loads(p.stdout)
        if not isinstance(out,str) or not 1<=len(out)<=30000: raise RuntimeError('Resposta invalida')
        return out
