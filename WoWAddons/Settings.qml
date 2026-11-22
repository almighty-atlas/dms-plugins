pragma ComponentBehavior: Bound

import QtQuick
import qs.Common
import qs.Modules.Plugins
import qs.DCommon.Widgets

PluginSettings {
    id: root

    pluginId: "wowAddons"

    property string backupInfo: ""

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
        text: "WowUp Hub, TukUI und GitHub funktionieren ohne Konto. CurseForge-Updates gehen ohne Key; Suche, Links und Erkennen brauchen einen eigenen API-Key von console.curseforge.com."
    }

    StringSetting {
        settingKey: "curseforgeApiKey"
        label: "CurseForge API-Key"
        description: "Optional. Wird nur an api.curseforge.com gesendet."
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
        description: "Vorabversionen bei Suche und Updates berücksichtigen."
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
        text: "Vor jedem Update/Entfernen wird der vorherige Stand gesichert (eine Version pro Addon, für „Zurückrollen“). " + root.backupInfo
    }

    DButton {
        text: "Alle Sicherungen löschen"
        iconName: "delete_sweep"
        variant: "tonal"
        danger: true
        onClicked: root.loadBackups(true)
    }
}
