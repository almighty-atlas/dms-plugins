import QtQuick
import qs.Common

Rectangle {
    id: root
    property string text: ""
    signal clicked()
    implicitWidth: Math.max(80, label.implicitWidth + 24)
    implicitHeight: 36
    radius: 8
    color: mouse.containsMouse && enabled ? Theme.primaryContainer : Theme.surfaceVariant
    opacity: enabled ? 1 : 0.5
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
        color: Theme.surfaceText
        font.pixelSize: Theme.fontSizeSmall
        textFormat: Text.PlainText
    }
    MouseArea { id: mouse; anchors.fill: parent; hoverEnabled: true; onClicked: root.clicked() }
}
