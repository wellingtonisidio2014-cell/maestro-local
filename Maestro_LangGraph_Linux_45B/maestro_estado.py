import sqlite3,json
from contextlib import closing
class EstadoSQLite:
    def __init__(self,path):
        self.path=path
        with closing(sqlite3.connect(path)) as c, c:
            c.execute('CREATE TABLE IF NOT EXISTS tarefas(id TEXT PRIMARY KEY, dados TEXT NOT NULL)')
    def salvar(self,r):
        with closing(sqlite3.connect(self.path)) as c,c:
            c.execute('INSERT OR REPLACE INTO tarefas VALUES (?,?)',(r['tarefa_id'],json.dumps(r,ensure_ascii=False)))
    def obter(self,i):
        with closing(sqlite3.connect(self.path)) as c:
            row=c.execute('SELECT dados FROM tarefas WHERE id=?',(i,)).fetchone()
        if not row: raise ValueError('ID inexistente')
        return json.loads(row[0])
