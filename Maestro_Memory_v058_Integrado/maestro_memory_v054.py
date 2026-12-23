r"""Maestro Memory 0.5.4 - organizacao manual de projetos (laboratorio).

Lê o banco de conversas da 0.5.1 em modo somente leitura.
Grava SOMENTE um novo banco de classificacoes, apos confirmacao na interface.
O arquivo maestro_memory_v051.py neste pacote e uma copia INALTERADA do nucleo.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
import sqlite3
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

from maestro_memory_v051 import (
    CAMINHO_BANCO, CAMINHO_INDICE, JanelaMaestroMemory,
    listar_conversas_importadas, pesquisar_hibrido,
)
from maestro_memory_v051 import _titulo_demo

CAMINHO_PROJETOS = (
    Path(__file__).resolve().parent.parent /
    "Maestro_Dados" / "projetos_v054.sqlite3"
)
FILTRO_TODOS = "Todos os projetos"
FILTRO_SEM_PROJETO = "Sem projeto"
NOME_MAX = 64


def _conexao_ro(caminho: Path) -> sqlite3.Connection:
    if not caminho.is_file():
        raise FileNotFoundError("O banco solicitado ainda nao existe.")
    return sqlite3.connect(caminho.resolve().as_uri() + "?mode=ro", uri=True)


def _verificar_nome(nome: str) -> str:
    if not isinstance(nome, str):
        raise ValueError("Informe um nome de projeto.")
    nome = " ".join(nome.strip().split())
    if not nome or len(nome) > NOME_MAX or any(ord(c) < 32 for c in nome):
        raise ValueError("O nome deve ter de 1 a 64 caracteres, sem controles.")
    if nome.casefold() in (FILTRO_TODOS.casefold(), FILTRO_SEM_PROJETO.casefold()):
        raise ValueError("Esse nome e reservado para os filtros.")
    return nome


def _garantir_esquema(con: sqlite3.Connection):
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("""
        CREATE TABLE IF NOT EXISTS projetos (
            id INTEGER PRIMARY KEY,
            nome TEXT NOT NULL UNIQUE,
            criado_utc TEXT NOT NULL
        )""")
    con.execute("""
        CREATE TABLE IF NOT EXISTS classificacoes (
            origem TEXT NOT NULL,
            conversa_id TEXT NOT NULL,
            projeto_id INTEGER NOT NULL REFERENCES projetos(id),
            atualizado_utc TEXT NOT NULL,
            PRIMARY KEY (origem, conversa_id)
        )""")


def _ler_dados(caminho: Path):
    """Nao cria arquivos nem modifica esquema ao consultar."""
    if not caminho.is_file():
        return [], {}
    with closing(_conexao_ro(caminho)) as con:
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Banco de projetos com problema de integridade. Nao grave novos dados.")
        projetos = [dict(id=linha[0], nome=linha[1], quantidade=linha[2])
            for linha in con.execute("""
                SELECT p.id, p.nome, COUNT(c.conversa_id)
                FROM projetos p LEFT JOIN classificacoes c ON c.projeto_id=p.id
                GROUP BY p.id ORDER BY p.nome COLLATE NOCASE""")]
        classificacoes = {
            (str(origem), str(conversa)): int(projeto)
            for origem, conversa, projeto in con.execute(
                "SELECT origem, conversa_id, projeto_id FROM classificacoes")
        }
    return projetos, classificacoes


def listar_projetos(caminho: Path = CAMINHO_PROJETOS) -> list[dict[str, object]]:
    return _ler_dados(caminho)[0]


def listar_classificacoes(caminho: Path = CAMINHO_PROJETOS) -> dict[tuple[str, str], int]:
    return _ler_dados(caminho)[1]


def backup_projetos(caminho: Path = CAMINHO_PROJETOS) -> Path | None:
    """Backup transacional, ANTES de cada edicao, usando API de SQLite."""
    if not caminho.is_file():
        return None  # Primeiro uso: ainda nao existe estado anterior.
    pasta = caminho.parent / "backups"
    pasta.mkdir(parents=True, exist_ok=True)
    instante = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    destino = pasta / f"projetos_antes_{instante}_{uuid4().hex[:8]}.sqlite3"
    try:
        with closing(_conexao_ro(caminho)) as origem, closing(sqlite3.connect(destino)) as saida:
            if origem.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Banco original com falha de integridade; alteracao cancelada.")
            origem.backup(saida)
            if saida.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Backup nao passou na verificacao.")
    except Exception:
        # Se um backup falhou, mantemos o banco original intacto.
        # Nao se apaga o artefato incompleto automaticamente.
        raise
    return destino


def _editar(caminho: Path, operacao):
    """Apenas banco de projetos; rollback automatico em qualquer falha."""
    backup_projetos(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(caminho)) as con:
        try:
            con.execute("BEGIN IMMEDIATE")
            _garantir_esquema(con)
            resultado = operacao(con)
            con.commit()
            return resultado
        except Exception:
            con.rollback()
            raise


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat()


def criar_projeto(nome: str, caminho: Path = CAMINHO_PROJETOS) -> int:
    nome = _verificar_nome(nome)
    atuais, _ = _ler_dados(caminho)
    if any(str(p["nome"]).casefold() == nome.casefold() for p in atuais):
        raise ValueError("Ja existe um projeto com este nome.")
    def inserir(con):
        con.execute("INSERT INTO projetos(nome, criado_utc) VALUES (?, ?)", (nome, _agora()))
        return int(con.execute("SELECT last_insert_rowid()").fetchone()[0])
    return _editar(caminho, inserir)


def renomear_projeto(projeto_id: int, nome: str,
                    caminho: Path = CAMINHO_PROJETOS) -> bool:
    nome = _verificar_nome(nome)
    atuais, _ = _ler_dados(caminho)
    atual = next((p for p in atuais if p["id"] == projeto_id), None)
    if atual is None:
        raise ValueError("Projeto nao encontrado.")
    if str(atual["nome"]) == nome:
        return False
    if any(p["id"] != projeto_id and str(p["nome"]).casefold() == nome.casefold()
           for p in atuais):
        raise ValueError("Ja existe outro projeto com este nome.")
    def renomear(con):
        con.execute("UPDATE projetos SET nome=? WHERE id=?", (nome, projeto_id))
        return True
    return _editar(caminho, renomear)


def conversa_existe(origem: str, conversa_id: str,
                    banco: Path = CAMINHO_BANCO) -> bool:
    """Referencia somente a conversas existentes no banco original."""
    if not banco.is_file():
        return False
    with closing(_conexao_ro(banco)) as con:
        return con.execute("""SELECT EXISTS(
            SELECT 1 FROM mensagens WHERE origem=? AND conversa_id=? LIMIT 1
        )""", (origem, conversa_id)).fetchone()[0] == 1


def atribuir_projeto(origem: str, conversa_id: str, projeto_id: int | None,
                    *, banco: Path = CAMINHO_BANCO,
                    caminho: Path = CAMINHO_PROJETOS) -> bool:
    if not isinstance(origem, str) or not isinstance(conversa_id, str):
        raise ValueError("Conversa invalida.")
    if not conversa_existe(origem, conversa_id, banco):
        raise ValueError("Conversa nao encontrada no banco original.")
    projetos, classificacoes = _ler_dados(caminho)
    anterior = classificacoes.get((origem, conversa_id))
    if anterior == projeto_id:
        return False
    if projeto_id is not None and not any(p["id"] == projeto_id for p in projetos):
        raise ValueError("Projeto de destino nao encontrado.")
    if projeto_id is None and anterior is None:
        return False
    def salvar(con):
        if projeto_id is None:
            con.execute("""DELETE FROM classificacoes
                WHERE origem=? AND conversa_id=?""", (origem, conversa_id))
        else:
            con.execute("""INSERT INTO classificacoes
                (origem, conversa_id, projeto_id, atualizado_utc)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(origem, conversa_id)
                DO UPDATE SET projeto_id=excluded.projeto_id,
                              atualizado_utc=excluded.atualizado_utc""",
                (origem, conversa_id, projeto_id, _agora()))
        return True
    return _editar(caminho, salvar)


def filtrar_conversas(linhas: list[dict], escolha: str,
                      projetos: list[dict], classificacoes: dict) -> list[dict]:
    if escolha == FILTRO_TODOS:
        return list(linhas)
    if escolha == FILTRO_SEM_PROJETO:
        return [x for x in linhas if (str(x["origem"]), str(x["conversa_id"]))
                not in classificacoes]
    projeto = next((p for p in projetos if p["nome"] == escolha), None)
    if projeto is None:
        return []
    return [x for x in linhas if classificacoes.get(
        (str(x["origem"]), str(x["conversa_id"]))) == projeto["id"]]


class JanelaMaestroMemory054(JanelaMaestroMemory):
    """Interface do 0.5.1 + projetos; dados das conversas sempre read-only."""

    def __init__(self, raiz: tk.Tk):
        self.projetos: list[dict] = []
        self.classificacoes: dict[tuple[str, str], int] = {}
        self.todas_biblioteca: list[dict] = []
        self.todos_resultados: list[dict] = []
        self.itens_projeto_conversa: dict[str, dict] = {}
        self.projetos_por_iid: dict[str, dict] = {}
        self.filtro_bib_var = tk.StringVar(master=raiz, value=FILTRO_TODOS)
        self.filtro_busca_var = tk.StringVar(master=raiz, value=FILTRO_TODOS)
        self.destino_var = tk.StringVar(master=raiz, value=FILTRO_SEM_PROJETO)
        self.novo_var = tk.StringVar(master=raiz)
        super().__init__(raiz)
        raiz.title("Maestro Memory 0.5.4 - Projetos")
        self._recarregar_projetos()
        self.abas.select(self.aba_projetos)

    def _montar(self):
        super()._montar()
        self.abas.tab(self.aba_importar, text="  Importar (usar v0.5.1)  ")
        self.aba_projetos = ttk.Frame(self.abas, padding=10)
        self.abas.add(self.aba_projetos, text="  Projetos  ")
        self._montar_projetos()
        for filho in self.raiz.winfo_children():
            for sub in filho.winfo_children():
                if isinstance(sub, ttk.Label) and sub.cget("text") == "MAESTRO MEMORY 0.5.1":
                    sub.configure(text="MAESTRO MEMORY 0.5.4")
        aviso = ttk.Label(self.aba_importar,
            text="Modo seguro: use a versão 0.5.1 para importar; 0.5.4 só lê as conversas.",
            foreground="#824200")
        aviso.pack(anchor="w", pady=(8, 0))
        self._inserir_filtros()
        self._atualizar_botoes()

    def _inserir_filtros(self):
        filtro_b = ttk.Frame(self.aba_biblioteca)
        antes = self.aba_biblioteca.winfo_children()[0]
        filtro_b.pack(fill="x", pady=(0, 7), before=antes)
        ttk.Label(filtro_b, text="Mostrar projeto:").pack(side="left")
        self.combo_bib = ttk.Combobox(filtro_b, textvariable=self.filtro_bib_var,
                                     width=32, state="readonly")
        self.combo_bib.pack(side="left", padx=8)
        self.combo_bib.bind("<<ComboboxSelected>>",
                            lambda _: self._filtrar_biblioteca())

        filtro_p = ttk.Frame(self.aba_pesquisar)
        antes = self.aba_pesquisar.winfo_children()[0]
        filtro_p.pack(fill="x", pady=(0, 7), before=antes)
        ttk.Label(filtro_p, text="Pesquisar em:").pack(side="left")
        self.combo_busca = ttk.Combobox(filtro_p, textvariable=self.filtro_busca_var,
                                       width=32, state="readonly")
        self.combo_busca.pack(side="left", padx=8)
        self.combo_busca.bind("<<ComboboxSelected>>",
                              lambda _: self._filtrar_resultados())

    def _montar_projetos(self):
        aba = self.aba_projetos
        topo = ttk.Frame(aba)
        topo.pack(fill="x", pady=(0, 8))
        ttk.Label(topo, text="Nome do novo projeto:").pack(side="left")
        ttk.Entry(topo, textvariable=self.novo_var, width=34).pack(side="left", padx=7)
        ttk.Button(topo, text="Criar projeto", command=self._criar_projeto_gui).pack(side="left")
        ttk.Button(topo, text="Atualizar", command=self._recarregar_projetos).pack(side="right")

        divisor = ttk.Panedwindow(aba, orient="vertical")
        divisor.pack(fill="both", expand=True)
        superior = ttk.LabelFrame(divisor, text="Projetos existentes", padding=7)
        inferior = ttk.LabelFrame(divisor, text="Classificar conversas da biblioteca", padding=7)
        divisor.add(superior, weight=1)
        divisor.add(inferior, weight=3)
        area, self.arvore_projetos = self._criar_tabela(superior,
            (("nome", "Projeto", 430), ("quantidade", "Conversas", 115)), altura=5)
        area.pack(fill="both", expand=True)
        ttk.Button(superior, text="Renomear projeto selecionado",
                   command=self._renomear_projeto_gui).pack(anchor="w", pady=(5, 0))

        ttk.Label(inferior, text="Selecione uma conversa; escolha o projeto e clique em Atribuir.",
                  foreground="#555555").pack(anchor="w", pady=(0, 5))
        area, self.arvore_projetos_conversas = self._criar_tabela(inferior, (
            ("origem", "Origem", 90), ("mensagens", "Msgs.", 60),
            ("projeto", "Projeto atual", 155), ("titulo", "Conversa", 510)), altura=8)
        area.pack(fill="both", expand=True)
        self.arvore_projetos_conversas.bind("<<TreeviewSelect>>",
                                            self._selecionar_conversa_projeto)
        botoes = ttk.Frame(inferior)
        botoes.pack(fill="x", pady=(6, 0))
        ttk.Label(botoes, text="Destino:").pack(side="left")
        self.combo_destino = ttk.Combobox(botoes, textvariable=self.destino_var,
                                         width=28, state="readonly")
        self.combo_destino.pack(side="left", padx=8)
        ttk.Button(botoes, text="Atribuir projeto",
                   command=self._atribuir_projeto_gui).pack(side="left")
        ttk.Label(botoes, text="Classificação manual, offline e reversível.",
                  foreground="#555555").pack(side="left", padx=12)

    def _atualizar_botoes(self):
        super()._atualizar_botoes()
        # Esta versao nao abre caminho de escrita no DB de conversas/vetores.
        self.botao_importar.configure(state="disabled")
        self.botao_indexar.configure(state="disabled")
        self.botao_parar.configure(state="disabled")

    def _confirmar_importacao(self):
        messagebox.showinfo("Modo seguro 0.5.4",
            "Para importar novas conversas, abra o Maestro Memory 0.5.1.\n"
            "Esta versão gerencia apenas projetos.")

    def _confirmar_indexacao(self):
        messagebox.showinfo("Modo seguro 0.5.4",
            "Para indexar mensagens, abra o Maestro Memory 0.5.1.\n"
            "O índice semântico permanece inalterado nesta versão.")

    def _mudou_aba(self, evento=None):
        super()._mudou_aba(evento)
        if hasattr(self, "aba_projetos") and self.abas.select() == str(self.aba_projetos):
            self._recarregar_projetos()

    def _recarregar_projetos(self):
        try:
            self.projetos, self.classificacoes = _ler_dados(CAMINHO_PROJETOS)
            opcoes = [FILTRO_TODOS, FILTRO_SEM_PROJETO] + [p["nome"] for p in self.projetos]
            for combo, var in (
                (self.combo_bib, self.filtro_bib_var),
                (self.combo_busca, self.filtro_busca_var),
            ):
                combo.configure(values=opcoes)
                if var.get() not in opcoes:
                    var.set(FILTRO_TODOS)
            destino = [FILTRO_SEM_PROJETO] + [p["nome"] for p in self.projetos]
            self.combo_destino.configure(values=destino)
            if self.destino_var.get() not in destino:
                self.destino_var.set(FILTRO_SEM_PROJETO)
            self._popular_projetos()
            self._popular_conversas_projetos()
            self._filtrar_biblioteca()
            self._filtrar_resultados()
        except Exception as erro:
            messagebox.showerror("Projetos", f"Não foi possível ler os projetos:\n\n{erro}")

    def _popular_projetos(self):
        self.arvore_projetos.delete(*self.arvore_projetos.get_children())
        self.projetos_por_iid = {}
        for i, item in enumerate(self.projetos):
            iid = f"pr{i}"
            self.projetos_por_iid[iid] = item
            self.arvore_projetos.insert("", "end", iid=iid,
                values=(item["nome"], item["quantidade"]))

    def _popular_conversas_projetos(self):
        conversas = listar_conversas_importadas(CAMINHO_BANCO)
        conversas = [item for item in conversas if not _titulo_demo(item.get("titulo", ""))]
        self.arvore_projetos_conversas.delete(
            *self.arvore_projetos_conversas.get_children())
        self.itens_projeto_conversa = {}
        nomes = {int(p["id"]): str(p["nome"]) for p in self.projetos}
        for i, item in enumerate(conversas):
            iid = f"pc{i}"
            self.itens_projeto_conversa[iid] = item
            projeto_id = self.classificacoes.get(
                (str(item["origem"]), str(item["conversa_id"])))
            self.arvore_projetos_conversas.insert("", "end", iid=iid,
                values=(item["origem"], item["mensagens"],
                        nomes.get(projeto_id, FILTRO_SEM_PROJETO), str(item["titulo"])[:180]))

    def _selecionar_conversa_projeto(self, _evento=None):
        selecionados = self.arvore_projetos_conversas.selection()
        if not selecionados:
            return
        item = self.itens_projeto_conversa.get(selecionados[0])
        if not item:
            return
        ident = self.classificacoes.get((str(item["origem"]), str(item["conversa_id"])))
        nome = next((p["nome"] for p in self.projetos if p["id"] == ident),
                    FILTRO_SEM_PROJETO)
        self.destino_var.set(nome)

    def _confirmar_alteracao(self, texto: str) -> bool:
        return messagebox.askyesno("Confirmar alteração de projetos",
            texto + "\n\nBanco modificado: " + str(CAMINHO_PROJETOS)
            + "\nBackup automático antes da gravação, se já existir."
            + "\nNenhuma mensagem do banco 0.5.1 será alterada.\n\nContinuar?")

    def _criar_projeto_gui(self):
        try:
            nome = _verificar_nome(self.novo_var.get())
            if not self._confirmar_alteracao("Criar o projeto: " + nome):
                return
            criar_projeto(nome)
            self.novo_var.set("")
            self._recarregar_projetos()
            self.estado_var.set("Projeto criado: " + nome)
        except Exception as erro:
            messagebox.showerror("Projetos", str(erro))

    def _renomear_projeto_gui(self):
        escolhidos = self.arvore_projetos.selection()
        if not escolhidos or escolhidos[0] not in self.projetos_por_iid:
            messagebox.showinfo("Projetos", "Selecione um projeto primeiro.")
            return
        item = self.projetos_por_iid[escolhidos[0]]
        novo = simpledialog.askstring("Renomear projeto",
            "Novo nome para " + str(item["nome"]) + ":", initialvalue=item["nome"],
            parent=self.raiz)
        if novo is None:
            return
        try:
            nome = _verificar_nome(novo)
            if nome == item["nome"]:
                return
            if not self._confirmar_alteracao(
                "Renomear projeto: " + str(item["nome"]) + "\nNovo nome: " + nome):
                return
            renomear_projeto(int(item["id"]), nome)
            self._recarregar_projetos()
            self.estado_var.set("Projeto renomeado para: " + nome)
        except Exception as erro:
            messagebox.showerror("Projetos", str(erro))

    def _atribuir_projeto_gui(self):
        selecionados = self.arvore_projetos_conversas.selection()
        if not selecionados or selecionados[0] not in self.itens_projeto_conversa:
            messagebox.showinfo("Projetos", "Selecione uma conversa primeiro.")
            return
        conversa = self.itens_projeto_conversa[selecionados[0]]
        escolha = self.destino_var.get()
        pid = None if escolha == FILTRO_SEM_PROJETO else next(
            (int(p["id"]) for p in self.projetos if p["nome"] == escolha), None)
        if escolha != FILTRO_SEM_PROJETO and pid is None:
            messagebox.showerror("Projetos", "O projeto selecionado nao existe.")
            return
        atual = self.classificacoes.get(
            (str(conversa["origem"]), str(conversa["conversa_id"])))
        if atual == pid:
            self.estado_var.set("Esta conversa ja tem essa classificacao.")
            return
        resumo = ("Conversa: " + str(conversa["titulo"]) + "\nOrigem: "
                  + str(conversa["origem"]) + "\nProjeto de destino: " + escolha)
        if not self._confirmar_alteracao(resumo):
            return
        try:
            atribuir_projeto(str(conversa["origem"]), str(conversa["conversa_id"]),
                            pid)
            self._recarregar_projetos()
            self.estado_var.set("Conversa classificada em: " + escolha)
        except Exception as erro:
            messagebox.showerror("Projetos", str(erro))

    def _mostrar_biblioteca(self, linhas):
        self.todas_biblioteca = list(linhas)
        self._filtrar_biblioteca()

    def _filtrar_biblioteca(self):
        filtradas = filtrar_conversas(self.todas_biblioteca, self.filtro_bib_var.get(),
                                    self.projetos, self.classificacoes)
        filtradas = [item for item in filtradas if not _titulo_demo(item.get("titulo", ""))]
        total_visivel = sum(
            not _titulo_demo(item.get("titulo", "")) for item in self.todas_biblioteca)
        super()._mostrar_biblioteca(filtradas)
        self.biblioteca_var.set(
            f"{len(filtradas)} de {total_visivel} conversas no filtro selecionado.")

    def _mostrar_resultados(self, linhas):
        self.todos_resultados = list(linhas)
        self._filtrar_resultados()

    def _filtrar_resultados(self):
        filtradas = filtrar_conversas(self.todos_resultados, self.filtro_busca_var.get(),
                                     self.projetos, self.classificacoes)
        super()._mostrar_resultados(filtradas)
        if self.filtro_busca_var.get() != FILTRO_TODOS:
            self.achados_var.set(self.achados_var.get() +
                "  Filtro aplicado aos primeiros 100 resultados da pesquisa.")

    def _pesquisar(self):
        if self.ocupado:
            return
        termo = self.busca_var.get().strip()
        if not termo:
            messagebox.showinfo("Pesquisa", "Digite uma palavra ou assunto para pesquisar.")
            return
        if not CAMINHO_BANCO.is_file():
            messagebox.showinfo("Pesquisa", "Ainda não existem conversas importadas na 0.5.1.")
            return
        tipos = {"Por palavras": "palavras", "Por significado": "semantica",
                 "Híbrida (recomendada)": "hibrida"}
        modo = tipos.get(self.modo_busca_var.get(), "hibrida")
        self._trabalho("pesquisa", lambda: pesquisar_hibrido(
            CAMINHO_BANCO, CAMINHO_INDICE, termo, modo=modo, limite=100))


def iniciar_gui():
    raiz = tk.Tk()
    JanelaMaestroMemory054(raiz)
    raiz.mainloop()


if __name__ == "__main__":
    iniciar_gui()
