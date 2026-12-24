pragma Singleton
import QtQuick
QtObject {
    property bool lightMode: false
    readonly property color surfaceContainer: lightMode ? "#33eeeef2" : "#331e2023"
    readonly property color surfaceContainerHigh: lightMode ? "#44dddde5" : "#44292b2f"
    readonly property color warning: "#ff9800"
    readonly property int spacingXS: 4
    readonly property int spacingS: 8
    readonly property int spacingM: 12
    readonly property int cornerRadius: 12
    readonly property color primary: "#90caf9"
    readonly property color primaryContainer: "#234566"
    readonly property color surfaceVariant: "#303030"
    readonly property color surfaceText: "#ffffff"
    readonly property color surfaceVariantText: "#cccccc"
    readonly property color outline: "#999999"
    readonly property color error: "#ff8888"
    readonly property int fontSizeSmall: 12
    readonly property int fontSizeMedium: 14
    readonly property int fontSizeLarge: 20
}
