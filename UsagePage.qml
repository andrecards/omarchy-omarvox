import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Token meter: what each provider and model spent, today or in total.
Column {
  id: page

  property var omarvox: null
  property var catalog: null
  property string fontFamily: Style.font.family
  property string period: "hoje"   // "hoje" | "total"
  signal back()

  function t(key) { return page.catalog ? page.catalog.t(key) : key }

  // Rows from the state, copied by length (Repeater/C++ lists aren't JS arrays).
  readonly property var rows: {
    var usage = page.omarvox ? page.omarvox.usage : null
    var source = usage && usage.linhas ? usage.linhas : []
    var list = []
    for (var i = 0; i < source.length && i < 20; i++) list.push(source[i])
    return list
  }

  function bucket(row) { return row && row[page.period] ? row[page.period] : ({}) }

  function tokensOf(b) {
    return (b.entrada || 0) + (b.cache_leitura || 0) + (b.cache_escrita || 0) + (b.saida || 0) + (b.raciocinio || 0)
  }

  readonly property var visibleRows: rows.filter(function(r) { return (page.bucket(r).pedidos || 0) > 0 })
  readonly property real maxTokens: {
    var m = 1
    for (var i = 0; i < visibleRows.length; i++) m = Math.max(m, tokensOf(bucket(visibleRows[i])))
    return m
  }
  readonly property var totals: {
    var sum = { tokens: 0, pedidos: 0, custo: 0, custoConhecido: false }
    for (var i = 0; i < visibleRows.length; i++) {
      var b = bucket(visibleRows[i])
      sum.tokens += tokensOf(b)
      sum.pedidos += b.pedidos || 0
      if (b.custo_conhecido) { sum.custo += b.custo || 0; sum.custoConhecido = true }
    }
    return sum
  }

  function short(n) {
    if (n >= 1000000) return t("usage.m").arg(Commons.I18n.formatNumber(n / 1000000, 1))
    if (n >= 1000) return t("usage.k").arg(Commons.I18n.formatNumber(n / 1000, 1))
    return Commons.I18n.formatNumber(n)
  }

  // "2026-11-29" no formato de data do idioma do sistema.
  function sinceText() {
    var raw = page.omarvox && page.omarvox.usage ? String(page.omarvox.usage.desde || "") : ""
    var parts = raw.split("-")
    if (parts.length !== 3) return raw
    var date = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]))
    return date.toLocaleDateString(Qt.locale(Commons.I18n.formatLocale), Locale.ShortFormat)
  }

  function money(v) {
    return t("usage.cost").arg(Commons.I18n.formatNumber(v, v < 0.1 ? 4 : 2))
  }

  function requests(n) {
    return page.catalog ? page.catalog.tn("usage.requests", n).arg(Commons.I18n.formatNumber(n)) : String(n)
  }

  spacing: Style.space(10)

  // Header: back, title and the today/total switch.
  Item {
    width: page.width
    height: Math.max(backButton.implicitHeight, periodRow.implicitHeight)

    Button {
      id: backButton
      anchors.left: parent.left
      anchors.verticalCenter: parent.verticalCenter
      fontFamily: page.fontFamily
      iconText: "󰁍"
      text: page.t("usage.title")
      fontSize: Style.font.subtitle
      horizontalPadding: Style.space(6)
      onClicked: page.back()
    }

    Row {
      id: periodRow
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      spacing: Style.space(4)

      Button {
        bordered: true
        selected: page.period === "hoje"
        fontFamily: page.fontFamily
        fontSize: Style.font.caption
        text: page.t("usage.today")
        horizontalPadding: Style.space(8)
        verticalPadding: Style.space(3)
        onClicked: page.period = "hoje"
      }
      Button {
        bordered: true
        selected: page.period === "total"
        fontFamily: page.fontFamily
        fontSize: Style.font.caption
        text: page.t("usage.total")
        horizontalPadding: Style.space(8)
        verticalPadding: Style.space(3)
        onClicked: page.period = "total"
      }
    }
  }

  // Grand total: the big number.
  Column {
    width: page.width
    spacing: Style.space(2)
    visible: page.visibleRows.length > 0

    Text {
      textFormat: Text.PlainText
      text: page.t("usage.tokens").arg(page.short(page.totals.tokens))
      color: Commons.Color.popups.text
      font.family: page.fontFamily
      font.pixelSize: Style.font.title
      font.bold: true
    }
    Text {
      textFormat: Text.PlainText
      text: page.t("usage.all") + " · " + page.requests(page.totals.pedidos)
        + (page.totals.custoConhecido ? " · " + page.money(page.totals.custo) : "")
      color: Util.alpha(Commons.Color.popups.text, 0.6)
      font.family: page.fontFamily
      font.pixelSize: Style.font.caption
    }
  }

  PanelSeparator { visible: page.visibleRows.length > 0 }

  Text {
    visible: page.visibleRows.length === 0
    width: page.width
    textFormat: Text.PlainText
    text: page.t("usage.empty")
    color: Util.alpha(Commons.Color.popups.text, 0.6)
    font.family: page.fontFamily
    font.pixelSize: Style.font.body
    wrapMode: Text.Wrap
  }

  // One block per provider and model.
  Column {
    width: page.width
    spacing: Style.space(12)

    Repeater {
      model: page.visibleRows
      delegate: Column {
        id: row
        required property var modelData
        readonly property var b: page.bucket(modelData)
        width: page.width
        spacing: Style.space(4)

        Item {
          width: row.width
          height: nameText.implicitHeight

          Text {
            id: nameText
            anchors.left: parent.left
            anchors.right: amount.left
            anchors.rightMargin: Style.space(8)
            textFormat: Text.PlainText
            text: String(row.modelData.nome) + " · " + String(row.modelData.modelo)
            color: Commons.Color.popups.text
            font.family: page.fontFamily
            font.pixelSize: Style.font.body
            font.bold: true
            elide: Text.ElideRight
          }
          Text {
            id: amount
            anchors.right: parent.right
            textFormat: Text.PlainText
            text: page.short(page.tokensOf(row.b))
            color: Commons.Color.popups.text
            font.family: page.fontFamily
            font.pixelSize: Style.font.body
          }
        }

        // Share of the period's biggest spender.
        Rectangle {
          width: row.width
          height: Style.space(4)
          radius: height / 2
          color: Util.alpha(Commons.Color.popups.text, 0.1)

          Rectangle {
            anchors.left: parent.left
            height: parent.height
            radius: parent.radius
            width: Math.max(parent.height, parent.width * page.tokensOf(row.b) / page.maxTokens)
            color: Commons.Color.accent
            Behavior on width { NumberAnimation { duration: Style.duration(180); easing.type: Easing.OutCubic } }
          }
        }

        Text {
          width: row.width
          textFormat: Text.PlainText
          text: page.t("usage.detail")
              .arg(page.short((row.b.entrada || 0)))
              .arg(page.short((row.b.saida || 0) + (row.b.raciocinio || 0)))
              .arg(page.short((row.b.cache_leitura || 0) + (row.b.cache_escrita || 0)))
            + " · " + page.requests(row.b.pedidos || 0)
            + " · " + (row.b.custo_conhecido ? page.money(row.b.custo || 0) : page.t("usage.noCost"))
          color: Util.alpha(Commons.Color.popups.text, 0.55)
          font.family: page.fontFamily
          font.pixelSize: Style.font.caption
          wrapMode: Text.Wrap
        }
      }
    }
  }

  PanelSeparator {}

  Item {
    width: page.width
    height: resetButton.implicitHeight

    Text {
      anchors.left: parent.left
      anchors.verticalCenter: parent.verticalCenter
      textFormat: Text.PlainText
      text: page.t("usage.since").arg(page.sinceText())
      color: Util.alpha(Commons.Color.popups.text, 0.5)
      font.family: page.fontFamily
      font.pixelSize: Style.font.caption
    }

    Button {
      id: resetButton
      anchors.right: parent.right
      fontFamily: page.fontFamily
      fontSize: Style.font.caption
      iconText: "󰱢"
      iconSize: Style.font.body
      text: page.t("usage.reset")
      horizontalPadding: Style.space(6)
      verticalPadding: Style.space(3)
      onClicked: page.omarvox.run(["consumo", "zerar"])
    }
  }
}
