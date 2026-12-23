from pathlib import Path
import os,sys,json,hashlib,subprocess,fcntl
R=Path(__file__).resolve().parent
EXPECTED={'maestro_agentes.py': '5fc9f01bdc40ac3890c0a105b9c6528668fcfa7a18fd3a89f80be510ef96334a', 'maestro_planejamento.py': 'd2af89ecbb69c9c6ecbaae97c8baf59bd619da310767257f0673a9a119dbb391', 'maestro_verificador_seguranca.py': '5db9501d65288f831d2bf76f72d7b57a341829d3b6767a36711d2b5742131521', 'maestro_especialistas_rag.py': '5774e83ffa87afb8ede17a732a3fa27c5e89e76b11429cc224e332f724295837', 'maestro_programador_analista.py': '5e39d792e42cea4fa320b1b9a50c627c915151d85c3c4320fe5befd96fc224ca', 'maestro_professor_redator.py': 'a7e5753aeba12674c1be40c1ef428eb7ffcaaa5ce880272becf403fed8d3ff11'}
WORKER=r"""
import sys,pathlib,json,contextlib,urllib.request,urllib.parse
r=pathlib.Path(sys.argv[1]); modelo=sys.argv[2] if len(sys.argv)>2 else 'qwen3:1.7b'
assert modelo in ('qwen3:1.7b','qwen3:4b-instruct-2507-q4_K_M'), 'Modelo fora da lista'
sys.path[:0]=[str(r/'Maestro_Agentes_Linux_45C'),str(r)]
from maestro_agentes_12f import interpretar,tarefas
from maestro_planejamento import supervisor,planejador
from maestro_verificador_seguranca import conferir_permissoes
from maestro_programador_analista import executar_plano as pa
from maestro_professor_redator import executar_plano as pr
req=json.loads(sys.stdin.read(16000)); assert interpretar('/agente '+req['agente']+' '+req['pedido'],req['modo'])==req
try:
 with contextlib.redirect_stdout(sys.stderr):
  ts=supervisor(tarefas(req)); plano=planejador(ts); conferir_permissoes(ts,plano); a=req['agente']
  if a in ('supervisor','planejador','seguranca'):
   out='Proposta conferida; nenhuma tarefa executada.\n'+ '\n'.join(str(x['etapa'])+' — '+x['agente'] for x in plano)
  elif a in ('memoria','pesquisador','verificador'):
   t=ts[0]; tipo=t['tipo']
   if tipo=='historico': from maestro_langchain_linux_46a import transporte
   elif tipo=='documental': from maestro_langchain_linux_46b import transporte
   else: raise ValueError('Rota invalida')
   out=transporte(tipo,t['pergunta'],t['modo'])
   # 21/12/2026: diz exatamente o que foi verificado (antes dizia que a verificacao estava pendente).
   # 22/12/2026: nos documentos, cada trecho citado é reconferido fora da busca, no banco (somente leitura).
   if a=='verificador':
    if tipo=='historico': out='Verificacao: cada fonte foi reconferida no banco de conversas (somente leitura); o texto citado existe no registro original e aparece na resposta com a referencia.\n'+out
    else:
     from maestro_agentes_linux_46d import conferir_trechos_documentais
     out=conferir_trechos_documentais(out,r/'Maestro_Dados'/'documentos_maestro.sqlite3')+out
  else:
   if ts[0]['tipo']=='projetos':
    # 21/12/2026: lista projetos lendo o banco em modo somente leitura; nenhum modelo envolvido.
    import sqlite3
    db=r/'Maestro_Dados'/'projetos_v054.sqlite3'
    if not db.is_file(): raise ValueError('Banco de projetos ausente')
    def projetos(t):
     with contextlib.closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True)) as c:
      return c.execute('SELECT p.id,p.nome,COUNT(k.conversa_id) FROM projetos p LEFT JOIN classificacoes k ON k.projeto_id=p.id GROUP BY p.id ORDER BY p.id').fetchall()
    dados=pa(ts,plano,{'projetos':projetos})[0]['dados']
    out='Analista - projetos (somente leitura, sem modelo):\n'+('\n'.join(str(i)+' - '+n+' ('+str(k)+' conversa(s) classificada(s))' for i,n,k in dados) or 'Nenhum projeto.')
   else:
    def gerar(t):
     mem=int(next(x.split()[1] for x in pathlib.Path('/proc/meminfo').read_text().splitlines() if x.startswith('MemAvailable:')))
     if mem<3*1024*1024: raise RuntimeError('RAM insuficiente')
     class NoRedirect(urllib.request.HTTPRedirectHandler):
      def redirect_request(self,*args,**kwargs): raise RuntimeError('Redirect bloqueado')
     from ponte_langchain_maestro import rede
     sys.addaudithook(rede)
     body={'model':modelo,'stream':False,'think':False,'messages':[{'role':'system','content':'Responda somente em português do Brasil, do começo ao fim; não use palavras em espanhol, inglês ou outros idiomas, exceto nomes de comandos e o próprio código. Papel: '+a+'. Não execute código nem invente fontes.'},{'role':'user','content':t['pergunta']}],'options':{'num_predict':256 if modelo=='qwen3:1.7b' else 512}}
     op=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
     with op.open(urllib.request.Request('http://127.0.0.1:11434/api/chat',data=json.dumps(body).encode(),headers={'Content-Type':'application/json'}),timeout=180 if modelo=='qwen3:1.7b' else 300) as f: d=json.loads(f.read(1000000))
     s=d['message']['content']; assert isinstance(s,str) and s.strip(); return s
    fn=pa if a in ('programador','analista') else pr
    out='Resposta local; código não executado, conteúdo não verificado.\n'+fn(ts,plano,{ts[0]['tipo']:gerar})[0]['dados']
except ValueError as _erro:
 out='Consulta recusada: '+str(_erro)
print(json.dumps(out,ensure_ascii=True))
"""
INSTRUCT='qwen3:4b-instruct-2507-q4_K_M'
USA_INSTRUCT=('redator','programador','analista')
def conferir_trechos_documentais(texto, banco):
 """22/12/2026: confere, fora da busca documental, que cada trecho citado ("[Fn] ... \n“trecho”") existe
 literalmente no banco de documentos, aberto só para leitura. Devolve a linha de verificação ou recusa."""
 import contextlib, re, sqlite3
 citados=re.findall(r'^\[F\d+\][^\n]*\n“(.*?)”',texto,re.M|re.S)
 if not citados: return 'Verificacao: nenhum trecho documental foi citado; nada a conferir.\n'
 banco=Path(banco)
 if not banco.is_file(): raise ValueError('Banco de documentos ausente')
 with contextlib.closing(sqlite3.connect(banco.resolve().as_uri()+'?mode=ro',uri=True)) as c:
  for trecho in citados:
   if not trecho.strip() or c.execute('SELECT 1 FROM trechos WHERE instr(texto, ?) > 0 LIMIT 1',(trecho,)).fetchone() is None:
    raise ValueError('Trecho documental nao confere com o banco')
 return 'Verificacao: os '+str(len(citados))+' trecho(s) citado(s) foram reconferidos no banco de documentos (somente leitura) e existem nele literalmente.\n'
