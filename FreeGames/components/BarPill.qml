pragma ComponentBehavior: Bound

import QtQuick
import qs.Common
import qs.DCommon.Widgets

Item {
    id: pill

    property bool vertical: false
    property real thickness: 30
    property int open: 0

    implicitWidth: vertical ? thickness : content.implicitWidth + 8
    implicitHeight: vertical ? content.implicitHeight + 8 : thickness

    Grid {
        id: content

        anchors.centerIn: parent
        columns: pill.vertical ? 1 : 2
        spacing: 4
        horizontalItemAlignment: Grid.AlignHCenter
        verticalItemAlignment: Grid.AlignVCenter

        DIcon {
            name: "redeem"
            size: Theme.iconSize - 4
            color: pill.open > 0 ? Theme.primary : Theme.surfaceText
        }

        StyledText {
            visible: pill.open > 0
            text: pill.open
            color: Theme.primary
            font.pixelSize: Theme.fontSizeSmall
            font.weight: Font.Bold
        }
    }
}
