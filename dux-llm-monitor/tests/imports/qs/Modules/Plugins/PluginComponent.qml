import QtQuick
Item {
    property string pluginId: ""
    property var pluginService: null
    property var pluginData: ({})
    property var parentScreen: null
    property int iconSize: 20
    property real barThickness: 48
    property int textSize: 14
    property real popoutWidth: 400
    property real popoutHeight: 0
    property Component horizontalBarPill
    property Component verticalBarPill
    property Component popoutContent
    Loader { sourceComponent: parent.horizontalBarPill }
    Loader { sourceComponent: parent.verticalBarPill }
    Loader { sourceComponent: parent.popoutContent }
}
