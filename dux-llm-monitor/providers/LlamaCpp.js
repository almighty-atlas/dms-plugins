.import "../lib/Data.js" as Data
function router(s, response) {
    if (!response || !Array.isArray(response.data)) throw new Error("Ungültige Router-Antwort");
    return response.data.map(function(r) {
        if (typeof r.id !== "string" || !r.status || typeof r.status.value !== "string") throw new Error("Router nicht eindeutig erkannt");
        var m = Data.model(s, r.id), state = r.status.failed === true ? "failed" : r.status.value;
        m.state = ["loaded", "loading", "sleeping", "downloading", "unloaded", "failed", "incomplete"].indexOf(state) >= 0 ? state : "unknown";
        m.installed = ["loaded", "sleeping", "unloaded", "loading", "failed"].indexOf(m.state) >= 0 ? true : null;
        m.ready = m.state === "loaded" ? true : m.state === "unknown" ? null : false;
        m.canLoad = m.state === "unloaded" && m.installed === true;
        m.canUnload = m.state === "loaded" || m.state === "sleeping";
        if (r.status.failed === true) m.error = "Server meldet fehlgeschlagenen Modellstart";
        return m;
    });
}
function applyProps(m, props) {
    if (!props || typeof props !== "object" || Array.isArray(props)) return;
    m.totalSlots = Data.number(props.total_slots);
    if (props.is_sleeping === true) { m.state = "sleeping"; m.ready = false; }
}
function applyMetrics(m, text) {
    var match = typeof text === "string" ? text.match(/^llamacpp:requests_processing(?:\{[^\n]*\})?\s+([0-9]+(?:\.[0-9]+)?)\s*$/m) : null;
    if (match) { m.activeSlots = +match[1]; m.activity = m.activeSlots > 0 ? "processing" : "idle"; }
}
// Available for fixture normalization. Never polled: /slots can reset idle timers.
function applySlots(m, slots) {
    if (!Array.isArray(slots) || slots.some(function(s) { return typeof s.is_processing !== "boolean"; })) return;
    m.totalSlots = slots.length; m.activeSlots = slots.filter(function(s) { return s.is_processing; }).length;
    m.activity = m.activeSlots ? "processing" : "idle";
}
function poll(s, get, done) {
    get("/models?autoload=false", function(e, response) {
        if (!e) {
            var models;
            try { models = router(s, response); } catch (_) { return done({message:"Router-Antwort nicht unterstützt; Steuerung deaktiviert"}); }
            var queue = models.filter(function(m) { return m.state === "loaded"; }), i = 0;
            function next() {
                if (i >= queue.length) return done(null, {mode:"router", models:models, version:null});
                var m = queue[i++], q = "?autoload=false&model=" + encodeURIComponent(m.modelId);
                get("/props" + q, function(pe, props) {
                    if (!pe) applyProps(m, props);
                    // Do not wake sleeping models, even to collect metrics.
                    if (m.state === "sleeping") return next();
                    get("/metrics" + q, function(me, metrics) { if (!me) applyMetrics(m, metrics); next(); }, true);
                });
            }
            next();
            return;
        }
        if (e.status !== 404 && e.status !== 405) return done(e);
        get("/health?autoload=false", function(he, health) {
            var loading = he && he.status === 503;
            if (he && !loading) return done(he);
            if (!he && (!health || health.status !== "ok")) return done({message:"Unbekannte llama.cpp-Health-Antwort"});
            get("/props?autoload=false", function(pe, props) {
                if (pe && !loading) return done(pe);
                props = pe ? {} : props;
                if (!props || Array.isArray(props) || typeof props !== "object" ||
                    (props.model_path !== undefined && typeof props.model_path !== "string") ||
                    (props.model_alias !== undefined && typeof props.model_alias !== "string"))
                    return done({message:"Ungültige llama.cpp-Properties"});
                var id = props.model_alias || props.model_path || "single-model";
                var m = Data.model(s, id);
                m.displayName = id.split("/").pop(); m.installed = true;
                m.state = loading ? "loading" : "ready"; m.ready = !loading;
                applyProps(m, props);
                if (loading || m.state === "sleeping") return done(null, {mode:"single", models:[m], version:props.build_info || null});
                get("/metrics?autoload=false", function(me, metrics) {
                    if (!me) applyMetrics(m, metrics);
                    done(null, {mode:"single", models:[m], version:props.build_info || null});
                }, true);
            });
        });
    });
}
function action(m, verb) {
    if ((verb !== "load" && verb !== "unload") || (verb === "load" ? !m.canLoad : !m.canUnload)) throw new Error("Aktion nicht verfügbar");
    return {path:"/models/" + verb, body:{model:m.modelId}};
}
