pragma ComponentBehavior: Bound

import QtQuick
import qs.Common
import qs.DCommon.Widgets

Item {
    id: pill

    property bool vertical: false
    property real thickness: 30
    property int updates: 0
    property bool busy: false

    implicitWidth: vertical ? thickness : row.implicitWidth + 8
    implicitHeight: vertical ? col.implicitHeight + 8 : thickness

    Row {
        id: row

        visible: !pill.vertical
        anchors.centerIn: parent
        spacing: 4

        DIcon {
            anchors.verticalCenter: parent.verticalCenter
            name: pill.busy ? "downloading" : "extension"
            size: Theme.iconSize - 4
            color: pill.updates > 0 ? Theme.primary : Theme.surfaceText
        }

        StyledText {
            anchors.verticalCenter: parent.verticalCenter
            visible: pill.updates > 0
            text: pill.updates
            color: Theme.primary
            font.pixelSize: Theme.fontSizeSmall
            font.weight: Font.Bold
        }
    }

    Column {
        id: col

        visible: pill.vertical
        anchors.centerIn: parent
        spacing: 2

        DIcon {
            anchors.horizontalCenter: parent.horizontalCenter
            name: pill.busy ? "downloading" : "extension"
            size: Theme.iconSize - 4
            color: pill.updates > 0 ? Theme.primary : Theme.surfaceText
        }

        StyledText {
            anchors.horizontalCenter: parent.horizontalCenter
            visible: pill.updates > 0
            text: pill.updates
            color: Theme.primary
            font.pixelSize: Theme.fontSizeSmall
            font.weight: Font.Bold
        }
    }
}
