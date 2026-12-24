#!/usr/bin/env python3
"""Backend of the DMS "WoW Addons" plugin.

Detects World of Warcraft installations, lists installed addons, searches
WowUp Hub / CurseForge / TukUI / WowInterface / GitHub and installs, updates,
removes and rolls back addons. Python standard library only; every command
prints one JSON object on stdout ({"ok": true, ...} or {"ok": false, "error": "..."}).

Network requests never run while the state lock is held: commands fetch
first, then take the lock, reload the state and apply their result.

The WowUp fingerprint algorithm and the client/provider tables follow
WowUp (GPL-3.0) as adapted by WoWDeck (https://github.com/sigboe/wowdeck).
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import html
import http.client as httpclient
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
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

VERSION = "0.2.0"
PLUGIN_ID = "wowAddons"
USER_AGENT = f"dms-wowaddons/{VERSION}"

HUB_API = "https://hub.wowup.io"
HUB_WEB = "https://wowup.io"
CF_API = "https://api.curseforge.com/v1"
# The website's own API: no key, files and changelog of one project only.
# Used for update checks, downloads and changelogs when no API key is set.
CF_WEB_API = "https://www.curseforge.com/api/v1"
TUKUI_API = "https://api.tukui.org/v1/addons"
WOWI_API = "https://api.mmoui.com/v3/game/WOW"
WOWI_WEB = "https://www.wowinterface.com"
GH_API = "https://api.github.com"

# Voice packs (Spoken German Audio …) ship 500+ MB of already compressed audio.
MAX_DOWNLOAD = 2 * 1024 * 1024 * 1024
MAX_UNPACKED = 4 * 1024 * 1024 * 1024
MAX_MEMBERS = 50000
MAX_IMPORT = 500
MAX_DEPS = 40
CF_REQUIRED = 3  # CurseForge relationType "RequiredDependency"
HTTP_TIMEOUT = 30
WTF_KEEP = 5
LOCK_WAIT = 120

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
ALL_FLAVOR_WORDS = ["mainline", "classic", "vanilla", "bcc", "tbc", "wrath", "wotlk", "wotlkc", "cata", "mists", "forever", "era"]
# Fallback when a flavor folder has no .flavor.info (product code in .build.info).
PRODUCTS = {
    "_retail_": "wow", "_ptr_": "wowt", "_xptr_": "wowxptr", "_beta_": "wow_beta",
    "_classic_": "wow_classic", "_classic_ptr_": "wow_classic_ptr", "_classic_era_": "wow_classic_era",
    "_classic_era_ptr_": "wow_classic_era_ptr", "_forever_": "wowf",
}


class UserError(Exception):
    """An error whose message is shown to the user as is."""


class KeyRejected(UserError):
    """CurseForge refused the configured API key (HTTP 401/403)."""


# --------------------------------------------------------------------------
# paths, settings, state


def xdg(name: str, fallback: str) -> Path:
    value = os.environ.get(name)
    return Path(value) if value else Path.home() / fallback


DATA_DIR = Path(os.environ.get("WOWADDONS_DATA_DIR") or (xdg("XDG_DATA_HOME", ".local/share") / "dms-wowaddons"))
CACHE_DIR = Path(os.environ.get("WOWADDONS_CACHE_DIR") or (xdg("XDG_CACHE_HOME", ".cache") / "dms-wowaddons"))
STATE_FILE = DATA_DIR / "state.json"
BACKUP_DIR = DATA_DIR / "backups"
WTF_DIR = DATA_DIR / "wtf"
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


def setting_on(settings: dict, key: str, default: bool) -> bool:
    value = settings.get(key, default)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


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
    """Exclusive lock for the short phase that changes files or state."""

    def __enter__(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.fh = open(LOCK_FILE, "w")
        deadline = time.time() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except BlockingIOError:
                if time.time() > deadline:
                    self.fh.close()
                    raise UserError("Eine andere Addon-Aktion läuft noch.")
                time.sleep(0.2)

    def __exit__(self, *exc):
        fcntl.flock(self.fh, fcntl.LOCK_UN)
        self.fh.close()


def load_state() -> dict:
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(state, dict) and isinstance(state.get("installs"), dict):
            state.setdefault("fingerprints", {})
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

SECRET_HEADERS = {"authorization", "x-api-key"}


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    """No https -> http downgrade; credentials never follow to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is None:
            return None
        old, nxt = urllib.parse.urlparse(req.full_url), urllib.parse.urlparse(new.full_url)
        if old.scheme == "https" and nxt.scheme != "https":
            raise UserError(f"Unsichere Weiterleitung von {old.hostname} auf {nxt.scheme}:// abgelehnt.")
        if (old.hostname or "").lower() != (nxt.hostname or "").lower():
            for store in (new.headers, new.unredirected_hdrs):
                for key in [k for k in store if k.lower() in SECRET_HEADERS]:
                    del store[key]
        return new


OPENER = urllib.request.build_opener(SafeRedirect)


def http(url: str, *, data=None, headers=None, raw=False, limit=MAX_DOWNLOAD, timeout=HTTP_TIMEOUT, to_file=None):
    """GET/POST url. Returns parsed JSON, bytes (raw) or None (written to to_file)."""
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    hdrs.update(headers or {})
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=hdrs, method="POST" if body is not None else "GET")
    host = urllib.parse.urlparse(url).hostname or url
    chunks: list[bytes] = []
    try:
        with OPENER.open(req, timeout=timeout) as resp:
            size = 0
            out = open(to_file, "wb") if to_file else None
            try:
                while True:
                    chunk = resp.read(1 << 16)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > limit:
                        raise UserError(f"Download von {host} ist zu groß.")
                    if out:
                        out.write(chunk)
                    else:
                        chunks.append(chunk)
            finally:
                if out:
                    out.close()
    except urllib.error.HTTPError as err:
        if err.code in (401, 403) and "curseforge" in host:
            if any(k.lower() == "x-api-key" for k in hdrs):
                raise KeyRejected("CurseForge lehnt den API-Key ab (HTTP %d)." % err.code)
            raise UserError("CurseForge blockt die Anfrage (HTTP %d)." % err.code)
        if err.code in (403, 429) and "github" in host:
            raise UserError(f"GitHub-Limit erreicht (HTTP {err.code}). Optional GitHub-Token in den Einstellungen setzen.")
        if err.code == 429:
            raise UserError(f"Zu viele Anfragen an {host} (HTTP 429). Später erneut versuchen.")
        if err.code == 404:
            raise UserError(f"Nicht gefunden: {url}")
        raise UserError(f"{host} antwortet mit HTTP {err.code}.")
    except urllib.error.URLError as err:
        raise UserError(f"{host} nicht erreichbar: {err.reason}")
    except TimeoutError:
        raise UserError(f"{host} antwortet nicht (Timeout).")
    except (OSError, httpclient.HTTPException) as err:
        raise UserError(f"Verbindung zu {host} abgebrochen: {err}")
    if to_file:
        return None
    payload = b"".join(chunks)
    if raw:
        return payload
    try:
        return json.loads(payload.decode("utf-8"))
    except ValueError:
        raise UserError(f"{host} lieferte keine gültige Antwort.")


def cf_headers(settings: dict) -> dict:
    key = cf_key(settings)
    if not key:
        raise UserError("CurseForge braucht einen eigenen API-Key (Einstellungen → CurseForge API-Key).")
    if re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", key, re.I):
        # Author tokens (authors.curseforge.com) only work for the upload API.
        raise KeyRejected("Das ist ein CurseForge-Author-Token, kein API-Key. "
                          "Den API-Key gibt es unter console.curseforge.com (beginnt mit $2a$10$).")
    return {"X-Api-Key": key}


def cf_key(settings: dict) -> str:
    return (settings.get("curseforgeApiKey") or "").strip()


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
    "windows nt", "windows media player", "microsoft",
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
    queue = deque([(root, 0)])
    visited = 0
    while queue and time.time() < deadline and visited < 40000:
        current, depth = queue.popleft()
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
    # The id is the flavor folder: describe it directly instead of scanning
    # the disk (a scan takes up to 8 s once the cache is an hour old).
    p = Path(inst_id)
    if p.is_dir():
        inst = describe_install(p, "auto")
        if inst:
            return inst
    raise UserError(f"WoW-Installation nicht gefunden: {inst_id}")


def game_version(inst: dict) -> str:
    """Client version (e.g. 11.2.5.63906) from .build.info, '' if unknown."""
    product = ""
    try:
        lines = [l.strip() for l in (Path(inst["id"]) / ".flavor.info").read_text(errors="replace").splitlines()]
        product = next((l for l in reversed(lines) if l and "!" not in l), "")
    except OSError:
        pass
    product = product or PRODUCTS.get(inst["folder"], "")
    try:
        text = (Path(inst["root"]) / ".build.info").read_text(errors="replace")
    except OSError:
        return ""
    rows = [l.split("|") for l in text.splitlines() if l.strip()]
    if len(rows) < 2:
        return ""
    header = [h.split("!")[0].strip().lower() for h in rows[0]]
    if "version" not in header:
        return ""
    vi = header.index("version")
    pi = header.index("product") if "product" in header else None
    data = [r for r in rows[1:] if len(r) == len(header)]
    if pi is None:
        return data[0][vi] if len(data) == 1 else ""
    return next((r[vi] for r in data if r[pi] == product and r[vi]), "")


