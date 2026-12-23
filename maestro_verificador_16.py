# -*- coding: utf-8 -*-
"""Verificação local limitada, sem executar código nem consultar modelo adicional."""
import ast
import os
import re
import threading
from decimal import Decimal, localcontext
from fractions import Fraction
from collections import Counter

LOCK = threading.Lock()
CONT = Counter()
ULTIMO = 'Nenhuma resposta verificada nesta sessão.'
NUM = r'[+-]?[0-9]{1,12}(?:[.,][0-9]{1,8})?'
ORDENS = ('primeiro','segundo','terceiro','quarto','quinto')
FENCE = re.compile(r'^```([^\r\n`]*)\r?\n(.*?)^```[ \t]*$', re.M | re.S)

def enabled():
    return os.environ.get('MAESTRO_VERIFICADOR_16','1').strip().lower() not in {'0','false','off'}

def registrar(eventos):
    global ULTIMO
    with LOCK:
        CONT['respostas'] += 1
        CONT.update(eventos)
        ULTIMO = '; '.join(eventos) if eventos else 'Nenhuma regra aplicável; conteúdo não certificado.'

def status():
    with LOCK:
        return ('Verificador 16.0 R1 — '+('ativo' if enabled() else 'desativado')+'\n'
                'Última verificação: '+ULTIMO+'\n'
                'Contadores da sessão: '+(', '.join(f'{k}={v}' for k,v in sorted(CONT.items())) or 'nenhum')+'\n'
                'Escopo: cálculo direto e exemplos explícitos de média de cinco números e sintaxe de blocos Python; não verifica fatos, execução ou lógica geral.\n'
                'Sem gravação de perguntas/respostas; não modifica pesos nem agentes. MAESTRO_VERIFICADOR_16=0 desativa.')

def valor(s):
    return Fraction(Decimal(s.replace(',','.')))

def formatar(frac, virgula):
    # Cinco parcelas decimais finitas divididas por cinco continuam decimais finitas.
    with localcontext() as ctx:
        ctx.prec=48
        d=Decimal(frac.numerator)/Decimal(frac.denominator)
    s=format(d,'f')
    if '.' not in s:s += '.0'
    return s.replace('.',',') if virgula else s

def skill_sintaxe(codigo):
    # Usa somente a receita fixa, se está aprovada no catálogo; jamais promove propostas.
    try:
        from Maestro_Skills.biblioteca import ativas, executar
        if 'sintaxe_python' in ativas():
            resultado=executar('sintaxe_python',codigo)
            if type(resultado) is dict and type(resultado.get('sintaxe')) is bool:
                return resultado['sintaxe'], 'skill'
    except Exception:
        pass
    return None, 'indisponível'

def media_exemplo(pergunta, resposta, blocos):
    """Somente transcrição autocontida e inequívoca, fora de código Python."""
    if not re.search(r'\bm[eé]dia\b',pergunta,re.I) or not re.search(r'\b(cinco|5)\s+n[uú]meros\b',pergunta,re.I):
        return resposta, None
    linhas = []
    for ordem in ORDENS:
        linhas.append(r'[ \t]*Digite\s+o\s+'+ordem+r'\s+n[uú]mero[ \t]*:[ \t]*('+NUM+r')[ \t]*\r?\n')
    padrao=re.compile(r'^'+''.join(linhas)+r'[ \t]*(?:A\s+)?m[eé]dia(?:\s+dos\s+n[uú]meros)?\s+(?:é|e)[ \t]*:[ \t]*('+NUM+r')[ \t]*$',re.I|re.M)
    candidatos=[]
    for m in padrao.finditer(resposta):
        # Um bloco sem linguagem, text ou output pode ser uma transcrição; Python e outras linguagens não.
        sobrepostos=[b for b in blocos if m.start()<b.end() and m.end()>b.start()]
        if any(b.group(1).strip().lower() not in {'','text','txt','output','plaintext'} or not (b.start(2)<=m.start() and m.end()<=b.end(2)) for b in sobrepostos):continue
        candidatos.append(m)
    if len(candidatos)!=1:return resposta,None
    m=candidatos[0];media=sum((valor(v) for v in m.groups()[:5]),Fraction())/5
    if valor(m.group(6))==media:return resposta,'média conferida'
    novo=formatar(media,',' in m.group(6))
    return resposta[:m.start(6)]+novo+resposta[m.end(6):],'média corrigida'


