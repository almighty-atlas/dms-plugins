#!/usr/bin/env python3
"""Free game offers (LootScraper feeds, GamerPower API) matched against Heroic's library cache.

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
GAMERPOWER_URL = "https://www.gamerpower.com/api/giveaways?type=game"
GAMERPOWER_STORES = {"GOG": "gog", "Epic Games Store": "epic", "Steam": "steam"}
SOURCES = ("gog", "epic", "steam", "gamerpower")  # first one wins on duplicates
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


def fetch(source):
    url = GAMERPOWER_URL if source == "gamerpower" else FEED_URL.format(source)
    request = urllib.request.Request(url, headers={"User-Agent": "dms-free-games"})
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
            valid_to = timestamp(until.group(1), "%Y-%m-%d %H:%M")
        link = item.find(ATOM + "link")
        url = link.get("href", "") if link is not None else ""
        offers.append(offer(platform, title, url, valid_to))
    return offers


def offer(platform, title, url, valid_to):
    return {"key": f"{platform}:{normalize(title)}", "platform": platform, "title": title,
            "url": url if url.startswith("https://") else "", "validTo": valid_to}


def timestamp(text, pattern):
    return int(datetime.strptime(text, pattern).replace(tzinfo=timezone.utc).timestamp())


def parse_gamerpower(data):
    """PC games of the three stores; other stores and mobile-only are skipped."""
    entries = json.loads(data)
    if not isinstance(entries, list):
        raise ValueError("keine Angebotsliste")
    offers = []
    for item in entries:
        try:
            platforms = [p.strip() for p in item["platforms"].split(",")]
            store = next((GAMERPOWER_STORES[p] for p in platforms if p in GAMERPOWER_STORES), None)
            title = re.sub(r"\s*(\([^()]*\))?\s*Giveaway$", "", item["title"]).strip()
            if item["type"] != "Game" or "PC" not in platforms or not store or not normalize(title):
                continue
            end = item.get("end_date") or "N/A"  # time zone undocumented, read as UTC
            valid_to = 0 if end == "N/A" else timestamp(end, "%Y-%m-%d %H:%M:%S")
            offers.append(offer(store, title, item.get("open_giveaway_url") or "", valid_to))
        except (KeyError, TypeError, AttributeError, ValueError):
            continue  # one odd entry must not drop the rest
    return offers


def parse(source, data):
    return parse_gamerpower(data) if source == "gamerpower" else parse_feed(data, source)


def load_offers(source, max_age=0):
    """Fresh offers, else the last good feed plus an error text."""
    cached = cache_dir() / f"{source}.{'json' if source == 'gamerpower' else 'xml'}"
    try:
        if max_age and 0 <= time.time() - cached.stat().st_mtime < max_age:
            return parse(source, cached.read_bytes()), ""
    except (OSError, ValueError, ET.ParseError):
        pass
    try:
        data = fetch(source)
        offers = parse(source, data)
        write_atomic(cached, data)
        return offers, ""
    except Exception as error:  # network, HTTP, XML: all fall back to the cache
        try:
            offers = parse(source, cached.read_bytes())
        except (OSError, ValueError, ET.ParseError):
            offers = []
        return offers, f"{source}: {error}"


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
    for source in SOURCES:
        found, error = load_offers(source, max_age)
        if error:
            errors.append(error)
        for item in found:
            key, platform = item["key"], item["platform"]
            if key in seen or 0 < item["validTo"] <= now:
                continue
            seen.add(key)
            if key in marks:
                item["claimed"], item["source"] = bool(marks[key]), "manual"
            else:
                owned = key.split(":", 1)[1] in libraries.get(platform, (set(),))[0]
                item["claimed"], item["source"] = owned, "library" if owned else ""
            offers.append(item)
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
