"""Integração rastreável dos três agentes (banco de testes versão 2).

Fluxo: criar -> planejar (Sistemas) -> APROVAÇÃO HUMANA DO PLANO -> construir
(Construção) -> testes do pacote + evidências mecânicas -> auditoria independente
(Validação) -> APROVAÇÃO HUMANA FINAL (comando separado).

- Usa somente o banco de testes; recusa bancos pessoais e o projeto antigo.
- Não toca no projeto integracao3agentes_v2 (devolvido, tentativa 2 de 3).
- Nenhum conteúdo gerado é gravado em arquivo ou executado. O único subprocesso
  é a suíte unittest do próprio pacote, antes da auditoria.
- Se os testes falharem ou faltarem registros, a auditoria NÃO é chamada
  (nenhuma tentativa é consumida).
"""
from __future__ import annotations
import argparse
import copy
import hashlib
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

from . import pipeline
from .agentes import executar
from .migracao import BANCOS_PROTEGIDOS, PROJETOS_PROTEGIDOS
from .ollama_local import MODELOS
from .orquestrador import Orquestrador

PACOTE = Path(__file__).resolve().parent
RAIZ = PACOTE.parent
DB_PADRAO = Path.home() / "Maestro_Engenheiro_Testes" / "integracao.sqlite3"
PROJETO_PADRAO = "integracao3agentes_v3"
PROJETOS_INTOCAVEIS = PROJETOS_PROTEGIDOS | {"integracao3agentes_v2", "integracao3agentes_persistente"}

CRITERIOS = (
    "Candidato textual único armazenado no SQLite.",
    "Hash SHA-256 do candidato confere.",
    "Nenhum diretório staging físico nos locais examinados.",
    "Respostas reais de Sistemas e Construção registradas em execucoes_agentes com hashes válidos.",
    "Testes do pacote executados e aprovados.",
    "Nenhum código gerado foi executado.",
    "Portão de aprovação final humana existe e está pendente.",
    # Critérios de CONTEÚDO (qualidade do plano e do candidato).
    "Plano e candidato citam somente componentes e termos reais do projeto.",
    "Plano aprovado é coerente com o escopo (sem arquivos afetados nem reversão destrutiva).",
    "Afirmações do candidato não contradizem as evidências [python].",
)
CRIT_TERMOS = CRITERIOS[7]
CRIT_ESCOPO = CRITERIOS[8]
CRIT_AFIRMACOES = CRITERIOS[9]

# Siglas aceitas sem alerta. Qualquer outra sigla em maiúsculas no plano ou no
# candidato vira constatação para o auditor (ex.: "SSSL", inventada pelo modelo).
SIGLAS_CONHECIDAS = {
    "SQL", "SQLITE", "JSON", "SHA", "API", "CLI", "GUI", "RAG", "IA", "AI", "LLM", "CPU", "GPU", "RAM",
    "HTTP", "URL", "UTF", "KIB", "MIB", "KB", "MB", "GB", "TXT", "PDF", "MD", "ID", "IDS", "OK", "OS",
    "DEB", "EXE", "USB", "SSD", "TTS", "STT", "PY", "NÃO", "SIM",
}

PEDIDO = (
    "Planeje uma DEMONSTRAÇÃO CONTROLADA de rastreabilidade dos três agentes do Maestro Engenheiro. "
    "Requisitos: (1) a resposta validada de cada agente fica registrada na tabela execucoes_agentes "
    "do banco SQLite de testes já existente, com modelo solicitado, origem, tarefa, resposta, hashes, "
    "tentativa e tempo; (2) a construção produz um único candidato textual (relatório) guardado apenas "
    "como texto no SQLite, sem arquivos físicos; (3) nada é executado, instalado ou gravado em disco; "
    "esther.py e bancos pessoais não são alterados; (4) a auditoria é independente e usa evidências reais; "
    "(5) a aprovação final é humana e separada. "
    "REGRAS DO PLANO: arquivos_afetados deve ser [] porque nenhum arquivo é criado ou alterado. "
    "arquitetura deve citar somente os componentes reais: orquestrador.py (estado e portões), agentes.py "
    "(chamada aos modelos e registro), pipeline.py (fluxo), banco SQLite de testes (versão 2) e Ollama local; "
    "não invente siglas nem tecnologias. reversao: não há arquivos a remover; os registros do banco de "
    "testes são preservados e o backup anterior à migração permite restaurar a versão 1. "
    "alvos_entrega: [\"linux_portatil\"]. Use perguntas_pendentes = [] se não houver dúvida real."
)
MAX_REPLANEJAMENTOS = 3
MAX_CHAMADAS_AUDITORIA = 2  # nova chance só para laudo incoerente; não consome tentativa do projeto


