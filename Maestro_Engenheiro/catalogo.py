"""Catálogo verificável de agentes e Skills declarativas do Maestro Engenheiro."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "skills" / "manifesto.json"
AGENTES = {
    "engenheiro_sistemas": ROOT / "agentes" / "sistemas.md",
    "engenheiro_construcao": ROOT / "agentes" / "construcao.md",
    "engenheiro_validacao": ROOT / "agentes" / "validacao.md",
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def carregar_manifesto(path: Path = MANIFEST) -> dict:
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("Manifesto ausente ou caminho inseguro.")
    raw = path.read_text(encoding="utf-8")
    obj = json.loads(raw)
    if type(obj) is not dict or obj.get("schema_version") != 1:
        raise ValueError("Manifesto incompatível.")
    if set(obj.get("agentes", {})) != set(AGENTES):
        raise ValueError("O Maestro Engenheiro deve ter exatamente três agentes.")
    ids = set()
    for skill in obj.get("skills", []):
        if type(skill) is not dict or skill.get("id") in ids:
            raise ValueError("Skill inválida ou duplicada.")
        ids.add(skill["id"])
        agent = skill.get("agente")
        if agent not in AGENTES:
            raise ValueError("Skill vinculada a agente inexistente.")
        candidate = ROOT / skill["arquivo"]
        if candidate.is_symlink():
            raise ValueError("Skill aponta para link simbólico.")
        file = candidate.resolve()
        if ROOT.resolve() not in file.parents or not file.is_file():
            raise ValueError("Caminho de Skill inválido.")
        content = file.read_bytes()
        if _sha(content) != skill.get("sha256"):
            raise ValueError("Hash divergente na Skill: " + skill["id"])
    for agent, file in AGENTES.items():
        if not file.is_file() or file.is_symlink():
            raise ValueError("Prompt de agente ausente ou redirecionado: " + agent)
        expected = obj["agentes"][agent].get("sha256")
        if not isinstance(expected, str) or _sha(file.read_bytes()) != expected:
            raise ValueError("Hash divergente no prompt do agente: " + agent)
    return obj


def listar_skills(agent: str | None = None, incluir_propostas: bool = False, path: Path = MANIFEST) -> list[dict]:
    manifest = carregar_manifesto(path)
    rows = []
    for skill in manifest["skills"]:
        if agent is not None and skill["agente"] != agent:
            continue
        if incluir_propostas or (skill.get("estado") == "publicada" and skill.get("aprovacao_humana") is True):
            rows.append(dict(skill))
    return rows


def prompt_agente(agent: str) -> str:
    if agent not in AGENTES:
        raise ValueError("Agente desconhecido.")
    return AGENTES[agent].read_text(encoding="utf-8")


def importar_propostas_iniciais(orquestrador) -> tuple[int, int]:
    """Registra propostas iniciais no banco; nenhuma é publicada ou ativada."""
    manifest = carregar_manifesto()
    autores = {
        "engenheiro_sistemas": "engenheiro_sistemas",
        "engenheiro_construcao": "engenheiro_construcao",
        # O agente de Sistemas redige as propostas do agente de Validação;
        # o próprio Validador fará a auditoria independente.
        "engenheiro_validacao": "engenheiro_sistemas",
    }
    novas = repetidas = 0
    for item in manifest["skills"]:
        content = (ROOT / item["arquivo"]).read_text(encoding="utf-8")
        skill = {
            "id": item["id"], "versao": item["versao"],
            "agente": item["agente"], "definicao": content,
            "hash": _sha(content.encode("utf-8")),
            "autor": autores[item["agente"]],
        }
        status = orquestrador.registrar_skill(skill)
        if status == "ja_registrada": repetidas += 1
        else: novas += 1
    return novas, repetidas
