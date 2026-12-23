"""6.0E: vetores de documentos, separados do indice historico. Somente Ollama local."""
from pathlib import Path
from contextlib import closing
from hashlib import sha256
from dataclasses import dataclass
import sqlite3, math, struct, json, urllib.request, uuid
from datetime import datetime
from indexador_documentos_fase4b import verificar_indice_existente
from busca_documentos_fase4b import consulta_fts_segura, FonteEncontrada

NOME_VETORES='vetores_documentos_maestro.sqlite3'
MODELO='embeddinggemma:latest'
DIM=768
MAX_TRECHOS=20000
LIMIAR=0.35 # documental, independente da configuracao historica
ESQUEMA='''CREATE TABLE controle(chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
INSERT INTO controle VALUES('identificacao','MAESTRO_DOCUMENTOS_60E_V1');
CREATE TABLE vetores(caminho TEXT NOT NULL, ordem INTEGER NOT NULL, hash_texto TEXT NOT NULL, modelo TEXT NOT NULL, digest TEXT NOT NULL, vetor BLOB NOT NULL, PRIMARY KEY(caminho,ordem));'''
class SemRedirecionar(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): raise RuntimeError('Redirecionamento Ollama recusado.')

def _http(endpoint, dados=None):
    if endpoint not in ('/api/tags','/api/embed'): raise ValueError('Endpoint invalido')
    req=urllib.request.Request('http://127.0.0.1:11434'+endpoint,data=None if dados is None else json.dumps(dados).encode('utf8'),headers={'Content-Type':'application/json'})
    op=urllib.request.build_opener(urllib.request.ProxyHandler({}),SemRedirecionar())
    with op.open(req,timeout=180) as r:
        raw=r.read(8*1024*1024+1)
        if len(raw)>8*1024*1024: raise ValueError('Resposta excessiva')
        return json.loads(raw)

def digest_modelo():
    for m in _http('/api/tags').get('models',[]):
        if m.get('name')==MODELO or m.get('model')==MODELO:
            d=m.get('digest')
            if isinstance(d,str) and d:return d
    raise RuntimeError('EmbeddingGemma local nao encontrado. Nenhum download automatico.')

def embeddings(textos):
    if not 1<=len(textos)<=2:raise ValueError('Lote invalido')
    r=_http('/api/embed',{'model':MODELO,'input':textos,'truncate':False})
    vs=r.get('embeddings')
    if not isinstance(vs,list) or len(vs)!=len(textos):raise ValueError('Resposta de embeddings invalida')
    return vs

def normal(v):
    if len(v)!=DIM or any(type(x) not in (int,float) or not math.isfinite(x) for x in v):raise ValueError('Vetor invalido ou dimensao diferente de 768')
    n=math.sqrt(sum(x*x for x in v))
    if not math.isfinite(n) or n<=0:raise ValueError('Norma invalida')
    return tuple(x/n for x in v)

def pack(v):return struct.pack('<768f',*normal(v))
def unpack(b):
    if len(b)!=DIM*4:raise ValueError('Vetor armazenado invalido')
    return normal(struct.unpack('<768f',b))

def caminho_vetores(banco):return verificar_indice_existente(banco).parent/NOME_VETORES

def abrir_vetores(banco, escrita=False):
    p=caminho_vetores(banco)
    if p.is_symlink() or not p.is_file():raise RuntimeError('Indice vetorial documental ausente ou invalido')
    c=sqlite3.connect(p.as_uri()+('?mode=rw' if escrita else '?mode=ro'),uri=True,timeout=20)
    try:
        if c.execute("SELECT valor FROM controle WHERE chave='identificacao'").fetchone()!=('MAESTRO_DOCUMENTOS_60E_V1',):raise RuntimeError('Banco vetorial desconhecido')
        return c
    except BaseException:c.close();raise

def registros(banco):
    b=verificar_indice_existente(banco)
    with closing(sqlite3.connect(b.as_uri()+'?mode=ro',uri=True)) as c:
        if c.execute('SELECT count(*) FROM trechos').fetchone()[0]>MAX_TRECHOS:raise RuntimeError('Limite inicial de 20 mil trechos atingido; pesquisa textual continua disponivel.')
        return c.execute('SELECT d.caminho,t.ordem,d.nome,t.localizacao,t.pagina,t.texto,t.id FROM trechos t JOIN documentos d ON d.id=t.documento_id ORDER BY d.caminho,t.ordem').fetchall()

def chave(r):return (r[0],r[1],sha256(r[5].encode('utf8')).hexdigest())
def _existentes(c,d):return {(p,o,h):v for p,o,h,v in c.execute('SELECT caminho,ordem,hash_texto,vetor FROM vetores WHERE modelo=? AND digest=?',(MODELO,d))}

