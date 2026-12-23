r"""Maestro Memory 0.5.5 - importacao e projetos na mesma janela.

Integra as rotinas previamente testadas da 0.5.1 (importar e indexar) com
os filtros e classificacoes da 0.5.4. Nenhuma gravacao e automatica.
Os dois modulos originais acompanham este pacote sem alteracoes.
"""

import tkinter as tk
from tkinter import ttk

from maestro_memory_v051 import JanelaMaestroMemory
from maestro_memory_v054 import JanelaMaestroMemory054


class JanelaMaestroMemory055(JanelaMaestroMemory054):
    """Uma janela, com confirmacoes e backups das versoes originais."""

    # Na 0.5.4 esses tres metodos foram bloqueados de proposito.
    # A integracao restaura EXATAMENTE os metodos protegidos da 0.5.1,
    # inclusive confirmacoes IMPORTAR/INDEXAR e backup anterior a escrita.
    _atualizar_botoes = JanelaMaestroMemory._atualizar_botoes
    _confirmar_importacao = JanelaMaestroMemory._confirmar_importacao
    _confirmar_indexacao = JanelaMaestroMemory._confirmar_indexacao

    def __init__(self, raiz: tk.Tk):
        super().__init__(raiz)
        raiz.title("Maestro Memory 0.5.5 - Importacao e Projetos")

    def _montar(self):
        super()._montar()
        self.abas.tab(self.aba_importar, text="  Importar  ")

        # A 0.5.4 mostra um aviso para usar o importador antigo.
        # Somente o aviso visual da janela nova e ocultado.
        for filho in self.aba_importar.winfo_children():
            if isinstance(filho, ttk.Label) and str(filho.cget("text")).startswith(
                "Modo seguro: use a versão 0.5.1"
            ):
                filho.pack_forget()

        ttk.Label(
            self.aba_importar,
            text=("0.5.5: abra o ZIP da extensão 0.5.3, marque as conversas "
                  "e confirme a importação. Depois organize na aba Projetos."),
            foreground="#245b40",
            wraplength=920,
            justify="left",
        ).pack(anchor="w", pady=(7, 0))

        for filho in self.raiz.winfo_children():
            for sub in filho.winfo_children():
                if (isinstance(sub, ttk.Label)
                        and sub.cget("style") == "TituloMaestro.TLabel"):
                    sub.configure(text="MAESTRO MEMORY 0.5.5")


def iniciar_gui():
    raiz = tk.Tk()
    JanelaMaestroMemory055(raiz)
    raiz.mainloop()


if __name__ == "__main__":
    iniciar_gui()
