const {test} = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const load = require('./load-qml-js.cjs');
const root = path.resolve(__dirname, '..');
const Data = load(root + '/lib/Data.js');
const Ui = load(root + '/Views/Ui.js');
const O = load(root + '/providers/Ollama.js');
const L = load(root + '/providers/LlamaCpp.js');
const Monitor = load(root + '/lib/Monitor.js');
const of = require('./fixtures/ollama.json');
const lf = require('./fixtures/llamacpp.json');
const base = process.env.MOCK_URL;
function server(type, mode, id=mode) {return {id, name:id, type, url:base+'/'+mode, enabled:true};}
function transport() {
    const live = new Set(); let count=0;
    return {
        get count(){return count}, get live(){return live.size},
        request(method,url,body,cb,raw=false,timeout=500) {
            const ctl=new AbortController(); live.add(ctl); count++;
            let cancelled=false;
            const timer=setTimeout(()=>ctl.abort(), timeout);
            fetch(url,{method,body:body===null?undefined:JSON.stringify(body),signal:ctl.signal,headers:{'Content-Type':'application/json'}})
                .then(async r=>{
                    if(!r.ok) throw {status:r.status,message:'HTTP '+r.status};
                    const text=await r.text();
                    if(raw) return text;
                    try{return JSON.parse(text)}catch(_){throw {status:r.status,message:'Ungültige JSON-Antwort'}};
                }).then(v=>{if(!cancelled) cb(null,v)},e=>{if(!cancelled) cb({status:e.status||0,message:e.message||'Zeitüberschreitung'},null)})
                .finally(()=>{clearTimeout(timer);live.delete(ctl)});
            ctl.cancel=()=>{cancelled=true;ctl.abort()};
        },
        cancelAll(){for(const c of live)c.cancel();live.clear()}
    };
}
function poll(s,timeout=500){return new Promise(resolve=>{
    const t=transport();
    (s.type==='ollama'?O:L).poll(s,(p,cb,raw)=>t.request('GET',s.url+p,null,cb,raw,timeout),(e,data)=>resolve({e,data}));
});}
async function until(f){for(let i=0;i<150;i++){if(f())return;await new Promise(r=>setTimeout(r,10));}throw Error('Timed out waiting for state');}