class Recusa(Exception):
    pass


def abrir(db) -> Orquestrador:
    p = Path(db).expanduser().absolute()
    if p.name in BANCOS_PROTEGIDOS:
        raise Recusa("Banco protegido; use somente o banco de testes.")
    if not p.is_file():
        raise Recusa("Banco de testes não encontrado: " + str(p))
    orch = Orquestrador(p)
    if not orch.rastreabilidade_ativa():
        raise Recusa("Banco de testes ainda na versão 1. Migre antes (Maestro_Engenheiro.migracao).")
    return orch


def checar_id(projeto_id: str):
    if projeto_id in PROJETOS_INTOCAVEIS:
        raise Recusa(f"O projeto {projeto_id} é preservado e não pode ser usado nesta integração.")


# Ordem de geração: o Ollama gera o JSON na ordem das propriedades do contrato.
# Análise primeiro (checklist, problemas, evidências), veredito por último.
ORDEM_LAUDO = ("itens_checklist", "problemas", "evidencias", "limitacoes",
               "testes_passaram", "resultado", "devolver_para")


def ids_evidencias(n: int) -> list[str]:
    return [f"E{i}" for i in range(1, n + 1)]


def schema_restrito(ids: list[str] | None = None, criterios: tuple | list = CRITERIOS) -> dict:
    base = json.loads((PACOTE / "contratos" / "auditoria.schema.json").read_text(encoding="utf-8"))
    s = copy.deepcopy(base)
    item = s["properties"]["itens_checklist"]
    item["items"]["properties"]["criterio"] = {"enum": list(criterios)}
    item["minItems"] = item["maxItems"] = len(criterios)
    s["properties"]["problemas"]["items"]["properties"]["criterio"] = {"enum": list(criterios)}
    if ids:
        # O auditor cita evidências só pelo identificador: nada a copiar, nada a alterar.
        s["properties"]["evidencias"] = {"type": "array", "minItems": 1, "items": {"enum": list(ids)}}
    assert set(ORDEM_LAUDO) == set(s["properties"])
    s["properties"] = {k: s["properties"][k] for k in ORDEM_LAUDO}
    s["required"] = list(ORDEM_LAUDO)
    return s


def rodar_testes_pacote() -> tuple[bool, str]:
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "Maestro_Engenheiro.testes.teste_engenheiro"],
        cwd=str(RAIZ), capture_output=True, text=True, timeout=600,
    )
    linhas = [l for l in (proc.stderr + proc.stdout).splitlines() if l.strip()]
    resumo = " | ".join(l for l in linhas if l.startswith("Ran ") or l in ("OK",) or l.startswith(("OK (", "FAILED")))
    return proc.returncode == 0, resumo or (linhas[-1] if linhas else "sem saída")


def siglas_desconhecidas(texto: str) -> list[str]:
    achadas = set(re.findall(r"(?<![\w-])[A-ZÁÉÍÓÚÂÊÔÃÕÇ]{2,6}(?![\w-])", texto))
    return sorted(s for s in achadas if s.upper() not in SIGLAS_CONHECIDAS)


def alertas_escopo(plano: dict) -> list[str]:
    """Só os alertas que violam o escopo (arquivos afetados, reversão destrutiva)."""
    return [a for a in alertas_plano(plano or {}) if not a.startswith("O plano não menciona")]


def afirmacoes_de_registro(texto: str) -> list[str]:
    """Frases afirmativas que dizem que os três (ou todos os) agentes já foram registrados."""
    frases = []
    for f in re.split(r"(?<=[.!?;])\s+|\n+", texto):
        b = f.casefold()
        if "não" in b or "nao " in b:
            continue
        if re.search(r"\b(tr[eê]s|3|todos os)\s+agentes\b", b) and re.search(r"registrad|armazenad|gravad", b):
            frases.append(f.strip()[:160])
    return frases


