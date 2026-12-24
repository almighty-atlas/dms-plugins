# WoW Addons

> **In a nutshell**
> A World of Warcraft addon manager in the DankBar: find your WoW installations (Wine, Lutris, Steam/Proton, Bottles), see installed addons, search WowUp Hub, CurseForge, WowInterface and TukUI, install from links, update everything with one click, roll back or restore from the trash if something breaks, and back up your game settings. Inspired by the Decky plugin [WoWDeck](https://github.com/sigboe/wowdeck).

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

- **Bar widget**: puzzle icon; a number next to it counts available updates across all installations. A background check runs one installation after the other (every 6 hours by default, adjustable); installations checked within that interval are skipped, so restarting the shell does not trigger new requests. Optionally it shows a notification for new updates or installs them by itself (*Automatisch aktualisieren*, off by default).
- **Installation picker**: every detected client (Retail, Classic flavors, Anniversary, Forever, Titan Reforged, PTR/Beta). The globe button searches again. The header shows the client version read from `.build.info`.
- **Meine Addons**: all addons in `Interface/AddOns`, modules grouped under their parent (`ElvUI_Options` under `ElvUI`, `DBM-StatusBarTimers` under `DBM-Core`). Filter by text or by *Updates / Verwaltet / Manuell / Hinweise*, sort by updates, name, last change or size. Each row warns about missing required dependencies, a TOC older than the client, a missing TOC for this client, and missing folders. Click a row for *Aktualisieren*, *Changelog*, *Zurückrollen*, *Updates ignorieren*, a per-addon release channel (*Vorabversionen nutzen* / *Nur stabile Versionen*), *Seite* and *Entfernen* (asks twice, and names the addons that still need it).
  - **Prüfen** checks all managed addons for updates, **Alle** installs every available update (after a WTF backup, see below).
  - **Erkennen** matches hand-copied addons to a source without touching their files: CurseForge app data, WowUp Hub by WowUp fingerprint (exact release), TukUI by folder set, WowInterface by the TOC's `X-WoWI-ID`, CurseForge by the TOC's `X-Curse-Project-ID` (only with an API key).
- **Addons holen**: search or browse *Beliebt* / *Neu aktualisiert* on WowUp Hub, CurseForge or WowInterface, list TukUI. The link field installs from GitHub repositories (release ZIPs, BigWigs packager `release.json` aware), CurseForge, WowInterface and WowUp addon pages, TukUI pages or a direct `https://….zip`. Install, update and import also fetch the required CurseForge dependencies, with or without an API key; a dependency that is already managed or whose folders already exist is left alone.
- **Werkzeuge**:
  - *Papierkorb*: removed addons (managed or hand-copied) can be restored or deleted for good. Restoring never overwrites an existing folder.
  - *Spieleinstellungen (WTF)*: zips the flavor's `WTF` folder (settings, SavedVariables) on demand and before *Alle*; the last 5 archives are kept in `~/.local/share/dms-wowaddons/wtf/`. Restoring is manual (unzip into the flavor folder while the game is closed).
  - *Addon-Liste*: export the managed addons as JSON (to `~/Documents`), import such a file, or copy all managed addons to another installation (each gets the version that fits the target client).

## Sources

| Source | Account needed | Search | Updates | Changelog |
|--------|----------------|--------|---------|-----------|
| WowUp Hub (`hub.wowup.io`) | no | yes | yes | from the GitHub release |
| WowInterface (`api.mmoui.com`) | no | yes (file list, cached 6 h) | yes | yes |
| TukUI (`api.tukui.org`) | no | yes (ElvUI, Tukui) | yes | yes |
| GitHub releases | no (optional token against the 60 req/h limit) | via link | yes | yes |
| CurseForge (`api.curseforge.com`) | **own API key** for search, links and TOC matching (console.curseforge.com) | yes | yes, without key | yes, without key |
| Direct ZIP link | no | via link | no | no |

**CurseForge app:** addons installed with the CurseForge app (AppImage or Flatpak) are taken over automatically from `~/.config/CurseForge/agent/GameInstances/AddonGameInstance.json` (project, file and folders, no network). The list follows the app whenever that file changes; once this plugin updates an addon, the newer file wins. Update checks, updates and changelogs for CurseForge addons work without an API key through the website's per-project endpoints (`www.curseforge.com/api/v1/mods/{id}/files`, `…/files/{fileId}/change-log`); search, links and TOC matching need your own key (the website's search endpoint refuses requests without one).

Unlike WoWDeck, no CurseForge key is bundled. Wago Addons is not supported (it needs a personal subscription key).

## Safety

- Downloads are https only, also after redirects, and size-limited; ZIPs with absolute paths, `..` or symlinks are rejected. API keys and tokens are only sent to their own host and are dropped when a request is redirected elsewhere.
- Folders are only changed inside the selected `Interface/AddOns`. Before every install, update or removal, the previous folders (including hand-copied ones that get replaced) are moved to `~/.local/share/dms-wowaddons/backups/`; one backup per addon is kept for *Zurückrollen* and the trash. Moving folders is all or nothing; a failed install restores the previous state. *Settings → Sicherungen* shows the size and clears them (asks twice).
- `WTF` is only read (for the optional ZIP backup), never changed.
- A lock file serialises changes. Downloads and API requests run before the lock is taken, so a slow update check never blocks an install.

## Settings

CurseForge API key, GitHub token, beta/alpha releases (default for all addons; each addon can override it), additional WoW paths (WoW folder, flavor folder or AddOns folder), background check interval, notifications, automatic updates, WTF backup before *Alle*, backup cleanup. Keys stay in DMS `plugin_settings.json`; the backend reads them from there, so they never appear on a command line.

## Files

| Path | Content |
|------|---------|
| `Widget.qml` | bar pill and popout |
| `components/AddonBackend.qml` | state and calls to the backend through `Proc.runCommand` |
| `components/AddonPanel.qml`, `AddonRow.qml`, `ResultRow.qml`, `BarPill.qml` | UI |
| `Settings.qml` | plugin settings |
| `backend/wowaddons.py` | detection, TOC/fingerprint scan, providers, install/update/rollback; prints one JSON object per command |
| `tests/` | offline backend tests and a qmllint helper |

Data: `~/.local/share/dms-wowaddons/state.json` (managed addons per installation, fingerprint cache), `backups/`, `wtf/`; cache in `~/.cache/dms-wowaddons/` (installations, TukUI and WowInterface lists, downloads in progress).

The backend also works on its own:

```bash
python3 backend/wowaddons.py installations
python3 backend/wowaddons.py list --inst "<flavor path>" --match --check
python3 backend/wowaddons.py search --inst "<flavor path>" --provider wowi --query details
python3 backend/wowaddons.py changelog --inst "<flavor path>" --id curseforge:3358
python3 backend/wowaddons.py export --inst "<flavor path>" --file addons.json
python3 backend/wowaddons.py wtf --inst "<flavor path>" --backup
```

Other commands: `install`, `update`, `remove`, `rollback`, `restore`, `purge`, `ignore`, `channel`, `import`, `copy`, `backups`, `doctor` (`--help` lists the options).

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
- `.flavor.info`/`.build.info` product codes other than Forever (`wowf`); the fallback table for clients without `.flavor.info` is from memory, so the "older than the client" hint may be missing there.
- Toast notifications and automatic updates in a running shell (logic covered by lint and backend tests only).

Not affiliated with Blizzard Entertainment, WowUp, CurseForge, WowInterface or TukUI.
