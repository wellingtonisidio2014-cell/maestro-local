#!/usr/bin/env bash
# Instalador do Maestro Local para Linux (22/12/2026).
#   bash instalar_maestro.sh             -> SÓ VERIFICA: diz o que está pronto e o que falta (não muda nada)
#   bash instalar_maestro.sh --instalar  -> instala o que falta, perguntando antes de cada download grande
# Nunca usa sudo, nunca apaga nem sobrescreve. O que exigir administrador é mostrado para você rodar.
# Para um computador novo: restaure o backup com protecao_maestro.py preparar-recuperacao, coloque a pasta
# em ~/Área de trabalho/Maestro_Linux e rode este script com --instalar.
set -uo pipefail
RAIZ="$(cd -- "$(dirname -- "$0")" && pwd)"
ESPERADO="$HOME/Área de trabalho/Maestro_Linux"
AGENTES="$HOME/Maestro_Ambiente_Linux/venv"
INSTALAR=0; [[ "${1:-}" == "--instalar" ]] && INSTALAR=1
OK=0; FALTA=0; ADMIN=()
ok(){ echo "  [OK] $*"; OK=$((OK+1)); }
resolvido(){ echo "  [OK] $*"; OK=$((OK+1)); FALTA=$((FALTA-1)); }  # o que faltava e acabou de ser instalado
falta(){ echo "  [FALTA] $*"; FALTA=$((FALTA+1)); }
perguntar(){ (( INSTALAR )) || return 1; read -r -p "      $1 [s/N] " r; [[ "$r" =~ ^[sS]$ ]]; }
cd "$RAIZ" || exit 1
if (( INSTALAR )); then MODO="INSTALAÇÃO"; else MODO="VERIFICAÇÃO (nada será alterado)"; fi
echo "Maestro Local — $MODO em $RAIZ"

echo; echo "===== 1. SISTEMA ====="
[[ "$(uname -s)" == Linux ]] && ok "Linux" || falta "Este instalador é só para Linux"
if [[ "$RAIZ" != "$ESPERADO" ]]; then
  echo "  [AVISO] O projeto está em $RAIZ. Alguns scripts de teste e o backup automático esperam $ESPERADO."
fi
if python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then ok "Python $(python3 --version | cut -d' ' -f2)"; else falta "Python 3.10 ou mais novo"; ADMIN+=(python3); fi
python3 -c 'import ensurepip, venv' 2>/dev/null && ok "python3-venv" || { falta "python3-venv"; ADMIN+=(python3-venv); }
python3 -c 'import tkinter' 2>/dev/null && ok "Tkinter (janela)" || { falta "Tkinter"; ADMIN+=(python3-tk); }
python3 -c 'import ctypes.util, sys; sys.exit(ctypes.util.find_library("portaudio") is None)' 2>/dev/null && ok "PortAudio (microfone)" || { falta "PortAudio"; ADMIN+=(libportaudio2); }
command -v pw-play >/dev/null || command -v paplay >/dev/null || command -v aplay >/dev/null && ok "Tocador de áudio" || { falta "Tocador de áudio"; ADMIN+=(pipewire-bin); }
command -v unzip >/dev/null && ok "unzip" || { falta "unzip"; ADMIN+=(unzip); }

echo; echo "===== 2. OLLAMA E MODELOS ====="
if command -v ollama >/dev/null; then
  ok "Ollama $(ollama --version 2>&1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1)"
  LISTA="$(ollama list 2>/dev/null | awk 'NR>1{print $1}')"
  for m in qwen3:1.7b qwen3:4b-instruct-2507-q4_K_M embeddinggemma; do
    if grep -qE "^${m}(:latest)?$" <<< "$LISTA"; then ok "Modelo $m"
    else falta "Modelo $m"
      perguntar "Baixar $m pelo Ollama agora (pode ter vários GB)?" && ollama pull "$m" && resolvido "Modelo $m baixado"
    fi
  done
else
  falta "Ollama. Instale pelas instruções oficiais em https://ollama.com/download e rode este script de novo."
fi

echo; echo "===== 3. AMBIENTE PYTHON DO MAESTRO (.venv) ====="
if [[ -x .venv/bin/python ]] && .venv/bin/python -c 'import vosk, sounddevice, piper' 2>/dev/null; then ok ".venv com voz (vosk, sounddevice, piper)"
else
  falta ".venv do Maestro"
  if perguntar "Criar/completar o .venv a partir de requirements_linux.txt?"; then
    [[ -x .venv/bin/python ]] || python3 -m venv .venv
    .venv/bin/python -m pip install --quiet -r requirements_linux.txt && resolvido ".venv instalado"
  fi
fi
if [[ -x .venv/bin/python ]] && .venv/bin/python -c 'import faster_whisper' 2>/dev/null; then ok "faster-whisper (Whisper)"
else falta "faster-whisper"; perguntar "Instalar faster-whisper no .venv?" && .venv/bin/python -m pip install --quiet faster-whisper && resolvido "faster-whisper instalado"; fi