SEP = r'(?:[ \t]*;[ \t]*|[ \t]*,[ \t]+)'
LISTA = ('('+NUM+')'+SEP+'('+NUM+')'+SEP+'('+NUM+')'+SEP+'('+NUM+')'+r'[ \t]*,?[ \t]+e[ \t]+('+NUM+')')
DIRETA = re.compile(r'\A[ \t]*Calcule[ \t]+a[ \t]+m[eé]dia[ \t]+(?:dos|de)[ \t]+(?:cinco|5)[ \t]+n[uú]meros[ \t]*:[ \t]*'+LISTA+r'[ \t]*\.?[ \t]*(?:Mostre o c[aá]lculo e o resultado\.?[ \t]*)?\Z',re.I)
FORMULA = re.compile(r'(?<![\w\d.,])\([ \t]*('+NUM+r')[ \t]*\+[ \t]*('+NUM+r')[ \t]*\+[ \t]*('+NUM+r')[ \t]*\+[ \t]*('+NUM+r')[ \t]*\+[ \t]*('+NUM+r')[ \t]*\)[ \t]*/[ \t]*5[ \t]*=[ \t]*('+NUM+r')(?![\w\d,]|\.[0-9])')

def media_direta(pergunta, cancelar=None):
    if not enabled() or not isinstance(pergunta,str) or len(pergunta)>500 or (cancelar is not None and cancelar.is_set()):return None
    m=DIRETA.fullmatch(pergunta)
    if not m:return None
    vals=m.groups();total=sum((valor(x) for x in vals),Fraction());media=total/5
    if cancelar is not None and cancelar.is_set():return None
    registrar(['média calculada localmente'])
    return 'Cálculo local verificado: ('+' + '.join(vals)+') / 5 = '+formatar(total,True)+' / 5 = '+formatar(media,True)+'.'

def media_formula(pergunta,resposta,blocos):
    if not re.search(r'\bm[eé]dia\b',pergunta,re.I) or not re.search(r'\b(cinco|5)\s+n[uú]meros\b',pergunta,re.I):return resposta,None
    # Nunca editar código, inline code, citações ou transcrições ambíguas.
    candidatos=[]
    for m in FORMULA.finditer(resposta):
        if any(m.start()<b.end() and m.end()>b.start() for b in blocos):continue
        linha=resposta[resposta.rfind('\n',0,m.start())+1:resposta.find('\n',m.end()) if '\n' in resposta[m.end():] else len(resposta)]
        if linha.lstrip().startswith(('>','    ','\t')):continue
        if not re.fullmatch(r'[ \t]*\$?'+FORMULA.pattern+r'\$?\.?[ \t]*',linha):continue
        candidatos.append(m)
    if len(candidatos)!=1:return resposta,None
    m=candidatos[0]; media=sum((valor(v) for v in m.groups()[:5]),Fraction())/5
    if valor(m.group(6))==media:return resposta,'média conferida'
    return resposta[:m.start(6)]+formatar(media,',' in m.group(6))+resposta[m.end(6):],'média corrigida'

def verificar(pergunta, resposta, cancelar=None):
    # O motor mantém a verificação de cancelamento existente. Não altera fontes ou comandos.
    if not enabled() or not isinstance(pergunta,str) or not isinstance(resposta,str) or pergunta.lstrip().startswith('/') or len(pergunta)>12000 or len(resposta)>50000 or (cancelar is not None and cancelar.is_set()):return resposta
    eventos=[]; avisos=[]; original=resposta
    try:
        blocos=list(FENCE.finditer(resposta))
        # Se houver cerca não fechada, não arriscar reescrever conteúdo.
        if len(re.findall(r'^```',resposta,re.M)) != 2*len(blocos):
            registrar(['bloco não delimitado']);return resposta
        for b in blocos:
            if b.group(1).strip().lower() not in {'python','py','python3'}:continue
            codigo=b.group(2)
            if len(codigo)>12000:
                eventos.append('sintaxe não verificada: limite');continue
            resultado, origem=skill_sintaxe(codigo)
            if resultado is None:
                # Análise estática independente; nenhuma Skill desativada é chamada.
                try:ast.parse(codigo);resultado=True
                except (SyntaxError,ValueError,RecursionError):resultado=False
                origem='AST'
            if resultado:eventos.append('sintaxe válida ('+origem+')')
            else:
                eventos.append('sintaxe inválida ('+origem+')')
                if 'Verificador 16.0 R1: um bloco Python contém sintaxe inválida; não foi executado.' not in avisos:
                    avisos.append('Verificador 16.0 R1: um bloco Python contém sintaxe inválida; não foi executado.')
        resposta, evento=media_exemplo(pergunta,resposta,blocos)
        if not evento:
            resposta, evento=media_formula(pergunta,resposta,blocos)
        if evento:
            eventos.append(evento)
            if evento=='média corrigida':avisos.append('Verificador 16.0 R1: corrigiu o resultado numérico do exemplo pela média das cinco entradas. O restante do código não foi executado nem certificado.')
        if cancelar is not None and cancelar.is_set():return original
        registrar(eventos)
        return resposta+('\n\n'+'\n'.join(avisos) if avisos else '')
    except Exception:
        registrar(['verificação indisponível']);return original

