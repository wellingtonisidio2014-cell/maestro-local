#!/usr/bin/env bash
DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
cd "$DIR" || exit 1
if [[ ! -x ".venv/bin/python" ]]; then
  echo "Erro: ambiente virtual .venv não encontrado."
  read -r -p "Pressione Enter para sair..."
  exit 1
fi
echo "Iniciando Maestro Local — interface completa..."
.venv/bin/python maestro_gui.py
STATUS=$?
if [[ $STATUS -ne 0 ]]; then
  echo "O Maestro encerrou com erro (código $STATUS)." 
  read -r -p "Pressione Enter para fechar..."
fi
exit "$STATUS"
