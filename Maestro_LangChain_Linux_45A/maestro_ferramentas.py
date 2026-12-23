def validar(d):
    if set(d)!={'pergunta','modo','busca'} or not isinstance(d['pergunta'],str) or not 2<=len(d['pergunta'].strip())<=300 or d['modo'] not in ('rapido','detalhado') or d['busca']!='hibrida': raise ValueError('Entrada invalida')
    return d
