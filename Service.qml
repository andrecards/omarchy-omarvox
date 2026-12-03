import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Serviço do Omarvox: um aviso compacto de uma linha no canto das notificações
// enquanto ele ouve, pensa ou executa. Clicar expande para os detalhes e os
// botões (confirmar, responder, cancelar). Uma instância para o shell.
Item {
  id: root
  visible: false

  property var manifest: null

  OmarvoxState { id: omarvox }
  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  Component.onCompleted: omarvox.run(["iniciar"])

  readonly property string phase: omarvox.phase
  property real dismissedSeq: -1
  property bool expanded: false
  readonly property bool shown: phase !== "parado" && omarvox.seq !== dismissedSeq
  readonly property bool finished: phase === "concluido" || phase === "erro"
  readonly property string firstLine: omarvox.message.split("\n")[0]

  onPhaseChanged: if (phase === "parado") expanded = false

  // Pronto some rápido; erro fica mais para dar tempo de ler. Expandido, espera o clique.
  Timer {
    // Respostas longas (várias linhas) ganham mais tempo de leitura.
    interval: (root.phase === "erro" ? 7000 : 3000) + Math.min(6000, root.firstLine.length * 40)
    running: root.finished && root.shown && !root.expanded
    onTriggered: root.dismiss()
  }

  // Trava de segurança: um clique para falar esquecido não grava para sempre.
  Timer {
    interval: 60000
    running: root.phase === "ouvindo"
    onTriggered: omarvox.run(["parar"])
  }

  function dismiss() {
    root.dismissedSeq = omarvox.seq
    root.expanded = false
    omarvox.run(["fechar"])
  }

  // Elegibilidade de confirmação no overlay calculada sobre o plano completo no backend
  // (confirmLong / hiddenActions / confirmOverlayAllowed), com checagem extra nas ações visíveis.
  readonly property bool hasLongCommand: {
    if (omarvox.confirmLong || omarvox.hiddenActions > 0 || !omarvox.confirmOverlayAllowed) return true
    for (var i = 0; i < omarvox.actions.length; i++)
      if (omarvox.actions[i] && omarvox.actions[i].longo === true) return true
    return false
  }

  // Uma linha por ação. A lógica de corte e escape é do Python (marcada em `inicio`,
  // `linhas_ocultas`, `nao_ascii`, `host`): aqui só se monta o texto, sem cortar nada.
  function actionLine(a) {
    if (!a) return ""
    if (typeof a.comando !== "string") {
      // abrir_url: o host vem destacado entre colchetes (IDN já em punycode).
      var label = String(a.descricao || "")
      return (typeof a.host === "string" && a.host !== "") ? "[" + a.host + "] " + label : label
    }
    var warn = a.nao_ascii === true ? "  ⚠ " + strings.t("confirm.nonascii") : ""
    if (a.longo !== true) return a.comando + warn
    // Longo: o início (cortado no Python), o tamanho e quantas linhas ficam de fora;
    // o texto inteiro está em `omarvox pendente`.
    var hidden = Number(a.linhas_ocultas) > 0 ? ", +" + a.linhas_ocultas + " " + strings.t("confirm.lines") : ""
    return String(a.inicio || "") + "… " + strings.t("confirm.chars").arg(a.tamanho) + hidden + warn
  }

  function compactConfirm() {
    // Plano longo: a mensagem já traz o código e o que digitar (uma linha).
    if (root.hasLongCommand) return strings.t("compact.confirm").arg(root.firstLine)
    var lines = []
    for (var i = 0; i < omarvox.actions.length; i++) lines.push(root.actionLine(omarvox.actions[i]))
    return strings.t("compact.confirm").arg(lines.join("\n"))
  }

  function compactText() {
    switch (root.phase) {
    case "transcrevendo": return strings.t("phase.transcrevendo") + "…"
    case "confirmar": return omarvox.actions.length > 0 ? root.compactConfirm() : strings.t("compact.confirm").arg(root.firstLine)
    case "ouvindo":
    case "pensando":
    case "executando":
    case "perguntar":
    case "concluido":
    case "erro":
      return root.firstLine !== "" ? root.firstLine : strings.t("phase." + root.phase)
    }
    return ""
  }

  function glyph(phase) {
    switch (phase) {
    case "ouvindo": return "󰍬"
    case "transcrevendo": return "󱑽"
    case "pensando": return "󰧑"
    case "executando": return "󱐋"
    case "confirmar": return "󰻌"
    case "perguntar": return "󱜸"
    case "concluido": return "󰗠"
    case "erro": return "󰀨"
    }
    return "󰗋"
  }

  function tint(phase) {
    if (phase === "ouvindo" || phase === "erro") return Commons.Color.urgent
    if (phase === "confirmar" || phase === "pensando" || phase === "transcrevendo") return Commons.Color.warning
    return Commons.Color.accent
  }

  function riskColor(level) {
    if (level === "bloqueado") return Commons.Color.urgent
    if (level === "alto") return Commons.Color.warning
    return Commons.Color.muted
  }

  // A janela continua mapeada durante a saída para o fade terminar.
  property bool windowVisible: false
  onShownChanged: {
    if (shown) {
      exitDelay.stop()
      Hyprland.refreshMonitors()
      toast.screen = root.focusedScreen()
      windowVisible = true
    } else {
      exitDelay.restart()
    }
  }
  Timer {
    id: exitDelay
    interval: Style.duration(120) + 20
    onTriggered: root.windowVisible = false
  }

  // Binding: refreshMonitors() responde depois, e o valor acompanha.
  readonly property int reservedTop: root.reservedTopOf(toast.screen)

  function reservedTopOf(screen) {
    var monitors = Hyprland.monitors.values
    for (var i = 0; i < monitors.length; i++) {
      if (screen && monitors[i].name === screen.name) {
        var ipc = monitors[i].lastIpcObject
        // Lista vinda do C++: Array.isArray() dá falso, então lê pelo length.
        var reserved = ipc && ipc.reserved ? ipc.reserved : []
        return reserved.length > 1 ? Math.max(0, Number(reserved[1]) || 0) : 0
      }
    }
    return 0
  }

  function focusedScreen() {
    var monitor = Hyprland.focusedMonitor
    var name = monitor ? String(monitor.name || "") : ""
    for (var i = 0; i < Quickshell.screens.length; i++) {
      if (Quickshell.screens[i].name === name) return Quickshell.screens[i]
    }
    return Quickshell.screens.length > 0 ? Quickshell.screens[0] : null
  }

  PanelWindow {
    id: toast
    visible: root.windowVisible
    color: "transparent"
    // Mesmo canto das notificações do Omarchy: topo direito, abaixo da barra.
    anchors.top: true
    anchors.right: true
    margins.top: root.reservedTop + Style.gapsOut
    margins.right: Style.gapsOut
    exclusionMode: ExclusionMode.Ignore
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.namespace: "omarvox-toast"
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    implicitWidth: card.width
    implicitHeight: card.height

    BorderSurface {
      id: card
      readonly property int padX: Style.space(root.expanded ? 16 : 12)
      readonly property int padY: Style.space(root.expanded ? 14 : 8)
      // Mesma largura das notificações do Omarchy (380), compacto ou expandido.
      width: Style.space(380)
      height: card.borderTop + card.padY + (root.expanded ? details.implicitHeight : compactRow.implicitHeight) + card.padY + card.borderBottom
      color: Util.alpha(Commons.Color.background, 0.97)
      borderSpec: Border.surfaceSpec("popups", "border", Commons.Color.popups.border, Math.max(1, Style.space(2)))
      radius: Style.cornerRadius

      opacity: root.shown ? 1 : 0
      scale: root.shown ? 1 : 0.96
      transformOrigin: Item.TopRight
      Behavior on opacity { NumberAnimation { duration: Style.duration(root.shown ? 180 : 120); easing.type: Easing.OutCubic } }
      Behavior on scale {
        NumberAnimation { duration: Style.duration(root.shown ? 180 : 120); easing.type: Easing.Bezier; easing.bezierCurve: Style.easeOut }
      }

      // Compacto: clique expande. Expandido e já pronto: clique fecha.
      MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: {
          if (!root.expanded) root.expanded = true
          else if (root.finished) root.dismiss()
        }
      }

      Text {
        id: icon
        x: card.borderLeft + card.padX
        y: card.borderTop + card.padY
        textFormat: Text.PlainText
        text: root.glyph(root.phase)
        color: root.tint(root.phase)
        font.family: Style.font.family
        font.pixelSize: root.expanded ? Style.font.title : Style.font.body
        // Pulso enquanto ouve: mostra que o microfone está aberto.
        SequentialAnimation on opacity {
          running: root.phase === "ouvindo" && Style.duration(600) > 0
          loops: Animation.Infinite
          NumberAnimation { to: 0.35; duration: Style.duration(600); easing.type: Easing.InOutSine }
          NumberAnimation { to: 1; duration: Style.duration(600); easing.type: Easing.InOutSine }
          onRunningChanged: if (!running) icon.opacity = 1
        }
      }

      Row {
        id: compactRow
        visible: !root.expanded
        x: icon.x
        y: icon.y
        spacing: Style.space(8)
        Item { width: icon.implicitWidth; height: 1 }
        Text {
          textFormat: Text.PlainText
          text: root.compactText()
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.body
          wrapMode: root.phase === "confirmar" ? Text.WrapAnywhere : Text.Wrap
          // Confirmando, nada pode ficar escondido por corte de linhas.
          maximumLineCount: root.phase === "confirmar" ? 1000 : 4
          elide: Text.ElideRight
          width: card.width - card.borderLeft - card.borderRight - 2 * card.padX - icon.implicitWidth - compactRow.spacing
        }
      }

      Column {
        id: details
        visible: root.expanded
        x: icon.x + icon.implicitWidth + Style.space(12)
        y: icon.y
        width: card.width - x - card.padX - card.borderRight
        spacing: Style.space(6)

        Text {
          textFormat: Text.PlainText
          text: strings.t("phase." + root.phase)
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.subtitle
          font.bold: true
        }

        Text {
          visible: omarvox.heard !== ""
          width: parent.width
          textFormat: Text.PlainText
          text: "“" + omarvox.heard + "”"
          color: Commons.Color.muted
          font.family: Style.font.family
          font.pixelSize: Style.font.body
          font.italic: true
          wrapMode: Text.Wrap
          maximumLineCount: 3
          elide: Text.ElideRight
        }

        Text {
          visible: omarvox.message !== ""
          width: parent.width
          textFormat: Text.PlainText
          text: omarvox.message
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.body
          wrapMode: Text.Wrap
          maximumLineCount: root.phase === "confirmar" ? 1000 : 8
          elide: Text.ElideRight
        }

        Repeater {
          model: omarvox.actions
          delegate: Text {
            required property var modelData
            width: parent ? parent.width : 0
            textFormat: Text.PlainText
            // Comando: o texto exato, sem cortar (só o "longo" mostra início + tamanho).
            text: (typeof modelData.comando === "string" ? "$ " : "• ") + root.actionLine(modelData)
              + "  [" + strings.t("risk." + String(modelData.risco || "alto")) + "]"
            color: root.riskColor(String(modelData.risco || ""))
            font.family: Style.font.family
            font.pixelSize: Style.font.body
            wrapMode: Text.WrapAnywhere
            maximumLineCount: root.phase === "confirmar" ? 1000 : 3
            elide: Text.ElideRight
          }
        }

        Flow {
          width: parent.width
          spacing: Style.space(8)
          topPadding: Style.space(4)

          Button {
            visible: root.phase === "confirmar"
            enabled: omarvox.confirmOverlayAllowed && !root.hasLongCommand && omarvox.confirmHash !== ""  // longo ou truncado: revisar em `omarvox pendente` e confirmar no terminal
            bordered: true
            text: strings.t("action.confirm")
            onClicked: omarvox.run(["confirmar", "--hash", omarvox.confirmHash, "--overlay"])
          }
          Button {
            visible: root.phase === "perguntar"
            bordered: true
            text: strings.t("action.answer")
            onClicked: omarvox.run(["ouvir"])
          }
          Button {
            visible: root.phase === "ouvindo"
            bordered: true
            text: strings.t("action.stop")
            onClicked: omarvox.run(["parar"])
          }
          Button {
            visible: !root.finished
            bordered: true
            text: strings.t("action.cancel")
            onClicked: omarvox.run(["cancelar"])
          }
          Button {
            bordered: true
            text: root.finished ? strings.t("action.close") : strings.t("action.collapse")
            onClicked: root.finished ? root.dismiss() : (root.expanded = false)
          }
        }
      }
    }
  }
}
