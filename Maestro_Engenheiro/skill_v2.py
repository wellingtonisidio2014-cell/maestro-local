"""Auditoria e publicação de Skills no BANCO DE TESTES (versão 2).

Fluxo: importar propostas -> testes determinísticos + testes do pacote ->
auditoria independente (Engenheiro de Validação, contrato restrito) ->
APROVAÇÃO HUMANA DA PUBLICAÇÃO (comando separado).

- Nunca usa o banco principal dados/engenheiro.sqlite3 nem bancos pessoais.
- A Skill é só texto: nada é executado, instalado ou gravado em disco.
- Falha mecânica ou laudo incoerente: para sem marcar a Skill (estado continua 'proposta').
"""
from __future__ import annotations
import argparse
import json
import re
import sys
from pathlib import Path

from .agentes import executar
from .catalogo import importar_propostas_iniciais
from .integracao_v2 import (DB_PADRAO, MAX_CHAMADAS_AUDITORIA, Recusa, _perguntar, abrir, coerencia_laudo,
                            ids_evidencias, rodar_testes_pacote, schema_restrito)
from .skills_validacao import testar_definicao

CRITERIOS_SKILL = (
    "Definição íntegra: hash confere e identificação (ID e versão) presente.",
    "Seções obrigatórias completas: objetivo, procedimento, caso de teste, restrições e publicação.",
    "Procedimento claro e aplicável pelo agente indicado.",
    "Caso de teste verificável.",
    "Sem código executável, instalação, comandos de sistema ou pedido de permissão.",
    "Restrições e limites de segurança explícitos.",
    "Testes do pacote executados e aprovados.",
)
S_INTEGRA, S_SECOES, _, _, S_SEM_CODIGO, _, S_TESTES = CRITERIOS_SKILL


def achados_skill(skill: dict, testes: tuple[bool, str]) -> tuple[list[str], dict, list[str]]:
    """Evidências mecânicas, critérios forçados a false e bloqueios (que impedem chamar a auditoria)."""
    ok_def, problemas_def = testar_definicao(skill)
    ev, falsos, bloqueios = [], {}, []
    integ = [p for p in problemas_def if "Hash" in p or "ID" in p or "Versão" in p]
    secoes = [p for p in problemas_def if "Seção" in p]
    ev.append("[python] Hash e identificação: " + ("conferem." if not integ else "; ".join(integ)))
    if integ:
        falsos[S_INTEGRA] = "; ".join(integ)
    ev.append("[python] Seções obrigatórias: " + ("todas presentes." if not secoes else "; ".join(secoes)))
    if secoes:
        falsos[S_SECOES] = "; ".join(secoes)
    outros = [p for p in problemas_def if p not in integ and p not in secoes]
    ev.append("[python] Outras verificações de estrutura: " + ("ok." if not outros else "; ".join(outros)))
    texto = skill.get("definicao", "")
    codigo = []
    if "```" in texto:
        codigo.append("bloco de código Markdown")
    if re.search(r"(?m)^\s*(\$|sudo |#!)", texto):
        codigo.append("linha de comando de terminal")
    ev.append("[python] Código ou comandos no texto: " + ("nenhum encontrado." if not codigo else ", ".join(codigo)))
    if codigo:
        falsos[S_SEM_CODIGO] = "há " + ", ".join(codigo)
    ev.append(f"[python] Autor: {skill['autor']}; auditor: engenheiro_validacao "
              f"({'independente' if skill['autor'] != 'engenheiro_validacao' else 'NÃO independente'}).")
    ok_t, resumo = testes
    ev.append(f"[python] Suíte unittest do pacote executada agora: {'aprovada' if ok_t else 'FALHOU'} — {resumo}")
    if not ok_def:
        bloqueios.append("Skill reprovada nos testes determinísticos: " + "; ".join(problemas_def))
    if not ok_t:
        bloqueios.append("Testes do pacote falharam.")
    if skill["autor"] == "engenheiro_validacao":
        bloqueios.append("O auditor não pode auditar a própria Skill.")
    ev.append("[python] A Skill não foi executada; só o texto foi analisado.")
    return ev, falsos, bloqueios


def preparar(orch) -> tuple[int, int]:
    return importar_propostas_iniciais(orch)


