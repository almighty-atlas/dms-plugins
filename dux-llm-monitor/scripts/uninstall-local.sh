#!/usr/bin/env bash
set -euo pipefail
source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
config_root=${XDG_CONFIG_HOME:-$HOME/.config}
removed=false
for base in "$config_root/dms" "$config_root/DankMaterialShell"; do
    link=$base/plugins/duxLlmMonitor
    if [[ -L "$link" && $(readlink -f -- "$link") == "$source_dir" ]]; then
        if output=$(dms ipc call plugins disable duxLlmMonitor 2>&1); then
            if [[ "$output" == *FAILED* || "$output" == ERROR:* ]]; then printf '%s\n' "$output" >&2; exit 2; fi
        else
            echo 'DMS nicht erreichbar; entferne nur den eigenen Symlink.' >&2
        fi
        rm -- "$link"
        printf 'Entfernt: %s\n' "$link"
        removed=true
    elif [[ -e "$link" || -L "$link" ]]; then
        printf 'Fremde Installation bleibt erhalten: %s\n' "$link" >&2
    fi
done
if $removed; then
    if ! dms ipc call plugin-scan scan; then
        echo 'Symlink entfernt; in DMS Plugins erneut scannen.' >&2
    fi
fi
printf '%s\n' 'Quellcode und persönliche Plugin-Einstellungen bleiben erhalten.'
