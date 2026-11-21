pragma ComponentBehavior: Bound

import QtQuick
import qs.Common
import qs.DCommon.Widgets

// One search/discover result with its install button.
StyledRect {
    id: row

    required property var result
    property var backend
    readonly property bool pending: !!backend.pending[result.id]

    width: parent ? parent.width : 400
    height: Math.max(body.implicitHeight, 48) + Theme.spacingS * 2
    radius: Theme.cornerRadius
    color: hover.hovered ? Theme.surfaceContainerHighest : Theme.surfaceContainerHigh

    HoverHandler {
        id: hover
    }

    function formatCount(n) {
        if (!n)
            return "";
        if (n >= 1000000)
            return (n / 1000000).toFixed(1).replace(".0", "") + " Mio.";
        if (n >= 1000)
            return Math.round(n / 1000) + "k";
        return String(n);
    }

    StyledRect {
        id: thumb

        anchors.left: parent.left
        anchors.leftMargin: Theme.spacingS
        anchors.top: parent.top
        anchors.topMargin: Theme.spacingS
        width: 40
        height: 40
        radius: Theme.cornerRadius
        color: Theme.surfaceContainerHighest
        clip: true

        Image {
            id: img

            anchors.fill: parent
            source: row.result.thumbnail || ""
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
            cache: true
            sourceSize.width: 80
            sourceSize.height: 80
            visible: status === Image.Ready
        }

        DIcon {
            anchors.centerIn: parent
            visible: img.status !== Image.Ready
            name: "extension"
            size: 22
            color: Theme.surfaceVariantText
        }
    }

    Column {
        id: body

        anchors.left: thumb.right
        anchors.leftMargin: Theme.spacingM
        anchors.right: actions.left
        anchors.rightMargin: Theme.spacingS
        anchors.top: parent.top
        anchors.topMargin: Theme.spacingS
        spacing: 2

        StyledText {
            width: parent.width
            text: row.result.name
            elide: Text.ElideRight
            wrapMode: Text.NoWrap
            textFormat: Text.PlainText
            color: Theme.surfaceText
            font.pixelSize: Theme.fontSizeMedium
            font.weight: Font.Medium
        }

        StyledText {
            width: parent.width
            elide: Text.ElideRight
            wrapMode: Text.NoWrap
            textFormat: Text.PlainText
            color: Theme.surfaceVariantText
            font.pixelSize: Theme.fontSizeSmall
            text: {
                var parts = [];
                if (row.result.version)
                    parts.push(row.result.version);
                if (row.result.author)
                    parts.push(row.result.author);
                var c = row.formatCount(row.result.downloads);
                if (c)
                    parts.push(c + " Downloads");
                return parts.join(" · ");
            }
        }

        StyledText {
            visible: !!row.result.summary
            width: parent.width
            text: row.result.summary
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            elide: Text.ElideRight
            textFormat: Text.PlainText
            color: Theme.surfaceVariantText
            font.pixelSize: Theme.fontSizeSmall - 1
        }
    }

    Row {
        id: actions

        anchors.right: parent.right
        anchors.rightMargin: Theme.spacingS
        anchors.verticalCenter: parent.verticalCenter
        spacing: 2

        DActionButton {
            visible: !!row.result.url
            iconName: "open_in_new"
            tooltipText: "Seite öffnen"
            onClicked: Qt.openUrlExternally(row.result.url)
        }

        DSpinner {
            visible: row.pending
            size: 22
            anchors.verticalCenter: parent.verticalCenter
        }

        DButton {
            visible: !row.pending
            text: row.result.installed ? "Installiert" : row.result.folderPresent ? "Übernehmen" : "Installieren"
            iconName: row.result.installed ? "check" : "download"
            variant: row.result.installed ? "tonal" : "filled"
            tooltipText: row.result.installed ? "Erneut installieren" : row.result.folderPresent ? "Ordner existiert schon (von Hand installiert); wird ersetzt und gesichert" : ""
            onClicked: row.backend.installResult(row.result)
        }
    }
}