test('Ollama: empty, one, multiple loaded, version and installed list',async()=>{
    for(const [mode,count] of [['empty',0],['one',1],['multiple',2]]){
        const {e,data}=await poll(server('ollama','ollama-'+mode));assert.equal(e,null);assert.equal(data.models.filter(Data.loaded).length,count);assert.equal(data.version,'test-0.1');
    }
});
test('Ollama: partial GPU, zero, invalid memory, unknown inference, expired time',()=>{
    const s=server('ollama','ollama-one');const m=O.normalize(s,of.tags,of.one)[0];
    assert.equal(m.ramBytes,400);assert.equal(m.vramBytes,600);assert.equal(m.activity,'unknown');assert.equal(m.ready,null);
    assert.equal(Data.remaining(m.expiresAt,Date.now()),0);assert.equal(m.quantization,'Q4_K_M');assert.equal(m.parameterSize,'8B');
    const a=O.normalize(s,of.tags,of.invalid);assert.equal(a[0].memoryBytes,null);assert.equal(a[0].vramBytes,null);assert.equal(a[1].memoryBytes,null);assert.equal(a[2].memoryBytes,0);assert.equal(a[2].ramBytes,0);assert.equal(a[3].vramBytes,null);
    assert.equal(Data.remaining(null,Date.now()),null);
});
test('HTTP: offline, timeout, malformed JSON and status errors',async()=>{
    const offline=server('ollama','offline');offline.url='http://127.0.0.1:1';
    for(const [s,timeout] of [[offline,80],[server('ollama','slow'),20],[server('ollama','bad'),500],[server('llamacpp','error'),500]]){
        const {e}=await poll(s,timeout);assert.ok(e);assert.equal(typeof e.message,'string');
    }
});
test('llama.cpp: single ready/loading/sleeping; optional metrics absent; no control',async()=>{
    for(const [mode,state] of [['single','ready'],['single-loading','loading'],['single-sleep','sleeping'],['single-no-metrics','ready']]){
        const {e,data}=await poll(server('llamacpp',mode));assert.equal(e,null);assert.equal(data.mode,'single');const m=data.models[0];assert.equal(m.state,state);assert.equal(m.canLoad,false);assert.equal(m.canUnload,false);
        if(mode==='single') {assert.equal(m.activeSlots,0);assert.equal(m.activity,'idle');}
        if(mode==='single-no-metrics') assert.equal(m.activeSlots,null);
    }
});
test('llama.cpp router: multiple loaded, loading, sleeping, unloaded, downloading, failed',async()=>{
    const {e,data}=await poll(server('llamacpp','router'));assert.equal(e,null);assert.equal(data.mode,'router');
    assert.equal(data.models.filter(Data.loaded).length,2);
    assert.deepEqual(Array.from(data.models,m=>m.state),['loaded','loaded','sleeping','unloaded','loading','downloading','failed','incomplete']);
    assert.equal(data.models[0].activeSlots,1);assert.equal(data.models[0].activity,'processing');assert.equal(data.models[3].canLoad,true);assert.equal(data.models[5].canLoad,false);assert.equal(data.models[6].canLoad,false);
    const ambiguous=await poll(server('llamacpp','router-ambiguous'));assert.ok(ambiguous.e);
});
test('slot normalization: active, idle, unavailable and invalid values',()=>{
    const m=Data.model(server('llamacpp','single'),'m');L.applySlots(m,null);assert.equal(m.activeSlots,null);
    L.applySlots(m,[{}]);assert.equal(m.activity,'unknown');L.applySlots(m,lf.activeSlots);assert.equal(m.activeSlots,1);assert.equal(m.totalSlots,2);L.applySlots(m,lf.idleSlots);assert.equal(m.activeSlots,0);assert.equal(m.activity,'idle');
});
test('configuration: stable identity, false/zero/null, URL validation and persistence roundtrip',()=>{
    let c=Data.defaults();c.showCount=false;c.servers.push(server('ollama','ollama-empty','second'));c=Data.config(JSON.parse(JSON.stringify(c)));assert.equal(c.showCount,false);assert.equal(c.servers.length,3);
    assert.notEqual(Data.model(c.servers[0],'same').key,Data.model(c.servers[2],'same').key);
    for(const url of ['file:///tmp/x','http://u:password@host','https://host?key=x','http://host:99999','http://host/#x','http://host/%zz']) assert.throws(()=>Data.url(url));
    for(const url of ['http://127.0.0.1:11434','https://example.com/base','http://[::1]:8080']) assert.equal(Data.url(url),url);
    assert.equal(Data.config({interval:1}).interval,5);assert.equal(Data.config({interval:100}).interval,60);
    c.servers.push(c.servers[0]);assert.throws(()=>Data.config(c));
});
test('controller: merge multiple providers; backend failure isolated; no overlapping polls',async()=>{
    const t=transport();let state;const m=new Monitor.Controller(t,v=>state=v);
    m.configure({servers:[server('ollama','ollama-multiple'),server('llamacpp','router'),server('ollama','error')]});
    m.refresh();m.refresh();await until(()=>state.servers.length===3 && state.servers.every(s=>!s.polling));
    assert.equal(state.loaded,4);assert.equal(state.active,2);assert.equal(state.servers[2].reachable,false);
    assert.equal(state.servers[0].models.length,3);assert.equal(t.count,9);m.close();
});
test('controller: configuration changes ignore stale responses; close aborts outstanding work',async()=>{
    const t=transport();let state;const m=new Monitor.Controller(t,v=>state=v);
    m.configure({servers:[server('ollama','slow')]});m.configure({servers:[server('ollama','ollama-empty')]});
    await until(()=>state.servers[0].reachable===true);await new Promise(r=>setTimeout(r,450));assert.equal(state.servers[0].id,'ollama-empty');assert.equal(state.loaded,0);
    m.configure({servers:[server('ollama','slow')]});m.close();assert.equal(t.live,0);
});
test('controller: confirmation required, single-use tokens, duplicate prevention, unload verified',async()=>{
    const t=transport();let state;const m=new Monitor.Controller(t,v=>state=v);
    m.configure({servers:[server('ollama','ollama-actions')]});await until(()=>state.servers[0].reachable===true);
    let model=state.servers[0].models[0];assert.equal(model.canUnload,true);
    assert.equal(m.confirm('invented'),false);const before=t.count;
    const token=m.prepare(model.key,'unload');assert.ok(token);assert.equal(t.count,before);
    assert.equal(m.confirm(token),true);assert.equal(m.confirm(token),false);assert.equal(m.prepare(model.key,'unload'),null);
    await until(()=>!state.servers[0].polling&&!state.servers[0].busy&&state.loaded===0);assert.match(state.servers[0].result,/bestätigt/);
    model=state.servers[0].models[0];const cancelled=m.prepare(model.key,'load');m.cancelConfirmation(cancelled);assert.equal(m.confirm(cancelled),false);
    const stale=m.prepare(model.key,'load');m.configure({servers:[server('ollama','ollama-actions')]});assert.equal(m.confirm(stale),false);await until(()=>!state.servers[0].polling);
    assert.equal(m.confirm(m.prepare(state.servers[0].models[0].key,'load')),true);await until(()=>!state.servers[0].busy&&!state.servers[0].polling);assert.equal(state.loaded,1);m.close();
});
test('controller: router actions only for supported states and single-model actions impossible',async()=>{
    const t=transport();let state;const m=new Monitor.Controller(t,v=>state=v);
    m.configure({servers:[server('llamacpp','router'),server('llamacpp','single')]});await until(()=>state.servers.every(s=>!s.polling));
    assert.equal(m.prepare(state.servers[1].models[0].key,'load'),null);
    assert.equal(m.prepare(state.servers[0].models[5].key,'load'),null);
    const cold=state.servers[0].models[3];assert.equal(m.confirm(m.prepare(cold.key,'load')),true);await until(()=>!state.servers[0].busy&&!state.servers[0].polling);
    assert.equal(state.servers[0].models[3].state,'loaded');
    assert.equal(m.confirm(m.prepare(state.servers[0].models[0].key,'unload')),true);await until(()=>!state.servers[0].busy&&!state.servers[0].polling);assert.equal(state.servers[0].models[0].state,'unloaded');m.close();
});
test('controller: failed and refused actions report failure and refresh actual status',async()=>{
    for(const [type,mode] of [['ollama','ollama-action-fail'],['llamacpp','router-deny']]){
        const t=transport();let state;const m=new Monitor.Controller(t,v=>state=v);
        m.configure({servers:[server(type,mode)]});await until(()=>state.servers[0].reachable===true&&!state.servers[0].polling);
        const model=state.servers[0].models.find(x=>x.canUnload);
        assert.equal(m.confirm(m.prepare(model.key,'unload')),true);
        await until(()=>!state.servers[0].busy&&!state.servers[0].polling);
        assert.match(state.servers[0].result,type==='ollama'?/fehlgeschlagen/:/nicht bestätigt/);m.close();
    }
});
test('audit: polling uses safe endpoints, autoload=false; writes carry only confirmed mock actions',async()=>{
    const records=await (await fetch(base+'/__log')).json();
    for(const r of records){
        const p=new URL(r.path,base);
        if(r.method==='GET'){
            assert.ok(!/\/slots|\/v1\/models|\/completion|\/generate|\/models\/load|\/models\/unload/.test(p.pathname));
            if(/\/(router|single)/.test(p.pathname))assert.equal(p.searchParams.get('autoload'),'false');
            assert.equal(p.searchParams.has('reload'),false);
        } else {
            assert.ok(['/ollama-actions/api/generate','/ollama-action-fail/api/generate','/router-deny/models/unload','/router/models/load','/router/models/unload'].includes(p.pathname));
            if(p.pathname.includes('api/generate')){assert.equal(r.body.prompt,'');assert.equal(r.body.stream,false);}
        }
    }
    assert.equal(records.filter(r=>r.method==='POST').length,6);
});

test('presentation: unloaded models omit redundant unknown activity, loaded models retain it',()=>{
    const m=Data.model(server('ollama','ollama-one'),'model');m.state='unloaded';
    assert.doesNotMatch(Ui.modelDetail(m,true,Date.now()),/Aktivität unbekannt/);
    m.state='loaded';assert.match(Ui.modelDetail(m,true,Date.now()),/Aktivität unbekannt/);
    m.activity='processing';assert.match(Ui.modelDetail(m,true,Date.now()),/Verarbeitet Anfragen/);
});
