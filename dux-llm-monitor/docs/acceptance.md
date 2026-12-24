# Local acceptance — 2026-10-22

## Executed evidence

State at the time of this acceptance: separate, uncommitted repository. The plugin has
been part of `dms-plugins` since 2026-12-24.

Versions observed:

- `dms version`: `dms v1.6.3`
- `qs --version`: `Quickshell 0.3.2`
- `qmake6 -query QT_VERSION`: `6.12.0`
- QtTest runtime independently reported Qt 6.12.0.

Final full test command:

```sh
DMS_PLUGIN_SCHEMA=/tmp/plugin-schema.json python3 dux-llm-monitor/tests/run.py
```

The schema was downloaded directly from the official current Dux repository.
Results:

- 13 Node provider/controller tests passed against real loopback HTTP mocks.
- 8 QtTest checks passed (6 test functions plus init/cleanup), using real Qt 6
  `XMLHttpRequest` and production QML. The host is a documented DMS contract double.
- HTTP audit: 145 mock requests, 8 explicitly confirmed mock POST operations
  (including intentionally rejected/failed actions); no polling writes,
  completion, download, `/slots`, `/v1/models`, or `reload` query.
- Timer regression exercised 5-second polling, destroy/recreate and another
  full stopped interval: one active timer, no requests from the destroyed engine.
- Qt 6 `qmllint` passed all production QML with only unqualified-access and
  unused-import style diagnostics disabled, using test host contracts.
- `bash -n scripts/install-local.sh scripts/uninstall-local.sh` passed.
- Four isolated installer/uninstaller tests passed: idempotence, ownership
  protection (including broken foreign symlinks), migration symlinks and refusal
  of independent old/new configurations.

Actual desktop installation commands:

```sh
./dux-llm-monitor/scripts/install-local.sh
dms ipc call plugins enable duxLlmMonitor
dms ipc call plugins status duxLlmMonitor
```

The installation script was run repeatedly, preserving the same symlink:

```text
~/.config/DankMaterialShell/plugins/duxLlmMonitor
  -> <checkout>/dux-llm-monitor
```

`plugin-scan list` returned `duxLlmMonitor loaded composite Dux LLM Monitor`.
`plugins status duxLlmMonitor` returned `loaded`. The running DMS log reported
the daemon loading and both bar hosts registering the component, with no
plugin-related ReferenceError/TypeError or compilation/load error in the
inspected log. This is component registration, **not proof of a placed pill**.
`widget list` did not contain this plugin because it has not been placed in the
user's bar layout. The layout was not rewritten.

Read-only real backend command:

```sh
python3 dux-llm-monitor/scripts/probe-local.py
```

Result: Ollama reachable, two installed models, zero loaded; inference activity
unknown. llama.cpp port 8080 unavailable (connection failure). No real model
was loaded, unloaded, downloaded or queried for text completion.

## Source-level compatibility evidence

Checked official current source at Dux commit
`0aab0ec09b59d07f5238bcb8a735b1fab0391581`, the `v1.6.3` tag and installed runtime
sources. Reviewed the official ExampleCompositePlugin, schema, PluginComponent,
PluginSettings, PluginService, PluginGlobalVar and PluginPopout contracts.

The single-daemon lifecycle, `components` manifest map, settings/global-variable
APIs and `parentPopout.shouldBeVisible` hook exist in both inspected generations.
The 2.0 shared-widget migration uses `qs.DCommon.Widgets` and new `D*` names.
This plugin avoids deprecated wrappers using theme-colored QtQuick primitives.
The current source still provides `plugin-scan scan`, alongside public
`plugins reload/list/status`; the installer checks advertised scan aliases.

## Explicitly unperformed checks

- No Dux 2.0 process was installed or launched; 2.0 compatibility is source-level.
- No real llama.cpp server or real model-control operation was exercised.
- No desktop screenshot/visual inspection or native mouse/keyboard automation:
  the current control surface does not expose native desktop interaction.
- Real display scaling, vertical-bar placement and light/dark visual appearance
  remain unverified. Production QML was exercised offscreen with theme contracts.
- Settings survived component reconstruction in the host test; an actual DMS
  settings edit followed by process restart was not performed. Persistence uses
  the inspected official DMS save/load APIs, not plugin-owned file writes.

## One remaining manual acceptance step

In DMS's DankBar editor, add **Dux LLM Monitor** and click the pill to verify the
rendered popup on the real desktop. Expected: Ollama reachable with two available
models and no resident models; llama.cpp offline without blocking Ollama. This
step requires no model load/unload action.
