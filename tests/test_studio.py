"""Checks on the parts of Sawtivo Studio that touch files."""

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import studio


def make_project(folder: str) -> None:
    with open(os.path.join(folder, "sawtivo.py"), "w", encoding="utf-8") as handle:
        handle.write('APP_NAME = "Sawtivo"\nAPP_TAGLINE = "Live call assistant"\n'
                     'APP_VERSION = "1.0.0"\nAPP_OWNER = "Faraz Ahmed Shakeel"\n')
    with open(os.path.join(folder, "installer.py"), "w", encoding="utf-8") as handle:
        handle.write('APP_NAME = "Sawtivo"\nAPP_VERSION = "1.0.0"\n')
    os.makedirs(os.path.join(folder, "tests"), exist_ok=True)
    with open(os.path.join(folder, "tests", "test_example.py"), "w", encoding="utf-8") as handle:
        handle.write("pass\n")
    os.makedirs(os.path.join(folder, "dist"), exist_ok=True)
    with open(os.path.join(folder, "dist", "Sawtivo.exe"), "wb") as handle:
        handle.write(b"binary")


class TestProjectHelpers(unittest.TestCase):
    def test_find_project_from_a_subfolder(self):
        with tempfile.TemporaryDirectory() as folder:
            make_project(folder)
            deeper = os.path.join(folder, "assets", "icons")
            os.makedirs(deeper)
            self.assertEqual(studio.find_project(deeper), os.path.abspath(folder))

    def test_find_project_returns_none_for_unrelated_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(studio.find_project(folder))

    def test_inside_blocks_paths_outside_the_project(self):
        with tempfile.TemporaryDirectory() as folder:
            make_project(folder)
            inside = os.path.join(folder, "sawtivo.py")
            self.assertTrue(studio.inside(folder, inside))
            self.assertFalse(studio.inside(folder, os.path.join(os.path.dirname(folder), "other.py")))

    def test_list_files_skips_build_output(self):
        with tempfile.TemporaryDirectory() as folder:
            make_project(folder)
            files = studio.list_files(folder)
            self.assertIn("sawtivo.py", files)
            self.assertIn("tests/test_example.py", files)
            self.assertFalse(any(name.startswith("dist/") for name in files))


class TestBackupsAndSaving(unittest.TestCase):
    def test_save_file_keeps_the_old_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "sawtivo.py")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("old\n")
            backup_root = os.path.join(folder, "backups")
            backup = studio.save_file(path, "new\n", backup_root)
            self.assertTrue(os.path.isfile(backup))
            with open(backup, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "old\n")
            self.assertEqual(studio.read_text(path), "new\n")

    def test_json_round_trip_keeps_unknown_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "config.json")
            studio.save_json(path, {"hotkey": "ctrl+shift+a", "extra": 1}, os.path.join(folder, "backups"))
            data = studio.load_json(path)
            data["hotkey"] = "ctrl+alt+a"
            studio.save_json(path, data, os.path.join(folder, "backups"))
            reread = studio.load_json(path)
            self.assertEqual(reread["hotkey"], "ctrl+alt+a")
            self.assertEqual(reread["extra"], 1)

    def test_load_json_falls_back_when_missing(self):
        self.assertEqual(studio.load_json("/nope/none.json", {"a": 1}), {"a": 1})


class TestFindAndReplace(unittest.TestCase):
    def test_search_skips_studio_and_the_tests(self):
        with tempfile.TemporaryDirectory() as folder:
            make_project(folder)
            with open(os.path.join(folder, "studio.py"), "w", encoding="utf-8") as handle:
                handle.write('APP_NAME = "Sawtivo"\n')
            with open(os.path.join(folder, "tests", "test_more.py"), "w", encoding="utf-8") as handle:
                handle.write('APP_NAME = "Sawtivo"\n')
            names = [name for name, _count in studio.search_files(folder, 'APP_NAME = "Sawtivo"')]
            self.assertIn("sawtivo.py", names)
            self.assertIn("installer.py", names)
            self.assertNotIn("studio.py", names)
            self.assertFalse(any(name.startswith("tests/") for name in names))

    def test_replace_dry_run_changes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            make_project(folder)
            hits = studio.replace_in_files(folder, "Live call assistant", "Helper",
                                           os.path.join(folder, "backups"), dry_run=True)
            self.assertEqual(hits, [("sawtivo.py", 1)])
            self.assertIn("Live call assistant", studio.read_text(os.path.join(folder, "sawtivo.py")))

    def test_replace_writes_and_backs_up(self):
        with tempfile.TemporaryDirectory() as folder:
            make_project(folder)
            changed = studio.replace_in_files(folder, "Live call assistant", "Helper",
                                              os.path.join(folder, "backups"))
            self.assertEqual(changed, [("sawtivo.py", 1)])
            self.assertIn("Helper", studio.read_text(os.path.join(folder, "sawtivo.py")))
            self.assertTrue(os.listdir(os.path.join(folder, "backups")))


