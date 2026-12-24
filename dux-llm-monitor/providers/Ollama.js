.import "../lib/Data.js" as Data
function normalize(s, tags, ps) {
    if (!tags || !Array.isArray(tags.models) || !ps || !Array.isArray(ps.models)) throw new Error("Ungültige Ollama-Modellliste");
    var result = [], index = {};
    tags.models.forEach(function(t) {
        var id = t.model || t.name;
        if (typeof id !== "string" || !id) return;
        var m = Data.model(s, id), d = t.details || {};
        m.installed = true; m.state = "unloaded"; m.ready = false; m.canLoad = true;
        m.memoryBytes = Data.number(t.size); m.quantization = d.quantization_level || null; m.parameterSize = d.parameter_size || null;
        index[id] = m; result.push(m);
    });
    ps.models.forEach(function(p) {
        var id = p.model || p.name;
        if (typeof id !== "string" || !id) return;
        var m = index[id];
        if (!m) { m = Data.model(s, id); result.push(m); }
        var d = p.details || {};
        m.state = "loaded"; m.ready = null; m.canLoad = false; m.canUnload = true;
        m.memoryBytes = Data.number(p.size); m.vramBytes = Data.number(p.size_vram);
        if (m.memoryBytes !== null && m.vramBytes !== null) {
            if (m.vramBytes <= m.memoryBytes) m.ramBytes = m.memoryBytes - m.vramBytes;
            else m.vramBytes = null; // Contradictory data must not produce negative RAM.
        }
        m.quantization = d.quantization_level || m.quantization; m.parameterSize = d.parameter_size || m.parameterSize;
        m.expiresAt = typeof p.expires_at === "string" && isFinite(Date.parse(p.expires_at)) ? p.expires_at : null;
    });
    return result;
}
function poll(s, get, done) {
    get("/api/ps", function(e, ps) {
        if (e) return done(e);
        get("/api/tags", function(te, tags) {
            if (te) return done(te);
            var models;
            try { models = normalize(s, tags, ps); } catch (_) { return done({message:"Ungültige Ollama-Modellliste"}); }
            get("/api/version", function(ve, version) {
                done(null, {mode:"ollama", models:models, version:!ve && typeof version.version === "string" ? version.version : null});
            });
        });
    });
}
function action(m, verb) {
    if ((verb === "load" && !m.canLoad) || (verb === "unload" && !m.canUnload)) throw new Error("Aktion nicht verfügbar");
    if (verb !== "load" && verb !== "unload") throw new Error("Ungültige Aktion");
    var body = {model:m.modelId, prompt:"", stream:false};
    if (verb === "unload") body.keep_alive = 0;
    return {path:"/api/generate", body:body};
}