def indexar_vetores(banco, *, autorizar=False, gerar=embeddings, identidade=digest_modelo, progresso=lambda a,b:None, pasta_backup=None):
    if not autorizar:raise PermissionError('Autorizacao de indexacao necessaria')
    rows=registros(banco)
    if not rows:return (0,0)
    d=identidade(); total=len(rows)
    with closing(abrir_vetores(banco,True)) as c:
        antigos=_existentes(c,d); pend=[]
        for r in rows:
            k=chave(r)
            try:unpack(antigos[k])
            except (KeyError,ValueError,TypeError,struct.error):pend.append(r)
        novos=0
        # Backup apenas quando ha trabalho de escrita. Fica em Downloads, fora do projeto.
        atuais_iniciais={chave(r) for r in rows}
        obsoletos=any(tuple(x) not in atuais_iniciais for x in c.execute('SELECT caminho,ordem,hash_texto FROM vetores'))
        if pend or obsoletos:
            pasta=Path(pasta_backup) if pasta_backup is not None else Path.home()/'Downloads'/'Maestro_Backups_Vetores_Documentais';pasta.mkdir(parents=True,exist_ok=True)
            dest=pasta/('vetores_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:8]+'.sqlite3')
            with closing(sqlite3.connect(dest)) as copia:
                c.backup(copia)
                if copia.execute('PRAGMA integrity_check').fetchone()!=('ok',):raise RuntimeError('Backup vetorial invalido')
        for i in range(0,len(pend),2):
            lote=pend[i:i+2]; vs=gerar([r[5] for r in lote])
            if len(vs)!=len(lote):raise ValueError('Lote incompleto')
            dados=[(*chave(r),MODELO,d,pack(v)) for r,v in zip(lote,vs)]
            if identidade()!=d:raise RuntimeError('Modelo mudou durante lote; lote nao gravado.')
            with c:c.executemany('INSERT INTO vetores VALUES(?,?,?,?,?,?) ON CONFLICT(caminho,ordem) DO UPDATE SET hash_texto=excluded.hash_texto,modelo=excluded.modelo,digest=excluded.digest,vetor=excluded.vetor',dados)
            novos+=len(dados);progresso(novos,len(pend))
        if identidade()!=d:raise RuntimeError('Modelo alterado durante indexacao; repita com modelo consistente.')
        atuais={chave(r) for r in registros(banco)}
        if atuais!={chave(r) for r in rows}:raise RuntimeError('Documentos mudaram durante indexacao; repita. Vetores obsoletos nao aparecem na busca.')
        # Limpeza somente de vetores derivados, nao de textos/documentos.
        with c:
            for p,o,h in c.execute('SELECT caminho,ordem,hash_texto FROM vetores').fetchall():
                if (p,o,h) not in atuais:c.execute('DELETE FROM vetores WHERE caminho=? AND ordem=? AND hash_texto=?',(p,o,h))
    return novos,total

@dataclass(frozen=True)
class Resultado:
    fontes: list
    cobertura: int
    total: int

def pesquisar(pergunta,banco,modo='hibrida',limite=5,*,gerar=embeddings,identidade=digest_modelo):
    if modo not in ('significado','hibrida') or not 1<=limite<=8:raise ValueError('Modo/limite invalido')
    consulta=consulta_fts_segura(pergunta); rows=registros(banco); por_id={r[6]:r for r in rows}; lex=[]
    if not rows:return Resultado([],0,0)
    if modo=='hibrida':
        with closing(sqlite3.connect(verificar_indice_existente(banco).as_uri()+'?mode=ro',uri=True)) as c:
            lex=[x[0] for x in c.execute('SELECT rowid FROM trechos_fts WHERE trechos_fts MATCH ? ORDER BY bm25(trechos_fts),rowid LIMIT 60',(consulta,)) if x[0] in por_id]
    d=identidade()
    with closing(abrir_vetores(banco)) as c:vs=_existentes(c,d)
    validos=[]
    for r in rows:
        try:validos.append((r[6],unpack(vs[chave(r)])))
        except (KeyError,ValueError,TypeError,struct.error):continue
    sem=[]
    if validos:
        q=normal(gerar([pergunta])[0]); scores=[(sum(a*b for a,b in zip(q,v)),i) for i,v in validos]
        sem=[i for s,i in sorted(scores,key=lambda x:(-x[0],x[1]))[:60] if s>=LIMIAR]
        if identidade()!=d:raise RuntimeError('Modelo mudou durante consulta; repita.')
    rank={}
    for ids in (lex,sem):
        for n,i in enumerate(ids,1):rank[i]=rank.get(i,0)+1/(60+n)
    ids=sorted(rank,key=lambda i:(-rank[i],i))[:limite]
    fontes=[]
    for n,i in enumerate(ids,1):
        r=por_id[i];fontes.append(FonteEncontrada(f'F{n}',r[2],r[3],r[4],r[5]))
    return Resultado(fontes,len(validos),len(rows))
