#!/usr/bin/env bash
# Roda todas as suítes de teste do Maestro Local (sem Ollama real) e confere que
# nenhum banco pessoal mudou. Somente leitura do projeto; os testes usam pastas temporárias.
set -uo pipefail
RAIZ="$(cd -- "$(dirname -- "$0")" && pwd)"
cd "$RAIZ" || exit 1
PY="$RAIZ/.venv/bin/python"
[[ -x "$PY" ]] || { echo "Erro: .venv/bin/python não encontrado."; exit 1; }
LOGDIR="$HOME/Maestro_Engenheiro_Testes/logs"; mkdir -p "$LOGDIR" 2>/dev/null || LOGDIR="$(mktemp -d)"
LOG="$LOGDIR/testar_maestro_$(date +%Y%m%d_%H%M%S).log"
exec > >(tee -a "$LOG") 2>&1
BANCOS=(esther_memoria.sqlite3 maestro_chats_11c.sqlite3 maestro_avaliacoes_11i.sqlite3
        Maestro_Dados/conversas_importadas.sqlite3 Maestro_Dados/documentos_maestro.sqlite3
        Maestro_Dados/indice_semantico.sqlite3 Maestro_Dados/vetores_documentos_maestro.sqlite3
        Maestro_Dados/projetos_v054.sqlite3 Maestro_Skills/maestro_skills.sqlite3
        Maestro_Engenheiro/dados/engenheiro.sqlite3)
EXISTENTES=(); for b in "${BANCOS[@]}"; do [[ -f "$b" ]] && EXISTENTES+=("$b"); done
ANTES="$(mktemp)"; sha256sum "${EXISTENTES[@]}" > "$ANTES"
echo "Maestro Local — todos os testes ($(date '+%d/%m/%Y %H:%M'))"
TOTAL=0; FALHAS=0
for S in testes_rag_maestro testes_regressao_v051 testes_consulta_fase5 Maestro_Engenheiro.testes.teste_engenheiro testes_agentes_maestro testes_seguranca_maestro testes_roteamento_rag testes_voz_ativacao; do
  T0=$(date +%s)
  R="$(timeout 900 "$PY" -B -m unittest "$S" 2>&1)"
  N="$(echo "$R" | grep -oE '^Ran [0-9]+' | grep -oE '[0-9]+')"; N=${N:-0}; TOTAL=$((TOTAL+N))
  if echo "$R" | grep -q '^OK'; then printf '  [OK]    %-42s %4s testes %4ss\n' "$S" "$N" "$(( $(date +%s)-T0 ))"
  else printf '  [FALHA] %-42s %4s testes\n' "$S" "$N"; echo "$R" | grep -E '^(FAIL|ERROR):' | head -10 | sed 's/^/          /'; FALHAS=$((FALHAS+1)); fi
done
echo "  Total: $TOTAL testes; suítes com falha: $FALHAS"
if sha256sum "${EXISTENTES[@]}" | diff -q "$ANTES" - >/dev/null; then echo "  Bancos: nenhum mudou (${#EXISTENTES[@]} conferidos)."; else echo "  ATENÇÃO: banco alterado durante os testes"; FALHAS=$((FALHAS+1)); fi
rm -f "$ANTES"; echo "Log: $LOG"
exit $(( FALHAS > 0 ))
