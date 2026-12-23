"""Fluxo coordenado dos três agentes; nenhuma escrita no projeto-alvo."""
from __future__ import annotations
import json
from .agentes import executar
from .orquestrador import Orquestrador


def _registrar_com_rastreio(orch, meta, registrar):
    """Chama o registro do orquestrador e marca a execução como aceita ou rejeitada."""
    ident = meta.get("execucao_id")
    try:
        registrar()
    except Exception as exc:
        if ident is not None:
            orch.marcar_execucao(ident, False, type(exc).__name__ + ": " + str(exc))
        raise
    if ident is not None:
        orch.marcar_execucao(ident, True)


def planejar(db, projeto_id: str, pedido: str, gerar=None):
    orch = Orquestrador(db)
    state = orch.estado(projeto_id)
    if state["estado"] != "em_arquitetura":
        raise ValueError("Projeto não está pronto para planejamento.")
    task = {
        "projeto_id": projeto_id,
        "nome": state["nome"],
        "objetivo_registrado": state["objetivo"],
        "pedido_detalhado": pedido,
        "instrucoes": "Analise requisitos e planeje. Não implemente nem execute ações.",
    }
    kwargs = {} if gerar is None else {"gerar": gerar}
    meta = {}
    plan = executar("engenheiro_sistemas", task, db, meta=meta, **kwargs)
    _registrar_com_rastreio(orch, meta, lambda: orch.registrar_plano(projeto_id, plan))
    return plan


def construir(db, projeto_id: str, gerar=None):
    orch = Orquestrador(db)
    state = orch.estado(projeto_id)
    if state["estado"] != "em_construcao":
        raise PermissionError("Construção bloqueada: falta aprovação humana do plano.")
    task = {
        "projeto_id": projeto_id,
        "objetivo": state["objetivo"],
        "plano_aprovado": state["plano"],
        "instrucoes": (
            "DEMONSTRAÇÃO CONTROLADA: produza exatamente um artefato textual declarativo, "
            "identificado pelo caminho lógico staging/relatorio_teste.txt, tipo texto. "
            "IMPORTANTE: esse caminho é apenas um identificador lógico, não representa "
            "um arquivo ou diretório físico. O conteúdo do candidato será armazenado "
            "exclusivamente no banco SQLite persistente do Maestro_Engenheiro. "
            "Não crie arquivos, diretórios ou staging físico. "
            "Não produza código-fonte, scripts, executáveis, configurações aplicáveis "
            "nem arquivos adicionais. Produza apenas um relatório sobre a arquitetura, "
            "as evidências realmente verificadas e os limites do teste. "
            "As condições obrigatórias são: (1) candidato textual armazenado no SQLite; "
            "(2) nenhum arquivo físico de staging; (3) não modificar esther.py, módulos "
            "existentes, configurações, bancos pessoais ou índices; (4) não executar "
            "código gerado; (5) validação independente antes de qualquer entrega; "
            "(6) aprovação humana final separada. "
            "Não afirme que o candidato está armazenado em staging temporário. "
            "Não afirme que a ausência de arquivos físicos impede a perda do banco. "
            "Não declare isolamento total do sistema de arquivos: informe que somente "
            "os locais efetivamente examinados podem ser mencionados como verificados. "
            "Não invente evidências, não declare testes do artefato executados e não "
            "declare build concluído. Não grave arquivos no projeto, não execute código, "
            "não instale dependências e não rode comandos. "
            "Limite: 100 KiB por artefato e 500 KiB no conjunto. "
            "Retorne somente os campos previstos no contrato JSON."
        ),
    }
    kwargs = {} if gerar is None else {"gerar": gerar}
    meta = {}
    result = executar("engenheiro_construcao", task, db, meta=meta, **kwargs)
    _registrar_com_rastreio(orch, meta, lambda: orch.registrar_construcao(projeto_id, result))
    return result


def validar(db, projeto_id: str, gerar=None, evidencias_de_teste=None):
    orch = Orquestrador(db)
    state = orch.estado(projeto_id)
    if state["estado"] != "em_validacao":
        raise ValueError("Projeto não está aguardando validação.")
    evidence = evidencias_de_teste or []
    if type(evidence) is not list or any(type(x) is not str or not x.strip() for x in evidence):
        raise ValueError("Evidências de teste inválidas.")
    if not evidence:
        raise ValueError("A validação exige evidências reais de testes executados. Informe a saída dos testes; alegações do construtor não bastam.")
    task = {
        "projeto_id": projeto_id,
        "plano_aprovado": state["plano"],
        "artefatos_candidatos": state["construcao"],
        "evidencias_de_teste_executado": evidence,
        "instrucoes": (
            "Faça auditoria independente, critério por critério, usando somente as "
            "evidências fornecidas. Diferencie testes do pacote, integração real dos três "
            "agentes, validação dos contratos JSON, testes do artefato e verificações de "
            "segurança. Testes do pacote comprovam somente o comportamento coberto por "
            "eles; não comprovam, por si, integração real dos modelos. Diferencie proteção "
            "lógica de caminhos, ausência de gravações nesta demonstração e isolamento "
            "físico do sistema de arquivos. Não declare isolamento físico sem evidência. "
            "A ausência de execução do artefato declarativo não é falha quando a execução "
            "é proibida pelo escopo. Cada critério falso deve ter um problema estruturado "
            "com o nome exato do critério e uma descrição; critérios verdadeiros não podem "
            "ser listados como problemas. Registre limitações em limitacoes. Não edite "
            "nem execute os artefatos."
        ),
    }
    kwargs = {} if gerar is None else {"gerar": gerar}
    meta = {}
    result = executar("engenheiro_validacao", task, db, meta=meta, **kwargs)
    _registrar_com_rastreio(orch, meta, lambda: orch.registrar_auditoria(projeto_id, result))
    return result
