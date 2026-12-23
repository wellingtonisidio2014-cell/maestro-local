#!/usr/bin/env bash
DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
cd "$DIR" || exit 1
if [[ ! -x ".venv/bin/python" ]]; then
    echo "Erro: ambiente virtual .venv não encontrado."
    read -r -p "Pressione Enter para sair..."
    exit 1
fi
.venv/bin/python -c 'import maestro_gui as m; app=m.MaestroGUI(); app.after(1500, app.mostrar_memorias); app.mainloop()'