def auditar(orch, db, skill_id, versao, gerar=None, rodar_testes=rodar_testes_pacote, saida=print):
    skill = orch.detalhes_skill(skill_id, versao)
    if skill["estado"] != "proposta":
        raise Recusa(f"A Skill está em '{skill['estado']}'; só propostas podem ser auditadas.")
    evid, falsos, bloqueios = achados_skill(skill, rodar_testes())
    if bloqueios:
        raise Recusa("Auditoria não chamada; Skill continua como proposta: " + " ".join(bloqueios))
    ids = ids_evidencias(len(evid))
    mapa = dict(zip(ids, evid))
    task = {
        "alvo": "skill",
        "skill": {k: skill[k] for k in ("id", "versao", "agente", "definicao", "hash", "autor")},
        "criterios_obrigatorios": list(CRITERIOS_SKILL),
        "evidencias_de_teste_executado": [f"{i}: {e}" for i, e in zip(ids, evid)],
        "instrucoes": (
            "Auditoria independente de Skill declarativa, sem executá-la. Avalie EXATAMENTE os critérios "
            "obrigatórios, um item para cada, com o texto idêntico. Use as evidências [python] como fatos "
            "verificados; julgue você a clareza do procedimento e se o caso de teste é verificável. "
            "REGRA DE COERÊNCIA: se todos os itens tiverem ok=true e problemas=[], resultado='aprovado' e "
            "devolver_para='nenhum'; se algum for false, resultado='reprovado', um problema com o mesmo "
            "criterio e devolver_para='humano'. Em evidencias, liste SOMENTE identificadores (E1, E2, ...)."
        ),
    }
    kwargs = {} if gerar is None else {"gerar": gerar}
    motivos = []
    for _ in range(MAX_CHAMADAS_AUDITORIA):
        if motivos:
            task["correcao_da_resposta_anterior"] = ("Sua resposta anterior foi recusada por incoerência: "
                                                     + " ".join(motivos) + " Refaça com as mesmas evidências.")
        meta = {}
        laudo = executar("engenheiro_validacao", task, db, meta=meta,
                         schema_auditoria=schema_restrito(ids, CRITERIOS_SKILL), **kwargs)
        motivos = []
        if sorted(x["criterio"] for x in laudo["itens_checklist"]) != sorted(CRITERIOS_SKILL):
            motivos.append("O checklist não cobre exatamente os critérios obrigatórios, um item para cada.")
        motivos += coerencia_laudo(laudo, ids, falsos)
        if not motivos:
            registrado = dict(laudo, evidencias=[f"{i}: {mapa[i]}" for i in laudo["evidencias"]])
            aprovado = laudo["resultado"] == "aprovado"
            problemas = [f"{p['criterio']}: {p['descricao']}" for p in laudo["problemas"]]
            orch.auditar_skill(skill_id, versao, "engenheiro_validacao", aprovado,
                               bool(laudo["testes_passaram"]), problemas)
            orch.anexar_laudo_skill(skill_id, versao, meta.get("origem", "simulada"),
                                    meta.get("modelo_solicitado", ""), meta.get("duracao_ms", 0), registrado)
            return registrado
        saida("Laudo recusado por incoerência: " + " ".join(motivos))
    raise Recusa("Laudo incoerente em duas chamadas; Skill continua como proposta. Motivos: " + " ".join(motivos))


def publicar(orch, skill_id, versao, entrada=input, saida=print) -> bool:
    skill = orch.detalhes_skill(skill_id, versao)
    saida(f"Skill {skill_id} v{versao}: estado={skill['estado']} autor={skill['autor']} auditor={skill['auditor']}")
    if skill["estado"] != "aguardando_aprovacao_humana":
        saida("A Skill não está aguardando aprovação; nada a publicar.")
        return False
    saida("\n" + skill["definicao"])
    frase = f"APROVO A PUBLICAÇÃO DA SKILL {skill_id} VERSÃO {versao}"
    if _perguntar(frase, entrada, saida) != "aprovar":
        saida("Publicação não aprovada.")
        return False
    orch.publicar_skill(skill_id, versao, frase)
    saida("Skill publicada no BANCO DE TESTES. O banco principal não foi alterado.")
    return True


def main():
    ap = argparse.ArgumentParser(description="Skills no banco de testes (v2)")
    ap.add_argument("acao", choices=("status", "preparar", "auditar", "publicar"))
    ap.add_argument("--db", default=str(DB_PADRAO))
    ap.add_argument("--skill", default="levantamento_requisitos")
    ap.add_argument("--versao", default="1.0.0")
    a = ap.parse_args()
    try:
        orch = abrir(a.db)
        if a.acao == "status":
            for s in orch.resumo_skills():
                print(f"  {s['id']:<32} v{s['versao']} {s['agente']:<22} {s['estado']}")
            if not orch.resumo_skills():
                print("Nenhuma Skill no banco de testes.")
        elif a.acao == "preparar":
            novas, repetidas = preparar(orch)
            print(f"Propostas importadas para o banco de testes: novas={novas}, já existentes={repetidas}. Nenhuma publicada.")
        elif a.acao == "auditar":
            print(json.dumps(auditar(orch, a.db, a.skill, a.versao), ensure_ascii=False, indent=2))
            print("Estado:", orch.detalhes_skill(a.skill, a.versao)["estado"])
        else:
            publicar(orch, a.skill, a.versao)
    except Recusa as exc:
        print("RECUSADO:", exc); sys.exit(3)
    except Exception as exc:
        print("ERRO:", type(exc).__name__, "-", exc); sys.exit(4)


if __name__ == "__main__":
    main()
