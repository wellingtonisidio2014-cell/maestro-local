"""Execução sequencial dos três agentes com contratos rígidos."""
from __future__ import annotations
import json
import hashlib
import time
from pathlib import Path
from . import ollama_local
from .catalogo import carregar_manifesto, prompt_agente
from .ollama_local import chat_json, MODELOS
from .orquestrador import Orquestrador

AGENTES = ("engenheiro_sistemas", "engenheiro_construcao", "engenheiro_validacao")


def validar_saida(agent: str, result: dict) -> dict:
    if agent == "engenheiro_sistemas":
        Orquestrador.validar_plano(result)
    elif agent == "engenheiro_construcao":
        required = {"artefatos", "alteracoes", "dependencias", "comandos_propostos", "testes_locais", "riscos", "status"}
        if type(result) is not dict or set(result) != required or result["status"] not in {"candidato", "incompleto", "bloqueado"}:
            raise ValueError("Contrato do Engenheiro de Construção inválido.")
        Orquestrador._validar_artefatos(result["artefatos"])
        for key in ("alteracoes", "dependencias", "comandos_propostos", "testes_locais", "riscos"):
            if type(result[key]) is not list or any(type(x) is not str for x in result[key]):
                raise ValueError("Campo inválido na construção: " + key)
    elif agent == "engenheiro_validacao":
        required = {"resultado", "itens_checklist", "problemas", "testes_passaram", "evidencias", "devolver_para", "limitacoes"}
        if type(result) is not dict or set(result) != required:
            raise ValueError("Contrato do Engenheiro de Validação inválido.")
        if result["resultado"] not in {"aprovado", "reprovado"} or type(result["testes_passaram"]) is not bool:
            raise ValueError("Resultado da validação inválido.")
        if result["devolver_para"] not in {"construcao", "humano", "nenhum"}:
            raise ValueError("Destino da auditoria inválido.")
        if type(result["itens_checklist"]) is not list or any(type(x) is not dict or set(x) != {"criterio", "ok"} or type(x["criterio"]) is not str or type(x["ok"]) is not bool for x in result["itens_checklist"]):
            raise ValueError("Checklist inválido.")
        if type(result["problemas"]) is not list or any(
            type(x) is not dict
            or set(x) != {"criterio", "descricao"}
            or type(x["criterio"]) is not str
            or not x["criterio"].strip()
            or type(x["descricao"]) is not str
            or not x["descricao"].strip()
            for x in result["problemas"]
        ):
            raise ValueError("Problemas da auditoria inválidos.")
        for key in ("evidencias", "limitacoes"):
            if type(result[key]) is not list or any(type(x) is not str for x in result[key]):
                raise ValueError("Campo de auditoria inválido: " + key)
        Orquestrador.validar_consistencia_auditoria(result)
        if result["resultado"] == "aprovado" and (not result["testes_passaram"] or result["problemas"] or not result["evidencias"] or not result["itens_checklist"] or any(not x["ok"] for x in result["itens_checklist"]) or result["devolver_para"] != "nenhum"):
            raise ValueError("Aprovação sem evidência suficiente.")
    else:
        raise ValueError("Agente desconhecido.")
    return result


def _schema_auditoria_valido(schema) -> bool:
    obrigatorias = {"resultado", "itens_checklist", "problemas", "testes_passaram",
                    "evidencias", "devolver_para", "limitacoes"}
    return (type(schema) is dict and set(schema.get("required", [])) == obrigatorias
            and schema.get("additionalProperties") is False)


