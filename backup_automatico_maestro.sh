#!/usr/bin/env bash
# Backup automático do Maestro Local (21/12/2026).
# Roda todo dia pelo agendador do usuário, mas só faz backup se o último tiver 7 dias ou mais.
# Nunca apaga backups: só avisa quando houver muitos. Não usa sudo. Não altera o projeto.
set -uo pipefail
RAIZ="$HOME/Área de trabalho/Maestro_Linux"
DESTINO="$HOME/Maestro_Backups"
LOG="$DESTINO/backup_automatico.log"
INTERVALO_DIAS=7
AVISAR_ACIMA_DE=8
mkdir -p "$DESTINO" && chmod 700 "$DESTINO"
exec >>"$LOG" 2>&1
avisar(){ command -v notify-send >/dev/null && notify-send -a "Maestro Local" "Backup do Maestro" "$1" 2>/dev/null || true; }
echo "== $(date '+%d/%m/%Y %H:%M:%S')"

ULTIMO="$(find "$DESTINO" -maxdepth 1 -name 'Maestro_Referencia_*.zip' -printf '%T@ %p\n' | sort -n | tail -1 | cut -d' ' -f2-)"
if [[ -n "$ULTIMO" ]]; then
  DIAS=$(( ( $(date +%s) - $(stat -c %Y "$ULTIMO") ) / 86400 ))
  if (( DIAS < INTERVALO_DIAS )); then echo "Último backup tem $DIAS dia(s); nada a fazer."; exit 0; fi
fi
if pgrep -f 'maestro_gui(_consolidado)?\.py' >/dev/null; then
  echo "Maestro aberto; backup adiado para a próxima verificação (bancos podem estar em uso)."; exit 0
fi
cd "$RAIZ" || { echo "Pasta do projeto não encontrada"; avisar "Backup falhou: pasta do projeto não encontrada."; exit 1; }
LIVRE_MB=$(df -Pm "$DESTINO" | awk 'NR==2{print $4}')
if (( LIVRE_MB < 2048 )); then echo "Menos de 2 GB livres; backup não feito."; avisar "Backup não feito: menos de 2 GB livres no disco."; exit 1; fi

if ! .venv/bin/python -B protecao_maestro.py backup; then
  echo "FALHA no backup."; avisar "O backup semanal falhou. Veja $LOG"; exit 1
fi
NOVO="$(find "$DESTINO" -maxdepth 1 -name 'Maestro_Referencia_*.zip' -printf '%T@ %p\n' | sort -n | tail -1 | cut -d' ' -f2-)"
chmod 600 "$NOVO"
if ! .venv/bin/python -B protecao_maestro.py verificar "$NOVO"; then
  echo "FALHA na verificação de $NOVO."; avisar "O backup foi criado mas NÃO passou na verificação. Veja $LOG"; exit 1
fi
TOTAL="$(find "$DESTINO" -maxdepth 1 -name 'Maestro_Referencia_*.zip' | wc -l)"
echo "OK: $NOVO ($(du -h "$NOVO" | cut -f1)); backups guardados: $TOTAL"
MSG="Backup semanal verificado ($(du -h "$NOVO" | cut -f1)). Lembre de copiar para o pendrive."
if (( TOTAL > AVISAR_ACIMA_DE )); then
  MSG="$MSG Há $TOTAL backups em ~/Maestro_Backups ($(du -sh "$DESTINO" | cut -f1)); apague os mais antigos quando quiser."
fi
avisar "$MSG"
