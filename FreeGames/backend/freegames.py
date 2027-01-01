#!/usr/bin/env python3
"""Free game offers (LootScraper feeds) matched against Heroic's library cache.

Prints one JSON object per call. Reads only the two library files, never
Heroic's token stores.
"""
import json
import os
import re
import sys
import tempfile
import time
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

FEED_URL = "https://feed.eikowagenknecht.com/lootscraper_{}_game.xml"
PLATFORMS = ("gog", "epic", "steam")
LIBRARIES = {"gog": ("gog_library.json", "games"), "epic": ("legendary_library.json", "library")}
ATOM = "{http://www.w3.org/2005/Atom}"
MAX_FEED_BYTES = 5 * 1024 * 1024


def base_dir(override, xdg, fallback):
    if os.environ.get(override):
        return Path(os.environ[override])
    return Path(os.environ.get(xdg) or Path.home() / fallback) / "dms-free-games"


def data_dir():
    return base_dir("FREEGAMES_DATA_DIR", "XDG_DATA_HOME", ".local/share")


def cache_dir():
    return base_dir("FREEGAMES_CACHE_DIR", "XDG_CACHE_HOME", ".cache")


def heroic_dir():
    if os.environ.get("FREEGAMES_HEROIC_DIR"):
        return Path(os.environ["FREEGAMES_HEROIC_DIR"])
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    native = config / "heroic" / "store_cache"
    flatpak = Path.home() / ".var/app/com.heroicgameslauncher.hgl/config/heroic/store_cache"
    return native if native.is_dir() or not flatpak.is_dir() else flatpak


def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, tmp = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(handle, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def normalize(title):
    """Comparable form; mirrors LootScraper's removal of edition suffixes."""
    text = re.sub(r"[™®©]", "", title).strip()
    text = re.sub(r"[\s:\-–]*\b(Game of the Year|GOTY|Definitive|Deluxe|Collector'?s)( Edition)?$", "", text, flags=re.I)
    text = unicodedata.normalize("NFKD", text).casefold().replace("&", " and ")
    return "".join(c for c in text if c.isalnum())


def fetch(platform):
    request = urllib.request.Request(FEED_URL.format(platform), headers={"User-Agent": "dms-free-games"})
    with urllib.request.urlopen(request, timeout=20) as response:
        data = response.read(MAX_FEED_BYTES + 1)
    if len(data) > MAX_FEED_BYTES:
        raise ValueError("Feed zu groß")
    return data


def parse_feed(data, platform):
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError("Feed mit DTD abgelehnt")
    root = ET.fromstring(data)
    if root.tag != ATOM + "feed":
        raise ValueError("kein Atom-Feed")
    offers = []
    for item in root.iter(ATOM + "entry"):
        head = (item.findtext(ATOM + "title") or "").strip()
        match = re.match(r"^[^()]*\([^)]*\) - (.+)$", head)
        title = match.group(1) if match else head
        if not normalize(title):
            continue
        content = item.find(ATOM + "content")
        text = "".join(content.itertext()) if content is not None else ""
        until = re.search(r"Offer valid to:\s*(\d{4}-\d\d-\d\d \d\d:\d\d)", text)
        valid_to = 0
        if until:  # LootScraper writes UTC
            when = datetime.strptime(until.group(1), "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
            valid_to = int(when.timestamp())
        link = item.find(ATOM + "link")
        url = link.get("href", "") if link is not None else ""
        offers.append({"key": f"{platform}:{normalize(title)}", "platform": platform, "title": title,
                       "url": url if url.startswith("https://") else "", "validTo": valid_to})
    return offers


def load_offers(platform, max_age=0):
    """Fresh offers, else the last good feed plus an error text."""
    cached = cache_dir() / f"{platform}.xml"
    try:
        if max_age and 0 <= time.time() - cached.stat().st_mtime < max_age:
            return parse_feed(cached.read_bytes(), platform), ""
    except (OSError, ValueError, ET.ParseError):
        pass
    try:
        data = fetch(platform)
        offers = parse_feed(data, platform)
        write_atomic(cached, data)
        return offers, ""
    except Exception as error:  # network, HTTP, XML: all fall back to the cache
        try:
            offers = parse_feed(cached.read_bytes(), platform)
        except (OSError, ValueError, ET.ParseError):
            offers = []
        return offers, f"{platform}: {error}"


def load_library(platform):
    name, field = LIBRARIES[platform]
    path = heroic_dir() / name
    try:
        games = json.loads(path.read_text(encoding="utf-8"))[field]
        titles = {normalize(g.get("title") or "") for g in games}
        return titles - {""}, {"found": True, "updatedAt": int(path.stat().st_mtime)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return set(), {"found": False, "updatedAt": 0}


def load_marks():
    try:
        marks = json.loads((data_dir() / "marks.json").read_text(encoding="utf-8"))
        return marks if isinstance(marks, dict) else {}
    except (OSError, ValueError):
        return {}


def mark(key, claimed):
    marks = load_marks()
    marks[key] = bool(claimed)
    write_atomic(data_dir() / "marks.json", json.dumps(marks).encode())
    return {"ok": True}


def status(now=None, max_age=0):
    now = int((now or datetime.now(timezone.utc)).timestamp())
    marks = load_marks()
    libraries = {p: load_library(p) for p in LIBRARIES}
    offers, errors, seen = [], [], set()
    for platform in PLATFORMS:
        found, error = load_offers(platform, max_age)
        if error:
            errors.append(error)
        for offer in found:
            key = offer["key"]
            if key in seen or 0 < offer["validTo"] <= now:
                continue
            seen.add(key)
            if key in marks:
                offer["claimed"], offer["source"] = bool(marks[key]), "manual"
            else:
                owned = key.split(":", 1)[1] in libraries.get(platform, (set(),))[0]
                offer["claimed"], offer["source"] = owned, "library" if owned else ""
            offers.append(offer)
    offers.sort(key=lambda o: (o["claimed"], o["validTo"] or float("inf"), o["title"].casefold()))
    return {"ok": True, "offers": offers, "errors": errors,
            "libraries": {p: info for p, (_, info) in libraries.items()}}


def main(argv):
    try:
        if argv[:1] == ["status"] and len(argv) <= 2 and "".join(argv[1:]).isdigit() | (len(argv) == 1):
            result = status(max_age=int(argv[1]) if len(argv) == 2 else 0)
        elif len(argv) == 3 and argv[0] == "mark" and argv[2] in ("0", "1"):
            result = mark(argv[1], argv[2] == "1")
        else:
            result = {"ok": False, "error": "Aufruf: status [maxAlter] | mark <key> <0|1>"}
    except OSError as error:
        result = {"ok": False, "error": str(error)}
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