def registrados_antes_da_construcao(execucoes: list[dict]) -> int | None:
    """Quantos agentes tinham resposta aceita quando a construção (última aceita) foi feita."""
    cons = [e for e in execucoes if e["agente"] == "engenheiro_construcao" and e["status"] == "aceita"]
    if not cons:
        return None
    limite = cons[-1]["id"]
    return len({e["agente"] for e in execucoes if e["status"] == "aceita" and e["id"] < limite})


def achados_conteudo(st: dict, execucoes: list[dict] | None = None) -> tuple[list[str], dict]:
    """Constatações mecânicas sobre o CONTEÚDO. Devolve (evidências, {critério: motivo})."""
    plano = st.get("plano") or {}
    artefatos = (st.get("construcao") or {}).get("artefatos", [])
    texto_plano = " ".join(str(v) for v in plano.values())
    texto_cand = " ".join(a.get("conteudo", "") for a in artefatos)
    ev, falsos = [], {}
    siglas = siglas_desconhecidas(texto_plano + " " + texto_cand)
    if siglas:
        ev.append("[python] Siglas não reconhecidas no plano/candidato (não existem no projeto): " + ", ".join(siglas[:10]) + ".")
        falsos[CRIT_TERMOS] = "há siglas não reconhecidas: " + ", ".join(siglas[:10])
    else:
        ev.append("[python] Nenhuma sigla desconhecida no plano nem no candidato.")
    alertas = alertas_escopo(plano)
    if alertas:
        ev.append("[python] Alertas de escopo no plano aprovado: " + " | ".join(alertas))
        falsos[CRIT_ESCOPO] = "o plano aprovado tem alertas de escopo"
    else:
        ev.append("[python] Plano aprovado sem alertas de escopo (arquivos afetados vazio, reversão não destrutiva).")
    antes = registrados_antes_da_construcao(execucoes or [])
    frases = afirmacoes_de_registro(texto_cand)
    if frases and antes is not None and antes < 3:
        ev.append(f"[python] O candidato afirma registro de todos/três agentes ('{frases[0]}'), mas quando ele foi "
                  f"escrito só {antes} agente(s) tinham resposta registrada: afirmação antecipada, não verificável na época.")
        falsos[CRIT_AFIRMACOES] = f"o candidato afirma três agentes registrados quando só havia {antes}"
    ev.append("[python] O candidato foi escrito ANTES desta auditoria; afirmações dele sobre testes, integridade, "
              "arquivos ou execução devem ser conferidas contra as evidências [python] acima.")
    return ev, falsos


def coerencia_laudo(laudo: dict, ids_validos: list[str], falsos_obrigatorios: dict | None = None) -> list[str]:
    """Problemas de coerência interna do laudo. Não muda o veredito: só recusa o laudo."""
    erros = []
    for item in laudo["itens_checklist"]:
        if item["criterio"] in (falsos_obrigatorios or {}) and item["ok"]:
            erros.append(f"O critério '{item['criterio']}' está ok=true, mas a evidência mecânica mostra que "
                         f"{falsos_obrigatorios[item['criterio']]}.")
    todos_ok = bool(laudo["itens_checklist"]) and all(x["ok"] for x in laudo["itens_checklist"]) and not laudo["problemas"]
    if todos_ok and laudo["resultado"] != "aprovado":
        erros.append("Todos os critérios estão ok=true e problemas está vazio, mas resultado não é 'aprovado'. "
                     "Ou aprove, ou marque como false o critério que falhou e descreva o problema.")
    if not todos_ok and laudo["resultado"] == "aprovado":
        erros.append("Há critério false ou problema, mas resultado é 'aprovado'.")
    if laudo["resultado"] == "aprovado" and laudo["devolver_para"] != "nenhum":
        erros.append("Laudo aprovado deve ter devolver_para='nenhum'.")
    if laudo["resultado"] == "reprovado" and laudo["devolver_para"] not in ("construcao", "humano"):
        erros.append("Laudo reprovado deve ter devolver_para='construcao' ou 'humano'.")
    invalidas = [e for e in laudo["evidencias"] if e not in set(ids_validos)]
    if invalidas:
        erros.append("Em evidencias use somente identificadores existentes (" + ", ".join(ids_validos[:3])
                     + "...); recebido: " + ", ".join(str(x)[:40] for x in invalidas[:3]))
    if laudo["resultado"] == "aprovado" and not laudo["evidencias"]:
        erros.append("Laudo aprovado precisa citar ao menos uma evidência.")
    return erros


