from maestro_verificador_seguranca import conferir_permissoes
class Especialistas:
    def __init__(self,tools): self.tools=tools
    def executar_plano(self,ts,plano):
        conferir_permissoes(ts,plano)
        out=[]
        for t in ts:
            if t['tipo'] not in ('historico','documental'): raise ValueError('Rota invalida')
            fs=self.tools[t['tipo']](dict(t))
            if not isinstance(fs,list) or any(not isinstance(f,dict) or not isinstance(f.get('referencia'),str) or not isinstance(f.get('texto'),str) or not f['referencia'] or not f['texto'] for f in fs): raise ValueError('Fontes invalidas')
            out.append({'tipo':t['tipo'],'fontes':fs})
        return {'estado':'concluido','resultados':out}
