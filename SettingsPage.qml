import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Omarvox's settings, inside the panel: wake names, which providers to show
// and the model of each one. Every change is saved right away through the CLI.
Column {
  id: page

  property var omarvox: null
  property var catalog: null
  property string fontFamily: Style.font.family
  signal back()

  readonly property var presetNames: ["Omarchy"]
  readonly property var allNames: {
    var list = presetNames.slice()
    var names = omarvox ? omarvox.names : []
    for (var i = 0; i < names.length; i++)
      if (list.map(function(n) { return n.toLowerCase() }).indexOf(String(names[i]).toLowerCase()) === -1) list.push(String(names[i]))
    return list
  }

  function hasName(name) {
    var names = omarvox ? omarvox.names : []
    for (var i = 0; i < names.length; i++)
      if (String(names[i]).toLowerCase() === name.toLowerCase()) return true
    return false
  }

  function addCustomName() {
    var name = customName.text.trim()
    if (name === "" || page.hasName(name)) return
    page.omarvox.run(["nome", name])
    customName.text = ""
  }

  function t(key) { return page.catalog ? page.catalog.t(key) : key }

  spacing: Style.space(10)

  // Header: back to the main panel.
  Item {
    width: page.width
    height: backButton.implicitHeight

    Button {
      id: backButton
      anchors.left: parent.left
      fontFamily: page.fontFamily
      iconText: "󰁍"
      text: page.t("settings.title")
      fontSize: Style.font.subtitle
      horizontalPadding: Style.space(6)
      onClicked: page.back()
    }
  }

  PanelSectionHeader {
    text: page.t("settings.names").toUpperCase()
    fontFamily: page.fontFamily
  }

  Flow {
    width: page.width
    spacing: Style.space(6)

    Repeater {
      model: page.allNames
      delegate: Button {
        required property var modelData
        bordered: true
        selected: page.hasName(String(modelData))
        fontFamily: page.fontFamily
        iconText: selected ? "󰄬" : ""
        text: String(modelData)
        horizontalPadding: Style.space(10)
        verticalPadding: Style.space(4)
        onClicked: page.omarvox.run(["nome", String(modelData)])
      }
    }
  }

  // Nome próprio: quem instala escolhe como quer chamar o assistente.
  Row {
    width: page.width
    spacing: Style.space(6)

    TextField {
      id: customName
      width: page.width - addName.implicitWidth - parent.spacing
      placeholderText: page.t("settings.nameAdd")
      foreground: Commons.Color.popups.text
      font.family: page.fontFamily
      maximumLength: 32
      onAccepted: page.addCustomName()
    }
    Button {
      id: addName
      bordered: true
      fontFamily: page.fontFamily
      iconText: "󰐕"
      text: page.t("settings.nameAddButton")
      enabled: customName.text.trim() !== "" && !page.hasName(customName.text.trim())
      horizontalPadding: Style.space(10)
      onClicked: page.addCustomName()
    }
  }

  Text {
    width: page.width
    textFormat: Text.PlainText
    text: page.t("settings.namesHint").arg(page.omarvox && page.omarvox.names.length ? page.omarvox.names[0] : "Omarchy")
    color: Util.alpha(Commons.Color.popups.text, 0.55)
    font.family: page.fontFamily
    font.pixelSize: Style.font.caption
    wrapMode: Text.Wrap
  }

  PanelSeparator {}

  PanelSectionHeader {
    text: page.t("settings.providers").toUpperCase()
    fontFamily: page.fontFamily
  }

  Column {
    width: page.width
    spacing: Style.space(6)

    Repeater {
      model: page.omarvox ? page.omarvox.providers : []
      delegate: Item {
        id: providerItem
        required property var modelData
        // Lista vinda do C++ (QVariantList) pelo Repeater: copia pelo length.
        readonly property var models: {
          var list = [], source = modelData.modelos
          for (var i = 0; source && i < source.length && i < 40; i++) list.push(String(source[i]))
          return list
        }
        readonly property string defaultLabel: page.t("settings.defaultModel")
        width: page.width
        height: Math.max(showSwitch.implicitHeight, modelPicker.implicitHeight, defaultText.implicitHeight)

        ToggleSwitch {
          id: showSwitch
          anchors.left: parent.left
          anchors.verticalCenter: parent.verticalCenter
          checked: !providerItem.modelData.oculto
          onToggled: page.omarvox.run(["ocultar", String(providerItem.modelData.id)])

          PanelToolTip {
            visible: showSwitch.containsMouse
            text: showSwitch.checked ? page.t("settings.hide") : page.t("settings.show")
            fontFamily: page.fontFamily
          }
        }

        Text {
          anchors.left: showSwitch.right
          anchors.leftMargin: Style.space(10)
          anchors.right: modelPicker.visible ? modelPicker.left : defaultText.left
          anchors.rightMargin: Style.space(8)
          anchors.verticalCenter: parent.verticalCenter
          textFormat: Text.PlainText
          text: String(providerItem.modelData.nome || providerItem.modelData.id)
          color: Commons.Color.popups.text
          opacity: providerItem.modelData.oculto ? 0.5 : 1
          font.family: page.fontFamily
          font.pixelSize: Style.font.body
          elide: Text.ElideRight
        }

        Dropdown {
          id: modelPicker
          visible: providerItem.models.length > 0
          width: Style.space(160)
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          showLabel: false
          fontFamily: page.fontFamily
          options: [providerItem.defaultLabel].concat(providerItem.models)
          value: providerItem.modelData.modelo ? String(providerItem.modelData.modelo) : providerItem.defaultLabel
          onChanged: function(choice) {
            page.omarvox.run(choice === providerItem.defaultLabel
              ? ["modelo", String(providerItem.modelData.id)]
              : ["modelo", String(providerItem.modelData.id), choice])
          }
        }

        Text {
          id: defaultText
          visible: !modelPicker.visible
          anchors.right: parent.right
          anchors.rightMargin: Style.space(8)
          anchors.verticalCenter: parent.verticalCenter
          textFormat: Text.PlainText
          text: page.t("settings.cliDefault")
          color: Util.alpha(Commons.Color.popups.text, 0.45)
          font.family: page.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
    }
  }

  Text {
    width: page.width
    textFormat: Text.PlainText
    text: page.t("settings.providersHint")
    color: Util.alpha(Commons.Color.popups.text, 0.55)
    font.family: page.fontFamily
    font.pixelSize: Style.font.caption
    wrapMode: Text.Wrap
  }

  PanelSeparator {}

  Item {
    width: page.width
    height: advanced.implicitHeight

    Button {
      id: advanced
      anchors.left: parent.left
      fontFamily: page.fontFamily
      fontSize: Style.font.caption
      iconText: "󰈮"
      iconSize: Style.font.body
      text: page.t("settings.advanced")
      horizontalPadding: Style.space(6)
      verticalPadding: Style.space(3)
      onClicked: page.omarvox.run(["config"])
    }

    Button {
      anchors.right: parent.right
      fontFamily: page.fontFamily
      fontSize: Style.font.caption
      iconText: "󰑐"
      iconSize: Style.font.body
      iconSpinning: page.omarvox && page.omarvox.probing
      text: page.omarvox && page.omarvox.probing ? page.t("panel.testing") : page.t("settings.refresh")
      horizontalPadding: Style.space(6)
      verticalPadding: Style.space(3)
      onClicked: if (!page.omarvox.probing) page.omarvox.run(["provedores", "testar"])
    }
  }
}
