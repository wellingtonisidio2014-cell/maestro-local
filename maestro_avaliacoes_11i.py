"""Banco de avaliações independente; não consulta nem escreve nos bancos do chat."""
import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

BANCO = Path(__file__).with_name('maestro_avaliacoes_11i.sqlite3')
APP_ID = 0x4D313149


def chave(par):
    chat, pergunta_id, resposta_id, pergunta, resposta = par
    if any(type(x) is not int or x < 0 for x in (chat, pergunta_id, resposta_id)) or not pergunta_id or not resposta_id:
        raise ValueError('Identificação inválida.')
    if not isinstance(pergunta, str) or not isinstance(resposta, str):
        raise ValueError('Texto inválido.')
    return hashlib.sha256(json.dumps(par, ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()


@contextmanager
def conexao(escrever=False):
    if BANCO.is_symlink():
        raise ValueError('Banco de avaliações não pode ser um link.')
    if not escrever and not BANCO.exists():
        yield None
        return
    db = sqlite3.connect(str(BANCO) if escrever else BANCO.resolve().as_uri()+'?mode=ro',
                         timeout=0.2, uri=not escrever)
    try:
        with db:
            app = db.execute('PRAGMA application_id').fetchone()[0]
            if app != APP_ID:
                if not escrever or app != 0 or db.execute('SELECT 1 FROM sqlite_master LIMIT 1').fetchone():
                    raise ValueError('Banco de avaliações incompatível.')
                db.execute('BEGIN IMMEDIATE')
                db.execute('CREATE TABLE avaliacoes (chave TEXT PRIMARY KEY, chat_id INTEGER NOT NULL, pergunta_id INTEGER NOT NULL, resposta_id INTEGER NOT NULL, pergunta TEXT NOT NULL, resposta TEXT NOT NULL, voto INTEGER NOT NULL CHECK(voto IN (0,1)), atualizado TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)')
                db.execute('PRAGMA application_id = '+str(APP_ID))
            yield db
    finally:
        db.close()


def consultar(par):
    k = chave(par)
    with conexao() as db:
        if db is None:
            return None
        row = db.execute('SELECT voto FROM avaliacoes WHERE chave=?', (k,)).fetchone()
        return None if row is None else bool(row[0])


def alternar(par, voto):
    if type(voto) is not bool:
        raise ValueError('Voto inválido.')
    k = chave(par)
    with conexao(True) as db:
        if not db.in_transaction:
            db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT voto FROM avaliacoes WHERE chave=?', (k,)).fetchone()
        if row is not None and row[0] == int(voto):
            db.execute('DELETE FROM avaliacoes WHERE chave=?', (k,))
            return None
        db.execute('INSERT INTO avaliacoes(chave,chat_id,pergunta_id,resposta_id,pergunta,resposta,voto) VALUES(?,?,?,?,?,?,?) ON CONFLICT(chave) DO UPDATE SET voto=excluded.voto,atualizado=CURRENT_TIMESTAMP', (k,*par,int(voto)))
        if voto and _tem_motivo(db):
            db.execute('UPDATE avaliacoes SET motivo_12j=NULL WHERE chave=?', (k,))
        return voto


def resumo():
    with conexao() as db:
        if db is None:
            return 0,0,[]
        positivos, negativos = db.execute('SELECT COALESCE(SUM(voto=1),0),COALESCE(SUM(voto=0),0) FROM avaliacoes').fetchone()
        registros = db.execute('SELECT chave,chat_id,voto,atualizado,substr(pergunta,1,120) FROM avaliacoes ORDER BY atualizado DESC,rowid DESC LIMIT 100').fetchall()
        return positivos,negativos,registros


def detalhes(k):
    with conexao() as db:
        return None if db is None else db.execute('SELECT pergunta,resposta FROM avaliacoes WHERE chave=?',(k,)).fetchone()


def excluir(k):
    if not BANCO.exists():
        return False
    with conexao(True) as db:
        return db.execute('DELETE FROM avaliacoes WHERE chave=?',(k,)).rowcount == 1


def mensagens_avaliaveis(memoria, limite=40):
    """Somente na thread do motor, usa a conexão já existente (apenas SELECT)."""
    chat = memoria.chat_id
    if chat == 0:
        rows = memoria.conexao.execute('SELECT id,papel,conteudo FROM conversas ORDER BY id DESC LIMIT ?', (limite+1,)).fetchall()
    else:
        rows = memoria.chats.execute('SELECT id,papel,conteudo FROM mensagens WHERE chat_id=? ORDER BY id DESC LIMIT ?', (chat,limite+1)).fetchall()
    itens = []
    anterior = None
    for ident, papel, texto in reversed(rows):
        par = None
        if papel == 'assistant' and anterior is not None and anterior[1] == 'user':
            par = (chat, anterior[0], ident, anterior[2], texto)
        itens.append({'role':papel,'content':texto,'avaliacao_11i':par})
        anterior = (ident,papel,texto)
    return itens[-limite:]


# FASE12_0J: motivos opcionais, somente por escolha humana.
MOTIVOS = {
    1: ('Resposta incorreta', 'Confira fatos e cálculos e indique incertezas.'),
    2: ('Resposta incompleta', 'Responda todos os pontos e inclua exemplos quando úteis.'),
    3: ('Difícil de entender', 'Use linguagem simples, passos claros e exemplos.'),
    4: ('Fora do assunto', 'Mantenha o foco na pergunta e evite informações irrelevantes.'),
    5: ('Fontes inadequadas', 'Use apenas fontes verificáveis e pertinentes; avise se não houver evidência.'),
    6: ('Outro motivo', 'Peça esclarecimento sobre a dificuldade específica, se necessário.'),
}


def _tem_motivo(db):
    return any(row[1] == 'motivo_12j' for row in db.execute('PRAGMA table_info(avaliacoes)'))


def motivo(k):
    with conexao() as db:
        if db is None or not _tem_motivo(db):
            return None
        row = db.execute('SELECT motivo_12j FROM avaliacoes WHERE chave=? AND voto=0', (k,)).fetchone()
        return row[0] if row and row[0] in MOTIVOS else None


def registrar_motivo(k, codigo):
    if type(codigo) is not int or codigo not in MOTIVOS:
        raise ValueError('Motivo inválido.')
    if not BANCO.is_file():
        raise ValueError('Nenhuma avaliação encontrada.')
    with conexao(True) as db:
        if not db.in_transaction:
            db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT voto FROM avaliacoes WHERE chave=?', (k,)).fetchone()
        if not row or row[0] != 0:
            raise ValueError('Selecione uma avaliação negativa existente.')
        if not _tem_motivo(db):
            db.execute('ALTER TABLE avaliacoes ADD COLUMN motivo_12j INTEGER')
        db.execute('UPDATE avaliacoes SET motivo_12j=?, atualizado=CURRENT_TIMESTAMP WHERE chave=?', (codigo,k))


def analise_12j():
    with conexao() as db:
        if db is None:
            return 0, 0, {}
        pos, neg = db.execute('SELECT COALESCE(SUM(voto=1),0),COALESCE(SUM(voto=0),0) FROM avaliacoes').fetchone()
        counts = dict(db.execute('SELECT motivo_12j, COUNT(*) FROM avaliacoes WHERE voto=0 GROUP BY motivo_12j')) if _tem_motivo(db) else {}
        return pos, neg, {k:v for k,v in counts.items() if k in MOTIVOS}


def relatorio_12j():
    pos, neg, counts = analise_12j()
    total = pos + neg
    linhas = [f'Avaliações: {total} | Gostei: {pos} | Não gostei: {neg}']
    if not total:
        return '\n'.join(linhas + ['Ainda não há avaliações.']), ''
    linhas += [f'Satisfação: {100*pos/total:.1f}%', f'Negativas sem motivo: {neg-sum(counts.values())}', '', 'Motivos registrados:']
    ordem = sorted(counts, key=lambda k:(-counts[k],k))
    sugestoes = []
    for k in ordem:
        linhas.append(f'{MOTIVOS[k][0]}: {counts[k]}')
        sugestoes.append(MOTIVOS[k][1])
    if not ordem:
        linhas.append('Nenhum motivo registrado. Não é possível inferir a causa dos votos.')
    linhas += ['', 'Sugestões para perguntas futuras (não aplicadas automaticamente):'] + (sugestoes or ['Sem sugestões específicas.'])
    return '\n'.join(linhas), '\n'.join(sugestoes)
