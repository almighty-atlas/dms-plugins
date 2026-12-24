import QtQuick
import "Monitor.js" as Monitor
import "Data.js" as Data

Item {
    id: root
    visible: false
    property var config: Data.defaults()
    property var snapshot: ({servers:[], loaded:0, active:0})
    property var controller: null
    property string configError: ""
    property bool ready: false
    property int pollInterval: 10000
    HttpClient { id: http }
    Timer {
        interval: root.pollInterval
        repeat: true
        running: root.ready && root.configError === ""
        onTriggered: root.refresh()
    }
    function configure() {
        if (!controller) return;
        try { controller.configure(config); pollInterval = Math.round(controller.cfg.interval * 1000); configError = ""; }
        catch (_) { controller.close(); configError = "Ungültige Serverkonfiguration; Monitoring angehalten"; snapshot = {servers:[],loaded:0,active:0}; }
    }
    function refresh(id) { if (controller && !configError) controller.refresh(id); }
    function prepare(key, verb) { return controller ? controller.prepare(key, verb) : null; }
    function confirm(token) { return controller ? controller.confirm(token) : false; }
    function cancelConfirmation(token) { if (controller) controller.cancelConfirmation(token); }
    onConfigChanged: configure()
    Component.onCompleted: {
        controller = new Monitor.Controller(http, function(value) { root.snapshot = value; });
        configure(); ready = true;
    }
    Component.onDestruction: { if (controller) controller.close(); }
}
