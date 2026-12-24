pragma ComponentBehavior: Bound

import QtQuick
import qs.Common
import qs.Services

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

    readonly property bool notifyUpdates: flag("notifyUpdates", true)
    readonly property bool autoUpdate: flag("autoUpdate", false)
    readonly property bool globalPrerelease: flag("includePrerelease", false)

    property var installations: []
    property string selectedId: ""
    readonly property var selected: {
        for (var i = 0; i < installations.length; ++i)
            if (installations[i].id === selectedId)
                return installations[i];
        return null;
    }

    property var addons: []
    property var trash: []
    property string gameVersion: ""
    property var counts: ({ total: 0, managed: 0, updates: 0, problems: 0, folders: 0 })
    property int lastCheck: 0
    property bool listLoaded: false
    property bool installationsLoaded: false

    property var results: []
    property string resultsFor: ""
    property bool searching: false

    property var changelogs: ({})
    property var wtf: null

    property var pending: ({})
    property int running: 0
    property int quietRunning: 0
    property bool checkingAll: false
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

    function flag(key, fallback) {
        if (!pluginData || pluginData[key] === undefined || pluginData[key] === null || pluginData[key] === "")
            return fallback;
        return pluginData[key] === true || pluginData[key] === "true";
    }

    function formatBytes(n) {
        if (!n)
            return "0 KB";
        if (n >= 1024 * 1024 * 1024)
            return (n / 1024 / 1024 / 1024).toFixed(1) + " GB";
        if (n >= 1024 * 1024)
            return (n / 1024 / 1024).toFixed(1) + " MB";
        return Math.max(1, Math.round(n / 1024)) + " KB";
    }

    function formatDate(seconds) {
        if (!seconds)
            return "";
        return new Date(seconds * 1000).toLocaleString(Qt.locale(), Locale.ShortFormat);
    }

    // quiet: background work that neither blocks buttons nor shows a status.
    function run(args, timeoutMs, label, callback, quiet) {
        if (quiet)
            quietRunning += 1;
        else {
            running += 1;
            if (label)
                busyText = label;
        }
        Proc.runCommand(null, ["python3", scriptPath].concat(args), function (stdout, exitCode) {
            if (quiet)
                quietRunning = Math.max(0, quietRunning - 1);
            else {
                running = Math.max(0, running - 1);
                if (running === 0)
                    busyText = "";
            }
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

    function setInstallationInfo(id, updates, checkedAt) {
        var next = installations.slice();
        for (var i = 0; i < next.length; ++i) {
            if (next[i].id === id) {
                var patch = { updates: updates };
                if (checkedAt)
                    patch.lastCheck = checkedAt;
                next[i] = Object.assign({}, next[i], patch);
            }
        }
        installations = next;
    }

    function applyList(data) {
        if (!data || !data.addons)
            return;
        if (data.installation && data.installation.id !== selectedId) {
            setInstallationInfo(data.installation.id, data.counts.updates, data.lastCheck);
            return; // answer for an installation that is no longer shown
        }
        addons = data.addons;
        trash = data.trash || [];
        gameVersion = data.gameVersion || "";
        counts = data.counts;
        lastCheck = data.lastCheck || 0;
        listLoaded = true;
        if (data.installation)
            setInstallationInfo(data.installation.id, data.counts.updates, data.lastCheck);
        listChanged();
    }

    function report(data, okText) {
        if (data.ok) {
            error = "";
            message = data.message || okText || "";
            warnings = (data.errors || []).concat(data.checkErrors || []).concat((data.match && data.match.errors) || []);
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
            trash = [];
            results = [];
            resultsFor = "";
            changelogs = {};
            wtf = null;
            gameVersion = "";
            listLoaded = false;
            counts = { total: 0, managed: 0, updates: 0, problems: 0, folders: 0 };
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
        run(args, match ? 240000 : 120000, label, function (data) {
            if (data.ok) {
                applyList(data);
                if (match && data.match)
                    data.message = "Erkannt: " + (data.match.cfapp + data.match.hub + data.match.tukui + data.match.wowi + data.match.curseforge) + " Addon(s).";
                else if (check)
                    data.message = data.counts.updates ? data.counts.updates + " Update(s) verfügbar." : "Alles aktuell.";
            }
            if (match || check || !data.ok || data.message)
                report(data);
        });
    }

    // Background check, one installation after the other (GitHub/CurseForge
    // limits). Skips installations checked less than maxAgeSec ago.
    function checkAll(maxAgeSec) {
        if (checkingAll || !installations.length)
            return;
        var now = Date.now() / 1000;
        var queue = installations.filter(function (i) {
            return !maxAgeSec || now - (i.lastCheck || 0) >= maxAgeSec;
        }).map(function (i) {
            return i.id;
        });
        if (!queue.length)
            return;
        checkingAll = true;
        var before = totalUpdates;
        var autoDone = [];
        var next = function () {
            if (!queue.length) {
                checkingAll = false;
                finishCheckAll(before, autoDone);
                return;
            }
            var id = queue.shift();
            run(["list", "--inst", id, "--check"], 180000, "", function (data) {
                if (!data.ok) {
                    next();
                    return;
                }
                applyList(data);
                if (!autoUpdate || !data.counts.updates) {
                    next();
                    return;
                }
                run(["update", "--inst", id, "--all"], 1800000, "", function (upd) {
                    if (upd.ok) {
                        applyList(upd);
                        autoDone = autoDone.concat(upd.updated || []);
                        if ((upd.errors || []).length)
                            ToastService.showWarning("WoW Addons: Auto-Update mit Fehlern", upd.errors.join("\n"));
                    }
                    next();
                }, true);
            }, true);
        };
        next();
    }

    function finishCheckAll(before, autoDone) {
        if (autoDone.length)
            ToastService.showInfo("WoW Addons: " + autoDone.length + " Addon(s) automatisch aktualisiert", autoDone.join(", "));
        if (notifyUpdates && totalUpdates > before)
            ToastService.showInfo("WoW Addons: " + totalUpdates + " Update(s) verfügbar", "");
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
                changelogs = {};
            }
            report(data);
        });
    }

    function updateAddon(addon) {
        mutate(addon.id, ["update", "--inst", selectedId, "--id", addon.id], "Aktualisiere " + addon.name + "…");
    }

    function updateAll() {
        mutate("__all__", ["update", "--inst", selectedId, "--all"], "Aktualisiere alle Addons…", 1800000);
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

    function setChannel(addon, mode) {
        mutate(addon.id, ["channel", "--inst", selectedId, "--id", addon.id, "--mode", mode], "Prüfe " + addon.name + "…", 120000);
    }

    function restoreTrash(entry) {
        mutate("trash:" + entry.id, ["restore", "--inst", selectedId, "--id", entry.id], "Stelle " + entry.name + " wieder her…");
    }

    function purgeTrash(entry) {
        mutate("trash:" + entry.id, ["purge", "--inst", selectedId, "--id", entry.id], "");
    }

    function installResult(res) {
        mutate(res.id, ["install", "--inst", selectedId, "--provider", res.provider, "--id", res.externalId], "Installiere " + res.name + "…");
    }

    function installUrl(url) {
        if (!url || !url.trim())
            return;
        mutate("__url__", ["install", "--inst", selectedId, "--url", url.trim()], "Installiere von Link…");
    }

    function exportList() {
        mutate("__export__", ["export", "--inst", selectedId], "Exportiere…", 60000);
    }

    function importList(path) {
        if (!path || !path.trim())
            return;
        mutate("__import__", ["import", "--inst", selectedId, "--file", path.trim()], "Installiere Addons aus der Liste…", 3600000);
    }

    function copyTo(targetId) {
        if (!targetId)
            return;
        mutate("__copy__", ["copy", "--inst", selectedId, "--to", targetId], "Übertrage Addons…", 3600000);
    }

    function loadWtf() {
        if (!selectedId)
            return;
        var id = selectedId;
        run(["wtf", "--inst", id], 30000, "", function (data) {
            if (data.ok && id === selectedId)
                wtf = data.wtf;
        }, true);
    }

    function backupWtf() {
        if (pending.__wtf__)
            return;
        var id = selectedId;
        setPending("__wtf__", true);
        clearMessages();
        run(["wtf", "--inst", id, "--backup"], 600000, "Sichere WTF-Ordner…", function (data) {
            setPending("__wtf__", false);
            if (data.ok && id === selectedId)
                wtf = data.wtf;
            report(data);
        });
    }

    function setChangelog(id, value) {
        var next = Object.assign({}, changelogs);
        next[id] = value;
        changelogs = next;
    }

    function loadChangelog(addon) {
        var current = changelogs[addon.id];
        if (current && (current.loading || current.text))
            return;
        var inst = selectedId;
        setChangelog(addon.id, { loading: true });
        run(["changelog", "--inst", inst, "--id", addon.id], 60000, "", function (data) {
            if (inst !== selectedId)
                return;
            setChangelog(addon.id, data.ok ? { text: data.text, version: data.version } : { error: data.error });
        }, true);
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
        run(args, 90000, "", function (data) {
            if (key !== resultsFor)
                return; // a newer search replaced this one
            searching = false;
            if (data.ok)
                results = data.results;
            else {
                results = [];
                report(data);
            }
        }, true);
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
