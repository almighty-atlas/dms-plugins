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
        // First look shortly after login, then every 15 minutes; checkAll
        // skips installations checked within the chosen interval, so a shell
        // restart does not trigger a new round of requests.
        id: checkTimer

        property bool firstDone: false

        interval: firstDone ? 15 * 60 * 1000 : 90 * 1000
        running: root.checkHours > 0 && addonBackend.scriptPath !== ""
        repeat: true
        onTriggered: {
            firstDone = true;
            if (!addonBackend.installationsLoaded)
                addonBackend.loadInstallations(false);
            else
                addonBackend.checkAll(root.checkHours * 3600 - 120);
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
