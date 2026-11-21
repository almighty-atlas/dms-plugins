pragma ComponentBehavior: Bound

import QtQuick
import "components"
import qs.Modules.Plugins

PluginComponent {
    id: root

    layerNamespacePlugin: "wow-addons"
    popoutWidth: Math.min(600, root.parentScreen ? root.parentScreen.width - 32 : 600)
    popoutHeight: Math.min(720, root.parentScreen ? root.parentScreen.height - root.barThickness - 48 : 720)

    readonly property int checkHours: {
        var v = parseInt(root.pluginData && root.pluginData.checkInterval !== undefined ? root.pluginData.checkInterval : "6");
        return isNaN(v) ? 6 : v;
    }

    AddonBackend {
        id: addonBackend

        service: root.pluginService
        pluginId: root.pluginId || "wowAddons"
        pluginData: root.pluginData
    }

    Timer {
        // First check shortly after login, then every checkHours.
        id: checkTimer

        property bool firstDone: false

        interval: firstDone ? root.checkHours * 3600 * 1000 : 90 * 1000
        running: root.checkHours > 0 && addonBackend.scriptPath !== ""
        repeat: true
        onTriggered: {
            firstDone = true;
            if (!addonBackend.installationsLoaded)
                addonBackend.loadInstallations(false);
            else
                addonBackend.checkAll();
        }
    }

    Component.onCompleted: addonBackend.loadInstallations(false)

    horizontalBarPill: Component {
        BarPill {
            thickness: root.widgetThickness
            updates: addonBackend.totalUpdates
            busy: addonBackend.busy
        }
    }

    verticalBarPill: Component {
        BarPill {
            vertical: true
            thickness: root.widgetThickness
            updates: addonBackend.totalUpdates
            busy: addonBackend.busy
        }
    }

    popoutContent: Component {
        AddonPanel {
            backend: addonBackend
            availableHeight: root.popoutHeight
        }
    }
}
