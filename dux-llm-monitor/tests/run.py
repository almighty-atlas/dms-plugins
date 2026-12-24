#!/usr/bin/env python3
"""Run production adapters against isolated loopback HTTP fixtures, then real Qt XHR."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import sys
from mock_server import start

ROOT = Path(__file__).resolve().parents[1]


def run(args, **kwargs):
    print('+', ' '.join(map(str, args)), flush=True)
    subprocess.run(list(map(str, args)), check=True, cwd=ROOT, **kwargs)


def main():
    manifest = json.loads((ROOT / 'plugin.json').read_text())
    schema = Path(os.environ.get('DMS_PLUGIN_SCHEMA', ROOT / 'tests/fixtures/manifest-schema.json'))
    import jsonschema
    jsonschema.validate(manifest, json.loads(schema.read_text()))
    for filename in [*manifest['components'].values(), manifest['settings']]:
        assert (ROOT / filename).is_file(), filename
    print(f'PASS: manifest validated ({schema.name})', flush=True)
    server = start()
    env = dict(os.environ, MOCK_URL=f'http://127.0.0.1:{server.server_port}', QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software')
    try:
        run(['node', '--test', '--test-concurrency=1', 'tests/providers.test.cjs'], env=env)
        qmlrunner = shutil.which('qmltestrunner6') or '/usr/lib/qt6/bin/qmltestrunner'
        with tempfile.TemporaryDirectory(prefix='dux-llm-test-') as tmp:
            text = (ROOT / 'tests/tst_runtime.qml.in').read_text().replace('@MOCK_URL@', env['MOCK_URL']).replace('@LIB@', (ROOT / 'lib').as_uri()).replace('@PLUGIN@', ROOT.as_uri())
            test = Path(tmp) / 'tst_runtime.qml'
            test.write_text(text)
            run([qmlrunner, '-input', tmp, '-import', ROOT / 'tests/imports'], env=env, timeout=60)
        # Requests from both JS and Qt tests must remain confined to the mock server.
        writes = [r for r in server.requests if r['method'] != 'GET']
        assert len(writes) == 8, writes
        assert all(r['path'] in ('/ollama-actions/api/generate', '/ollama-action-fail/api/generate', '/router-deny/models/unload', '/ollama-qml-actions/api/generate', '/router/models/load', '/router/models/unload') for r in writes)
        print(f'PASS: request audit ({len(server.requests)} requests, {len(writes)} confirmed mock writes)', flush=True)
    finally:
        server.shutdown()
        server.server_close()
    run(['bash', '-n', 'scripts/install-local.sh', 'scripts/uninstall-local.sh'])
    qml_files = [*ROOT.glob('*.qml'), *ROOT.glob('lib/*.qml'), *ROOT.glob('Views/*.qml')]
    run(['/usr/lib/qt6/bin/qmllint', '--unqualified', 'disable', '--unused-imports', 'disable', '-I', ROOT / 'tests/imports', *qml_files])
    run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_installer.py', '-v'])
    print('PASS: all automated checks', flush=True)


if __name__ == '__main__':
    main()
