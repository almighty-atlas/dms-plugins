"""Offline tests of backend/wowaddons.py (network mocked).

Run: python3 -m unittest discover -s WoWAddons/tests -v
"""
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.request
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
            Path(kwargs["to_file"]).write_bytes(zips[url])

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

    def test_curseforge_rejected_key_falls_back_to_public_api(self):
        files = {"data": [{"id": 200, "displayName": "Foo-1.1.zip", "releaseType": 1, "gameVersionTypeIds": [517], "dateCreated": "a"}]}

        def fake_http(url, **kwargs):
            if kwargs.get("headers"):
                raise self.w.KeyRejected("CurseForge lehnt den API-Key ab (HTTP 403).")
            return files

        settings = dict(self.settings, curseforgeApiKey="bad")
        with mock.patch.object(self.w, "http", side_effect=fake_http):
            res = self.w.cf_get(self.inst, ["42"], settings)["42"]
        self.assertEqual(res["releaseId"], "200")

    def test_curseforge_author_token_is_rejected_without_request(self):
        settings = dict(self.settings, curseforgeApiKey="0b1c2d3e-4f50-6172-8394-a5b6c7d8e9f0")
        with self.assertRaises(self.w.KeyRejected):
            self.w.cf_headers(settings)

    def test_curseforge_project_id_resolves_without_search(self):
        hit = self.w.result("curseforge", "334372", "Questie", version="1", release_id="5", download_url="https://x/q.zip")
        get = mock.Mock(return_value={"334372": hit})
        with mock.patch.dict(self.w.PROVIDERS["curseforge"], get=get), \
                mock.patch.object(self.w, "cf_search", side_effect=AssertionError("no search")):
            for value in ("334372", " cf:334372 ", "https://www.curseforge.com/projects/334372"):
                self.assertEqual(self.w.resolve_url(self.inst, value, self.settings)["id"], "curseforge:334372")
        self.assertEqual(get.call_args[0][1], ["334372"])

    def test_update_all_reports_failed_check(self):
        self.managed("github:o/foo", "github", "o/foo", ["Foo"])
        with mock.patch.object(self.w, "http", side_effect=self.w.UserError("GitHub-Limit erreicht")):
            out = self.w.cmd_update(self.args(all=True, id=None), self.settings)
        self.assertEqual(out["message"], "Update-Prüfung fehlgeschlagen.")
        self.assertTrue(out["errors"])

    def test_main_always_prints_json(self):
        buf = io.StringIO()
        with mock.patch.object(sys, "stdout", buf):
            self.w.main(["list", "--inst", str(self.tmp / "nope")])
        self.assertFalse(json.loads(buf.getvalue())["ok"])

    # ---- helpers for the tests below

    def serve_zips(self, zips):
        def fake_http(url, **kwargs):
            if url not in zips:
                raise self.w.UserError(f"unexpected {url}")
            Path(kwargs["to_file"]).write_bytes(zips[url])
        return mock.patch.object(self.w, "http", side_effect=fake_http)

    def args(self, **kw):
        kw.setdefault("inst", self.inst["id"])
        return mock.Mock(**kw)

    def managed(self, rid, provider, ext, folders, **extra):
        state = self.w.load_state()
        rec = {"id": rid, "provider": provider, "externalId": ext, "name": ext, "author": "", "version": "1",
               "releaseId": "1", "url": "", "folders": folders, "source": "installed", "latest": None}
        rec.update(extra)
        self.w.inst_state(state, self.inst)["addons"][rid] = rec
        self.w.save_state(state)
        return rec

    # ---- fixes

    def test_installs_addons_with_leading_underscore(self):
        base = self.tmp / "u"
        for name in ("_NPCScan", "__MACOSX"):
            (base / name).mkdir(parents=True)
            (base / name / f"{name}.toc").write_text("## Title: x\n")
        self.assertEqual([d.name for d in self.w.addon_dirs_in(base)], ["_NPCScan"])

    def test_failed_check_keeps_known_update(self):
        self.write_addon("Foo")
        self.managed("github:o/foo", "github", "o/foo", ["Foo"], latest={"version": "2", "releaseId": "9:9"})
        state = self.w.load_state()
        with mock.patch.object(self.w, "http", side_effect=self.w.UserError("GitHub-Limit erreicht")):
            errors = self.w.check_updates(self.inst, state, self.settings)
        self.assertTrue(errors and "GitHub" in errors[0])
        rec = self.w.inst_state(state, self.inst)["addons"]["github:o/foo"]
        self.assertEqual(rec["latest"]["releaseId"], "9:9", "known update survives a failed check")

    def test_definitive_no_release_clears_update(self):
        self.managed("hub:5", "hub", "5", ["Foo"], latest={"version": "2", "releaseId": "2"})
        state = self.w.load_state()
        with mock.patch.object(self.w, "http", return_value={"addons": []}):
            self.assertEqual(self.w.check_updates(self.inst, state, self.settings), [])
        self.assertIsNone(self.w.inst_state(state, self.inst)["addons"]["hub:5"]["latest"])

    def test_get_installation_does_not_scan(self):
        with mock.patch.object(self.w, "find_installations", side_effect=AssertionError("scan")):
            self.assertEqual(self.w.get_installation(self.settings, self.inst["id"])["id"], self.inst["id"])

    def test_network_runs_without_lock(self):
        self.write_addon("Demo", "## Title: Demo\n## Version: 1\n")
        self.managed("hub:42", "hub", "42", ["Demo"])
        zips = {"https://example.invalid/r2.zip": make_zip({"Demo/Demo.toc": "## Title: Demo\n## Version: 2\n"})}
        res = self.fake_result("2", "r2")
        held = []

        def fake_http(url, **kwargs):
            # a concurrent action must be able to take the lock meanwhile
            with self.w.Locked():
                held.append(url)
            Path(kwargs["to_file"]).write_bytes(zips[url])

        with mock.patch.object(self.w, "LOCK_WAIT", 0), \
                mock.patch.object(self.w, "provider_get_one", return_value=res), \
                mock.patch.object(self.w, "http", side_effect=fake_http):
            out = self.w.cmd_update(self.args(all=False, id="hub:42"), self.settings)
        self.assertEqual(held, ["https://example.invalid/r2.zip"])
        self.assertEqual(out["updated"], ["42"])
        self.assertIn("Version: 2", (self.addons / "Demo" / "Demo.toc").read_text())

    def test_update_all_reuses_check_results_and_backs_up_wtf(self):
        self.write_addon("Demo")
        (self.flavor / "WTF" / "Account").mkdir(parents=True)
        (self.flavor / "WTF" / "Account" / "x.lua").write_text("saved")
        self.managed("hub:42", "hub", "42", ["Demo"])
        res = self.fake_result("2", "r2")
        zips = {"https://example.invalid/r2.zip": make_zip({"Demo/Demo.toc": "## Title: Demo\n## Version: 2\n"})}
        get = mock.Mock(return_value={"42": res})
        with mock.patch.dict(self.w.PROVIDERS["hub"], {"get": get}), self.serve_zips(zips):
            out = self.w.cmd_update(self.args(all=True, id=None), self.settings)
        self.assertEqual(get.call_count, 1, "no second lookup per addon")
        self.assertEqual(out["message"], "1 aktualisiert")
        self.assertEqual(self.w.wtf_info(self.inst)["count"], 1)

    def test_move_to_backup_is_all_or_nothing(self):
        self.write_addon("A")
        self.write_addon("B")
        real_move = shutil.move

        def flaky(src, dst):
            if src.endswith("/B"):
                raise OSError("disk full")
            return real_move(src, dst)

        with mock.patch.object(shutil, "move", side_effect=flaky):
            with self.assertRaises(self.w.UserError):
                self.w.move_to_backup(self.inst, "x", ["A", "B"], None)
        self.assertTrue((self.addons / "A" / "A.toc").exists(), "A moved back")

    def test_redirect_strips_credentials_and_refuses_downgrade(self):
        handler = self.w.SafeRedirect()
        req = urllib.request.Request("https://api.github.com/x", headers={"Authorization": "Bearer t", "X-Api-Key": "k"})
        moved = handler.redirect_request(req, None, 302, "", {}, "https://objects.example/y")
        self.assertIsNone(moved.get_header("Authorization"))
        self.assertIsNone(moved.get_header("X-api-key"))
        same = handler.redirect_request(req, None, 301, "", {}, "https://api.github.com/z")
        self.assertEqual(same.get_header("Authorization"), "Bearer t")
        with self.assertRaises(self.w.UserError):
            handler.redirect_request(req, None, 302, "", {}, "http://api.github.com/z")

    # ---- list annotations

    def test_groups_family_modules_by_dependency(self):
        self.write_addon("DBM-Core")
        self.write_addon("DBM-StatusBarTimers", "## Title: Timers\n## RequiredDeps: DBM-Core\n")
        self.write_addon("DBM-Raids-Mid", "## Title: Raids\n## Dependencies: DBM-Core\n")
        self.write_addon("Other", "## Title: Other\n## Dependencies: DBM-Core\n")
        folders = self.w.scan_folders(self.inst)
        groups = self.w.group_unmanaged(folders, list(folders))
        self.assertIn(["DBM-Core", "DBM-Raids-Mid", "DBM-StatusBarTimers"], groups)
        self.assertIn(["Other"], groups, "no family prefix, no grouping")

    def test_flags_missing_deps_outdated_and_wrong_flavor(self):
        (self.flavor.parent / ".build.info").write_text(
            "Branch!STRING:0|Version!STRING:0|Product!STRING:0\neu|12.1.5.1|wow\neu|1.15.8.1|wow_classic_era\n")
        self.write_addon("Lib", "## Title: Lib\n## Interface: 120100\n")
        self.write_addon("Needs", "## Title: Needs\n## Interface: 120005, 110207\n## RequiredDeps: Lib, Gone, Blizzard_X\n")
        folder = self.addons / "Era"
        folder.mkdir()
        (folder / "Era_Vanilla.toc").write_text("## Title: Era\n## Interface: 11508\n")
        out = self.w.build_list(self.inst, self.w.load_state())
        by = {a["name"]: a for a in out["addons"]}
        self.assertEqual(out["gameVersion"], "12.1.5.1")
        self.assertEqual(by["Needs"]["missingDeps"], ["Gone"])
        self.assertTrue(by["Needs"]["outdated"])
        self.assertFalse(by["Lib"]["outdated"])
        self.assertEqual(by["Lib"]["neededBy"], ["Needs"])
        self.assertTrue(by["Era"]["incompatible"])
        self.assertGreater(by["Lib"]["size"], 0)
        self.assertEqual(out["counts"]["problems"], 2)

    def test_fingerprint_cache_sees_changes_in_subfolders(self):
        self.write_addon("Fp", "## Title: Fp\nsub/a.lua\n", {})
        (self.addons / "Fp" / "sub").mkdir()
        (self.addons / "Fp" / "sub" / "a.lua").write_text("1")
        state = self.w.load_state()
        first = self.w.fingerprints_for(self.inst, state, self.w.scan_folders(self.inst), ["Fp"])["Fp"]
        (self.addons / "Fp" / "sub" / "a.lua").write_text("22")
        second = self.w.fingerprints_for(self.inst, state, self.w.scan_folders(self.inst), ["Fp"])["Fp"]
        self.assertNotEqual(first, second)

    # ---- trash, rollback

    def test_removed_addon_goes_to_trash_and_comes_back(self):
        self.write_addon("Demo", "## Title: Demo\n## Version: 1\n")
        self.managed("hub:42", "hub", "42", ["Demo"], name="Demo")
        out = self.w.cmd_remove(self.args(id="hub:42"), self.settings)
        self.assertEqual([t["id"] for t in out["trash"]], ["hub:42"])
        self.write_addon("Demo", "## Title: other\n")
        with self.assertRaises(self.w.UserError, msg="never overwrites"):
            self.w.cmd_restore(self.args(id="hub:42"), self.settings)
        shutil.rmtree(self.addons / "Demo")
        out = self.w.cmd_restore(self.args(id="hub:42"), self.settings)
        self.assertEqual(out["trash"], [])
        self.assertTrue(next(a for a in out["addons"] if a["id"] == "hub:42")["managed"])
        self.assertIn("Version: 1", (self.addons / "Demo" / "Demo.toc").read_text())

    def test_removed_manual_folder_can_be_restored_or_purged(self):
        self.write_addon("Hand")
        out = self.w.cmd_remove(self.args(id="folder:Hand"), self.settings)
        self.assertEqual(out["trash"][0]["name"], "Hand")
        out = self.w.cmd_purge(self.args(id="folder:Hand"), self.settings)
        self.assertEqual(out["trash"], [])
        self.assertFalse(self.w.backup_root(self.inst, "folder:Hand").exists())

    # ---- WowInterface, changelog, channel

    def test_wowinterface_update_and_url(self):
        details = [{"UID": "5108", "UIName": "Clique", "UIAuthorName": "C", "UIVersion": "v5.1.5",
                    "UIDate": 1794155247000, "UIDownload": "https://cdn.wowinterface.com/downloads/getfile.php?id=5108",
                    "UIChangeLog": "[b]Fixed[/b] things\r\n- more"}]
        with mock.patch.object(self.w, "http", return_value=details) as http:
            res = self.w.resolve_url(self.inst, "https://www.wowinterface.com/downloads/info5108-Clique.html", self.settings)
            self.assertEqual((res["id"], res["version"], res["releaseId"]), ("wowi:5108", "v5.1.5", "1794155247000"))
            self.assertTrue(http.call_args[0][0].endswith("/filedetails/5108.json"))
            rec = {"id": "wowi:5108", "provider": "wowi", "externalId": "5108", "releaseId": "1", "version": "v5",
                   "latest": {"version": "v5.1.5", "releaseId": "1794155247000"}}
            version, text = self.w.changelog_for(self.inst, rec, self.settings)
        self.assertEqual((version, text), ("v5.1.5", "Fixed things\n- more"))

    def test_wowinterface_search_filters_retail(self):
        listing = [
            {"UID": "1", "UIName": "Alpha", "UIDownloadTotal": "5", "UICompatibility": [{"version": "12.0.0"}]},
            {"UID": "2", "UIName": "Alpha Old", "UIDownloadTotal": "9", "UICompatibility": [{"version": "1.15.2"}]},
            {"UID": "3", "UIName": "Alpha Any", "UIDownloadTotal": "1", "UICompatibility": []},
        ]
        with mock.patch.object(self.w, "wowi_list", return_value=listing):
            names = [r["name"] for r in self.w.wowi_search(self.inst, "alpha", self.settings)]
        self.assertEqual(names, ["Alpha", "Alpha Any"])

    def test_html_changelog_to_text(self):
        self.assertEqual(self.w.html_to_text("<h2>1.2</h2><ul><li>A &amp; B</li><li>C</li></ul><p>x<br>y</p>"),
                         "1.2\n\n• A & B\n\n• C\n\nx\ny")

    def test_channel_override_drives_update_check(self):
        self.managed("hub:7", "hub", "7", ["Foo"])
        seen = []

        def fake_get(inst, ids, settings):
            seen.append(bool(settings.get("includePrerelease")))
            return {"7": self.w.result("hub", "7", "Foo", version="2b", release_id="22")}

        with mock.patch.dict(self.w.PROVIDERS["hub"], {"get": fake_get}):
            out = self.w.cmd_channel(self.args(id="hub:7", mode="beta"), self.settings)
            self.assertEqual(next(a for a in out["addons"] if a["id"] == "hub:7")["update"]["version"], "2b")
            self.w.check_updates(self.inst, self.w.load_state(), self.settings)
        self.assertEqual(seen, [True, True])
        self.assertTrue(self.w.load_state()["installs"][self.inst["id"]]["addons"]["hub:7"]["prerelease"])

    def test_install_pulls_required_curseforge_dependencies(self):
        # Main (1) needs 2 and 3, 2 needs 4; 3 is already on disk, 4 is managed.
        self.write_addon("Three")
        self.managed("curseforge:4", "curseforge", "4", ["Four"])
        names = {"1": "Main", "2": "Two", "3": "Three"}
        deps = {"1": ["2", "3"], "2": ["4"], "3": []}

        def cf(i):
            return self.w.result("curseforge", i, names[i], version="1", release_id=f"f{i}",
                                 download_url=f"https://example.invalid/{i}.zip", deps=deps[i])

        zips = {f"https://example.invalid/{i}.zip": make_zip({f"{n}/{n}.toc": f"## Title: {n}\n"}) for i, n in names.items()}
        asked = []

        def fake_get(inst, ids, settings):
            asked.append(sorted(ids))
            return {i: cf(i) for i in ids}

        with mock.patch.dict(self.w.PROVIDERS["curseforge"], {"get": fake_get}), self.serve_zips(zips):
            out = self.w.cmd_install(self.args(url=None, provider="curseforge", id="1"), self.settings)
        self.assertEqual(out["message"], "Main 1 installiert + 1 Abhängigkeit (Two).")
        self.assertEqual(out["errors"], [])
        records = self.w.load_state()["installs"][self.inst["id"]]["addons"]
        self.assertIn("curseforge:2", records)
        self.assertNotIn("curseforge:3", records, "folder already present is left alone")
        self.assertNotIn(["4"], asked, "managed dependency is not fetched")

    def test_keyless_dependencies_come_from_the_website_api(self):
        res = self.w.result("curseforge", "10", "X", release_id="99")
        payload = {"data": [{"id": 5, "name": "Lib", "type": "RequiredDependency"},
                            {"id": 6, "name": "Opt", "type": "OptionalDependency"}]}
        with mock.patch.object(self.w, "http", return_value=payload) as http:
            self.assertEqual(self.w.required_deps(res), [("5", "Lib")])
        self.assertIn("/mods/10/files/99/dependencies", http.call_args[0][0])
        self.assertEqual(self.w.required_deps(self.fake_result("1", "r1")), [], "hub declares none")

    # ---- export, import, copy, WTF

    def test_export_import_roundtrip(self):
        self.managed("hub:42", "hub", "42", ["Demo"], name="Demo", ignored=True)
        self.managed("url:abc", "url", "abc", ["Z"], name="Z", downloadUrl="https://example.invalid/z.zip")
        target = self.tmp / "list.json"
        out = self.w.cmd_export(self.args(file=str(target)), self.settings)
        self.assertEqual(out["count"], 2)
        data = json.loads(target.read_text())
        self.assertEqual(data["format"], "dms-wowaddons/1")

        other = self.tmp / "Other WoW" / "_retail_"
        (other / "Interface" / "AddOns").mkdir(parents=True)
        dest = self.w.describe_install(other, "custom")
        res = self.fake_result("2", "r2")
        zips = {"https://example.invalid/r2.zip": make_zip({"Demo/Demo.toc": "## Title: Demo\n"})}
        with mock.patch.object(self.w, "provider_get_one", return_value=res), \
                mock.patch.object(self.w, "resolve_url", side_effect=self.w.UserError("offline")), self.serve_zips(zips):
            out = self.w.cmd_import(self.args(inst=dest["id"], file=str(target)), self.settings)
        self.assertEqual(out["message"], "1 installiert, 1 fehlgeschlagen.")
        rec = self.w.load_state()["installs"][dest["id"]]["addons"]["hub:42"]
        self.assertTrue(rec["ignored"], "flags travel with the list")
        with mock.patch.object(self.w, "provider_get_one", side_effect=AssertionError("no reinstall")):
            again = self.w.install_entries(dest, data["addons"][:1], self.settings)
        self.assertEqual(again["skipped"], ["Demo"])

    def test_copy_refuses_same_installation(self):
        with self.assertRaises(self.w.UserError):
            self.w.cmd_copy(self.args(to=self.inst["id"]), self.settings)

    def test_wtf_backup_keeps_newest(self):
        (self.flavor / "WTF").mkdir()
        (self.flavor / "WTF" / "Config.wtf").write_text("SET x 1")
        with mock.patch.object(self.w, "WTF_KEEP", 2):
            for _ in range(3):
                path = self.w.wtf_backup(self.inst)
        self.assertEqual(self.w.wtf_info(self.inst)["count"], 2)
        with zipfile.ZipFile(path) as z:
            self.assertEqual(z.namelist(), ["WTF/Config.wtf"])


if __name__ == "__main__":
    unittest.main()