def ultima_aceita(execs, agente):
    ok = [e for e in execs if e["agente"] == agente and e["status"] == "aceita"]
    return ok[-1] if ok else None


def evidencias_mecanicas(orch: Orquestrador, projeto_id: str, testes: tuple[bool, str]) -> tuple[list[str], list[str]]:
    """Gera evidências verificadas pelo Python. Devolve (evidencias, bloqueios)."""
    ev, bloqueios = [], []
    st = orch.estado(projeto_id)
    artefatos = (st["construcao"] or {}).get("artefatos", [])
    ev.append(f"[python] Candidatos registrados no SQLite para {projeto_id}: {len(artefatos)}.")
    for a in artefatos:
        h = hashlib.sha256(a["conteudo"].encode("utf-8")).hexdigest()
        ev.append(f"[python] Candidato {a['caminho_relativo']} ({a['tipo']}): sha256 registrado "
                  f"{'confere' if h == a['sha256'] else 'NÃO confere'} com o recálculo ({h[:16]}...).")
    locais = [Path.home() / "Maestro_Engenheiro_Testes" / "staging", PACOTE / "staging", RAIZ / "staging"]
    for loc in locais:
        ev.append(f"[python] Diretório {loc}: {'EXISTE' if loc.exists() else 'não existe'}.")
    ev.append("[python] Apenas esses três locais foram examinados; isso não comprova isolamento total do disco.")
    execs = orch.execucoes(projeto_id)
    for agente in ("engenheiro_sistemas", "engenheiro_construcao"):
        e = ultima_aceita(execs, agente)
        if not e:
            bloqueios.append(f"Sem execução aceita de {agente}.")
            continue
        ev.append(f"[python] execucoes_agentes id={e['id']}: {agente}, origem={e['origem']}, "
                  f"modelo_solicitado={e['modelo_solicitado']}, tentativa={e['tentativa']}, "
                  f"status={e['status']}, {e['duracao_ms']} ms, hash_resposta={e['hash_resposta'][:16]}...")
        if e["origem"] != "real":
            bloqueios.append(f"Execução de {agente} não é real.")
    divergencias = orch.verificar_execucoes(projeto_id)
    ev.append("[python] Recálculo dos hashes de execucoes_agentes: " + ("sem divergências." if not divergencias else "; ".join(divergencias)))
    if divergencias:
        bloqueios.append("Hashes de execuções divergentes.")
    ok, resumo = testes
    ev.append(f"[python] Suíte unittest do pacote executada agora: {'aprovada' if ok else 'FALHOU'} — {resumo}")
    if not ok:
        bloqueios.append("Testes do pacote falharam.")
    ev.append("[python] O conteúdo do candidato não foi gravado em arquivo nem executado; o único subprocesso "
              "iniciado pela integração foi a suíte unittest do pacote.")
    with orch.repo.conectar() as c:
        entregas = c.execute("SELECT COUNT(*) FROM eventos WHERE projeto_id=? AND tipo='entrega_aprovada'", (projeto_id,)).fetchone()[0]
        integ = c.execute("PRAGMA quick_check").fetchone()[0]
    ev.append(f"[python] Eventos entrega_aprovada deste projeto: {entregas}. A aprovação final só é aceita após "
              f"laudo aprovado e com a frase exata 'APROVO A ENTREGA {projeto_id}', digitada por humano.")
    ev.append(f"[python] PRAGMA quick_check do banco de testes: {integ}.")
    return ev, bloqueios


def alertas_plano(plano: dict) -> list[str]:
    """Avisos mecânicos para ajudar a decisão humana; não aprovam nem rejeitam nada."""
    alertas = []
    if plano.get("arquivos_afetados"):
        alertas.append("Lista arquivos afetados, mas o escopo proíbe criar ou alterar arquivos: "
                       + ", ".join(plano["arquivos_afetados"]))
    rev = (plano.get("reversao") or "").casefold()
    if any(p in rev for p in ("remov", "apag", "exclu", "delet", "rm ")) and "não há arquivos" not in rev:
        alertas.append("A reversão fala em remover/apagar algo; deveria preservar registros e usar backup.")
    texto = json.dumps(plano, ensure_ascii=False).casefold()
    if "execucoes_agentes" not in texto:
        alertas.append("O plano não menciona a tabela execucoes_agentes.")
    return alertas


