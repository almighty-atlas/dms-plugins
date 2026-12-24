import QtQuick
import qs.Common
Rectangle {
    id: root
    property alias text: input.text
    property string label: ""
    implicitHeight: 58
    color: Theme.surfaceVariant
    radius: 8
    border.color: input.activeFocus ? Theme.primary : Theme.outline
    border.width: 1
    Text { x: 10; y: 4; text: root.label; color: Theme.surfaceVariantText; font.pixelSize: Theme.fontSizeSmall; textFormat: Text.PlainText }
    TextInput {
        id: input
        x: 10; y: 25; width: parent.width - 20; height: 28
        color: Theme.surfaceText
        font.pixelSize: Theme.fontSizeMedium
        clip: true
        selectByMouse: true
        Accessible.name: root.label
    }
}
