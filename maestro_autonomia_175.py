# -*- coding: utf-8 -*-
"""17.5: planejamento delimitado, biblioteca somente leitura e execução consultiva sequencial."""
import hashlib,json,os,re,sqlite3
from contextlib import closing
from pathlib import Path
import maestro_equipe_17 as e
import maestro_modelos_15 as m
import maestro_progresso_173 as p
ROOT=Path(__file__).resolve().parent
DB=ROOT/'Maestro_Skills'/'maestro_skills.sqlite3'
APP=0x4D313430
MAX_TASKS=3
MAX_CALLS=4
# Receitas fixas copiadas da biblioteca 14.0 R1; comparação exata, sem executar texto do banco.
RECIPES={'contar_palavras': {'agentes': ['redator', 'analista', 'professor'],
                     'area': 'texto',
                     'exemplo': 'Um texto de exemplo.',
                     'limite': 'Contagem por espaços em branco, não uma análise linguística.',
                     'nome': 'Contagem de palavras',
                     'procedimento': 'Para uma contagem reproduzível, separe o texto por espaços em branco; '
                                     'pontuação junto de uma palavra não cria item adicional. Declare essa '
                                     'convenção.',
                     'tags': ['contar palavras',
                              'conte as palavras',
                              'quantas palavras',
                              'contagem de palavras']},
 'divisao_inteira': {'agentes': ['analista', 'professor', 'programador'],
                     'area': 'matemática',
                     'exemplo': '{"total":87,"capacidade":12}',
                     'limite': 'Dois inteiros não negativos, capacidade positiva; não resolve divisão '
                               'decimal.',
                     'nome': 'Divisão inteira e resto',
                     'procedimento': 'Identifique total e capacidade inteira positiva. Use divisão inteira '
                                     'para caixas completas e resto para itens restantes. Confira total = '
                                     'quociente × capacidade + resto. Não invente números ausentes.',
                     'tags': ['divisao inteira',
                              'quociente e resto',
                              'caixas completas',
                              'conectores sobram']},
 'normalizar_espacos': {'agentes': ['redator', 'programador', 'analista'],
                        'area': 'texto',
                        'exemplo': '  texto   de exemplo  ',
                        'limite': 'Remove quebras de linha; não usar em códigos ou textos com formatação '
                                  'significativa.',
                        'nome': 'Normalização de espaços',
                        'procedimento': 'Quando solicitado explicitamente, reduza sequências de espaços em '
                                        'branco a um espaço, removendo os espaços externos. Não altere '
                                        'caracteres restantes.',
                        'tags': ['normalizar espacos', 'remover espacos duplicados', 'espacos repetidos']},
 'sintaxe_python': {'agentes': ['programador', 'professor', 'verificador'],
                    'area': 'programação',
                    'exemplo': 'print(2+2)',
                    'limite': 'Análise AST sem execução; não detecta todos os erros de compilação ou '
                              'runtime.',
                    'nome': 'Conferência de sintaxe Python',
                    'procedimento': 'Verifique somente sintaxe. Distingua sintaxe de execução, lógica e '
                                    'resultado; não afirme que um código correto foi executado. Use exemplos '
                                    'curtos e completos.',
                    'tags': ['sintaxe python', 'erro de sintaxe', 'verifique a sintaxe', 'conferir sintaxe']},
 'validar_json': {'agentes': ['programador', 'verificador', 'analista'],
                  'area': 'programação',
                  'exemplo': '{"nome":"Maestro"}',
                  'limite': 'Não valida esquema ou significado dos dados.',
                  'nome': 'Validação de JSON',
                  'procedimento': 'Confira sintaxe JSON estrita. Chaves devem ser strings entre aspas '
                                  'duplas; não aceite comentários, vírgula final ou NaN. Diferencie validade '
                                  'sintática de validação de esquema.',
                  'tags': ['validar json', 'json valido', 'sintaxe json', 'verifique o json']}}

def enabled():return not e.off('MAESTRO_AUTONOMIA_175')