class TestWording(unittest.TestCase):
    def test_read_brand_reads_the_constants(self):
        with tempfile.TemporaryDirectory() as folder:
            make_project(folder)
            brand = studio.read_brand(folder)
            self.assertEqual(brand["APP_NAME"], "Sawtivo")
            self.assertEqual(brand["APP_VERSION"], "1.0.0")

    def test_apply_brand_rewrites_both_files_and_keeps_backups(self):
        with tempfile.TemporaryDirectory() as folder:
            make_project(folder)
            changed = studio.apply_brand(folder, {"APP_NAME": "CallMate", "APP_VERSION": "2.0.0"},
                                         os.path.join(folder, "backups"))
            self.assertEqual(sorted(changed), ["installer.py", "sawtivo.py"])
            brand = studio.read_brand(folder)
            self.assertEqual(brand["APP_NAME"], "CallMate")
            self.assertEqual(brand["APP_VERSION"], "2.0.0")
            self.assertEqual(brand["APP_TAGLINE"], "Live call assistant")
            self.assertTrue(os.listdir(os.path.join(folder, "backups")))

    def test_apply_brand_refuses_quotes_instead_of_writing_broken_source(self):
        with tempfile.TemporaryDirectory() as folder:
            make_project(folder)
            with self.assertRaises(ValueError):
                studio.apply_brand(folder, {"APP_NAME": 'Say "Hi"'}, os.path.join(folder, "backups"))
            self.assertEqual(studio.read_brand(folder)["APP_NAME"], "Sawtivo")


class TestTonesAndUndo(unittest.TestCase):
    def test_reply_styles_round_trip_on_the_real_app_file(self):
        with tempfile.TemporaryDirectory() as folder:
            shutil.copy2(os.path.join(ROOT, "sawtivo.py"), os.path.join(folder, "sawtivo.py"))
            values = studio.tone_lines(folder)
            self.assertEqual(sorted(values), ["balanced", "detailed", "short"])
            wanted = dict(values)
            wanted["short"] = "Answer in one short line."
            self.assertTrue(studio.apply_tones(folder, wanted, os.path.join(folder, "backups")))
            self.assertEqual(studio.tone_lines(folder)["short"], "Answer in one short line.")
            compile(studio.read_text(os.path.join(folder, "sawtivo.py")), "sawtivo.py", "exec")
            self.assertTrue(os.listdir(os.path.join(folder, "backups")))

    def test_reply_styles_refuse_a_file_without_the_block(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "sawtivo.py")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write('APP_NAME = "Sawtivo"\n')
            self.assertFalse(studio.apply_tones(folder, {"short": "x"}, os.path.join(folder, "backups")))
            self.assertEqual(studio.read_text(path).strip(), 'APP_NAME = "Sawtivo"')

    def test_version_bumps_one_step(self):
        self.assertEqual(studio.bump_version("1.0.0"), "1.0.1")
        self.assertEqual(studio.bump_version("2.3.9"), "2.3.10")
        self.assertEqual(studio.bump_version("7"), "8")

    def test_backups_are_listed_newest_first_and_can_be_put_back(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "GUIDE.md")
            backups = os.path.join(folder, "backups")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("first\n")
            studio.save_file(path, "second\n", backups)
            time.sleep(1.05)
            studio.save_file(path, "third\n", backups)
            listed = studio.list_backups(backups)
            self.assertGreaterEqual(len(listed), 2)
            self.assertEqual(studio.backup_original_name(listed[0]), "GUIDE.md")
            target = studio.restore_backup(listed[0], folder, backups)
            self.assertEqual(target, path)
            self.assertEqual(studio.read_text(path), "second\n")
            self.assertTrue(len(studio.list_backups(backups)) >= 3)

    def test_restore_never_writes_outside_the_project(self):
        with tempfile.TemporaryDirectory() as root:
            project = os.path.join(root, "project")
            outside = os.path.join(root, "outside")
            os.makedirs(project)
            os.makedirs(outside)
            backup = os.path.join(outside, "20260101-000000000000-..")
            with open(backup, "w", encoding="utf-8") as handle:
                handle.write("secret")
            self.assertIsNone(studio.restore_backup(backup, project, os.path.join(project, "backups")))
            self.assertFalse(os.path.isfile(os.path.join(root, "secret")))


