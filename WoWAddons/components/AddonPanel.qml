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
    property string sortMode: "updates"
    property string copyTargetId: ""
    readonly property bool isOpen: parentPopout ? parentPopout.shouldBeVisible : visible

    readonly property var filteredAddons: {
        var q = filterField.text.trim().toLowerCase();
        var mode = filterMode;
        var list = backend.addons.filter(function (a) {
            if (mode === "updates" && !a.update)
                return false;
            if (mode === "managed" && !a.managed)
                return false;
            if (mode === "manual" && a.managed)
                return false;
            if (mode === "problems" && !panel.hasProblem(a))
                return false;
            if (!q)
                return true;
            return a.name.toLowerCase().indexOf(q) >= 0 || (a.author || "").toLowerCase().indexOf(q) >= 0 || a.folders.join(" ").toLowerCase().indexOf(q) >= 0;
        });
        var sort = sortMode;
        var byName = function (a, b) {
            return a.name.toLowerCase().localeCompare(b.name.toLowerCase());
        };
        list.sort(function (a, b) {
            if (sort === "size")
                return (b.size || 0) - (a.size || 0) || byName(a, b);
            if (sort === "modified")
                return (Math.max(b.updatedAt || 0, b.modified || 0) - Math.max(a.updatedAt || 0, a.modified || 0)) || byName(a, b);
            if (sort === "updates" && !!a.update !== !!b.update)
                return a.update ? -1 : 1;
            return byName(a, b);
        });
        return list;
    }

    readonly property var otherInstallations: backend.installations.filter(function (i) {
        return i.id !== backend.selectedId;
    })

    function hasProblem(a) {
        return (a.missingDeps && a.missingDeps.length > 0) || a.incompatible || a.outdated || (a.missing && a.missing.length > 0);
    }

    headerText: "WoW Addons"
    detailsText: backend.selected ? backend.counts.total + " Addons · " + backend.counts.managed + " verwaltet · " + backend.counts.folders + " Ordner" + (backend.gameVersion ? " · Client " + backend.gameVersion.split(".").slice(0, 3).join(".") : "") : ""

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
        if (tab === 2)
            backend.loadWtf();
    }

    Connections {
        target: panel.backend

        function onSelectedIdChanged() {
            if (panel.tab === 1)
                panel.runDiscover();
            if (panel.tab === 2)
                panel.backend.loadWtf();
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
                },
                {
                    text: panel.backend.trash.length ? "Werkzeuge (" + panel.backend.trash.length + ")" : "Werkzeuge",
                    icon: "handyman"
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

                    width: parent.width - sortPicker.width - checkBtn.width - updAllBtn.width - parent.spacing * 3
                    placeholderText: "Filtern nach Name, Autor, Ordner"
                    leftIconName: "filter_list"
                    showClearButton: true
                }

                DDropdown {
                    id: sortPicker

                    anchors.verticalCenter: parent.verticalCenter
                    width: 132
                    dropdownWidth: 170
                    text: ""
                    description: ""
                    options: ["Updates zuerst", "Name", "Zuletzt geändert", "Größe"]
                    optionValues: ["updates", "name", "modified", "size"]
                    currentValue: panel.sortMode
                    onValueChanged: value => panel.sortMode = value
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
                        },
                        {
                            key: "problems",
                            label: panel.backend.counts.problems ? "Hinweise (" + panel.backend.counts.problems + ")" : "Hinweise"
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
                    options: ["WowUp Hub", "CurseForge", "WowInterface", "TukUI"]
                    optionValues: ["hub", "curseforge", "wowi", "tukui"]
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
                    placeholderText: "Link (GitHub, CurseForge, WowInterface, TukUI, WowUp, .zip) oder CurseForge-Projekt-ID"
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
                text: panel.provider === "curseforge" ? "Keine Ergebnisse. CurseForge braucht einen eigenen API-Key (Plugin-Einstellungen)." : panel.provider === "hub" ? "Keine Ergebnisse. Der WowUp Hub kennt vor allem Addons, die auf GitHub veröffentlicht werden." : panel.provider === "wowi" ? "Keine Ergebnisse. Die WowInterface-Liste wird beim ersten Mal geladen (einige MB) und 6 Stunden zwischengespeichert." : "Keine Ergebnisse."
            }
        }

        // --- tab 2: tools
        DFlickable {
            id: tools

            visible: panel.tab === 2
            anchors.top: tabs.bottom
            anchors.topMargin: Theme.spacingS
            anchors.bottom: status.top
            anchors.bottomMargin: status.visible ? Theme.spacingS : 0
            width: parent.width
            clip: true
            contentHeight: toolsCol.implicitHeight
            boundsBehavior: Flickable.StopAtBounds

            Column {
                id: toolsCol

                width: tools.width
                spacing: Theme.spacingS

                StyledText {
                    text: "Papierkorb"
                    font.weight: Font.Bold
                    color: Theme.surfaceText
                }

                StyledText {
                    width: parent.width
                    wrapMode: Text.WordWrap
                    color: Theme.surfaceVariantText
                    font.pixelSize: Theme.fontSizeSmall
                    text: panel.backend.trash.length ? "Entfernte Addons bleiben hier, bis du sie endgültig löschst oder alle Sicherungen in den Einstellungen leerst." : "Leer. Entfernte Addons landen hier und lassen sich wiederherstellen."
                }

                Repeater {
                    model: panel.backend.trash

                    delegate: StyledRect {
                        id: trashEntry

                        required property var modelData
                        readonly property bool busyEntry: !!panel.backend.pending["trash:" + modelData.id]
                        property bool confirmPurge: false

                        width: toolsCol.width
                        height: Math.max(trashInfo.implicitHeight, trashActions.implicitHeight) + Theme.spacingS * 2
                        radius: Theme.cornerRadius
                        color: Theme.surfaceContainerHigh

                        Column {
                            id: trashInfo

                            anchors.left: parent.left
                            anchors.leftMargin: Theme.spacingM
                            anchors.right: trashActions.left
                            anchors.rightMargin: Theme.spacingS
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2

                            StyledText {
                                width: parent.width
                                text: trashEntry.modelData.name
                                elide: Text.ElideRight
                                textFormat: Text.PlainText
                                color: Theme.surfaceText
                                font.weight: Font.Medium
                            }

                            StyledText {
                                width: parent.width
                                elide: Text.ElideRight
                                textFormat: Text.PlainText
                                color: Theme.surfaceVariantText
                                font.pixelSize: Theme.fontSizeSmall
                                text: [trashEntry.modelData.version, trashEntry.modelData.providerLabel, panel.backend.formatDate(trashEntry.modelData.at), panel.backend.formatBytes(trashEntry.modelData.size)].filter(function (x) {
                                    return !!x;
                                }).join(" · ")
                            }

                            StyledText {
                                visible: trashEntry.modelData.conflicts.length > 0
                                width: parent.width
                                wrapMode: Text.WordWrap
                                textFormat: Text.PlainText
                                color: Theme.warning
                                font.pixelSize: Theme.fontSizeSmall - 1
                                text: "Ordner existiert wieder: " + trashEntry.modelData.conflicts.join(", ")
                            }
                        }

                        Row {
                            id: trashActions

                            anchors.right: parent.right
                            anchors.rightMargin: Theme.spacingS
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: Theme.spacingXS

                            DSpinner {
                                visible: trashEntry.busyEntry
                                size: 22
                                anchors.verticalCenter: parent.verticalCenter
                            }

                            DButton {
                                visible: !trashEntry.busyEntry
                                text: "Wiederherstellen"
                                iconName: "restore_from_trash"
                                variant: "tonal"
                                enabled: trashEntry.modelData.conflicts.length === 0
                                tooltipText: enabled ? "" : "Erst den vorhandenen Ordner entfernen"
                                onClicked: panel.backend.restoreTrash(trashEntry.modelData)
                            }

                            DButton {
                                visible: !trashEntry.busyEntry
                                text: trashEntry.confirmPurge ? "Endgültig?" : "Löschen"
                                iconName: "delete_forever"
                                variant: trashEntry.confirmPurge ? "filled" : "tonal"
                                danger: true
                                onClicked: {
                                    if (!trashEntry.confirmPurge) {
                                        trashEntry.confirmPurge = true;
                                        return;
                                    }
                                    trashEntry.confirmPurge = false;
                                    panel.backend.purgeTrash(trashEntry.modelData);
                                }
                            }
                        }
                    }
                }

                Item {
                    width: 1
                    height: Theme.spacingS
                }

                StyledText {
                    text: "Spieleinstellungen (WTF)"
                    font.weight: Font.Bold
                    color: Theme.surfaceText
                }

                StyledText {
                    width: parent.width
                    wrapMode: Text.WordWrap
                    color: Theme.surfaceVariantText
                    font.pixelSize: Theme.fontSizeSmall
                    text: {
                        var w = panel.backend.wtf;
                        var head = !w ? "Lade…" : !w.exists ? "Diese Installation hat noch keinen WTF-Ordner." : w.count ? w.count + " Sicherung(en), " + panel.backend.formatBytes(w.bytes) + ", zuletzt " + panel.backend.formatDate(w.latest) + "." : "Noch keine Sicherung.";
                        return head + " Sichert Einstellungen und SavedVariables als ZIP; die letzten 5 bleiben. Vor „Alle“ aktualisieren wird automatisch gesichert (abschaltbar in den Einstellungen).";
                    }
                }

                Flow {
                    width: parent.width
                    spacing: Theme.spacingS

                    DButton {
                        text: "Jetzt sichern"
                        iconName: "save"
                        variant: "tonal"
                        enabled: !!panel.backend.wtf && panel.backend.wtf.exists && !panel.backend.pending["__wtf__"]
                        onClicked: panel.backend.backupWtf()
                    }

                    DButton {
                        visible: !!panel.backend.wtf && panel.backend.wtf.count > 0
                        text: "Ordner öffnen"
                        iconName: "folder_open"
                        variant: "tonal"
                        onClicked: Qt.openUrlExternally("file://" + panel.backend.wtf.path.split("/").map(encodeURIComponent).join("/"))
                    }
                }

                Item {
                    width: 1
                    height: Theme.spacingS
                }

                StyledText {
                    text: "Addon-Liste"
                    font.weight: Font.Bold
                    color: Theme.surfaceText
                }

                StyledText {
                    width: parent.width
                    wrapMode: Text.WordWrap
                    color: Theme.surfaceVariantText
                    font.pixelSize: Theme.fontSizeSmall
                    text: "Exportiert alle verwalteten Addons als JSON-Datei (Dokumente-Ordner). Der Import installiert fehlende Addons aus so einer Datei, auch auf einem anderen Rechner oder Client."
                }

                DButton {
                    text: "Exportieren"
                    iconName: "file_export"
                    variant: "tonal"
                    enabled: panel.backend.counts.managed > 0 && !panel.backend.pending["__export__"]
                    onClicked: panel.backend.exportList()
                }

                Row {
                    width: parent.width
                    spacing: Theme.spacingS

                    DTextField {
                        id: importField

                        width: parent.width - importBtn.width - parent.spacing
                        placeholderText: "Pfad, z. B. ~/Documents/wowaddons-retail-20261122.json"
                        leftIconName: "description"
                        showClearButton: true
                        onAccepted: importBtn.clicked()
                    }

                    DButton {
                        id: importBtn

                        anchors.verticalCenter: parent.verticalCenter
                        text: "Importieren"
                        iconName: "file_open"
                        enabled: importField.text.trim() !== "" && !!panel.backend.selectedId && !panel.backend.pending["__import__"]
                        onClicked: {
                            panel.backend.importList(importField.text);
                            importField.text = "";
                        }
                    }
                }

                StyledText {
                    visible: panel.otherInstallations.length > 0
                    width: parent.width
                    wrapMode: Text.WordWrap
                    color: Theme.surfaceVariantText
                    font.pixelSize: Theme.fontSizeSmall
                    text: "In andere Installation übertragen: installiert die verwalteten Addons dort in der passenden Version; vorhandene werden übersprungen."
                }

                Row {
                    visible: panel.otherInstallations.length > 0
                    width: parent.width
                    spacing: Theme.spacingS

                    DDropdown {
                        id: copyTarget

                        width: parent.width - copyBtn.width - parent.spacing
                        dropdownWidth: width
                        text: ""
                        description: ""
                        emptyText: "Ziel wählen"
                        options: panel.otherInstallations.map(function (i) {
                            return i.label;
                        })
                        optionValues: panel.otherInstallations.map(function (i) {
                            return i.id;
                        })
                        currentValue: panel.copyTargetId
                        onValueChanged: value => panel.copyTargetId = value
                    }

                    DButton {
                        id: copyBtn

                        anchors.verticalCenter: parent.verticalCenter
                        text: "Übertragen"
                        iconName: "move_up"
                        enabled: panel.otherInstallations.some(function (i) {
                            return i.id === panel.copyTargetId;
                        }) && panel.backend.counts.managed > 0 && !panel.backend.pending["__copy__"]
                        onClicked: panel.backend.copyTo(panel.copyTargetId)
                    }
                }

                Item {
                    width: 1
                    height: Theme.spacingS
                }
            }
        }
    }
}