def version_key(version: str) -> tuple[int, int] | None:
    m = re.match(r"^(\d+)\.(\d+)", version or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def interface_key(value: str) -> tuple[int, int] | None:
    if not value.isdigit() or len(value) < 5:
        return None
    n = int(value)
    return (n // 10000, (n // 100) % 100)


# --------------------------------------------------------------------------
# TOC parsing


COLOR_RE = re.compile(r"\|c[0-9a-fA-F]{8}|\|c[nN][A-Z_]+:|\|r|\|T[^|]*\|t|\|A[^|]*\|a")


def clean_text(value: str) -> str:
    return re.sub(r"\s{2,}", " ", COLOR_RE.sub("", value or "").replace("||", "|")).strip()


def pick_toc(folder: Path, inst: dict) -> tuple[Path | None, bool]:
    """The TOC the client loads, and whether the client loads it at all."""
    name = folder.name.lower()
    tocs = {}
    try:
        for entry in os.scandir(folder):
            if entry.is_file() and entry.name.lower().endswith(".toc"):
                tocs[entry.name.lower()[:-4]] = Path(entry.path)
    except OSError:
        return None, False
    if not tocs:
        return None, False
    client = CLIENT_BY_FOLDER.get(inst["folder"])
    suffixes = client[5] if client else []
    for suffix in suffixes:
        for sep in ("_", "-"):
            hit = tocs.get(f"{name}{sep}{suffix}")
            if hit:
                return hit, True
    if name in tocs:
        return tocs[name], True
    for stem, path in sorted(tocs.items()):
        if stem.startswith(name):
            rest = stem[len(name):].lstrip("_-")
            return path, rest not in ALL_FLAVOR_WORDS or rest in suffixes
    return None, False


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


def tree_stats(path: Path) -> tuple[int, int, int]:
    """(files, bytes, newest mtime in ns) of a folder tree."""
    files = size = newest = 0
    stack = [str(path)]
    while stack:
        try:
            it = os.scandir(stack.pop())
        except OSError:
            continue
        with it:
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                files += 1
                size += st.st_size
                newest = max(newest, st.st_mtime_ns)
    return files, size, newest


def scan_folders(inst: dict) -> dict:
    addons_path = Path(inst["addonsPath"])
    folders: dict = {}
    if not addons_path.is_dir():
        return folders
    try:
        entries = sorted(os.scandir(addons_path), key=lambda e: e.name.lower())
    except OSError:
        return folders
    for entry in entries:
        if entry.name.startswith(".") or not entry.is_dir():
            continue
        folder = Path(entry.path)
        toc, compatible = pick_toc(folder, inst)
        if not toc:
            continue
        meta = parse_toc(toc)
        deps = toc_list(meta.get("Dependencies", "")) + toc_list(meta.get("RequiredDeps", "")) + toc_list(meta.get("Dependancies", ""))
        title = clean_text(meta.get("Title", "")) or entry.name
        files, size, newest = tree_stats(folder)
        folders[entry.name] = {
            "name": entry.name,
            "title": title,
            "version": clean_text(meta.get("Version", "")),
            "author": clean_text(meta.get("Author", "")),
            "notes": clean_text(meta.get("Notes", "")),
            "interface": meta.get("Interface", ""),
            "interfaces": toc_list(meta.get("Interface", "")),
            "deps": deps,
            "curseId": meta.get("X-Curse-Project-ID", "").strip(),
            "wowiId": meta.get("X-WoWI-ID", "").strip(),
            "wagoId": meta.get("X-Wago-ID", "").strip(),
            "loadOnDemand": meta.get("LoadOnDemand", "").strip() == "1",
            "compatible": compatible,
            "toc": str(toc),
            "size": size,
            "sig": f"{files}:{size}:{newest}",
            "mtime": newest / 1e9,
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
    seen: set[str] = set()
    infos = []
    for f in files:
        rel = f.lower().replace(parent, "", 1)
        if TOC_FILE_RE.search(rel):
            infos.append(f)
        elif BINDINGS_RE.search(rel):
            matching.append(f)
            seen.add(f)

    def process(path: str, depth: int = 0) -> None:
        native = file_map.get(os.path.normpath(path).lower())
        if not native or native in seen or depth > 40:
            return
        matching.append(native)
        seen.add(native)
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
    """Cached by a signature over every file (count, size, newest mtime)."""
    cache = state.setdefault("fingerprints", {}).setdefault(inst["id"], {})
    out = {}
    for name in names:
        info = folders.get(name)
        if not info:
            continue
        hit = cache.get(name)
        if hit and hit.get("sig") == info["sig"]:
            out[name] = hit["fp"]
            continue
        fp = wowup_fingerprint(Path(inst["addonsPath"]) / name)
        cache[name] = {"fp": fp, "sig": info["sig"]}
        out[name] = fp
    return out


def prune_fingerprints(inst: dict, state: dict, folders: dict) -> None:
    cache = state.setdefault("fingerprints", {}).get(inst["id"])
    if cache:
        for name in [n for n in cache if n not in folders]:
            del cache[name]


# --------------------------------------------------------------------------
# providers: shared result shape
#
# get(inst, ids, settings) returns {id: result | None | UserError}: None means
# "no release for this flavor", a UserError that this one id could not be
# checked (the caller keeps what it knew). A failure of the whole request raises.


def strip_html(value: str, limit: int = 400) -> str:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", value or "", flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", html.unescape(text)).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


BBCODE_RE = re.compile(r"\[/?(?:b|i|u|s|size|color|font|url|email|img|list|\*|code|quote|indent|center|left|right|highlight)(?:=[^\]]*)?\]", re.I)


def html_to_text(value: str, limit: int = 8000) -> str:
    """Readable plain text from HTML, Markdown or BBCode changelogs."""
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", value or "")
    t = re.sub(r"(?i)<br\s*/?>", "\n", t)
    t = re.sub(r"(?i)<li[^>]*>", "\n• ", t)
    t = re.sub(r"(?i)<h\d[^>]*>", "\n\n", t)
    t = re.sub(r"(?i)</(p|div|h\d|ul|ol|tr|li)>", "\n", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = BBCODE_RE.sub("", html.unescape(t))
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t\f\v]+", " ", l).strip() for l in t.split("\n")]
    t = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"


def result(provider, external_id, name, *, author="", summary="", version="", downloads=0, url="",
           thumbnail="", release_id="", download_url="", folders=None, updated="", deps=None) -> dict:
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
        # Required CurseForge project ids; None = not known yet (fetched on install).
        "deps": deps,
    }


def with_prerelease(settings: dict, pre) -> dict:
    return settings if pre is None else dict(settings, includePrerelease=bool(pre))


def effective_prerelease(rec: dict, settings: dict) -> bool:
    pre = rec.get("prerelease")
    return bool(settings.get("includePrerelease")) if pre is None else bool(pre)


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


def hub_raw(inst, ids) -> list[dict]:
    data = http(f"{HUB_API}/addons/batch/{inst['hubType']}", data={"addonIds": [int(i) for i in ids]})
    return data.get("addons") or []


def hub_get(inst, ids, settings):
    pre = bool(settings.get("includePrerelease"))
    out = {str(i): None for i in ids}
    for a in hub_raw(inst, ids):
        out[str(a["id"])] = hub_result(a, inst, pre)
    return out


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
    download = f.get("downloadUrl") or f"{CF_WEB_API}/mods/{mod['id']}/files/{f['id']}/download"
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
        deps=[str(d["modId"]) for d in f["dependencies"] if d.get("relationType") == CF_REQUIRED and d.get("modId")]
        if isinstance(f.get("dependencies"), list) else None,
    )


def cf_search(inst, query, settings, sort="2", slug=""):
    params = {"gameId": 1, "classId": 1, "gameVersionTypeId": inst["cfType"], "pageSize": 30,
              "sortField": sort, "sortOrder": "desc"}
    if query:
        params["searchFilter"] = query
    if slug:
        params["slug"] = slug
    headers = cf_headers(settings)
    try:
        data = http(f"{CF_API}/mods/search?{urllib.parse.urlencode(params)}", headers=headers)
    except KeyRejected:
        # Some keys may read mods and files but are refused /mods/search.
        raise UserError("CurseForge verweigert die Suche mit diesem API-Key (HTTP 403). "
                        "Updates und Erkennen funktionieren unabhängig davon.")
    pre = bool(settings.get("includePrerelease"))
    return [r for r in (cf_result(m, inst, pre) for m in data.get("data") or []) if r]


