from typing import TypedDict
from uuid import uuid4
from langgraph.graph import StateGraph, START, END
from maestro_autorizacao import preparar
from maestro_retomada import carregar
class Estado(TypedDict):
    registro: dict
    restantes: int
class Coordenador:
    def __init__(self,executor,db,audit):
        self.executor,self.db,self.audit=executor,db,audit
        g=StateGraph(Estado)
        g.add_node('consulta',self.passo)
        g.add_edge(START,'consulta')
        g.add_conditional_edges('consulta',lambda s:'consulta' if s['registro']['situacao']=='executando' else END)
        self.g=g.compile()
    def gravar(self,r):
        self.db.salvar(r); self.audit.registrar(r)
    def passo(self,s):
        r=s['registro']; t=r['plano'][r['etapa']]; n=s['restantes']-1
        r['situacao']='executando'; self.gravar(r)
        try:
            d=self.executor(t)
            if not isinstance(d,dict): raise ValueError('Resultado invalido')
            r['resultados'].append({'tipo':t['tipo'],'estado':'ok','dados':d}); r['etapa']+=1
            r['situacao']='concluido' if r['etapa']==len(r['plano']) else ('pausado' if n==0 else 'executando')
        except Exception:
            r['situacao']='falha'
        self.gravar(r)
        return {'registro':r,'restantes':n}
    def rodar(self,r,limite):
        if type(limite)!=int or not 1<=limite<=4: raise ValueError('Limite invalido')
        return self.g.invoke({'registro':r,'restantes':limite})['registro']
    def consultar(self,tarefas,limite,autorizado=False):
        if autorizado is not True: raise ValueError('Autorizacao obrigatoria')
        r={'tarefa_id':uuid4().hex,'situacao':'pausado','etapa':0,'plano':preparar(tarefas),'resultados':[]}
        return self.rodar(r,limite)
    def retomar(self,i,limite,autorizado=False):
        return self.rodar(carregar(self.db,i,autorizado),limite)
