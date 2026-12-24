pragma ComponentBehavior: Bound

import QtQuick
import qs.Common
import qs.Modules.Plugins
import qs.DCommon.Widgets

PluginSettings {
    id: root

    pluginId: "wowAddons"

    property string backupInfo: ""
    property bool confirmClear: false

    function backendPath() {
        var dir = root.pluginService && root.pluginService.getPluginPath ? root.pluginService.getPluginPath("wowAddons") : "";
        if (dir)
            return dir + "/backend/wowaddons.py";
        return decodeURIComponent(Qt.resolvedUrl("backend/wowaddons.py").toString().replace(/^file:\/\//, "").replace(/\?.*$/, ""));
    }

    function formatBytes(n) {
        if (n > 1024 * 1024 * 1024)
            return (n / 1024 / 1024 / 1024).toFixed(1) + " GB";
        if (n > 1024 * 1024)
            return (n / 1024 / 1024).toFixed(1) + " MB";
        return Math.round(n / 1024) + " KB";
    }

    function loadBackups(clear) {
        Proc.runCommand(null, ["python3", backendPath(), "backups"].concat(clear ? ["--clear"] : []), function (out, code) {
            try {
                const d = JSON.parse(out.trim().split("\n").pop());
                root.backupInfo = d.ok ? (d.count + " Sicherung(en), " + formatBytes(d.bytes) + " — " + d.path) : d.error;
            } catch (e) {
                root.backupInfo = "Backend nicht erreichbar (Exit " + code + ")";
            }
        }, 0, 60000, root);
    }

    Component.onCompleted: loadBackups(false)

    StyledText {
        width: parent.width
        text: "Quellen"
        font.pixelSize: Theme.fontSizeLarge
        font.weight: Font.Bold
        color: Theme.surfaceText
    }

    StyledText {
        width: parent.width
        wrapMode: Text.WordWrap
        color: Theme.surfaceVariantText
        font.pixelSize: Theme.fontSizeSmall
        text: "WowUp Hub, WowInterface, TukUI und GitHub funktionieren ohne Konto. CurseForge-Updates und -Changelogs gehen ohne Key; Suche, Links und Erkennen brauchen einen eigenen API-Key von console.curseforge.com."
    }

    StringSetting {
        settingKey: "curseforgeApiKey"
        label: "CurseForge API-Key"
        description: "Optional. Key aus console.curseforge.com (nicht das Author-Token). Wird nur an api.curseforge.com gesendet."
        placeholder: "$2a$10$…"
        defaultValue: ""
    }

    StringSetting {
        settingKey: "githubToken"
        label: "GitHub-Token"
        description: "Optional, gegen das Limit von 60 Anfragen/Stunde. Nur Lesezugriff auf öffentliche Repos nötig."
        placeholder: "github_pat_…"
        defaultValue: ""
    }

    ToggleSetting {
        settingKey: "includePrerelease"
        label: "Beta-/Alpha-Versionen"
        description: "Vorabversionen bei Suche und Updates berücksichtigen. Pro Addon im aufgeklappten Eintrag änderbar."
        defaultValue: false
    }

    StyledText {
        width: parent.width
        text: "Installationen"
        font.pixelSize: Theme.fontSizeLarge
        font.weight: Font.Bold
        color: Theme.surfaceText
    }

    ListSettingWithInput {
        settingKey: "customPaths"
        label: "Eigene WoW-Pfade"
        description: "Zusätzlich zur automatischen Suche (Lutris, ~/Games, Steam/Proton, Bottles, Wine). WoW-Ordner, Flavor-Ordner (z. B. _retail_) oder AddOns-Ordner."
        defaultValue: []
        fields: [
            {
                id: "path",
                label: "Pfad",
                placeholder: "~/Games/battlenet/drive_c/Program Files (x86)/World of Warcraft",
                width: 420,
                required: true
            }
        ]
    }

    SelectionSetting {
        settingKey: "checkInterval"
        label: "Automatisch auf Updates prüfen"
        description: "Zahl in der Leiste zeigt verfügbare Updates. Installiert nichts selbstständig."
        options: [
            {
                label: "Aus",
                value: "0"
            },
            {
                label: "Stündlich",
                value: "1"
            },
            {
                label: "Alle 6 Stunden",
                value: "6"
            },
            {
                label: "Täglich",
                value: "24"
            }
        ]
        defaultValue: "6"
    }

    ToggleSetting {
        settingKey: "notifyUpdates"
        label: "Benachrichtigen"
        description: "Hinweis einblenden, wenn die automatische Prüfung neue Updates findet."
        defaultValue: true
    }

    ToggleSetting {
        settingKey: "autoUpdate"
        label: "Automatisch aktualisieren"
        description: "Gefundene Updates direkt installieren (ignorierte Addons ausgenommen). Jede Version bleibt für „Zurückrollen“ gesichert; im laufenden Spiel wirkt ein Update erst nach /reload."
        defaultValue: false
    }

    ToggleSetting {
        settingKey: "wtfBackupBeforeUpdate"
        label: "WTF vor „Alle aktualisieren“ sichern"
        description: "Sichert Einstellungen und SavedVariables als ZIP, bevor mehrere Addons aktualisiert werden (letzte 5 bleiben)."
        defaultValue: true
    }

    StyledText {
        width: parent.width
        text: "Sicherungen"
        font.pixelSize: Theme.fontSizeLarge
        font.weight: Font.Bold
        color: Theme.surfaceText
    }

    StyledText {
        width: parent.width
        wrapMode: Text.WordWrap
        color: Theme.surfaceVariantText
        font.pixelSize: Theme.fontSizeSmall
        text: "Vor jedem Update/Entfernen wird der vorherige Stand gesichert (eine Version pro Addon, für „Zurückrollen“ und den Papierkorb). WTF-Sicherungen bleiben hiervon unberührt. " + root.backupInfo
    }

    DButton {
        text: root.confirmClear ? "Wirklich alle löschen? Papierkorb und Zurückrollen gehen verloren" : "Alle Sicherungen löschen"
        iconName: "delete_sweep"
        variant: root.confirmClear ? "filled" : "tonal"
        danger: true
        onClicked: {
            if (!root.confirmClear) {
                root.confirmClear = true;
                confirmReset.restart();
                return;
            }
            root.confirmClear = false;
            root.loadBackups(true);
        }
    }

    Timer {
        id: confirmReset

        interval: 5000
        onTriggered: root.confirmClear = false
    }
}
