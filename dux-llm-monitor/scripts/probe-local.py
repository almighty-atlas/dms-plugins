#!/usr/bin/env python3
"""Read-only local acceptance probe; no model names or response bodies are printed."""
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def get(base, path):
    try:
        with urlopen(Request(base + path, headers={'Accept': 'application/json'}), timeout=3) as r:
            return r.status, json.loads(r.read(4 * 1024 * 1024))
    except HTTPError as e:
        return e.code, None
    except (URLError, TimeoutError, OSError):
        return 0, None
    except (ValueError, json.JSONDecodeError):
        return 200, None


def main():
    ollama = 'http://127.0.0.1:11434'
    status, ps = get(ollama, '/api/ps')
    if status == 200 and isinstance(ps, dict) and isinstance(ps.get('models'), list):
        ts, tags = get(ollama, '/api/tags')
        installed = len(tags['models']) if ts == 200 and isinstance(tags, dict) and isinstance(tags.get('models'), list) else 'unknown'
        print(f'Ollama: reachable, loaded={len(ps["models"])}, installed={installed}; activity unknown')
    else:
        print(f'Ollama: unavailable or unsupported (HTTP {status})')
    llama = 'http://127.0.0.1:8080'
    status, models = get(llama, '/models?autoload=false')
    if status == 200 and isinstance(models, dict) and isinstance(models.get('data'), list) and all(isinstance(m, dict) and isinstance(m.get('status'), dict) for m in models['data']):
        loaded = sum(m['status'].get('value') == 'loaded' for m in models['data'])
        print(f'llama.cpp: router, models={len(models["data"])}, loaded={loaded}')
    elif status in (404, 405):
        hs, health = get(llama, '/health?autoload=false')
        ps, props = get(llama, '/props?autoload=false')
        if hs == 200 and isinstance(health, dict) and health.get('status') == 'ok':
            sleeping = isinstance(props, dict) and props.get('is_sleeping') is True
            print(f'llama.cpp: single-model, {"sleeping" if sleeping else "ready"}, props HTTP {ps}')
        else:
            print(f'llama.cpp: single-model unavailable/loading (HTTP {hs})')
    else:
        print(f'llama.cpp: unavailable or unsupported (HTTP {status})')


if __name__ == '__main__':
    main()
