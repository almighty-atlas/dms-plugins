# UI polish after the first user visual test (DMS 1.6.3)

The popup presentation lives in `Views/`; the bar entry point remains
`DuxLlmWidget.qml`. Existing shared library files are preserved. This also avoids
DMS 1.6 reusing the old implicit QML type listing of the already loaded `lib/`
directory when new UI files are introduced. After a cached load failure, use
`dms ipc call plugin-scan reload duxLlmMonitor` to force a fresh entry component;
the public `plugins reload` can otherwise retry the cached failed component.

Scope is presentation only. Providers, endpoint selection, model actions,
confirmation, HTTP client, daemon and polling controller are unchanged.

- Popup uses opaque `surfaceContainer`; compact cards use opaque
  `surfaceContainerHigh`. Both track live theme changes, including light/dark
  palettes, without inheriting alpha from theme colors. Borders use `outline`.
- Spacing and rounding use existing `spacingXS/S/M` and `cornerRadius` tokens.
  Header details are grouped; model actions occupy the title row. Long names
  still wrap, and busy/polling controls remain disabled.
- Unloaded models omit redundant unknown activity; loaded models retain the
  distinction between unknown, idle and processing.
- Bar and popup share a presentation-only reachability summary: primary for all
  reachable, warning for partial outage, error for total outage, outline for
  initial checks/no enabled servers. Horizontal bar also labels partial/total
  outages in text. Vertical bar colors its icon with the same status.
- Height is capped at 640 logical pixels and at screen height minus space for
  the bar and popup chrome. There is no minimum height that can exceed a short
  screen. The clipped internal Flickable handles long model lists.

Regression coverage adds unloaded-activity formatting and Qt UI checks for all
reachability states, small-screen bounds, compact card size, disabled busy
buttons, opaque theme-derived surfaces, live light/dark palette changes and
scrollable long model lists. Existing provider, HTTP, confirmation, reload,
persistence-contract and installer tests remain in the full suite.

Run `python3 tests/run.py`. The Qt UI host is a contract double, not Dux 2.0.
After IPC reload, native visual inspection remains necessary for the actual
DMS 1.6.3 light/dark palette, HiDPI and narrow/vertical bar layouts. Dux 2.0
runtime visual verification also remains outstanding.

Final checks on 2026-10-22:

- `DMS_PLUGIN_SCHEMA=/tmp/plugin-schema.json python3 tests/run.py`: passed;
  14 Node tests, 8 Qt test functions (10 including init/cleanup), 4 installer
  tests, Qt 6 lint and full official manifest validation. No QML warnings in
  the final run. HTTP audit: 145 mock requests, 8 confirmed mock writes.
- `dms ipc call plugin-scan reload duxLlmMonitor`: `RELOAD_TRIGGERED`.
- `dms ipc call plugins status duxLlmMonitor`: `loaded`.
- Final DMS log tail: both bar hosts registered the component and the daemon
  loaded; no new load error in those final messages.
- `widget status` returned `WIDGET_NO_POPOUT`; this IPC helper does not expose
  the plugin's popup visibility and is not evidence of a visual popup check.

No real model actions, shell restart, core modifications, commits or pushes.