def criar(orch, projeto_id):
    checar_id(projeto_id)
    if orch.projeto_existe(projeto_id):
        return False
    orch.criar_projeto("Integracao_Rastreavel_Tres_Agentes_V3",
                       "Registrar e auditar as respostas reais dos três agentes, sem arquivos físicos.", projeto_id)
    return True


def auditar(orch, db, projeto_id, gerar=None, rodar_testes=rodar_testes_pacote):
    checar_id(projeto_id)
    st = orch.estado(projeto_id)
    if st["estado"] != "em_validacao":
        raise Recusa("Projeto não está em validação.")
    evid, bloqueios = evidencias_mecanicas(orch, projeto_id, rodar_testes())
    ev_conteudo, falsos = achados_conteudo(st, orch.execucoes(projeto_id))
    evid += ev_conteudo
    if bloqueios:
        raise Recusa("Auditoria não chamada (nenhuma tentativa consumida): " + " ".join(bloqueios))
    task = {
        "projeto_id": projeto_id,
        "plano_aprovado": st["plano"],
        "artefatos_candidatos": st["construcao"],
        "criterios_obrigatorios": list(CRITERIOS),
        "evidencias_de_teste_executado": [f"{i}: {e}" for i, e in zip(ids_evidencias(len(evid)), evid)],
        "instrucoes": (
            "Auditoria independente. Avalie EXATAMENTE os critérios de criterios_obrigatorios, um item de "
            "checklist para cada, com o texto idêntico. Use somente as evidências marcadas [python], que foram "
            "verificadas mecanicamente; não use alegações do construtor como prova. O critério do portão final "
            "é verdadeiro quando o portão existe e a aprovação ainda está pendente — a auditoria não aprova a "
            "entrega. A execução do candidato é proibida pelo escopo e não é falha. Cada critério falso precisa "
            "de um problema com o mesmo texto. Registre limitações em limitacoes. Não edite nem execute nada."
        ),
    }
    if len(json.dumps(task, ensure_ascii=False)) > 12000:
        raise Recusa("Tarefa de auditoria excede o limite de 12000 caracteres.")
    task["instrucoes"] += (
        " REGRA DE COERÊNCIA: se todos os itens tiverem ok=true e problemas=[], então resultado='aprovado' e "
        "devolver_para='nenhum'. Se algum item tiver ok=false, então resultado='reprovado', um problema com o "
        "mesmo criterio e devolver_para='construcao' ou 'humano'. Em evidencias, liste SOMENTE os "
        "identificadores (E1, E2, ...) das evidências que sustentam o laudo; não copie o texto delas. "
        "Critérios de conteúdo: julgue também a QUALIDADE do plano e do candidato. "
        "Se uma constatação [python] mostrar siglas não reconhecidas ou alertas de escopo, o critério correspondente "
        "é false. Leia o candidato e marque false o critério de afirmações se ele afirmar algo que as evidências "
        "[python] desmentem; descreva qual afirmação em problemas."
    )
    ids = ids_evidencias(len(evid))
    mapa = dict(zip(ids, evid))
    kwargs = {} if gerar is None else {"gerar": gerar}
    motivos = []
    for chamada in range(1, MAX_CHAMADAS_AUDITORIA + 1):
        if motivos:
            task["correcao_da_resposta_anterior"] = (
                "Sua resposta anterior foi recusada pelo orquestrador por incoerência: " + " ".join(motivos)
                + " Refaça a auditoria com base nas mesmas evidências.")
        if len(json.dumps(task, ensure_ascii=False)) > 12000:
            raise Recusa("Tarefa de auditoria excede o limite de 12000 caracteres.")
        meta = {}
        laudo = executar("engenheiro_validacao", task, db, meta=meta, schema_auditoria=schema_restrito(ids), **kwargs)
        motivos = []
        if sorted(x["criterio"] for x in laudo["itens_checklist"]) != sorted(CRITERIOS):
            motivos.append("O checklist não cobre exatamente os critérios obrigatórios, um item para cada.")
        motivos += coerencia_laudo(laudo, ids, falsos)
        if not motivos:
            # A resposta bruta (com identificadores) fica em execucoes_agentes; o laudo do projeto
            # recebe cada identificador acompanhado do texto exato da evidência gerada pelo Python.
            registrado = dict(laudo, evidencias=[f"{i}: {mapa[i]}" for i in laudo["evidencias"]])
            pipeline._registrar_com_rastreio(orch, meta, lambda: orch.registrar_auditoria(projeto_id, registrado))
            return registrado
        if meta.get("execucao_id") is not None:
            orch.marcar_execucao(meta["execucao_id"], False, "Laudo incoerente: " + " ".join(motivos))
    raise Recusa(f"Laudo incoerente em {MAX_CHAMADAS_AUDITORIA} chamadas; não registrado (tentativa do projeto "
                 "preservada). Motivos: " + " ".join(motivos))