def cf_featured(inst, which, settings):
    return cf_search(inst, "", settings, sort="3" if which == "latest" else "2")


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
    pre = bool(settings.get("includePrerelease"))

    def one(mod_id):
        try:
            return mod_id, cf_public_latest(inst, mod_id, pre)
        except UserError as err:
            return mod_id, err

    with ThreadPoolExecutor(max_workers=6) as pool:
        rows = list(pool.map(one, [str(i) for i in ids]))
    if rows and all(isinstance(v, UserError) for _, v in rows):
        raise rows[0][1]
    return dict(rows)


def required_deps(res: dict) -> list[tuple[str, str]]:
    """(CurseForge project id, name) of every addon the release requires.

    Only CurseForge declares dependencies. Keyed results carry them; keyless
    ones ask the website API, which needs no key for this either.
    """
    if res.get("provider") != "curseforge":
        return []
    if res.get("deps") is not None:
        return [(str(i), "") for i in res["deps"]]
    data = http(f"{CF_WEB_API}/mods/{int(res['externalId'])}/files/{int(res['releaseId'])}/dependencies"
                "?index=0&pageSize=50")
    return [(str(d["id"]), clean_text(d.get("name") or "")) for d in data.get("data") or []
            if d.get("type") == "RequiredDependency" and d.get("id")]


def cf_get(inst, ids, settings):
    if not cf_key(settings):
        return cf_get_public(inst, ids, settings)
    pre = bool(settings.get("includePrerelease"))
    try:
        data = http(f"{CF_API}/mods", data={"modIds": [int(i) for i in ids]}, headers=cf_headers(settings))
    except KeyRejected:
        # A bad key must not block updates: the website API needs none.
        return cf_get_public(inst, ids, settings)
    out = {str(i): None for i in ids}
    for m in data.get("data") or []:
        out[str(m["id"])] = cf_result(m, inst, pre)
    return out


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


def tukui_key(a: dict) -> str:
    return str(a.get("slug") or a.get("id") or "")


def tukui_result(a: dict) -> dict:
    return result(
        "tukui", tukui_key(a), a.get("name", ""), author=a.get("author", ""),
        summary=strip_html(a.get("small_desc", "")), version=a.get("version", ""),
        url=a.get("web_url", ""), thumbnail=a.get("logo_square_url") or a.get("logo_url") or "",
        release_id=a.get("version", ""), download_url=a.get("url", ""), folders=a.get("directories") or [],
        updated=a.get("last_update", ""),
    )


def tukui_search(inst, query, settings):
    q = (query or "").lower()
    return [tukui_result(a) for a in tukui_all() if not q or q in a.get("name", "").lower() or q in tukui_key(a).lower()]


def tukui_featured(inst, which, settings):
    return tukui_search(inst, "", settings)


def tukui_get(inst, ids, settings):
    out = {str(i): None for i in ids}
    for a in tukui_all():
        if tukui_key(a) in out:
            out[tukui_key(a)] = tukui_result(a)
    return out


# ---- WowInterface (api.mmoui.com, no key)


def wowi_list() -> list[dict]:
    cache = CACHE_DIR / "wowi.json"
    try:
        data = json.loads(cache.read_text())
        if time.time() - data["at"] < 6 * 3600:
            return data["addons"]
    except (OSError, ValueError, KeyError):
        pass
    addons = http(f"{WOWI_API}/filelist.json", limit=64 * 1024 * 1024, timeout=60)
    if not isinstance(addons, list):
        raise UserError("WowInterface lieferte keine gültige Liste.")
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"at": time.time(), "addons": addons}))
    except OSError:
        pass
    return addons


def wowi_date(ms) -> str:
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(ms) / 1000))
    except (TypeError, ValueError, OverflowError):
        return ""


def wowi_fits(inst: dict, entry: dict) -> bool:
    """Retail hides entries only marked for old or classic versions."""
    if inst["hubType"] != "retail":
        return True
    majors = []
    for c in entry.get("UICompatibility") or []:
        m = re.match(r"^(\d+)", str(c.get("version", "")))
        if m:
            majors.append(int(m.group(1)))
    return not majors or max(majors) >= 10


def wowi_list_result(e: dict) -> dict:
    thumbs = e.get("UIIMG_Thumbs") or []
    return result(
        "wowi", e.get("UID", ""), e.get("UIName", ""), author=e.get("UIAuthorName", ""),
        version=e.get("UIVersion", ""), downloads=int(e.get("UIDownloadTotal") or 0),
        url=e.get("UIFileInfoURL") or f"{WOWI_WEB}/downloads/info{e.get('UID', '')}",
        thumbnail=thumbs[0] if thumbs else "", release_id=e.get("UIDate", ""),
        folders=e.get("UIDir") or [], updated=wowi_date(e.get("UIDate")),
    )


def wowi_search(inst, query, settings):
    q = (query or "").strip().lower()
    hits = [e for e in wowi_list() if wowi_fits(inst, e) and (not q or q in (e.get("UIName") or "").lower())]
    hits.sort(key=lambda e: int(e.get("UIDownloadTotal") or 0), reverse=True)
    return [wowi_list_result(e) for e in hits[:30]]


def wowi_featured(inst, which, settings):
    entries = [e for e in wowi_list() if wowi_fits(inst, e)]
    key = (lambda e: int(e.get("UIDate") or 0)) if which == "latest" else (lambda e: int(e.get("UIDownloadMonthly") or 0))
    entries.sort(key=key, reverse=True)
    return [wowi_list_result(e) for e in entries[:40]]


def wowi_details(ids) -> list[dict]:
    clean = [str(int(i)) for i in ids]
    data = http(f"{WOWI_API}/filedetails/{','.join(clean)}.json")
    return data if isinstance(data, list) else []


def wowi_get(inst, ids, settings):
    out = {str(i): None for i in ids}
    for d in wowi_details(ids):
        uid = str(d.get("UID", ""))
        if uid not in out or not d.get("UIDownload"):
            continue
        out[uid] = result(
            "wowi", uid, d.get("UIName", ""), author=d.get("UIAuthorName", ""),
            summary=strip_html(BBCODE_RE.sub("", d.get("UIDescription", ""))), version=d.get("UIVersion", ""),
            downloads=int(d.get("UIHitCount") or 0), url=f"{WOWI_WEB}/downloads/info{uid}",
            release_id=d.get("UIDate", ""), download_url=d.get("UIDownload", ""), updated=wowi_date(d.get("UIDate")),
        )
    return out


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
    others = set(ALL_FLAVOR_WORDS) - set(flavors)
    if "classic" in flavors:
        others -= {"classic"}
    neutral = [a for a in candidates if not (words(a["name"]) & others)]
    return (neutral or candidates)[0]


def gh_result(owner: str, repo: str, inst: dict, settings: dict) -> dict:
    pre = bool(settings.get("includePrerelease"))
    releases = http(f"{GH_API}/repos/{owner}/{repo}/releases?per_page=30", headers=gh_headers(settings))
    for rel in releases if isinstance(releases, list) else []:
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
        except UserError as err:
            out[ext_id] = err
    return out


PROVIDERS = {
    "hub": {"label": "WowUp Hub", "search": hub_search, "featured": hub_featured, "get": hub_get},
    "curseforge": {"label": "CurseForge", "search": cf_search, "featured": cf_featured, "get": cf_get},
    "tukui": {"label": "TukUI", "search": tukui_search, "featured": tukui_featured, "get": tukui_get},
    "wowi": {"label": "WowInterface", "search": wowi_search, "featured": wowi_featured, "get": wowi_get},
    "github": {"label": "GitHub", "search": None, "featured": None, "get": gh_get},
}


def provider_get_one(inst, provider, ext_id, settings) -> dict:
    if provider not in PROVIDERS:
        raise UserError(f"Unbekannte Quelle: {provider}")
    hit = PROVIDERS[provider]["get"](inst, [ext_id], settings).get(str(ext_id))
    if isinstance(hit, UserError):
        raise hit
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
        # Addons may start with "_" or "!" (_NPCScan, !BugGrabber); only
        # macOS metadata and hidden folders are skipped.
        dirs = [p for p in sorted(base.iterdir()) if p.is_dir() and p.name != "__MACOSX" and not p.name.startswith(".")]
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
    archive = workdir / "addon.zip"
    http(url, raw=True, headers={"Accept": "*/*"}, timeout=120, to_file=archive)
    unpack = workdir / "unpacked"
    unpack.mkdir()
    safe_extract(archive, unpack)
    archive.unlink(missing_ok=True)
    dirs = addon_dirs_in(unpack)
    if not dirs:
        raise UserError("Im Archiv wurde kein Addon-Ordner (mit .toc) gefunden.")
    return dirs


def slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("_")[:120] or "x"


def backup_root(inst: dict, record_id: str) -> Path:
    return BACKUP_DIR / slug(inst["id"]) / slug(record_id)


