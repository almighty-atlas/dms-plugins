.import "Data.js" as Data
.import "../providers/Ollama.js" as Ollama
.import "../providers/LlamaCpp.js" as Llama
function Controller(transport, publish) {
    var self = this;
    this.transport = transport; this.publish = publish; this.generation = 0; this.states = {};
    this.cfg = Data.defaults(); this.pending = {}; this.closed = false; this.serial = 0;
    this.emit = function() {
        var list = self.cfg.servers.filter(function(s) { return s.enabled; }).map(function(s) {
            return self.states[s.id] || {id:s.id, name:s.name, type:s.type, url:s.url, reachable:null, models:[], polling:false, busy:false, error:null, mode:null, version:null, result:null, lastUpdated:null};
        });
        var loaded = 0, active = 0;
        list.forEach(function(s) { s.models.forEach(function(m) { if (Data.loaded(m)) loaded++; if (m.activity === "processing") active++; }); });
        publish(JSON.parse(JSON.stringify({servers:list, loaded:loaded, active:active, updated:Date.now()})));
    };
    this.configure = function(c) {
        var validated = Data.config(c);
        self.generation++; self.pending = {}; transport.cancelAll(); self.cfg = validated; self.states = {}; self.closed = false;
        self.emit(); self.refresh();
    };
    this.refresh = function(id) {
        if (self.closed) return;
        self.cfg.servers.forEach(function(s) { if (s.enabled && (!id || s.id === id)) self.poll(s); });
    };
    this.poll = function(s) {
        var old = self.states[s.id];
        if (old && (old.polling || old.busy)) return;
        var state = old || {id:s.id, name:s.name, type:s.type, url:s.url, models:[], reachable:null, mode:null, version:null, result:null};
        state.polling = true; state.busy = false; self.states[s.id] = state; self.emit();
        var g = self.generation;
        function get(path, cb, raw) {
            transport.request("GET", s.url + path, null, function(e, data) { if (!self.closed && g === self.generation) cb(e, data); }, raw, self.cfg.timeout * 1000);
        }
        (s.type === "ollama" ? Ollama : Llama).poll(s, get, function(e, data) {
            if (self.closed || g !== self.generation) return;
            state.polling = false; state.lastUpdated = Date.now(); state.reachable = !e;
            state.error = e ? e.message : null;
            state.models = e ? [] : data.models; state.mode = e ? null : data.mode; state.version = e ? null : data.version;
            self.emit();
        });
    };
    this.find = function(key) {
        var found = null;
        Object.keys(self.states).some(function(id) {
            var state = self.states[id];
            return state.models.some(function(m) { if (m.key === key) { found = {state:state, model:m}; return true; } return false; });
        });
        return found;
    };
    this.prepare = function(key, verb) {
        var f = self.find(key);
        if (!f || f.state.busy || f.state.polling || !f.state.reachable) return null;
        if (verb !== "load" && verb !== "unload") return null;
        if (verb === "load" ? !f.model.canLoad : !f.model.canUnload) return null;
        var token = "confirm-" + (++self.serial) + "-" + Date.now();
        self.pending[token] = {key:key, verb:verb, generation:self.generation, expires:Date.now()+60000};
        return token;
    };
    this.confirm = function(token) {
        var p = self.pending[token]; delete self.pending[token];
        if (!p || self.closed || p.generation !== self.generation || p.expires < Date.now()) return false;
        var f = self.find(p.key);
        if (!f || f.state.busy || f.state.polling || !f.state.reachable) return false;
        var s = self.cfg.servers.filter(function(x) { return x.id === f.model.providerId && x.enabled; })[0];
        if (!s || (s.type === "llamacpp" && f.state.mode !== "router")) return false;
        var request;
        try { request = (s.type === "ollama" ? Ollama : Llama).action(f.model, p.verb); } catch (_) { return false; }
        f.state.busy = true; f.state.result = "Aktion läuft …"; self.emit();
        var g = self.generation;
        transport.request("POST", s.url + request.path, request.body, function(e, data) {
            if (self.closed || self.generation !== g) return;
            var accepted = !e && data && (s.type === "ollama" ? data.done === true : data.success === true);
            f.state.busy = false;
            f.state.result = e ? "Aktion fehlgeschlagen: " + e.message : accepted ? "Server hat Aktion bestätigt; Status wird geprüft." : "Server hat Aktion nicht bestätigt.";
            self.emit(); self.poll(s);
        }, false, Math.max(30000, self.cfg.timeout * 1000));
        return true;
    };
    this.cancelConfirmation = function(token) { delete self.pending[token]; };
    this.close = function() { self.closed = true; self.generation++; self.pending = {}; transport.cancelAll(); };
}
