pragma ComponentBehavior: Bound

import QtQuick
import "components"
import qs.Modules.Plugins

PluginComponent {
    id: root

    layerNamespacePlugin: "free-games"
    popoutWidth: Math.min(520, root.parentScreen ? root.parentScreen.width - 32 : 520)
    popoutHeight: Math.min(600, root.parentScreen ? root.parentScreen.height - root.barThickness - 48 : 600)

    Backend {
        id: gamesBackend

        service: root.pluginService
        pluginId: root.pluginId || "freeGames"
    }

    Timer {
        // Also picks up claims after Heroic rewrote its library; the feeds
        // themselves are only downloaded when the cache is 30 minutes old.
        interval: 10 * 60 * 1000
        running: gamesBackend.scriptPath !== ""
        repeat: true
        triggeredOnStart: true
        onTriggered: gamesBackend.refresh(false)
    }

    horizontalBarPill: Component {
        BarPill {
            thickness: root.widgetThickness
            open: gamesBackend.openCount
        }
    }

    verticalBarPill: Component {
        BarPill {
            vertical: true
            thickness: root.widgetThickness
            open: gamesBackend.openCount
        }
    }

    popoutContent: Component {
        Panel {
            backend: gamesBackend
            availableHeight: root.popoutHeight
        }
    }
}