def move_to_backup(inst: dict, record_id: str, names: list[str], record: dict | None, title: str = "") -> Path | None:
    """Moves the folders aside; all or nothing."""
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
    meta = {"id": record_id, "record": record, "folders": present, "title": title or (record or {}).get("name", "")}
    (dest / "record.json").write_text(json.dumps(meta, ensure_ascii=False))
    moved = []
    try:
        for name in present:
            shutil.move(str(addons_path / name), str(dest / name))
            moved.append(name)
    except OSError as err:
        for name in reversed(moved):
            try:
                shutil.move(str(dest / name), str(addons_path / name))
            except OSError:
                pass
        if len(list(dest.iterdir())) <= 1:
            shutil.rmtree(dest, ignore_errors=True)
        raise UserError(f"Sicherung fehlgeschlagen, nichts geändert: {err}")
    return dest


def restore_backup(inst: dict, backup: Path, skip: set[str] | None = None) -> list[str]:
    """Moves a backup's folders back; refuses to overwrite anything.

    Folders in skip stay where they are (another addon owns them now).
    Returns the restored folder names. The backup is deleted afterwards.
    """
    addons_path = Path(inst["addonsPath"])
    meta = json.loads((backup / "record.json").read_text())
    names = [n for n in meta["folders"] if (backup / n).exists() and n not in (skip or set())]
    clash = [n for n in names if (addons_path / n).exists() or (addons_path / n).is_symlink()]
    if clash:
        raise UserError("Ordner existiert bereits: " + ", ".join(clash) + ". Erst entfernen, dann wiederherstellen.")
    addons_path.mkdir(parents=True, exist_ok=True)
    done = []
    try:
        for name in names:
            shutil.move(str(backup / name), str(addons_path / name))
            done.append(name)
    except OSError as err:
        for name in reversed(done):
            try:
                shutil.move(str(addons_path / name), str(backup / name))
            except OSError:
                pass
        raise UserError(f"Wiederherstellen fehlgeschlagen: {err}")
    shutil.rmtree(backup, ignore_errors=True)
    return done


def latest_backup(inst: dict, record_id: str) -> Path | None:
    root = backup_root(inst, record_id)
    backups = sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
    return backups[-1] if backups else None


def prune_backups(inst: dict, record_id: str, keep: int = 1) -> None:
    root = backup_root(inst, record_id)
    if not root.is_dir():
        return
    backups = sorted(root.iterdir())
    for old in backups[:-keep] if keep > 0 else backups:
        shutil.rmtree(old, ignore_errors=True)
    try:
        root.rmdir()  # only succeeds when nothing is left
    except OSError:
        pass


def apply_install(inst: dict, state: dict, res: dict, new_dirs: list[Path], *, source="installed") -> dict:
    """Swaps unpacked folders in. Caller holds the lock; no network here."""
    addons_path = Path(inst["addonsPath"])
    addons_path.mkdir(parents=True, exist_ok=True)
    entry = inst_state(state, inst)
    records = entry["addons"]
    record_id = res["id"]
    old = records.get(record_id)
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
        "name": res["name"] or (old or {}).get("name", "") or new_names[0],
        "author": res["author"] or (old or {}).get("author", ""),
        "version": res["version"],
        "releaseId": res["releaseId"],
        "url": res["url"] or (old or {}).get("url", ""),
        "downloadUrl": res["downloadUrl"] if res["provider"] == "url" else "",
        "thumbnail": res.get("thumbnail") or (old or {}).get("thumbnail", ""),
        "folders": new_names,
        "source": source,
        "ignored": bool(old and old.get("ignored")),
        "prerelease": (old or {}).get("prerelease"),
        "installedAt": (old or {}).get("installedAt") or int(time.time()),
        "updatedAt": int(time.time()),
        "latest": {"version": res["version"], "releaseId": res["releaseId"], "updated": res.get("updated", "")},
    }
    records[record_id] = record
    prune_backups(inst, record_id)
    return record