EXEMPLO='\n'.join(['Digite o '+o+' número: '+str((i+1)*10) for i,o in enumerate(ORDENS)])+'\nA média dos números é: 26.0'
PERGUNTA='Crie um programa Python para calcular a média de cinco números.'

def autoteste():
    # Não consulta bancos, Ollama ou dados do usuário.
    r,e=media_exemplo(PERGUNTA,EXEMPLO,[])
    if e!='média corrigida' or not r.endswith('30.0'):return 'Autoteste 16.0 R1: FALHA.'
    r2,e2=media_formula(PERGUNTA,'(10 + 20 + 30 + 40 + 50) / 5 = 24.0.',[])
    if e2!='média corrigida' or not r2.endswith('30.0.'):return 'Autoteste 16.0 R1: FALHA.'
    return 'Autoteste 16.0 R1: OK — transcrição e expressão corrigidas para 30.0; nenhum código executado.'

# Fase 16.1: operações autocontidas, sem eval, exec ou execução de código de terceiros.
_media_r1 = media_direta
_verificar_r1 = verificar
_autoteste_r1 = autoteste

class CalculoInvalido(ValueError):
    pass

# Limites deliberados: números sem separador de milhar, no máximo 256 caracteres,
# 64 tokens e 12 níveis de parênteses. A vírgula é exclusivamente decimal.
TOKEN = re.compile(r'\s*([0-9]{1,12}(?:[.,][0-9]{1,8})?|[()+*/-])')

def limitado(v):
    if v.numerator.bit_length()>512 or v.denominator.bit_length()>512:
        raise CalculoInvalido('Magnitude excede o limite local.')
    return v

def calcular(expr):
    expr=expr.strip().replace('×','*').replace('÷','/').replace('−','-')
    if not expr or len(expr)>256:raise CalculoInvalido('Expressão fora do limite.')
    tokens=[];i=0
    while i<len(expr):
        m=TOKEN.match(expr,i)
        if not m:raise CalculoInvalido('Expressão não reconhecida.')
        tokens.append(m[1]);i=m.end()
        if len(tokens)>64:raise CalculoInvalido('Expressão fora do limite.')
    pos=0
    def peek():return tokens[pos] if pos<len(tokens) else None
    def take():
        nonlocal pos
        t=peek();pos+=1;return t
    def atom(depth):
        if depth>12:raise CalculoInvalido('Aninhamento excessivo.')
        t=take()
        if t in ('+','-'):
            v=atom(depth+1);return v if t=='+' else -v
        if t=='(':
            v=add(depth+1)
            if take()!=')':raise CalculoInvalido('Parênteses inválidos.')
            return v
        if t is None or not re.fullmatch(NUM,t):raise CalculoInvalido('Número esperado.')
        return valor(t)
    def mul(depth):
        v=atom(depth)
        while peek() in ('*','/'):
            op=take();w=atom(depth)
            if op=='/' and not w:raise ZeroDivisionError
            v=limitado(v*w if op=='*' else v/w)
        return v
    def add(depth):
        v=mul(depth)
        while peek() in ('+','-'):
            op=take();w=mul(depth);v=limitado(v+w if op=='+' else v-w)
        return v
    v=add(0)
    if pos!=len(tokens):raise CalculoInvalido('Expressão incompleta ou ambígua.')
    return v

def exibir(v):
    # Decimal exato quando curto; caso contrário, fração exata e aproximação identificada.
    with localcontext() as ctx:
        ctx.prec=32;d=Decimal(v.numerator)/Decimal(v.denominator)
    if Fraction(d)==v and len(format(d,'f'))<=40:
        s=format(d,'f');return (s.rstrip('0').rstrip('.') if '.' in s else s).replace('.',',')
    with localcontext() as ctx:
        ctx.prec=12;d=Decimal(v.numerator)/Decimal(v.denominator)
    return f'{v.numerator}/{v.denominator} (aprox. {str(d).replace(".",",")})'

UNIDADES={
    'mm':('comprimento',Fraction(1,1000)), 'cm':('comprimento',Fraction(1,100)), 'm':('comprimento',Fraction(1)), 'km':('comprimento',Fraction(1000)),
    'mg':('massa',Fraction(1,1000000)), 'g':('massa',Fraction(1,1000)), 'kg':('massa',Fraction(1)),
    'ml':('volume',Fraction(1,1000)), 'l':('volume',Fraction(1)),
    's':('tempo',Fraction(1)), 'min':('tempo',Fraction(60)), 'h':('tempo',Fraction(3600)),
}
ALIASES={k:k for k in UNIDADES}
for _u,_nomes in {
    'mm':('milímetro','milímetros','milimetro','milimetros'),
    'cm':('centímetro','centímetros','centimetro','centimetros'),
    'm':('metro','metros'), 'km':('quilômetro','quilômetros','quilometro','quilometros','kilômetro','kilômetros','kilometro','kilometros'),
    'mg':('miligrama','miligramas'), 'g':('grama','gramas'), 'kg':('quilograma','quilogramas','quilo','quilos'),
    'ml':('mililitro','mililitros'), 'l':('litro','litros'), 's':('segundo','segundos'), 'min':('minuto','minutos'), 'h':('hora','horas'),
}.items():
    ALIASES.update(dict.fromkeys(_nomes,_u))