echo; echo "===== 4. AMBIENTE DOS AGENTES ====="
if [[ -x "$AGENTES/bin/python" ]] && "$AGENTES/bin/python" -c 'import langgraph' 2>/dev/null; then ok "Agentes (LangGraph) em $AGENTES"
else
  falta "Ambiente dos agentes em $AGENTES"
  if perguntar "Criar o ambiente dos agentes a partir de requirements_agentes_linux.txt?"; then
    mkdir -p "$(dirname "$AGENTES")"; [[ -x "$AGENTES/bin/python" ]] || python3 -m venv "$AGENTES"
    "$AGENTES/bin/python" -m pip install --quiet -r requirements_agentes_linux.txt && resolvido "Agentes instalados"
  fi
fi

echo; echo "===== 5. MODELOS DE VOZ ====="
(( INSTALAR )) && mkdir -p modelos
if [[ -d modelos/vosk-model-small-pt-0.3 ]]; then ok "Vosk pt (ouvir)"
else falta "Vosk pt"
  if perguntar "Baixar o Vosk pt (31 MB) de alphacephei.com?"; then
    T="$(mktemp -d)"; curl -fL -o "$T/v.zip" https://alphacephei.com/vosk/models/vosk-model-small-pt-0.3.zip \
      && unzip -q "$T/v.zip" -d modelos && resolvido "Vosk baixado"; rm -rf "$T"
  fi
fi
if [[ -f modelos/maestro/pt_BR-faber-medium.onnx && -f modelos/maestro/pt_BR-faber-medium.onnx.json ]]; then ok "Voz Faber (falar)"
else falta "Voz Faber"
  if perguntar "Baixar a voz Faber (cerca de 60 MB) do repositório oficial do Piper?"; then
    mkdir -p modelos/maestro; U=https://huggingface.co/rhasspy/piper-voices/resolve/main/pt/pt_BR/faber/medium
    for f in pt_BR-faber-medium.onnx pt_BR-faber-medium.onnx.json; do [[ -e "modelos/maestro/$f" ]] || curl -fL -o "modelos/maestro/$f" "$U/$f"; done
    [[ -f modelos/maestro/pt_BR-faber-medium.onnx ]] && resolvido "Voz Faber baixada"
  fi
fi
if [[ -f modelos/faster-whisper-small/model.bin ]]; then ok "Whisper small (entender a fala)"
else falta "Whisper small (sem ele, a janela usa só o Vosk)"
  if perguntar "Baixar o Whisper small (cerca de 470 MB) do Hugging Face?"; then
    .venv/bin/python -c "from huggingface_hub import snapshot_download as s; s('Systran/faster-whisper-small', local_dir='modelos/faster-whisper-small')" \
      && resolvido "Whisper baixado"
  fi
fi

echo; echo "===== 6. ATALHOS, PERMISSÕES E BACKUP ====="
APPS="$HOME/.local/share/applications"
for par in "maestro-local:Maestro Local:INICIAR_MAESTRO.sh" "maestro-memoria:Maestro Memória:INICIAR_MEMORIA.sh"; do
  IFS=: read -r arq nome alvo <<< "$par"
  if [[ -f "$APPS/$arq.desktop" ]]; then ok "Menu: $nome"
  else falta "Menu: $nome"
    if (( INSTALAR )); then
      mkdir -p "$APPS"
      printf '[Desktop Entry]\nType=Application\nName=%s\nExec="%s/%s"\nIcon=%s/maestro_logo_10_0b.png\nTerminal=false\nCategories=Utility;\n' \
        "$nome" "$RAIZ" "$alvo" "$RAIZ" > "$APPS/$arq.desktop" && chmod u+x "$APPS/$arq.desktop" && resolvido "Menu: $nome criado"
    fi
  fi
done
ABERTOS=$(find "$RAIZ" -maxdepth 2 -name '*.sqlite3' -perm /o=rw 2>/dev/null | wc -l)
if [[ "$(stat -c %a "$RAIZ")" == 700 && $ABERTOS -eq 0 ]]; then ok "Pasta e bancos só do seu usuário"
else falta "Permissões abertas para outros usuários"
  (( INSTALAR )) && chmod go-rwx "$RAIZ" "$RAIZ/Maestro_Dados" 2>/dev/null && find "$RAIZ" -maxdepth 2 -name '*.sqlite3' -exec chmod go-rwx {} + && resolvido "Permissões fechadas"
fi
if systemctl --user is-enabled maestro-backup.timer >/dev/null 2>&1; then ok "Backup automático semanal"
elif [[ -f "$RAIZ/instalar_backup_automatico.sh" ]]; then falta "Backup automático"
  perguntar "Ligar o backup automático semanal?" && bash "$RAIZ/instalar_backup_automatico.sh" && resolvido "Backup automático ligado"
else falta "Backup automático (script instalar_backup_automatico.sh ausente)"; fi

echo; echo "===== 7. TESTES ====="
if [[ -x .venv/bin/python && -f TESTAR_MAESTRO.sh ]]; then bash ./TESTAR_MAESTRO.sh | tail -3; else falta "Não deu para rodar os testes (.venv ausente)"; fi

echo; echo "===== RESUMO ====="
echo "  Pronto: $OK   Faltando: $FALTA"
if (( ${#ADMIN[@]} )); then
  echo "  Precisa de administrador (rode você mesmo e depois este script de novo):"
  echo "    sudo apt install ${ADMIN[*]}"
fi
(( INSTALAR )) || { (( FALTA )) && echo "  Para instalar o que falta: bash \"$0\" --instalar"; }
