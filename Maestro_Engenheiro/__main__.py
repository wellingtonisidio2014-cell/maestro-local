from __future__ import annotations
import argparse
from pathlib import Path
from .catalogo import carregar_manifesto, importar_propostas_iniciais, listar_skills
from .orquestrador import Orquestrador

ROOT = Path(__file__).resolve().parent
DB = ROOT / "dados" / "engenheiro.sqlite3"


def main():
    parser = argparse.ArgumentParser(description="Maestro Engenheiro — agentes e Skills locais")
    parser.add_argument("acao", choices=("agentes", "skills", "preparar", "status"))
    parser.add_argument("--db", default=str(DB), help="Banco exclusivo do Maestro Engenheiro")
    args = parser.parse_args()
    if args.acao == "agentes":
        for agent, meta in carregar_manifesto()["agentes"].items():
            print(agent + " — " + meta["arquivo"])
        return
    if args.acao == "skills":
        for item in listar_skills(incluir_propostas=True):
            print(f"{item['id']} v{item['versao']} — {item['agente']} — {item['estado']}")
        print("Publicadas: 0 (propostas aguardam auditoria e aprovação humana).")
        return
    orch = Orquestrador(args.db)
    if args.acao == "preparar":
        novas, repetidas = importar_propostas_iniciais(orch)
        print(f"Banco isolado inicializado. Propostas novas: {novas}; já existentes: {repetidas}.")
        print("Nenhuma Skill foi publicada ou ativada.")
        return
    with orch.repo.conectar() as c:
        projetos = c.execute("SELECT estado,COUNT(*) FROM projetos GROUP BY estado ORDER BY estado").fetchall()
        skills = c.execute("SELECT estado,COUNT(*) FROM skills GROUP BY estado ORDER BY estado").fetchall()
    print("Maestro Engenheiro — estado local")
    print("Projetos:", projetos or "nenhum")
    print("Skills:", skills or "nenhuma")


if __name__ == "__main__":
    main()
