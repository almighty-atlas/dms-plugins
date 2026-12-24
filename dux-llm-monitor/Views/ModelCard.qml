import QtQuick
import qs.Common
import "Ui.js" as Ui

Rectangle {
    id: root
    objectName: "modelCard"
    required property var model
    property bool busy: false
    property bool polling: false
    property bool showMemory: true
    property bool highlightActive: true
    property bool compact: false
    property double now: Date.now()
    signal actionRequested(var model, string verb)
    readonly property int padding: compact ? Theme.spacingXS + 2 : Theme.spacingS
    readonly property string detailText: Ui.modelDetail(model, showMemory, now)
    implicitHeight: body.implicitHeight + padding * 2
    height: implicitHeight
    radius: Theme.cornerRadius
    color: Qt.rgba(Theme.surfaceContainerHigh.r, Theme.surfaceContainerHigh.g, Theme.surfaceContainerHigh.b, 1)
    border.width: 1
    border.color: Qt.rgba(Theme.outline.r, Theme.outline.g, Theme.outline.b, 0.22)
    Column {
        id: body
        x: root.padding; y: root.padding
        width: parent.width - root.padding * 2
        spacing: Theme.spacingXS
        Row {
            width: parent.width
            spacing: Theme.spacingS
            Text {
                width: parent.width - (action.visible ? action.width + parent.spacing : 0)
                anchors.verticalCenter: parent.verticalCenter
                text: root.model.displayName
                color: root.highlightActive && root.model.activity === "processing" ? Theme.primary : Theme.surfaceText
                font.pixelSize: Theme.fontSizeMedium
                font.weight: Font.DemiBold
                wrapMode: Text.WrapAnywhere
                textFormat: Text.PlainText
            }
            ActionButton {
                id: action
                objectName: "modelAction"
                anchors.verticalCenter: parent.verticalCenter
                visible: root.model.canLoad || root.model.canUnload
                text: root.busy ? "Läuft …" : root.model.canUnload ? "Entladen" : "Laden"
                enabled: !root.busy && !root.polling
                onClicked: root.actionRequested(root.model, root.model.canUnload ? "unload" : "load")
            }
        }
        Text {
            width: parent.width
            text: root.detailText
            color: Theme.surfaceVariantText
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            font.pixelSize: Theme.fontSizeSmall
        }
    }
}
