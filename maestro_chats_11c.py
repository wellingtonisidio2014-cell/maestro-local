"""Historicos de chat separados; fatos pessoais permanecem no banco legado."""
import sqlite3
from pathlib import Path
from esther import Memoria


class MemoriaChats(Memoria):
    def __init__(self, caminho=None, caminho_chats=None):
        if caminho is None:
            super().__init__()
        else:
            super().__init__(caminho)
        self.chat_id = 0
        try:
            self.chats = sqlite3.connect(caminho_chats or Path(__file__).with_name('maestro_chats_11c.sqlite3'))
            self.chats.execute('PRAGMA foreign_keys = ON')
            with self.chats:
                self.chats.execute('CREATE TABLE IF NOT EXISTS chats (id INTEGER PRIMARY KEY AUTOINCREMENT, titulo TEXT NOT NULL, criado_em TEXT DEFAULT CURRENT_TIMESTAMP)')
                self.chats.execute('CREATE TABLE IF NOT EXISTS mensagens (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL REFERENCES chats(id), papel TEXT NOT NULL, conteudo TEXT NOT NULL)')
                self.chats.execute('CREATE INDEX IF NOT EXISTS idx_mensagens_chat ON mensagens(chat_id,id)')
        except Exception:
            if hasattr(self, 'chats'):
                self.chats.close()
            super().fechar()
            raise

    def listar_chats(self):
        return [(0, 'Histórico original')] + self.chats.execute('SELECT id, titulo FROM chats ORDER BY id DESC').fetchall()

    def resumo_chats_11d(self):
        rows = self.chats.execute("SELECT id,titulo,date(criado_em,'localtime') FROM chats ORDER BY criado_em DESC,id DESC").fetchall()
        return self.chat_id, [(0, 'Histórico original', None)] + rows

    def renomear_11d(self, ident, titulo):
        titulo = ' '.join(titulo.split())
        if ident <= 0 or not titulo or len(titulo) > 80:
            raise ValueError('Título inválido ou histórico original protegido.')
        with self.chats:
            cur = self.chats.execute('UPDATE chats SET titulo=? WHERE id=?', (titulo,ident))
            if cur.rowcount != 1:
                raise ValueError('Chat não encontrado.')

    def excluir_11d(self, ident):
        if ident <= 0 or ident == self.chat_id:
            raise ValueError('Histórico original ou chat ativo protegido.')
        with self.chats:
            self.chats.execute('DELETE FROM mensagens WHERE chat_id=?', (ident,))
            cur = self.chats.execute('DELETE FROM chats WHERE id=?', (ident,))
            if cur.rowcount != 1:
                raise ValueError('Chat não encontrado.')

    def novo_chat(self):
        with self.chats:
            cur = self.chats.execute('INSERT INTO chats(titulo) VALUES (?)', ('Novo chat',))
            ident = cur.lastrowid
            self.chats.execute('UPDATE chats SET titulo=? WHERE id=?', (f'Chat {ident}', ident))
        self.chat_id = ident
        return ident, f'Chat {ident}'

    def abrir_chat(self, ident):
        if ident == 0:
            self.chat_id = 0
            return 0, 'Histórico original'
        row = self.chats.execute('SELECT id,titulo FROM chats WHERE id=?', (ident,)).fetchone()
        if row is None:
            raise ValueError('Chat não encontrado.')
        self.chat_id = row[0]
        return row

    def historico_recente(self, limite=8):
        if self.chat_id == 0:
            return super().historico_recente(limite)
        rows = self.chats.execute('SELECT papel,conteudo FROM mensagens WHERE chat_id=? ORDER BY id DESC LIMIT ?', (self.chat_id, limite)).fetchall()
        return [{'role': papel, 'content': texto} for papel, texto in reversed(rows)]

    def guardar_mensagem(self, papel, conteudo):
        if self.chat_id == 0:
            return super().guardar_mensagem(papel, conteudo)
        with self.chats:
            self.chats.execute('INSERT INTO mensagens(chat_id,papel,conteudo) VALUES (?,?,?)', (self.chat_id,papel,conteudo))

    def guardar_par(self, pergunta, resposta):
        if self.chat_id == 0:
            super().guardar_mensagem('user', pergunta)
            super().guardar_mensagem('assistant', resposta)
            return
        with self.chats:
            primeiro = not self.chats.execute('SELECT 1 FROM mensagens WHERE chat_id=? LIMIT 1', (self.chat_id,)).fetchone()
            self.chats.executemany('INSERT INTO mensagens(chat_id,papel,conteudo) VALUES (?,?,?)', [(self.chat_id,'user',pergunta),(self.chat_id,'assistant',resposta)])
            if primeiro:
                titulo = ' '.join(pergunta.splitlines()[0].split())[:60] if pergunta.strip() else ''
                if titulo:
                    self.chats.execute('UPDATE chats SET titulo=? WHERE id=? AND titulo=?', (titulo,self.chat_id,f'Chat {self.chat_id}'))

    def limpar_historico(self):
        if self.chat_id == 0:
            return super().limpar_historico()
        with self.chats:
            self.chats.execute('DELETE FROM mensagens WHERE chat_id=?', (self.chat_id,))

    # FASE11_0G: somente o último par de um chat novo pode ser regenerado.
    def ultimo_par_11g(self):
        if self.chat_id <= 0:
            return None
        rows = self.chats.execute(
            'SELECT id,papel,conteudo FROM mensagens WHERE chat_id=? ORDER BY id DESC LIMIT 2',
            (self.chat_id,)).fetchall()
        if len(rows) != 2 or rows[0][1] != 'assistant' or rows[1][1] != 'user':
            return None
        resposta, pergunta = rows
        return (self.chat_id, pergunta[0], resposta[0], pergunta[2], resposta[2])

    def contexto_11g(self, par):
        if par is None or self.ultimo_par_11g() != par:
            raise ValueError('A última resposta mudou. Reabra a conversa.')
        return ContextoAnterior11G(self, par)

    def salvar_versao_11g(self, par, nova):
        if not isinstance(nova, str) or not nova.strip():
            raise ValueError('Resposta vazia; versão anterior preservada.')
        with self.chats:
            self.chats.execute('BEGIN IMMEDIATE')
            if par is None or self.ultimo_par_11g() != par:
                raise ValueError('A conversa mudou; nenhuma resposta substituída.')
            if nova == par[4]:
                return False
            self.chats.execute('CREATE TABLE IF NOT EXISTS versoes_11g ('
                'id INTEGER PRIMARY KEY AUTOINCREMENT, mensagem_id INTEGER NOT NULL '
                'REFERENCES mensagens(id) ON DELETE CASCADE, conteudo TEXT NOT NULL, '
                'criado_em TEXT DEFAULT CURRENT_TIMESTAMP)')
            self.chats.execute('INSERT INTO versoes_11g(mensagem_id,conteudo) VALUES (?,?)', (par[2], par[4]))
            cur = self.chats.execute('UPDATE mensagens SET conteudo=? WHERE id=? AND chat_id=? AND papel=?',
                (nova, par[2], par[0], 'assistant'))
            if cur.rowcount != 1:
                raise ValueError('Resposta não localizada; alteração revertida.')
        return True

    def versoes_11g(self, par):
        if par is None or self.ultimo_par_11g() != par:
            raise ValueError('Somente a última resposta do chat ativo está disponível.')
        if not self.chats.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='versoes_11g'").fetchone():
            return []
        return self.chats.execute('SELECT criado_em,conteudo FROM versoes_11g WHERE mensagem_id=? ORDER BY id DESC', (par[2],)).fetchall()

    def fechar(self):
        try:
            self.chats.close()
        finally:
            super().fechar()


class ContextoAnterior11G:
    def __init__(self, memoria, par):
        self._memoria = memoria
        self._par = par

    def listar_fatos(self):
        return self._memoria.listar_fatos()

    def historico_recente(self, limite=8):
        rows = self._memoria.chats.execute(
            'SELECT papel,conteudo FROM mensagens WHERE chat_id=? AND id<? ORDER BY id DESC LIMIT ?',
            (self._par[0], self._par[1], limite)).fetchall()
        return [{'role': papel, 'content': texto} for papel, texto in reversed(rows)]
