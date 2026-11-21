pragma ComponentBehavior: Bound

import QtQuick
import qs.Common

// Talks to backend/wowaddons.py; one JSON object per call.
Item {
    id: backend

    property var service: null
    property string pluginId: "wowAddons"
    property var pluginData: ({})

    readonly property string scriptPath: {
        var dir = service && service.getPluginPath ? service.getPluginPath(pluginId) : "";
        if (dir)
            return dir + "/backend/wowaddons.py";
        return decodeURIComponent(Qt.resolvedUrl("../backend/wowaddons.py").toString().replace(/^file:\/\//, "").replace(/\?.*$/, ""));
    }

    property var installations: []
    property string selectedId: ""
    readonly property var selected: {
        for (var i = 0; i < installations.length; ++i)
            if (installations[i].id === selectedId)
                return installations[i];
        return null;
    }

    property var addons: []
    property var counts: ({ total: 0, managed: 0, updates: 0, folders: 0 })
    property int lastCheck: 0
    property bool listLoaded: false
    property bool installationsLoaded: false

    property var results: []
    property string resultsFor: ""
    property bool searching: false

    property var pending: ({})
    property int running: 0
    readonly property bool busy: running > 0
    property string busyText: ""
    property string message: ""
    property string error: ""
    property var warnings: []

    readonly property int totalUpdates: {
        var n = 0;
        for (var i = 0; i < installations.length; ++i)
            n += installations[i].updates || 0;
        return n;
    }

    signal listChanged

    function run(args, timeoutMs, label, callback) {
        running += 1;
        if (label)
            busyText = label;
        Proc.runCommand(null, ["python3", scriptPath].concat(args), function (stdout, exitCode) {
            running = Math.max(0, running - 1);
            if (running === 0)
                busyText = "";
            var data = null;
            var lines = (stdout || "").trim().split("\n");
            try {
                data = JSON.parse(lines[lines.length - 1]);
            } catch (e) {
                var reason = exitCode === 124 ? "Zeitüberschreitung" : exitCode === 127 ? "python3 nicht gefunden" : "ungültige Antwort (Exit " + exitCode + ")";
                data = { ok: false, error: "Backend: " + reason };
            }
            if (!data.ok)
                console.warn("wowAddons:", args[0], data.error);
            callback(data);
        }, 0, timeoutMs, backend);
    }

    function setPending(id, on) {
        var next = Object.assign({}, pending);
        if (on)
            next[id] = true;
        else
            delete next[id];
        pending = next;
    }

    function applyList(data) {
        if (!data || !data.addons)
            return;
        if (data.installation && data.installation.id !== selectedId)
            return; // answer for an installation that is no longer shown
        addons = data.addons;
        counts = data.counts;
        lastCheck = data.lastCheck || 0;
        listLoaded = true;
        var next = installations.slice();
        for (var i = 0; i < next.length; ++i) {
            if (next[i].id === data.installation.id) {
                next[i] = Object.assign({}, next[i], { updates: data.counts.updates });
            }
        }
        installations = next;
        listChanged();
    }

    function report(data, okText) {
        if (data.ok) {
            error = "";
            message = data.message || okText || "";
            var w = (data.errors || []).concat(data.checkErrors || []).concat((data.match && data.match.errors) || []);
            warnings = w;
        } else {
            error = data.error || "Unbekannter Fehler";
        }
    }

    function clearMessages() {
        message = "";
        error = "";
        warnings = [];
    }

    function loadInstallations(rescan) {
        run(rescan ? ["installations", "--rescan"] : ["installations"], 60000, rescan ? "Suche WoW-Installationen…" : "", function (data) {
            installationsLoaded = true;
            if (!data.ok) {
                report(data);
                return;
            }
            installations = data.installations;
            var wanted = selectedId || (pluginData && pluginData.selectedInstallation) || "";
            var found = installations.some(function (i) {
                return i.id === wanted;
            });
            select(found ? wanted : (installations.length ? installations[0].id : ""), true);
            if (rescan)
                message = installations.length + " Installation(en) gefunden.";
        });
    }

    function select(id, force) {
        if (id === selectedId && !force)
            return;
        var changed = id !== selectedId;
        selectedId = id;
        if (changed) {
            addons = [];
            results = [];
            resultsFor = "";
            listLoaded = false;
            counts = { total: 0, managed: 0, updates: 0, folders: 0 };
        }
        if (service && id && (!pluginData || pluginData.selectedInstallation !== id))
            service.savePluginData(pluginId, "selectedInstallation", id);
        if (id)
            refresh(false, false);
    }

    function refresh(match, check) {
        if (!selectedId)
            return;
        var args = ["list", "--inst", selectedId];
        if (match)
            args.push("--match");
        if (check)
            args.push("--check");
        var label = match ? "Erkenne manuell installierte Addons…" : check ? "Prüfe auf Updates…" : "";
        run(args, match ? 180000 : 90000, label, function (data) {
            if (data.ok) {
                applyList(data);
                if (match && data.match)
                    data.message = "Erkannt: " + (data.match.cfapp + data.match.hub + data.match.tukui + data.match.curseforge) + " Addon(s).";
                else if (check)
                    data.message = data.counts.updates ? data.counts.updates + " Update(s) verfügbar." : "Alles aktuell.";
            }
            if (match || check || !data.ok)
                report(data);
        });
    }

    // Background check of every installation (bar badge).
    function checkAll() {
        installations.forEach(function (inst) {
            run(["list", "--inst", inst.id, "--check"], 90000, "", function (data) {
                if (!data.ok)
                    return;
                if (inst.id === selectedId)
                    applyList(data);
                else {
                    var next = installations.slice();
                    for (var i = 0; i < next.length; ++i)
                        if (next[i].id === inst.id)
                            next[i] = Object.assign({}, next[i], { updates: data.counts.updates });
                    installations = next;
                }
            });
        });
    }

    function mutate(key, args, label, timeoutMs) {
        if (pending[key])
            return;
        setPending(key, true);
        clearMessages();
        run(args, timeoutMs || 300000, label, function (data) {
            setPending(key, false);
            if (data.ok) {
                applyList(data);
                markInstalled();
            }
            report(data);
        });
    }

    function updateAddon(addon) {
        mutate(addon.id, ["update", "--inst", selectedId, "--id", addon.id], "Aktualisiere " + addon.name + "…");
    }

    function updateAll() {
        mutate("__all__", ["update", "--inst", selectedId, "--all"], "Aktualisiere alle Addons…", 900000);
    }

    function removeAddon(addon) {
        mutate(addon.id, ["remove", "--inst", selectedId, "--id", addon.id], "Entferne " + addon.name + "…");
    }

    function rollbackAddon(addon) {
        mutate(addon.id, ["rollback", "--inst", selectedId, "--id", addon.id], "Stelle " + addon.name + " wieder her…");
    }

    function ignoreAddon(addon, on) {
        mutate(addon.id, on ? ["ignore", "--inst", selectedId, "--id", addon.id] : ["ignore", "--inst", selectedId, "--id", addon.id, "--off"], "");
    }

    function installResult(res) {
        mutate(res.id, ["install", "--inst", selectedId, "--provider", res.provider, "--id", res.externalId], "Installiere " + res.name + "…");
    }

    function installUrl(url) {
        if (!url || !url.trim())
            return;
        mutate("__url__", ["install", "--inst", selectedId, "--url", url.trim()], "Installiere von Link…");
    }

    function search(provider, query, featured) {
        if (!selectedId)
            return;
        var key = provider + "|" + (featured || "") + "|" + query;
        var args = ["search", "--inst", selectedId, "--provider", provider];
        if (featured)
            args.push("--featured", featured);
        else
            args.push("--query", query);
        searching = true;
        resultsFor = key;
        error = "";
        run(args, 60000, "", function (data) {
            if (key !== resultsFor)
                return; // a newer search replaced this one
            searching = false;
            if (data.ok)
                results = data.results;
            else {
                results = [];
                report(data);
            }
        });
    }

    function markInstalled() {
        var ids = {};
        addons.forEach(function (a) {
            if (a.managed)
                ids[a.id] = true;
        });
        results = results.map(function (r) {
            return Object.assign({}, r, { installed: !!ids[r.id] });
        });
    }

    Component.onCompleted: {
        selectedId = (pluginData && pluginData.selectedInstallation) || "";
    }
}