def install_result(inst: dict, state: dict, res: dict, *, source="installed") -> dict:
    """Download + apply in one go on the given state (no lock; for tests and tools)."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="dl-", dir=CACHE_DIR) as tmp:
        dirs = download_and_unpack(res["downloadUrl"], Path(tmp))
        return apply_install(inst, state, res, dirs, source=source)


def install_unlocked(inst: dict, res: dict, *, source="installed", adjust=None, keep_present=False) -> dict | None:
    """Downloads without the lock, then locks, reloads the state and applies.

    keep_present: leave the AddOns folder alone and return None when every
    folder of the release is already there (a dependency the user has).
    """
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="dl-", dir=CACHE_DIR) as tmp:
        dirs = download_and_unpack(res["downloadUrl"], Path(tmp))
        with Locked():
            if keep_present and all((Path(inst["addonsPath"]) / d.name).is_dir() for d in dirs):
                return None
            state = load_state()
            rec = apply_install(inst, state, res, dirs, source=source)
            if adjust:
                adjust(rec)
            save_state(state)
    return rec


def install_deps(inst: dict, res: dict, settings: dict) -> tuple[list[str], list[str]]:
    """Installs the missing required dependencies of res, theirs too.

    A dependency counts as present when it is managed or all its folders
    exist; those are never overwritten. Returns (installed names, errors).
    """
    done: list[str] = []
    failed: list[str] = []
    seen = {str(res["externalId"])} if res.get("provider") == "curseforge" else set()
    queue = [res]
    while queue and len(seen) <= MAX_DEPS:
        cur = queue.pop(0)
        try:
            deps = required_deps(cur)
        except UserError as err:
            failed.append(f"Abhängigkeiten von {cur.get('name') or cur['externalId']}: {err}")
            continue
        records = inst_state(load_state(), inst)["addons"]
        todo = {i: n for i, n in deps if i not in seen and f"curseforge:{i}" not in records}
        seen.update(i for i, _ in deps)
        if not todo:
            continue
        try:
            hits = PROVIDERS["curseforge"]["get"](inst, list(todo), settings)
        except UserError as err:
            failed += [f"{n or 'CurseForge ' + i}: {err}" for i, n in todo.items()]
            continue
        for i, name in todo.items():
            hit = hits.get(i)
            label = (hit.get("name") if isinstance(hit, dict) else "") or name or f"CurseForge {i}"
            if not isinstance(hit, dict):
                failed.append(f"{label}: {hit or 'keine Version für ' + inst['flavor']}")
                continue
            if not hit["name"]:
                hit["name"] = name  # keyless results carry no project name
            try:
                if install_unlocked(inst, hit, keep_present=True):
                    done.append(label)
                queue.append(hit)
            except UserError as err:
                failed.append(f"{label}: {err}")
    return done, failed


def deps_note(done: list[str]) -> str:
    if not done:
        return ""
    return f" + {len(done)} Abhängigkeit{'en' if len(done) > 1 else ''} ({', '.join(done)})"


# --------------------------------------------------------------------------
# listing and matching


def has_update(rec: dict) -> bool:
    latest = rec.get("latest")
    return bool(latest and latest.get("releaseId") and latest["releaseId"] != rec.get("releaseId"))


def provider_label(rec: dict) -> str:
    if rec.get("source") == "cfapp":
        return "CurseForge-App"
    if rec["provider"] == "url":
        return "Direkt-Link"
    return PROVIDERS.get(rec["provider"], {}).get("label", rec["provider"])


def managed_view(inst: dict, rec: dict, folders: dict) -> dict:
    present = [f for f in rec["folders"] if f in folders]
    main = folders.get(present[0]) if present else None
    backup = latest_backup(inst, rec["id"])
    return {
        "id": rec["id"],
        "managed": True,
        "provider": rec["provider"],
        "providerLabel": provider_label(rec),
        "externalId": rec["externalId"],
        "name": rec["name"] or (main["title"] if main else rec["id"]),
        "author": rec.get("author") or (main["author"] if main else ""),
        "version": rec.get("version") or (main["version"] if main else ""),
        "versionUnknown": rec["provider"] != "url" and not rec.get("releaseId"),
        "notes": main["notes"] if main else "",
        "folders": rec["folders"],
        "missing": [f for f in rec["folders"] if f not in folders],
        "url": "" if rec["provider"] == "url" else rec.get("url", ""),
        "ignored": bool(rec.get("ignored")),
        "prerelease": rec.get("prerelease"),
        "source": rec.get("source", "installed"),
        "update": rec.get("latest") if has_update(rec) and not rec.get("ignored") else None,
        "hasBackup": backup is not None,
        "updatedAt": rec.get("updatedAt", 0),
    }


def group_unmanaged(folders: dict, names: list[str]) -> list[list[str]]:
    """Groups e.g. ElvUI + ElvUI_Options or DBM-Core + DBM-*; parent first."""
    names = sorted(names, key=lambda n: (len(n), n.lower()))
    groups: dict[str, list[str]] = {}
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
        else:
            groups[n] = [n]

    # Modules that only share a family prefix with the addon they require
    # (DBM-StatusBarTimers -> DBM-Core) join that addon's group.
    def family(name):
        return re.split(r"[-_.]", name.lower(), maxsplit=1)[0]

    heads = {h.lower(): h for h in groups}
    for h in list(groups):
        if h not in groups or len(family(h)) < 3 or family(h) == h.lower():
            continue
        for dep in folders[h]["deps"]:
            p = heads.get(dep.lower())
            if not p or p == h or p not in groups or family(p) != family(h):
                continue
            if h.lower() in (d.lower() for d in folders[p]["deps"]):
                continue
            groups[p].extend(groups.pop(h))
            break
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
        "versionUnknown": False,
        "notes": main["notes"],
        "folders": group,
        "missing": [],
        "url": "",
        "ignored": False,
        "prerelease": None,
        "source": "manual",
        "update": None,
        "hasBackup": False,
        "updatedAt": 0,
        "curseId": main["curseId"],
    }


def annotate(items: list[dict], folders: dict, game: str) -> None:
    """Size, load problems and dependency links for every list entry."""
    gkey = version_key(game)
    present = {n.lower() for n in folders}
    owner = {}
    for item in items:
        for f in item["folders"]:
            owner[f.lower()] = item
    for item in items:
        infos = [folders[f] for f in item["folders"] if f in folders]
        main = infos[0] if infos else None
        item["size"] = sum(i["size"] for i in infos)
        item["modified"] = int(max((i["mtime"] for i in infos), default=0))
        item["incompatible"] = bool(main and not main["compatible"])
        keys = [k for k in (interface_key(v) for v in (main["interfaces"] if main else [])) if k]
        item["interface"] = main["interface"] if main else ""
        item["outdated"] = bool(gkey and keys and max(keys) < gkey)
        own = {f.lower() for f in item["folders"]}
        deps = {d for i in infos for d in i["deps"] if d.lower() not in own and not d.lower().startswith("blizzard_")}
        item["missingDeps"] = sorted(d for d in deps if d.lower() not in present)
        item["deps"] = sorted(deps)
        item["neededBy"] = []
    for item in items:
        for d in item["deps"]:
            target = owner.get(d.lower())
            if target is not None and target is not item and item["name"] not in target["neededBy"]:
                target["neededBy"].append(item["name"])
    for item in items:
        item["neededBy"].sort(key=str.lower)
        del item["deps"]


def trash_entries(inst: dict, records: dict, folders: dict) -> list[dict]:
    """Backups of addons that are no longer installed (removed or replaced)."""
    base = BACKUP_DIR / slug(inst["id"])
    if not base.is_dir():
        return []
    managed_slugs = {slug(rid) for rid in records}
    out = []
    for root in base.iterdir():
        if not root.is_dir() or root.name in managed_slugs:
            continue
        backups = sorted(p for p in root.iterdir() if p.is_dir())
        if not backups:
            continue
        latest = backups[-1]
        try:
            meta = json.loads((latest / "record.json").read_text())
        except (OSError, ValueError):
            continue
        rec = meta.get("record") or {}
        names = meta.get("folders") or []
        rid = meta.get("id") or rec.get("id") or (f"folder:{names[0]}" if names else "")
        if not rid or slug(rid) != root.name or rid in records:
            continue
        if not rec and names and names[0] in folders:
            continue  # the hand-copied folder is back
        try:
            at = int(latest.stat().st_mtime)
        except OSError:
            at = 0
        out.append({
            "id": rid,
            "name": meta.get("title") or rec.get("name") or (names[0] if names else rid),
            "version": rec.get("version", ""),
            "providerLabel": provider_label(rec) if rec else "Manuell",
            "folders": names,
            "at": at,
            "size": tree_stats(latest)[1],
            "conflicts": [n for n in names if n in folders],
        })
    out.sort(key=lambda e: e["at"], reverse=True)
    return out


def build_list(inst: dict, state: dict, folders: dict | None = None) -> dict:
    folders = scan_folders(inst) if folders is None else folders
    records = inst_state(state, inst)["addons"]
    owned = set()
    items = []
    for rec in records.values():
        owned.update(rec["folders"])
        items.append(managed_view(inst, rec, folders))
    rest = [n for n in folders if n not in owned]
    items += [unmanaged_view(g, folders) for g in group_unmanaged(folders, rest)]
    game = game_version(inst)
    annotate(items, folders, game)
    items.sort(key=lambda i: (i["update"] is None, i["name"].lower()))
    return {
        "installation": inst,
        "gameVersion": game,
        "addons": items,
        "trash": trash_entries(inst, records, folders),
        "counts": {
            "total": len(items),
            "managed": sum(1 for i in items if i["managed"]),
            "updates": sum(1 for i in items if i["update"]),
            "problems": sum(1 for i in items if i["missingDeps"] or i["incompatible"] or i["outdated"] or i["missing"]),
            "folders": len(folders),
        },
        "lastCheck": inst_state(state, inst).get("lastCheck", 0),
        "lastMatch": inst_state(state, inst).get("lastMatch", 0),
        "addonsPathExists": Path(inst["addonsPath"]).is_dir(),
    }


def adopt(inst: dict, state: dict, res: dict, folders_present: list[str], release_matched: bool) -> bool:
    records = inst_state(state, inst)["addons"]
    if res["id"] in records:
        return False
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
        "prerelease": None,
        "installedAt": int(time.time()),
        "updatedAt": int(time.time()),
        "latest": None,
    }
    return True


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
                    "prerelease": (rec or {}).get("prerelease"),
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


def match_network(inst: dict, state: dict, settings: dict, folders: dict | None = None) -> dict:
    """Assigns hand-copied folders to a source. Network; runs on a state copy."""
    folders = scan_folders(inst) if folders is None else folders
    records = inst_state(state, inst)["addons"]
    stats = {"hub": 0, "tukui": 0, "wowi": 0, "curseforge": 0, "cfapp": 0, "errors": []}
    owned = {f for r in records.values() for f in r["folders"]}
    unmanaged = [n for n in folders if n not in owned]
    prune_fingerprints(inst, state, folders)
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
                    if res and adopt(inst, state, res, present, True):
                        owned.update(present)
                        stats["hub"] += 1
        except UserError as err:
            stats["errors"].append(f"WowUp Hub: {err}")

    # 1b) The fingerprint index misses some releases (e.g. Questie bundles):
    # search the hub by folder name and accept only exact fingerprint hits.
    remaining = [n for n in folders if n not in owned]
    heads = [g[0] for g in group_unmanaged(folders, remaining)][:60]
    if heads:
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
                        if res and adopt(inst, state, res, hits, True):
                            owned.update(hits)
                            stats["hub"] += 1
                        break

    # 2) TukUI by directory set (ElvUI, Tukui).
    remaining = [n for n in folders if n not in owned]
    try:
        for a in tukui_all():
            dirs = a.get("directories") or []
            if dirs and dirs[0] in remaining and dirs[0] not in owned:
                res = tukui_result(a)
                present = [d for d in dirs if d in folders and d not in owned]
                installed_version = folders[dirs[0]]["version"]
                if adopt(inst, state, res, present, installed_version == res["version"]):
                    if installed_version and installed_version != res["version"]:
                        records[res["id"]]["version"] = installed_version
                        records[res["id"]]["releaseId"] = installed_version
                    owned.update(present)
                    stats["tukui"] += 1
    except UserError as err:
        stats["errors"].append(f"TukUI: {err}")

    # 3) WowInterface by the TOC's X-WoWI-ID (no key needed).
    remaining = [n for n in folders if n not in owned and folders[n]["wowiId"].isdigit()]
    ids = sorted({folders[n]["wowiId"] for n in remaining})
    for i in range(0, len(ids), 40):
        try:
            got = wowi_get(inst, ids[i:i + 40], settings)
        except UserError as err:
            stats["errors"].append(f"WowInterface: {err}")
            break
        for wid, res in got.items():
            if not isinstance(res, dict):
                continue
            present = [n for n in remaining if folders[n]["wowiId"] == wid and n not in owned]
            if not present:
                continue
            present.sort(key=lambda n: (len(n), n.lower()))
            installed_version = folders[present[0]]["version"]
            if adopt(inst, state, res, present, bool(installed_version) and installed_version == res["version"]):
                records[res["id"]]["version"] = installed_version or records[res["id"]]["version"]
                owned.update(present)
                stats["wowi"] += 1

    # 4) CurseForge by TOC project id (only with own API key).
    if cf_key(settings):
        remaining = [n for n in folders if n not in owned and folders[n]["curseId"].isdigit()]
        ids = sorted({folders[n]["curseId"] for n in remaining})
        if ids:
            try:
                got = cf_get(inst, ids, settings)
                for cid, res in got.items():
                    if not isinstance(res, dict):
                        continue
                    present = [n for n in remaining if folders[n]["curseId"] == cid and n not in owned]
                    present += [f for f in res["folders"] if f in folders and f not in owned and f not in present]
                    if present and adopt(inst, state, res, present, False):
                        records[res["id"]]["version"] = folders[present[0]]["version"]
                        owned.update(present)
                        stats["curseforge"] += 1
            except UserError as err:
                stats["errors"].append(f"CurseForge: {err}")
    return stats


def merge_adopted(inst: dict, fresh: dict, snapshot: dict, before: set[str]) -> int:
    """Copies records adopted on the snapshot into the freshly loaded state."""
    snap_records = inst_state(snapshot, inst)["addons"]
    records = inst_state(fresh, inst)["addons"]
    owned = {f for r in records.values() for f in r["folders"]}
    added = 0
    for rid, rec in snap_records.items():
        if rid in before or rid in records or any(f in owned for f in rec["folders"]):
            continue
        records[rid] = rec
        owned.update(rec["folders"])
        added += 1
    cache = snapshot.get("fingerprints", {}).get(inst["id"])
    if cache is not None:
        fresh.setdefault("fingerprints", {})[inst["id"]] = cache
    return added


def compact_latest(res: dict | None) -> dict | None:
    if not res:
        return None
    return {"version": res["version"], "releaseId": res["releaseId"], "updated": res.get("updated", "")}


def fetch_latest(inst: dict, records: dict, settings: dict) -> tuple[dict, list[str]]:
    """Newest release per record id. Network; no state is changed.

    Records that could not be checked are left out of the result, so the
    caller keeps their previous "latest" instead of losing known updates.
    """
    groups: dict[tuple[str, bool], list[str]] = {}
    for rid, rec in records.items():
        if rec["provider"] in PROVIDERS:
            groups.setdefault((rec["provider"], effective_prerelease(rec, settings)), []).append(rid)
    latest: dict = {}
    errors: list[str] = []
    for (provider, pre), rids in groups.items():
        label = PROVIDERS[provider]["label"]
        s = with_prerelease(settings, pre)
        ids = sorted({str(records[r]["externalId"]) for r in rids})
        got: dict = {}
        failed_ids: set[str] = set()
        for i in range(0, len(ids), 40):
            chunk = ids[i:i + 40]
            try:
                got.update(PROVIDERS[provider]["get"](inst, chunk, s))
            except UserError as err:
                failed_ids.update(chunk)
                errors.append(f"{label}: {err}")
        skipped = []
        for rid in rids:
            ext = str(records[rid]["externalId"])
            if ext in failed_ids:
                continue
            val = got.get(ext)
            if isinstance(val, UserError):
                skipped.append(val)
                continue
            latest[rid] = val
        if skipped:
            errors.append(f"{label}: {len(skipped)} Addon(s) nicht geprüft – {skipped[0]}")
    return latest, errors


def apply_latest(inst: dict, state: dict, latest: dict) -> None:
    records = inst_state(state, inst)["addons"]
    for rid, res in latest.items():
        if rid in records:
            records[rid]["latest"] = compact_latest(res)
    inst_state(state, inst)["lastCheck"] = int(time.time())


def check_updates(inst: dict, state: dict, settings: dict) -> list[str]:
    """fetch_latest + apply_latest on one state (no lock; for tests and tools)."""
    latest, errors = fetch_latest(inst, inst_state(state, inst)["addons"], settings)
    apply_latest(inst, state, latest)
    return errors


# --------------------------------------------------------------------------
# changelogs


def gh_release_body(owner: str, repo: str, settings: dict, *, release_id="", tag="") -> str:
    path = f"releases/{int(release_id)}" if release_id else f"releases/tags/{urllib.parse.quote(tag, safe='')}"
    rel = http(f"{GH_API}/repos/{owner}/{repo}/{path}", headers=gh_headers(settings))
    return rel.get("body") or "" if isinstance(rel, dict) else ""


def changelog_for(inst: dict, rec: dict, settings: dict) -> tuple[str, str]:
    """(version, text) for the pending update, else for the installed release."""
    target = rec.get("latest") if has_update(rec) else None
    version = (target or {}).get("version") or rec.get("version", "")
    release_id = str((target or {}).get("releaseId") or rec.get("releaseId") or "")
    provider, ext = rec["provider"], str(rec["externalId"])
    text = ""
    if provider == "github":
        owner, _, repo = ext.partition("/")
        rel = release_id.split(":")[0]
        text = gh_release_body(owner, repo, settings, release_id=rel) if rel.isdigit() else ""
    elif provider == "hub":
        addons = hub_raw(inst, [ext])
        addon = addons[0] if addons else {}
        rels = addon.get("releases") or []
        rel = next((r for r in rels if str(r.get("id")) == release_id), None) or hub_latest_release(addon, inst["hubType"], True)
        m = GH_URL_RE.search((addon.get("repository") or "") + "/")
        if rel and m and rel.get("tag_name"):
            text = gh_release_body(m.group(1), m.group(2), settings, tag=rel["tag_name"])
    elif provider == "curseforge":
        if not release_id.isdigit():
            res = provider_get_one(inst, "curseforge", ext, with_prerelease(settings, rec.get("prerelease")))
            release_id, version = res["releaseId"], res["version"]
        if cf_key(settings):
            data = http(f"{CF_API}/mods/{int(ext)}/files/{int(release_id)}/changelog", headers=cf_headers(settings))
            text = data.get("data") or ""
        else:
            data = http(f"{CF_WEB_API}/mods/{int(ext)}/files/{int(release_id)}/change-log")
            text = data.get("changelogBody") or ""
    elif provider == "tukui":
        entry = next((a for a in tukui_all() if tukui_key(a) == ext), None)
        if entry and entry.get("changelog_url", "").startswith("https://"):
            text = http(entry["changelog_url"], raw=True, headers={"Accept": "text/plain, */*"}).decode("utf-8", "replace")
    elif provider == "wowi":
        details = wowi_details([ext])
        text = (details[0].get("UIChangeLog") if details else "") or ""
    text = html_to_text(text)
    if not text:
        raise UserError("Für diese Version gibt es keinen Changelog.")
    return version, text


# --------------------------------------------------------------------------
# URL import


def resolve_url(inst: dict, url: str, settings: dict) -> dict:
    url = url.strip()
    # A bare CurseForge project id ("About Project" on the addon page) needs
    # no search permission, unlike resolving a slug link.
    m = re.fullmatch(r"(?:cf:|curseforge:)?\s*(\d{2,10})", url, re.I)
    if m:
        return provider_get_one(inst, "curseforge", m.group(1), settings)
    if not re.match(r"^https?://", url):
        url = "https://" + url
    m = re.search(r"curseforge\.com/(?:projects|api/v1/mods)/(\d+)", url)
    if m:
        return provider_get_one(inst, "curseforge", m.group(1), settings)
    m = GH_URL_RE.search(url + "/")
    if m:
        return gh_result(m.group(1), m.group(2), inst, settings)
    m = re.search(r"curseforge\.com/wow/addons/([A-Za-z0-9_-]+)", url)
    if m:
        try:
            hits = cf_search(inst, "", settings, slug=m.group(1))
        except UserError as err:
            raise UserError(f"{err} Stattdessen die Projekt-ID einfügen (Addon-Seite → About Project).")
        if not hits:
            raise UserError(f"CurseForge-Addon '{m.group(1)}' hat keine Version für {inst['flavor']}.")
        return hits[0]
    m = re.search(r"tukui\.org/.*?(elvui|tukui)", url, re.I)
    if m:
        return provider_get_one(inst, "tukui", m.group(1).lower(), settings)
    m = re.search(r"wowup\.io/addons/(\d+)", url)
    if m:
        return provider_get_one(inst, "hub", m.group(1), settings)
    m = re.search(r"wowinterface\.com/downloads/(?:info|download|fileinfo\.php\?id=|getfile\.php\?id=)(\d+)", url, re.I)
    if m:
        return provider_get_one(inst, "wowi", m.group(1), settings)
    path = urllib.parse.urlparse(url).path
    if path.lower().endswith(".zip"):
        name = urllib.parse.unquote(Path(path).stem)
        ext_id = hashlib.sha1(url.encode()).hexdigest()[:12]
        return result("url", ext_id, name, download_url=url, version="", release_id="")
    raise UserError("Unbekannter Link. Unterstützt: GitHub, CurseForge (Link oder Projekt-ID), TukUI, WowUp, WowInterface, direkte .zip-Links.")


# --------------------------------------------------------------------------
# export, import, WTF backups


def export_entries(state: dict, inst: dict) -> list[dict]:
    entries = []
    for r in sorted(inst_state(state, inst)["addons"].values(), key=lambda r: (r.get("name") or "").lower()):
        e = {"provider": r["provider"], "externalId": str(r["externalId"]), "name": r.get("name", "")}
        if r["provider"] == "url":
            e["downloadUrl"] = r.get("downloadUrl") or r.get("url", "")
            if not e["downloadUrl"]:
                continue
        if r.get("ignored"):
            e["ignored"] = True
        if r.get("prerelease") is not None:
            e["prerelease"] = bool(r["prerelease"])
        entries.append(e)
    return entries


def install_entries(inst: dict, entries: list, settings: dict) -> dict:
    """Installs exported entries that are not managed yet; sequential."""
    if not isinstance(entries, list):
        raise UserError("Ungültige Addon-Liste.")
    if len(entries) > MAX_IMPORT:
        raise UserError(f"Addon-Liste ist zu lang (max. {MAX_IMPORT}).")
    records = inst_state(load_state(), inst)["addons"]
    done, skipped, failed = [], [], []
    for e in entries:
        if not isinstance(e, dict):
            continue
        provider, ext = str(e.get("provider", "")), str(e.get("externalId", ""))
        name = str(e.get("name") or f"{provider}:{ext}")
        if provider != "url" and provider not in PROVIDERS:
            failed.append(f"{name}: unbekannte Quelle {provider}")
            continue
        if f"{provider}:{ext}" in records:
            skipped.append(name)
            continue
        try:
            if provider == "url":
                res = resolve_url(inst, str(e.get("downloadUrl") or ""), settings)
            else:
                res = provider_get_one(inst, provider, ext, with_prerelease(settings, e.get("prerelease")))

            def adjust(rec, e=e):
                if e.get("ignored"):
                    rec["ignored"] = True
                if e.get("prerelease") is not None:
                    rec["prerelease"] = bool(e["prerelease"])

            install_unlocked(inst, res, adjust=adjust)
            done.append(name)
        except UserError as err:
            failed.append(f"{name}: {err}")
            continue
        deps, dep_errs = install_deps(inst, res, settings)
        done += deps
        failed += dep_errs
        if deps:
            records = inst_state(load_state(), inst)["addons"]
    return {"done": done, "skipped": skipped, "failed": failed}


def entries_message(info: dict) -> str:
    parts = [f"{len(info['done'])} installiert"]
    if info["skipped"]:
        parts.append(f"{len(info['skipped'])} schon vorhanden")
    if info["failed"]:
        parts.append(f"{len(info['failed'])} fehlgeschlagen")
    return ", ".join(parts) + "."


def default_export_dir() -> Path:
    home = Path.home()
    for name in ("Documents", "Dokumente"):
        if (home / name).is_dir():
            return home / name
    return home


def wtf_dir(inst: dict) -> Path:
    return WTF_DIR / slug(inst["id"])


def wtf_info(inst: dict) -> dict:
    d = wtf_dir(inst)
    files = sorted(d.glob("WTF-*.zip")) if d.is_dir() else []
    return {
        "count": len(files),
        "bytes": sum(f.stat().st_size for f in files),
        "path": str(d),
        "latest": int(files[-1].stat().st_mtime) if files else 0,
        "exists": (Path(inst["id"]) / "WTF").is_dir(),
    }


def wtf_backup(inst: dict) -> Path:
    """Zips the flavor's WTF folder (settings, SavedVariables); keeps WTF_KEEP."""
    src = Path(inst["id"]) / "WTF"
    if not src.is_dir():
        raise UserError("Kein WTF-Ordner vorhanden (WoW einmal starten).")
    d = wtf_dir(inst)
    d.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = d / f"WTF-{stamp}.zip"
    n = 0
    while dest.exists():
        n += 1
        dest = d / f"WTF-{stamp}+{n}.zip"
    tmp = dest.with_suffix(".part")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for dirpath, _dirs, names in os.walk(src):
                for name in names:
                    full = Path(dirpath) / name
                    if full.is_file() and not full.is_symlink():
                        z.write(full, str(full.relative_to(src.parent)))
        os.replace(tmp, dest)
    except OSError as err:
        tmp.unlink(missing_ok=True)
        raise UserError(f"WTF-Sicherung fehlgeschlagen: {err}")
    for old in sorted(d.glob("WTF-*.zip"))[:-WTF_KEEP]:
        old.unlink(missing_ok=True)
    return dest


