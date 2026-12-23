# -*- coding: utf-8 -*-
"""12.0F: consultas individuais explicitas, sem autonomia."""
import contextlib
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import types
import unicodedata

HASHES = {'langgraph_agentes_90A/maestro_agentes.py': '20854b31f80462e9f351c99e360847b9f6791ce110337a4fc9d02f286d93618f', 'langgraph_planejamento_90B/maestro_planejamento.py': '7126a8b8187f878358144933bda8252d74507b7813d52e251f8d366f018de350', 'langgraph_especialistas_rag_90C/maestro_especialistas_rag.py': '01737ec1a77f54f7df3ee0f5228e6f973f3ec7eb59fbc4437ea697cadca2bdeb', 'langgraph_programador_analista_90D/maestro_programador_analista.py': '137dbceab526d1a2f7b8b3589da5d610d15f327309c3287e707535f21d694574', 'langgraph_professor_redator_90E/maestro_professor_redator.py': 'c16e5a1a6d988756c159fce15b182d0a1baebf4e8f36ce78af63dee6fbb87aa5', 'langgraph_verificador_seguranca_90F/maestro_verificador_seguranca.py': 'abfc75883c21d3e90a60c44024f60287ab36803f2b877ed07be2012d1bb0d643', 'langchain_ferramentas_70C/maestro_ferramentas.py': '22ddb0e3631de48af00c184524821cf0ad2a4592f7e5aed7203712c4bb80a75a', 'langchain_qwen_70F/maestro_qwen.py': '9e1294434dd7581f10f5fcf053e77921d1833b5da0781dc5bc0f5d8daceeafae', 'langchain_documental_70E/maestro_documental.py': '030f44079f92376dba78199f055e8b6576b2ead6d0993bfe1f418de698c94147', 'langchain_historico_70D/maestro_historico.py': '0f3b934b5195e07ff900373ffdce5ec961323d0067c0dacb7b1dfd81649de02f'}
LOCK = threading.Lock()
AJUDA = """Use /agente seguido do nome e da tarefa (até 300 caracteres).
/agente professor Explique o laço for em Python.
/agente programador Revise este código: print(2+2)
/agente analista Compare 12 e 18.
/agente redator Escreva um convite para uma aula.
/agente memoria decisões anteriores do projeto Maestro
/agente pesquisador Python
/agente supervisor ensino: Explique Python
/agente planejador ensino: Explique Python; redacao: Crie um convite
/agente seguranca programacao: Revise o código
/agente verificador documental: Python
Supervisor, Planejador e Segurança apenas conferem propostas. Verificador reconfere a primeira fonte retornada. Não executa código nem modifica arquivos."""
ROLES = {'supervisor','planejador','memoria','pesquisador','programador','analista','professor','redator','verificador','seguranca'}
ROTAS = {'programador':'programacao','analista':'analise','professor':'ensino','redator':'redacao','memoria':'historico','pesquisador':'documental'}

def normal(t):
    return ''.join(c for c in unicodedata.normalize('NFD',t.casefold()) if not unicodedata.combining(c))

def interpretar(pergunta, modo):
    p = pergunta.strip().split(maxsplit=2)
    if not p or p[0].casefold() != '/agente': return None
    if len(p)!=3 or normal(p[1]) not in ROLES or modo not in ('rapido','detalhado') or not 1<=len(p[2].strip())<=1200:
        raise ValueError(AJUDA)
    return {'agente':normal(p[1]),'pedido':p[2].strip(),'modo':modo}

def tarefas_explicitas(texto, modo):
    itens=[]
    for item in texto.split(';'):
        item=item.strip()
        if normal(item)=='projetos':
            itens.append({'tipo':'projetos','modo':modo});continue
        tipo, sep, q = item.partition(':')
        tipo=normal(tipo.strip())
        if not sep or tipo not in ('historico','documental','programacao','analise','ensino','redacao'):
            raise ValueError('Declare tipo: pergunta; no máximo quatro etapas.')
        t={'tipo':tipo,'pergunta':q.strip(),'modo':modo}
        if tipo=='documental': t['busca']='palavras'
        itens.append(t)
    return itens

