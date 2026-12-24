# Dux LLM Monitor

Native MIT-licensed DMS composite plugin for monitoring multiple explicitly
configured Ollama and llama.cpp servers. Written in QML/JavaScript; no external
monitoring process, Python service, model download, or DMS core modification.

## Features

- One persistent daemon shared by every bar/monitor; asynchronous HTTP with
  per-request deadlines, cancellation, independent server polling and safe reloads.
- Horizontal/vertical DankBar pills, resident/processing counts and distinct
  online/partial-outage/offline indicators (with separate initial-check state).
- Screen-height-bounded, internally scrollable detail popup with opaque theme
  surfaces and compact model cards grouped by server, live remaining keep-alive time,
  available/loaded models, memory metadata and honest unknown values.
- Ollama installed and resident models, version, quantization, parameter size,
  reported VRAM and derived host-memory portion. Ollama activity remains unknown.
- llama.cpp single-model readiness/loading/sleeping and router lifecycle states.
  Optional idle-safe Prometheus metrics supply active processing counts.
- Explicit, single-use confirmation before load/unload, busy state, sanitized
  results and a fresh status query after the action. Single-model llama.cpp has
  no model-control buttons. Downloads, deletion and completion are not offered.
- Native plugin settings: independently named servers (including duplicate backend
  types), enable/disable, edit/save/remove, read-only connection tests, polling
  5–60 seconds, timeout 1–30 seconds, count/highlight/memory/compact toggles.
- Configuration changes apply immediately through DMS's persistent settings API.

## Compatibility and prerequisites

| Environment | Evidence |
|---|---|
| DMS 1.6.3 | Installed and enabled through live IPC; composite/daemon loaded without plugin QML errors |
| Quickshell 0.3.2 / Qt 6.12.0 | Installed versions; real Qt 6 offscreen XHR and UI contract tests executed |
| Dux Shell 2.0+ | Manifest, lifecycle, state and popup APIs checked against official current source; **no 2.0 runtime test** |
| Ollama, local | Read-only real probe: reachable, 2 installed, 0 loaded; no real model actions executed |
| llama.cpp | Single/router behavior tested with local HTTP fixtures; no server reachable on local port 8080 during acceptance |

Requires DMS >=1.6.0 with its supported Quickshell/Qt 6, and an HTTP(S) backend.
CachyOS/Arch and Hyprland need no plugin-specific compositor configuration.
GPU monitoring uses backend reports, independent of ROCm/Vulkan. No GPU CLI is
required and no utilization or inference-rate measurements are invented.

For cross-version support, controls are small QtQuick primitives using DMS
`Theme` colors; the shell's `PluginComponent`/`PluginSettings` provide integration.
The plugin does not import deprecated `DankButton` wrappers or require the new
2.0-only `DButton` module. Composite plugins have been supported since DMS 1.5.

## Local installation

Keep this directory at a permanent location, then run:

```sh
./scripts/install-local.sh
```

The script detects `dms version`, uses `~/.config/dms/plugins/duxLlmMonitor` on
2.x or the existing `~/.config/DankMaterialShell/plugins/duxLlmMonitor`, and
creates a development symlink. `XDG_CONFIG_HOME` is respected. Migration symlinks
are resolved; two independent configuration trees cause a refusal. Foreign
files, directories and symlinks are never replaced. Re-running is safe.

It scans and reloads without restarting DMS. The inspected 1.6.3 and current
2.0 source expose scanning as `plugin-scan scan`; public control is under
`plugins`. The script checks whether a future `plugins scan` alias is advertised
before using it. The development guide's `plugins reload`/`plugins list` work
on the installed 1.6.3 as well:

```sh
dms ipc call plugin-scan scan
dms ipc call plugins enable duxLlmMonitor
dms ipc call plugins status duxLlmMonitor
```

In DMS settings, enable **Dux LLM Monitor** and add it to the desired DankBar.
The installer intentionally does not rewrite the user's bar layout. Click the
LLM pill to open the detail view. A missing backend is a displayed offline state,
not an installation failure. If IPC is unavailable, the script exits with code
2 after preserving the installed symlink and explaining the manual scan.

## Configuration

Open Settings → Plugins → Dux LLM Monitor. Initially configured:

| Name | Type | Address |
|---|---|---|
| Ollama | Ollama | `http://127.0.0.1:11434` |
| llama.cpp | llama.cpp | `http://127.0.0.1:8080` |

Edit each server and click **Speichern**. New servers start disabled. A connection
test uses the displayed draft address without saving or performing model actions.
Monitoring interval defaults to 10 seconds and HTTP timeout to 5 seconds.
Settings are stored in the DMS-managed `plugin_settings.json` under
`duxLlmMonitor.config`; the plugin never directly edits that file.

For Ollama, enable its HTTP API using your existing installation. No special
plugin launch flags are required. Only models listed locally may be loaded.
The action is `/api/generate` with `prompt:""`, `stream:false`; unload adds
`keep_alive:0`. Normal polling never calls it.

For llama.cpp, point the plugin at your existing `llama-server`. It probes the
router's documented `/models` schema and falls back to single-model mode only
on 404/405. In single-model mode `/health` and `/props` establish readiness.
Enable the server's `--metrics` option if processing counts are desired; without
it activity stays unknown. The plugin never enables server features itself.
For router mode, configure models through your existing `--models-dir` or
`--models-preset` workflow. The plugin offers load for an available, unloaded
model and unload for loaded/sleeping instances. Transitional, failed, incomplete,
downloading or unknown states cannot be loaded by the plugin.

