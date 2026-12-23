from maestro_verificador_seguranca import conferir_permissoes

def executar_plano(ts,plano,tools):
    conferir_permissoes(ts,plano)
    out=[]
    for t in ts:
        if t['tipo'] not in ('programacao','analise','projetos'): raise ValueError('Rota invalida')
        out.append({'tipo':t['tipo'],'dados':tools[t['tipo']](dict(t))})
    return out