def tarefas(req):
    a,q,modo=req['agente'],req['pedido'],req['modo']
    if a in ('supervisor','planejador','seguranca','verificador'):
        ts=tarefas_explicitas(q,modo)
        if a=='verificador' and (len(ts)!=1 or ts[0]['tipo'] not in ('historico','documental')):
            raise ValueError('Verificador: uma única consulta historico: pergunta ou documental: pergunta.')
        return ts
    if a=='analista' and normal(q)=='projetos': return [{'tipo':'projetos','modo':modo}]
    t={'tipo':ROTAS[a],'pergunta':q,'modo':modo}
    if a=='pesquisador': t['busca']='palavras'
    return [t]

def sha(b):
    return hashlib.sha256(b.replace(b'\\r\\n',b'\\n')).hexdigest()

def conferidos(base):
    arquivos={}
    for rel,h in HASHES.items():
        p=base/rel
        if p.resolve(strict=True)!=p or not p.is_file(): raise RuntimeError('Caminho divergente: '+rel)
        raw=p.read_bytes()
        if sha(raw)!=h: raise RuntimeError('Hash divergente: '+rel)
        arquivos[p.stem]=(p,raw)
    return arquivos

def carregar(arquivos,nome):
    p,raw=arquivos[nome]
    if nome in sys.modules: raise RuntimeError('Modulo preexistente: '+nome)
    m=types.ModuleType(nome);m.__file__=str(p);sys.modules[nome]=m
    try: exec(compile(raw,str(p),'exec'),m.__dict__)
    except BaseException:
        sys.modules.pop(nome,None);raise
    return m

def executar(req, root, base, mods):
    a=req['agente']
    p=mods['maestro_planejamento']; seg=mods['maestro_verificador_seguranca']
    ts=tarefas(req)
    # Reutiliza as funcoes reais de planejamento, sem iniciar um grafo adicional.
    selecao=p.supervisor(ts)
    plano=p.planejador(selecao)
    seg.conferir_permissoes(ts,plano)
    if a in ('supervisor','planejador','seguranca'):
        linhas=['Agente '+a+' — proposta conferida, nenhuma tarefa executada.']
        for passo in plano:
            c=passo['consulta']
            linhas.append(f"Etapa {passo['etapa']}: agente {passo['agente']} | {c['tipo']} | ferramentas: {', '.join(passo['ferramentas'])}")
        if a=='seguranca': linhas.append('Permissões previstas conferidas; não concede autorização de escrita ou execução autônoma.')
        return '\n'.join(linhas)
    if a in ('programador','analista','professor','redator'):
        if a in ('programador','analista'):
            m=mods['maestro_programador_analista']
            f=m.criar_consultas(root/'Maestro_Dados'/'projetos_v054.sqlite3')
        else:
            m=mods['maestro_professor_redator']; f=m.criar_consultas()
        resultado=m.executar_plano(ts,plano,f)[0]['dados']
        if isinstance(resultado,list):
            return 'Analista — projetos (somente leitura):\n'+('\n'.join(f"{x['id']} — {x['nome']}" for x in resultado) or 'Nenhum projeto.')
        return 'Agente '+a+' — resposta do Qwen, sem verificação documental. Código sugerido não foi executado.\n\n'+resultado
    if os.environ.get('MAESTRO_RAG_ATIVO','1').strip().casefold() in ('0','false','off','nao','não','desligado'):
        return 'RAG desativado. Nenhuma fonte consultada.'
    tipo=ts[0]['tipo']
    if tipo=='historico':
        backends=mods['maestro_historico'].Historico(root).backends()
    else:
        backends=mods['maestro_documental'].Documental(root).backends()
    # Os outros dois contratos ficam sem backend; o executor só chama a rota escolhida.
    tools=mods['maestro_ferramentas'].criar_ferramentas(backends)
    esp=mods['maestro_especialistas_rag'].Especialistas(tools)
    res=esp.executar_plano(ts,plano)
    if res['estado']!='concluido' or len(res['resultados'])!=1:
        raise RuntimeError('Consulta do especialista falhou')
    item=res['resultados'][0]; fs=item['fontes']
    if not fs:
        aviso='Nenhuma fonte verificável encontrada.'
        if tipo=='historico': aviso+=' Esta rota histórica 5.7A tem escopo limitado; use /buscarhistorico para busca mais ampla.'
        return aviso
    if a=='verificador':
        estado=seg.conferir_citacao(ts[0],fs[0],esp,plano=plano)
        return 'Verificador — primeira fonte reconferida: '+estado+'\n\n'+mods['maestro_qwen'].extrativa(fs[:1],[fs[0]['referencia']],tipo)
    texto=mods['maestro_qwen'].extrativa(fs,[f['referencia'] for f in fs],tipo)
    return 'Agente '+a+' — consulta local.\n\n'+texto

