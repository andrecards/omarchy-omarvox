#!/bin/bash
# Instala (ou atualiza) o plugin Omarvox no Omarchy.
#
# O shell só recarrega plugins que moram de verdade em ~/.config/omarchy/plugins
# (link simbólico para fora é ignorado), então este script copia o projeto
# para lá. O projeto em ~/Projects continua sendo a fonte; rode de novo a cada
# mudança. Também instala o atalho do Hyprland (segurar Super + F11 para falar).
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ID="io.github.andrecards.omarvox"
DEST="${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/plugins/$ID"
HYPR="${XDG_CONFIG_HOME:-$HOME/.config}/hypr"

# 1. Copia o plugin (sem testes nem arquivos de desenvolvimento).
[[ -L "$DEST" ]] && rm "$DEST"
mkdir -p "$DEST"
rsync -a --delete \
  --exclude tests --exclude .git --exclude __pycache__ --exclude instalar.sh \
  --exclude "README*.md" --exclude hypr --exclude systemd \
  "$SRC/" "$DEST/"
chmod +x "$DEST/bin/omarvox"
omarchy plugin validate "$DEST"

# 1b. Hex: transcrever arquivos (Labs) e reconhecer a palavra "Omarvox".
hex labs on transcribe-files >/dev/null 2>&1 || echo "aviso: abra o Hex e rode: hex labs on transcribe-files"
hex vocabulary add Omarvox --sounds-like "omarvoks,omarvocs,omar vox,omar vocs,omarvo" >/dev/null 2>&1 || true

# 2. Atalho do Hyprland: arquivo próprio + um require no hyprland.lua.
sed "s|@OMARVOX@|$DEST/bin/omarvox|g" "$SRC/hypr/omarvox.lua" > "$HYPR/omarvox.lua"
if ! grep -q 'require("hypr.omarvox")' "$HYPR/hyprland.lua"; then
  printf '\n-- Omarvox: assistente de voz (segurar Super + F11 para falar)\nrequire("hypr.omarvox")\n' >> "$HYPR/hyprland.lua"
fi

# 3. Comando `omarvox` no PATH para uso no terminal.
mkdir -p "$HOME/.local/bin"
ln -sfn "$DEST/bin/omarvox" "$HOME/.local/bin/omarvox"

# 4. Ativação por voz: serviço systemd de usuário. Na primeira instalação já
#    liga; nas seguintes respeita se você desligou, e só reinicia com o código novo.
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$UNIT_DIR"
first_time=0; [[ -f "$UNIT_DIR/omarvox-escuta.service" ]] || first_time=1
sed "s|@OMARVOX@|$DEST/bin/omarvox|g" "$SRC/systemd/omarvox-escuta.service" > "$UNIT_DIR/omarvox-escuta.service"
sed "s|@OMARVOX@|$DEST/bin/omarvox|g" "$SRC/systemd/omarvox-motor.service" > "$UNIT_DIR/omarvox-motor.service"
systemctl --user daemon-reload
# Motor quente: sempre ligado, reiniciado com o código novo.
systemctl --user enable omarvox-motor.service >/dev/null 2>&1
systemctl --user restart omarvox-motor.service
if (( first_time )); then
  systemctl --user enable --now omarvox-escuta.service
elif systemctl --user -q is-active omarvox-escuta.service; then
  systemctl --user restart omarvox-escuta.service
fi

# 5. Ativa e coloca na barra (sem efeito se já estiver).
omarchy plugin enable "$ID" >/dev/null
echo "Omarvox instalado em $DEST"