# --------------------------------------------------------------------------
# commands


def cmd_installations(args, settings):
    insts = find_installations(settings, use_cache=not args.rescan)
    state = load_state()
    for inst in insts:
        entry = state["installs"].get(inst["id"], {})
        records = entry.get("addons", {})
        inst["updates"] = sum(1 for r in records.values() if not r.get("ignored") and has_update(r))
        inst["lastCheck"] = entry.get("lastCheck", 0)
    return {"installations": insts}


def cmd_list(args, settings):
    inst = get_installation(settings, args.inst)
    info: dict = {}
    sig = cf_app_signature()
    imported = 0
    if args.match or (sig and load_state()["installs"].get(inst["id"], {}).get("cfAppSig") != sig):
        with Locked():
            state = load_state()
            imported = import_curseforge_app(inst, state)
            inst_state(state, inst)["cfAppSig"] = sig
            save_state(state)
    if args.match:
        snapshot = load_state()
        before = set(inst_state(snapshot, inst)["addons"])
        stats = match_network(inst, snapshot, settings)
        with Locked():
            fresh = load_state()
            merge_adopted(inst, fresh, snapshot, before)
            inst_state(fresh, inst)["lastMatch"] = int(time.time())
            save_state(fresh)
        stats["cfapp"] = imported
        info["match"] = stats
    if args.check:
        records = inst_state(load_state(), inst)["addons"]
        latest, errors = fetch_latest(inst, records, settings)
        with Locked():
            fresh = load_state()
            apply_latest(inst, fresh, latest)
            save_state(fresh)
        info["checkErrors"] = errors
    out = build_list(inst, load_state())
    out.update(info)
    if imported and not args.match and not args.check:
        out["message"] = f"{imported} Addon(s) aus der CurseForge-App übernommen."
    return out