CONTAGENS={'dois':2,'três':3,'tres':3,'quatro':4,'cinco':5,'seis':6,'sete':7,'oito':8,'nove':9,'dez':10}

def lista_numeros(s):
    partes=re.split(r'\s*;\s*|,\s+|\s+e\s+',s.strip(),flags=re.I)
    if not 2<=len(partes)<=30 or any(not re.fullmatch(NUM,p.strip()) for p in partes):raise CalculoInvalido('Lista ambígua ou fora do limite.')
    return [valor(p.strip()) for p in partes]

def resposta_local(p):
    """Retorna (texto, categoria) apenas para pedidos completos de gramática restrita."""
    if not isinstance(p,str) or len(p)>500:return None
    p=p.strip();p=re.sub(r'\s+Mostre o c[aá]lculo e o resultado\.?$', '',p,flags=re.I).rstrip(' .?')
    m=re.fullmatch(r'Calcule\s+a\s+m[eé]dia\s+(?:dos|de)\s+(?:(\d{1,2}|dois|tr[eê]s|quatro|cinco|seis|sete|oito|nove|dez)\s+)?n[uú]meros\s*:\s*(.+)',p,re.I)
    if m:
        vals=lista_numeros(m[2]);n=len(vals)
        if m[1] and (int(m[1]) if m[1].isdigit() else CONTAGENS[m[1].lower()])!=n:return None
        total=sum(vals,Fraction());return f'Cálculo local verificado: ({" + ".join(map(exibir,vals))}) / {n} = {exibir(total)} / {n} = {exibir(total/n)}.','média calculada localmente'
    m=re.fullmatch(r'(?:Calcule\s+|Quanto\s+[eé]\s+)('+NUM+r')\s*%\s+de\s+('+NUM+r')',p,re.I)
    if m:
        a,b=map(valor,m.groups());return f'Cálculo local verificado: {exibir(a)}% de {exibir(b)} = {exibir(a*b/100)}.','porcentagem calculada localmente'
    m=re.fullmatch(r'Calcule\s+(?:o\s+)?desconto\s+de\s+('+NUM+r')\s*%\s+(?:sobre|em)\s+(?:R\$\s*)?('+NUM+r')',p,re.I)
    if m:
        a,b=map(valor,m.groups())
        if not 0<=a<=100 or b<0: return 'Desconto inválido: use percentual de 0 a 100 e valor não negativo.','entrada inválida'
        d=a*b/100;return f'Cálculo local verificado: desconto = {exibir(d)}; valor após desconto = {exibir(b-d)}.','desconto calculado localmente'
    m=re.fullmatch(r'Resolva\s+(?:a\s+equaç[aã]o\s+)?('+NUM+r')\s*x\s*([+-])\s*([0-9]{1,12}(?:[.,][0-9]{1,8})?)\s*=\s*('+NUM+r')',p,re.I)
    if m:
        a,b,c=map(valor,(m[1],m[3],m[4]));b=b if m[2]=='+' else -b
        if not a:return ('Equação sem solução.' if b!=c else 'Equação com infinitas soluções.'),'equação conferida localmente'
        x=(c-b)/a;return f'Cálculo local verificado: {exibir(a)}x = {exibir(c-b)}; x = {exibir(x)}.','equação conferida localmente'
    m=re.fullmatch(r'Converta\s+('+NUM+r')\s*([a-záéíóúâêôãõç]+)\s+(?:para|em)\s+([a-záéíóúâêôãõç]+)',p,re.I)
    if m:
        n=valor(m[1]);u,w=(ALIASES.get(m[i].casefold()) for i in (2,3))
        if u is None or w is None:return None
        a,b=UNIDADES[u],UNIDADES[w]
        if a[0]!=b[0]:return 'Unidades de grandezas diferentes; não é possível converter.','entrada inválida'
        return f'Conversão local verificada: {exibir(n)} {u} = {exibir(n*a[1]/b[1])} {w}.','conversão calculada localmente'
    m=re.fullmatch(r'(?:Calcule\s*:?\s*|Quanto\s+[eé]\s+)([0-9.,()+*/×÷−\- \t]+)',p,re.I)
    if m and any(x in m[1] for x in '+-*/×÷−'):
        return f'Cálculo local verificado: {m[1]} = {exibir(calcular(m[1]))}.','aritmética calculada localmente'
    return None

