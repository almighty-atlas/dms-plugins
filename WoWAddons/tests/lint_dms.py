"""Lint the plugin QML against a DMS/Dux shell source tree (read-only).

Usage: python3 WoWAddons/tests/lint_dms.py /run/user/$UID/dms-shell/<hash>
       python3 WoWAddons/tests/lint_dms.py /path/to/DankMaterialShell   (has quickshell/)
Quickshell generates the qs import metadata at runtime; qmllint needs
temporary qmldir files for those source-only modules. Requires Qt 6 qmllint.
"""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

plugin = Path(__file__).resolve().parents[1]
reference = Path(sys.argv[1])
if (reference / "quickshell").is_dir():
    reference = reference / "quickshell"
with tempfile.TemporaryDirectory(prefix="wowaddons-dms-lint-") as directory:
    target = Path(directory) / "qs"
    shutil.copytree(reference, target, symlinks=False, ignore=shutil.ignore_patterns("PLUGINS", "assets", "translations"))
    for path in [target, *target.rglob("*")]:
        path.chmod(0o755 if path.is_dir() else 0o644)
    for folder in [target, *(p for p in target.rglob("*") if p.is_dir())]:
        files = list(folder.glob("*.qml"))
        if not files or (folder / "qmldir").exists():
            continue
        suffix = ".".join(folder.relative_to(target).parts)
        lines = ["module qs" + ("." + suffix if suffix else "")]
        for file in files:
            if file.stem[0].isupper():
                singleton = "singleton " if "pragma Singleton" in file.read_text() else ""
                lines.append(f"{singleton}{file.stem} 1.0 {file.name}")
        (folder / "qmldir").write_text("\n".join(lines) + "\n")
    command = ["/usr/lib/qt6/bin/qmllint", "-I", directory, str(plugin / "Widget.qml"),
               str(plugin / "Settings.qml"), *map(str, sorted((plugin / "components").glob("*.qml")))]
    result = subprocess.run(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    print(result.stdout, end="")
    if result.returncode or "Warning:" in result.stdout or "Error:" in result.stdout:
        raise SystemExit(result.returncode or 1)
    print("PASS: plugin QML lint against shell source interfaces")
