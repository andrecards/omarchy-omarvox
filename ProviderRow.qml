import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// One AI provider in the panel: status dot, name, latency or short reason,
// and a check on the selected one. Hover shows the full error.
Item {
  id: row

  required property var provider
  property bool selected: false
  property var catalog: null
  property string fontFamily: Style.font.family
  signal picked()

  readonly property string status: String(provider.status || "untested")
  readonly property bool ready: status === "ready"
  readonly property bool hot: mouse.containsMouse

  implicitHeight: Math.max(Style.spacing.controlHeight, nameText.implicitHeight + Style.space(12))
  width: parent ? parent.width : implicitWidth

  function statusText() {
    if (!row.catalog) return ""
    if (row.ready) return row.catalog.t("provider.latency").arg(Commons.I18n.formatNumber((provider.ms || 0) / 1000, 1))
    return row.catalog.t("provider.status." + row.status)
  }

  function dotColor() {
    if (row.ready) return Commons.Color.accent
    if (row.status === "untested") return Util.alpha(Commons.Color.foreground, 0.3)
    return Commons.Color.urgent
  }

  Rectangle {
    anchors.fill: parent
    radius: Style.cornerRadius
    color: row.selected ? Style.selectedFill : (row.hot ? Style.hoverFill : "transparent")
    Behavior on color { ColorAnimation { duration: Style.duration(120) } }
  }

  Rectangle {
    id: dot
    width: Style.space(8)
    height: width
    radius: width / 2
    anchors.left: parent.left
    anchors.leftMargin: Style.space(10)
    anchors.verticalCenter: parent.verticalCenter
    color: row.dotColor()
  }

  Text {
    id: nameText
    anchors.left: dot.right
    anchors.leftMargin: Style.space(10)
    anchors.right: statusLabel.left
    anchors.rightMargin: Style.space(8)
    anchors.verticalCenter: parent.verticalCenter
    textFormat: Text.PlainText
    text: String(provider.nome || provider.id)
    color: Commons.Color.popups.text
    opacity: row.ready || row.status === "untested" ? 1 : 0.6
    font.family: row.fontFamily
    font.pixelSize: Style.font.body
    font.bold: row.selected
    elide: Text.ElideRight
  }

  Text {
    id: statusLabel
    anchors.right: check.left
    anchors.rightMargin: Style.space(8)
    anchors.verticalCenter: parent.verticalCenter
    textFormat: Text.PlainText
    text: row.statusText()
    color: row.ready ? Util.alpha(Commons.Color.popups.text, 0.6) : (row.status === "untested" ? Util.alpha(Commons.Color.popups.text, 0.45) : Commons.Color.urgent)
    font.family: row.fontFamily
    font.pixelSize: Style.font.caption
  }

  Text {
    id: check
    width: Style.space(16)
    anchors.right: parent.right
    anchors.rightMargin: Style.space(8)
    anchors.verticalCenter: parent.verticalCenter
    horizontalAlignment: Text.AlignRight
    textFormat: Text.PlainText
    text: row.selected ? "󰄬" : ""
    color: Commons.Color.accent
    font.family: row.fontFamily
    font.pixelSize: Style.font.body
  }

  MouseArea {
    id: mouse
    anchors.fill: parent
    hoverEnabled: true
    cursorShape: Qt.PointingHandCursor
    onClicked: row.picked()
  }

  PanelToolTip {
    visible: row.hot && String(provider.erro || "") !== ""
    text: String(provider.erro || "")
    fontFamily: row.fontFamily
  }
}
