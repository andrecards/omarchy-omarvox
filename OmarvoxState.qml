import QtQuick
import Quickshell
import qs.Commons

// Estado que a CLI `omarvox` escreve em $XDG_RUNTIME_DIR/omarvox/state.json.
// Lido pela ilha (Service.qml) e pelo ícone da barra (BarWidget.qml); só a
// CLI escreve, o QML apenas observa e chama a CLI.
QtObject {
  id: root

  readonly property string cli: String(Qt.resolvedUrl("bin/omarvox")).replace(/^file:\/\//, "")
  readonly property string historyFile: (Quickshell.env("XDG_STATE_HOME") || (Quickshell.env("HOME") + "/.local/state")) + "/omarvox/historico.jsonl"

  readonly property WatchedFile file: WatchedFile {
    path: (Quickshell.env("XDG_RUNTIME_DIR") || "") + "/omarvox/state.json"
  }

  readonly property var data: {
    try {
      var parsed = JSON.parse(file.text || "{}")
      return parsed && typeof parsed === "object" ? parsed : ({})
    } catch (e) {
      return ({})
    }
  }

  readonly property string phase: typeof data.fase === "string" ? data.fase : "parado"
  readonly property string message: typeof data.mensagem === "string" ? data.mensagem.slice(0, 600) : ""
  readonly property string heard: typeof data.ouvido === "string" ? data.ouvido.slice(0, 300) : ""
  readonly property var rawActions: Array.isArray(data.acoes) ? data.acoes : []
  readonly property var actions: rawActions.slice(0, 8)
  readonly property int actionsTotal: typeof data.acoes_total === "number"
    ? Math.max(data.acoes_total, rawActions.length)
    : rawActions.length
  readonly property int hiddenActions: Math.max(0, actionsTotal - actions.length)
  readonly property bool confirmLong: data.confirm_longo === true || hiddenActions > 0
  readonly property bool confirmOverlayAllowed: data.confirm_overlay === true && !confirmLong && hiddenActions === 0
  readonly property string confirmHash: confirmOverlayAllowed && typeof data.confirm_hash === "string"
    ? data.confirm_hash
    : ""
  readonly property string provider: typeof data.provedor === "string" ? data.provedor : ""
  readonly property var providers: Array.isArray(data.provedores)
    ? data.provedores.filter(function(p) { return p && typeof p === "object" && typeof p.id === "string" }).slice(0, 12)
    : []
  readonly property string providerLabel: {
    for (var i = 0; i < providers.length; i++)
      if (providers[i].id === provider) return String(providers[i].nome || provider)
    return provider || "—"
  }
  readonly property var visibleProviders: providers.filter(function(p) { return p.oculto !== true })
  readonly property var names: Array.isArray(data.nomes)
    ? data.nomes.filter(function(n) { return typeof n === "string" && n !== "" }).slice(0, 8)
    : []
  readonly property var usage: data.consumo && typeof data.consumo === "object" ? data.consumo : null
  readonly property bool listening: data.escuta === true
  readonly property bool probing: data.testando === true
  readonly property real seq: typeof data.seq === "number" ? data.seq : 0
  readonly property bool busy: phase === "transcrevendo" || phase === "pensando" || phase === "executando"

  function run(args) {
    Quickshell.execDetached([root.cli].concat(args))
  }
}
