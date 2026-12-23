import sqlite3,json
from contextlib import closing
class Auditoria:
    def __init__(self,path):
        self.path=path
        with closing(sqlite3.connect(path)) as c,c:
            c.execute('CREATE TABLE IF NOT EXISTS eventos(seq INTEGER PRIMARY KEY, id TEXT, evento TEXT, etapa INTEGER)')
    def registrar(self,r):
        with closing(sqlite3.connect(self.path)) as c,c:
            c.execute('INSERT INTO eventos(id,evento,etapa) VALUES (?,?,?)',(r['tarefa_id'],r['situacao'],r['etapa']))
