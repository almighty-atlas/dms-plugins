"""Offline tests of backend/freegames.py (network mocked).

Run: python3 -m unittest discover -s FreeGames/tests -v
"""
import importlib.util
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

BACKEND = Path(__file__).resolve().parents[1] / "backend" / "freegames.py"
NOW = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)


def entry(title, url="https://example.com/g", valid_to="2027-01-07 16:00"):
    to = f"<li><b>Offer valid to:</b> {valid_to}</li>" if valid_to else ""
    return (f"<entry><id>x</id><title>{title}</title>"
            '<content type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml">'
            f"<ul><li><b>Offer valid from:</b> 2026-12-31 16:00</li>{to}</ul></div></content>"
            f'<link href="{url}"/></entry>')


def gp(title, platforms="PC, Epic Games Store", end="2027-01-07 23:59:00", type="Game",
       url="https://www.gamerpower.com/open/x"):
    return {"title": title, "platforms": platforms, "end_date": end, "type": type, "open_giveaway_url": url}


def feed(*entries):
    return ('<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom">'
            + "".join(entries) + "</feed>").encode()


class BackendTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.tmp = Path(self.dir.name)
        self.heroic = self.tmp / "store_cache"
        self.heroic.mkdir()
        os.environ["FREEGAMES_DATA_DIR"] = str(self.tmp / "data")
        os.environ["FREEGAMES_CACHE_DIR"] = str(self.tmp / "cache")
        os.environ["FREEGAMES_HEROIC_DIR"] = str(self.heroic)
        spec = importlib.util.spec_from_file_location("freegames_under_test", BACKEND)
        self.f = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.f)
        self.feeds = {"gog": feed(), "epic": feed(), "steam": feed(), "gamerpower": b"[]"}

    def tearDown(self):
        self.dir.cleanup()

    def status(self):
        def fetch(platform):
            data = self.feeds[platform]
            if isinstance(data, Exception):
                raise data
            return data
        with mock.patch.object(self.f, "fetch", side_effect=fetch):
            return self.f.status(now=NOW)

    def library(self, platform, *titles):
        name, field = {"gog": ("gog_library.json", "games"),
                       "epic": ("legendary_library.json", "library")}[platform]
        (self.heroic / name).write_text(json.dumps({field: [{"title": t} for t in titles]}))

    def test_parses_offer(self):
        self.feeds["epic"] = feed(entry("Epic Games (Game, PC) - PAYDAY 3"))
        offer = self.status()["offers"][0]
        self.assertEqual((offer["platform"], offer["title"]), ("epic", "PAYDAY 3"))
        self.assertEqual(offer["validTo"], int(datetime(2027, 1, 7, 16, tzinfo=timezone.utc).timestamp()))
        self.assertEqual(offer["url"], "https://example.com/g")
        self.assertFalse(offer["claimed"])

    def test_title_containing_dash_is_kept(self):
        self.feeds["gog"] = feed(entry("GOG (Game, PC) - Foo - The Bar"))
        self.assertEqual(self.status()["offers"][0]["title"], "Foo - The Bar")

    def test_expired_offers_are_hidden_open_ended_kept(self):
        self.feeds["gog"] = feed(entry("GOG (Game, PC) - Old", valid_to="2027-01-01 11:00"),
                                 entry("GOG (Game, PC) - Open", valid_to=None))
        self.assertEqual([o["title"] for o in self.status()["offers"]], ["Open"])

    def test_library_match_ignores_marks_and_edition(self):
        self.library("gog", "BioShock™ 2", "Mafia II: Definitive Edition")
        self.feeds["gog"] = feed(entry("GOG (Game, PC) - BioShock 2"), entry("GOG (Game, PC) - Mafia II"))
        self.assertEqual([(o["claimed"], o["source"]) for o in self.status()["offers"]],
                         [(True, "library")] * 2)

    def test_no_match_for_sequel_dlc_or_other_platform(self):
        self.library("gog", "PAYDAY 3", "Quake II", "Quake: Soundtrack")
        self.feeds["epic"] = feed(entry("Epic Games (Game, PC) - PAYDAY 3"))
        self.feeds["gog"] = feed(entry("GOG (Game, PC) - Quake"))
        self.assertFalse(any(o["claimed"] for o in self.status()["offers"]))

    def test_manual_mark_overrides_library_both_ways(self):
        self.library("gog", "Have")
        self.feeds["gog"] = feed(entry("GOG (Game, PC) - Have"), entry("GOG (Game, PC) - Missing"))
        keys = {o["title"]: o["key"] for o in self.status()["offers"]}
        self.f.mark(keys["Have"], False)
        self.f.mark(keys["Missing"], True)
        result = {o["title"]: (o["claimed"], o["source"]) for o in self.status()["offers"]}
        self.assertEqual(result, {"Have": (False, "manual"), "Missing": (True, "manual")})

    def test_missing_or_broken_library_keeps_offers(self):
        (self.heroic / "gog_library.json").write_text("{half")
        self.feeds["gog"] = feed(entry("GOG (Game, PC) - A"))
        result = self.status()
        self.assertEqual(len(result["offers"]), 1)
        self.assertFalse(result["libraries"]["gog"]["found"])
        self.assertFalse(result["libraries"]["epic"]["found"])

    def test_failed_or_broken_feed_falls_back_to_cache(self):
        self.feeds["gog"] = feed(entry("GOG (Game, PC) - Cached"))
        self.status()
        for bad in (OSError("offline"), b"<html>oops", b'<!DOCTYPE x [<!ENTITY a "b">]><feed/>'):
            self.feeds["gog"] = bad
            result = self.status()
            self.assertEqual([o["title"] for o in result["offers"]], ["Cached"])
            self.assertEqual(len(result["errors"]), 1)

    def test_non_https_link_is_dropped(self):
        self.feeds["gog"] = feed(entry("GOG (Game, PC) - A", url="file:///etc/passwd"))
        self.assertEqual(self.status()["offers"][0]["url"], "")

    def test_recent_cache_is_reused_without_fetching(self):
        self.feeds["gog"] = feed(entry("GOG (Game, PC) - First"))
        self.status()
        with mock.patch.object(self.f, "fetch", side_effect=AssertionError("fetched")):
            result = self.f.status(now=NOW, max_age=1800)
        self.assertEqual([o["title"] for o in result["offers"]], ["First"])
        self.assertEqual(result["errors"], [])

    def test_gamerpower_adds_pc_games_of_known_stores_only(self):
        self.feeds["gamerpower"] = json.dumps([
            gp("Two Skateboards (Epic Games) Giveaway"),
            gp("Anna's Quest (GOG) Giveaway", "PC, GOG", end="N/A"),
            gp("Mobile (Mobile) Giveaway", "Epic Games Store, iOS, Android"),
            gp("Itch (itch.io) Giveaway", "PC, Itch.io"),
            gp("Loot Giveaway", type="DLC"),
        ]).encode()
        offers = self.status()["offers"]
        self.assertEqual([(o["platform"], o["title"]) for o in offers],
                         [("epic", "Two Skateboards"), ("gog", "Anna's Quest")])
        self.assertEqual(offers[1]["validTo"], 0)

    def test_duplicate_offer_keeps_lootscraper_entry(self):
        self.feeds["epic"] = feed(entry("Epic Games (Game, PC) - PAYDAY 3"))
        self.feeds["gamerpower"] = json.dumps([gp("PAYDAY 3 (Epic Games) Giveaway")]).encode()
        offers = self.status()["offers"]
        self.assertEqual([o["url"] for o in offers], ["https://example.com/g"])

    def test_broken_gamerpower_keeps_other_offers(self):
        self.feeds["epic"] = feed(entry("Epic Games (Game, PC) - A"))
        for bad in (b"<html>", b'{"status": 0}', OSError("offline")):
            self.feeds["gamerpower"] = bad
            result = self.status()
            self.assertEqual(len(result["offers"]), 1)
            self.assertEqual(len(result["errors"]), 1)


if __name__ == "__main__":
    unittest.main()