All llama.cpp status requests use `autoload=false`; model-specific reads are
limited to already loaded models. No `reload` query or unsafe status probe is
used. `/slots` and `/v1/models` are deliberately excluded from polling because
they are not in the documented idle-safe endpoint list. Optional metrics supply
active slots where available. A tested slot-response normalizer is retained for
future backends that establish safe semantics.

Remote servers require explicit configuration. Only HTTP(S) base URLs are
accepted; userinfo, queries and fragments are rejected. This MVP stores no
authentication tokens or passwords. Use a trusted private endpoint; an
API-key-protected backend will display its HTTP error. TLS validation remains
Qt's default. No automatic discovery, retries, downloads or file deletion.

## Tests

Prerequisites for development tests: Python 3 with `jsonschema`, Node.js with
built-in `fetch`/test runner, Qt 6 Quick/Test/Controls and `qmllint`. On Arch the
Qt tools are normally in `/usr/lib/qt6/bin`. No npm packages are required.

```sh
python3 tests/run.py
```

The runner opens a random **loopback-only** mock HTTP port. It runs the exact
production JS adapters/controller under Node and the production QML HTTP client,
engine and views with Qt 6's offscreen software backend. DMS host components are
minimal test doubles; passing these tests does not claim desktop visual QA.
Tests include periodic polling across destroy/recreate, stale response rejection,
settings reconstruction, daemon→widget data flow, every required lifecycle and
memory case, invalid JSON/status/timeout, confirmation replay/duplicate/failed
operations and an audit of every mock request. Real model actions are never
part of the tests. Installer tests use isolated config trees and a fake DMS CLI.

The default offline manifest check uses an independently maintained compatible
MVP contract. To validate against the full official Dux schema, download it and
pass its path explicitly:

```sh
curl -fL https://raw.githubusercontent.com/duxlabs-dev/dux-shell/master/quickshell/PLUGINS/plugin-schema.json -o /tmp/dms-plugin-schema.json
DMS_PLUGIN_SCHEMA=/tmp/dms-plugin-schema.json python3 tests/run.py
```

Qt 6 lint uses host contract doubles and suppresses only `unqualified` access
and unused-import style diagnostics; syntax, type and binding diagnostics remain
enabled. Real DMS compilation/load status is checked separately via IPC/logs.
No test fixtures or demo values are enabled in normal plugin operation.

Read-only probes of the two default local backends:

```sh
python3 scripts/probe-local.py
```

The probe prints counts/readiness, not model names or raw server responses.
See [local acceptance results](docs/acceptance.md) for executed checks and limits,
and [the data model](docs/data-model.md) for field semantics/provider extensions.

## Updates and removal

Update the source checkout using your normal Git workflow, then run
`./scripts/install-local.sh` again (or `dms ipc call plugins reload duxLlmMonitor`).
The symlink follows this checkout; there is no second copied installation.
No shell upgrade or package change is performed.

```sh
./scripts/uninstall-local.sh
```

Removal disables the plugin if IPC is available, removes only symlinks pointing
to this checkout, and rescans. Source code, model files and personal plugin
settings are retained. Remove any dormant bar placement in DMS's bar editor.
If DMS is offline during removal, rescan when it is running again.

## Known limits

- Desktop visual QA (including real monitor scaling, light/dark themes and bar
  placement) and Dux 2.0 runtime verification remain separate from offscreen tests.
- Authenticated endpoints, total system/GPU memory, GPU utilization, token rates,
  inference timings, and automatic model management are outside this MVP.
- llama.cpp `/metrics` is optional. Unknown activity is not reported as zero.
  Sleeping models are not counted as resident. Router detection requires the
  documented status schema; unknown server variants have control disabled.
- RAM is a difference of Ollama's reported sizes, not process RSS or a proven
  percentage of CPU computation. llama.cpp exposes no comparable reliable
  per-model memory values here; they remain null.
- An action has a bounded timeout (at least 30 seconds). A timeout can leave a
  server-side operation running; the refreshed actual state remains authoritative.
- UI refresh occurs on opening and on the configured polling interval. There is
  no reduced-background polling mode or Dash card in this MVP.
- Plugin host APIs do not expose a cross-version pill tooltip property; the
  aggregate status is visible in the popup and in the pill's indicator/counts.

## API sources

Checked on 2026-10-22 against original sources:

- [Dux Shell source](https://github.com/duxlabs-dev/dux-shell)
- [Plugin development, composite lifecycle and 2.0 migration](https://duxlabs.dev/docs/dms/plugin-development)
- [Official plugin examples and schema](https://github.com/duxlabs-dev/dux-shell/tree/master/quickshell/PLUGINS)
- [Composite example](https://github.com/duxlabs-dev/dux-shell/tree/master/quickshell/PLUGINS/ExampleCompositePlugin)
- [Dux 2.0 release and configuration migration](https://duxlabs.dev/blog/v2-0-release)
- [Ollama API](https://github.com/ollama/ollama/blob/main/docs/api.md)
- [llama.cpp server API, router and sleeping-on-idle rules](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)

DMS 2.0 source inspected at `0aab0ec09b59d07f5238bcb8a735b1fab0391581`
(current master on the check date), plus the `v1.6.3` tag and installed runtime
sources. No upstream shell code is patched or shipped with this plugin.

License: [MIT](LICENSE).
