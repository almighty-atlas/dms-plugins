import QtQuick
Column {
    property string pluginId: ""
    property var pluginService: null
    function loadValue(key, def) { return pluginService ? pluginService.loadPluginData(pluginId,key,def) : def; }
    function saveValue(key, value) { if (pluginService) pluginService.savePluginData(pluginId,key,value); }
}
