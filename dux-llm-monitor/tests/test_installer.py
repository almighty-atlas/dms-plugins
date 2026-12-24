"""Install/uninstall against isolated configs and a fake DMS executable."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='dux-install-')
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.config = self.work / 'config'
        self.bin = self.work / 'bin'
        self.bin.mkdir()
        self.env = dict(os.environ, XDG_CONFIG_HOME=str(self.config), PATH=str(self.bin)+os.pathsep+os.environ['PATH'])
        self.fake('1.6.3')

    def fake(self, version):
        dms = self.bin / 'dms'
        dms.write_text('''#!/usr/bin/env bash
set -eu
if [[ "$1" == version ]]; then echo 'dms vVERSION'; exit; fi
if [[ "$1 $2" == 'ipc --help' ]]; then echo '  plugins enable, disable, list, reload'; exit; fi
if [[ "$1 $2" == 'ipc call' ]]; then
 case "$4" in
  list) printf 'duxLlmMonitor\\tloaded\\tcomposite\\tDux LLM Monitor\\n' ;;
  scan) echo SCAN_TRIGGERED ;;
  reload) echo 'RELOAD_TRIGGERED: duxLlmMonitor' ;;
  disable) echo 'PLUGIN_DISABLE_SUCCESS: duxLlmMonitor' ;;
  *) exit 1 ;;
 esac
 exit
fi
exit 1
'''.replace('VERSION', version))
        dms.chmod(0o755)

    def invoke(self, script, expected=0):
        result = subprocess.run([ROOT / 'scripts' / script], env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode, expected, result.stdout+result.stderr)
        return result

    def test_legacy_install_idempotence_and_uninstall(self):
        self.invoke('install-local.sh')
        link = self.config / 'DankMaterialShell/plugins/duxLlmMonitor'
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), ROOT)
        self.invoke('install-local.sh')
        self.invoke('uninstall-local.sh')
        self.assertFalse(link.exists())
        self.assertTrue(ROOT.exists())
        self.invoke('uninstall-local.sh')

    def test_modern_and_migration_symlink_single_install(self):
        self.fake('2.0.0')
        modern = self.config / 'dms'
        modern.mkdir(parents=True)
        (self.config / 'DankMaterialShell').symlink_to(modern, target_is_directory=True)
        self.invoke('install-local.sh')
        self.assertTrue((modern / 'plugins/duxLlmMonitor').is_symlink())
        self.invoke('install-local.sh')

    def test_foreign_directory_and_symlink_are_not_overwritten(self):
        link = self.config / 'DankMaterialShell/plugins/duxLlmMonitor'
        link.mkdir(parents=True)
        marker = link / 'foreign'
        marker.write_text('preserve')
        self.invoke('install-local.sh', 1)
        self.assertEqual(marker.read_text(), 'preserve')
        self.invoke('uninstall-local.sh')
        self.assertTrue(marker.exists())
        marker.unlink(); link.rmdir()
        link.symlink_to(self.work / 'missing')
        self.invoke('install-local.sh', 1)
        self.assertTrue(link.is_symlink())

    def test_independent_configs_refused(self):
        (self.config / 'dms').mkdir(parents=True)
        (self.config / 'DankMaterialShell').mkdir()
        self.invoke('install-local.sh', 1)
        self.assertFalse((self.config / 'dms/plugins').exists())


if __name__ == '__main__':
    unittest.main()
