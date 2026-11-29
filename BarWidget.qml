import QtQuick
import Quickshell
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Marque's bar icon. Click opens the panel (talk, wake word, AI provider,
// settings); right-click starts or stops talking right away.
BarWidget {
  id: root
  moduleName: "io.github.andrecards.marque"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  property bool popupOpen: false
  // "main", "settings" ou "usage": os ícones do rodapé trocam de página no mesmo painel.
  property string page: "main"
  function close() { popupOpen = false; page = "main" }

  MarqueState { id: marque }
  // Apelido para passar o estado a componentes que têm uma propriedade "marque".
  readonly property var marqueState: marque
  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  readonly property string fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
  readonly property bool talking: marque.phase === "ouvindo"
  readonly property bool working: marque.busy || marque.phase === "confirmar" || marque.phase === "perguntar"

  function glyph(phase) {
    switch (phase) {
    case "ouvindo": return "󰍬"
    case "transcrevendo":
    case "pensando": return "󰧑"
    case "executando": return "󱐋"
    case "confirmar": return "󰻌"
    case "perguntar": return "󱜸"
    case "erro": return "󰀨"
    }
    return "󰗋"
  }

  function statusLine() {
    if (marque.phase !== "parado" && marque.phase !== "concluido" && marque.phase !== "erro")
      return strings.t("phase." + marque.phase)
    return marque.listening ? strings.t("panel.idle.wake") : strings.t("panel.idle.key")
  }

  function sayHint() {
    return strings.t("panel.shortcut").arg(marque.names.length ? marque.names[0] : "Omarchy")
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.glyph(marque.phase)
    active: root.talking || marque.phase === "confirmar" || marque.phase === "erro"
    dimmed: marque.busy
    tooltipText: strings.t("tooltip").arg(marque.providerLabel)
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton) marque.run(["alternar"])
      else root.popupOpen = !root.popupOpen
    }
  }

  PopupCard {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.popupOpen
    contentWidth: popup.fittedContentWidth(Style.space(340))
    contentHeight: popup.fittedContentHeight(root.page === "settings" ? settings.implicitHeight
      : (root.page === "usage" ? usagePage.implicitHeight : column.implicitHeight))

    UsagePage {
      id: usagePage
      visible: root.page === "usage"
      width: parent.width
      marque: root.marqueState
      catalog: strings
      fontFamily: root.fontFamily
      onBack: root.page = "main"
    }

    SettingsPage {
      id: settings
      visible: root.page === "settings"
      width: parent.width
      marque: root.marqueState
      catalog: strings
      fontFamily: root.fontFamily
      onBack: root.page = "main"
    }

    Column {
      id: column
      visible: root.page === "main"
      width: parent.width
      spacing: Style.space(10)

      // Header: what Marque is doing, and the wake-word switch.
      PanelHero {
        id: hero
        width: column.width
        title: "Marque"
        meta: root.statusLine()
        detail: marque.providerLabel
        fontFamily: root.fontFamily
        iconComponent: Component {
          Text {
            textFormat: Text.PlainText
            text: root.glyph(marque.phase)
            color: root.talking ? Commons.Color.urgent : Commons.Color.accent
            font.family: root.fontFamily
            font.pixelSize: Style.font.display
          }
        }
        trailingControl: Component {
          ToggleSwitch {
            id: wakeSwitch
            checked: marque.listening
            onToggled: marque.run(["voz", "alterna"])

            PanelToolTip {
              visible: wakeSwitch.containsMouse
              text: marque.listening ? strings.t("panel.wake.off") : strings.t("panel.wake.on")
              fontFamily: root.fontFamily
            }
          }
        }
      }

      // The one big action.
      Button {
        width: column.width
        bordered: true
        selected: root.talking
        fontFamily: root.fontFamily
        verticalPadding: Style.space(9)
        iconText: root.talking ? "󰙧" : (root.working ? "󰅚" : "󰍬")
        text: root.talking ? strings.t("panel.stop") : (root.working ? strings.t("panel.cancel") : strings.t("panel.talk"))
        onClicked: {
          if (root.working && !root.talking) marque.run(["cancelar"])
          else marque.run(["alternar"])
          if (!root.talking && !root.working) root.close()
        }
      }

      PanelSeparator {}

      Item {
        width: column.width
        height: Math.max(providersHeader.implicitHeight, testButton.implicitHeight)

        PanelSectionHeader {
          id: providersHeader
          anchors.left: parent.left
          anchors.verticalCenter: parent.verticalCenter
          text: strings.t("panel.providers").toUpperCase()
          fontFamily: root.fontFamily
        }

        Button {
          id: testButton
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          fontFamily: root.fontFamily
          fontSize: Style.font.caption
          iconText: "󰑐"
          iconSize: Style.font.body
          iconSpinning: marque.probing
          text: marque.probing ? strings.t("panel.testing") : strings.t("panel.test")
          horizontalPadding: Style.space(8)
          verticalPadding: Style.space(3)
          onClicked: if (!marque.probing) marque.run(["provedores", "testar"])
        }
      }

      Column {
        width: column.width
        spacing: Style.space(2)

        Repeater {
          model: marque.visibleProviders
          delegate: ProviderRow {
            required property var modelData
            provider: modelData
            width: column.width
            selected: marque.provider === String(modelData.id)
            catalog: strings
            fontFamily: root.fontFamily
            onPicked: marque.run(["provedor", String(modelData.id)])
          }
        }

        Text {
          visible: marque.visibleProviders.length === 0
          width: column.width
          textFormat: Text.PlainText
          text: strings.t("panel.noProviders")
          color: Util.alpha(Commons.Color.popups.text, 0.6)
          font.family: root.fontFamily
          font.pixelSize: Style.font.body
          wrapMode: Text.Wrap
        }
      }

      PanelSeparator {}

      // Footer: last request on the left, settings and history on the right.
      Item {
        width: column.width
        height: Math.max(lastHeard.implicitHeight, footerButtons.implicitHeight)

        Text {
          id: lastHeard
          anchors.left: parent.left
          anchors.right: footerButtons.left
          anchors.rightMargin: Style.space(8)
          anchors.verticalCenter: parent.verticalCenter
          textFormat: Text.PlainText
          text: marque.heard !== "" ? "“" + marque.heard + "”" : root.sayHint()
          color: Util.alpha(Commons.Color.popups.text, 0.55)
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
          font.italic: marque.heard !== ""
          elide: Text.ElideRight
        }

        Row {
          id: footerButtons
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          spacing: Style.space(4)

          PanelActionButton {
            iconText: "󰄨"
            tooltipText: strings.t("panel.usage")
            fontFamily: root.fontFamily
            onClicked: root.page = "usage"
          }
          PanelActionButton {
            iconText: "󰋚"
            tooltipText: strings.t("panel.history")
            fontFamily: root.fontFamily
            onClicked: {
              Quickshell.execDetached(["uwsm-app", "--", "xdg-terminal-exec", "less", "+G", marque.historyFile])
              root.close()
            }
          }
          PanelActionButton {
            iconText: "󰒓"
            tooltipText: strings.t("panel.settings")
            fontFamily: root.fontFamily
            onClicked: root.page = "settings"
          }
        }
      }
    }
  }
}
