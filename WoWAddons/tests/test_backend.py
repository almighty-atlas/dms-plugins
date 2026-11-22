"""Offline tests of backend/wowaddons.py (network mocked).

Run: python3 -m unittest discover -s WoWAddons/tests -v
"""
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

BACKEND = Path(__file__).resolve().parents[1] / "backend" / "wowaddons.py"


def load_backend(tmp: Path):
    os.environ["WOWADDONS_DATA_DIR"] = str(tmp / "data")
    os.environ["WOWADDONS_CACHE_DIR"] = str(tmp / "cache")
    os.environ["WOWADDONS_SETTINGS_FILE"] = str(tmp / "settings.json")
    spec = importlib.util.spec_from_file_location("wowaddons_under_test", BACKEND)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_zip(entries: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return buf.getvalue()


class BackendTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self.tmpdir.name)
        self.w = load_backend(self.tmp)
        self.flavor = self.tmp / "World of Warcraft" / "_retail_"
        self.addons = self.flavor / "Interface" / "AddOns"
        self.addons.mkdir(parents=True)
        (self.tmp / "settings.json").write_text(json.dumps({"wowAddons": {"customPaths": [{"path": str(self.flavor.parent)}]}}))
        self.settings = self.w.load_settings()
        with mock.patch.object(self.w, "search_roots", return_value=[]):
            self.inst = self.w.find_installations(self.settings, use_cache=False)[0]

    def tearDown(self):
        self.tmpdir.cleanup()

    def write_addon(self, name, toc="", files=None):
        folder = self.addons / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.toc").write_text(toc or f"## Title: {name}\n## Version: 1\n")
        for rel, data in (files or {}).items():
            (folder / rel).write_text(data)

    def test_detects_custom_installation(self):
        self.assertEqual(self.inst["folder"], "_retail_")
        self.assertEqual(self.inst["hubType"], "retail")
        self.assertEqual(self.inst["cfType"], 517)
        self.assertEqual(self.inst["source"], "custom")

    def test_toc_parsing_strips_colors_and_prefers_flavor_toc(self):
        self.write_addon("Foo", "## Title: |cff00ff00Foo|r  Bar\n## Version: 2.0\n## Dependencies: Lib, Other\n")
        (self.addons / "Foo" / "Foo_Mainline.toc").write_text("## Title: Foo Retail\n## Version: 3.0\n")
        info = self.w.scan_folders(self.inst)["Foo"]
        self.assertEqual(info["title"], "Foo Retail")
        self.assertEqual(info["version"], "3.0")
        self.assertEqual(self.w.clean_text("|cff00ff00Foo|r  Bar"), "Foo Bar")

    def test_groups_modules_under_parent(self):
        for name in ("ElvUI", "ElvUI_Options", "ElvUIx", "Other"):
            self.write_addon(name)
        folders = self.w.scan_folders(self.inst)
        groups = self.w.group_unmanaged(folders, list(folders))
        self.assertIn(["ElvUI", "ElvUI_Options"], groups)
        self.assertIn(["ElvUIx"], groups)

    def test_fingerprint_follows_toc_and_xml_includes(self):
        self.write_addon("Fp", "## Title: Fp\nmain.lua\nui.xml\n", {"main.lua": "print(1)", "ui.xml": '<Ui><Script file="extra.lua"/></Ui>', "extra.lua": "x", "unused.lua": "y"})
        first = self.w.wowup_fingerprint(self.addons / "Fp")
        (self.addons / "Fp" / "unused.lua").write_text("changed")
        self.assertEqual(first, self.w.wowup_fingerprint(self.addons / "Fp"))
        (self.addons / "Fp" / "extra.lua").write_text("changed")
        self.assertNotEqual(first, self.w.wowup_fingerprint(self.addons / "Fp"))

    def test_rejects_unsafe_archives(self):
        for entries in ({"../evil": "x"}, {"/abs": "x"}, {"C:/win": "x"}):
            archive = self.tmp / "bad.zip"
            archive.write_bytes(make_zip(entries))
            target = self.tmp / "out"
            target.mkdir(exist_ok=True)
            with self.assertRaises(self.w.UserError):
                self.w.safe_extract(archive, target)

    def fake_result(self, version, release):
        return self.w.result("hub", "42", "Demo", version=version, release_id=release, download_url=f"https://example.invalid/{release}.zip")

    def test_install_update_rollback_remove_cycle(self):
        self.write_addon("Demo", "## Title: Demo manual\n## Version: 0\n")
        zips = {
            "https://example.invalid/r1.zip": make_zip({"wrap/Demo/Demo.toc": "## Title: Demo\n## Version: 1\n", "wrap/Demo_Lib/Demo_Lib.toc": "## Title: Lib\n"}),
            "https://example.invalid/r2.zip": make_zip({"Demo/Demo.toc": "## Title: Demo\n## Version: 2\n"}),
        }

        def fake_http(url, **kwargs):
            return zips[url]

        with mock.patch.object(self.w, "http", side_effect=fake_http):
            state = self.w.load_state()
            rec = self.w.install_result(self.inst, state, self.fake_result("1", "r1"))
            self.assertEqual(sorted(rec["folders"]), ["Demo", "Demo_Lib"])
            self.assertIn("Version: 1", (self.addons / "Demo" / "Demo.toc").read_text())
            # the hand-copied folder was backed up, not deleted
            backups = list(self.w.backup_root(self.inst, "hub:42").glob("*/Demo/Demo.toc"))
            self.assertEqual(len(backups), 1)

            self.w.install_result(self.inst, state, self.fake_result("2", "r2"))
            self.assertFalse((self.addons / "Demo_Lib").exists(), "dropped module removed")
            self.w.save_state(state)

        args = mock.Mock(inst=self.inst["id"], id="hub:42")
        with mock.patch.object(self.w, "search_roots", return_value=[]):
            out = self.w.cmd_rollback(args, self.settings)
        self.assertTrue((self.addons / "Demo_Lib").exists(), "rollback restores r1")
        demo = next(a for a in out["addons"] if a["id"] == "hub:42")
        self.assertEqual(demo["version"], "1")
        self.assertIsNotNone(demo["update"], "rollback shows the newer release as update")

        with mock.patch.object(self.w, "search_roots", return_value=[]):
            out = self.w.cmd_remove(args, self.settings)
        self.assertFalse((self.addons / "Demo").exists())
        self.assertEqual(out["counts"]["managed"], 0)

    def test_imports_curseforge_app_installs(self):
        for name in ("Questie", "QuestieTrace", "Mine"):
            self.write_addon(name, f"## Title: {name}\n## Version: {name}-v\n")
        app = self.tmp / "AddonGameInstance.json"

        def write_app(file_id):
            app.write_text(json.dumps([{"installPath": str(self.flavor) + "/", "installedAddons": [
                {"addonID": 334372, "name": "Questie", "primaryAuthor": "Aero", "webSiteURL": "https://cf/questie",
                 "installedFile": {"id": file_id, "fileName": "Questie-v1.zip",
                                   "modules": [{"foldername": "QuestieTrace"}, {"foldername": "Questie"}]}},
                {"addonID": 7, "name": "Mine", "installedFile": {"id": 5, "fileName": "Mine.zip", "modules": [{"foldername": "Mine"}]}},
            ]}]))

        write_app(100)
        state = self.w.load_state()
        records = self.w.inst_state(state, self.inst)["addons"]
        records["hub:1"] = {"id": "hub:1", "provider": "hub", "externalId": "1", "name": "Questie", "folders": ["Questie"], "source": "adopted"}
        records["url:x"] = {"id": "url:x", "provider": "url", "externalId": "x", "name": "Mine", "folders": ["Mine"], "source": "installed"}
        with mock.patch.dict(os.environ, {"WOWADDONS_CF_APP_FILE": str(app)}):
            self.assertEqual(self.w.import_curseforge_app(self.inst, state), 1)
            rec = records["curseforge:334372"]
            self.assertEqual(rec["folders"], ["Questie", "QuestieTrace"])
            self.assertEqual(rec["version"], "Questie-v")
            self.assertEqual((rec["releaseId"], rec["source"]), ("100", "cfapp"))
            self.assertNotIn("hub:1", records, "app wins over a fingerprint guess")
            self.assertIn("url:x", records, "plugin installs stay")
            self.assertNotIn("curseforge:7", records)

            rec["releaseId"] = "150"  # updated by the plugin meanwhile
            write_app(120)
            self.w.import_curseforge_app(self.inst, state)
            self.assertEqual(records["curseforge:334372"]["releaseId"], "150")
            write_app(200)  # app updated it later
            self.w.import_curseforge_app(self.inst, state)
            self.assertEqual(records["curseforge:334372"]["releaseId"], "200")

    def test_curseforge_update_check_without_key(self):
        files = {"data": [
            {"id": 300, "displayName": "Foo-1.3.zip", "releaseType": 2, "gameVersionTypeIds": [517], "dateCreated": "c"},
            {"id": 250, "displayName": "Foo-1.2.zip", "releaseType": 1, "gameVersionTypeIds": [67408], "dateCreated": "b"},
            {"id": 200, "displayName": "Foo-1.1.zip", "releaseType": 1, "gameVersionTypeIds": [517], "dateCreated": "a"},
        ]}
        state = self.w.load_state()
        records = self.w.inst_state(state, self.inst)["addons"]
        records["curseforge:42"] = {
            "id": "curseforge:42", "provider": "curseforge", "externalId": "42", "name": "Foo",
            "author": "me", "version": "1.0", "releaseId": "100", "url": "u", "folders": ["Foo"],
            "source": "cfapp", "latest": None,
        }
        with mock.patch.object(self.w, "http", return_value=files) as http:
            self.assertEqual(self.w.check_updates(self.inst, state, self.settings), [])
            res = self.w.cf_get(self.inst, ["42"], self.settings)["42"]
        self.assertTrue(http.call_args[0][0].startswith(self.w.CF_WEB_API + "/mods/42/files"))
        self.assertNotIn("headers", http.call_args.kwargs, "no API key sent")
        latest = records["curseforge:42"]["latest"]
        self.assertEqual((latest["releaseId"], latest["version"]), ("200", "Foo-1.1"), "flavor and release type filtered")
        self.assertEqual(res["downloadUrl"], f"{self.w.CF_WEB_API}/mods/42/files/200/download")

    def test_main_always_prints_json(self):
        buf = io.StringIO()
        with mock.patch.object(sys, "stdout", buf):
            self.w.main(["list", "--inst", str(self.tmp / "nope")])
        self.assertFalse(json.loads(buf.getvalue())["ok"])


if __name__ == "__main__":
    unittest.main()
