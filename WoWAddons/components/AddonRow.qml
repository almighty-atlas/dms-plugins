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
    property bool showChangelog: false
    readonly property bool pending: !!backend.pending[addon.id]
    readonly property bool hasSource: addon.managed && addon.provider !== "url"
    readonly property bool prerelease: addon.prerelease === null || addon.prerelease === undefined ? backend.globalPrerelease : !!addon.prerelease
    readonly property var changelog: backend.changelogs[addon.id] || null
    readonly property var problems: {
        var p = [];
        if (addon.missingDeps && addon.missingDeps.length)
            p.push("Fehlt: " + addon.missingDeps.join(", "));
        if (addon.incompatible)
            p.push("Nicht für diesen Client");
        else if (addon.outdated)
            p.push("Älter als der Client (Interface " + addon.interface + ")");
        if (addon.missing && addon.missing.length)
            p.push(addon.missing.length + " Ordner fehlen");
        return p;
    }

    signal toggled

    width: parent ? parent.width : 400
    height: content.implicitHeight + Theme.spacingS * 2
    radius: Theme.cornerRadius
    color: hover.hovered || expanded ? Theme.surfaceContainerHighest : Theme.surfaceContainerHigh

    onExpandedChanged: {
        confirmRemove = false;
        showChangelog = false;
    }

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
                        textFormat: Text.PlainText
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
                            text: row.addon.providerLabel + (row.addon.ignored ? " · ignoriert" : "") + (row.addon.managed && row.addon.prerelease !== null && row.addon.prerelease !== undefined ? (row.addon.prerelease ? " · Beta" : " · Stabil") : "")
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
                        if (row.addon.versionUnknown && !row.addon.update)
                            v += " (Release unbekannt)";
                        if (row.addon.update)
                            v += "  →  " + row.addon.update.version;
                        parts.push(v);
                        if (row.addon.author)
                            parts.push(row.addon.author);
                        if (row.addon.folders.length > 1)
                            parts.push(row.addon.folders.length + " Ordner");
                        return parts.join(" · ");
                    }
                }

                Row {
                    visible: row.problems.length > 0
                    width: parent.width
                    spacing: 4

                    DIcon {
                        anchors.verticalCenter: parent.verticalCenter
                        name: "warning"
                        size: 14
                        color: Theme.warning
                    }

                    StyledText {
                        width: parent.width - 18
                        anchors.verticalCenter: parent.verticalCenter
                        elide: Text.ElideRight
                        wrapMode: Text.NoWrap
                        textFormat: Text.PlainText
                        color: Theme.warning
                        font.pixelSize: Theme.fontSizeSmall - 1
                        text: row.problems.join(" · ")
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
                text: {
                    var parts = ["Ordner: " + row.addon.folders.join(", ")];
                    if (row.addon.size)
                        parts.push(row.backend.formatBytes(row.addon.size));
                    if (row.addon.modified)
                        parts.push("geändert " + row.backend.formatDate(row.addon.modified));
                    return parts.join(" · ");
                }
                wrapMode: Text.WordWrap
                maximumLineCount: 3
                elide: Text.ElideRight
                textFormat: Text.PlainText
                color: Theme.surfaceVariantText
                font.pixelSize: Theme.fontSizeSmall - 1
            }

            StyledText {
                visible: row.addon.neededBy && row.addon.neededBy.length > 0
                width: parent.width
                text: "Gebraucht von: " + (row.addon.neededBy || []).join(", ")
                wrapMode: Text.WordWrap
                maximumLineCount: 3
                elide: Text.ElideRight
                textFormat: Text.PlainText
                color: Theme.surfaceVariantText
                font.pixelSize: Theme.fontSizeSmall - 1
            }

            StyledText {
                visible: row.addon.outdated || row.addon.incompatible
                width: parent.width
                wrapMode: Text.WordWrap
                text: row.addon.incompatible ? "Dieses Addon bringt keine TOC-Datei für diesen Client mit; WoW lädt es hier nicht." : "Die TOC nennt eine ältere Spielversion als der Client (" + row.backend.gameVersion + "). WoW lädt es nur mit „Veraltete Addons laden“."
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
                text: "Aus der CurseForge-App übernommen. Updates über dieses Plugin oder weiter in der App; die Liste zieht automatisch nach."
                color: Theme.surfaceVariantText
                font.pixelSize: Theme.fontSizeSmall - 1
            }

            StyledRect {
                visible: row.showChangelog
                width: parent.width
                height: changelogText.implicitHeight + Theme.spacingS * 2
                radius: Theme.cornerRadius
                color: Theme.surfaceContainer

                StyledText {
                    id: changelogText

                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: Theme.spacingS
                    wrapMode: Text.WordWrap
                    maximumLineCount: 30
                    elide: Text.ElideRight
                    textFormat: Text.PlainText
                    color: row.changelog && row.changelog.error ? Theme.error : Theme.surfaceText
                    font.pixelSize: Theme.fontSizeSmall - 1
                    text: {
                        var c = row.changelog;
                        if (!c || c.loading)
                            return "Lade Changelog…";
                        if (c.error)
                            return c.error;
                        return (c.version ? c.version + "\n\n" : "") + c.text;
                    }
                }
            }

            Flow {
                width: parent.width
                spacing: Theme.spacingS
                bottomPadding: Theme.spacingXS

                DButton {
                    visible: row.hasSource
                    text: row.addon.update ? "Aktualisieren" : "Neu installieren"
                    iconName: row.addon.update ? "upgrade" : "refresh"
                    variant: row.addon.update ? "filled" : "tonal"
                    enabled: !row.pending
                    onClicked: row.backend.updateAddon(row.addon)
                }

                DButton {
                    visible: row.hasSource
                    text: row.showChangelog ? "Changelog ausblenden" : "Changelog"
                    iconName: "article"
                    variant: "tonal"
                    tooltipText: row.addon.update ? "Änderungen der neuen Version" : "Änderungen der installierten Version"
                    onClicked: {
                        row.showChangelog = !row.showChangelog;
                        if (row.showChangelog)
                            row.backend.loadChangelog(row.addon);
                    }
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
                    visible: row.hasSource
                    text: row.addon.ignored ? "Updates zulassen" : "Updates ignorieren"
                    iconName: row.addon.ignored ? "notifications_active" : "notifications_off"
                    variant: "tonal"
                    enabled: !row.pending
                    onClicked: row.backend.ignoreAddon(row.addon, !row.addon.ignored)
                }

                DButton {
                    visible: row.hasSource
                    text: row.prerelease ? "Nur stabile Versionen" : "Vorabversionen nutzen"
                    iconName: row.prerelease ? "verified" : "science"
                    variant: "tonal"
                    enabled: !row.pending
                    tooltipText: "Gilt nur für dieses Addon"
                    onClicked: row.backend.setChannel(row.addon, row.prerelease ? "stable" : "beta")
                }

                DButton {
                    visible: row.hasSource && row.addon.prerelease !== null && row.addon.prerelease !== undefined
                    text: "Kanal: Standard"
                    iconName: "restart_alt"
                    variant: "text"
                    enabled: !row.pending
                    tooltipText: "Einstellung „Beta-/Alpha-Versionen“ verwenden"
                    onClicked: row.backend.setChannel(row.addon, "default")
                }

                DButton {
                    visible: !!row.addon.url
                    text: "Seite"
                    iconName: "open_in_new"
                    variant: "tonal"
                    onClicked: Qt.openUrlExternally(row.addon.url)
                }

                DButton {
                    text: {
                        if (!row.confirmRemove)
                            return "Entfernen";
                        var n = (row.addon.neededBy || []).length;
                        return n ? "Trotzdem entfernen? (" + n + " Addon(s) brauchen es)" : "Wirklich entfernen?";
                    }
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
