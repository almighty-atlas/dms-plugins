pragma ComponentBehavior: Bound

import QtQuick
import qs.Common
import qs.DCommon.Widgets

// One entry of "Meine Addons"; click to expand the actions.
StyledRect {
    id: row

    required property var addon
    property var backend
    property bool expanded: false
    property bool confirmRemove: false
    readonly property bool pending: !!backend.pending[addon.id]

    signal toggled

    width: parent ? parent.width : 400
    height: content.implicitHeight + Theme.spacingS * 2
    radius: Theme.cornerRadius
    color: hover.hovered || expanded ? Theme.surfaceContainerHighest : Theme.surfaceContainerHigh

    onExpandedChanged: confirmRemove = false

    HoverHandler {
        id: hover
    }

    Column {
        id: content

        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Theme.spacingS
        anchors.leftMargin: Theme.spacingM
        spacing: Theme.spacingXS

        Item {
            width: parent.width
            height: Math.max(titleCol.implicitHeight, actionBox.height)

            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.PointingHandCursor
                onClicked: row.toggled()
            }

            Column {
                id: titleCol

                anchors.left: parent.left
                anchors.right: actionBox.left
                anchors.rightMargin: Theme.spacingS
                anchors.verticalCenter: parent.verticalCenter
                spacing: 2

                Row {
                    width: parent.width
                    spacing: Theme.spacingS

                    StyledText {
                        id: nameText

                        width: Math.min(implicitWidth, parent.width - chip.width - Theme.spacingS)
                        text: row.addon.name
                        elide: Text.ElideRight
                        wrapMode: Text.NoWrap
                        color: Theme.surfaceText
                        font.pixelSize: Theme.fontSizeMedium
                        font.weight: Font.Medium
                    }

                    StyledRect {
                        id: chip

                        anchors.verticalCenter: nameText.verticalCenter
                        width: chipText.implicitWidth + 12
                        height: chipText.implicitHeight + 4
                        radius: height / 2
                        color: row.addon.managed ? Theme.primaryContainer : Theme.surfaceContainerHighest

                        StyledText {
                            id: chipText

                            anchors.centerIn: parent
                            text: row.addon.providerLabel + (row.addon.ignored ? " · ignoriert" : "")
                            wrapMode: Text.NoWrap
                            color: Theme.surfaceText
                            font.pixelSize: Theme.fontSizeSmall - 1
                        }
                    }
                }

                StyledText {
                    width: parent.width
                    elide: Text.ElideRight
                    wrapMode: Text.NoWrap
                    color: Theme.surfaceVariantText
                    font.pixelSize: Theme.fontSizeSmall
                    textFormat: Text.PlainText
                    text: {
                        var parts = [];
                        var v = row.addon.version || "?";
                        if (row.addon.update)
                            v += "  →  " + row.addon.update.version;
                        parts.push(v);
                        if (row.addon.author)
                            parts.push(row.addon.author);
                        if (row.addon.folders.length > 1)
                            parts.push(row.addon.folders.length + " Ordner");
                        if (row.addon.missing && row.addon.missing.length)
                            parts.push(row.addon.missing.length + " fehlen");
                        return parts.join(" · ");
                    }
                }
            }

            Row {
                id: actionBox

                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: 2

                DSpinner {
                    visible: row.pending
                    size: 22
                    anchors.verticalCenter: parent.verticalCenter
                }

                DActionButton {
                    visible: !row.pending && !!row.addon.update
                    iconName: "upgrade"
                    iconColor: Theme.primary
                    tooltipText: "Aktualisieren"
                    onClicked: row.backend.updateAddon(row.addon)
                }

                DIcon {
                    anchors.verticalCenter: parent.verticalCenter
                    name: row.expanded ? "expand_less" : "expand_more"
                    size: Theme.iconSize - 4
                    color: Theme.surfaceVariantText
                }
            }
        }

        Column {
            visible: row.expanded
            width: parent.width
            spacing: Theme.spacingS

            StyledText {
                visible: !!row.addon.notes
                width: parent.width
                text: row.addon.notes
                wrapMode: Text.WordWrap
                maximumLineCount: 4
                elide: Text.ElideRight
                textFormat: Text.PlainText
                color: Theme.surfaceVariantText
                font.pixelSize: Theme.fontSizeSmall
            }

            StyledText {
                width: parent.width
                text: "Ordner: " + row.addon.folders.join(", ")
                wrapMode: Text.WordWrap
                maximumLineCount: 3
                elide: Text.ElideRight
                textFormat: Text.PlainText
                color: Theme.surfaceVariantText
                font.pixelSize: Theme.fontSizeSmall - 1
            }

            StyledText {
                visible: !row.addon.managed
                width: parent.width
                wrapMode: Text.WordWrap
                text: "Von Hand installiert. „Erkennen“ sucht die passende Quelle, oder über „Addons holen“ neu installieren."
                color: Theme.surfaceVariantText
                font.pixelSize: Theme.fontSizeSmall - 1
            }

            StyledText {
                visible: row.addon.source === "cfapp"
                width: parent.width
                wrapMode: Text.WordWrap
                text: "Aus der CurseForge-App übernommen. Update-Prüfung braucht einen eigenen CurseForge-API-Key (Einstellungen); ohne Key weiter in der App aktualisieren, die Liste zieht automatisch nach."
                color: Theme.surfaceVariantText
                font.pixelSize: Theme.fontSizeSmall - 1
            }

            Flow {
                width: parent.width
                spacing: Theme.spacingS
                bottomPadding: Theme.spacingXS

                DButton {
                    visible: row.addon.managed && row.addon.provider !== "url"
                    text: row.addon.update ? "Aktualisieren" : "Neu installieren"
                    iconName: row.addon.update ? "upgrade" : "refresh"
                    variant: row.addon.update ? "filled" : "tonal"
                    enabled: !row.pending
                    onClicked: row.backend.updateAddon(row.addon)
                }

                DButton {
                    visible: row.addon.managed && row.addon.hasBackup
                    text: "Zurückrollen"
                    iconName: "history"
                    variant: "tonal"
                    enabled: !row.pending
                    onClicked: row.backend.rollbackAddon(row.addon)
                }

                DButton {
                    visible: row.addon.managed && row.addon.provider !== "url"
                    text: row.addon.ignored ? "Updates zulassen" : "Updates ignorieren"
                    iconName: row.addon.ignored ? "notifications_active" : "notifications_off"
                    variant: "tonal"
                    enabled: !row.pending
                    onClicked: row.backend.ignoreAddon(row.addon, !row.addon.ignored)
                }

                DButton {
                    visible: !!row.addon.url
                    text: "Seite"
                    iconName: "open_in_new"
                    variant: "tonal"
                    onClicked: Qt.openUrlExternally(row.addon.url)
                }

                DButton {
                    text: row.confirmRemove ? "Wirklich entfernen?" : "Entfernen"
                    iconName: "delete"
                    variant: row.confirmRemove ? "filled" : "tonal"
                    danger: true
                    enabled: !row.pending
                    onClicked: {
                        if (!row.confirmRemove) {
                            row.confirmRemove = true;
                            return;
                        }
                        row.confirmRemove = false;
                        row.backend.removeAddon(row.addon);
                    }
                }
            }
        }
    }
}
