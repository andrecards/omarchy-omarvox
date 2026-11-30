#!/bin/bash
# Remove o Omarvox Assistant do Omarchy: desfaz tudo que o instalar.sh criou.
#
# Por padrão mantém sua configuração (~/.config/omarvox) e o histórico
# (~/.local/state/omarvox). Para apagar também: ./desinstalar.sh --apagar-dados
set -euo pipefail

ID="io.github.andrecards.omarvox"
CFG="${XDG_CONFIG_HOME:-$HOME/.config}"
STATE="${XDG_STATE_HOME:-$HOME/.local/state}"
HYPR="$CFG/hypr"
UNIT_DIR="$CFG/systemd/user"

# 1. Serviços de usuário (ativação por voz e motor quente).
systemctl --user disable --now omarvox-escuta.service omarvox-motor.service >/dev/null 2>&1 || true
rm -f "$UNIT_DIR/omarvox-escuta.service" "$UNIT_DIR/omarvox-motor.service"
systemctl --user daemon-reload

# 2. Atalho do Hyprland: o arquivo próprio e as duas linhas do hyprland.lua.
rm -f "$HYPR/omarvox.lua"
if [[ -f "$HYPR/hyprland.lua" ]]; then
  sed -i '/^-- Omarvox: assistente de voz/d; /^require("hypr.omarvox")$/d' "$HYPR/hyprland.lua"
fi

# 3. Comando no PATH (só se for o link que o instalador criou).
[[ -L "$HOME/.local/bin/omarvox" ]] && rm -f "$HOME/.local/bin/omarvox"

# 4. O plugin em si (some da barra e da lista de plugins).
omarchy plugin remove "$ID" --yes >/dev/null 2>&1 || rm -rf "$CFG/omarchy/plugins/$ID"

# 5. Dados do usuário, só se pedido.
if [[ "${1:-}" == "--apagar-dados" ]]; then
  rm -rf "$CFG/omarvox" "$STATE/omarvox"
fi

echo "Omarvox removido. Config: $CFG/omarvox (mantida, a menos que use --apagar-dados)."
echo "O vocabulário \"Omarvox\" do Hex não é apagado; remova pelo app do Hex se quiser."
