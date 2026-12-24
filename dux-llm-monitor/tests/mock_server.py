"""Loopback-only fixtures. No forwarding, downloads, inference or real model actions."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

FIXTURES = Path(__file__).parent / 'fixtures'
OLLAMA = json.loads((FIXTURES / 'ollama.json').read_text())
LLAMA = json.loads((FIXTURES / 'llamacpp.json').read_text())


class MockServer(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self):
        super().__init__(('127.0.0.1', 0), Handler)
        self.requests = []
        self.loaded = {}
        self.router_states = {}
        self.lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def respond(self, status, data, raw=False):
        payload = data.encode() if raw else json.dumps(data).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'text/plain' if raw else 'application/json')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        parsed = urlsplit(self.path)
        if parsed.path == '/__log':
            with self.server.lock:
                records = list(self.server.requests)
            return self.respond(200, records)
        parts = parsed.path.split('/')
        mode, endpoint = parts[1], '/' + '/'.join(parts[2:])
        with self.server.lock:
            self.server.requests.append({'method': 'GET', 'path': self.path})
        if mode == 'slow':
            time.sleep(0.4)
            return self.respond(200, OLLAMA['empty'])
        if mode == 'bad':
            return self.respond(200, '{broken', raw=True)
        if mode == 'error':
            return self.respond(500, {'error': 'fixture'})
        if mode.startswith('ollama'):
            if endpoint == '/api/version':
                return self.respond(200, {'version': 'test-0.1'})
            if endpoint == '/api/tags':
                return self.respond(200, OLLAMA['tags'])
            if endpoint == '/api/ps':
                name = mode.partition('-')[2] or 'one'
                if mode in self.server.loaded:
                    return self.respond(200, OLLAMA['one'] if self.server.loaded[mode] else OLLAMA['empty'])
                return self.respond(200, OLLAMA.get(name, OLLAMA['one']))
        if mode in ('router', 'router-ambiguous', 'router-deny'):
            if endpoint == '/models':
                data = json.loads(json.dumps(LLAMA['router']))
                for model in data['data']:
                    if model['id'] in self.server.router_states:
                        model['status'] = {'value': self.server.router_states[model['id']]}
                return self.respond(200, {'data': [{'id': 'unknown'}]} if mode == 'router-ambiguous' else data)
            if endpoint == '/props':
                if parse_qs(parsed.query).get('model') == ['beta']:
                    return self.respond(404, {})
                return self.respond(200, LLAMA['props'])
            if endpoint == '/metrics':
                return self.respond(200, 'llamacpp:requests_processing 1\n', raw=True)
        if mode.startswith('single'):
            if endpoint == '/models':
                return self.respond(404, {})
            if endpoint == '/health':
                return self.respond(503 if mode == 'single-loading' else 200, {'status': 'ok'})
            if endpoint == '/props':
                props = dict(LLAMA['props'])
                props['is_sleeping'] = mode == 'single-sleep'
                return self.respond(200, props)
            if endpoint == '/metrics':
                if mode == 'single-no-metrics':
                    return self.respond(404, {})
                return self.respond(200, 'llamacpp:requests_processing 0\n', raw=True)
        return self.respond(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
        with self.server.lock:
            self.server.requests.append({'method': 'POST', 'path': self.path, 'body': body})
        mode = self.path.split('/')[1]
        if mode == 'ollama-action-fail':
            return self.respond(500, {})
        if mode == 'router-deny':
            return self.respond(200, {'success': False})
        if self.path.endswith('/api/generate'):
            if body.get('prompt') != '' or body.get('stream') is not False:
                return self.respond(400, {})
            self.server.loaded[mode] = body.get('keep_alive') != 0
            return self.respond(200, {'done': True, 'response': ''})
        if self.path in ('/router/models/load', '/router/models/unload'):
            self.server.router_states[body['model']] = 'unloaded' if self.path.endswith('/unload') else 'loaded'
            return self.respond(200, {'success': True})
        return self.respond(405, {})


def start():
    server = MockServer()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server
