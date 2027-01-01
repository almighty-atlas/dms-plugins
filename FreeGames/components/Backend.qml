pragma ComponentBehavior: Bound

import QtQuick
import qs.Common

// Talks to backend/freegames.py; one JSON object per call. Filters live here
// so they survive closing the popout.
Item {
    id: backend

    property var service: null
    property string pluginId: "freeGames"

    readonly property string scriptPath: {
        var dir = service && service.getPluginPath ? service.getPluginPath(pluginId) : "";
        if (dir)
            return dir + "/backend/freegames.py";
        return decodeURIComponent(Qt.resolvedUrl("../backend/freegames.py").toString().replace(/^file:\/\//, "").replace(/\?.*$/, ""));
    }

    property var offers: []
    property var libraries: ({})
    property var errors: []
    property bool busy: false
    property bool loaded: false

    property string platform: "all"
    property bool onlyOpen: true

    readonly property int openCount: offers.filter(function (o) {
        return !o.claimed;
    }).length

    readonly property var visibleOffers: offers.filter(function (o) {
        return (backend.platform === "all" || o.platform === backend.platform) && (!backend.onlyOpen || !o.claimed);
    })

    function run(args, callback) {
        Proc.runCommand(null, ["python3", scriptPath].concat(args), function (stdout, exitCode) {
            var data = null;
            var lines = (stdout || "").trim().split("\n");
            try {
                data = JSON.parse(lines[lines.length - 1]);
            } catch (e) {
                data = { ok: false, error: "Backend: ungültige Antwort (Exit " + exitCode + ")" };
            }
            callback(data);
        }, 0, 90000, backend);
    }

    function refresh(force) {
        if (busy)
            return;
        busy = true;
        run(["status", force ? "0" : "1800"], function (data) {
            backend.busy = false;
            backend.loaded = true;
            if (!data.ok) {
                backend.errors = [data.error];
                return;
            }
            backend.offers = data.offers;
            backend.libraries = data.libraries;
            backend.errors = data.errors;
        });
    }

    function setClaimed(key, claimed) {
        run(["mark", key, claimed ? "1" : "0"], function (data) {
            if (!data.ok) {
                backend.errors = [data.error];
                return;
            }
            backend.offers = backend.offers.map(function (o) {
                return o.key === key ? Object.assign({}, o, { claimed: claimed, source: "manual" }) : o;
            });
        });
    }
}