class TestPushingVersions(unittest.TestCase):
    def test_each_push_leaves_a_versioned_installer(self):
        with tempfile.TemporaryDirectory() as folder:
            make_project(folder)
            os.makedirs(os.path.join(folder, "release"))
            built = os.path.join(folder, "dist", "SawtivoSetup.exe")
            with open(built, "wb") as handle:
                handle.write(b"setup")
            first = studio.publish_setup(folder, "1.0.0")
            self.assertTrue(first.endswith("SawtivoSetup-1.0.0.exe"))
            studio.record_release(folder, "1.0.0", first)
            second = studio.publish_setup(folder, "1.0.0")
            self.assertNotEqual(first, second, "a second push must not overwrite the first installer")
            self.assertTrue(os.path.isfile(second))
            entries = studio.recent_releases(folder)
            self.assertEqual(entries[0]["version"], "1.0.0")
            self.assertEqual(entries[0]["file"], os.path.basename(first))

    def test_publish_without_a_build_returns_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            make_project(folder)
            os.remove(os.path.join(folder, "dist", "Sawtivo.exe"))
            self.assertIsNone(studio.publish_setup(folder, "1.0.0"))

    def test_release_log_survives_a_missing_file(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(studio.recent_releases(folder), [])


class TestWorkspaceAndSearch(unittest.TestCase):
    def test_a_workspace_is_made_from_the_panels_own_copy(self):
        with tempfile.TemporaryDirectory() as seed, tempfile.TemporaryDirectory() as dest:
            make_project(seed)
            with mock.patch.object(studio, "seed_dir", return_value=seed):
                target = studio.create_workspace(dest)
            self.assertTrue(target and os.path.isfile(os.path.join(target, "sawtivo.py")))
            self.assertTrue(os.path.isfile(os.path.join(target, "installer.py")))
            self.assertFalse(os.path.isdir(os.path.join(target, "dist")))

    def test_making_the_workspace_twice_keeps_the_edits(self):
        with tempfile.TemporaryDirectory() as seed, tempfile.TemporaryDirectory() as dest:
            make_project(seed)
            with mock.patch.object(studio, "seed_dir", return_value=seed):
                target = studio.create_workspace(dest)
                edited = os.path.join(target, "GUIDE.md")
                with open(edited, "w", encoding="utf-8") as handle:
                    handle.write("my own words\n")
                again = studio.create_workspace(dest)
            self.assertEqual(target, again)
            self.assertEqual(studio.read_text(edited).strip(), "my own words")

    def test_the_chosen_folder_is_remembered(self):
        with tempfile.TemporaryDirectory() as appdata, mock.patch.dict(os.environ, {"APPDATA": appdata}):
            studio.save_saved_project("C:/some/project")
            saved = studio.load_json(os.path.join(appdata, "SawtivoStudio", "studio.json"))
            self.assertEqual(saved["project"], "C:/some/project")

    def test_workspace_without_a_seed_returns_nothing(self):
        with tempfile.TemporaryDirectory() as empty, tempfile.TemporaryDirectory() as dest:
            with mock.patch.object(studio, "seed_dir", return_value=empty):
                self.assertIsNone(studio.create_workspace(dest))

    def test_workspace_folder_lives_in_the_users_profile(self):
        with tempfile.TemporaryDirectory() as appdata, mock.patch.dict(os.environ, {"APPDATA": appdata}):
            self.assertTrue(studio.workspace_root().startswith(appdata))

    def test_search_lists_lines_and_skips_the_tests(self):
        with tempfile.TemporaryDirectory() as folder:
            make_project(folder)
            with open(os.path.join(folder, "tests", "test_z.py"), "w", encoding="utf-8") as handle:
                handle.write('APP_NAME = "Sawtivo"\n')
            results = studio.grep_files(folder, "APP_TAGLINE")
            self.assertEqual([(name, line) for name, line, _text in results], [("sawtivo.py", 2)])
            self.assertTrue(studio.grep_files(folder, "   ") == [])


class TestBuildHelpers(unittest.TestCase):
    def test_build_commands_cover_tests_app_and_setup(self):
        commands = studio.build_commands("python", "C:/project")
        self.assertIn("unittest", " ".join(commands["tests"]))
        self.assertIn("sawtivo.py", commands["app"])
        self.assertIn("installer.py", commands["setup"])
        self.assertIn("dist\\Sawtivo.exe;payload", commands["setup"])

    def test_setup_exe_prefers_the_release_build(self):
        with tempfile.TemporaryDirectory() as folder:
            make_project(folder)
            self.assertIsNone(studio.setup_exe(folder))
            os.makedirs(os.path.join(folder, "release"))
            path = os.path.join(folder, "release", "SawtivoSetup-1.0.0.exe")
            with open(path, "wb") as handle:
                handle.write(b"exe")
            self.assertEqual(studio.setup_exe(folder), path)

    def test_studio_uses_the_same_required_files_as_the_project(self):
        self.assertEqual(studio.REQUIRED_SOURCE, ("sawtivo.py", "installer.py"))
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "studio.py")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