def cmd_search(args, settings):
    inst = get_installation(settings, args.inst)
    provider = args.provider
    if provider not in PROVIDERS or not PROVIDERS[provider]["search"]:
        raise UserError(f"Suche nicht verfügbar für: {provider}")
    if args.featured:
        results = PROVIDERS[provider]["featured"](inst, args.featured, settings)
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
    rec = install_unlocked(inst, res)
    deps, failed = install_deps(inst, res, settings)
    out = build_list(inst, load_state())
    out["message"] = f"{rec['name']} {rec['version']} installiert{deps_note(deps)}.".replace("  ", " ")
    out["errors"] = failed
    return out


def cmd_update(args, settings):
    inst = get_installation(settings, args.inst)
    records = inst_state(load_state(), inst)["addons"]
    errs: list[str] = []
    targets: list[tuple[dict, dict]] = []
    if args.all:
        latest, errs = fetch_latest(inst, records, settings)
        with Locked():
            fresh = load_state()
            apply_latest(inst, fresh, latest)
            save_state(fresh)
        records = inst_state(fresh, inst)["addons"]
        for rid, rec in records.items():
            res = latest.get(rid)
            if not rec.get("ignored") and has_update(rec) and isinstance(res, dict) and res["releaseId"] == rec["latest"]["releaseId"]:
                targets.append((rec, res))
        if targets and setting_on(settings, "wtfBackupBeforeUpdate", True):
            try:
                wtf_backup(inst)
            except UserError as err:
                errs.append(str(err))
    else:
        rec = records.get(args.id)
        if not rec:
            raise UserError("Addon wird nicht verwaltet.")
        if rec["provider"] == "url":
            raise UserError("Direkt-Link-Addons haben keine Update-Quelle.")
        res = provider_get_one(inst, rec["provider"], rec["externalId"], with_prerelease(settings, rec.get("prerelease")))
        targets.append((rec, res))
    done, failed, added = [], [], []
    for rec, res in targets:
        try:
            install_unlocked(inst, res, source=rec.get("source", "installed"))
            done.append(rec["name"])
        except UserError as err:
            failed.append(f"{rec['name']}: {err}")
            continue
        # A new release may require addons the old one did not.
        deps, dep_errs = install_deps(inst, res, settings)
        added += deps
        failed += dep_errs
    out = build_list(inst, load_state())
    parts = []
    if done:
        parts.append(f"{len(done)} aktualisiert")
    if added:
        parts.append(f"{len(added)} Abhängigkeit{'en' if len(added) > 1 else ''} installiert")
    if failed:
        parts.append(f"{len(failed)} fehlgeschlagen")
    out["message"] = ", ".join(parts) or ("Update-Prüfung fehlgeschlagen." if errs else "Alles aktuell.")
    out["errors"] = errs + failed
    out["updated"] = done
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
            name = folders[group[0]]["title"]
            prune_backups(inst, args.id, keep=0)
            move_to_backup(inst, args.id, group, None, title=name)
        else:
            rec = records.get(args.id)
            if not rec:
                raise UserError("Addon wird nicht verwaltet.")
            prune_backups(inst, args.id, keep=0)
            move_to_backup(inst, args.id, rec["folders"], rec)
            del records[args.id]
            name = rec["name"]
        save_state(state)
        out = build_list(inst, state)
    out["message"] = f"{name} entfernt. Wiederherstellen unter „Werkzeuge → Papierkorb“."
    return out


