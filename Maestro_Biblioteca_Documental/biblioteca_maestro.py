"""Biblioteca documental 6.0F. Somente o indice documental e gravado."""
from pathlib import Path
from contextlib import closing
from datetime import datetime
import sqlite3
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import hashlib
import os
import threading
import queue
import uuid
from indexador_documentos_fase4b import NOME_INDICE, verificar_indice_existente, indexar_documento
from busca_documentos_fase4b import buscar_documentos
from semantica_documental import indexar_vetores, pesquisar as pesquisar_vetorial
from extrator_documentos_fase4a import _verificar_arquivo
from validador_documental import validar_fontes_documentais, apresentar

RAIZ = Path(__file__).resolve().parent.parent
BANCO = RAIZ / 'Maestro_Dados' / NOME_INDICE

def resumo(banco):
    banco = verificar_indice_existente(banco)
    with closing(sqlite3.connect(banco.as_uri()+'?mode=ro', uri=True)) as c:
        return c.execute('SELECT nome, formato, caminho, (SELECT count(*) FROM trechos t WHERE t.documento_id=d.id) FROM documentos d ORDER BY nome, caminho').fetchall()

def backup_indice(banco, pasta):
    banco = verificar_indice_existente(banco)
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / ('documentos_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:8]+'.sqlite3')
    with closing(sqlite3.connect(banco.as_uri()+'?mode=ro', uri=True)) as origem, closing(sqlite3.connect(destino)) as copia:
        origem.backup(copia)
        if copia.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise RuntimeError('Backup nao passou na verificacao.')
    return destino

def importar(arquivo, banco, pasta_backup):
    # Chamado apenas apos confirmacao na interface.
    origem = _verificar_arquivo(arquivo)
    banco = verificar_indice_existente(banco)
    digest = hashlib.sha256(origem.read_bytes()).hexdigest()
    with closing(sqlite3.connect(banco.as_uri()+'?mode=ro', uri=True)) as c:
        anterior = c.execute('SELECT sha256 FROM documentos WHERE caminho=?',(str(origem),)).fetchone()
    if not anterior or anterior[0] != digest:
        backup_indice(banco, pasta_backup)
    return indexar_documento(origem, indice=banco, autorizar_gravacao=True)

class Janela:
    def __init__(self, root):
        self.root=root; self.q=queue.Queue(); self.ocupado=False
        root.title('Maestro — Biblioteca documental 6.0F'); root.geometry('900x620'); root.minsize(650,450)
        root.protocol('WM_DELETE_WINDOW',self.fechar)
        topo=ttk.Frame(root,padding=14); topo.pack(fill='x')
        ttk.Label(topo,text='MAESTRO | Biblioteca documental',font=('Segoe UI',18,'bold')).pack(anchor='w')
        ttk.Label(topo,text='Offline • Palavras, significado e híbrida • Índice documental separado').pack(anchor='w',pady=(4,8))
        self.status=tk.StringVar(value='Pronto.'); ttk.Label(root,textvariable=self.status,padding=10,wraplength=800).pack(side='bottom',fill='x')
        abas=ttk.Notebook(root); abas.pack(fill='both',expand=True,padx=14,pady=8)
        a=ttk.Frame(abas,padding=10); b=ttk.Frame(abas,padding=10); abas.add(a,text='Documentos'); abas.add(b,text='Pesquisar')
        barra=ttk.Frame(a); barra.pack(fill='x',pady=(0,8))
        self.bt=ttk.Button(barra,text='Importar / atualizar documento',command=self.escolher); self.bt.pack(side='left')
        ttk.Button(barra,text='Atualizar lista',command=self.atualizar).pack(side='left',padx=8)
        ttk.Button(barra,text='Indexar significado',command=self.indexar_significado).pack(side='left',padx=8)
        ttk.Label(a,text='O original permanece no local escolhido; o índice guarda os textos extraídos.').pack(anchor='w',pady=(0,8))
        self.lista=ttk.Treeview(a,columns=('nome','formato','trechos','caminho'),show='headings')
        for col,t,w in [('nome','Arquivo',220),('formato','Formato',70),('trechos','Trechos',70),('caminho','Caminho original',450)]:
            self.lista.heading(col,text=t); self.lista.column(col,width=w,stretch=col in ('nome','caminho'))
        scroll=ttk.Scrollbar(a,command=self.lista.yview); self.lista.configure(yscrollcommand=scroll.set); scroll.pack(side='right',fill='y'); self.lista.pack(fill='both',expand=True)
        linha=ttk.Frame(b); linha.pack(fill='x'); self.pergunta=ttk.Entry(linha); self.pergunta.pack(side='left',fill='x',expand=True); self.pergunta.bind('<Return>',lambda e:self.pesquisar())
        self.modo=ttk.Combobox(linha,values=('Por palavras','Por significado','Híbrida'),state='readonly',width=18); self.modo.current(0); self.modo.pack(side='left',padx=4)
        ttk.Button(linha,text='Pesquisar',command=self.pesquisar).pack(side='left',padx=8)
        self.saida=tk.Text(b,wrap='word',state='disabled',font=('Segoe UI',11)); s=ttk.Scrollbar(b,command=self.saida.yview); self.saida.configure(yscrollcommand=s.set); s.pack(side='right',fill='y'); self.saida.pack(fill='both',expand=True,pady=10)
        self.atualizar(); root.after(100,self.verificar)
    def fechar(self):
        if self.ocupado: messagebox.showinfo('Maestro','Aguarde a operação documental terminar.'); return
        self.root.destroy()
    def atualizar(self):
        try:
            rows=resumo(BANCO); self.lista.delete(*self.lista.get_children())
            for nome,fmt,caminho,n in rows: self.lista.insert('', 'end', values=(nome,fmt,n,caminho))
            self.status.set(f'{len(rows)} documento(s) no índice.')
        except Exception as e: messagebox.showerror('Biblioteca',str(e))
    def escolher(self):
        if self.ocupado:return
        caminho=filedialog.askopenfilename(initialdir=str(RAIZ/'Maestro_Documentos'),filetypes=[('Documentos aceitos','*.pdf *.docx *.txt *.md'),('PDF','*.pdf'),('Word','*.docx'),('Texto','*.txt *.md')])
        if not caminho:return
        if not messagebox.askyesno('Autorizar indexação',f'Importar ou atualizar apenas este documento no índice local?\n\n{caminho}\n\nO texto ficará armazenado no SQLite, sem criptografia. Será criado backup antes de alterações. Limites: 10 MiB, 100 páginas PDF e 200 mil caracteres.'):return
        self.ocupado=True; self.bt.configure(state='disabled'); self.status.set('Indexando documento selecionado...')
        def trabalho():
            try: self.q.put((True,importar(caminho,BANCO,RAIZ/'Maestro_Dados'/'Backups_Documentais')))
            except Exception as e: self.q.put((False,str(e)))
        threading.Thread(target=trabalho,daemon=True).start()
    def verificar(self):
        try: ok,r=self.q.get_nowait()
        except queue.Empty: pass
        else:
            if ok != 'progresso':
                self.ocupado=False; self.bt.configure(state='normal')
            if ok == 'progresso':
                self.ocupado=True; self.bt.configure(state='disabled'); self.status.set(r)
            elif ok == 'busca':
                self.status.set('Consulta concluída.'); self.mostrar(r)
            elif ok == 'vetores':
                self.status.set(r); messagebox.showinfo('Indexação semântica',r)
            elif ok == 'erro_busca':
                self.status.set('Consulta interrompida.'); self.mostrar(r)
            elif ok == 'erro_vetores':
                self.status.set('Indexação interrompida.'); messagebox.showerror('Indexação semântica',r)
            elif ok:
                self.atualizar(); msg=f'{r.situacao}: {r.quantidade} trecho(s).'; self.status.set(msg)
                if r.avisos: messagebox.showwarning('Importação — avisos',msg+'\n'+'\n'.join(r.avisos))
                else: messagebox.showinfo('Importação',msg)
            else: self.status.set('Importação interrompida.'); messagebox.showerror('Importação',r)
        self.root.after(100,self.verificar)
    def indexar_significado(self):
        if self.ocupado:return
        if not messagebox.askyesno('Autorizar embeddings','Gerar vetores dos documentos já importados, em lotes de 2, com o EmbeddingGemma local? Apenas o índice vetorial documental será atualizado; o texto e os bancos históricos não serão alterados. Será feito backup dos vetores antes de alterações. O índice não é criptografado.'):return
        self.ocupado=True; self.bt.configure(state='disabled'); self.status.set('Preparando indexação semântica...')
        def trabalho():
            try:
                n,t=indexar_vetores(BANCO,autorizar=True,progresso=lambda a,b:self.q.put(('progresso',f'Vetores novos: {a}/{b}')))
                self.q.put(('vetores',f'{n} vetores gerados; {t} trechos no índice.'))
            except Exception as e:self.q.put(('erro_vetores',str(e)))
        threading.Thread(target=trabalho,daemon=True).start()
    def mostrar(self,texto):
        self.saida.configure(state='normal'); self.saida.delete('1.0','end'); self.saida.insert('1.0',texto); self.saida.configure(state='disabled')
    def pesquisar(self):
        if self.ocupado:return
        pergunta=self.pergunta.get(); modo=self.modo.get()
        self.ocupado=True; self.bt.configure(state='disabled'); self.status.set('Pesquisando...')
        def trabalho():
            try:
                aviso=''
                if modo=='Por palavras':fontes=buscar_documentos(pergunta,indice=BANCO,limite=8)
                else:
                    r=pesquisar_vetorial(pergunta,BANCO,'significado' if modo=='Por significado' else 'hibrida',limite=8); fontes=r.fontes
                    aviso=f'Cobertura vetorial: {r.cobertura}/{r.total} trechos.\n'
                    if r.cobertura<r.total:aviso+='Use Indexar significado para completar os vetores.\n'
                texto=aviso+apresentar(validar_fontes_documentais(pergunta,fontes,BANCO))
                self.q.put(('busca',texto))
            except Exception as e:self.q.put(('erro_busca',str(e)))
        threading.Thread(target=trabalho,daemon=True).start()

if __name__=='__main__':
    root=tk.Tk(); Janela(root); root.mainloop()
