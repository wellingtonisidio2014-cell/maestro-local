#!/usr/bin/env bash
# Instala (ou remove, com --remover) o agendamento do backup automático do Maestro.
# Usa o agendador do próprio usuário (systemd --user): sem sudo, só vale para esta conta.
# Todo dia às 13:17 (e ao ligar o computador, se o horário passou com ele desligado) o script confere
# se o último backup tem 7 dias ou mais; só então cria um novo. Nenhum backup é apagado.
set -uo pipefail
RAIZ="$HOME/Área de trabalho/Maestro_Linux"
SCRIPT="$RAIZ/backup_automatico_maestro.sh"
UNID="$HOME/.config/systemd/user"
if [[ "${1:-}" == "--remover" ]]; then
  systemctl --user disable --now maestro-backup.timer 2>/dev/null
  rm -f "$UNID/maestro-backup.timer" "$UNID/maestro-backup.service"
  systemctl --user daemon-reload
  echo "Agendamento removido. Os backups em ~/Maestro_Backups continuam onde estão."; exit 0
fi
[[ -f "$SCRIPT" ]] || { echo "Script de backup não encontrado: $SCRIPT"; exit 1; }
chmod u+x "$SCRIPT"
mkdir -p "$UNID"
for f in maestro-backup.service maestro-backup.timer; do
  [[ -e "$UNID/$f" ]] && { echo "Já existe: $UNID/$f (nada sobrescrito). Para reinstalar, rode com --remover antes."; exit 1; }
done
cat > "$UNID/maestro-backup.service" <<EOF
[Unit]
Description=Backup semanal verificado do Maestro Local

[Service]
Type=oneshot
ExecStart=/bin/bash "$SCRIPT"
Nice=10
IOSchedulingClass=idle
EOF
cat > "$UNID/maestro-backup.timer" <<'EOF'
[Unit]
Description=Confere diariamente se o backup do Maestro precisa ser feito

[Timer]
OnCalendar=*-*-* 13:17:00
Persistent=true
RandomizedDelaySec=10min

[Install]
WantedBy=timers.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now maestro-backup.timer
echo; echo "Agendamento ativo:"; systemctl --user list-timers maestro-backup.timer --no-pager
echo; echo "Primeira execução agora (faz backup só se o último tiver 7 dias ou mais):"
systemctl --user start maestro-backup.service
tail -4 "$HOME/Maestro_Backups/backup_automatico.log"
echo; echo "Para remover: bash \"$0\" --remover"
