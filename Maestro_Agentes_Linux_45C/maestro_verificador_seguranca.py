from maestro_planejamento import planejador

def conferir_permissoes(ts,plano):
    if plano!=planejador(ts): raise ValueError('Plano divergente')
    return True

def conferir_citacao(t,fonte,esp,plano):
    conferir_permissoes([t],plano)
    if not isinstance(fonte,dict) or not fonte.get('referencia') or not fonte.get('texto'): return 'nao conferida'
    r=esp.executar_plano([t],plano)
    return 'conferida' if any(f==fonte for f in r['resultados'][0]['fontes']) else 'nao conferida'