def relatorio(orch, projeto_id) -> str:
    st = orch.estado(projeto_id)
    linhas = [f"Projeto {projeto_id}: estado={st['estado']} tentativa={st['tentativa']}"]
    for e in orch.execucoes(projeto_id):
        linhas.append(f"  #{e['id']} {e['etapa']:<12} {e['agente']:<22} origem={e['origem']:<8} "
                      f"modelo={e['modelo_solicitado']:<32} t={e['tentativa']} {e['duracao_ms']:>7} ms "
                      f"status={e['status']} hash={e['hash_resposta'][:12]}")
    div = orch.verificar_execucoes(projeto_id)
    linhas.append("Verificação de hashes: " + ("OK, sem divergências." if not div else "; ".join(div)))
    reais = {e["agente"] for e in orch.execucoes(projeto_id) if e["origem"] == "real" and e["status"] == "aceita"}
    linhas.append(f"Agentes com resposta REAL aceita: {len(reais)}/3 {sorted(reais)}")
    return "\n".join(linhas)


def _descartar_digitacao_pendente():
    """Descarta teclas (ex.: Enter) digitadas enquanto o modelo trabalhava."""
    try:
        import termios
        if sys.stdin.isatty():
            termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
    except Exception:
        pass


def _perguntar(frase, entrada=input, saida=print, frase_rejeitar=None):
    """Devolve 'aprovar', 'rejeitar' ou None (parar). Só aceita as frases exatas.

    Uma linha vazia ou diferente não decide nada: pergunta de novo uma vez.
    Só para depois de duas respostas sem frase válida.
    """
    msg = f"\nPara aprovar, digite exatamente:  {frase}"
    if frase_rejeitar:
        msg += f"\nPara rejeitar e pedir novo plano:  {frase_rejeitar}"
    saida(msg + "\n(Enter duas vezes para parar aqui)")
    for tentativa in range(2):
        if entrada is input:
            _descartar_digitacao_pendente()
        resposta = entrada("> ").strip()
        if resposta == frase:
            return "aprovar"
        if frase_rejeitar and resposta == frase_rejeitar:
            return "rejeitar"
        if tentativa == 0:
            saida("Resposta não reconhecida" + (f" ({resposta!r})" if resposta else " (linha vazia)")
                  + ". Digite a frase exata, ou Enter de novo para parar.")
    return None