def media_direta(pergunta,cancelar=None):
    # Nome antigo mantido: o motor 16.0 R1 já chama este ponto antes das rotas de IA.
    if not enabled() or (cancelar is not None and cancelar.is_set()):return None
    try:
        r=resposta_local(pergunta)
    except ZeroDivisionError:r=('Divisão por zero não é definida.','entrada inválida')
    except (CalculoInvalido,ValueError,OverflowError):return None
    if r is None:return _media_r1(pergunta,cancelar)
    if cancelar is not None and cancelar.is_set():return None
    texto,evento=r;registrar([evento]);return texto

# Verifica somente transcrição numérica inequívoca após um único print de expressão
# aritmética literal. AST é inspecionada; o código gerado nunca é executado.
def exemplo_python(resposta):
    blocos=list(FENCE.finditer(resposta))
    if len(re.findall(r'^```',resposta,re.M))!=2*len(blocos):return None
    if len(blocos)!=2:return None
    a,b=blocos
    if a.group(1).strip().lower() not in {'python','py','python3'} or b.group(1).strip().lower() not in {'text','txt','output','plaintext'}:return None
    if len(a.group(2))>300 or not re.fullmatch(r'\s*'+NUM+r'\s*',b.group(2)):return None
    try:tree=ast.parse(a.group(2))
    except (SyntaxError,ValueError,RecursionError):return None
    if len(tree.body)!=1 or not isinstance(tree.body[0],ast.Expr):return None
    call=tree.body[0].value
    if not isinstance(call,ast.Call) or not isinstance(call.func,ast.Name) or call.func.id!='print' or len(call.args)!=1 or call.keywords:return None
    # Inteiros apenas: não simular arredondamento IEEE754, divisão ou floats Python.
    expr=ast.get_source_segment(a.group(2),call.args[0]) or ''
    if not re.fullmatch(r'[0-9()+*\- \t]+',expr):return None
    try:
        val=calcular(expr);out=valor(b.group(2).strip())
    except (ValueError,ZeroDivisionError,OverflowError):return None
    return val==out,exibir(val)

def verificar(pergunta,resposta,cancelar=None):
    if not enabled() or not isinstance(pergunta,str) or not isinstance(resposta,str) or pergunta.lstrip().startswith('/') or len(pergunta)>12000 or len(resposta)>50000 or (cancelar is not None and cancelar.is_set()):return resposta
    r=_verificar_r1(pergunta,resposta,cancelar)
    if cancelar is not None and cancelar.is_set():return resposta
    # Não reescrever transcrição: pode ser um erro intencional. Só avisar.
    e=exemplo_python(resposta) if re.search(r'\bpython\b',pergunta,re.I) else None
    if e is None:return r
    ok,esperado=e
    with LOCK:
        global ULTIMO
        evento='exemplo Python conferido' if ok else 'exemplo Python divergente'
        CONT[evento]+=1;ULTIMO+='; '+evento
    if ok:return r
    return r+'\n\nVerificador 16.1: o print aritmético literal indica '+esperado+'; a saída numérica apresentada diverge. Nenhum código foi executado.'

def status():
    with LOCK:
        return ('Verificador 16.2 — '+('ativo' if enabled() else 'desativado')+'\nÚltima verificação: '+ULTIMO+'\nContadores da sessão: '+(', '.join(f'{k}={v}' for k,v in sorted(CONT.items())) or 'nenhum')+'\nEscopo: aritmética explícita, porcentagem, desconto, médias de 2 a 30 números, equações ax+b=c, conversões simples, sintaxe Python e exemplos restritos de print inteiro. Não verifica fatos ou lógica geral.\nSkills de sintaxe preservada; revisão na saída do Programador individual e modalidade local do Verificador; workers inalterados. Sem execução de código gerado ou gravação de perguntas/respostas. MAESTRO_VERIFICADOR_16=0 desativa.')

def autoteste():
    try:
        assert 'OK' in _autoteste_r1()
        assert calcular('(10+20)*3/2')==45
        assert resposta_local('Calcule 15% de 200')[0].endswith('30.')
        assert resposta_local('Calcule a média de números: 2, 4 e 6')[0].endswith('4.')
        assert resposta_local('Resolva a equação 9x + 14 = 77')[0].endswith('7.')
        assert resposta_local('Converta 2,5 km para m')[0].endswith('2500 m.')
        assert resposta_local('Converta 2,5 km para metros.')[0].endswith('2500 m.')
        assert exemplo_python('```python\nprint(2+3)\n```\n```output\n8\n```')==(False,'5')
    except Exception:return 'Autoteste 16.2: FALHA.'
    return 'Autoteste 16.2: OK — aritmética, porcentagem, média, equação, conversão e exemplo Python; nenhum código gerado executado.'

# 16.2: integração na fronteira do motor, não altera os workers ou as citações.
_DESLIGADO_AGENTE={'0','false','off','nao','não','desligado'}

