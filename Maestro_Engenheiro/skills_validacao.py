"""Verificações determinísticas de formato para Skills declarativas."""
from __future__ import annotations
import hashlib

REQUIRED = ("## Objetivo", "## Procedimento", "## Caso de teste", "## Restrições", "## Publicação")


def testar_definicao(skill: dict) -> tuple[bool, list[str]]:
    problems = []
    content = skill.get("definicao")
    if not isinstance(content, str) or not 80 <= len(content) <= 8000:
        return False, ["Definição ausente ou fora do limite de tamanho."]
    if hashlib.sha256(content.encode("utf-8")).hexdigest() != skill.get("hash"):
        problems.append("Hash da definição não confere.")
    for heading in REQUIRED:
        if heading not in content:
            problems.append("Seção obrigatória ausente: " + heading)
    if skill.get("id") not in content:
        problems.append("ID da Skill não aparece na definição.")
    if skill.get("versao") not in content:
        problems.append("Versão da Skill não aparece na definição.")
    if "**Estado:** aguardando auditoria e aprovação humana" not in content:
        problems.append("A proposta não está identificada como aguardando aprovação.")
    if "não executa código" not in content.casefold() and "não contém código executável" not in content.casefold():
        problems.append("A restrição de não execução não está explícita.")
    return not problems, problems
