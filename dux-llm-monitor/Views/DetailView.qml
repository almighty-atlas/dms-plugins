import QtQuick
import QtQuick.Controls
import qs.Common
import "../lib/Data.js" as Data
import "Ui.js" as Ui

Rectangle {
    id: root
    color: Qt.rgba(Theme.surfaceContainer.r, Theme.surfaceContainer.g, Theme.surfaceContainer.b, 1)
    radius: Theme.cornerRadius
    readonly property var connectionStatus: Ui.serverStatus(snapshot.servers)
    readonly property color statusColor: connectionStatus.state === "offline" ? Theme.error : connectionStatus.state === "partial" ? Theme.warning : connectionStatus.state === "online" ? Theme.primary : Theme.outline
    property var snapshot: ({servers:[],loaded:0,active:0})
    property var service: null
    property var parentPopout: null
    property var config: Data.defaults()
    property string configError: ""
    property var confirmation: null
    property string notice: ""
    property double now: Date.now()
    function refresh() { if (service) service.refresh(); }
    function ask(model, verb) {
        if (!service) return;
        if (confirmation) service.cancelConfirmation(confirmation.token);
        const token = service.prepare(model.key, verb);
        if (token) confirmation = {token:token, name:model.displayName, verb:verb};
        else notice = "Status wird aktualisiert oder Aktion ist nicht mehr verfügbar. Bitte erneut versuchen.";
    }
    Connections {
        target: root.parentPopout
        function onShouldBeVisibleChanged() {
            if (root.parentPopout.shouldBeVisible) root.refresh();
            else if (root.confirmation) {
                if (root.service) root.service.cancelConfirmation(root.confirmation.token);
                root.confirmation = null;
            }
        }
    }
    Component.onCompleted: refresh()
    onVisibleChanged: if (visible) refresh()
    Component.onDestruction: if (confirmation && service) service.cancelConfirmation(confirmation.token)
    Timer { interval:1000; repeat:true; running:root.parentPopout ? root.parentPopout.shouldBeVisible : root.visible; onTriggered:root.now = Date.now() }
    Flickable {
        objectName: "detailScroll"
        anchors.fill: parent
        anchors.margins: Theme.spacingM
        contentWidth: width
        contentHeight: content.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar {}
        Column {
            id: content
            width: parent.width
            spacing: root.config.compact ? Theme.spacingS : Theme.spacingM
            Column {
                width:parent.width
                spacing:Theme.spacingXS
                Row {
                    width:parent.width
                    spacing:Theme.spacingS
                    Text {
                        width:parent.width - refreshButton.width - parent.spacing
                        anchors.verticalCenter:parent.verticalCenter
                        text:"Dux LLM Monitor"
                        color:Theme.surfaceText
                        font.pixelSize:Theme.fontSizeLarge
                        font.bold:true
                        wrapMode:Text.Wrap
                    }
                    ActionButton { id:refreshButton; text:"Aktualisieren"; enabled:!!root.service; onClicked:root.refresh() }
                }
                Text { objectName:"connectionSummary"; width:parent.width; text:root.connectionStatus.text; color:root.statusColor; font.pixelSize:Theme.fontSizeSmall; font.weight:Font.DemiBold; wrapMode:Text.Wrap }
                Text { width:parent.width; text:root.snapshot.loaded + " geladen · " + root.snapshot.active + " nachweislich aktiv"; wrapMode:Text.Wrap; color:Theme.surfaceVariantText; font.pixelSize:Theme.fontSizeSmall }
            }
            Text { visible:!root.service || !!root.configError; width:parent.width; text:root.configError || "Monitoring-Daemon nicht verfügbar. Plugin aktivieren."; color:Theme.error; wrapMode:Text.Wrap; textFormat:Text.PlainText }
            Text { visible:root.snapshot.servers.length === 0; width:parent.width; text:"Keine Server aktiviert. Server in den Plugin-Einstellungen konfigurieren."; color:Theme.surfaceVariantText; wrapMode:Text.Wrap }
            Rectangle {
                width:parent.width
                height:confirmColumn.implicitHeight + 20
                visible:root.confirmation !== null
                color:Qt.rgba(Theme.surfaceContainerHigh.r, Theme.surfaceContainerHigh.g, Theme.surfaceContainerHigh.b, 1)
                radius:Theme.cornerRadius
                Column {
                    id:confirmColumn
                    x:10; y:10; width:parent.width - 20; spacing:8
                    Text { width:parent.width; text:root.confirmation ? root.confirmation.name + (root.confirmation.verb === "load" ? " laden?" : " entladen? Laufende Anfragen können beeinträchtigt werden.") : ""; color:Theme.surfaceText; wrapMode:Text.Wrap; textFormat:Text.PlainText }
                    Flow {
                        width:parent.width; spacing:8
                        ActionButton {
                            text:"Bestätigen"
                            onClicked: {
                                const ok = root.service && root.service.confirm(root.confirmation.token);
                                root.notice = ok ? "Aktion gestartet. Ergebnis erscheint beim Server." : "Bestätigung abgelaufen oder Status verändert; bitte erneut auswählen.";
                                root.confirmation = null;
                            }
                        }
                        ActionButton { text:"Abbrechen"; onClicked: { if (root.service) root.service.cancelConfirmation(root.confirmation.token); root.confirmation = null; } }
                    }
                }
            }
            Text { visible:!!root.notice; width:parent.width; text:root.notice; color:Theme.surfaceVariantText; wrapMode:Text.Wrap; textFormat:Text.PlainText }
            Repeater {
                model:root.snapshot.servers
                Column {
                    id: serverCard
                    required property var modelData
                    width:content.width; spacing:Theme.spacingXS
                    Rectangle { width:parent.width; height:1; color:Theme.outline }
                    Text { width:parent.width; text:serverCard.modelData.name + " · " + (serverCard.modelData.type === "ollama" ? "Ollama" : "llama.cpp") + (serverCard.modelData.mode ? " / " + serverCard.modelData.mode : ""); color:Theme.surfaceText; font.bold:true; font.pixelSize:Theme.fontSizeMedium; wrapMode:Text.Wrap; textFormat:Text.PlainText }
                    Text { width:parent.width; text:serverCard.modelData.url; color:Theme.surfaceVariantText; wrapMode:Text.WrapAnywhere; textFormat:Text.PlainText; font.pixelSize:Theme.fontSizeSmall }
                    Text {
                        width:parent.width
                        text:(serverCard.modelData.reachable === null ? "Noch nicht geprüft" : serverCard.modelData.reachable ? "Erreichbar" : "Nicht verfügbar") + " · " + serverCard.modelData.models.filter(Data.loaded).length + " geladen" + (serverCard.modelData.polling ? " · Aktualisiert …" : "") + (serverCard.modelData.version ? " · " + serverCard.modelData.version : "")
                        color:serverCard.modelData.reachable === false ? Theme.error : Theme.surfaceVariantText; wrapMode:Text.Wrap; textFormat:Text.PlainText
                    }
                    Text { visible:!!serverCard.modelData.error; width:parent.width; text:serverCard.modelData.error || ""; color:Theme.error; wrapMode:Text.Wrap; textFormat:Text.PlainText }
                    Text { visible:!!serverCard.modelData.result; width:parent.width; text:serverCard.modelData.result || ""; color:Theme.primary; wrapMode:Text.Wrap; textFormat:Text.PlainText }
                    Text { visible:serverCard.modelData.reachable === true && serverCard.modelData.models.length === 0; text:"Keine Modelle verfügbar oder geladen."; color:Theme.surfaceVariantText; width:parent.width; wrapMode:Text.Wrap }
                    Repeater {
                        model:serverCard.modelData.models
                        ModelCard {
                            required property var modelData
                            width:serverCard.width
                            model:modelData
                            busy:serverCard.modelData.busy
                            polling:serverCard.modelData.polling
                            compact:root.config.compact === true
                            showMemory:root.config.showMemory !== false
                            highlightActive:root.config.highlightActive !== false
                            now:root.now
                            onActionRequested: (model, verb) => root.ask(model, verb)
                        }
                    }
                }
            }
        }
    }
}
