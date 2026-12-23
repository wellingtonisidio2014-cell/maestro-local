from pathlib import Path
import tempfile,sqlite3
from maestro_estado import EstadoSQLite
from maestro_auditoria import Auditoria
from maestro_coordenador import Coordenador
with tempfile.TemporaryDirectory() as d:
    p=Path(d); db=EstadoSQLite(p/'estado.db'); a=Auditoria(p/'audit.db'); chamadas=[]
    def executar(t):
        chamadas.append(t); return {'resposta':'simulada','fontes':[]}
    c=Coordenador(executar,db,a); t={'tipo':'geral','modo':'rapido','pergunta':'teste'}
    def rejeitar(f):
        try: f()
        except ValueError: return
        raise AssertionError('Deveria rejeitar')
    rejeitar(lambda:c.consultar([t],1)); rejeitar(lambda:c.consultar([dict(t,tipo='executar')],1,True))
    r=c.consultar([t,t],1,True); assert r['situacao']=='pausado' and len(chamadas)==1
    c=Coordenador(executar,EstadoSQLite(p/'estado.db'),a)
    rejeitar(lambda:c.retomar(r['tarefa_id'],1)); r=c.retomar(r['tarefa_id'],1,True)
    assert r['situacao']=='concluido' and len(chamadas)==2
    rejeitar(lambda:c.retomar(r['tarefa_id'],1,True))
    def falhar(t): raise RuntimeError('simulado')
    r=Coordenador(falhar,db,a).consultar([t,t],4,True); assert r['situacao']=='falha' and r['etapa']==0
    with sqlite3.connect(p/'audit.db') as conn: assert conn.execute('SELECT count(*) FROM eventos').fetchone()[0]==6
    print('OK: grafo real, pausa, retomada persistente, autorizacao, falha e auditoria simuladas')
