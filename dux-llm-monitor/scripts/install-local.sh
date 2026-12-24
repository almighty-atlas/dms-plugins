#!/usr/bin/env bash
set -euo pipefail
source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
version=$(dms version 2>/dev/null | head -n1) || { echo 'DMS fehlt oder Version nicht lesbar.' >&2; exit 1; }
config_root=${XDG_CONFIG_HOME:-$HOME/.config}
modern=$config_root/dms
legacy=$config_root/DankMaterialShell
if [[ -e "$modern" && -e "$legacy" && $(readlink -f -- "$modern") != "$(readlink -f -- "$legacy")" ]]; then
    echo 'Zwei unabhängige DMS-Konfigurationen gefunden; keine Installation vorgenommen.' >&2; exit 1
fi
if [[ -d "$modern" ]]; then target_root=$modern
elif [[ -d "$legacy" ]]; then target_root=$legacy
elif [[ "$version" =~ v?2\. ]]; then target_root=$modern
else target_root=$legacy; fi
plugin_dir=$target_root/plugins
link=$plugin_dir/duxLlmMonitor
if [[ -e "$link" || -L "$link" ]]; then
    [[ -L "$link" && $(readlink -f -- "$link") == "$source_dir" ]] || { echo "Fremde Installation bleibt erhalten: $link" >&2; exit 1; }
else
    mkdir -p -- "$plugin_dir"
    ln -s -- "$source_dir" "$link"
fi
printf 'Installiert: %s → %s (%s)\n' "$link" "$source_dir" "$version"
target=plugin-scan
# The public plugins target handles reload/status in 1.6 and 2.0.
# Scanning is a separate plugin-scan target in both inspected source versions.
# Prefer the documented 2.x alias only when it actually exposes scan.
if [[ "$version" =~ v?2\. ]] && dms ipc --help 2>&1 | grep -Eq '^  plugins .*\bscan\b'; then target=plugins; fi
if ! dms ipc call "$target" scan; then
    echo 'Symlink installiert; DMS-IPC nicht erreichbar. In Plugins „Scan for Plugins“ verwenden.' >&2; exit 2
fi
# Scanning is debounced by DMS; bounded wait, never restart the shell.
for attempt in 1 2 3 4 5; do
    status=$(dms ipc call "$target" list)
    if [[ "$status" == *duxLlmMonitor* ]]; then break; fi
    sleep 0.3
done
if [[ "$status" != *duxLlmMonitor* ]]; then echo 'DMS hat das Plugin noch nicht erkannt.' >&2; exit 2; fi
reload=$(dms ipc call "$target" reload duxLlmMonitor)
printf '%s\n' "$reload"
if [[ "$reload" == ERROR:* ]]; then exit 2; fi
dms ipc call "$target" list
printf '%s\n' 'In DMS → Plugins aktivieren und zur DankBar hinzufügen, falls noch nicht konfiguriert.'
