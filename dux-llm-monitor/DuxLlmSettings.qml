import QtQuick
import qs.Common
import qs.Modules.Plugins
import "lib" as Local
import "lib/Data.js" as Data
import "providers/Ollama.js" as Ollama
import "providers/LlamaCpp.js" as Llama

PluginSettings {
    id: root
    pluginId: "duxLlmMonitor"
    property var draft: Data.defaults()
    property string message: ""
    property bool testing: false
    function reload() { draft = JSON.parse(JSON.stringify(loadValue("config", Data.defaults()))); }
    function save(candidate) {
        if (!pluginService) { message = "Plugin-Einstellungsdienst nicht verfügbar"; return false; }
        try {
            const c = Data.config(candidate);
            saveValue("config", c); draft = c; message = "Gespeichert; Änderungen sind sofort wirksam.";
            return true;
        } catch (e) { message = e.message; return false; }
    }
    function change(key, value) {
        const c = JSON.parse(JSON.stringify(draft)); c[key] = value; save(c);
    }
    function test(server) {
        if (testing) return;
        try { server.url = Data.url(server.url); }
        catch (e) { message = e.message; return; }
        testing = true; message = "Verbindung wird geprüft …";
        const get = function(path, callback, raw) { http.request("GET", server.url + path, null, callback, raw, (root.draft.timeout || 5) * 1000); };
        (server.type === "ollama" ? Ollama : Llama).poll(server, get, function(e, data) {
            root.testing = false;
            root.message = e ? "Verbindungstest: " + e.message : "Verbindung erfolgreich · " + data.mode + " · " + data.models.length + " Modelle";
        });
    }
    Component.onCompleted: reload()
    onPluginServiceChanged: reload()
    Column {
        width:parent.width
        spacing:12
        function loadValue() { root.reload(); }
        Local.HttpClient { id:http }
        Text { text:"Dux LLM Monitor"; color:Theme.surfaceText; font.pixelSize:Theme.fontSizeLarge; font.bold:true }
        Text { width:parent.width; text:"Mehrere lokale oder ausdrücklich konfigurierte HTTP(S)-Server. Keine Zugangsdaten in URLs; Authentifizierung wird im MVP nicht gespeichert."; color:Theme.surfaceVariantText; wrapMode:Text.Wrap }
        Text { width:parent.width; text:root.message; color:Theme.primary; wrapMode:Text.Wrap; textFormat:Text.PlainText }
        Repeater {
            model:root.draft.servers
            Rectangle {
                id:editor
                required property var modelData
                required property int index
                width:parent.width; height:fields.implicitHeight + 24
                radius:10; color:Theme.surfaceVariant
                function value() { return {id:modelData.id, name:serverName.text, url:serverUrl.text, type:backend.type, enabled:enabledToggle.selected}; }
                Column {
                    id:fields
                    x:12; y:12; width:parent.width - 24; spacing:8
                    Local.Field { id:serverName; width:parent.width; label:"Anzeigename"; text:editor.modelData.name }
                    Local.Field { id:serverUrl; width:parent.width; label:"HTTP(S)-Adresse"; text:editor.modelData.url }
                    Flow {
                        width:parent.width; spacing:8
                        Local.ActionButton { id:backend; property string type:editor.modelData.type; text:type === "ollama" ? "Typ: Ollama" : "Typ: llama.cpp"; onClicked:type = type === "ollama" ? "llamacpp" : "ollama" }
                        Local.ActionButton { id:enabledToggle; property bool selected:editor.modelData.enabled; text:selected ? "Aktiviert" : "Deaktiviert"; onClicked:selected = !selected }
                    }
                    Flow {
                        width:parent.width; spacing:8
                        Local.ActionButton {
                            text:"Speichern"
                            onClicked: { const c = JSON.parse(JSON.stringify(root.draft)); c.servers[editor.index] = editor.value(); root.save(c); }
                        }
                        Local.ActionButton { text:root.testing ? "Prüft …" : "Verbindung testen"; enabled:!root.testing; onClicked:root.test(editor.value()) }
                        Local.ActionButton {
                            text:"Entfernen"
                            onClicked: { const c = JSON.parse(JSON.stringify(root.draft)); c.servers.splice(editor.index, 1); root.save(c); }
                        }
                    }
                }
            }
        }
        Local.ActionButton {
            text:"Server hinzufügen"
            onClicked: {
                const c = JSON.parse(JSON.stringify(root.draft));
                c.servers.push({id:"server-" + Date.now(), name:"Neuer Server", type:"ollama", url:"http://127.0.0.1:11434", enabled:false});
                root.save(c);
            }
        }
        Local.Field { id:intervalField; width:parent.width; label:"Polling-Intervall (5–60 Sekunden)"; text:String(root.draft.interval) }
        Local.Field { id:timeoutField; width:parent.width; label:"HTTP-Timeout (1–30 Sekunden)"; text:String(root.draft.timeout) }
        Local.ActionButton {
            text:"Monitoring speichern"
            onClicked: {
                const i = Number(intervalField.text), t = Number(timeoutField.text);
                if (!isFinite(i) || i < 5 || i > 60 || !isFinite(t) || t < 1 || t > 30) { root.message = "Intervall 5–60 und Timeout 1–30 Sekunden eingeben."; return; }
                const c = JSON.parse(JSON.stringify(root.draft)); c.interval = i; c.timeout = t; root.save(c);
            }
        }
        Flow {
            width:parent.width; spacing:8
            Local.ActionButton { text:"Modellanzahl: " + (root.draft.showCount ? "An" : "Aus"); onClicked:root.change("showCount", !root.draft.showCount) }
            Local.ActionButton { text:"Aktive hervorheben: " + (root.draft.highlightActive ? "An" : "Aus"); onClicked:root.change("highlightActive", !root.draft.highlightActive) }
            Local.ActionButton { text:"Speicher: " + (root.draft.showMemory ? "An" : "Aus"); onClicked:root.change("showMemory", !root.draft.showMemory) }
            Local.ActionButton { text:"Kompakt: " + (root.draft.compact ? "An" : "Aus"); onClicked:root.change("compact", !root.draft.compact) }
        }
    }
}