def cmd_rollback(args, settings):
    inst = get_installation(settings, args.inst)
    with Locked():
        state = load_state()
        records = inst_state(state, inst)["addons"]
        current = records.get(args.id)
        if not current:
            raise UserError("Addon wird nicht verwaltet (entfernte Addons über den Papierkorb wiederherstellen).")
        backup = latest_backup(inst, args.id)
        if not backup:
            raise UserError("Keine Sicherung für dieses Addon vorhanden.")
        meta = json.loads((backup / "record.json").read_text())
        # Folders another addon took over meanwhile stay with that addon.
        foreign = {f for rid, r in records.items() if rid != args.id for f in r["folders"]}
        move = sorted(set(current["folders"]) | (set(meta["folders"]) - foreign))
        # Current files go to a new backup, so a rollback can be undone.
        newer = move_to_backup(inst, args.id, move, current)
        try:
            restored = restore_backup(inst, backup, skip=foreign)
        except UserError:
            if newer:
                restore_backup(inst, newer)
            raise
        old = meta.get("record")
        if old:
            old["latest"] = current.get("latest")
            old["folders"] = [f for f in old["folders"] if f in restored] or restored
            records[args.id] = old
        else:
            records.pop(args.id, None)
        prune_backups(inst, args.id)
        save_state(state)
        out = build_list(inst, state)
    out["message"] = "Vorherige Version wiederhergestellt."
    return out


def cmd_restore(args, settings):
    """Brings a removed addon back from the trash."""
    inst = get_installation(settings, args.inst)
    with Locked():
        state = load_state()
        records = inst_state(state, inst)["addons"]
        if args.id in records:
            raise UserError("Addon ist installiert; „Zurückrollen“ verwenden.")
        backup = latest_backup(inst, args.id)
        if not backup:
            raise UserError("Nichts zum Wiederherstellen gefunden.")
        meta = json.loads((backup / "record.json").read_text())
        restored = restore_backup(inst, backup)
        rec = meta.get("record")
        if rec:
            rec["folders"] = restored
            rec["latest"] = None
            records[args.id] = rec
        prune_backups(inst, args.id, keep=0)
        save_state(state)
        out = build_list(inst, state)
    out["message"] = f"{meta.get('title') or (rec or {}).get('name') or args.id} wiederhergestellt."
    return out


def cmd_purge(args, settings):
    inst = get_installation(settings, args.inst)
    with Locked():
        state = load_state()
        if args.id in inst_state(state, inst)["addons"]:
            raise UserError("Addon ist installiert; Sicherung bleibt für „Zurückrollen“.")
        prune_backups(inst, args.id, keep=0)
        out = build_list(inst, state)
    out["message"] = "Sicherung endgültig gelöscht."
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


def cmd_channel(args, settings):
    """Per-addon release channel: beta, stable or the global default."""
    inst = get_installation(settings, args.inst)
    rec = inst_state(load_state(), inst)["addons"].get(args.id)
    if not rec:
        raise UserError("Addon wird nicht verwaltet.")
    pre = {"beta": True, "stable": False, "default": None}[args.mode]
    probe = dict(rec, prerelease=pre)
    latest, errors = fetch_latest(inst, {args.id: probe}, settings) if rec["provider"] in PROVIDERS else ({}, [])
    with Locked():
        state = load_state()
        rec = inst_state(state, inst)["addons"].get(args.id)
        if not rec:
            raise UserError("Addon wird nicht verwaltet.")
        rec["prerelease"] = pre
        if args.id in latest:
            rec["latest"] = compact_latest(latest[args.id])
        save_state(state)
        out = build_list(inst, state)
    label = {"beta": "Vorabversionen", "stable": "nur stabile Versionen", "default": "Standard aus den Einstellungen"}[args.mode]
    out["message"] = f"{rec['name']}: {label}."
    out["errors"] = errors
    return out


def cmd_changelog(args, settings):
    inst = get_installation(settings, args.inst)
    rec = inst_state(load_state(), inst)["addons"].get(args.id)
    if not rec:
        raise UserError("Addon wird nicht verwaltet.")
    if rec["provider"] == "url":
        raise UserError("Direkt-Link-Addons haben keinen Changelog.")
    version, text = changelog_for(inst, rec, settings)
    return {"id": args.id, "version": version, "text": text}


def cmd_export(args, settings):
    inst = get_installation(settings, args.inst)
    entries = export_entries(load_state(), inst)
    if not entries:
        raise UserError("Keine verwalteten Addons zum Exportieren.")
    path = Path(os.path.expanduser(args.file)) if args.file else default_export_dir() / f"wowaddons-{inst['folder'].strip('_')}-{time.strftime('%Y%m%d')}.json"
    payload = {"format": "dms-wowaddons/1", "flavor": inst["folder"], "exported": int(time.time()), "addons": entries}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    except OSError as err:
        raise UserError(f"Export fehlgeschlagen: {err}")
    return {"path": str(path), "count": len(entries), "message": f"{len(entries)} Addon(s) exportiert nach {path}"}


def cmd_import(args, settings):
    inst = get_installation(settings, args.inst)
    path = Path(os.path.expanduser(args.file.strip()))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as err:
        raise UserError(f"Datei nicht lesbar: {err}")
    except ValueError:
        raise UserError("Datei ist kein gültiges JSON.")
    if not isinstance(data, dict) or data.get("format") != "dms-wowaddons/1":
        raise UserError("Keine Addon-Liste dieses Plugins.")
    info = install_entries(inst, data.get("addons"), settings)
    out = build_list(inst, load_state())
    out["message"] = entries_message(info)
    out["errors"] = info["failed"]
    return out


def cmd_copy(args, settings):
    src = get_installation(settings, args.inst)
    dst = get_installation(settings, args.to)
    if src["id"] == dst["id"]:
        raise UserError("Quelle und Ziel sind dieselbe Installation.")
    entries = export_entries(load_state(), src)
    if not entries:
        raise UserError("Keine verwalteten Addons zum Übertragen.")
    info = install_entries(dst, entries, settings)
    out = build_list(src, load_state())
    out["message"] = f"{dst['label']}: " + entries_message(info)
    out["errors"] = info["failed"]
    return out


def cmd_wtf(args, settings):
    inst = get_installation(settings, args.inst)
    out = {}
    if args.backup:
        path = wtf_backup(inst)
        out["message"] = f"WTF gesichert: {path.name}"
    out["wtf"] = wtf_info(inst)
    return out


def dir_size(path: Path) -> int:
    return tree_stats(path)[1]


def cmd_backups(args, settings):
    if args.clear:
        with Locked():
            shutil.rmtree(BACKUP_DIR, ignore_errors=True)
    size = dir_size(BACKUP_DIR) if BACKUP_DIR.is_dir() else 0
    count = sum(1 for p in BACKUP_DIR.glob("*/*/*") if p.is_dir()) if BACKUP_DIR.is_dir() else 0
    return {"bytes": size, "count": count, "path": str(BACKUP_DIR)}


def cmd_doctor(args, settings):
    insts = find_installations(settings)
    return {
        "version": VERSION,
        "python": sys.version.split()[0],
        "dataDir": str(DATA_DIR),
        "cacheDir": str(CACHE_DIR),
        "installations": len(insts),
        "curseforgeKey": bool(cf_key(settings)),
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
    for name in ("remove", "rollback", "restore", "purge", "changelog"):
        s = sub.add_parser(name)
        s.add_argument("--inst", required=True)
        s.add_argument("--id", required=True)
    s = sub.add_parser("ignore")
    s.add_argument("--inst", required=True)
    s.add_argument("--id", required=True)
    s.add_argument("--off", dest="on", action="store_false")
    s.set_defaults(on=True)
    s = sub.add_parser("channel")
    s.add_argument("--inst", required=True)
    s.add_argument("--id", required=True)
    s.add_argument("--mode", required=True, choices=["beta", "stable", "default"])
    s = sub.add_parser("export")
    s.add_argument("--inst", required=True)
    s.add_argument("--file", default="")
    s = sub.add_parser("import")
    s.add_argument("--inst", required=True)
    s.add_argument("--file", required=True)
    s = sub.add_parser("copy")
    s.add_argument("--inst", required=True)
    s.add_argument("--to", required=True)
    s = sub.add_parser("wtf")
    s.add_argument("--inst", required=True)
    s.add_argument("--backup", action="store_true")
    s = sub.add_parser("backups")
    s.add_argument("--clear", action="store_true")
    sub.add_parser("doctor")
    return p


COMMANDS = {
    "installations": cmd_installations, "list": cmd_list, "search": cmd_search, "install": cmd_install,
    "update": cmd_update, "remove": cmd_remove, "rollback": cmd_rollback, "restore": cmd_restore,
    "purge": cmd_purge, "ignore": cmd_ignore, "channel": cmd_channel, "changelog": cmd_changelog,
    "export": cmd_export, "import": cmd_import, "copy": cmd_copy, "wtf": cmd_wtf,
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
