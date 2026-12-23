# -*- coding: utf-8 -*-
"""Habilidades locais fixas, sem execução de código recebido ou escrita."""
from fractions import Fraction as F
import re,os
# ID, nome, alternativas de palavras, parâmetros, fórmula, casos independentes.
CAT={
 'retangulo':('Área retangular',({'area','retangular'},{'area','retangulo'}),('comprimento','largura'),'comprimento × largura',(((10,5),50),((2,4),8))),
 'triangulo':('Área triangular',({'area','triangular'},{'area','triangulo'}),('base','altura'),'base × altura / 2',(((10,5),25),((3,2),3))),
 'celsius':('Conversão Celsius/Fahrenheit',({'celsius','fahrenheit'},),('celsius',),'C × 9/5 + 32',(((0,),32),((100,),212))),
 'fahrenheit':('Conversão Fahrenheit/Celsius',({'celsius','fahrenheit'},),('fahrenheit',),'(F − 32) × 5/9',(((32,),0),((212,),100))),
 'salario':('Salário reajustado',({'salario','aumento'},{'salario','reajuste'}),('salario','taxa'),'salário × (1 + taxa/100); não é salário líquido',(((1000,15),1150),((2000,10),2200))),
 'desconto':('Desconto percentual',({'desconto','percentual'},{'desconto','porcentagem'}),('preco','taxa'),'preço final = preço × (1 − taxa/100)',(((200,15),170),((100,20),80))),
 'media':('Média aritmética',({'media','numeros'},{'media','aritmetica'}),('numeros',),'soma / quantidade',(((2,4,6),4),((1,3),2))),
 'quadrado':('Área quadrada',({'area','quadrado'},{'area','quadrangular'}),('lado',),'lado × lado',(((4,),16),((3,),9))),
 'perimetro':('Perímetro retangular',({'perimetro','retangulo'},{'perimetro','retangular'}),('comprimento','largura'),'2 × (comprimento + largura)',(((10,5),30),((3,2),10))),
 'km_m':('Conversão km para metros',({'quilometros','metros'},{'km','metros'}),('km',),'km × 1000',(((2,),2000),((0,),0))),
 'm_km':('Conversão metros para km',({'quilometros','metros'},{'km','metros'}),('metros',),'metros / 1000',(((2000,),2),((500,),F(1,2)))),
}

def enabled():return os.getenv('MAESTRO_HABILIDADES_174','1').strip().casefold() not in {'0','off','false','nao','não'}

def number(x):
    s=str(x)
    if isinstance(x,F):return x
    if not re.fullmatch(r'[+-]?\d{1,10}(?:[.,]\d{1,6})?',s):raise ValueError('Número fora do formato ou limite.')
    return F(s.replace(',','.'))

def calculate(key,values):
    if key not in CAT or not 1<=len(values)<=50:raise ValueError('Habilidade ou quantidade inválida.')
    a=tuple(number(v) for v in values)
    if key!='media' and len(a)!=len(CAT[key][2]):raise ValueError('Quantidade de valores inválida.')
    if key in {'retangulo','triangulo','salario','desconto','quadrado','perimetro','km_m','m_km'} and min(a)<0:raise ValueError('Valor negativo não permitido.')
    if key=='desconto' and a[1]>100:raise ValueError('Desconto acima de 100%.')
    if key=='retangulo':return a[0]*a[1]
    if key=='triangulo':return a[0]*a[1]/2
    if key=='celsius':return a[0]*9/5+32
    if key=='fahrenheit':return (a[0]-32)*5/9
    if key=='salario':return a[0]*(1+a[1]/100)
    if key=='desconto':return a[0]*(1-a[1]/100)
    if key=='media':return sum(a)/len(a)
    if key=='quadrado':return a[0]**2
    if key=='perimetro':return 2*sum(a)
    if key=='km_m':return a[0]*1000
    if key=='m_km':return a[0]/1000
    raise ValueError('Habilidade desconhecida.')