def agentes_ativos(modelo,modo):
    return enabled() and modelo=='qwen3:1.7b' and modo in ('rapido','detalhado') and all(os.environ.get(k,'1').strip().casefold() not in _DESLIGADO_AGENTE for k in ('MAESTRO_LANGCHAIN_ATIVO','MAESTRO_LANGGRAPH_ATIVO'))

def agente_local(pergunta,modelo,modo,cancelar=None):
    """Novas modalidades explícitas; não intercepta o Verificador documental."""
    if not isinstance(pergunta,str) or len(pergunta)>12000:return None
    m=re.fullmatch(r'/agente[ \t]+verificador[ \t]+(c[aá]lculo|python)[ \t]*:[ \t]*(.+)',pergunta.strip(),re.I|re.S)
    if not m:return None
    if not enabled():return None
    if not agentes_ativos(modelo,modo):return 'Modalidade local do agente Verificador indisponível: agentes desativados ou configuração incompatível.'
    if cancelar is not None and cancelar.is_set():return None
    pedido=m[2].strip()
    if m[1].casefold()=='python':
        if len(pedido)>12000:return 'Código fora do limite de análise estática.'
        try:ast.parse(pedido);ok=True
        except (SyntaxError,ValueError,RecursionError):ok=False
        if cancelar is not None and cancelar.is_set():return None
        registrar(['agente verificador: sintaxe válida' if ok else 'agente verificador: sintaxe inválida'])
        return 'Agente Verificador — análise local: sintaxe '+('válida' if ok else 'inválida')+'. Código não executado; não certifica lógica ou funcionamento.'
    try:r=resposta_local(pedido)
    except ZeroDivisionError:r=('Divisão por zero não é definida.','entrada inválida')
    except (ValueError,OverflowError):r=None
    if cancelar is not None and cancelar.is_set():return None
    if r is None:return 'Agente Verificador — cálculo não reconhecido. Use, por exemplo, /agente verificador calculo: Calcule 15% de 200. Nenhum modelo consultado.'
    texto,evento=r;registrar(['agente verificador: '+evento]);return 'Agente Verificador — '+texto


def revisar_programador(pergunta,resposta,cancelar=None,automatico=False):
    """Só saída identificada do Programador individual. Fontes, equipes e falhas intocadas."""
    if not enabled() or not isinstance(pergunta,str) or not isinstance(resposta,str) or len(pergunta)>1200 or len(resposta)>50000 or (cancelar is not None and cancelar.is_set()):return resposta
    prefixo='Agente programador — resposta do Qwen, sem verificação documental. Código sugerido não foi executado.\n\n'
    if automatico:
        prefixo='Seleção automática: Programador\n\n'+prefixo
        pedido=pergunta.strip()
    else:
        m=re.fullmatch(r'/agente[ \t]+programador[ \t]+(.+)',pergunta.strip(),re.I|re.S)
        if not m:return resposta
        pedido=m[1].strip()
    if not resposta.startswith(prefixo):return resposta
    corpo=resposta[len(prefixo):]
    if not corpo.strip():return resposta
    # Pedidos com fonte/arquivo ou contexto pessoal ficam fora da revisão automática.
    if re.search(r'\b(pdf|rag|hist[oó]rico|documentos?|arquivos?|anexos?|meus?|minhas?|biblioteca|fonte[s]?)\b',pedido,re.I):return resposta
    # Verificação somente estática, sem mudar o texto de código nem o modelo.
    r=verificar(pedido,corpo,cancelar)
    if cancelar is not None and cancelar.is_set():return resposta
    with LOCK:
        global ULTIMO
        CONT['saídas do Programador revisadas']+=1
        ULTIMO='Programador: '+ULTIMO
    return prefixo+r

# 16.3: revisão conservadora e supervisor para criação explícita e autocontida.
import json
import tempfile
from pathlib import Path
import sqlite3
import unicodedata

_STATUS_162=status
_TESTE_162=autoteste
_REV_162=revisar_programador
PREFIXO_163='Agente programador — resposta do Qwen, sem verificação documental. Código sugerido não foi executado.\n\n'
REGISTRO_163=Path(__file__).resolve().parent/'maestro_erros_16_3.json'
REG_LOCK=threading.Lock()
CATEGORIAS_163={'bloco incompleto','sem código Python','sintaxe inválida','média sem divisão reconhecida','exemplo ausente','modelo especializado','rota anterior','modelo bloqueado','modelo indisponível','modelo local fixo','revisão sem problema detectado'}
ERRO_REG_163=False

def _normal_163(s):
    return ''.join(c for c in unicodedata.normalize('NFD',s.casefold()) if not unicodedata.combining(c))

def _regular_163(p):
    if p.is_symlink():return False
    try:return p.is_file() and not (getattr(p.lstat(),'st_file_attributes',0)&1024)
    except OSError:return False