def executar(agent: str, tarefa: dict, db, gerar=chat_json, model: str | None = None,
             meta: dict | None = None, schema_auditoria: dict | None = None) -> dict:
    """Executa um agente. Em banco versão 2, registra a resposta validada.

    meta (opcional) recebe: execucao_id (ou None), origem, modelo_solicitado, duracao_ms.
    schema_auditoria (opcional) substitui o contrato de auditoria por uma versão
    mais restrita com as mesmas propriedades obrigatórias.
    """
    if agent not in AGENTES:
        raise ValueError("Agente desconhecido.")
    if type(tarefa) is not dict or len(json.dumps(tarefa, ensure_ascii=False)) > 12000:
        raise ValueError("Tarefa inválida ou extensa.")
    carregar_manifesto()  # Confere hashes dos três prompts e das Skills declaradas.
    orch = Orquestrador(db)
    skills = orch.skills_publicadas(agent)
    skill_context = "\nSkills publicadas e verificadas para este agente:\n" + json.dumps(skills, ensure_ascii=False) if skills else "\nNenhuma Skill publicada para este agente; não invente Skills."
    system = prompt_agente(agent) + skill_context
    if agent == "engenheiro_sistemas":
        contrato_path = Path(__file__).resolve().parent / "contratos" / "projeto.schema.json"
        if contrato_path.is_symlink() or not contrato_path.is_file():
            raise ValueError("Contrato de planejamento ausente ou inseguro.")
        contrato = json.loads(contrato_path.read_text(encoding="utf-8"))
        if type(contrato) is not dict or set(contrato.get("required", [])) != {
            "requisitos", "arquitetura", "arquivos_afetados",
            "criterios_aceite", "riscos", "reversao",
            "alvos_entrega", "perguntas_pendentes",
        }:
            raise ValueError("Contrato de planejamento incompatível.")
        system += (
            "\\nCONTRATO OBRIGATÓRIO DO PLANO — siga todas as propriedades, "
            "tipos e enumerações abaixo. Inclua sempre perguntas_pendentes; "
            "use [] quando não houver dúvidas. alvos_entrega deve conter "
            "ao menos um destes valores exatos: linux_portatil, appimage, "
            "deb, windows_exe, windows_instalador, windows_portatil. "
            "Não invente outros valores. Não acrescente nem omita propriedades.\\n"
            + json.dumps(contrato, ensure_ascii=False)
        )
    if agent == "engenheiro_construcao":
        contrato_path = Path(__file__).resolve().parent / "contratos" / "construcao.schema.json"
        if contrato_path.is_symlink() or not contrato_path.is_file():
            raise ValueError("Contrato de construção ausente ou inseguro.")
        contrato = json.loads(contrato_path.read_text(encoding="utf-8"))
        obrigatorias = {
            "artefatos", "alteracoes", "dependencias",
            "comandos_propostos", "testes_locais", "riscos", "status",
        }
        if type(contrato) is not dict or set(contrato.get("required", [])) != obrigatorias:
            raise ValueError("Contrato de construção incompatível.")
        system += (
            "\nCONTRATO OBRIGATÓRIO DA CONSTRUÇÃO — siga todas as propriedades, "
            "tipos, limites e enumerações abaixo. Não acrescente nem omita campos. "
            "Em cada artefato informe somente caminho_relativo, conteudo e tipo. "
            "NÃO calcule nem inclua sha256: o Python calculará esse campo a partir "
            "dos bytes UTF-8 exatos e fará a validação. Não grave arquivos nem execute código.\\n"
            + json.dumps(contrato, ensure_ascii=False)
        )
    schema_validacao = None
    schema_plano = contrato if agent == "engenheiro_sistemas" else None
    if agent == "engenheiro_validacao":
        contrato_path = Path(__file__).resolve().parent / "contratos" / "auditoria.schema.json"
        if contrato_path.is_symlink() or not contrato_path.is_file():
            raise ValueError("Contrato de auditoria ausente ou inseguro.")
        contrato = json.loads(contrato_path.read_text(encoding="utf-8"))
        schema_validacao = contrato
        obrigatorias = {
            "resultado", "itens_checklist", "problemas",
            "testes_passaram", "evidencias", "devolver_para", "limitacoes",
        }
        if type(contrato) is not dict or set(contrato.get("required", [])) != obrigatorias:
            raise ValueError("Contrato de auditoria incompatível.")
        if schema_auditoria is not None:
            if not _schema_auditoria_valido(schema_auditoria):
                raise ValueError("Contrato de auditoria restrito incompatível.")
            schema_validacao = contrato = schema_auditoria
        system += (
            "\\nCONTRATO OBRIGATÓRIO DA AUDITORIA — siga exatamente os campos, "
            "tipos, propriedades e enumerações abaixo. Não acrescente nem omita campos. "
            "Cada item de itens_checklist deve conter somente criterio (string) e "
            "ok (boolean). Cada problema deve conter somente criterio e descricao; "
            "criterio deve corresponder exatamente a um item falso do checklist. "
            "Todo critério falso deve ter pelo menos um problema correspondente. "
            "evidencias e limitacoes são listas de strings. "
            "Não invente testes, resultados ou evidências. Diferencie testes do pacote "
            "de testes do artefato. Se não houver evidência suficiente para aprovar, "
            "reprove, descreva a limitação e encaminhe para humano ou construção "
            "conforme a falha. Só aprove com testes_passaram=true, problemas vazio, "
            "evidencias não vazias, checklist não vazio e integralmente verdadeiro, "
            "e devolver_para=nenhum.\n"
            + json.dumps(contrato, ensure_ascii=False)
        )

    if agent == "engenheiro_validacao" and tarefa.get("alvo") == "skill":
        system += ("\nAUDITORIA DE SKILL: avalie a definição como instrução declarativa. "
                   "Verifique identificação, versão, objetivo, procedimento, caso de teste, restrições, "
                   "integridade e risco de execução/instalação/permissão. Não publique. "
                   "Aponte limitações e reprove se faltarem campos ou evidências.")
    if schema_auditoria is not None and agent != "engenheiro_validacao":
        raise ValueError("Contrato de auditoria só se aplica ao Engenheiro de Validação.")
    tarefa_json = json.dumps(tarefa, ensure_ascii=False)
    real = gerar is chat_json
    modelo_solicitado = model or MODELOS[agent]
    inicio = time.monotonic()
    if real:
        # Chamada real ao Ollama local (resolvida no módulo para permitir simulação nos testes).
        if agent == "engenheiro_validacao":
            raw = ollama_local.chat_json(agent, system, tarefa_json, model, schema=schema_validacao)
        elif agent == "engenheiro_sistemas":
            # Saída estruturada: o Ollama só gera JSON com exatamente as chaves do contrato do plano.
            raw = ollama_local.chat_json(agent, system, tarefa_json, model, schema=schema_plano)
        else:
            raw = ollama_local.chat_json(agent, system, tarefa_json, model)
    else:
        raw = gerar(agent, system, tarefa_json, model)
    duracao_ms = int((time.monotonic() - inicio) * 1000)
    if agent == "engenheiro_construcao" and type(raw) is dict:
        raw = dict(raw)
        artefatos = raw.get("artefatos")
        if type(artefatos) is list:
            normalizados = []
            for item in artefatos:
                if type(item) is dict:
                    item = dict(item)
                    if (
                        set(item) in (
                            {"caminho_relativo", "conteudo", "tipo"},
                            {"caminho_relativo", "conteudo", "tipo", "sha256"},
                        )
                        and isinstance(item.get("conteudo"), str)
                    ):
                        item["sha256"] = hashlib.sha256(
                            item["conteudo"].encode("utf-8")
                        ).hexdigest()
                normalizados.append(item)
            raw["artefatos"] = normalizados
    result = validar_saida(agent, raw)  # Resposta inválida levanta erro e NÃO é registrada.
    execucao_id = None
    projeto_id = tarefa.get("projeto_id")
    if orch.rastreabilidade_ativa() and orch.projeto_existe(projeto_id):
        execucao_id = orch.registrar_execucao(
            projeto_id, agent, modelo_solicitado, "real" if real else "simulada",
            tarefa, result, duracao_ms,
        )
    if meta is not None:
        meta.update({"execucao_id": execucao_id, "origem": "real" if real else "simulada",
                     "modelo_solicitado": modelo_solicitado, "duracao_ms": duracao_ms})
    return result
