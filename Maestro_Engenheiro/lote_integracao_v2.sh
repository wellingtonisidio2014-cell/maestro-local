#!/usr/bin/env bash
# Lote consolidado: rastreabilidade v2 + integração REAL dos três agentes.
# Não altera esther.py nem bancos pessoais. Usa só o banco de testes.
# Para em dois pontos para você: aprovação do plano (digitada) e, no fim,
# a aprovação final é um comando separado.
set -uo pipefail
cd "$HOME/Área de trabalho/Maestro_Linux" || { echo "Pasta do projeto não encontrada"; exit 1; }
PY="$PWD/.venv/bin/python"
DB="$HOME/Maestro_Engenheiro_Testes/integracao.sqlite3"
PROJ="${1:-integracao3agentes_v3}"
LOGDIR="$HOME/Maestro_Engenheiro_Testes/logs"
mkdir -p "$LOGDIR"
LOG="$LOGDIR/lote_v2_$(date +%Y%m%d_%H%M%S).log"
exec > >(tee -a "$LOG") 2>&1
echo "Log: $LOG"
echo "Projeto: $PROJ"

echo; echo "===== 1. AMBIENTE ====="
cat /etc/os-release 2>/dev/null | grep -E '^(NAME|VERSION)=' || true
"$PY" --version
ollama --version 2>/dev/null || echo "ollama: comando não encontrado no PATH"
ollama list 2>/dev/null || echo "ollama list falhou"

echo; echo "===== 2. HASHES DOS ARQUIVOS ====="
sha256sum Maestro_Engenheiro/{orquestrador,agentes,pipeline,migracao,integracao_v2,ollama_local}.py Maestro_Engenheiro/testes/teste_engenheiro.py

echo; echo "===== 3. TESTES DO PACOTE (simulados, sem Ollama) ====="
if ! "$PY" -B -m unittest -v Maestro_Engenheiro.testes.teste_engenheiro; then
  echo "TESTES FALHARAM. Parando antes de qualquer chamada real."; exit 1
fi

echo; echo "===== 4. BANCO DE TESTES ====="
"$PY" -B -m Maestro_Engenheiro.migracao status --db "$DB" || exit 1

echo; echo "===== 5. MODELOS DOS AGENTES ====="
"$PY" -B -m Maestro_Engenheiro.integracao_v2 verificar-ambiente || { echo "Ollama ou modelo ausente. Parado."; exit 1; }

echo; echo "===== 6. INTEGRAÇÃO REAL (respostas reais do Ollama) ====="
"$PY" -B -u -m Maestro_Engenheiro.integracao_v2 continuar --db "$DB" --projeto "$PROJ"

echo; echo "===== 7. RELATÓRIO ====="
"$PY" -B -m Maestro_Engenheiro.integracao_v2 relatorio --db "$DB" --projeto "$PROJ"
echo; echo "Fim do lote. Log salvo em: $LOG"