def _ler_registro_163():
    p=REGISTRO_163
    if not p.exists() and not p.is_symlink():return {}
    if not _regular_163(p) or p.stat().st_size>8192:raise ValueError('registro incompatível')
    d=json.loads(p.read_text(encoding='utf8'))
    if not isinstance(d,dict) or any(k not in CATEGORIAS_163 or type(n) is not int or not 0<=n<=10**9 for k,n in d.items()):raise ValueError('registro incompatível')
    return d

def _registrar_163(eventos):
    global ERRO_REG_163
    eventos=[e for e in eventos if e in CATEGORIAS_163]
    if not eventos:return
    with REG_LOCK:
        tmp=None
        try:
            d=_ler_registro_163()
            for e in eventos:d[e]=min(10**9,d.get(e,0)+1)
            fd,tmp=tempfile.mkstemp(prefix='.maestro163_',dir=REGISTRO_163.parent)
            with os.fdopen(fd,'w',encoding='utf8') as f:json.dump(d,f,ensure_ascii=False,sort_keys=True);f.flush();os.fsync(f.fileno())
            os.replace(tmp,REGISTRO_163);tmp=None;ERRO_REG_163=False
        except (OSError,ValueError,TypeError):ERRO_REG_163=True
        finally:
            if tmp is not None:
                try:os.unlink(tmp)
                except OSError:pass

def _feedback_163():
    # Somente agregados; não usa o método Skills que grava eventos.
    p=REGISTRO_163.parent/'maestro_avaliacoes_11i.sqlite3'
    if not _regular_163(p):return 'Avaliações agregadas: indisponíveis.'
    try:
        c=sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True,timeout=1)
        try:
            c.execute('PRAGMA trusted_schema=OFF');c.execute('PRAGMA query_only=ON')
            if c.execute('PRAGMA application_id').fetchone()[0]!=0x4D313149:raise ValueError()
            a,b=c.execute('SELECT COALESCE(SUM(voto=1),0),COALESCE(SUM(voto=0),0) FROM avaliacoes').fetchone()
        finally:c.close()
        return f'Avaliações agregadas (somente leitura): positivas={a}, negativas={b}; não alteram prompts nem treinam pesos.'
    except (sqlite3.Error,OSError,ValueError):return 'Avaliações agregadas: indisponíveis.'

def _pedido_163(pergunta):
    if not isinstance(pergunta,str) or len(pergunta)>1200:return None
    m=re.fullmatch(r'/agente[ \t]+programador[ \t]+(.+)',pergunta.strip(),re.I|re.S)
    if not m:return None
    p=m[1].strip();n=_normal_163(p)
    if not re.match(r'^(crie|escreva|implemente|desenvolva)\b',n) or not re.search(r'\bpython\b',n):return None
    if re.search(r'\b(pdf|rag|historico|documentos?|arquivos?|anexos?|meus?|minhas?|biblioteca|fontes?|internet|site|web|projeto|banco|sqlite|api|execute|instale|apague|altere|anterior|senha|credenciais)\b',n):return None
    return p

def _media_fixa_163(p):
    # Modelo de código fixo apenas para o pedido inequívoco que falhou na 16.2.
    n=_normal_163(p).strip().rstrip('.')
    return bool(re.fullmatch(r'(?:crie|escreva) um programa(?: python completo| completo(?: em)? python|(?: em)? python) para calcular a media de (?:cinco|5) numeros(?: e apresente um exemplo)?',n))

MODELO_MEDIA_163='''Programa Python (modelo local fixo):
```python
numeros = []
for i in range(5):
    while True:
        try:
            numero = float(input(f"Digite o número {i+1}: "))
            numeros.append(numero)
            break
        except ValueError:
            print("Digite um número válido.")
media = sum(numeros) / len(numeros)
print(f"A média é: {media}")
```
Exemplo: 10, 20, 30, 40 e 50. Soma = 150; média = 30.
O laço recebe cinco números; sum soma os valores e len informa a quantidade. O código foi escrito como modelo fixo e não foi executado.'''

def _problemas_163(p,corpo):
    if len(corpo)>50000:return ['bloco incompleto']
    blocos=list(FENCE.finditer(corpo));eventos=[]
    if len(re.findall(r'^```',corpo,re.M))!=2*len(blocos):return ['bloco incompleto']
    codigos=[b.group(2) for b in blocos if b.group(1).strip().casefold() in {'python','py','python3'}]
    if not codigos:return ['sem código Python']
    for codigo in codigos:
        if not codigo.strip() or len(codigo)>12000:eventos.append('bloco incompleto');continue
        try:ast.parse(codigo)
        except (SyntaxError,ValueError,RecursionError):eventos.append('sintaxe inválida')
    if _media_fixa_163(p) and not eventos:
        # Heurística restrita: exige uma divisão explícita e saída; não certifica algoritmo.
        trees=[ast.parse(c) for c in codigos]
        nodes=[n for t in trees for n in ast.walk(t)]
        if not any(isinstance(n,ast.BinOp) and isinstance(n.op,ast.Div) for n in nodes):eventos.append('média sem divisão reconhecida')
        if not any(isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='print' for n in nodes):eventos.append('bloco incompleto')
        if 'exemplo' in _normal_163(p) and not re.search(r'\bexemplo\b',_normal_163(corpo)):eventos.append('exemplo ausente')
    return list(dict.fromkeys(eventos))

