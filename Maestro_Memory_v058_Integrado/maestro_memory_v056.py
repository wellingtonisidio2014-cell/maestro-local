r"""Maestro Memory 0.5.6 - importacao integrada com classificacao por projeto.

Os modulos 0.5.1, 0.5.4 e 0.5.5 acompanham o pacote sem modificacoes.
Importar mensagens e classificar projetos sao duas transacoes distintas,
com backups e confirmacao previa na interface. Falhas na segunda etapa
NAO ocultam uma importacao de mensagens ja concluida.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from queue import Empty
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from maestro_memory_v051 import (
    CAMINHO_BANCO, ConversaPrevia, abrir_banco_laboratorio,
    backup_laboratorio, importar_selecionadas, reunir_sem_duplicatas,
)
from maestro_memory_v054 import (
    CAMINHO_PROJETOS, FILTRO_SEM_PROJETO, _editar,
    conversa_existe, listar_classificacoes, listar_projetos,
)
from maestro_memory_v055 import JanelaMaestroMemory055


EVENTO_IMPORTACAO = "importacao_integrada_v056"


@dataclass(frozen=True)
class RelatorioImportacao056:
    conversas: int
    mensagens_novas: int
    mensagens_atualizadas: int
    mensagens_inalteradas: int
    mensagens_no_banco: int
    projeto: str
    conversas_classificadas: int
    erro_classificacao: str | None = None

    @property
    def classificacao_pendente(self) -> bool:
        return self.erro_classificacao is not None


def classificar_conversas_em_lote(
    conversas: list[ConversaPrevia], projeto: str, *,
    banco: Path = CAMINHO_BANCO, projetos_db: Path = CAMINHO_PROJETOS,
) -> int:
    """Backup unico e transacao unica para as classificacoes da selecao.

    'Sem projeto' significa preservar classificacoes existentes, inclusive
    quando uma conversa importada anteriormente for selecionada de novo.
    """
    if projeto == FILTRO_SEM_PROJETO:
        return 0
    existentes = listar_projetos(projetos_db)
    destino = next((p for p in existentes if p["nome"] == projeto), None)
    if destino is None:
        raise ValueError("Projeto de destino nao existe mais. Classifique manualmente.")
    projeto_id = int(destino["id"])
    chaves = list(dict.fromkeys((str(c.origem), str(c.conversa_id)) for c in conversas))
    for origem, conversa_id in chaves:
        if not conversa_existe(origem, conversa_id, banco):
            raise ValueError("Uma conversa importada nao foi encontrada. Classificacao cancelada.")
    atuais = listar_classificacoes(projetos_db)
    pendentes = [(origem, conversa_id) for origem, conversa_id in chaves
                 if atuais.get((origem, conversa_id)) != projeto_id]
    if not pendentes:
        return 0

    def gravar(con):
        agora = datetime.now(timezone.utc).isoformat()
        for origem, conversa_id in pendentes:
            con.execute("""
                INSERT INTO classificacoes(origem, conversa_id, projeto_id, atualizado_utc)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(origem, conversa_id) DO UPDATE SET
                    projeto_id=excluded.projeto_id,
                    atualizado_utc=excluded.atualizado_utc
            """, (origem, conversa_id, projeto_id, agora))
        return len(pendentes)

    # A rotina preservada da 0.5.4 cria backup antes da escrita, aplica
    # BEGIN IMMEDIATE, confirma o lote inteiro ou faz rollback.
    return _editar(projetos_db, gravar)


def importar_conversas_para_projeto(
    conversas: list[ConversaPrevia], projeto: str, *,
    banco: Path = CAMINHO_BANCO, projetos_db: Path = CAMINHO_PROJETOS,
    pasta_backup: Path | None = None,
) -> RelatorioImportacao056:
    """Nao usa pastas reais em testes: banco, projetos_db e pasta_backup sao injetaveis.

    Esta funcao deve ser chamada pela GUI SOMENTE apos duas confirmacoes.
    Se a importacao terminou e a classificacao falhar, retorna um aviso
    explicito: as mensagens continuam importadas, sem rollback enganoso.
    """
    if not conversas:
        raise ValueError("Marque pelo menos uma conversa para importar.")
    if projeto != FILTRO_SEM_PROJETO and not any(
        p["nome"] == projeto for p in listar_projetos(projetos_db)
    ):
        raise ValueError("Projeto de destino invalido. Atualize os projetos e tente novamente.")

    unicas = reunir_sem_duplicatas(*(list(c.mensagens) for c in conversas))
    if not unicas:
        raise ValueError("A selecao nao possui mensagens validas.")

    # BACKUP ANTES de abrir o banco experimental em modo de escrita.
    backup_laboratorio(banco, pasta=pasta_backup)
    con = abrir_banco_laboratorio(banco)
    try:
        resultado = importar_selecionadas(con, conversas)
    finally:
        con.close()

    novas = int(resultado[0])
    atualizadas = int(resultado.atualizadas)
    inalteradas = max(0, len(unicas) - novas - atualizadas)
    classificadas = 0
    erro_classificacao = None
    if projeto != FILTRO_SEM_PROJETO:
        try:
            classificadas = classificar_conversas_em_lote(
                conversas, projeto, banco=banco, projetos_db=projetos_db)
        except Exception as erro:
            erro_classificacao = str(erro)

    return RelatorioImportacao056(
        conversas=len({(c.origem, c.conversa_id) for c in conversas}),
        mensagens_novas=novas,
        mensagens_atualizadas=atualizadas,
        mensagens_inalteradas=inalteradas,
        mensagens_no_banco=int(resultado[1]),
        projeto=projeto,
        conversas_classificadas=classificadas,
        erro_classificacao=erro_classificacao,
    )


class JanelaMaestroMemory056(JanelaMaestroMemory055):
    """Janela unica; selecao opcional de projeto no momento de importar."""

    def __init__(self, raiz: tk.Tk):
        super().__init__(raiz)
        raiz.title("Maestro Memory 0.5.6 - Importacao com Projetos")
        self.abas.select(self.aba_importar)

    def _montar(self):
        super()._montar()
        for filho in self.raiz.winfo_children():
            for sub in filho.winfo_children():
                if (isinstance(sub, ttk.Label)
                        and sub.cget("style") == "TituloMaestro.TLabel"):
                    sub.configure(text="MAESTRO MEMORY 0.5.6")

        for filho in self.aba_importar.winfo_children():
            if (isinstance(filho, ttk.Label)
                    and str(filho.cget("text")).startswith("0.5.5: abra o ZIP")):
                filho.configure(text=("0.5.6: selecione o projeto, confira a previa "
                                      "e confirme a importacao. Nenhuma gravacao e automatica."))

        self.projeto_import_var = tk.StringVar(master=self.raiz, value=FILTRO_SEM_PROJETO)
        faixa = ttk.Frame(self.aba_importar)
        # Exibir logo abaixo do seletor de arquivo, antes do filtro de titulo.
        antes = self.aba_importar.winfo_children()[1]
        faixa.pack(fill="x", before=antes, pady=(0, 8))
        ttk.Label(faixa, text="Adicionar conversas ao projeto:").pack(side="left")
        self.combo_projeto_import = ttk.Combobox(
            faixa, textvariable=self.projeto_import_var,
            width=31, state="readonly", values=(FILTRO_SEM_PROJETO,))
        self.combo_projeto_import.pack(side="left", padx=9)
        ttk.Label(faixa, text="Sem projeto preserva classificacoes anteriores.",
                  foreground="#555555").pack(side="left")

    def _recarregar_projetos(self):
        super()._recarregar_projetos()
        if hasattr(self, "combo_projeto_import"):
            nomes = [FILTRO_SEM_PROJETO] + [str(p["nome"]) for p in self.projetos]
            self.combo_projeto_import.configure(values=nomes)
            if self.projeto_import_var.get() not in nomes:
                self.projeto_import_var.set(FILTRO_SEM_PROJETO)

    def _filtrar_biblioteca(self):
        super()._filtrar_biblioteca()
        if self.itens_biblioteca:
            self._escrever(self.texto_biblioteca,
                           "Selecione uma conversa da lista para ler suas mensagens armazenadas.")

    def _confirmar_importacao(self):
        if self.ocupado:
            return
        selecionadas = [c for c in self.conversas if c.chave in self.marcadas]
        if not selecionadas:
            messagebox.showwarning("Importacao", "Marque uma ou mais conversas primeiro.")
            return
        projeto = self.projeto_import_var.get()
        if projeto != FILTRO_SEM_PROJETO and not any(
            p["nome"] == projeto for p in listar_projetos(CAMINHO_PROJETOS)
        ):
            messagebox.showerror("Projeto", "Projeto nao encontrado. Atualize a lista e tente novamente.")
            return
        total = len(reunir_sem_duplicatas(*(list(c.mensagens) for c in selecionadas)))
        texto = (
            f"Conversas selecionadas: {len(selecionadas)}\n"
            f"Mensagens a verificar: {total}\n"
            f"Projeto escolhido: {projeto}\n\n"
            f"Banco experimental de mensagens: {CAMINHO_BANCO}\n"
            + (f"Banco de classificacoes: {CAMINHO_PROJETOS}\n\n"
               if projeto != FILTRO_SEM_PROJETO else "\n")
            + "Mensagens existentes so serao atualizadas se o conteudo mudou.\n"
              "Backups serao criados ANTES de alterar cada banco existente.\n"
              "Reimportar para outro projeto pode mover a classificacao anterior.\n"
              "Sem projeto NAO remove classificacoes anteriores.\n"
              "Se a classificacao falhar, as mensagens importadas permanecerao no banco.\n"
              "Bancos e backups NAO sao criptografados.\n"
              "Nenhum dado e enviado para a internet.\n\n"
              "Autoriza importar e, se indicado, classificar estas conversas?"
        )
        if not messagebox.askyesno("Confirmar destino, backup e privacidade", texto):
            return
        resposta = simpledialog.askstring(
            "Confirmar gravacao", "Digite exatamente IMPORTAR para continuar:",
            parent=self.raiz)
        if resposta != "IMPORTAR":
            self.estado_var.set("Importacao cancelada. Nenhum dado gravado por esta operacao.")
            return

        self._trabalho(EVENTO_IMPORTACAO, lambda: importar_conversas_para_projeto(
            selecionadas, projeto, banco=CAMINHO_BANCO,
            projetos_db=CAMINHO_PROJETOS))

    def _resultado_integrado(self, ok: bool, valor):
        self.ocupado = False
        self._indexacao_ativa = False
        if not ok:
            self.estado_var.set("Falha na importacao. Verifique o erro e os backups existentes.")
            messagebox.showerror("Importacao 0.5.6", "Nao foi possivel concluir:\n\n" + str(valor))
            self._atualizar_botoes()
            return

        relatorio: RelatorioImportacao056 = valor
        texto = (
            f"Conversas processadas: {relatorio.conversas}\n"
            f"Mensagens novas: {relatorio.mensagens_novas}\n"
            f"Mensagens atualizadas: {relatorio.mensagens_atualizadas}\n"
            f"Mensagens ja existentes sem alteracao: {relatorio.mensagens_inalteradas}\n"
            f"Total de mensagens no banco: {relatorio.mensagens_no_banco}\n\n"
            f"Projeto selecionado: {relatorio.projeto}\n"
            f"Conversas classificadas ou movidas: {relatorio.conversas_classificadas}"
        )
        if relatorio.classificacao_pendente:
            self.estado_var.set("Mensagens importadas; classificacao pendente.")
            messagebox.showwarning(
                "Importacao feita; classificacao pendente",
                texto + "\n\nA importacao de mensagens FOI concluida.\n"
                "A classificacao NAO foi concluida.\nMotivo: "
                + str(relatorio.erro_classificacao)
                + "\n\nUse a aba Projetos para classificar manualmente.")
        else:
            self.estado_var.set(
                f"Importacao concluida: {relatorio.mensagens_novas} novas, "
                f"{relatorio.mensagens_atualizadas} atualizadas, "
                f"{relatorio.mensagens_inalteradas} sem alteracao.")
            messagebox.showinfo("Importacao 0.5.6 concluida", texto)

        self.marcadas.clear()
        self._atualizar_lista()
        self._recarregar_projetos()
        self._atualizar_botoes()
        self.abas.select(self.aba_biblioteca)  # Biblioteca recarrega em modo leitura.

    def _consultar_fila(self):
        # Encaminha eventos antigos ao consumidor original sem reimplementar
        # indexacao, pesquisa, importacao v051 ou encerramento da janela.
        antigos = []
        try:
            while True:
                evento = self.fila.get_nowait()
                if evento[0] == EVENTO_IMPORTACAO:
                    try:
                        self._resultado_integrado(evento[1], evento[2])
                    except Exception as erro:
                        self.ocupado = False
                        self.estado_var.set("Falha ao apresentar o resultado da importacao.")
                        messagebox.showerror("Interface 0.5.6", str(erro))
                        self._atualizar_botoes()
                else:
                    antigos.append(evento)
        except Empty:
            pass
        for evento in antigos:
            self.fila.put(evento)
        super()._consultar_fila()

    def _criar_projeto_gui(self):
        if self.ocupado:
            messagebox.showwarning("Projetos", "Aguarde a operacao atual terminar.")
            return
        return super()._criar_projeto_gui()

    def _renomear_projeto_gui(self):
        if self.ocupado:
            messagebox.showwarning("Projetos", "Aguarde a operacao atual terminar.")
            return
        return super()._renomear_projeto_gui()

    def _atribuir_projeto_gui(self):
        if self.ocupado:
            messagebox.showwarning("Projetos", "Aguarde a operacao atual terminar.")
            return
        return super()._atribuir_projeto_gui()


def iniciar_gui():
    raiz = tk.Tk()
    JanelaMaestroMemory056(raiz)
    raiz.mainloop()


if __name__ == "__main__":
    iniciar_gui()
