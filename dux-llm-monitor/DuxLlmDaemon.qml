import QtQuick
import "lib" as Local
import "lib/Data.js" as Data

// One persistent daemon is created by the composite plugin host.
Item {
    id: root
    property string pluginId: "duxLlmMonitor"
    property var pluginService: null
    property var settings: Data.defaults()
    function readConfig() {
        if (pluginService) {
            const next = pluginService.loadPluginData(pluginId, "config", Data.defaults());
            if (JSON.stringify(next) !== JSON.stringify(settings)) settings = next;
        }
    }
    function publish() {
        if (!pluginService) return;
        pluginService.setGlobalVar(pluginId, "snapshot", engine.snapshot);
        pluginService.setGlobalVar(pluginId, "configError", engine.configError);
    }
    Local.MonitorEngine {
        id: engine
        config: root.settings
        onSnapshotChanged: root.publish()
        onConfigErrorChanged: root.publish()
    }
    Connections {
        target: root.pluginService
        function onPluginDataChanged(id) { if (id === root.pluginId) root.readConfig(); }
    }
    onPluginServiceChanged: {
        if (!pluginService) return;
        readConfig();
        pluginService.setGlobalVar(pluginId, "service", engine);
        publish();
    }
    Component.onCompleted: {
        readConfig();
        if (pluginService) { pluginService.setGlobalVar(pluginId, "service", engine); publish(); }
    }
    Component.onDestruction: {
        if (pluginService && pluginService.getGlobalVar(pluginId, "service", null) === engine) {
            pluginService.setGlobalVar(pluginId, "service", null);
            pluginService.setGlobalVar(pluginId, "snapshot", {servers:[], loaded:0, active:0});
        }
    }
}
