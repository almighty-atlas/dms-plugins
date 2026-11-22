# WoW Addons

> **In a nutshell**
> A World of Warcraft addon manager in the DankBar: find your WoW installations (Wine, Lutris, Steam/Proton, Bottles), see installed addons, search WowUp Hub, CurseForge and TukUI, install from links, update everything with one click and roll back if an update breaks something. Inspired by the Decky plugin [WoWDeck](https://github.com/sigboe/wowdeck).

The UI is in German. The plugin ID is `wowAddons`.

## Requirements and installation

Target: Dux Shell / DMS **2.1** (uses `qs.DCommon.Widgets`), Qt 6, `python3` (standard library only, no pip packages).

```bash
dms registry add atlas https://github.com/almighty-atlas/dms-plugins
dms plugins install wowAddons
```

Then enable **WoW Addons** in Settings → Plugins and add the widget to a bar.

For development, symlink the folder into the plugin directory and reload:

```bash
ln -s "$PWD/WoWAddons" ~/.config/dms/plugins/WoWAddons
dms ipc call plugin-scan scan
dms ipc call plugin-scan reload wowAddons
```

## Use

- **Bar widget**: puzzle icon; a number next to it counts available updates across all installations. The check runs in the background (every 6 hours by default, adjustable) and never installs anything by itself.
- **Installation picker**: every detected client (Retail, Classic flavors, Anniversary, Forever, Titan Reforged, PTR/Beta). The globe button searches again.
- **Meine Addons**: all addons in `Interface/AddOns`, modules grouped under their parent (e.g. `ElvUI_Options` under `ElvUI`). Filter by text or by *Updates / Verwaltet / Manuell*. Click a row for *Aktualisieren*, *Zurückrollen*, *Updates ignorieren*, *Seite*, *Entfernen* (asks twice).
  - **Prüfen** checks all managed addons for updates, **Alle** installs every available update.
  - **Erkennen** matches hand-copied addons to a source without touching their files: CurseForge app data, WowUp Hub by WowUp fingerprint (exact release), TukUI by folder set, CurseForge by the TOC's `X-Curse-Project-ID` (only with an API key).
- **Addons holen**: search or browse *Beliebt* / *Neu aktualisiert* on WowUp Hub or CurseForge, list TukUI. The link field installs from GitHub repositories (release ZIPs, BigWigs packager `release.json` aware), CurseForge and WowUp addon pages, TukUI pages or a direct `https://….zip`.

## Sources

| Source | Account needed | Search | Updates |
|--------|----------------|--------|---------|
| WowUp Hub (`hub.wowup.io`) | no | yes | yes |
| TukUI (`api.tukui.org`) | no | yes (ElvUI, Tukui) | yes |
| GitHub releases | no (optional token against the 60 req/h limit) | via link | yes |
| CurseForge (`api.curseforge.com`) | **own API key** for search (console.curseforge.com); updates work without | yes | yes |
| Direct ZIP link | no | via link | no |

**CurseForge app:** addons installed with the CurseForge app (AppImage or Flatpak) are taken over automatically from `~/.config/CurseForge/agent/GameInstances/AddonGameInstance.json` (project, file and folders, no network). The list follows the app whenever that file changes; once this plugin updates an addon, the newer file wins. Update checks and updates for CurseForge addons work without an API key through the website's per-project files endpoint (`www.curseforge.com/api/v1/mods/{id}/files`, one request per addon); search, links and TOC matching still need your own key.

WowInterface is not supported yet. Unlike WoWDeck, no CurseForge key is bundled.

## Safety

- Downloads are https only and size-limited; ZIPs with absolute paths, `..` or symlinks are rejected.
- Folders are only changed inside the selected `Interface/AddOns`. Before every install, update or removal, the previous folders (including hand-copied ones that get replaced) are moved to `~/.local/share/dms-wowaddons/backups/`; one backup per addon is kept for *Zurückrollen*. A failed install restores the previous state. *Settings → Sicherungen* shows the size and clears them.
- `WTF` (settings, SavedVariables) is never touched.
- A lock file serialises concurrent actions.

## Settings

CurseForge API key, GitHub token, beta/alpha releases, additional WoW paths (WoW folder, flavor folder or AddOns folder), background check interval, backup cleanup. Keys stay in DMS `plugin_settings.json`; the backend reads them from there, so they never appear on a command line.

## Files

| Path | Content |
|------|---------|
| `Widget.qml` | bar pill and popout |
| `components/AddonBackend.qml` | state and calls to the backend through `Proc.runCommand` |
| `components/AddonPanel.qml`, `AddonRow.qml`, `ResultRow.qml`, `BarPill.qml` | UI |
| `Settings.qml` | plugin settings |
| `backend/wowaddons.py` | detection, TOC/fingerprint scan, providers, install/update/rollback; prints one JSON object per command |
| `tests/` | offline backend tests and a qmllint helper |

Data: `~/.local/share/dms-wowaddons/state.json` (managed addons per installation, fingerprint cache), cache in `~/.cache/dms-wowaddons/`.

The backend also works on its own:

```bash
python3 backend/wowaddons.py installations
python3 backend/wowaddons.py list --inst "<flavor path>" --match --check
python3 backend/wowaddons.py search --inst "<flavor path>" --provider hub --query details
```

## Development

```bash
python3 -m unittest discover -s WoWAddons/tests -v
python3 WoWAddons/tests/lint_dms.py /run/user/$UID/dms-shell/<hash>   # qmllint against the running shell's QML
```

The WowUp fingerprint port and the client/provider tables follow [WowUp](https://github.com/WowUp/WowUp) (GPL-3.0) as adapted in WoWDeck. One deviation: `hub.wowup.io` also hashes `_Forever.toc` files (checked against Questie 12.11.1), so the TOC pattern includes `forever`.

## Not verified yet

- Widget on a real bar and popout positioning (tested: plugin loads in Dux 2.1.2 without errors; panel, search, install and matching run in a separate Quickshell instance with the real shell modules).
- CurseForge with a real API key (no key available during development).
- Steam/Proton, Bottles and Flatpak Lutris detection on real installs (only `~/Games` Wine prefix tested).

Not affiliated with Blizzard Entertainment, WowUp, CurseForge or TukUI.
