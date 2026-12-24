function defaults() {
    return {servers: [
        {id: "ollama-local", name: "Ollama", type: "ollama", url: "http://127.0.0.1:11434", enabled: true},
        {id: "llama-local", name: "llama.cpp", type: "llamacpp", url: "http://127.0.0.1:8080", enabled: true}
    ], interval: 10, timeout: 5, showCount: true, highlightActive: true, showMemory: true, compact: false};
}
function url(value) {
    // Deliberately exclude credentials, queries and fragments from stored base URLs.
    if (typeof value !== "string") throw new Error("HTTP(S)-Adresse erforderlich");
    var s = value.trim().replace(/\/+$/, "");
    if (!/^https?:\/\/(\[[0-9a-fA-F:]+\]|[a-zA-Z0-9.-]+)(:[0-9]{1,5})?(\/[a-zA-Z0-9_~.%/-]*)?$/.test(s))
        throw new Error("Ungültige HTTP(S)-Adresse; Zugangsdaten, Query und Fragment sind nicht erlaubt");
    var port = s.match(/:(\d+)(?:\/|$)/);
    if (port && (+port[1] < 1 || +port[1] > 65535)) throw new Error("Ungültiger Port");
    if (/%(?![0-9a-fA-F]{2})/.test(s)) throw new Error("Ungültige URL-Kodierung");
    return s;
}
function config(input) {
    // QML createObject/settings can supply QVariantList, which is not a JS Array.
    var d = defaults(), c = JSON.parse(JSON.stringify(input || {})), seen = {};
    var servers = c.servers === undefined ? d.servers : c.servers;
    if (!Array.isArray(servers)) throw new Error("Serverliste erforderlich");
    d.servers = servers.map(function(s) {
        if (!s || !/^[a-zA-Z0-9_-]{1,80}$/.test(s.id) || seen[s.id]) throw new Error("Ungültige oder doppelte Server-ID");
        seen[s.id] = true;
        if (s.type !== "ollama" && s.type !== "llamacpp") throw new Error("Unbekannter Backend-Typ");
        return {id:s.id, name:String(s.name || s.id).slice(0,120), type:s.type, url:url(s.url), enabled:s.enabled !== false};
    });
    d.interval = Math.max(5, Math.min(60, number(c.interval) === null ? 10 : c.interval));
    d.timeout = Math.max(1, Math.min(30, number(c.timeout) === null ? 5 : c.timeout));
    ["showCount", "highlightActive", "showMemory", "compact"].forEach(function(k) { if (typeof c[k] === "boolean") d[k] = c[k]; });
    return d;
}
function number(n) { return typeof n === "number" && isFinite(n) && n >= 0 ? n : null; }
function model(s, id) {
    return {key:JSON.stringify([s.id, id]), providerId:s.id, providerType:s.type, serverName:s.name,
        modelId:id, displayName:id, state:"unknown", activity:"unknown", memoryBytes:null, vramBytes:null,
        ramBytes:null, expiresAt:null, quantization:null, parameterSize:null, activeSlots:null, totalSlots:null,
        canLoad:false, canUnload:false, installed:null, ready:null, lastUpdated:Date.now(), error:null};
}
function remaining(expires, now) {
    var t = typeof expires === "string" ? Date.parse(expires) : NaN;
    return isFinite(t) ? Math.max(0, Math.ceil((t - now) / 1000)) : null;
}
function bytes(n) {
    if (number(n) === null) return "unbekannt";
    if (n === 0) return "0 B";
    var u = ["B", "KiB", "MiB", "GiB", "TiB"], i = Math.min(4, Math.floor(Math.log(n) / Math.log(1024)));
    return (n / Math.pow(1024, i)).toFixed(i ? 1 : 0) + " " + u[i];
}
function loaded(m) { return m.state === "loaded" || m.state === "ready"; }
function stateText(s) {
    return ({unloaded:"Verfügbar · entladen", loading:"Lädt", loaded:"Geladen", ready:"Bereit", sleeping:"Schläft",
        downloading:"Download läuft", failed:"Fehlgeschlagen", unknown:"Unbekannt", offline:"Server offline", incomplete:"Download unvollständig"})[s] || s;
}
function detail(m, memory, now) {
    var a = [stateText(m.state), m.activity === "processing" ? "Verarbeitet Anfragen" : m.activity === "idle" ? "Keine aktiven Anfragen" : "Aktivität unbekannt"];
    if (memory) {
        if (m.memoryBytes !== null) a.push("Größe " + bytes(m.memoryBytes));
        if (m.vramBytes !== null) a.push("VRAM " + bytes(m.vramBytes));
        if (m.ramBytes !== null) a.push("RAM-Anteil " + bytes(m.ramBytes));
        if (m.memoryBytes > 0 && m.vramBytes !== null) a.push("GPU " + Math.round(m.vramBytes / m.memoryBytes * 100) + "% (Speicheranteil)");
    }
    if (m.quantization !== null) a.push(m.quantization);
    if (m.parameterSize !== null) a.push(m.parameterSize);
    if (m.activeSlots !== null) a.push("Aktive Slots: " + m.activeSlots + (m.totalSlots !== null ? "/" + m.totalSlots : ""));
    var r = remaining(m.expiresAt, now);
    if (r !== null) a.push("Haltezeit: " + r + " s");
    if (m.error) a.push(m.error);
    return a.join(" · ");
}
