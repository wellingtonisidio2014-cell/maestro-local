"""Comandos do Maestro Engenheiro para o chat local."""
from __future__ import annotations
from pathlib import Path
import json
from .orquestrador import Orquestrador
from .catalogo import carregar_manifesto, importar_propostas_iniciais
from .pipeline import planejar, construir, validar
from .agentes import executar
from .skills_validacao import testar_definicao
from .exportacao import exportar, ExportacaoRecusada

ROOT = Path(__file__).resolve().parent
DB = ROOT / "dados" / "engenheiro.sqlite3"

HELP = """Maestro Engenheiro — comandos:
/engenheiro agentes
/engenheiro preparar
/engenheiro skills
/engenheiro novo NOME | OBJETIVO
/engenheiro planejar ID PEDIDO
/engenheiro aprovar-plano ID
/engenheiro construir ID
/engenheiro validar ID | COLE A SAÍDA REAL DOS TESTES
/engenheiro aprovar-entrega ID
/engenheiro exportar ID
/engenheiro status ID
/engenheiro skill-ver ID VERSAO
/engenheiro skill-auditar ID VERSAO
/engenheiro skill-publicar ID VERSAO APROVO

O planejamento e a construção não gravam no projeto-alvo. Construção fica como artefato candidato.
A validação não aprova sem evidências de testes. Skills só são ativadas após auditoria, testes e aprovação humana."""


def _cancelled(event):
    return event is not None and hasattr(event, "is_set") and event.is_set()


def _ensure_db():
    return Orquestrador(DB)


