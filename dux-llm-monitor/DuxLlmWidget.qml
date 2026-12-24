import QtQuick
import qs.Common
import qs.Modules.Plugins
import "Views" as Local
import "lib/Data.js" as Data
import "Views/Ui.js" as Ui

PluginComponent {
    id: root
    readonly property var snapshot: pluginService ? pluginService.getGlobalVar(pluginId, "snapshot", {servers:[], loaded:0, active:0}) : {servers:[],loaded:0,active:0}
    readonly property var service: pluginService ? pluginService.getGlobalVar(pluginId, "service", null) : null
    readonly property string configError: pluginService ? pluginService.getGlobalVar(pluginId, "configError", "") : ""
    readonly property var cfg: pluginData.config || Data.defaults()
    readonly property var connectionStatus: Ui.serverStatus(snapshot.servers)
    readonly property color statusColor: connectionStatus.state === "offline" ? Theme.error : connectionStatus.state === "partial" ? Theme.warning : connectionStatus.state === "online" ? Theme.primary : Theme.outline
    readonly property string countText: (cfg.showCount !== false ? " " + snapshot.loaded : "") + (snapshot.active > 0 ? " · " + snapshot.active + " aktiv" : "")
    popoutWidth: Math.min(520, parentScreen ? Math.max(0, parentScreen.width - 32) : 520)
    popoutHeight: Ui.popupHeight(parentScreen ? parentScreen.height : 720, barThickness)
    horizontalBarPill: Component {
        Row {
            spacing: 6
            Text { text: "◈"; color: Theme.primary; font.pixelSize: root.iconSize; anchors.verticalCenter: parent.verticalCenter }
            Text { text: "LLM" + root.countText + root.connectionStatus.suffix; color: root.cfg.highlightActive !== false && root.snapshot.active > 0 ? Theme.primary : Theme.surfaceText; font.pixelSize: root.textSize; anchors.verticalCenter: parent.verticalCenter }
            Rectangle { width: 6; height: 6; radius: 3; color: root.statusColor; Accessible.name: root.connectionStatus.text; anchors.verticalCenter: parent.verticalCenter }
        }
    }
    verticalBarPill: Component {
        Column {
            spacing: 2
            Text { text: "◈"; color: root.statusColor; font.pixelSize: root.iconSize; anchors.horizontalCenter: parent.horizontalCenter }
            Text { visible: root.cfg.showCount !== false; text: root.snapshot.loaded; color: Theme.surfaceText; font.pixelSize: root.textSize; anchors.horizontalCenter: parent.horizontalCenter }
        }
    }
    popoutContent: Component {
        Local.DetailView {
            width: parent ? parent.width : root.popoutWidth - 32
            implicitHeight: Math.max(0, root.popoutHeight - 48)
            height: implicitHeight
            snapshot: root.snapshot
            service: root.service
            config: root.cfg
            configError: root.configError
        }
    }
}