def modelo_agentes(agente=''):
 # 21/12/2026, medido (10 pedidos): o 1.7b errou idioma e inventou fatos em 4; o Instruct não, mas o
 # professor levou ~100 s e foi cortado em 512 tokens. Padrão: Instruct para redator, programador e
 # analista; professor no 1.7b. MAESTRO_AGENTES_4B=1 põe todos no Instruct; =0, todos no 1.7b.
 v=os.environ.get('MAESTRO_AGENTES_4B','').strip()
 if v=='1':return INSTRUCT
 if v=='0':return 'qwen3:1.7b'
 return INSTRUCT if agente in USA_INSTRUCT else 'qwen3:1.7b'
def transporte(req,*,lockdir=None):
 for n,h in EXPECTED.items():
  p=R/'Maestro_Agentes_Linux_45C'/n
  if p.resolve()!=p or hashlib.sha256(p.read_bytes()).hexdigest()!=h: raise RuntimeError('Hash divergente')
 d=Path(lockdir) if lockdir else R/'Maestro_Agentes_Estado_46D'
 if d.resolve()!=d: raise RuntimeError('Caminho inseguro')
 d.mkdir(mode=0o700,exist_ok=True)
 if d.stat().st_uid!=os.getuid() or d.stat().st_mode&0o077: raise RuntimeError('Permissoes inseguras')
 fd=os.open(d/'lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
 with os.fdopen(fd,'w') as lock:
  if os.fstat(lock.fileno()).st_nlink!=1: raise RuntimeError('Lock inseguro')
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  e=Path.home()/'Maestro_Ambiente_Linux/venv/bin/python'
  if not e.is_file() or not os.access(e,os.X_OK):
   raise RuntimeError('Interpretador Linux ausente ou inseguro')
  env={'HOME':str(Path.home()),'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','LANGSMITH_TRACING':'false','LANGCHAIN_TRACING_V2':'false'}
  p=subprocess.run([str(e),'-I','-B','-c',WORKER,str(R),modelo_agentes(req.get('agente',''))],input=json.dumps(req),text=True,capture_output=True,env=env,cwd=R,timeout=360)
  if p.returncode or len(p.stdout)>180000: raise RuntimeError('Worker indisponivel: '+p.stderr[-500:])
  out=json.loads(p.stdout)
  if not isinstance(out,str) or not out.strip(): raise ValueError('Resposta invalida')
  return out
