"""Painel local de consulta, separado da interface original do Maestro."""
import tkinter as tk
from tkinter import ttk
from . import biblioteca as b

def main():
    w=tk.Tk();w.title('Maestro Skills — biblioteca local');w.geometry('850x580');w.configure(bg='#151515')
    head=tk.Label(w,text='MAESTRO SKILLS 14.0',bg='#151515',fg='#D4AF37',font=('Segoe UI',20,'bold'));head.pack(pady=12)
    status=tk.Label(w,bg='#151515',fg='#eeeeee',justify='left');status.pack(padx=15,anchor='w')
    busca=tk.StringVar();entry=ttk.Entry(w,textvariable=busca);entry.pack(fill='x',padx=15,pady=8)
    cols=('id','versao','estado');tree=ttk.Treeview(w,columns=cols,show='headings',height=9)
    for k in cols:tree.heading(k,text=k.capitalize());tree.column(k,width=300 if k=='id' else 120)
    tree.pack(fill='both',expand=True,padx=15)
    details=tk.Text(w,height=9,bg='#222222',fg='#eeeeee',wrap='word',font=('Segoe UI',10));details.pack(fill='both',expand=True,padx=15,pady=10)
    details.config(state='disabled')
    def show(_=None):
        sel=tree.selection()
        if not sel:return
        i,v,_=tree.item(sel[0],'values')
        with b.connect() as c:r=c.execute('SELECT definicao,fonte FROM skills WHERE id=? AND versao=?',(i,int(v))).fetchone()
        details.config(state='normal');details.delete('1.0','end');details.insert('end',(r[0]+'\nFonte: '+r[1]) if r else 'Não encontrada');details.config(state='disabled')
    def refresh(*_):
        try:
            status.config(text=b.resumo().split('\n')[1]);tree.delete(*tree.get_children())
            q=b.norm(busca.get());
            with b.connect() as c:rows=c.execute('SELECT id,versao,estado,definicao FROM skills ORDER BY id,versao DESC LIMIT 2000').fetchall()
            for i,v,e,d in rows:
                if not q or q in b.norm(i+' '+e+' '+d):tree.insert('','end',values=(i,v,e))
        except Exception as e:status.config(text='Catálogo indisponível: '+type(e).__name__)
    busca.trace_add('write',refresh);tree.bind('<<TreeviewSelect>>',show);ttk.Button(w,text='Atualizar',command=refresh).pack(pady=6);refresh();w.mainloop()
if __name__=='__main__':main()
