"""Maestro Memory 0.5.8 - organizacao assistida, local e reversivel.

Os modulos 0.5.1 a 0.5.7 acompanham o pacote sem alteracoes. Nenhuma
sugestao e aplicada automaticamente: SIM + CLASSIFICAR sao obrigatorios.
"""

from __future__ import annotations

from collections import Counter
from queue import Empty
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from maestro_memory_v051 import CAMINHO_BANCO
from maestro_memory_v054 import CAMINHO_PROJETOS
from maestro_memory_v057 import JanelaMaestroMemory057
from organizador_v058 import (
    RelatorioSugestoes, SugestaoProjeto,
    aplicar_sugestoes_em_lote, sugerir_projetos,
)


EVENTO_ANALISAR = "analisar_sugestoes_v058"
EVENTO_APLICAR = "aplicar_sugestoes_v058"


class JanelaMaestroMemory058(JanelaMaestroMemory057):
    """Seis abas: mantem as cinco anteriores e acrescenta Organizar."""

    def __init__(self, raiz: tk.Tk):
        super().__init__(raiz)
        raiz.title("Maestro Memory 0.5.8 - Organizacao Assistida")
        self.abas.select(self.aba_organizar)

    def _montar(self):
        super()._montar()
        for filho in self.raiz.winfo_children():
            for sub in filho.winfo_children():
                if (isinstance(sub, ttk.Label)
                        and sub.cget("style") == "TituloMaestro.TLabel"):
                    sub.configure(text="MAESTRO MEMORY 0.5.8")

        self.aba_organizar = ttk.Frame(self.abas, padding=10)
        self.abas.add(self.aba_organizar, text="  Organizar  ")
        self.situacao_organizar_var = tk.StringVar(
            master=self.raiz, value=(
                "Clique em Analisar conversas. A analise nao grava dados."
            ))
        self.sugestoes_atuais: dict[str, SugestaoProjeto] = {}
        self.relatorio_organizar: RelatorioSugestoes | None = None

        ttk.Label(
            self.aba_organizar,
            text=("Organizacao assistida: o Maestro propoe destinos, "
                  "mas VOCE escolhe quais classificacoes aplicar."),
            foreground="#245b40", wraplength=960, justify="left",
        ).pack(anchor="w", pady=(0, 5))
        ttk.Label(
            self.aba_organizar,
            text=("Apenas conversas sem projeto sao analisadas. "
                  "Nomes de projetos novos sao apenas propostas: "
                  "crie-os manualmente na aba Projetos, se desejar."),
            foreground="#555555", wraplength=960, justify="left",
        ).pack(anchor="w", pady=(0, 8))

        topo = ttk.Frame(self.aba_organizar)
        topo.pack(fill="x", pady=(0, 8))
        self.botao_analisar = ttk.Button(
            topo, text="Analisar conversas (sem gravar)",
            command=self._analisar_gui)
        self.botao_analisar.pack(side="left")
        ttk.Label(
            topo, textvariable=self.situacao_organizar_var,
            wraplength=700, justify="left",
        ).pack(side="left", fill="x", expand=True, padx=(14, 0))

        quadro = ttk.LabelFrame(
            self.aba_organizar, text="Sugestoes - selecione uma ou mais", padding=6)
        quadro.pack(fill="both", expand=True)
        colunas = (
            ("origem", "Origem", 88),
            ("titulo", "Conversa", 310),
            ("projeto", "Projeto sugerido", 165),
            ("tipo", "Tipo", 95),
            ("forca", "Indicacao", 78),
            ("motivo", "Por que foi sugerido", 410),
        )
        self.tabela_organizar = ttk.Treeview(
            quadro, columns=[c[0] for c in colunas],
            show="headings", selectmode="extended", height=9)
        for chave, rotulo, largura in colunas:
            self.tabela_organizar.heading(chave, text=rotulo)
            self.tabela_organizar.column(
                chave, width=largura, minwidth=55,
                stretch=(chave == "motivo"), anchor="w")
        barra = ttk.Scrollbar(
            quadro, orient="vertical", command=self.tabela_organizar.yview)
        self.tabela_organizar.configure(yscrollcommand=barra.set)
        self.tabela_organizar.pack(side="left", fill="both", expand=True)
        barra.pack(side="right", fill="y")
        self.tabela_organizar.bind(
            "<<TreeviewSelect>>", self._selecionar_sugestao)

        ttk.Label(
            self.aba_organizar,
            text=("Para selecionar varias, segure Ctrl e clique nas linhas. "
                  "Nada e marcado automaticamente. 'Revisar' nao e probabilidade."),
            foreground="#555555", wraplength=930,
        ).pack(anchor="w", pady=(7, 4))

        area = ttk.LabelFrame(
            self.aba_organizar, text="Justificativa e trecho da conversa", padding=5)
        area.pack(fill="both", expand=True)
        quadro_txt, self.texto_organizar = self._campo_texto(area, altura=5)
        quadro_txt.pack(fill="both", expand=True)
        self._escrever(
            self.texto_organizar,
            "As sugestoes nao modificam o banco. "
            "Selecione uma linha para ver a justificativa e o trecho consultado.")

        botoes = ttk.Frame(self.aba_organizar)
        botoes.pack(fill="x", pady=(8, 0))
        self.botao_aplicar = ttk.Button(
            botoes, text="Aplicar SOMENTE as selecionadas",
            command=self._aplicar_gui, state="disabled")
        self.botao_aplicar.pack(side="left")
        ttk.Label(
            botoes,
            text=("Classificacao exige SIM + digitar CLASSIFICAR. "
                  "Backup antes de alterar projetos; mensagens preservadas."),
            foreground="#824200", wraplength=750,
        ).pack(side="left", padx=(15, 0))

    def _atualizar_botoes(self):
        super()._atualizar_botoes()
        if hasattr(self, "botao_analisar"):
            self.botao_analisar.configure(
                state="disabled" if self.ocupado else "normal")
            selecao = self.tabela_organizar.selection()
            self.botao_aplicar.configure(
                state=("normal" if selecao and not self.ocupado
                       else "disabled"))

    def _analisar_gui(self):
        if self.ocupado:
            return
        self.situacao_organizar_var.set(
            "Analisando conversas e projetos em modo somente leitura...")
        self._trabalho(
            EVENTO_ANALISAR,
            lambda: sugerir_projetos(
                banco=CAMINHO_BANCO, projetos_db=CAMINHO_PROJETOS),
        )

    def _mostrar_sugestoes(self, ok: bool, valor):
        self.ocupado = False
        self._indexacao_ativa = False
        if not ok:
            self.situacao_organizar_var.set(
                "A analise falhou. Nenhum dado foi gravado.")
            messagebox.showerror("Organizar 0.5.8", str(valor))
            self._atualizar_botoes()
            return

        relatorio: RelatorioSugestoes = valor
        self.relatorio_organizar = relatorio
        self.tabela_organizar.delete(*self.tabela_organizar.get_children())
        self.sugestoes_atuais = {}
        for i, s in enumerate(relatorio.sugestoes):
            iid = f"s{i}"
            self.sugestoes_atuais[iid] = s
            self.tabela_organizar.insert(
                "", "end", iid=iid,
                values=(s.origem, s.titulo[:105],
                        s.projeto_nome[:75],
                        "Existente" if s.tipo == "existente" else "Novo",
                        s.forca, s.motivo[:180]))
        self.situacao_organizar_var.set(
            f"{relatorio.analisadas} conversas analisadas; "
            f"{relatorio.sem_projeto} sem projeto; "
            f"{len(relatorio.sugestoes)} sugestoes exibidas. "
            f"{relatorio.aviso}"
        )
        if not relatorio.sugestoes:
            self._escrever(
                self.texto_organizar,
                "Nenhuma sugestao disponivel nesta etapa. "
                "As conversas sem projeto permanecem inalteradas.")
        else:
            self._escrever(
                self.texto_organizar,
                "Clique em uma sugestao para revisar o motivo e a conversa. "
                "Nenhuma linha foi selecionada automaticamente.")
        self._atualizar_botoes()

    def _selecionar_sugestao(self, _evento=None):
        selecionadas = self.tabela_organizar.selection()
        if not selecionadas:
            self._atualizar_botoes()
            return
        item = self.sugestoes_atuais.get(selecionadas[0])
        if item is None:
            return
        texto = (
            f"Conversa: {item.origem} | {item.titulo}\n"
            f"Mensagens na conversa: {item.mensagens}\n"
            f"Projeto proposto: {item.projeto_nome}\n"
            f"Tipo: {'Projeto existente' if item.tipo == 'existente' else 'NOVO PROJETO (nao sera criado)'}\n"
            f"Indicacao: {item.forca} (nao e probabilidade)\n"
            f"Motivo: {item.motivo}\n\n"
            f"Trecho analisado:\n{item.trecho or '(sem texto de exemplo)'}\n\n"
            f"Selecionadas agora: {len(selecionadas)}."
        )
        self._escrever(self.texto_organizar, texto)
        self._atualizar_botoes()

    def _aplicar_gui(self):
        if self.ocupado:
            return
        ids = self.tabela_organizar.selection()
        selecao = [self.sugestoes_atuais[iid]
                   for iid in ids if iid in self.sugestoes_atuais]
        if not selecao:
            messagebox.showinfo(
                "Classificar", "Selecione uma ou mais sugestoes primeiro.")
            return
        novos = [s for s in selecao if s.tipo != "existente"]
        if novos:
            exemplos = ", ".join(sorted({s.projeto_nome for s in novos})[:6])
            messagebox.showwarning(
                "Projetos ainda nao existem",
                "Algumas sugestoes apontam para NOVOS projetos: " + exemplos
                + "\n\nNenhum projeto sera criado automaticamente.\n"
                  "Se desejar, crie esses projetos na aba Projetos e clique "
                  "novamente em Analisar conversas. Nenhuma gravacao foi feita.")
            return

        destinos = Counter(s.projeto_nome for s in selecao)
        resumo = "\n".join(
            f"  {nome}: {qtd} conversa(s)" for nome, qtd in destinos.items())
        texto = (
            f"Conversas selecionadas: {len(selecao)}\n\n"
            f"Destinos:\n{resumo}\n\n"
            f"Banco de projetos a modificar: {CAMINHO_PROJETOS}\n"
            f"Banco de mensagens: {CAMINHO_BANCO} (somente leitura)\n\n"
            "O programa tentara criar UM backup do banco de projetos ANTES "
            "de atualizar essas classificacoes.\n"
            "Todas as conversas selecionadas serao classificadas juntas "
            "numa unica transacao; em caso de falha, o lote sera desfeito.\n"
            "Os bancos e backups NAO sao criptografados.\n"
            "Nenhum dado sera enviado a internet.\n\n"
            "Deseja aplicar SOMENTE as sugestoes selecionadas?"
        )
        if not messagebox.askyesno(
                "Confirmar classificacao e backup", texto):
            return
        resposta = simpledialog.askstring(
            "Segunda confirmacao", "Digite exatamente CLASSIFICAR para gravar:",
            parent=self.raiz)
        if resposta != "CLASSIFICAR":
            self.situacao_organizar_var.set(
                "Classificacao cancelada antes da gravacao.")
            return

        self._trabalho(
            EVENTO_APLICAR,
            lambda: aplicar_sugestoes_em_lote(
                selecao, banco=CAMINHO_BANCO, projetos_db=CAMINHO_PROJETOS),
        )

    def _resultado_aplicacao(self, ok: bool, valor):
        self.ocupado = False
        self._indexacao_ativa = False
        if not ok:
            self.situacao_organizar_var.set(
                "Falha ao classificar; transacao cancelada. "
                "Pode ter sido criado um backup anterior.")
            messagebox.showerror(
                "Classificacao nao concluida",
                "Nao foi possivel aplicar as sugestoes:\n\n"
                + str(valor) + "\n\nReanalise antes de tentar novamente.")
            self._atualizar_botoes()
            return

        quantidade = int(valor)
        self.tabela_organizar.delete(*self.tabela_organizar.get_children())
        self.sugestoes_atuais.clear()
        self.relatorio_organizar = None
        self._escrever(
            self.texto_organizar,
            "Classificacao concluida. Clique em Analisar conversas para "
            "atualizar as sugestoes restantes.")
        self.situacao_organizar_var.set(
            f"{quantidade} conversa(s) classificada(s). "
            "Backup do banco de projetos criado antes da gravacao.")
        self._recarregar_projetos()
        self._atualizar_botoes()
        messagebox.showinfo(
            "Classificacao confirmada",
            f"{quantidade} conversa(s) vinculada(s) aos projetos selecionados."
            "\n\nAs mensagens originais foram preservadas."
            "\nAbra Projetos para conferir as classificacoes.")

    def _consultar_fila(self):
        # V058 trata apenas seus eventos; V057, V056 e V051 seguem intactos.
        antigos = []
        try:
            while True:
                evento = self.fila.get_nowait()
                if evento[0] == EVENTO_ANALISAR:
                    try:
                        self._mostrar_sugestoes(evento[1], evento[2])
                    except Exception as erro:
                        self.ocupado = False
                        self.situacao_organizar_var.set(
                            "Falha ao apresentar as sugestoes.")
                        messagebox.showerror("Interface de organizacao", str(erro))
                        self._atualizar_botoes()
                elif evento[0] == EVENTO_APLICAR:
                    try:
                        self._resultado_aplicacao(evento[1], evento[2])
                    except Exception as erro:
                        self.ocupado = False
                        self.situacao_organizar_var.set(
                            "Falha ao apresentar resultado da classificacao.")
                        messagebox.showerror("Interface de organizacao", str(erro))
                        self._atualizar_botoes()
                else:
                    antigos.append(evento)
        except Empty:
            pass
        for evento in antigos:
            self.fila.put(evento)
        super()._consultar_fila()


def iniciar_gui():
    raiz = tk.Tk()
    JanelaMaestroMemory058(raiz)
    raiz.mainloop()


if __name__ == "__main__":
    iniciar_gui()
