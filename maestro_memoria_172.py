# -*- coding: utf-8 -*-
"""17.2: memória opt-in de soluções. Dados nunca são instruções nem código executado."""
import hashlib,json,os,re,tempfile,threading,datetime,sqlite3,time
from contextlib import closing
from pathlib import Path
import maestro_equipe_17 as e
import maestro_modelos_15 as m
import maestro_habilidades_174 as h174
ROOT=Path(__file__).resolve().parent
STORE=ROOT/'maestro_solucoes_172.json'
HISTORIES=((ROOT/'maestro_chats_11c.sqlite3','mensagens'),(ROOT/'esther_memoria.sqlite3','conversas'))
R1='17.2 R1'
MAX=100; LIMIT=2_000_000
CATS={'programador','professor','analista','redator'}
LAST=None
LOCK=threading.RLock()
STOP=set('crie escreva desenvolva implemente faca gere um uma o a os as de do da dos das para por com em e depois explique codigo programa python que como calcular'.split())
PRIVATE=re.compile(r'(?i)\b(?:senha|password|token|api.?key|cpf|cnpj|segredo|chave privada)\b|[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?:\d[ .-]?){11,}|(?:sk-|ghp_)[a-z0-9_-]{8,}')

def enabled():return not e.off('MAESTRO_MEMORIA_172')
def digest(row):return hashlib.sha256(json.dumps({k:v for k,v in row.items() if k!='hash'},ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def tokens(q):return set(re.findall(r'\b[a-z0-9]+\b',m.normalized(q)))-STOP

def valid(row):
    return (type(row) is dict and set(row)=={'id','categoria','pergunta','solucao','revisao','data','hash'} and all(type(v) is str for v in row.values()) and re.fullmatch(r'[0-9a-f]{8}',row['id']) and row['categoria'] in CATS and 1<=len(row['pergunta'])<=480 and 1<=len(row['solucao'])<=12000 and 1<=len(row['revisao'])<=1200 and len(row['data'])<=40 and not PRIVATE.search(row['pergunta']+' '+row['solucao']) and digest(row)==row['hash'])

def read(path=None):
    p=STORE if path is None else path
    if not p.exists() and not p.is_symlink():return []
    if not e.regular(p) or p.stat().st_size>LIMIT:raise ValueError('Memória incompatível; preservada.')
    d=json.loads(p.read_text(encoding='utf8'))
    if type(d) is not list or len(d)>MAX or not all(valid(r) for r in d) or len({r['id'] for r in d})!=len(d):raise ValueError('Memória incompatível; preservada.')
    return d

def write(rows,path=None):
    p=STORE if path is None else path
    # Revalida a origem antes da escrita e não segue atalhos.
    read(p)
    if len(rows)>MAX or not all(valid(r) for r in rows):raise ValueError('Limite ou registro inválido.')
    raw=json.dumps(rows,ensure_ascii=False,indent=2).encode('utf8')
    if len(raw)>LIMIT:raise ValueError('Limite de armazenamento atingido.')
    fd,tmp=tempfile.mkstemp(prefix='.maestro172_',dir=p.parent)
    try:
        with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def clear():
    global LAST
    with LOCK:LAST=None

def stage(ident,cat,q,out,note,events,second,trace):
    global LAST
    with LOCK:
        LAST=None
        if not enabled() or cat not in CATS or 'concluida' not in events or 'falha' in events or (second and not any(x.startswith(second.capitalize()+' (qwen') for x in trace)):return ''
        if not isinstance(out,str) or PRIVATE.search(q+' '+out) or len(out)>12000:return ''
        row={'id':ident,'categoria':cat,'pergunta':q,'solucao':out,'revisao':note,'data':datetime.datetime.now(datetime.timezone.utc).isoformat()};row['hash']=digest(row)
        if not valid(row):return ''
        LAST=row
        try:matches=search(q,cat)
        except (OSError,ValueError):matches=[]
        s='\nMemória 17.2: solução candidata (não gravada). Para guardar pergunta e resposta localmente, revise e use /equipe171 memoria aprovar '+ident+' CONFIRMO.'
        if matches:s+=' Experiências semelhantes aprovadas: '+', '.join(r['id'] for _,r in matches)+'. Use /equipe171 memoria ver ID; não foram injetadas no modelo.'
        return s

def search(q,cat=None,path=None):
    t=tokens(q);hits=[]
    for row in read(path):
        if cat and row['categoria']!=cat:continue
        u=tokens(row['pergunta']);score=len(t&u)/max(1,len(t|u))
        if t and (m.normalized(q.strip())==m.normalized(row['pergunta'].strip()) or (len(t&u)>=2 and score>=.4)):hits.append((score,row))
    return sorted(hits,key=lambda x:(x[0],x[1]['data']),reverse=True)[:3]

class RecoveryError(ValueError):
    """Motivos controlados, sem imprimir dados privados ou exceções do SQLite."""


def recover_row(ident,q,response):
    # Somente o formato exato emitido pela rota automática 17.2.
    # O histórico é dado não confiável: nenhuma instrução ou código é executado.
    if not isinstance(q,str) or not isinstance(response,str) or len(response)>14500:
        raise RecoveryError('Registro fora dos limites.')
    q=q.strip();response=response.replace('\r\n','\n').strip()
    from maestro_equipe_171 import select
    route=select(q)
    if not route or route[0] not in CATS:raise RecoveryError('Pedido histórico não elegível.')
    cat,_,second=route
    marker='\nMemória 17.2: solução candidata (não gravada). Para guardar pergunta e resposta localmente, revise e use /equipe171 memoria aprovar '+ident+' CONFIRMO.'
    # Permite apenas o sufixo original de experiências semelhantes.
    before,sep,tail=response.rpartition(marker)
    if not sep or (tail and not re.fullmatch(r' Experiências semelhantes aprovadas: [0-9a-f]{8}(?:, [0-9a-f]{8}){0,2}\. Use /equipe171 memoria ver ID; não foram injetadas no modelo\.',tail)):
        raise RecoveryError('Marcador de candidatura não corresponde ao ID.')
    feedback='\nFeedback: use Gostei/Não gostei, ou /equipe17 feedback '+ident+' positivo (ou negativo). Correção fixa: /equipe171 corrigir '+ident+' terminologia|exemplo|clareza|codigo.'
    if not before.endswith(feedback):raise RecoveryError('Rodapé de feedback não corresponde ao ID.')
    body=before[:-len(feedback)]
    if 'Memória 17.2: solução candidata' in body or '\nFeedback: use Gostei/Não gostei' in body:
        raise RecoveryError('Marcadores ambíguos no histórico.')
    head,sep,body=body.partition('\n\n')
    if not sep:raise RecoveryError('Cabeçalho histórico inválido.')
    prefix='Equipe 17.1 | categoria: '+cat+' | Supervisor > Planejador > Segurança > '
    if not head.startswith(prefix):raise RecoveryError('Categoria ou trajetória histórica inválida.')
    models='(?:'+ '|'.join(re.escape(x) for x in (m.PRIMARY,m.INSTRUCT,m.ALT))+')'
    trace=re.escape(cat.capitalize())+r' \('+models+r'\) > Verificador \(análise restrita\)'
    if cat=='programador':trace+=r'(?: > Programador \(reparo: '+models+r'\) > Verificador \(segunda análise\))?'
    if second:trace+=' > '+re.escape(second.capitalize())+r' \('+models+r'\) > Verificador \(estrutura da segunda etapa\)'
    if not re.fullmatch(trace,head[len(prefix):]):raise RecoveryError('Trajetória não concluída ou incompatível.')
    out,sep,note=body.rpartition('\n\nRevisão: ')
    if not sep:raise RecoveryError('Revisão original ausente.')
    accepted='Sem falha detectada pelas regras aplicáveis; não certifica execução, lógica geral ou fatos.'
    cross=' Revisão cruzada consultiva; não certifica a semântica.' if second else ''
    # Terminologia sinalizada não é aprovada via recuperação histórica.
    if note!=accepted+cross:raise RecoveryError('Revisão original não elegível para recuperação.')
    primary=out
    if second:
        mark='\n\n'+second.capitalize()+':\n'
        if out.count(mark)!=1:raise RecoveryError('Segunda etapa ausente ou ambígua.')
        primary,extra=out.split(mark,1)
        if e.review(second,q,extra):raise RecoveryError('Revisão estrutural da segunda etapa não aprovada.')
    if e.review(cat,q,primary):raise RecoveryError('A nova revisão estática detectou falha.')
    row={'id':ident,'categoria':cat,'pergunta':q,'solucao':out,'revisao':note,'data':datetime.datetime.now(datetime.timezone.utc).isoformat()}
    row['hash']=digest(row)
    if not valid(row):raise RecoveryError('Registro inválido ou contém informação sensível; nada gravado.')
    return row


def recover(ident,cancel=None):
    if not re.fullmatch(r'[0-9a-f]{8}',ident):raise RecoveryError('ID inválido.')
    found=[]
    marker='/equipe171 memoria aprovar '+ident+' CONFIRMO.'
    deadline=time.monotonic()+5
    for p,table in HISTORIES:
        m.check(cancel)
        if not p.exists() and not p.is_symlink():continue
        if not e.regular(p):raise RecoveryError('Histórico redirecionado ou incompatível; preservado.')
        try:
            with closing(sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True,timeout=.3)) as db:
                db.execute('PRAGMA query_only=ON');db.execute('PRAGMA trusted_schema=OFF')
                if db.execute('SELECT type FROM sqlite_master WHERE name=?',(table,)).fetchone()!=('table',):raise RecoveryError('Esquema de histórico incompatível.')
                db.set_progress_handler(lambda:int(time.monotonic()>deadline or (cancel is not None and cancel.is_set())),1000)
                # Lê apenas respostas com o ID e a pergunta imediatamente anterior do mesmo chat.
                if table=='mensagens':
                    sql="SELECT a.conteudo,u.papel,u.conteudo FROM mensagens a LEFT JOIN mensagens u ON u.id=(SELECT max(b.id) FROM mensagens b WHERE b.chat_id=a.chat_id AND b.id<a.id) WHERE a.papel='assistant' AND instr(a.conteudo,?)>0 LIMIT 2"
                elif table=='conversas':
                    sql="SELECT a.conteudo,u.papel,u.conteudo FROM conversas a LEFT JOIN conversas u ON u.id=(SELECT max(b.id) FROM conversas b WHERE b.id<a.id) WHERE a.papel='assistant' AND instr(a.conteudo,?)>0 LIMIT 2"
                else:raise RecoveryError('Tabela de histórico incompatível.')
                # Evita carregar mensagens desproporcionalmente grandes; não ignora colisões.
                sql=sql.replace('SELECT a.conteudo,u.papel,u.conteudo','SELECT CASE WHEN length(a.conteudo)<=14500 THEN a.conteudo END,u.papel,CASE WHEN length(u.conteudo)<=480 THEN u.conteudo END',1)
                found.extend(db.execute(sql,(marker,)).fetchall())
        except sqlite3.Error:
            m.check(cancel);raise RecoveryError('Histórico indisponível, bloqueado ou incompatível; nenhuma escrita.') from None
    m.check(cancel)
    if not found:raise RecoveryError('ID não encontrado no histórico salvo. Não foi criada nenhuma solução.')
    if len(found)!=1:raise RecoveryError('ID ambíguo no histórico; nenhuma escrita.')
    response,role,q=found[0]
    if role!='user':raise RecoveryError('Pergunta original não localizada no mesmo chat.')
    return recover_row(ident,q,response)


def approve(ident,path=None,cancel=None):
    with LOCK:
        if not enabled():raise RecoveryError('Memória desativada.')
        m.check(cancel)
        rows=read(path)
        if any(r['id']==ident for r in rows):return False
        if LAST and LAST['id']==ident and e.LAST and e.LAST[0]==ident:
            row=dict(LAST)
        else:
            row=recover(ident,cancel)
        m.check(cancel)
        write(rows+[row],path);return True

def remove(ident,path=None):
    with LOCK:
        rows=read(path);new=[r for r in rows if r['id']!=ident]
        if len(new)==len(rows):return False
        write(new,path);return True

# Apenas regras fixas e revisáveis; uma solução aprovada habilita a regra
# quando o assunto coincide. Não extrai instruções, fórmulas ou código do texto salvo.
TOPICS=(
    ({'area','retangular'},'Área retangular: comprimento × largura; casos 10×5=50 e 2,5×4=10. Entradas não negativas; unidades coerentes.'),
    ({'area','retangulo'},'Área retangular: comprimento × largura; casos 10×5=50 e 2,5×4=10. Entradas não negativas; unidades coerentes.'),
    ({'celsius','fahrenheit'},'Conversão Celsius/Fahrenheit: C×9/5+32; casos 0→32 e 100→212.'),
    ({'area','triangulo'},'Área triangular: base × altura / 2; casos 10×4/2=20 e 3×2/2=3.'),
    ({'salario','aumento'},'Salário reajustado = salário inicial × (1 + taxa/100); 1000 com 15% = 1150; não confundir com salário líquido.'),
    ({'desconto','percentual'},'Desconto percentual: preço × taxa/100; preço final = preço menos desconto; 200 com 15% = 170.'),
    ({'media','numeros'},'Média aritmética: soma / quantidade; exemplos (2+4+6)/3=4 e (1+3)/2=2; não dividir por zero.'))

def skill_proposals(rows):
    if h174.enabled():return [h174.hint(k) for k in h174.CAT if k in h174.approved_keys(rows,tokens)]
    return list(dict.fromkeys(h for words,h in TOPICS if any(words<=tokens(r['pergunta']) for r in rows)))

def learning_hints(cat,q):
    if not enabled() or not h174.enabled() or cat!='programador':return []
    try:
        key=h174.select(q,tokens)
        if not key:return []
        # Apenas assunto aprovado e exemplos calculados por código fixo.
        if key not in h174.approved_keys(read(),tokens):return []
        return [h174.hint(key)]
    except (OSError,ValueError):return []

def command(arg,cancel=None):
    m.check(cancel)
    if not enabled():return 'Memória 17.2 desativada.'
    try:
        with LOCK:
            if arg in ('','status'):return 'Memória 17.2 R1 — ativa. Soluções aprovadas: '+str(len(read()))+'/'+str(MAX)+'. Candidata na sessão: '+(LAST['id'] if LAST else 'nenhuma')+'. Aprovação por ID também consulta histórico salvo se necessário. Texto local, não executado. /equipe171 memoria ajuda.'
            if h174.enabled() and (arg=='habilidades' or arg.startswith('habilidade ')):return h174.command(arg,read(),tokens)
            if arg=='ajuda':return 'Memória: status | listar | buscar TEXTO | ver ID | aprovar ID CONFIRMO | excluir ID CONFIRMO | skills | habilidades | habilidade ID VALORES. Prefixo /equipe171 memoria. Não guarde informações pessoais ou segredos. Aprovação não certifica correção; nenhum texto armazenado vai ao modelo.'
            if arg=='listar':return '\n'.join(r['id']+' | '+r['categoria']+' | '+r['pergunta'] for r in read()) or 'Nenhuma solução aprovada.'
            if arg.startswith('buscar ') and 1<=len(arg[7:].strip())<=480:return '\n'.join(f"{r['id']} | similaridade lexical {score:.0%} | {r['pergunta']}" for score,r in search(arg[7:])) or 'Nenhuma solução semelhante encontrada.'
            f=re.fullmatch(r'ver ([0-9a-f]{8})',arg)
            if f:
                for r in read():
                    if r['id']==f[1]:return 'Experiência aprovada pelo usuário (referência histórica, não verificada novamente).\nPedido: '+r['pergunta']+'\n\n'+r['solucao']+'\n\nRevisão original: '+r['revisao']
                return 'ID não encontrado.'
            f=re.fullmatch(r'(aprovar|excluir) ([0-9a-f]{8}) CONFIRMO',arg)
            if f:
                m.check(cancel);changed=approve(f[2],cancel=cancel) if f[1]=='aprovar' else remove(f[2]);return ('Solução aprovada e guardada localmente.' if f[1]=='aprovar' else 'Solução excluída da memória ativa (backups anteriores não alterados).') if changed else 'Nenhuma alteração: ID já registrado ou inexistente.'
            if arg=='skills':return 'Propostas de Skills para revisão humana (não instaladas):\n'+('\n'.join(skill_proposals(read())) or 'Nenhuma proposta do catálogo para as soluções atuais.')
            return 'Comando inválido. Use /equipe171 memoria ajuda.'
    except RecoveryError as exc:return 'Memória 17.2 R1: operação recusada. '+str(exc)
    except OSError:return 'Memória 17.2 R1: falha de acesso ou gravação; arquivo preservado quando possível.'
    except ValueError:return 'Memória 17.2 R1: operação recusada; memória inválida ou limite atingido. Não sobrescreve registro inválido.'