def approved(path=None):
    path=DB if path is None else Path(path)
    if not e.regular(path) or path.parent.resolve()!=path.parent.absolute():return {}
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=.5)) as db:
        db.execute('PRAGMA trusted_schema=OFF');db.execute('PRAGMA query_only=ON')
        if db.execute('PRAGMA application_id').fetchone()!=(APP,):raise ValueError('Biblioteca incompatível.')
        rows=db.execute('SELECT s.id,s.versao,s.estado,s.definicao,s.hash FROM skills s WHERE s.versao=(SELECT max(t.versao) FROM skills t WHERE t.id=s.id) LIMIT 500').fetchall()
    result={}
    for key,version,state,definition,digest in rows:
        if key not in RECIPES or version!=1 or state!='aprovada':continue
        canon=json.dumps(RECIPES[key],ensure_ascii=False,sort_keys=True,separators=(',',':'))
        if definition==canon and digest==hashlib.sha256(canon.encode()).hexdigest():result[key]=RECIPES[key]
    return result

def skill_context(q,cat,path=None):
    if not enabled() or len(q)>1200 or re.search(r'\b(nao|sem|ignore|ignorar)\b',m.normalized(q)) or '```' in q:return '',None
    try:rows=approved(path)
    except (OSError,ValueError,sqlite3.Error):return '',None
    n=m.normalized(q)
    for key,r in sorted(rows.items()):
        if cat in r['agentes'] and any(re.search(r'(?<!\w)'+re.escape(tag)+r'(?!\w)',n) for tag in r['tags']):
            return 'Procedimento auxiliar aprovado ('+key+'): '+r['procedimento']+' Limitação: '+r['limite'],key
    return '',None

def plan(q):
    from maestro_equipe_171 import select,CONTEXT
    if not isinstance(q,str) or not 1<=len(q.strip())<=720 or any(c in q for c in '\r\n;\x00') or q.lstrip().startswith('/'):
        raise ValueError('Pedido fora do limite (720 caracteres, uma linha).')
    # Não absorve pedidos dependentes de histórico, arquivos, internet ou ações de escrita.
    if CONTEXT.search(m.normalized(q)):raise ValueError('Pedido depende de contexto, fontes externas ou ações não autorizadas.')
    # Preserva os combos já conhecidos (programa + explicação, análise + relatório).
    whole=select(q)
    if whole and whole[2] and ' | ' not in q and len(re.findall(r'\b(?:e|depois|tambem)\s+(?:me\s+)?(?:explique|ensine|mostre|escreva|redija|produza|faca|crie|compare|analise)\b',m.normalized(q)))==1:return [whole]
    parts=re.split(r'\s+\|\s+|\s+e depois\s+(?=(?:crie|escreva|desenvolva|implemente|faca|faça|gere|compare|analise|explique|ensine|redija)\s)',q.strip(),flags=re.I)
    if not 1<=len(parts)<=MAX_TASKS:raise ValueError('Use até três subtarefas independentes.')
    routes=[]
    for text in parts:
        text=text.strip();route=select(text)
        if route is None and re.match(r"^(?:redija|escreva) uma (?:mensagem|carta) ",text,re.I):
            alternative=select(re.sub(r"^(redija|escreva) uma ",r"\1 ",text,count=1,flags=re.I))
            if alternative:route=(alternative[0],text,alternative[2])
        if route is None:raise ValueError('Subtarefa não reconhecida ou informação insuficiente. Declare cada pedido completo, separado por |.')
        if re.search(r'\b(?:este|esta|esses|essas|resultado anterior|o resultado|a resposta|primeira tarefa|segunda tarefa)\b',m.normalized(text)) and len(parts)>1:raise ValueError('Dependência entre subtarefas não suportada; informe os dados em cada pedido.')
        routes.append(route)
    # Cada etapa cruzada pode exigir dois chamados, programação pode exigir um reparo.
    if sum(1+bool(r[2]) for r in routes)>MAX_CALLS:raise ValueError('Plano excede o orçamento de gerações.')
    return routes

