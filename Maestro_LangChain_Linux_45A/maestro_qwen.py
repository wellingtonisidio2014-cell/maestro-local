from langchain_core.runnables import RunnableLambda
from maestro_ferramentas import validar
import maestro_historico, maestro_documental

def cadeia(tipo):
    if tipo not in ('historico','documental'): raise ValueError('Rota invalida')
    return RunnableLambda(validar) | RunnableLambda({'historico':maestro_historico.consultar,'documental':maestro_documental.consultar}[tipo])
