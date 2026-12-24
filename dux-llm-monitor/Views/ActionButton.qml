import QtQuick
import qs.Common

Rectangle {
    id: root
    property string text: ""
    signal clicked()
    implicitWidth: Math.max(80, label.implicitWidth + Theme.spacingS * 2)
    implicitHeight: 32
    radius: Theme.spacingS
    readonly property color fillColor: mouse.containsMouse && enabled ? Theme.primaryContainer : Theme.surfaceVariant
    color: Qt.rgba(fillColor.r, fillColor.g, fillColor.b, 1)
    border.width: activeFocus ? 2 : 0
    border.color: Theme.primary
    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: text
    Accessible.onPressAction: clicked()
    Keys.onSpacePressed: if (enabled) clicked()
    Keys.onReturnPressed: if (enabled) clicked()
    Text {
        id: label
        anchors.centerIn: parent
        text: root.text
        opacity: root.enabled ? 1 : 0.6
        color: Theme.surfaceText
        font.pixelSize: Theme.fontSizeSmall
        textFormat: Text.PlainText
    }
    MouseArea { id: mouse; anchors.fill: parent; hoverEnabled: true; onClicked: root.clicked() }
}