def verified(key):
    return all(calculate(key,args)==expected for args,expected in CAT[key][4])

def select(q,tokens):
    # Uma intenção inequívoca; conversões exigem direção explícita.
    t=tokens(q);n=q.casefold()
    # A regra não deve assumir escala, unidades especiais ou requisitos compostos.
    if t & {'hectare','hectares','centimetros','milimetros','cm','mm','escala','conversao','convertendo','arredondamento','aproximacao'} and not {'celsius','fahrenheit'}<=t and not ({'quilometros','metros'}<=t or {'km','metros'}<=t):return None
    candidates=[k for k,(_,patterns,_,_,_) in CAT.items() if any(p<=t for p in patterns)]
    if {'celsius','fahrenheit'}<=t:
        direction=re.search(r'\b(celsius|fahrenheit)\s+(?:em|para)\s+(celsius|fahrenheit)\b',n)
        candidates=[k for k in candidates if k not in ('celsius','fahrenheit') or (direction and direction[1]==k and direction[1]!=direction[2])]
    if 'km_m' in candidates or 'm_km' in candidates:
        direction=re.search(r'\b(km|quil[oô]metros|metros)\s+(?:em|para)\s+(km|quil[oô]metros|metros)\b',n)
        target=None
        if direction and direction[1]!=direction[2]:target='m_km' if direction[1]=='metros' and direction[2]!='metros' else 'km_m' if direction[2]=='metros' and direction[1]!='metros' else None
        candidates=[k for k in candidates if k not in ('km_m','m_km') or k==target]
    # Evita ensinar fórmula de área quadrada a quadriláteros genéricos.
    if 'quadrangular' in t and 'quadrado' not in t:candidates=[k for k in candidates if k!='quadrado']
    return candidates[0] if len(candidates)==1 else None

def hint(key):
    if not verified(key):raise ValueError('Autoteste da habilidade falhou.')
    name,_,params,formula,cases=CAT[key]
    examples='; '.join(', '.join(map(str,args))+' → '+str(calculate(key,args)) for args,_ in cases)
    return 'Experiência de assunto semelhante aprovada; regra fixa validada por habilidade local '+name+': '+formula+'. Exemplos calculados ('+', '.join(params)+'): '+examples+'. Confira unidades e entradas válidas; não execute código recebido.'

def approved_keys(rows,tokens):
    return {k for r in rows if r['categoria']=='programador' for k in [select(r['pergunta'],tokens)] if k and verified(k)}

def command(arg,rows,tokens):
    if arg=='habilidades':
        approved=approved_keys(rows,tokens)
        return 'Habilidades locais fixas (não são receitas instaladas na biblioteca):\n'+'\n'.join(k+' | '+v[0]+' | '+('validada' if verified(k) else 'falhou')+' | '+('experiência aprovada' if k in approved else 'sem experiência aprovada') for k,v in CAT.items())
    if arg.startswith('habilidade '):
        parts=arg.split();key=parts[1] if len(parts)>1 else ''
        try:
            if not verified(key):raise ValueError('Autoteste falhou.')
            return CAT[key][0]+': '+str(calculate(key,parts[2:]))+' (cálculo local exato; não grava memória).'
        except (KeyError,ValueError,ZeroDivisionError):return 'Entrada inválida. Use /equipe171 memoria habilidades para os IDs; valores separados por espaço.'
    return None

