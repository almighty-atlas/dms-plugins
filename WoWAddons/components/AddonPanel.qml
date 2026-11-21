pragma ComponentBehavior: Bound

import QtQuick
import qs.Common
import qs.Modules.Plugins
import qs.DCommon.Widgets

PopoutComponent {
    id: panel

    property var backend
    property real availableHeight: 700
    property int tab: 0
    property string filterMode: "all"
    property string expandedId: ""
    property string provider: "hub"
    property string discoverList: "popular"
    readonly property bool isOpen: parentPopout ? parentPopout.shouldBeVisible : visible

    readonly property var filteredAddons: {
        var q = filterField.text.trim().toLowerCase();
        var mode = filterMode;
        return backend.addons.filter(function (a) {
            if (mode === "updates" && !a.update)
                return false;
            if (mode === "managed" && !a.managed)
                return false;
            if (mode === "manual" && a.managed)
                return false;
            if (!q)
                return true;
            return a.name.toLowerCase().indexOf(q) >= 0 || (a.author || "").toLowerCase().indexOf(q) >= 0 || a.folders.join(" ").toLowerCase().indexOf(q) >= 0;
        });
    }

    headerText: "WoW Addons"
    detailsText: backend.selected ? backend.counts.total + " Addons · " + backend.counts.managed + " verwaltet · " + backend.counts.folders + " Ordner" : ""

    function runDiscover() {
        var q = searchField.text.trim();
        if (q)
            backend.search(provider, q, "");
        else if (provider === "tukui")
            backend.search(provider, "", "");
        else
            backend.search(provider, "", discoverList);
    }

    onIsOpenChanged: {
        if (isOpen) {
            if (!backend.installationsLoaded)
                backend.loadInstallations(false);
            else if (backend.selectedId)
                backend.refresh(false, false);
        }
    }

    onTabChanged: {
        if (tab === 1 && backend.results.length === 0 && !backend.searching)
            runDiscover();
    }

    Connections {
        target: panel.backend

        function onSelectedIdChanged() {
            if (panel.tab === 1)
                panel.runDiscover();
        }
    }

    Item {
        id: body

        width: parent.width
        height: Math.max(300, panel.availableHeight - panel.headerHeight - panel.detailsHeight - Theme.spacingL * 3)

        // --- installation picker
        Row {
            id: instRow

            width: parent.width
            spacing: Theme.spacingS

            DDropdown {
                id: instPicker

                width: parent.width - rescanBtn.width - parent.spacing
                dropdownWidth: width
                text: ""
                description: ""
                emptyText: panel.backend.installationsLoaded ? "Keine WoW-Installation gefunden" : "Suche…"
                options: panel.backend.installations.map(function (i) {
                    return i.label + (i.updates ? "  (" + i.updates + " Updates)" : "");
                })
                optionValues: panel.backend.installations.map(function (i) {
                    return i.id;
                })
                currentValue: panel.backend.selectedId
                onValueChanged: value => panel.backend.select(value, false)
            }

            DActionButton {
                id: rescanBtn

                anchors.verticalCenter: parent.verticalCenter
                iconName: "travel_explore"
                tooltipText: "Neu nach WoW-Installationen suchen"
                onClicked: panel.backend.loadInstallations(true)
            }
        }

        DTabBar {
            id: tabs

            anchors.top: instRow.bottom
            anchors.topMargin: Theme.spacingS
            width: parent.width
            currentIndex: panel.tab
            model: [
                {
                    text: panel.backend.counts.updates ? "Meine Addons (" + panel.backend.counts.updates + ")" : "Meine Addons",
                    icon: "inventory_2"
                },
                {
                    text: "Addons holen",
                    icon: "download"
                }
            ]
            onTabClicked: index => panel.tab = index
        }

        // --- status line
        StyledRect {
            id: status

            readonly property string text: panel.backend.error || panel.backend.busyText || panel.backend.message || (panel.backend.warnings.length ? panel.backend.warnings[0] : "")

            anchors.bottom: parent.bottom
            width: parent.width
            height: visible ? statusRow.implicitHeight + Theme.spacingS * 2 : 0
            visible: text !== ""
            radius: Theme.cornerRadius
            color: panel.backend.error ? Qt.rgba(Theme.error.r, Theme.error.g, Theme.error.b, 0.15) : Theme.surfaceContainerHigh

            Row {
                id: statusRow

                anchors.left: parent.left
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                anchors.leftMargin: Theme.spacingM
                anchors.rightMargin: Theme.spacingS
                spacing: Theme.spacingS

                DSpinner {
                    visible: panel.backend.busy && !panel.backend.error
                    size: 18
                    anchors.verticalCenter: parent.verticalCenter
                }

                DIcon {
                    visible: !panel.backend.busy || !!panel.backend.error
                    anchors.verticalCenter: parent.verticalCenter
                    name: panel.backend.error ? "error" : panel.backend.message ? "check_circle" : "info"
                    size: 18
                    color: panel.backend.error ? Theme.error : Theme.primary
                }

                StyledText {
                    width: parent.width - 18 - closeStatus.width - Theme.spacingS * 2
                    anchors.verticalCenter: parent.verticalCenter
                    text: status.text + (panel.backend.warnings.length > 1 && !panel.backend.error ? "  (+" + (panel.backend.warnings.length - 1) + " Hinweise)" : "")
                    wrapMode: Text.WordWrap
                    maximumLineCount: 3
                    elide: Text.ElideRight
                    textFormat: Text.PlainText
                    color: Theme.surfaceText
                    font.pixelSize: Theme.fontSizeSmall
                }

                DActionButton {
                    id: closeStatus

                    anchors.verticalCenter: parent.verticalCenter
                    iconName: "close"
                    buttonSize: 24
                    iconSize: 16
                    onClicked: panel.backend.clearMessages()
                }
            }
        }

        // --- tab 0: my addons
        Item {
            id: mine

            visible: panel.tab === 0
            anchors.top: tabs.bottom
            anchors.topMargin: Theme.spacingS
            anchors.bottom: status.top
            anchors.bottomMargin: status.visible ? Theme.spacingS : 0
            width: parent.width

            Row {
                id: mineTools

                width: parent.width
                spacing: Theme.spacingS

                DTextField {
                    id: filterField

                    width: parent.width - checkBtn.width - updAllBtn.width - parent.spacing * 2
                    placeholderText: "Filtern nach Name, Autor, Ordner"
                    leftIconName: "filter_list"
                    showClearButton: true
                }

                DButton {
                    id: checkBtn

                    anchors.verticalCenter: parent.verticalCenter
                    text: "Prüfen"
                    iconName: "sync"
                    variant: "tonal"
                    enabled: !!panel.backend.selectedId && !panel.backend.busy
                    tooltipText: "Nach Updates suchen"
                    onClicked: panel.backend.refresh(false, true)
                }

                DButton {
                    id: updAllBtn

                    anchors.verticalCenter: parent.verticalCenter
                    text: "Alle"
                    iconName: "upgrade"
                    enabled: panel.backend.counts.updates > 0 && !panel.backend.pending["__all__"]
                    tooltipText: "Alle Updates installieren"
                    onClicked: panel.backend.updateAll()
                }
            }

            Row {
                id: chips

                anchors.top: mineTools.bottom
                anchors.topMargin: Theme.spacingS
                width: parent.width
                spacing: Theme.spacingXS

                Repeater {
                    model: [
                        {
                            key: "all",
                            label: "Alle"
                        },
                        {
                            key: "updates",
                            label: "Updates"
                        },
                        {
                            key: "managed",
                            label: "Verwaltet"
                        },
                        {
                            key: "manual",
                            label: "Manuell"
                        }
                    ]

                    delegate: StyledRect {
                        required property var modelData
                        readonly property bool active: panel.filterMode === modelData.key

                        width: chipLabel.implicitWidth + 20
                        height: 28
                        radius: 14
                        color: active ? Theme.primaryContainer : chipHover.hovered ? Theme.surfaceContainerHighest : Theme.surfaceContainerHigh

                        HoverHandler {
                            id: chipHover
                        }

                        StyledText {
                            id: chipLabel

                            anchors.centerIn: parent
                            text: parent.modelData.label
                            color: Theme.surfaceText
                            font.pixelSize: Theme.fontSizeSmall
                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: panel.filterMode = parent.modelData.key
                        }
                    }
                }

                Item {
                    width: Math.max(0, chips.width - x - matchBtn.width)
                    height: 1
                }

                DButton {
                    id: matchBtn

                    text: "Erkennen"
                    iconName: "manage_search"
                    variant: "text"
                    buttonHeight: 28
                    enabled: !!panel.backend.selectedId && !panel.backend.busy
                    tooltipText: "Von Hand installierte Addons per Fingerprint/TOC einer Quelle zuordnen"
                    onClicked: panel.backend.refresh(true, true)
                }
            }

            ListView {
                id: mineList

                anchors.top: chips.bottom
                anchors.topMargin: Theme.spacingS
                anchors.bottom: parent.bottom
                width: parent.width
                clip: true
                spacing: Theme.spacingXS
                boundsBehavior: Flickable.StopAtBounds
                model: panel.filteredAddons

                delegate: AddonRow {
                    required property var modelData
                    required property int index

                    width: mineList.width
                    addon: modelData
                    backend: panel.backend
                    expanded: panel.expandedId === modelData.id
                    onToggled: {
                        panel.expandedId = panel.expandedId === modelData.id ? "" : modelData.id;
                        if (panel.expandedId)
                            Qt.callLater(mineList.positionViewAtIndex, index, ListView.Contain);
                    }
                }
            }

            StyledText {
                anchors.centerIn: mineList
                width: mineList.width - Theme.spacingL * 2
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                visible: mineList.count === 0
                color: Theme.surfaceVariantText
                text: {
                    if (!panel.backend.installationsLoaded)
                        return "Lade…";
                    if (!panel.backend.selectedId)
                        return "Keine WoW-Installation gefunden.\nPfad in den Plugin-Einstellungen eintragen oder 🔍 oben rechts für eine neue Suche.";
                    if (!panel.backend.listLoaded)
                        return "Lese Addons…";
                    if (panel.backend.addons.length === 0)
                        return "Noch keine Addons installiert. Unter „Addons holen“ suchen.";
                    return "Keine Treffer für diesen Filter.";
                }
            }
        }

        // --- tab 1: get addons
        Item {
            id: discover

            visible: panel.tab === 1
            anchors.top: tabs.bottom
            anchors.topMargin: Theme.spacingS
            anchors.bottom: status.top
            anchors.bottomMargin: status.visible ? Theme.spacingS : 0
            width: parent.width

            Row {
                id: searchRow

                width: parent.width
                spacing: Theme.spacingS

                DDropdown {
                    id: providerPicker

                    width: 150
                    dropdownWidth: 150
                    text: ""
                    description: ""
                    options: ["WowUp Hub", "CurseForge", "TukUI"]
                    optionValues: ["hub", "curseforge", "tukui"]
                    currentValue: panel.provider
                    onValueChanged: value => {
                        panel.provider = value;
                        panel.runDiscover();
                    }
                }

                DTextField {
                    id: searchField

                    width: parent.width - providerPicker.width - parent.spacing
                    placeholderText: "Addon suchen…"
                    leftIconName: "search"
                    showClearButton: true
                    onAccepted: panel.runDiscover()
                    onTextEdited: searchDebounce.restart()
                    onCleared: panel.runDiscover()
                }

                Timer {
                    id: searchDebounce

                    interval: 600
                    onTriggered: if (searchField.text.trim().length !== 1)
                        panel.runDiscover()
                }
            }

            Row {
                id: listChips

                anchors.top: searchRow.bottom
                anchors.topMargin: Theme.spacingS
                width: parent.width
                spacing: Theme.spacingXS
                visible: searchField.text.trim() === "" && panel.provider !== "tukui"
                height: visible ? 28 : 0

                Repeater {
                    model: [
                        {
                            key: "popular",
                            label: "Beliebt"
                        },
                        {
                            key: "latest",
                            label: "Neu aktualisiert"
                        }
                    ]

                    delegate: StyledRect {
                        required property var modelData
                        readonly property bool active: panel.discoverList === modelData.key

                        width: lChipLabel.implicitWidth + 20
                        height: 28
                        radius: 14
                        color: active ? Theme.primaryContainer : lChipHover.hovered ? Theme.surfaceContainerHighest : Theme.surfaceContainerHigh

                        HoverHandler {
                            id: lChipHover
                        }

                        StyledText {
                            id: lChipLabel

                            anchors.centerIn: parent
                            text: parent.modelData.label
                            color: Theme.surfaceText
                            font.pixelSize: Theme.fontSizeSmall
                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                panel.discoverList = parent.modelData.key;
                                panel.runDiscover();
                            }
                        }
                    }
                }
            }

            Row {
                id: urlRow

                anchors.bottom: parent.bottom
                width: parent.width
                spacing: Theme.spacingS

                DTextField {
                    id: urlField

                    width: parent.width - urlBtn.width - parent.spacing
                    placeholderText: "Link: GitHub, CurseForge, TukUI, WowUp oder .zip"
                    leftIconName: "link"
                    showClearButton: true
                    onAccepted: urlBtn.clicked()
                }

                DButton {
                    id: urlBtn

                    anchors.verticalCenter: parent.verticalCenter
                    text: "Installieren"
                    iconName: "download"
                    enabled: urlField.text.trim() !== "" && !!panel.backend.selectedId && !panel.backend.pending["__url__"]
                    onClicked: {
                        panel.backend.installUrl(urlField.text);
                        urlField.text = "";
                    }
                }
            }

            ListView {
                id: resultList

                anchors.top: listChips.bottom
                anchors.topMargin: listChips.visible ? Theme.spacingS : 0
                anchors.bottom: urlRow.top
                anchors.bottomMargin: Theme.spacingS
                width: parent.width
                clip: true
                spacing: Theme.spacingXS
                boundsBehavior: Flickable.StopAtBounds
                model: panel.backend.results

                delegate: ResultRow {
                    required property var modelData

                    width: resultList.width
                    result: modelData
                    backend: panel.backend
                }
            }

            DSpinner {
                anchors.centerIn: resultList
                visible: panel.backend.searching
                size: 36
            }

            StyledText {
                anchors.centerIn: resultList
                width: resultList.width - Theme.spacingL * 2
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                visible: resultList.count === 0 && !panel.backend.searching
                color: Theme.surfaceVariantText
                text: panel.provider === "curseforge" ? "Keine Ergebnisse. CurseForge braucht einen eigenen API-Key (Plugin-Einstellungen)." : panel.provider === "hub" ? "Keine Ergebnisse. Der WowUp Hub kennt vor allem Addons, die auf GitHub veröffentlicht werden." : "Keine Ergebnisse."
            }
        }
    }
}
