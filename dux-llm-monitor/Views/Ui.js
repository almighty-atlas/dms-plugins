.import "../lib/Data.js" as Data

// Presentation only: never changes provider snapshots or monitoring behavior.
function serverStatus(servers) {
    var total = servers.length;
    var failed = servers.filter(function(s) { return s.reachable === false; }).length;
    var online = servers.filter(function(s) { return s.reachable === true; }).length;
    if (!total) return {state:"empty", text:"Keine Server aktiviert", suffix:""};
    if (failed === total) return {state:"offline", text:"Alle Server nicht erreichbar", suffix:" · offline"};
    if (failed) return {state:"partial", text:"Teilweise nicht erreichbar (" + failed + "/" + total + ")", suffix:" · teils offline"};
    if (online === total) return {state:"online", text:"Alle Server erreichbar", suffix:""};
    return {state:"pending", text:"Server werden geprüft", suffix:" · prüft"};
}
function popupHeight(screenHeight, barThickness) {
    // Reserve room for bar, trigger gaps and the host's popup padding.
    return Math.max(0, Math.min(640, screenHeight - Math.max(80, barThickness + 48)));
}

function modelDetail(model, showMemory, now) {
    var fields = Data.detail(model, showMemory, now).split(" · ");
    if (model.state === "unloaded")
        fields = fields.filter(function(field) { return field !== "Aktivität unbekannt"; });
    return fields.join(" · ");
}
