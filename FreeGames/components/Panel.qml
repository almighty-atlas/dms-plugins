pragma ComponentBehavior: Bound

import QtQuick
import qs.Common
import qs.Modules.Plugins
import qs.DCommon.Widgets

PopoutComponent {
    id: panel

    property var backend
    property real availableHeight: 600
    readonly property bool isOpen: parentPopout ? parentPopout.shouldBeVisible : visible
    readonly property var platformNames: ({ all: "Alle", gog: "GOG", epic: "Epic", steam: "Steam" })

    headerText: "Gratis-Spiele"
    detailsText: backend.loaded ? backend.openCount + " offen · " + backend.offers.length + " Angebote" : "Lade…"

    onIsOpenChanged: {
        if (isOpen)
            backend.refresh(false);
    }

    function remaining(validTo) {
        if (!validTo)
            return "ohne Enddatum";
        var hours = Math.max(0, Math.floor((validTo - Date.now() / 1000) / 3600));
        if (hours >= 48)
            return "noch " + Math.floor(hours / 24) + " Tage";
        return hours >= 1 ? "noch " + hours + " Std." : "endet gleich";
    }

    function libraryInfo() {
        var parts = [];
        ["gog", "epic"].forEach(function (p) {
            var info = panel.backend.libraries[p];
            if (!info)
                return;
            parts.push(panel.platformNames[p] + ": " + (info.found ? new Date(info.updatedAt * 1000).toLocaleString(Qt.locale(), Locale.ShortFormat) : "keine Bibliothek gefunden"));
        });
        return parts.length ? "Heroic-Stand · " + parts.join(" · ") : "";
    }

    Item {
        width: parent.width
        height: Math.max(300, panel.availableHeight - panel.headerHeight - panel.detailsHeight - Theme.spacingL * 3)

        Column {
            id: controls

            width: parent.width
            spacing: Theme.spacingS

            Flow {
                width: parent.width
                spacing: Theme.spacingXS

                Repeater {
                    model: ["all", "gog", "epic", "steam"]

                    DButton {
                        required property string modelData

                        text: panel.platformNames[modelData]
                        variant: panel.backend.platform === modelData ? "filled" : "tonal"
                        onClicked: panel.backend.platform = modelData
                    }
                }

                DButton {
                    text: "Nur offene"
                    iconName: panel.backend.onlyOpen ? "check_box" : "check_box_outline_blank"
                    variant: "tonal"
                    onClicked: panel.backend.onlyOpen = !panel.backend.onlyOpen
                }

                DActionButton {
                    iconName: panel.backend.busy ? "hourglass_empty" : "refresh"
                    tooltipText: "Feeds neu laden"
                    onClicked: panel.backend.refresh(true)
                }
            }

            StyledText {
                width: parent.width
                visible: panel.backend.errors.length > 0
                text: panel.backend.errors.join("\n")
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: Theme.error
                font.pixelSize: Theme.fontSizeSmall
            }
        }

        DFlickable {
            anchors.top: controls.bottom
            anchors.topMargin: Theme.spacingS
            anchors.bottom: footer.top
            anchors.bottomMargin: Theme.spacingS
            width: parent.width
            clip: true
            contentHeight: list.implicitHeight

            Column {
                id: list

                width: parent.width
                spacing: Theme.spacingXS

                StyledText {
                    width: parent.width
                    visible: panel.backend.loaded && panel.backend.visibleOffers.length === 0
                    text: "Nichts zu holen."
                    color: Theme.surfaceVariantText
                }

                Repeater {
                    model: panel.backend.visibleOffers

                    Rectangle {
                        id: row

                        required property var modelData

                        width: list.width
                        height: 52
                        radius: Theme.cornerRadius
                        color: Theme.surfaceContainerHigh

                        Column {
                            anchors.left: parent.left
                            anchors.leftMargin: Theme.spacingM
                            anchors.right: actions.left
                            anchors.rightMargin: Theme.spacingS
                            anchors.verticalCenter: parent.verticalCenter
                            opacity: row.modelData.claimed ? 0.6 : 1

                            StyledText {
                                width: parent.width
                                text: row.modelData.title
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                                color: Theme.surfaceText
                            }

                            StyledText {
                                width: parent.width
                                text: panel.platformNames[row.modelData.platform] + " · " + panel.remaining(row.modelData.validTo) + (row.modelData.claimed ? " · abgeholt" + (row.modelData.source === "manual" ? " (manuell)" : "") : "")
                                elide: Text.ElideRight
                                color: Theme.surfaceVariantText
                                font.pixelSize: Theme.fontSizeSmall
                            }
                        }

                        Row {
                            id: actions

                            anchors.right: parent.right
                            anchors.rightMargin: Theme.spacingS
                            anchors.verticalCenter: parent.verticalCenter

                            DActionButton {
                                iconName: row.modelData.claimed ? "check_circle" : "radio_button_unchecked"
                                tooltipText: row.modelData.claimed ? "Als offen markieren" : "Als abgeholt markieren"
                                onClicked: panel.backend.setClaimed(row.modelData.key, !row.modelData.claimed)
                            }

                            DActionButton {
                                visible: row.modelData.url !== ""
                                iconName: "open_in_new"
                                tooltipText: "Im Store öffnen"
                                onClicked: Qt.openUrlExternally(row.modelData.url)
                            }
                        }
                    }
                }
            }
        }

        Column {
            id: footer

            anchors.bottom: parent.bottom
            width: parent.width

            StyledText {
                width: parent.width
                text: panel.libraryInfo()
                wrapMode: Text.WordWrap
                color: Theme.surfaceVariantText
                font.pixelSize: Theme.fontSizeSmall
            }

            StyledText {
                // A link back is required by GamerPower's API terms.
                text: "Daten: LootScraper und GamerPower.com ↗"
                color: Theme.primary
                font.pixelSize: Theme.fontSizeSmall

                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: Qt.openUrlExternally("https://www.gamerpower.com")
                }
            }
        }
    }
}