def worker():
    root=Path(__file__).resolve().parent
    base=Path.home().resolve()/'Maestro_Ambientes'
    if Path(sys.prefix).resolve()!=base/'langgraph_env' or importlib.metadata.version('langgraph')!='1.2.24' or importlib.metadata.version('langchain-core')!='1.8.4':
        raise RuntimeError('Ambiente incompatível')
    arquivos=conferidos(base)
    sys.path.insert(0,str(root))
    from ponte_langchain_maestro import rede
    sys.addaudithook(rede)
    req=json.loads(sys.stdin.read(16000))
    if type(req) is not dict or set(req)!={'agente','pedido','modo'} or interpretar('/agente '+req['agente']+' '+req['pedido'],req['modo'])!=req:
        raise ValueError('Entrada inválida')
    with contextlib.redirect_stdout(sys.stderr):
        mods={}
        for nome in ('maestro_agentes','maestro_planejamento','maestro_verificador_seguranca','maestro_ferramentas','maestro_qwen','maestro_programador_analista','maestro_professor_redator','maestro_especialistas_rag','maestro_historico','maestro_documental'):
            mods[nome]=carregar(arquivos,nome)
        try: texto=executar(req,root,base,mods)
        except ValueError as e: texto='Consulta recusada: '+str(e)
    print(json.dumps({'resposta':texto},ensure_ascii=True),flush=True)

def responder(pergunta,modelo,modo):
    try:req=interpretar(pergunta,modo)
    except ValueError:return AJUDA
    if req is None:return None
    if modelo!='qwen3:1.7b' or os.environ.get('MAESTRO_LANGGRAPH_ATIVO','1')=='0' or os.environ.get('MAESTRO_LANGCHAIN_ATIVO','1')=='0':
        return 'Agentes desativados ou modelo incompatível.'
    exe_linux = Path.home() / "Maestro_Ambiente_Linux" / "venv" / "bin" / "python"
    flag_linux = os.environ.get("MAESTRO_LINUX_46D_ATIVO")
    usar_linux = (
        flag_linux == "1"
        or (
            flag_linux != "0"
            and sys.platform.startswith("linux")
            and exe_linux.is_file()
            and os.access(exe_linux, os.X_OK)
        )
    )
    if usar_linux:
        try:
            from maestro_agentes_linux_46d import transporte
            return transporte(req)
        except Exception:
            return "Agente Linux indisponível ou consulta recusada."
    try:
        from ponte_langchain_maestro import ambiente_limpo
        base=Path.home().resolve()/'Maestro_Ambientes'; exe=(Path.home() / "Maestro_Ambiente_Linux" / "venv" / "bin" / "python")
        if exe.resolve(strict=True)!=exe:raise RuntimeError('Ambiente redirecionado')
        with LOCK:
            p=subprocess.run([str(exe),'-I','-B','-X','utf8',str(Path(__file__).resolve()),'--worker'],input=json.dumps(req,ensure_ascii=False),encoding='utf8',stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=ambiente_limpo(),cwd=Path(__file__).resolve().parent,timeout=360,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if p.returncode or len(p.stdout)>180000:raise RuntimeError('Worker indisponível')
        d=json.loads(p.stdout)
        if set(d)!={'resposta'} or not isinstance(d['resposta'],str) or not 1<=len(d['resposta'])<=100000:raise RuntimeError('Retorno inválido')
        return d['resposta']
    except Exception:
        return 'Especialista indisponível ou consulta falhou. Confira o ambiente LangGraph, Ollama e os índices locais. Nenhuma resposta será inventada.'

if __name__=='__main__':
    if sys.argv[1:]!=['--worker']:sys.exit(2)
    try:worker()
    except Exception as e:
        print(type(e).__name__,file=sys.stderr);sys.exit(1)