def describe(routes):
    return '\n'.join(f'{i}. {cat.capitalize()}'+(' → '+second.capitalize() if second else '')+': '+q for i,(cat,q,second) in enumerate(routes,1))

def run(routes,modo,cancel=None,iniciar=None,gen=None):
    import maestro_equipe_171 as a
    if not e.LOCK.acquire(blocking=False):return 'Autonomia 17.5: equipe ocupada.'
    gen=e.generate if gen is None else gen
    state='falha';calls=0;done=[];p.begin()
    def bounded(messages,target,c,i):
        nonlocal calls
        m.check(c)
        if calls>=MAX_CALLS:raise m.Indisponivel('Limite de gerações por tarefa.')
        calls+=1
        return gen(messages,target,c,i)
    try:
        m.check(cancel);p.step('Planejador');own=e.read_store();fix=a.corrections()
        try:ui=a.votes()
        except (OSError,ValueError,sqlite3.Error):ui={}
        for index,(cat,q,second) in enumerate(routes,1):
            m.check(cancel)
            # Cada etapa mantém as guardas, revisão e limites RAM/tempo da rota 17.1.
            out,trace,events,note=a.execute(cat,q,second,modo,cancel,iniciar,gen=bounded,ui=ui,own=own,fix=fix)
            m.check(cancel)
            done.append(f'### Subtarefa {index} — {cat.capitalize()}\n'+out+'\nRevisão: '+note+'\nEtapas: '+' > '.join(trace))
            if 'concluida' not in events or 'falha' in events or (second and not any(t.startswith(second.capitalize()+' (qwen') for t in trace)):
                state='revisar';break
        else:state='concluída'
    except m.Cancelado:state='cancelada';raise
    except Exception as exc:
        state='revisar' if done else 'falha';done.append('Interrompida com segurança ('+type(exc).__name__+'). Nenhuma geração adicional iniciada.')
    finally:p.finish(state);e.LOCK.release()
    return 'Autonomia 17.5 | '+state+' | chamadas de geração: '+str(calls)+'/'+str(MAX_CALLS)+'\nPlano:\n'+describe(routes)+'\n\n'+'\n\n'.join(done)+'\n\nEscopo consultivo: revisão restrita, sem execução de código, sem nova aprovação ou armazenamento de soluções.'

def automatic(q,modelo,modo,cancel=None,iniciar=None):
    if not enabled() or not isinstance(q,str) or (' | ' not in q and not re.search(r'\be depois\b',q,re.I)):return None
    try:routes=plan(q)
    except ValueError:return None
    if len(routes)<2:return None
    return run(routes,modo,cancel,iniciar)

def command(arg,modelo,modo,cancel=None,iniciar=None):
    import maestro_equipe_171 as a
    if not enabled() or not a.active() or modelo!=m.PRIMARY or modo not in ('rapido','detalhado'):return 'Autonomia 17.5 desativada ou configuração incompatível.'
    if arg=='skills':
        try:return 'Receitas aprovadas e conferidas (biblioteca somente leitura): '+(', '.join(sorted(approved())) or 'nenhuma')+'.'
        except (OSError,ValueError,sqlite3.Error):return 'Biblioteca indisponível; não alterada.'
    if arg=='status':return 'Autonomia 17.5 ativa: até 3 subtarefas independentes, 4 chamadas de geração no máximo, sem ações externas; uma geração por vez.'
    cmd,sep,q=arg.partition(':')
    if not sep or cmd.strip() not in ('planejar','resolver'):return 'Use /equipe171 autonomia planejar: pedido | pedido; /equipe171 autonomia resolver: pedido | pedido; /equipe171 autonomia skills; /equipe171 autonomia status.'
    try:routes=plan(q)
    except ValueError as exc:return 'Autonomia 17.5: '+str(exc)
    if cmd.strip()=='planejar':return 'Plano consultivo (sem geração):\n'+describe(routes)
    return run(routes,modo,cancel,iniciar)
