// Execute the exact production QML JS adapters, resolving their .import directives.
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const cache = new Map();
module.exports = function load(file) {
    file = path.resolve(file);
    if (cache.has(file)) return cache.get(file);
    const context = vm.createContext({console, Date, JSON, Math, isFinite, encodeURIComponent});
    let source = fs.readFileSync(file, 'utf8').replace(/^\.import "([^"]+)" as (\w+)\s*$/mg, (_, ref, name) => {
        context[name] = load(path.resolve(path.dirname(file), ref));
        return '';
    });
    vm.runInContext(source, context, {filename:file});
    cache.set(file, context);
    return context;
};
