# Normalized model and server snapshot

The daemon publishes an immutable JSON snapshot through
`PluginService.setGlobalVar("duxLlmMonitor", "snapshot", snapshot)`.
Widgets bind to `getGlobalVar`; that function reads the reactive `globalVars`
property in both inspected DMS versions. `PluginGlobalVar` wraps the same map,
but its 2.0 implementation also depends on the new logging helper. No such
wrapper or deprecated shared widget is needed here.

`service` holds the one daemon-owned MonitorEngine object. Widgets request
refreshes and single-use confirmations on that object. Widgets have **no polling
timer**. The detail view's one-second timer only recalculates displayed expiry.
`configError` carries configuration validation errors. Runtime globals are not
written to disk. The sole persistent settings key is `config`, saved through
`PluginSettings.saveValue` / `PluginService.savePluginData`.

## Model fields

| Field | Meaning |
|---|---|
| `key` | `JSON.stringify([providerId, modelId])`; stable across polls |
| `providerId`, `providerType`, `serverName` | Configured server ID, `ollama` or `llamacpp`, display name |
| `modelId`, `displayName` | Backend identity and user-facing name |
| `state` | `unloaded`, `loaded`, `ready`, `loading`, `sleeping`, `downloading`, `failed`, `incomplete`, `unknown` |
| `activity` | `processing`, `idle`, or `unknown`; independent from residency |
| `installed` | Boolean or null; available locally according to a supported status response |
| `ready` | Boolean or null; Ollama `/ps` establishes residency, not readiness or activity |
| `memoryBytes` | Ollama reported `size`, not total process RSS or KV cache |
| `vramBytes` | Ollama `size_vram`; invalid or contradictory values become null |
| `ramBytes` | `size - size_vram` only when both values are valid and consistent |
| `expiresAt` | Valid Ollama ISO timestamp or null |
| `quantization`, `parameterSize` | Backend-reported metadata or null |
| `activeSlots`, `totalSlots` | llama.cpp processing request gauge / props slot count or null |
| `canLoad`, `canUnload` | Explicitly supported actions for current state |
| `lastUpdated` | Unix milliseconds of snapshot creation |
| `error` | Sanitized local diagnostic or null |

Missing values are null. Numeric zero and boolean false remain valid data.
Memory allocation percentages describe memory placement, **not GPU utilization**
or the percentage of computation done on GPU. Expiry is recomputed against the
clock and clamped at zero; it is a remaining keep-alive time, not loading duration.
Ollama loaded models have unknown inference activity. Sleeping llama.cpp models
are not counted as resident: llama.cpp documents releasing memory while asleep.

## Server fields

`id`, `name`, `type`, `url`, `mode`, `version`, `reachable`, `polling`, `busy`,
`models`, `lastUpdated`, `error`, `result`.
`reachable` is null before a check, true after a successful provider snapshot,
and false when required endpoints fail (including unsupported APIs/HTTP errors;
it does not claim a TCP connectivity diagnosis). Failed snapshots clear resident
counts instead of presenting stale measurements. Other servers keep polling.

## Provider contract

Adapters implement `poll(server, get, done)` and `action(model, verb)`.
`get(path, callback, raw)` is asynchronous; `done(error, result)` is called once.
The result contains `mode`, `models`, and optional `version`.
`action` only describes a request; only the controller sends it after confirmation.

Ollama: GET `/api/ps`, `/api/tags`, optional `/api/version`.
llama.cpp: probe GET `/models?autoload=false` and require the documented status
schema. Only 404/405 falls back to single-model `/health` and `/props`.
All llama.cpp reads include `autoload=false`. Router props/metrics are queried
only for already loaded models, with encoded `model`. No `reload` query is used.
Metrics are optional; `/slots` and `/v1/models` are deliberately not polled because
they are absent from the documented idle-safe endpoint list. `applySlots` is a
fixture-tested normalizer, not an enabled network code path.

A generation counter discards callbacks after configuration changes. The HTTP
client silently aborts old requests and destroys their deadline timers.
Per-server polling/busy flags serialize cycles and model actions. Confirmation
checks current capabilities, server mode, generation and a 60-second one-use
token. Model downloads, deletion and text completion are not implemented.
