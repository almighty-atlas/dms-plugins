import QtQuick

Item {
    id: root
    visible: false
    property var requests: []
    function request(method, url, body, callback, raw, timeout) {
        const xhr = new XMLHttpRequest();
        const timer = deadline.createObject(root, {interval: timeout || 5000});
        const entry = {xhr: xhr, timer: timer, finished: false};
        requests.push(entry);
        function finish(error, data, silent) {
            if (entry.finished) return;
            entry.finished = true;
            timer.stop(); timer.destroy();
            requests = requests.filter(e => e !== entry);
            if (!silent) callback(error, data);
        }
        entry.cancel = function() { finish(null, null, true); xhr.abort(); };
        timer.triggered.connect(function() {
            finish({status:0, message:"Zeitüberschreitung"}, null, false);
            xhr.abort();
        });
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE || entry.finished) return;
            if (xhr.status < 200 || xhr.status >= 300) {
                finish({status:xhr.status, message:xhr.status ? "HTTP " + xhr.status : "Server nicht erreichbar"}, null, false);
                return;
            }
            if (raw) { finish(null, xhr.responseText, false); return; }
            let data;
            try { data = JSON.parse(xhr.responseText); }
            catch (_) { finish({status:xhr.status, message:"Ungültige JSON-Antwort"}, null, false); return; }
            if (data === null || typeof data !== "object") { finish({status:xhr.status, message:"Ungültiges Antwortformat"}, null, false); return; }
            finish(null, data, false);
        };
        try {
            xhr.open(method, url);
            xhr.setRequestHeader("Accept", raw ? "text/plain" : "application/json");
            if (body !== null) xhr.setRequestHeader("Content-Type", "application/json");
            timer.start();
            xhr.send(body === null ? "" : JSON.stringify(body));
        } catch (_) { finish({status:0, message:"HTTP-Anfrage konnte nicht gestartet werden"}, null, false); }
    }
    function cancelAll() { requests.slice().forEach(e => e.cancel()); }
    Component.onDestruction: cancelAll()
    Component { id: deadline; Timer { repeat: false } }
}
