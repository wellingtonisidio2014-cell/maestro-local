#!/usr/bin/env bash
# Teste real de Skill no BANCO DE TESTES: importa propostas, roda testes e audita.
# A publicação é um comando separado, com frase digitada pelo humano.
set -uo pipefail
cd "$HOME/Área de trabalho/Maestro_Linux" || { echo "Pasta do projeto não encontrada"; exit 1; }
PY="$PWD/.venv/bin/python"
DB="$HOME/Maestro_Engenheiro_Testes/integracao.sqlite3"
SKILL="${1:-levantamento_requisitos}"
VERSAO="${2:-1.0.0}"
LOGDIR="$HOME/Maestro_Engenheiro_Testes/logs"; mkdir -p "$LOGDIR"
LOG="$LOGDIR/skill_v2_$(date +%Y%m%d_%H%M%S).log"
exec > >(tee -a "$LOG") 2>&1
echo "Log: $LOG"; echo "Skill: $SKILL v$VERSAO"
echo; echo "===== 1. TESTES DO PACOTE ====="
"$PY" -B -m unittest Maestro_Engenheiro.testes.teste_engenheiro || { echo "Testes falharam. Parado."; exit 1; }
echo; echo "===== 2. BANCO E MODELO ====="
"$PY" -B -m Maestro_Engenheiro.migracao status --db "$DB" || exit 1
"$PY" -B -m Maestro_Engenheiro.integracao_v2 verificar-ambiente || { echo "Ollama ou modelo ausente. Parado."; exit 1; }
echo; echo "===== 3. PROPOSTAS NO BANCO DE TESTES ====="
"$PY" -B -m Maestro_Engenheiro.skill_v2 preparar --db "$DB"
"$PY" -B -m Maestro_Engenheiro.skill_v2 status --db "$DB"
echo; echo "===== 4. AUDITORIA REAL DA SKILL ====="
"$PY" -B -u -m Maestro_Engenheiro.skill_v2 auditar --db "$DB" --skill "$SKILL" --versao "$VERSAO"
echo; echo "===== 5. ESTADO ====="
"$PY" -B -m Maestro_Engenheiro.skill_v2 status --db "$DB"
echo; echo "Para publicar (se auditada e aprovada), rode separadamente:"
echo "  .venv/bin/python -B -m Maestro_Engenheiro.skill_v2 publicar --skill $SKILL --versao $VERSAO"
echo "Fim. Log: $LOG"
