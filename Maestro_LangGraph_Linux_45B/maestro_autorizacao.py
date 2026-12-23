def preparar(tarefas):
    if not isinstance(tarefas,list) or not 1<=len(tarefas)<=4: raise ValueError('Plano invalido')
    for t in tarefas:
        if not isinstance(t,dict) or t.get('tipo') not in ('projetos','historico','documental','geral') or t.get('modo') not in ('rapido','detalhado'): raise ValueError('Consulta invalida')
        keys={'tipo','modo'} if t['tipo']=='projetos' else {'tipo','modo','pergunta'}
        if set(t)!=keys or ('pergunta' in t and (not isinstance(t['pergunta'],str) or not 1<=len(t['pergunta'].strip())<=300)): raise ValueError('Campos invalidos')
    return tarefas