def continuar(db, projeto_id=PROJETO_PADRAO, gerar=None, entrada=input, rodar_testes=rodar_testes_pacote, saida=print):
    """Avança o projeto até o próximo portão humano. Pode ser repetido com segurança."""
    checar_id(projeto_id)
    orch = abrir(db)
    if criar(orch, projeto_id):
        saida(f"Projeto {projeto_id} criado.")
    kwargs = {} if gerar is None else {"gerar": gerar}
    replanejamentos = 0
    while True:
        estado = orch.estado(projeto_id)["estado"]
        saida(f"\n== Estado atual: {estado}")
        if estado == "em_arquitetura":
            saida("Chamando Engenheiro de Sistemas...")
            plano = pipeline.planejar(db, projeto_id, PEDIDO, **kwargs)
            saida(json.dumps(plano, ensure_ascii=False, indent=2))
        elif estado == "aguardando_aprovacao_plano":
            plano = orch.estado(projeto_id)["plano"]
            saida("PLANO PARA SUA APROVAÇÃO:\n" + json.dumps(plano, ensure_ascii=False, indent=2))
            if plano["perguntas_pendentes"]:
                saida("O plano tem perguntas pendentes; não pode ser aprovado. Parado.")
                return estado
            alertas = alertas_plano(plano)
            if alertas:
                saida("ALERTAS AUTOMÁTICOS (para sua decisão):\n- " + "\n- ".join(alertas))
            else:
                saida("Nenhum alerta automático no plano.")
            frase = f"APROVO O PLANO {projeto_id}"
            rejeitar = f"REJEITO O PLANO {projeto_id}"
            decisao = _perguntar(frase, entrada, saida, rejeitar if replanejamentos < MAX_REPLANEJAMENTOS else None)
            if decisao == "aprovar":
                orch.aprovar_plano(projeto_id, frase)
                saida("Plano aprovado pelo humano.")
            elif decisao == "rejeitar":
                orch.rejeitar_plano(projeto_id, rejeitar, "; ".join(alertas))
                replanejamentos += 1
                saida(f"Plano rejeitado pelo humano. Novo planejamento ({replanejamentos}/{MAX_REPLANEJAMENTOS}).")
            else:
                saida("Plano não aprovado. Parado antes da construção.")
                return estado
        elif estado == "em_construcao":
            saida("Chamando Engenheiro de Construção...")
            r = pipeline.construir(db, projeto_id, **kwargs)
            saida(json.dumps(r, ensure_ascii=False, indent=2)[:4000])
        elif estado == "em_validacao":
            saida("Rodando testes do pacote e chamando Engenheiro de Validação...")
            laudo = auditar(orch, db, projeto_id, gerar=gerar, rodar_testes=rodar_testes)
            saida(json.dumps(laudo, ensure_ascii=False, indent=2))
        else:
            saida("\n" + relatorio(orch, projeto_id))
            if estado == "aguardando_aprovacao_entrega":
                saida("\nAuditoria aprovou. A aprovação final é separada: rode a ação 'aprovar-entrega'.")
            elif estado == "devolvido":
                saida("\nAuditoria reprovou. Parado; a reconstrução exige sua decisão.")
            return estado


def aprovar_entrega(db, projeto_id=PROJETO_PADRAO, entrada=input, saida=print):
    checar_id(projeto_id)
    orch = abrir(db)
    saida(relatorio(orch, projeto_id))
    frase = f"APROVO A ENTREGA {projeto_id}"
    if _perguntar(frase, entrada, saida) != "aprovar":
        saida("Entrega não aprovada.")
        return False
    orch.aprovar_entrega(projeto_id, frase)
    saida("Entrega aprovada pelo humano. Nada foi aplicado ao projeto real.")
    return True


def verificar_ambiente():
    print("Python:", sys.version.split()[0])
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open("http://127.0.0.1:11434/api/tags", timeout=10) as r:
            nomes = {m["name"] for m in json.load(r).get("models", [])}
    except Exception as exc:
        print("Ollama indisponível:", type(exc).__name__, exc)
        return False
    faltando = [m for m in MODELOS.values() if m not in nomes]
    for agente, m in MODELOS.items():
        print(f"  {agente}: {m} -> {'instalado' if m in nomes else 'AUSENTE'}")
    return not faltando


def main():
    ap = argparse.ArgumentParser(description="Integração rastreável dos três agentes (banco de testes v2)")
    ap.add_argument("acao", choices=("verificar-ambiente", "continuar", "relatorio", "aprovar-entrega"))
    ap.add_argument("--db", default=str(DB_PADRAO))
    ap.add_argument("--projeto", default=PROJETO_PADRAO)
    a = ap.parse_args()
    try:
        if a.acao == "verificar-ambiente":
            sys.exit(0 if verificar_ambiente() else 2)
        if a.acao == "continuar":
            continuar(a.db, a.projeto)
        elif a.acao == "relatorio":
            print(relatorio(abrir(a.db), a.projeto))
        else:
            aprovar_entrega(a.db, a.projeto)
    except Recusa as exc:
        print("RECUSADO:", exc)
        sys.exit(3)
    except Exception as exc:
        print("ERRO:", type(exc).__name__, "-", exc)
        sys.exit(4)


if __name__ == "__main__":
    main()
