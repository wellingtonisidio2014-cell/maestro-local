from maestro_agentes import ROTAS

def supervisor(ts):
    if type(ts) is not list or not 1<=len(ts)<=4: raise ValueError('Quantidade invalida')
    for t in ts:
        if type(t) is not dict or t.get('tipo') not in ROTAS or t.get('modo') not in ('rapido','detalhado'): raise ValueError('Tarefa invalida')
        tipo=t['tipo']; keys={'tipo','modo'} if tipo=='projetos' else {'tipo','modo','pergunta'}
        if tipo=='documental' and 'busca' in t:
            keys.add('busca')
            if t['busca'] not in ('palavras','hibrida'): raise ValueError('Busca invalida')
        if set(t)!=keys: raise ValueError('Campos invalidos')
        if tipo!='projetos' and (not isinstance(t['pergunta'],str) or not 1<=len(t['pergunta'].strip())<=300): raise ValueError('Pergunta invalida')
    return [dict(t) for t in ts]

def planejador(ts):
    return [{'etapa':i,'agente':ROTAS[t['tipo']],'consulta':dict(t),'ferramentas':[t['tipo']]} for i,t in enumerate(supervisor(ts),1)]
