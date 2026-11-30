#!/bin/bash
# Instala (ou atualiza) o plugin Marque no Omarchy.
#
# O shell só recarrega plugins que moram de verdade em ~/.config/omarchy/plugins
# (link simbólico para fora é ignorado), então este script copia o projeto
# para lá. O projeto em ~/Projects continua sendo a fonte; rode de novo a cada
# mudança. Também instala o atalho do Hyprland (segurar Super + F11 para falar).
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ID="io.github.andrecards.marque"
DEST="${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/plugins/$ID"
HYPR="${XDG_CONFIG_HOME:-$HOME/.config}/hypr"

# 1. Copia o plugin (sem testes nem arquivos de desenvolvimento).
[[ -L "$DEST" ]] && rm "$DEST"
mkdir -p "$DEST"
# Histórico e consumo ficam em pasta só sua (0700); o Marque cria os arquivos com 0600.
mkdir -p "${XDG_STATE_HOME:-$HOME/.local/state}/marque" && chmod 700 "${XDG_STATE_HOME:-$HOME/.local/state}/marque"
rsync -a --delete \
  --exclude tests --exclude .git --exclude __pycache__ --exclude instalar.sh \
  --exclude "README*.md" --exclude hypr --exclude systemd \
  "$SRC/" "$DEST/"
chmod +x "$DEST/bin/marque" "$DEST/bin/marque-remoto"
omarchy plugin validate "$DEST"

# 1b. Hex: transcrever arquivos (Labs) e reconhecer a palavra "Marque".
hex labs on transcribe-files >/dev/null 2>&1 || echo "aviso: abra o Hex e rode: hex labs on transcribe-files"
hex vocabulary add Marque --sounds-like "marquei,marki,marqui,mark,marc,marke,marquê,marte" >/dev/null 2>&1 || true

# 2. Atalho do Hyprland: arquivo próprio + um require no hyprland.lua.
sed "s|@MARQUE@|$DEST/bin/marque|g" "$SRC/hypr/marque.lua" > "$HYPR/marque.lua"
if ! grep -q 'require("hypr.marque")' "$HYPR/hyprland.lua"; then
  printf '\n-- Marque: assistente de voz (segurar Super + F11 para falar)\nrequire("hypr.marque")\n' >> "$HYPR/hyprland.lua"
fi

# 3. Comando `marque` no PATH para uso no terminal.
mkdir -p "$HOME/.local/bin"
ln -sfn "$DEST/bin/marque" "$HOME/.local/bin/marque"
ln -sfn "$DEST/bin/marque-remoto" "$HOME/.local/bin/marque-remoto"  # só é usado se você ligar o SSH (README)

# 4. Ativação por voz: serviço systemd de usuário. Na primeira instalação já
#    liga; nas seguintes respeita se você desligou, e só reinicia com o código novo.
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$UNIT_DIR"
first_time=0; [[ -f "$UNIT_DIR/marque-escuta.service" ]] || first_time=1
sed "s|@MARQUE@|$DEST/bin/marque|g" "$SRC/systemd/marque-escuta.service" > "$UNIT_DIR/marque-escuta.service"
sed "s|@MARQUE@|$DEST/bin/marque|g" "$SRC/systemd/marque-motor.service" > "$UNIT_DIR/marque-motor.service"
systemctl --user daemon-reload
# Motor quente: sempre ligado, reiniciado com o código novo.
systemctl --user enable marque-motor.service >/dev/null 2>&1
systemctl --user restart marque-motor.service
if (( first_time )); then
  systemctl --user enable --now marque-escuta.service
elif systemctl --user -q is-active marque-escuta.service; then
  systemctl --user restart marque-escuta.service
fi

# 5. Ativa e coloca na barra (sem efeito se já estiver).
omarchy plugin enable "$ID" >/dev/null
echo "Marque instalado em $DEST"
