#!/usr/bin/env python3
"""Backend of the DMS "WoW Addons" plugin.

Detects World of Warcraft installations, lists installed addons, searches
WowUp Hub / CurseForge / TukUI / GitHub and installs, updates, removes and
rolls back addons. Python standard library only; every command prints one
JSON object on stdout ({"ok": true, ...} or {"ok": false, "error": "..."}).

The WowUp fingerprint algorithm and the client/provider tables follow
WowUp (GPL-3.0) as adapted by WoWDeck (https://github.com/sigboe/wowdeck).
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import html
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

VERSION = "0.1.0"
PLUGIN_ID = "wowAddons"
USER_AGENT = f"dms-wowaddons/{VERSION}"

HUB_API = "https://hub.wowup.io"
HUB_WEB = "https://wowup.io"
CF_API = "https://api.curseforge.com/v1"
# The website's own API: no key, files of one project only. Used for update
# checks and downloads when no API key is set.
CF_WEB_API = "https://www.curseforge.com/api/v1"
TUKUI_API = "https://api.tukui.org/v1/addons"
GH_API = "https://api.github.com"

MAX_DOWNLOAD = 300 * 1024 * 1024
MAX_UNPACKED = 1024 * 1024 * 1024
MAX_MEMBERS = 50000
HTTP_TIMEOUT = 30

# folder, label, WowUp Hub game type, CurseForge gameVersionTypeId,
# BigWigs packager flavors (release.json), preferred TOC suffixes
CLIENTS = [
    ("_retail_", "Retail", "retail", 517, ["mainline"], ["mainline"]),
    ("_ptr_", "Retail PTR", "retail", 517, ["mainline"], ["mainline"]),
    ("_xptr_", "Retail XPTR", "retail", 517, ["mainline"], ["mainline"]),
    ("_beta_", "Retail Beta", "retail", 517, ["mainline"], ["mainline"]),
    ("_classic_", "MoP Classic", "mists", 79434, ["mists"], ["mists", "classic"]),
    ("_classic_ptr_", "MoP Classic PTR", "mists", 79434, ["mists"], ["mists", "classic"]),
    ("_classic_era_", "Classic Era", "classic", 67408, ["classic", "vanilla"], ["vanilla", "classic"]),
    ("_classic_era_ptr_", "Classic Era PTR", "classic", 67408, ["classic", "vanilla"], ["vanilla", "classic"]),
    ("_anniversary_", "Anniversary", "burningCrusade", 73246, ["bcc", "tbc"], ["tbc", "bcc"]),
    ("_forever_", "Forever", "forever", 88568, ["forever"], ["forever"]),
    ("_classic_beta_", "Forever Beta", "forever", 88568, ["forever"], ["forever"]),
    ("_classic_titan_", "Titan Reforged", "wotlk", 81212, ["wrath"], ["wrath", "wotlkc"]),
]
CLIENT_BY_FOLDER = {c[0]: c for c in CLIENTS}
ALL_FLAVOR_WORDS = ["mainline", "classic", "vanilla", "bcc", "tbc", "wrath", "wotlk", "cata", "mists", "forever", "era"]


class UserError(Exception):
    """An error whose message is shown to the user as is."""


# --------------------------------------------------------------------------
# paths, settings, state


def xdg(name: str, fallback: str) -> Path:
    value = os.environ.get(name)
    return Path(value) if value else Path.home() / fallback


DATA_DIR = Path(os.environ.get("WOWADDONS_DATA_DIR") or (xdg("XDG_DATA_HOME", ".local/share") / "dms-wowaddons"))
CACHE_DIR = Path(os.environ.get("WOWADDONS_CACHE_DIR") or (xdg("XDG_CACHE_HOME", ".cache") / "dms-wowaddons"))
STATE_FILE = DATA_DIR / "state.json"
BACKUP_DIR = DATA_DIR / "backups"
LOCK_FILE = DATA_DIR / "lock"


def load_settings() -> dict:
    """Plugin settings as DMS saved them; env vars override (for tests)."""
    settings: dict = {}
    candidates = []
    if os.environ.get("WOWADDONS_SETTINGS_FILE"):
        candidates.append(Path(os.environ["WOWADDONS_SETTINGS_FILE"]))
    config = xdg("XDG_CONFIG_HOME", ".config")
    candidates += [config / "dms" / "plugin_settings.json", config / "DankMaterialShell" / "plugin_settings.json"]
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get(PLUGIN_ID), dict):
            settings = data[PLUGIN_ID]
            break
    if os.environ.get("WOWADDONS_CF_KEY") is not None:
        settings["curseforgeApiKey"] = os.environ["WOWADDONS_CF_KEY"]
    if os.environ.get("WOWADDONS_GH_TOKEN") is not None:
        settings["githubToken"] = os.environ["WOWADDONS_GH_TOKEN"]
    return settings


def custom_paths(settings: dict) -> list[str]:
    raw = settings.get("customPaths") or []
    if isinstance(raw, str):
        raw = re.split(r"[\n;]", raw)
    out = []
    for item in raw:
        if isinstance(item, dict):
            item = item.get("path", "")
        if isinstance(item, str) and item.strip():
            out.append(os.path.expanduser(item.strip()))
    return out


class Locked:
    """Exclusive lock for commands that change files or state."""

    def __enter__(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.fh = open(LOCK_FILE, "w")
        deadline = time.time() + 60
        while True:
            try:
                fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except BlockingIOError:
                if time.time() > deadline:
                    raise UserError("Eine andere Addon-Aktion läuft noch.")
                time.sleep(0.2)

    def __exit__(self, *exc):
        fcntl.flock(self.fh, fcntl.LOCK_UN)
        self.fh.close()


def load_state() -> dict:
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(state, dict) and isinstance(state.get("installs"), dict):
            return state
    except (OSError, ValueError):
        pass
    return {"version": 1, "installs": {}, "fingerprints": {}}


def save_state(state: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def inst_state(state: dict, inst: dict) -> dict:
    entry = state["installs"].setdefault(inst["id"], {})
    entry.setdefault("addons", {})
    return entry


# --------------------------------------------------------------------------
# http


def http(url: str, *, data=None, headers=None, raw=False, limit=MAX_DOWNLOAD, timeout=HTTP_TIMEOUT):
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    hdrs.update(headers or {})
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=hdrs, method="POST" if body is not None else "GET")
    host = urllib.parse.urlparse(url).hostname or url
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            chunks, size = [], 0
            while True:
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise UserError(f"Download von {host} ist zu groß.")
                chunks.append(chunk)
            payload = b"".join(chunks)
    except urllib.error.HTTPError as err:
        if err.code in (401, 403) and "curseforge" in host:
            if "X-Api-Key" in hdrs:
                raise UserError("CurseForge lehnt den API-Key ab (HTTP %d)." % err.code)
            raise UserError("CurseForge blockt die Anfrage (HTTP %d)." % err.code)
        if err.code == 403 and "github" in host:
            raise UserError("GitHub-Limit erreicht (HTTP 403). Optional GitHub-Token in den Einstellungen setzen.")
        if err.code == 404:
            raise UserError(f"Nicht gefunden: {url}")
        raise UserError(f"{host} antwortet mit HTTP {err.code}.")
    except urllib.error.URLError as err:
        raise UserError(f"{host} nicht erreichbar: {err.reason}")
    except TimeoutError:
        raise UserError(f"{host} antwortet nicht (Timeout).")
    if raw:
        return payload
    try:
        return json.loads(payload.decode("utf-8"))
    except ValueError:
        raise UserError(f"{host} lieferte keine gültige Antwort.")


def cf_headers(settings: dict) -> dict:
    key = (settings.get("curseforgeApiKey") or "").strip()
    if not key:
        raise UserError("CurseForge braucht einen eigenen API-Key (Einstellungen → CurseForge API-Key).")
    return {"X-Api-Key": key}


def gh_headers(settings: dict) -> dict:
    hdrs = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    token = (settings.get("githubToken") or "").strip()
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    return hdrs


# --------------------------------------------------------------------------
# installations


def describe_install(flavor_dir: Path, source: str) -> dict | None:
    client = CLIENT_BY_FOLDER.get(flavor_dir.name.lower())
    if not client:
        return None
    root = flavor_dir.parent
    home = str(Path.home())
    short_root = str(root)
    if short_root.startswith(home):
        short_root = "~" + short_root[len(home):]
    # Wine prefixes: show the part before drive_c, it names the prefix.
    prefix_hint = short_root.split("/drive_c/")[0] if "/drive_c/" in short_root else short_root
    return {
        "id": str(flavor_dir),
        "folder": client[0],
        "flavor": client[1],
        "hubType": client[2],
        "cfType": client[3],
        "root": str(root),
        "addonsPath": str(flavor_dir / "Interface" / "AddOns"),
        "label": f"{client[1]} · {prefix_hint}",
        "source": source,
    }


def flavor_dirs_in(root: Path) -> list[Path]:
    found = []
    try:
        for entry in os.scandir(root):
            if entry.is_dir(follow_symlinks=False) and entry.name.lower() in CLIENT_BY_FOLDER:
                p = Path(entry.path)
                if (p / "Interface").is_dir() or any(p.glob("*.exe")) or (p / "WTF").is_dir():
                    found.append(p)
    except OSError:
        pass
    return found


SKIP_DIRS = {
    "windows", "dosdevices", "proc", "sys", "dev", ".git", "node_modules", "cache", "shadercache",
    "temp", "tmp", "system32", "syswow64", "programdata", "users", "common files", "internet explorer",
    "windows nt", "windows media player", "microsoft", "steamapps/common",
}


def steam_libraries() -> list[Path]:
    home = Path.home()
    bases = [home / ".local/share/Steam", home / ".steam/steam", home / ".var/app/com.valvesoftware.Steam/.local/share/Steam"]
    libs: list[Path] = []
    for base in bases:
        vdf = base / "steamapps" / "libraryfolders.vdf"
        if base.is_dir():
            libs.append(base)
        try:
            for m in re.finditer(r'"path"\s+"([^"]+)"', vdf.read_text(errors="replace")):
                libs.append(Path(m.group(1).replace("\\\\", "/")))
        except OSError:
            pass
    unique, seen = [], set()
    for lib in libs:
        key = os.path.realpath(lib)
        if key not in seen:
            seen.add(key)
            unique.append(lib)
    return unique


def search_roots() -> list[Path]:
    home = Path.home()
    roots = [
        home / "Games", home / "games", home / "Applications", home / ".wine",
        home / ".local/share/lutris", home / ".var/app/net.lutris.Lutris/data/lutris",
        home / ".local/share/bottles/bottles", home / ".var/app/com.usebottles.bottles/data/bottles/bottles",
        home / ".local/share/wineprefixes", home / ".local/share/Heroic", home / ".var/app/com.heroicgameslauncher.hgl",
    ]
    for lib in steam_libraries():
        compat = lib / "steamapps" / "compatdata"
        try:
            for entry in os.scandir(compat):
                roots.append(Path(entry.path) / "pfx" / "drive_c")
        except OSError:
            pass
    media = Path("/run/media") / os.environ.get("USER", "")
    for base in (media, Path("/mnt")):
        try:
            roots += [Path(e.path) for e in os.scandir(base) if e.is_dir(follow_symlinks=False)]
        except OSError:
            pass
    return [r for r in roots if r.is_dir()]


def walk_for_wow(root: Path, results: dict, deadline: float, max_depth: int = 6) -> None:
    queue = [(root, 0)]
    visited = 0
    while queue and time.time() < deadline and visited < 40000:
        current, depth = queue.pop(0)
        visited += 1
        flavors = flavor_dirs_in(current)
        if flavors:
            for f in flavors:
                inst = describe_install(f, "auto")
                if inst:
                    results.setdefault(inst["id"], inst)
            continue
        if depth >= max_depth:
            continue
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in entries:
            if not entry.is_dir(follow_symlinks=False):
                continue
            name = entry.name.lower()
            if name.startswith(".") and depth > 0:
                continue
            if name in SKIP_DIRS:
                continue
            queue.append((Path(entry.path), depth + 1))


def resolve_custom(path: str) -> list[dict]:
    p = Path(path)
    out = []
    # Accept the AddOns folder, Interface folder, flavor folder or WoW root.
    for _ in range(3):
        if p.name.lower() in ("addons", "interface"):
            p = p.parent
    if p.name.lower() in CLIENT_BY_FOLDER and p.is_dir():
        inst = describe_install(p, "custom")
        if inst:
            out.append(inst)
    else:
        for f in flavor_dirs_in(p):
            inst = describe_install(f, "custom")
            if inst:
                out.append(inst)
        if not out and p.is_dir():
            found: dict = {}
            walk_for_wow(p, found, time.time() + 3, max_depth=4)
            for inst in found.values():
                inst["source"] = "custom"
                out.append(inst)
    return out


def find_installations(settings: dict, use_cache: bool = True) -> list[dict]:
    cache = CACHE_DIR / "installations.json"
    results: dict = {}
    for path in custom_paths(settings):
        for inst in resolve_custom(path):
            results[inst["id"]] = inst
    cached = None
    if use_cache:
        try:
            data = json.loads(cache.read_text())
            if time.time() - data.get("at", 0) < 3600:
                cached = data.get("installations", [])
        except (OSError, ValueError):
            pass
    if cached is None:
        found: dict = {}
        deadline = time.time() + 8
        for root in search_roots():
            walk_for_wow(root, found, deadline)
        cached = list(found.values())
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps({"at": time.time(), "installations": cached}))
        except OSError:
            pass
    for inst in cached:
        if Path(inst["id"]).is_dir():
            results.setdefault(inst["id"], inst)
    order = {c[0]: i for i, c in enumerate(CLIENTS)}
    return sorted(results.values(), key=lambda i: (order.get(i["folder"], 99), i["root"]))


def get_installation(settings: dict, inst_id: str) -> dict:
    for inst in find_installations(settings):
        if inst["id"] == inst_id:
            return inst
    p = Path(inst_id)
    inst = describe_install(p, "custom") if p.is_dir() else None
    if not inst:
        raise UserError(f"WoW-Installation nicht gefunden: {inst_id}")
    return inst


# --------------------------------------------------------------------------
# TOC parsing


COLOR_RE = re.compile(r"\|c[0-9a-fA-F]{8}|\|c[nN][A-Z_]+:|\|r|\|T[^|]*\|t|\|A[^|]*\|a")


def clean_text(value: str) -> str:
    return re.sub(r"\s{2,}", " ", COLOR_RE.sub("", value or "").replace("||", "|")).strip()


def pick_toc(folder: Path, inst: dict) -> Path | None:
    name = folder.name.lower()
    tocs = {}
    try:
        for entry in os.scandir(folder):
            if entry.is_file() and entry.name.lower().endswith(".toc"):
                tocs[entry.name.lower()[:-4]] = Path(entry.path)
    except OSError:
        return None
    if not tocs:
        return None
    client = CLIENT_BY_FOLDER.get(inst["folder"])
    for suffix in (client[5] if client else []):
        for sep in ("_", "-"):
            hit = tocs.get(f"{name}{sep}{suffix}")
            if hit:
                return hit
    if name in tocs:
        return tocs[name]
    for stem, path in sorted(tocs.items()):
        if stem.startswith(name):
            return path
    return None


def parse_toc(path: Path) -> dict:
    meta: dict = {}
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return meta
    for line in text.splitlines()[:200]:
        if not line.startswith("##"):
            continue
        key, sep, value = line[2:].partition(":")
        if not sep:
            continue
        key = key.strip()
        if key and key not in meta:
            meta[key] = value.strip()
    return meta


def toc_list(value: str) -> list[str]:
    return [v.strip() for v in re.split(r"[,\s]+", value or "") if v.strip()]


def scan_folders(inst: dict) -> dict:
    addons_path = Path(inst["addonsPath"])
    folders: dict = {}
    if not addons_path.is_dir():
        return folders
    for entry in sorted(os.scandir(addons_path), key=lambda e: e.name.lower()):
        if entry.name.startswith(".") or not entry.is_dir():
            continue
        folder = Path(entry.path)
        toc = pick_toc(folder, inst)
        if not toc:
            continue
        meta = parse_toc(toc)
        deps = toc_list(meta.get("Dependencies", "")) + toc_list(meta.get("RequiredDeps", "")) + toc_list(meta.get("Dependancies", ""))
        title = clean_text(meta.get("Title", "")) or entry.name
        folders[entry.name] = {
            "name": entry.name,
            "title": title,
            "version": clean_text(meta.get("Version", "")),
            "author": clean_text(meta.get("Author", "")),
            "notes": clean_text(meta.get("Notes", "")),
            "interface": meta.get("Interface", ""),
            "deps": deps,
            "curseId": meta.get("X-Curse-Project-ID", "").strip(),
            "wowiId": meta.get("X-WoWI-ID", "").strip(),
            "wagoId": meta.get("X-Wago-ID", "").strip(),
            "loadOnDemand": meta.get("LoadOnDemand", "").strip() == "1",
            "toc": str(toc),
            "mtime": max(entry.stat().st_mtime, toc.stat().st_mtime),
        }
    return folders


# --------------------------------------------------------------------------
# WowUp fingerprints (port of WoWDeck's FingerprintScanner.ts)


INVALID_PATH_CHARS = ["|", "\0"] + [chr(c) for c in range(1, 32)]
# hub.wowup.io also hashes _Forever TOCs (verified against Questie 12.11.1).
TOC_FILE_RE = re.compile(r"^([^/]+)[\\/]\1([-_](mainline|bcc|tbc|classic|vanilla|wrath|wotlkc|cata|mists|forever))?\.toc$", re.I)
TOC_COMMENTS_RE = re.compile(r"\s*#.*$", re.I | re.M)
TOC_INCLUDES_RE = re.compile(r"^\s*((?:(?<!\.\.).)+\.(?:xml|lua))\s*$", re.I | re.M)
BINDINGS_RE = re.compile(r"^[^/\\]+[/\\]Bindings\.xml$", re.I)
XML_INCLUDES_RE = re.compile(r"<(?:Include|Script)\s+file=[\"']((?:(?<!\.\.).)+)[\"']\s*/>", re.I)
XML_COMMENTS_RE = re.compile(r"<!--.*?-->", re.I | re.S)


def wowup_fingerprint(folder: Path) -> str:
    files = []
    for dirpath, _dirs, names in os.walk(folder):
        for n in names:
            files.append(os.path.join(dirpath, n))
    file_map = {f.lower(): f for f in files}
    parent = (os.path.dirname(str(folder)) + "/").lower()
    matching: list[str] = []
    infos = []
    for f in files:
        rel = f.lower().replace(parent, "", 1)
        if TOC_FILE_RE.search(rel):
            infos.append(f)
        elif BINDINGS_RE.search(rel):
            matching.append(f)

    def process(path: str, depth: int = 0) -> None:
        native = file_map.get(os.path.normpath(path).lower())
        if not native or native in matching or depth > 40:
            return
        matching.append(native)
        ext = os.path.splitext(native)[1].lower()
        if ext not in (".toc", ".xml"):
            return
        try:
            text = Path(native).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        if ext == ".xml":
            includes = XML_INCLUDES_RE.findall(XML_COMMENTS_RE.sub("", text))
        else:
            includes = TOC_INCLUDES_RE.findall(TOC_COMMENTS_RE.sub("", text))
        base = os.path.dirname(native)
        for inc in includes:
            if any(c in inc for c in INVALID_PATH_CHARS):
                break
            process(os.path.join(base, inc.replace("\\", "/")), depth + 1)

    for info in infos:
        process(info)
    hashes = []
    for f in matching:
        try:
            hashes.append(hashlib.md5(Path(f).read_bytes()).hexdigest())
        except OSError:
            pass
    return hashlib.md5("".join(sorted(hashes)).encode()).hexdigest()


def fingerprints_for(inst: dict, state: dict, folders: dict, names: list[str]) -> dict:
    cache = state.setdefault("fingerprints", {}).setdefault(inst["id"], {})
    out = {}
    for name in names:
        info = folders.get(name)
        if not info:
            continue
        hit = cache.get(name)
        if hit and abs(hit.get("mtime", 0) - info["mtime"]) < 0.001:
            out[name] = hit["fp"]
            continue
        fp = wowup_fingerprint(Path(inst["addonsPath"]) / name)
        cache[name] = {"fp": fp, "mtime": info["mtime"]}
        out[name] = fp
    return out


# --------------------------------------------------------------------------
# providers: shared result shape


def strip_html(value: str, limit: int = 400) -> str:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", value or "", flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", html.unescape(text)).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def result(provider, external_id, name, *, author="", summary="", version="", downloads=0, url="",
           thumbnail="", release_id="", download_url="", folders=None, updated="") -> dict:
    return {
        "provider": provider,
        "externalId": str(external_id),
        "id": f"{provider}:{external_id}",
        "name": clean_text(name),
        "author": clean_text(author),
        "summary": summary,
        "version": clean_text(version),
        "downloads": downloads or 0,
        "url": url,
        "thumbnail": thumbnail,
        "releaseId": str(release_id or ""),
        "downloadUrl": download_url,
        "folders": folders or [],
        "updated": updated,
    }


# ---- WowUp Hub


def hub_latest_release(addon: dict, hub_type: str, prerelease: bool):
    releases = []
    for rel in addon.get("releases") or ([addon["current_release"]] if addon.get("current_release") else []):
        if not prerelease and rel.get("prerelease"):
            continue
        if any(gv.get("game_type") == hub_type for gv in rel.get("game_versions") or []):
            releases.append(rel)
    releases.sort(key=lambda r: r.get("id", 0), reverse=True)
    return releases[0] if releases else None


def hub_release_version(rel: dict, hub_type: str) -> tuple[str, str, str]:
    gvs = rel.get("game_versions") or []
    gv = next((g for g in gvs if g.get("game_type") == hub_type), gvs[0] if gvs else {})
    title = rel.get("toc_title") or gv.get("title") or ""
    return (gv.get("version") or rel.get("tag_name") or "", title, gv.get("authors") or "")


def hub_result(addon: dict, inst: dict, prerelease: bool, release=None) -> dict | None:
    rel = release or hub_latest_release(addon, inst["hubType"], prerelease)
    if not rel:
        return None
    version, title, authors = hub_release_version(rel, inst["hubType"])
    return result(
        "hub", addon["id"], title or addon.get("repository_name", ""),
        author=authors or addon.get("owner_name", ""),
        summary=strip_html(addon.get("description", "")),
        version=version,
        downloads=addon.get("total_download_count", 0),
        url=addon.get("repository") or f"{HUB_WEB}/addons/{addon['id']}",
        thumbnail=addon.get("image_url") or addon.get("owner_image_url") or "",
        release_id=rel.get("id", ""),
        download_url=rel.get("download_url", ""),
        folders=[f.get("folder_name") for f in rel.get("addonFolders") or [] if f.get("folder_name")],
        updated=rel.get("published_at", ""),
    )


def hub_search(inst, query, settings):
    q = urllib.parse.urlencode({"query": query, "limit": 20})
    data = http(f"{HUB_API}/addons/search/{inst['hubType']}?{q}")
    pre = bool(settings.get("includePrerelease"))
    return [r for r in (hub_result(a, inst, pre) for a in data.get("addons") or []) if r]


def hub_featured(inst, which, settings):
    data = http(f"{HUB_API}/addons/featured/{inst['hubType']}?count=40&recent=30")
    pre = bool(settings.get("includePrerelease"))
    items = data.get("recent") if which == "latest" else data.get("addons")
    return [r for r in (hub_result(a, inst, pre) for a in items or []) if r]


def hub_get(inst, ids, settings):
    pre = bool(settings.get("includePrerelease"))
    data = http(f"{HUB_API}/addons/batch/{inst['hubType']}", data={"addonIds": [int(i) for i in ids]})
    return {str(a["id"]): hub_result(a, inst, pre) for a in data.get("addons") or []}


# ---- CurseForge


def cf_pick_file(mod: dict, inst: dict, prerelease: bool):
    allowed = {1, 2, 3} if prerelease else {1}
    best = None
    for idx in mod.get("latestFilesIndexes") or []:
        if idx.get("gameVersionTypeId") == inst["cfType"] and idx.get("releaseType") in allowed:
            if not best or idx["fileId"] > best["fileId"]:
                best = idx
    if not best:
        return None
    for f in mod.get("latestFiles") or []:
        if f.get("id") == best["fileId"]:
            return f
    return {"id": best["fileId"], "displayName": best.get("filename", ""), "fileName": best.get("filename", "")}


def cf_result(mod: dict, inst: dict, prerelease: bool, file=None) -> dict | None:
    f = file or cf_pick_file(mod, inst, prerelease)
    if not f:
        return None
    authors = ", ".join(a.get("name", "") for a in mod.get("authors") or [])
    logo = (mod.get("logo") or {}).get("thumbnailUrl", "")
    download = f.get("downloadUrl") or f"https://www.curseforge.com/api/v1/mods/{mod['id']}/files/{f['id']}/download"
    version = f.get("displayName") or f.get("fileName") or ""
    version = re.sub(r"\.zip$", "", version, flags=re.I)
    return result(
        "curseforge", mod["id"], mod.get("name", ""),
        author=authors, summary=strip_html(mod.get("summary", "")), version=version,
        downloads=int(mod.get("downloadCount") or 0),
        url=(mod.get("links") or {}).get("websiteUrl", ""), thumbnail=logo,
        release_id=f["id"], download_url=download,
        folders=[m.get("name") for m in f.get("modules") or [] if m.get("name")],
        updated=f.get("fileDate", ""),
    )


def cf_search(inst, query, settings, sort="2", slug=""):
    params = {"gameId": 1, "classId": 1, "gameVersionTypeId": inst["cfType"], "pageSize": 30,
              "sortField": sort, "sortOrder": "desc"}
    if query:
        params["searchFilter"] = query
    if slug:
        params["slug"] = slug
    data = http(f"{CF_API}/mods/search?{urllib.parse.urlencode(params)}", headers=cf_headers(settings))
    pre = bool(settings.get("includePrerelease"))
    return [r for r in (cf_result(m, inst, pre) for m in data.get("data") or []) if r]


def cf_public_latest(inst: dict, mod_id: str, prerelease: bool) -> dict | None:
    """Newest file for the flavor from the website API (no key, no project metadata)."""
    params = {"pageIndex": 0, "pageSize": 50, "sort": "dateCreated", "sortDescending": "true"}
    data = http(f"{CF_WEB_API}/mods/{int(mod_id)}/files?{urllib.parse.urlencode(params)}")
    allowed = {1, 2, 3} if prerelease else {1}
    best = None
    for f in data.get("data") or []:
        if inst["cfType"] in (f.get("gameVersionTypeIds") or []) and f.get("releaseType") in allowed:
            if not best or f["id"] > best["id"]:
                best = f
    if not best:
        return None
    version = re.sub(r"\.zip$", "", best.get("displayName") or best.get("fileName") or "", flags=re.I)
    return result(
        "curseforge", mod_id, "", version=version, release_id=best["id"],
        download_url=f"{CF_WEB_API}/mods/{int(mod_id)}/files/{best['id']}/download",
        updated=best.get("dateCreated", ""),
    )


def cf_get_public(inst, ids, settings):
    from concurrent.futures import ThreadPoolExecutor
    pre = bool(settings.get("includePrerelease"))

    def one(mod_id):
        try:
            return mod_id, cf_public_latest(inst, mod_id, pre), None
        except UserError as err:
            return mod_id, None, err

    with ThreadPoolExecutor(max_workers=6) as pool:
        rows = list(pool.map(one, [str(i) for i in ids]))
    errors = [err for _, _, err in rows if err]
    if errors and len(errors) == len(rows):
        raise errors[0]
    return {mod_id: res for mod_id, res, _ in rows if res}


def cf_get(inst, ids, settings):
    if not (settings.get("curseforgeApiKey") or "").strip():
        return cf_get_public(inst, ids, settings)
    pre = bool(settings.get("includePrerelease"))
    data = http(f"{CF_API}/mods", data={"modIds": [int(i) for i in ids]}, headers=cf_headers(settings))
    return {str(m["id"]): cf_result(m, inst, pre) for m in data.get("data") or []}


# ---- TukUI


def tukui_all():
    cache = CACHE_DIR / "tukui.json"
    try:
        data = json.loads(cache.read_text())
        if time.time() - data["at"] < 900:
            return data["addons"]
    except (OSError, ValueError, KeyError):
        pass
    addons = http(TUKUI_API)
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"at": time.time(), "addons": addons}))
    except OSError:
        pass
    return addons


def tukui_result(a: dict) -> dict:
    return result(
        "tukui", a.get("slug") or a.get("id"), a.get("name", ""), author=a.get("author", ""),
        summary=strip_html(a.get("small_desc", "")), version=a.get("version", ""),
        url=a.get("web_url", ""), thumbnail=a.get("logo_square_url") or a.get("logo_url") or "",
        release_id=a.get("version", ""), download_url=a.get("url", ""), folders=a.get("directories") or [],
        updated=a.get("last_update", ""),
    )


def tukui_search(inst, query, settings):
    q = (query or "").lower()
    return [tukui_result(a) for a in tukui_all() if not q or q in a.get("name", "").lower() or q in (a.get("slug") or "")]


def tukui_get(inst, ids, settings):
    wanted = set(map(str, ids))
    return {str(a.get("slug")): tukui_result(a) for a in tukui_all() if str(a.get("slug")) in wanted}


# ---- GitHub


GH_URL_RE = re.compile(r"github\.com[/:]([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:/|$|\?|#)")


def gh_asset_for(release: dict, inst: dict, settings: dict):
    assets = [a for a in release.get("assets") or [] if a.get("name", "").lower().endswith(".zip")]
    if not assets:
        return None
    client = CLIENT_BY_FOLDER.get(inst["folder"])
    flavors = client[4] if client else ["mainline"]
    manifest = next((a for a in release.get("assets") or [] if a.get("name") == "release.json"), None)
    if manifest:
        try:
            data = http(manifest["browser_download_url"], headers={"Accept": "application/octet-stream"})
            for entry in data.get("releases") or []:
                if entry.get("nolib"):
                    continue
                if any(m.get("flavor") in flavors for m in entry.get("metadata") or []):
                    hit = next((a for a in assets if a["name"] == entry.get("filename")), None)
                    if hit:
                        return hit
        except UserError:
            pass
    candidates = [a for a in assets if "nolib" not in a["name"].lower()] or assets

    def words(name):
        return set(re.split(r"[^a-z]+", name.lower()))

    for a in candidates:
        if words(a["name"]) & set(flavors):
            return a
    others = set(ALL_FLAVOR_WORDS) - set(flavors) - {"classic"} if "classic" in flavors else set(ALL_FLAVOR_WORDS) - set(flavors)
    neutral = [a for a in candidates if not (words(a["name"]) & others)]
    return (neutral or candidates)[0]


def gh_result(owner: str, repo: str, inst: dict, settings: dict) -> dict:
    pre = bool(settings.get("includePrerelease"))
    releases = http(f"{GH_API}/repos/{owner}/{repo}/releases?per_page=10", headers=gh_headers(settings))
    for rel in releases:
        if rel.get("draft") or (rel.get("prerelease") and not pre):
            continue
        asset = gh_asset_for(rel, inst, settings)
        if asset:
            return result(
                "github", f"{owner}/{repo}", repo, author=owner, summary="",
                version=rel.get("tag_name") or rel.get("name") or "", url=f"https://github.com/{owner}/{repo}",
                release_id=f"{rel['id']}:{asset['id']}", download_url=asset["browser_download_url"],
                downloads=asset.get("download_count", 0), updated=rel.get("published_at", ""),
            )
    raise UserError(f"{owner}/{repo} hat kein Release mit ZIP-Datei.")


def gh_get(inst, ids, settings):
    out = {}
    for ext_id in ids:
        owner, _, repo = ext_id.partition("/")
        try:
            out[ext_id] = gh_result(owner, repo, inst, settings)
        except UserError:
            out[ext_id] = None
    return out


PROVIDERS = {
    "hub": {"label": "WowUp Hub", "search": hub_search, "get": hub_get},
    "curseforge": {"label": "CurseForge", "search": cf_search, "get": cf_get},
    "tukui": {"label": "TukUI", "search": tukui_search, "get": tukui_get},
    "github": {"label": "GitHub", "search": None, "get": gh_get},
}


def provider_get_one(inst, provider, ext_id, settings) -> dict:
    if provider not in PROVIDERS:
        raise UserError(f"Unbekannte Quelle: {provider}")
    hit = PROVIDERS[provider]["get"](inst, [ext_id], settings).get(str(ext_id))
    if not hit:
        raise UserError(f"Keine passende Version für {inst['flavor']} gefunden.")
    return hit


# --------------------------------------------------------------------------
# download, unpack, apply


def safe_extract(archive: Path, target: Path) -> None:
    try:
        zf = zipfile.ZipFile(archive)
    except zipfile.BadZipFile:
        raise UserError("Download ist keine gültige ZIP-Datei.")
    with zf:
        members = zf.infolist()
        if len(members) > MAX_MEMBERS:
            raise UserError("Archiv enthält zu viele Dateien.")
        total = 0
        for m in members:
            name = m.filename.replace("\\", "/")
            parts = [p for p in name.split("/") if p not in ("", ".")]
            if name.startswith("/") or re.match(r"^[A-Za-z]:", name) or ".." in parts:
                raise UserError(f"Unsicherer Pfad im Archiv: {m.filename}")
            mode = (m.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise UserError(f"Symlink im Archiv abgelehnt: {m.filename}")
            total += m.file_size
            if total > MAX_UNPACKED:
                raise UserError("Archiv ist entpackt zu groß.")
            if not parts:
                continue
            dest = target.joinpath(*parts)
            if m.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(m) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)


def addon_dirs_in(base: Path) -> list[Path]:
    """Folders in base that hold a TOC of their own name; descends wrapper dirs."""
    for _ in range(3):
        dirs = [p for p in sorted(base.iterdir()) if p.is_dir() and not p.name.startswith(("_", "."))]
        hits = [d for d in dirs if any(t.name.lower().startswith(d.name.lower()) and t.suffix.lower() == ".toc" for t in d.iterdir())]
        if hits:
            return hits
        if len(dirs) == 1:
            base = dirs[0]
            continue
        break
    return []


def download_and_unpack(url: str, workdir: Path) -> list[Path]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https":
        raise UserError("Nur https-Downloads werden unterstützt.")
    payload = http(url, raw=True, headers={"Accept": "*/*"}, timeout=120)
    archive = workdir / "addon.zip"
    archive.write_bytes(payload)
    unpack = workdir / "unpacked"
    unpack.mkdir()
    safe_extract(archive, unpack)
    dirs = addon_dirs_in(unpack)
    if not dirs:
        raise UserError("Im Archiv wurde kein Addon-Ordner (mit .toc) gefunden.")
    return dirs


def slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("_")[:120] or "x"


def backup_root(inst: dict, record_id: str) -> Path:
    return BACKUP_DIR / slug(inst["id"]) / slug(record_id)


def move_to_backup(inst: dict, record_id: str, names: list[str], record: dict | None) -> Path | None:
    addons_path = Path(inst["addonsPath"])
    present = [n for n in names if (addons_path / n).exists() or (addons_path / n).is_symlink()]
    if not present:
        return None
    dest = backup_root(inst, record_id) / time.strftime("%Y%m%d-%H%M%S")
    n = 0
    while dest.exists():
        n += 1
        dest = dest.with_name(dest.name.split("+")[0] + f"+{n}")
    dest.mkdir(parents=True)
    (dest / "record.json").write_text(json.dumps({"record": record, "folders": present}, ensure_ascii=False))
    for name in present:
        shutil.move(str(addons_path / name), str(dest / name))
    return dest


def restore_backup(inst: dict, backup: Path) -> None:
    addons_path = Path(inst["addonsPath"])
    meta = json.loads((backup / "record.json").read_text())
    for name in meta["folders"]:
        if (backup / name).exists() and not (addons_path / name).exists():
            shutil.move(str(backup / name), str(addons_path / name))
    shutil.rmtree(backup, ignore_errors=True)


def prune_backups(inst: dict, record_id: str, keep: int = 1) -> None:
    root = backup_root(inst, record_id)
    if not root.is_dir():
        return
    for old in sorted(root.iterdir())[:-keep]:
        shutil.rmtree(old, ignore_errors=True)


def install_result(inst: dict, state: dict, res: dict, *, source="installed") -> dict:
    """Downloads res and swaps its folders in. Caller holds the lock."""
    addons_path = Path(inst["addonsPath"])
    addons_path.mkdir(parents=True, exist_ok=True)
    entry = inst_state(state, inst)
    records = entry["addons"]
    record_id = res["id"]
    old = records.get(record_id)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="dl-", dir=CACHE_DIR) as tmp:
        new_dirs = download_and_unpack(res["downloadUrl"], Path(tmp))
        new_names = [d.name for d in new_dirs]
        replaced = sorted(set(new_names) | set(old["folders"] if old else []))
        backup = move_to_backup(inst, record_id, replaced, old)
        placed = []
        try:
            for d in new_dirs:
                shutil.move(str(d), str(addons_path / d.name))
                placed.append(d.name)
        except OSError as err:
            for name in placed:
                shutil.rmtree(addons_path / name, ignore_errors=True)
            if backup:
                restore_backup(inst, backup)
            raise UserError(f"Installation fehlgeschlagen, vorheriger Stand wiederhergestellt: {err}")
    # Folders now owned by this record leave other records (shared libraries).
    for rid, rec in list(records.items()):
        if rid == record_id:
            continue
        rest = [f for f in rec["folders"] if f not in new_names]
        if len(rest) != len(rec["folders"]):
            if rest:
                rec["folders"] = rest
            else:
                del records[rid]
    record = {
        "id": record_id,
        "provider": res["provider"],
        "externalId": res["externalId"],
        # Keyless CurseForge results carry no project metadata: keep the old one.
        "name": res["name"] or (old or {}).get("name", ""),
        "author": res["author"] or (old or {}).get("author", ""),
        "version": res["version"],
        "releaseId": res["releaseId"],
        "url": res["url"] or (old or {}).get("url", ""),
        "thumbnail": res.get("thumbnail") or (old or {}).get("thumbnail", ""),
        "folders": new_names,
        "source": source,
        "ignored": bool(old and old.get("ignored")),
        "installedAt": (old or {}).get("installedAt") or int(time.time()),
        "updatedAt": int(time.time()),
        "latest": {"version": res["version"], "releaseId": res["releaseId"], "updated": res.get("updated", "")},
    }
    records[record_id] = record
    prune_backups(inst, record_id)
    return record


# --------------------------------------------------------------------------
# listing and matching


def managed_view(rec: dict, folders: dict) -> dict:
    present = [f for f in rec["folders"] if f in folders]
    main = folders.get(present[0]) if present else None
    latest = rec.get("latest")
    has_update = bool(latest and latest.get("releaseId") and latest["releaseId"] != rec.get("releaseId"))
    return {
        "id": rec["id"],
        "managed": True,
        "provider": rec["provider"],
        "providerLabel": "CurseForge-App" if rec.get("source") == "cfapp" else PROVIDERS.get(rec["provider"], {}).get("label", rec["provider"]),
        "externalId": rec["externalId"],
        "name": rec["name"] or (main["title"] if main else rec["id"]),
        "author": rec.get("author") or (main["author"] if main else ""),
        "version": rec.get("version") or (main["version"] if main else ""),
        "notes": main["notes"] if main else "",
        "folders": rec["folders"],
        "missing": [f for f in rec["folders"] if f not in folders],
        "url": rec.get("url", ""),
        "ignored": bool(rec.get("ignored")),
        "source": rec.get("source", "installed"),
        "update": latest if has_update and not rec.get("ignored") else None,
        "hasBackup": backup_root_exists(rec),
    }


_CURRENT_INST: dict = {}


def backup_root_exists(rec: dict) -> bool:
    if not _CURRENT_INST:
        return False
    root = backup_root(_CURRENT_INST, rec["id"])
    return root.is_dir() and any(root.iterdir())


def group_unmanaged(folders: dict, names: list[str]) -> list[list[str]]:
    """Groups e.g. ElvUI + ElvUI_Options; parent first."""
    names = sorted(names, key=lambda n: (len(n), n.lower()))
    groups: dict[str, list[str]] = {}
    parent_of: dict[str, str] = {}
    for n in names:
        parent = None
        for p in groups:
            if len(p) >= 3 and n.lower().startswith(p.lower()) and n != p:
                nxt = n[len(p):len(p) + 1]
                deps = [d.lower() for d in folders[n]["deps"]]
                if nxt in ("_", "-", ".") or p.lower() in deps:
                    parent = p
                    break
        if parent:
            groups[parent].append(n)
            parent_of[n] = parent
        else:
            groups[n] = [n]
    return sorted(groups.values(), key=lambda g: folders[g[0]]["title"].lower())


def unmanaged_view(group: list[str], folders: dict) -> dict:
    main = folders[group[0]]
    return {
        "id": f"folder:{group[0]}",
        "managed": False,
        "provider": "",
        "providerLabel": "Manuell",
        "externalId": "",
        "name": main["title"],
        "author": main["author"],
        "version": main["version"],
        "notes": main["notes"],
        "folders": group,
        "missing": [],
        "url": "",
        "ignored": False,
        "source": "manual",
        "update": None,
        "hasBackup": False,
        "curseId": main["curseId"],
    }


def build_list(inst: dict, state: dict, folders: dict | None = None) -> dict:
    _CURRENT_INST.clear()
    _CURRENT_INST.update(inst)
    folders = scan_folders(inst) if folders is None else folders
    records = inst_state(state, inst)["addons"]
    owned = set()
    items = []
    for rec in records.values():
        owned.update(rec["folders"])
        items.append(managed_view(rec, folders))
    rest = [n for n in folders if n not in owned]
    items += [unmanaged_view(g, folders) for g in group_unmanaged(folders, rest)]
    items.sort(key=lambda i: (i["update"] is None, i["name"].lower()))
    return {
        "installation": inst,
        "addons": items,
        "counts": {
            "total": len(items),
            "managed": sum(1 for i in items if i["managed"]),
            "updates": sum(1 for i in items if i["update"]),
            "folders": len(folders),
        },
        "lastCheck": inst_state(state, inst).get("lastCheck", 0),
        "lastMatch": inst_state(state, inst).get("lastMatch", 0),
        "addonsPathExists": Path(inst["addonsPath"]).is_dir(),
    }


def adopt(inst: dict, state: dict, res: dict, folders_present: list[str], release_matched: bool) -> None:
    records = inst_state(state, inst)["addons"]
    if res["id"] in records:
        return
    records[res["id"]] = {
        "id": res["id"],
        "provider": res["provider"],
        "externalId": res["externalId"],
        "name": res["name"],
        "author": res["author"],
        "version": res["version"] if release_matched else "",
        "releaseId": res["releaseId"] if release_matched else "",
        "url": res["url"],
        "thumbnail": res.get("thumbnail", ""),
        "folders": folders_present,
        "source": "adopted",
        "ignored": False,
        "installedAt": int(time.time()),
        "updatedAt": int(time.time()),
        "latest": None,
    }


def cf_app_files() -> list[Path]:
    """AddonGameInstance.json of the CurseForge app (AppImage, Flatpak)."""
    if os.environ.get("WOWADDONS_CF_APP_FILE"):
        return [Path(os.environ["WOWADDONS_CF_APP_FILE"])]
    config = xdg("XDG_CONFIG_HOME", ".config")
    rel = Path("agent") / "GameInstances" / "AddonGameInstance.json"
    candidates = [
        config / "CurseForge" / rel,
        Path.home() / ".var/app/com.curseforge.CurseForge/config/CurseForge" / rel,
    ]
    return [c for c in candidates if c.is_file()]


def same_path(a: str, b: str) -> bool:
    try:
        return os.path.realpath(a.rstrip("/")) == os.path.realpath(b.rstrip("/"))
    except (OSError, ValueError):
        return False


def import_curseforge_app(inst: dict, state: dict, folders: dict | None = None) -> int:
    """Takes over what the CurseForge app installed: project, file and folders.

    No network. A record that came from the app is refreshed when the app has
    a newer file (higher file id); records this plugin installed are left alone,
    hub/TukUI guesses ("adopted") yield the folders to the app's record.
    """
    folders = scan_folders(inst) if folders is None else folders
    records = inst_state(state, inst)["addons"]
    count = 0
    for path in cf_app_files():
        try:
            instances = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for game in instances if isinstance(instances, list) else []:
            if not isinstance(game, dict) or not same_path(str(game.get("installPath", "")), inst["id"]):
                continue
            for addon in game.get("installedAddons") or []:
                f = addon.get("installedFile") or {}
                project, file_id = addon.get("addonID"), f.get("id")
                if not project or not file_id:
                    continue
                mods = [m.get("foldername") for m in f.get("modules") or [] if m.get("foldername")]
                present = [m for m in mods if m in folders]
                if not present:
                    continue
                rid = f"curseforge:{project}"
                rec = records.get(rid)
                if rec and rec.get("source") != "cfapp":
                    continue
                if rec and str(rec.get("releaseId", "")).isdigit() and int(rec["releaseId"]) > int(file_id):
                    continue  # updated by this plugin since
                for other_id, other in list(records.items()):
                    if other_id == rid or other.get("source") != "adopted":
                        continue
                    rest = [x for x in other["folders"] if x not in present]
                    if len(rest) != len(other["folders"]):
                        if rest:
                            other["folders"] = rest
                        else:
                            del records[other_id]
                owned_elsewhere = {x for r_id, r in records.items() if r_id != rid for x in r["folders"]}
                present = [m for m in present if m not in owned_elsewhere]
                if not present:
                    continue
                # The app lists modules in any order; the main folder is the one
                # named like the addon, else the shortest name (Questie, not QuestieTrace).
                wanted = re.sub(r"[^a-z0-9]", "", (addon.get("name") or "").lower())
                present.sort(key=lambda m: (re.sub(r"[^a-z0-9]", "", m.lower()) != wanted, len(m), m.lower()))
                main = folders.get(present[0], {})
                version = main.get("version") or re.sub(r"\.zip$", "", f.get("fileName", ""), flags=re.I)
                authors = addon.get("primaryAuthor") or ", ".join(a.get("name", "") for a in addon.get("authors") or [])
                latest = (rec or {}).get("latest")
                if latest and str(latest.get("releaseId", "")).isdigit() and int(latest["releaseId"]) <= int(file_id):
                    latest = None
                records[rid] = {
                    "id": rid,
                    "provider": "curseforge",
                    "externalId": str(project),
                    "name": clean_text(addon.get("name", "")) or main.get("title", present[0]),
                    "author": clean_text(authors),
                    "version": version,
                    "releaseId": str(file_id),
                    "url": addon.get("webSiteURL", ""),
                    "thumbnail": addon.get("thumbnailUrl", ""),
                    "folders": present,
                    "source": "cfapp",
                    "ignored": bool(rec and rec.get("ignored")),
                    "installedAt": (rec or {}).get("installedAt") or int(time.time()),
                    "updatedAt": int(time.time()),
                    "latest": latest or {"version": version, "releaseId": str(file_id), "updated": f.get("fileDate", "")},
                }
                count += 1
    return count


def cf_app_signature() -> str:
    sig = []
    for path in cf_app_files():
        try:
            st = path.stat()
            sig.append(f"{path}:{st.st_mtime_ns}:{st.st_size}")
        except OSError:
            pass
    return "|".join(sig)


def match_unmanaged(inst: dict, state: dict, settings: dict) -> dict:
    folders = scan_folders(inst)
    records = inst_state(state, inst)["addons"]
    stats = {"hub": 0, "tukui": 0, "curseforge": 0, "cfapp": 0, "errors": []}
    stats["cfapp"] = import_curseforge_app(inst, state, folders)
    inst_state(state, inst)["cfAppSig"] = cf_app_signature()
    owned = {f for r in records.values() for f in r["folders"]}
    unmanaged = [n for n in folders if n not in owned]
    if not unmanaged:
        return stats

    # 1) WowUp Hub by fingerprint: exact releases, no guessing.
    fps = fingerprints_for(inst, state, folders, unmanaged)
    by_fp: dict[str, list[str]] = {}
    for name, fp in fps.items():
        by_fp.setdefault(fp, []).append(name)
    if fps:
        try:
            for i in range(0, len(by_fp), 200):
                chunk = list(by_fp)[i:i + 200]
                data = http(f"{HUB_API}/addons/fingerprint", data={"fingerprints": chunk})
                for addon in data.get("exactMatches") or []:
                    rel = addon.get("matched_release") or {}
                    rel_folders = rel.get("addonFolders") or []
                    present = [f["folder_name"] for f in rel_folders
                               if f.get("folder_name") in folders and f["folder_name"] not in owned
                               and fps.get(f["folder_name"]) == f.get("fingerprint")]
                    if not present:
                        continue
                    present += [f["folder_name"] for f in rel_folders
                                if f.get("folder_name") in folders and f["folder_name"] not in owned
                                and f["folder_name"] not in present]
                    res = hub_result(addon, inst, True, release=rel)
                    if not res:
                        gvs = rel.get("game_versions") or []
                        other = dict(inst, hubType=gvs[0]["game_type"]) if gvs else None
                        res = hub_result(addon, other, True, release=rel) if other else None
                    if res:
                        adopt(inst, state, res, present, True)
                        owned.update(present)
                        stats["hub"] += 1
        except UserError as err:
            stats["errors"].append(f"WowUp Hub: {err}")

    # 1b) The fingerprint index misses some releases (e.g. Questie bundles):
    # search the hub by folder name and accept only exact fingerprint hits.
    remaining = [n for n in folders if n not in owned]
    heads = [g[0] for g in group_unmanaged(folders, remaining)][:60]
    if heads:
        from concurrent.futures import ThreadPoolExecutor

        def lookup(name):
            try:
                q = urllib.parse.urlencode({"query": name, "limit": 5})
                return http(f"{HUB_API}/addons/search/{inst['hubType']}?{q}", timeout=15).get("addons") or []
            except UserError:
                return []

        with ThreadPoolExecutor(max_workers=6) as pool:
            found = list(pool.map(lookup, heads))
        for addons in found:
            for addon in addons:
                for rel in addon.get("releases") or []:
                    hits = [f["folder_name"] for f in rel.get("addonFolders") or []
                            if f.get("folder_name") in folders and f["folder_name"] not in owned
                            and fingerprints_for(inst, state, folders, [f["folder_name"]]).get(f["folder_name"]) == f.get("fingerprint")]
                    if hits:
                        hits += [f["folder_name"] for f in rel.get("addonFolders") or []
                                 if f.get("folder_name") in folders and f["folder_name"] not in owned
                                 and f["folder_name"] not in hits]
                        res = hub_result(addon, inst, True, release=rel)
                        if res:
                            adopt(inst, state, res, hits, True)
                            owned.update(hits)
                            stats["hub"] += 1
                        break

    # 2) TukUI by directory set (ElvUI, Tukui).
    remaining = [n for n in folders if n not in owned]
    try:
        for a in tukui_all():
            dirs = a.get("directories") or []
            if dirs and dirs[0] in remaining:
                res = tukui_result(a)
                present = [d for d in dirs if d in folders and d not in owned]
                installed_version = folders[dirs[0]]["version"]
                adopt(inst, state, res, present, installed_version == res["version"])
                if installed_version and installed_version != res["version"]:
                    records[res["id"]]["version"] = installed_version
                    records[res["id"]]["releaseId"] = installed_version
                owned.update(present)
                stats["tukui"] += 1
    except UserError as err:
        stats["errors"].append(f"TukUI: {err}")

    # 3) CurseForge by TOC project id (only with own API key).
    if (settings.get("curseforgeApiKey") or "").strip():
        remaining = [n for n in folders if n not in owned and folders[n]["curseId"].isdigit()]
        ids = sorted({folders[n]["curseId"] for n in remaining})
        if ids:
            try:
                got = cf_get(inst, ids, settings)
                for cid, res in got.items():
                    if not res:
                        continue
                    present = [n for n in remaining if folders[n]["curseId"] == cid and n not in owned]
                    present += [f for f in res["folders"] if f in folders and f not in owned and f not in present]
                    if present:
                        adopt(inst, state, res, present, False)
                        rec = records[res["id"]]
                        rec["version"] = folders[present[0]]["version"]
                        owned.update(present)
                        stats["curseforge"] += 1
            except UserError as err:
                stats["errors"].append(f"CurseForge: {err}")
    inst_state(state, inst)["lastMatch"] = int(time.time())
    return stats


def check_updates(inst: dict, state: dict, settings: dict) -> list[str]:
    records = inst_state(state, inst)["addons"]
    errors = []
    by_provider: dict[str, list[str]] = {}
    for rec in records.values():
        by_provider.setdefault(rec["provider"], []).append(rec["externalId"])
    for provider, ids in by_provider.items():
        if provider not in PROVIDERS:
            continue
        try:
            got = {}
            chunk = 50
            for i in range(0, len(ids), chunk):
                got.update(PROVIDERS[provider]["get"](inst, ids[i:i + chunk], settings))
        except UserError as err:
            errors.append(f"{PROVIDERS[provider]['label']}: {err}")
            continue
        for rec in records.values():
            if rec["provider"] != provider:
                continue
            latest = got.get(str(rec["externalId"]))
            rec["latest"] = {
                "version": latest["version"],
                "releaseId": latest["releaseId"],
                "updated": latest.get("updated", ""),
            } if latest else None
    inst_state(state, inst)["lastCheck"] = int(time.time())
    return errors


# --------------------------------------------------------------------------
# URL import


def resolve_url(inst: dict, url: str, settings: dict) -> dict:
    url = url.strip()
    if not re.match(r"^https?://", url):
        url = "https://" + url
    m = GH_URL_RE.search(url + "/")
    if m:
        return gh_result(m.group(1), m.group(2), inst, settings)
    m = re.search(r"curseforge\.com/wow/addons/([A-Za-z0-9_-]+)", url)
    if m:
        hits = cf_search(inst, "", settings, slug=m.group(1))
        if not hits:
            raise UserError(f"CurseForge-Addon '{m.group(1)}' hat keine Version für {inst['flavor']}.")
        return hits[0]
    m = re.search(r"tukui\.org/.*?(elvui|tukui)", url, re.I)
    if m:
        return provider_get_one(inst, "tukui", m.group(1).lower(), settings)
    m = re.search(r"wowup\.io/addons/(\d+)", url)
    if m:
        return provider_get_one(inst, "hub", m.group(1), settings)
    if "wowinterface.com" in url:
        raise UserError("WowInterface wird noch nicht unterstützt. Direkten ZIP-Link verwenden.")
    path = urllib.parse.urlparse(url).path
    if path.lower().endswith(".zip"):
        name = urllib.parse.unquote(Path(path).stem)
        ext_id = hashlib.sha1(url.encode()).hexdigest()[:12]
        return result("url", ext_id, name, url=url, download_url=url, version="", release_id="")
    raise UserError("Unbekannter Link. Unterstützt: GitHub, CurseForge, TukUI, WowUp, direkte .zip-Links.")


# --------------------------------------------------------------------------
# commands


def cmd_installations(args, settings):
    insts = find_installations(settings, use_cache=not args.rescan)
    state = load_state()
    for inst in insts:
        records = state["installs"].get(inst["id"], {}).get("addons", {})
        inst["updates"] = sum(
            1 for r in records.values()
            if not r.get("ignored") and r.get("latest") and r["latest"].get("releaseId") and r["latest"]["releaseId"] != r.get("releaseId")
        )
    return {"installations": insts}


def cmd_list(args, settings):
    inst = get_installation(settings, args.inst)
    sig = cf_app_signature()
    if sig and not args.match and load_state()["installs"].get(inst["id"], {}).get("cfAppSig") != sig:
        with Locked():
            state = load_state()
            imported = import_curseforge_app(inst, state)
            inst_state(state, inst)["cfAppSig"] = sig
            save_state(state)
        if imported and not args.check:
            out = build_list(inst, state)
            out["message"] = f"{imported} Addon(s) aus der CurseForge-App übernommen."
            return out
    if args.match or args.check:
        with Locked():
            state = load_state()
            info = {}
            if args.match:
                info["match"] = match_unmanaged(inst, state, settings)
            if args.check:
                info["checkErrors"] = check_updates(inst, state, settings)
            save_state(state)
            out = build_list(inst, state)
            out.update(info)
            return out
    return build_list(inst, load_state())


def cmd_search(args, settings):
    inst = get_installation(settings, args.inst)
    provider = args.provider
    if provider not in PROVIDERS or not PROVIDERS[provider]["search"]:
        raise UserError(f"Suche nicht verfügbar für: {provider}")
    if args.featured:
        if provider == "hub":
            results = hub_featured(inst, args.featured, settings)
        elif provider == "curseforge":
            results = cf_search(inst, "", settings, sort="3" if args.featured == "latest" else "2")
        else:
            results = tukui_search(inst, "", settings)
    else:
        results = PROVIDERS[provider]["search"](inst, args.query or "", settings)
    records = load_state()["installs"].get(inst["id"], {}).get("addons", {})
    present = set(scan_folders(inst)) if results else set()
    for r in results:
        r["installed"] = r["id"] in records
        r["folderPresent"] = bool(r["folders"]) and all(f in present for f in r["folders"])
    return {"results": results, "provider": provider}


def cmd_install(args, settings):
    inst = get_installation(settings, args.inst)
    if args.url:
        res = resolve_url(inst, args.url, settings)
    else:
        res = provider_get_one(inst, args.provider, args.id, settings)
    with Locked():
        state = load_state()
        rec = install_result(inst, state, res)
        save_state(state)
        out = build_list(inst, state)
    out["message"] = f"{rec['name']} {rec['version']} installiert.".replace("  ", " ")
    return out


def cmd_update(args, settings):
    inst = get_installation(settings, args.inst)
    with Locked():
        state = load_state()
        records = inst_state(state, inst)["addons"]
        if args.all:
            errs = check_updates(inst, state, settings)
            targets = [r for r in records.values() if not r.get("ignored") and r.get("latest")
                       and r["latest"].get("releaseId") and r["latest"]["releaseId"] != r.get("releaseId")]
        else:
            if args.id not in records:
                raise UserError("Addon wird nicht verwaltet.")
            targets = [records[args.id]]
            errs = []
        done, failed = [], []
        for rec in list(targets):
            try:
                res = provider_get_one(inst, rec["provider"], rec["externalId"], settings)
                if rec["provider"] == "url":
                    raise UserError("Direkt-Link-Addons haben keine Update-Quelle.")
                install_result(inst, state, res, source=rec.get("source", "installed"))
                done.append(rec["name"])
            except UserError as err:
                failed.append(f"{rec['name']}: {err}")
            save_state(state)
        out = build_list(inst, state)
    parts = []
    if done:
        parts.append(f"{len(done)} aktualisiert")
    if failed:
        parts.append(f"{len(failed)} fehlgeschlagen")
    out["message"] = ", ".join(parts) or "Alles aktuell."
    out["errors"] = errs + failed
    return out


def cmd_remove(args, settings):
    inst = get_installation(settings, args.inst)
    with Locked():
        state = load_state()
        records = inst_state(state, inst)["addons"]
        if args.id.startswith("folder:"):
            folders = scan_folders(inst)
            owned = {f for r in records.values() for f in r["folders"]}
            unmanaged = [n for n in folders if n not in owned]
            group = next((g for g in group_unmanaged(folders, unmanaged) if g[0] == args.id[7:]), None)
            if not group:
                raise UserError("Ordner nicht gefunden.")
            move_to_backup(inst, args.id, group, None)
            name = folders[group[0]]["title"]
        else:
            rec = records.get(args.id)
            if not rec:
                raise UserError("Addon wird nicht verwaltet.")
            move_to_backup(inst, args.id, rec["folders"], rec)
            del records[args.id]
            name = rec["name"]
        prune_backups(inst, args.id)
        save_state(state)
        out = build_list(inst, state)
    out["message"] = f"{name} entfernt (Sicherung unter Einstellungen löschbar)."
    return out


def cmd_rollback(args, settings):
    inst = get_installation(settings, args.inst)
    with Locked():
        state = load_state()
        records = inst_state(state, inst)["addons"]
        root = backup_root(inst, args.id)
        backups = sorted(root.iterdir()) if root.is_dir() else []
        if not backups:
            raise UserError("Keine Sicherung für dieses Addon vorhanden.")
        backup = backups[-1]
        meta = json.loads((backup / "record.json").read_text())
        current = records.get(args.id)
        current_folders = sorted(set((current or {}).get("folders", [])) | set(meta["folders"]))
        # Current files go to a new backup, so a rollback can be undone.
        newer = move_to_backup(inst, args.id, current_folders, current)
        restore_backup(inst, backup)
        old = meta.get("record")
        if old:
            old["latest"] = (current or {}).get("latest")
            records[args.id] = old
        else:
            records.pop(args.id, None)
        if newer:
            prune_backups(inst, args.id)
        save_state(state)
        out = build_list(inst, state)
    out["message"] = "Vorherige Version wiederhergestellt."
    return out


def cmd_ignore(args, settings):
    inst = get_installation(settings, args.inst)
    with Locked():
        state = load_state()
        rec = inst_state(state, inst)["addons"].get(args.id)
        if not rec:
            raise UserError("Addon wird nicht verwaltet.")
        rec["ignored"] = args.on
        save_state(state)
        out = build_list(inst, state)
    out["message"] = f"Updates für {rec['name']} " + ("ignoriert." if args.on else "wieder aktiv.")
    return out


def dir_size(path: Path) -> int:
    total = 0
    for dirpath, _d, names in os.walk(path):
        for n in names:
            try:
                total += os.lstat(os.path.join(dirpath, n)).st_size
            except OSError:
                pass
    return total


def cmd_backups(args, settings):
    if args.clear:
        with Locked():
            shutil.rmtree(BACKUP_DIR, ignore_errors=True)
    size = dir_size(BACKUP_DIR) if BACKUP_DIR.is_dir() else 0
    count = sum(1 for _ in BACKUP_DIR.glob("*/*/*")) if BACKUP_DIR.is_dir() else 0
    return {"bytes": size, "count": count, "path": str(BACKUP_DIR)}


def cmd_doctor(args, settings):
    insts = find_installations(settings)
    return {
        "version": VERSION,
        "python": sys.version.split()[0],
        "dataDir": str(DATA_DIR),
        "cacheDir": str(CACHE_DIR),
        "installations": len(insts),
        "curseforgeKey": bool((settings.get("curseforgeApiKey") or "").strip()),
        "githubToken": bool((settings.get("githubToken") or "").strip()),
        "customPaths": custom_paths(settings),
    }


def build_parser():
    p = argparse.ArgumentParser(prog="wowaddons")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("installations")
    s.add_argument("--rescan", action="store_true")
    s = sub.add_parser("list")
    s.add_argument("--inst", required=True)
    s.add_argument("--match", action="store_true")
    s.add_argument("--check", action="store_true")
    s = sub.add_parser("search")
    s.add_argument("--inst", required=True)
    s.add_argument("--provider", default="hub")
    s.add_argument("--query", default="")
    s.add_argument("--featured", choices=["popular", "latest"])
    s = sub.add_parser("install")
    s.add_argument("--inst", required=True)
    s.add_argument("--provider")
    s.add_argument("--id")
    s.add_argument("--url")
    s = sub.add_parser("update")
    s.add_argument("--inst", required=True)
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--id")
    g.add_argument("--all", action="store_true")
    for name in ("remove", "rollback"):
        s = sub.add_parser(name)
        s.add_argument("--inst", required=True)
        s.add_argument("--id", required=True)
    s = sub.add_parser("ignore")
    s.add_argument("--inst", required=True)
    s.add_argument("--id", required=True)
    s.add_argument("--off", dest="on", action="store_false")
    s.set_defaults(on=True)
    s = sub.add_parser("backups")
    s.add_argument("--clear", action="store_true")
    sub.add_parser("doctor")
    return p


COMMANDS = {
    "installations": cmd_installations, "list": cmd_list, "search": cmd_search, "install": cmd_install,
    "update": cmd_update, "remove": cmd_remove, "rollback": cmd_rollback, "ignore": cmd_ignore,
    "backups": cmd_backups, "doctor": cmd_doctor,
}


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "install" and not args.url and not (args.provider and args.id):
        out = {"ok": False, "error": "install braucht --url oder --provider und --id."}
    else:
        try:
            out = {"ok": True, **COMMANDS[args.cmd](args, load_settings())}
        except UserError as err:
            out = {"ok": False, "error": str(err)}
        except Exception as err:  # noqa: BLE001 - the UI must always get JSON
            out = {"ok": False, "error": f"Interner Fehler: {type(err).__name__}: {err}"}
    sys.stdout.write(json.dumps(out, ensure_ascii=False))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