def programar_163(pergunta,modelo,modo,cancelar,responder_antigo,iniciar=None):
    p=_pedido_163(pergunta)
    def cancelado():return cancelar is not None and cancelar.is_set()
    if cancelado():return 'Geração interrompida.'
    if p is None or not agentes_ativos(modelo,modo):return responder_antigo(pergunta,modelo,modo)
    if modo!='detalhado':return responder_antigo(pergunta,modelo,modo)
    # Reutiliza exatamente o supervisor R2 e suas proteções; não ignora exceção de exclusividade.
    from maestro_modelos_15 import responder as especializado, Cancelado
    instrucao=('Você é o agente Programador. Responda em português do Brasil. Entregue um programa completo em um bloco ```python fechado, '
               'depois explique e dê exemplo se solicitado. Não invente código original fornecido. Não afirme que executou ou testou o programa. '
               'Não execute ferramentas nem acesse arquivos. Se não puder entregar o programa, informe a limitação.')
    try:r=especializado(p,[{'role':'system','content':instrucao},{'role':'user','content':p}],modelo,modo,cancelar,iniciar)
    except Cancelado:raise
    except Exception:
        # O supervisor pode bloquear fallback quando a liberação do Ollama não é confirmada.
        _registrar_163(['modelo bloqueado']);return 'Programador: supervisor bloqueou a geração; nenhuma nova tentativa iniciada.'
    if cancelado():return 'Geração interrompida.'
    if r is None:
        _registrar_163(['modelo indisponível','rota anterior'])
        # A rota anterior é autorizada pelo supervisor ao retornar None.
        return responder_antigo(pergunta,modelo,modo)
    _registrar_163(['modelo especializado'])
    return PREFIXO_163+r

def revisar_programador(pergunta,resposta,cancelar=None,automatico=False):
    # Mantém o comportamento antigo para equipes, consultas de arquivos e outros pedidos.
    r=_REV_162(pergunta,resposta,cancelar,automatico)
    if not enabled() or (cancelar is not None and cancelar.is_set()) or automatico:return r
    p=_pedido_163(pergunta)
    if not p or not isinstance(resposta,str) or not resposta.startswith(PREFIXO_163):return r
    corpo=resposta[len(PREFIXO_163):];eventos=_problemas_163(p,corpo)
    if cancelar is not None and cancelar.is_set():return resposta
    _registrar_163(eventos or ['revisão sem problema detectado'])
    if not eventos:return r
    if _media_fixa_163(p):
        _registrar_163(['modelo local fixo']);registrar(['Programador: modelo local fixo após falha'])
        return 'Agente Programador — a geração anterior apresentou: '+', '.join(eventos)+'. Substituída por modelo local fixo para este pedido específico.\n\n'+MODELO_MEDIA_163
    return r+'\n\nVerificador 16.3: '+', '.join(eventos)+'. Programa não certificado; nenhuma execução realizada.'

def status():
    s=_STATUS_162().replace('Verificador 16.2','Verificador 16.3',1)
    s=s.replace('Sem execução de código gerado ou gravação de perguntas/respostas.','Sem execução de código gerado ou gravação de perguntas/respostas.')
    with REG_LOCK:
        try:d=_ler_registro_163();reg=', '.join(f'{k}={v}' for k,v in sorted(d.items())) or 'nenhum'
        except (ValueError,OSError):reg='indisponível'
    return s+'\nProgramador explícito: supervisor R2 em modo detalhado para criação Python autocontida; rota anterior nos outros casos.\nRegistro permanente de categorias (sem conteúdo): '+reg+(' (falha de gravação)' if ERRO_REG_163 else '')+'\n'+_feedback_163()

def autoteste():
    try:
        assert 'OK' in _TESTE_162()
        assert _media_fixa_163('Crie um programa Python para calcular a média de cinco números e apresente um exemplo.')
        assert _problemas_163('Crie um programa Python','```python\nprint(2+2)')==['bloco incompleto']
        assert not _problemas_163('Crie um programa Python para calcular a média de cinco números e apresente um exemplo.',MODELO_MEDIA_163)
    except Exception:return 'Autoteste 16.3: FALHA.'
    return 'Autoteste 16.3: OK — regressão 16.2, análise de blocos e modelo fixo; nenhum código gerado executado, sem consulta ao Ollama.'