# Converte somente matemática simples reconhecida, fora de código. Sem renderizador externo.
_MATH=re.compile(r'\$\$([^\n$]{1,240})\$\$|(?<!\$)\$([^\n$]{1,240})\$(?!\$)|\\\(([^\n]{1,240}?)\\\)|\\\[([^\n]{1,240}?)\\\]')
def plain_math(s):
    def convert(m):
        expr=next(x for x in m.groups() if x is not None).strip()
        expr=re.sub(r'\\text\s*\{([\w À-ÿ]+)\}',r'\1',expr)
        expr=expr.replace(r'\times','×').replace(r'\cdot','×').replace(r'\div','÷')
        expr=re.sub(r'\\(?:d?frac)\{([^{}\\]+)\}\{([^{}\\]+)\}',r'(\1) / (\2)',expr)
        if re.fullmatch(r'[\w À-ÿ=+×÷*/().,²³−-]+',expr) and re.search(r'[=×÷*/+]',expr) and not re.search(r'\\|[{}]',expr):return expr
        return m[0]
    # Qualquer cerca de código ou trecho inline é intocado.
    chunks=re.split(r'(```[\s\S]*?(?:```|\Z)|`[^`\n]*`)',s)
    return ''.join(x if i%2 else _MATH.sub(convert,x) for i,x in enumerate(chunks))

# Teste estático de expressões aritméticas simples para áreas e perímetro.
# Não interpreta o programa inteiro; formas não reconhecidas são inconclusivas.
def check_formula(q,answer,tokens):
    import ast
    key=select(q,tokens)
    if re.search(r'\d|\b(?:desconto|acrescimo|dobro|metade|converta|multiplique|arredonde)\b',q.casefold()):return None
    if key not in {'retangulo','triangulo','quadrado','perimetro'} or not isinstance(answer,str) or len(answer)>50000:return None
    blocks=re.findall(r'^```(?:python|py|python3)\s*\n(.*?)^```[ \t]*$',answer,re.M|re.S)
    if len(blocks)!=1 or len(blocks[0])>4000:return None
    try:tree=ast.parse(blocks[0])
    except (SyntaxError,ValueError,RecursionError):return None
    params=CAT[key][2];result='perimetro' if key=='perimetro' else 'area'
    # Aceita somente entradas float/int(input(...)), uma atribuição de resultado,
    # e uma chamada print simples. Nenhuma função do programa é chamada.
    if len(tree.body)!=len(params)+2:return None
    for node,param in zip(tree.body,params):
        if not isinstance(node,ast.Assign) or len(node.targets)!=1 or not isinstance(node.targets[0],ast.Name) or node.targets[0].id!=param:return None
        c=node.value
        if not isinstance(c,ast.Call) or not isinstance(c.func,ast.Name) or c.func.id not in {'float','int'} or len(c.args)!=1 or c.keywords:return None
        c=c.args[0]
        if not isinstance(c,ast.Call) or not isinstance(c.func,ast.Name) or c.func.id!='input' or c.keywords or len(c.args)>1 or any(not isinstance(x,ast.Constant) or not isinstance(x.value,str) for x in c.args):return None
    node=tree.body[-2];last=tree.body[-1]
    if not isinstance(node,ast.Assign) or len(node.targets)!=1 or not isinstance(node.targets[0],ast.Name) or node.targets[0].id!=result:return None
    if not isinstance(last,ast.Expr) or not isinstance(last.value,ast.Call) or not isinstance(last.value.func,ast.Name) or last.value.func.id!='print':return None
    def arithmetic(n,env,depth=0):
        if depth>12:raise ValueError()
        if isinstance(n,ast.Name) and n.id in env:return env[n.id]
        if isinstance(n,ast.Constant) and type(n.value) in (int,float) and abs(n.value)<=1000:return number(n.value)
        if isinstance(n,ast.BinOp) and type(n.op) in (ast.Add,ast.Sub,ast.Mult,ast.Div,ast.Pow):
            a=arithmetic(n.left,env,depth+1);b=arithmetic(n.right,env,depth+1)
            if isinstance(n.op,ast.Add):return a+b
            if isinstance(n.op,ast.Sub):return a-b
            if isinstance(n.op,ast.Mult):return a*b
            if isinstance(n.op,ast.Div):return a/b
            if b==2:return a*a
        raise ValueError()
    try:
        for args,expected in CAT[key][4]:
            actual=arithmetic(node.value,dict(zip(params,map(F,args))))
            if actual!=expected:return False
    except (ValueError,ZeroDivisionError,OverflowError,RecursionError):return None
    return True