def responder(pergunta: str, modelo: str = "qwen3:1.7b", modo: str = "rapido", cancelar=None, iniciar=None):
    parts = pergunta.strip().split(maxsplit=2)
    if not parts or parts[0].casefold() != "/engenheiro":
        return None
    if _cancelled(cancelar):
        raise InterruptedError("Operação cancelada.")
    if len(parts) == 1:
        return HELP
    arg = parts[1].casefold()
    rest = parts[2].strip() if len(parts) > 2 else ""
    try:
        if arg == "agentes":
            manifest = carregar_manifesto()
            return "Maestro Engenheiro — três agentes permanentes:\n" + "\n".join(
                f"- {key}: {value['arquivo']}" for key, value in manifest["agentes"].items()
            )
        if arg == "preparar":
            orch = _ensure_db()
            novas, repetidas = importar_propostas_iniciais(orch)
            return f"Biblioteca inicial preparada. Propostas novas: {novas}; já registradas: {repetidas}. Nenhuma Skill foi publicada."
        if arg == "skills":
            orch = _ensure_db()
            rows = orch.resumo_skills()
            if not rows:
                return "Banco de Skills ainda não preparado. Use /engenheiro preparar."
            return "Skills por agente (estado atual):\n" + "\n".join(
                f"- {x['id']} v{x['versao']} — {x['agente']} — {x['estado']}" for x in rows
            )
        if arg == "novo":
            if " | " not in rest:
                return "Formato: /engenheiro novo NOME | OBJETIVO"
            nome, objetivo = rest.split(" | ", 1)
            ident = _ensure_db().criar_projeto(nome, objetivo)
            return f"Projeto {ident} criado. Próximo passo: /engenheiro planejar {ident} descreva o que deseja construir."
        if arg == "planejar":
            ident, sep, pedido = rest.partition(" ")
            if not sep or not pedido.strip():
                return "Formato: /engenheiro planejar ID PEDIDO"
            if _cancelled(cancelar):
                raise InterruptedError("Operação cancelada.")
            result = planejar(DB, ident, pedido)
            return "Plano elaborado pelo Engenheiro de Sistemas. Nenhuma implementação foi iniciada.\n\n" + json.dumps(result, ensure_ascii=False, indent=2) + f"\n\nPara liberar a construção, digite: /engenheiro aprovar-plano {ident}"
        if arg == "aprovar-plano":
            ident = rest.strip()
            _ensure_db().aprovar_plano(ident, f"APROVO O PLANO {ident}")
            return f"Plano {ident} aprovado. A construção está liberada dentro do escopo registrado."
        if arg == "construir":
            ident = rest.strip()
            if _cancelled(cancelar):
                raise InterruptedError("Operação cancelada.")
            result = construir(DB, ident)
            return "Artefatos candidatos recebidos do Engenheiro de Construção. Nenhum arquivo foi aplicado ao projeto e nenhum código foi executado.\n\n" + json.dumps(result, ensure_ascii=False, indent=2) + f"\n\nPróximo passo: /engenheiro validar {ident}"
        if arg == "validar":
            ident, sep, evidence = rest.partition("|")
            ident = ident.strip()
            if not sep or not evidence.strip():
                return "Para validar, informe evidências reais: /engenheiro validar ID | COLE A SAÍDA DOS TESTES EXECUTADOS. Sem evidências, o auditor não aprova."
            if _cancelled(cancelar):
                raise InterruptedError("Operação cancelada.")
            result = validar(DB, ident, evidencias_de_teste=[evidence.strip()])
            state = _ensure_db().estado(ident)["estado"]
            return "Laudo do Engenheiro de Validação:\n" + json.dumps(result, ensure_ascii=False, indent=2) + "\nEstado do projeto: " + state
        if arg == "aprovar-entrega":
            ident = rest.strip()
            _ensure_db().aprovar_entrega(ident, f"APROVO A ENTREGA {ident}")
            return f"Entrega {ident} aprovada pelo usuário. Os artefatos ainda estão só no registro isolado.\n\nPara gravar os arquivos numa pasta nova, digite: /engenheiro exportar {ident}"
        if arg == "exportar":
            ident = rest.strip()
            if not ident:
                return "Formato: /engenheiro exportar ID"
            try:
                pasta, arquivos = exportar(_ensure_db(), ident)
            except ExportacaoRecusada as exc:
                return f"Exportação não realizada: {exc}"
            return (f"Projeto exportado para a pasta:\n{pasta}\n\nArquivos:\n" + "\n".join(f"- {x}" for x in arquivos)
                    + "\n\nNada foi executado. Leia LEIA_PRIMEIRO_MAESTRO.txt antes de rodar.")
        if arg == "status":
            ident = rest.strip()
            if not ident:
                return "Formato: /engenheiro status ID"
            d = _ensure_db().estado(ident)
            return "Estado do projeto:\n" + json.dumps(d, ensure_ascii=False, indent=2)
        if arg == "skill-ver":
            bits = rest.split()
            if len(bits) != 2:
                return "Formato: /engenheiro skill-ver ID VERSAO"
            skill = _ensure_db().detalhes_skill(bits[0], bits[1])
            return f"Skill {skill['id']} v{skill['versao']} — {skill['estado']}\nAgente: {skill['agente']} | Autor: {skill['autor']}\nHash: {skill['hash']}\n\n{skill['definicao']}"
        if arg == "skill-auditar":
            bits = rest.split()
            if len(bits) != 2:
                return "Formato: /engenheiro skill-auditar ID VERSAO"
            orch = _ensure_db()
            skill = orch.detalhes_skill(bits[0], bits[1])
            if skill["estado"] != "proposta":
                return "Somente Skills em estado proposta podem entrar em auditoria."
            tests_ok, static_problems = testar_definicao(skill)
            if not tests_ok:
                orch.auditar_skill(skill["id"], skill["versao"], "engenheiro_validacao", False, False, static_problems)
                return "Skill reprovada nos testes determinísticos de estrutura:\n- " + "\n- ".join(static_problems)
            task = {
                "alvo": "skill",
                "skill": {k: skill[k] for k in ("id", "versao", "agente", "definicao", "hash", "autor")},
                "testes_deterministicos": {"passaram": True, "descricao": "Hash, metadados e seções obrigatórias conferidos."},
                "instrucoes": "Audite a Skill sem executá-la. Só aprove se os critérios de qualidade, segurança e clareza forem atendidos.",
            }
            laudo = executar("engenheiro_validacao", task, DB)
            problemas = [
                f'{item["criterio"]}: {item["descricao"]}'
                for item in laudo["problemas"]
            ]
            aprovado = laudo["resultado"] == "aprovado"
            testes_passaram = tests_ok and laudo["testes_passaram"]
            orch.auditar_skill(skill["id"], skill["versao"], "engenheiro_validacao", aprovado, testes_passaram, problemas)
            atual = orch.detalhes_skill(skill["id"], skill["versao"])
            resposta = "Laudo de Skill:\n" + json.dumps(laudo, ensure_ascii=False, indent=2) + "\nEstado: " + atual["estado"]
            if atual["estado"] == "aguardando_aprovacao_humana":
                resposta += f"\nPara publicar, digite: /engenheiro skill-publicar {skill['id']} {skill['versao']} APROVO"
            return resposta
        if arg == "skill-publicar":
            bits = rest.split()
            if len(bits) != 3 or bits[2] != "APROVO":
                return "Confirmação necessária: /engenheiro skill-publicar ID VERSAO APROVO"
            ident, version, _ = bits
            expected = f"APROVO A PUBLICAÇÃO DA SKILL {ident} VERSÃO {version}"
            _ensure_db().publicar_skill(ident, version, expected)
            return f"Skill {ident} v{version} publicada após auditoria, testes e aprovação humana."
        return HELP
    except InterruptedError:
        return "Operação cancelada. Nenhuma nova etapa iniciada."
    except Exception as exc:
        return "Maestro Engenheiro: operação não concluída (" + type(exc).__name__ + "). Nenhuma ação fora do fluxo autorizado foi executada."
