"""Checks that Studio's pages build and that editing through them really saves."""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import studio

try:
    import tkinter as tk
except Exception:  # pragma: no cover
    tk = None


def tk_available() -> bool:
    try:
        root = tk.Tk()
        root.destroy()
        return True
    except Exception:
        return False


def make_project(folder: str) -> None:
    with open(os.path.join(folder, "sawtivo.py"), "w", encoding="utf-8") as handle:
        handle.write('APP_NAME = "Sawtivo"\nAPP_TAGLINE = "Live call assistant"\n'
                     'APP_VERSION = "1.0.0"\nAPP_OWNER = "Faraz Ahmed Shakeel"\n')
    with open(os.path.join(folder, "sawtivo.py"), "w", encoding="utf-8") as handle:
        handle.write('APP_NAME = "Sawtivo"\nAPP_TAGLINE = "Live call assistant"\n'
                     'APP_VERSION = "1.0.0"\nAPP_OWNER = "Faraz Ahmed Shakeel"\n'
                     'TONE_LINES = {\n    "short": "One line.",\n    "balanced": "Two sentences.",\n'
                     '    "detailed": "A few bullets.",\n}\n')
    with open(os.path.join(folder, "installer.py"), "w", encoding="utf-8") as handle:
        handle.write('APP_NAME = "Sawtivo"\n')
    with open(os.path.join(folder, "GUIDE.md"), "w", encoding="utf-8") as handle:
        handle.write("Press the shortcut to answer.\n")
    os.makedirs(os.path.join(folder, "website"), exist_ok=True)
    with open(os.path.join(folder, "website", "content.json"), "w", encoding="utf-8") as handle:
        json.dump({
            "hero": {"title": "Old heading", "body": "Old words", "primaryUrl": "https://old"},
            "release": {"version": "1.0.0", "downloadUrl": "https://old", "notes": ["One"]},
        }, handle)


@unittest.skipUnless(tk is not None and tk_available(), "a display is needed for the Studio window")
class TestStudioPages(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        make_project(self.folder)
        self.root = tk.Tk()
        self.app = studio.Studio(self.root, self.folder)
        self.root.update_idletasks()
        self.root.update()

    def tearDown(self):
        try:
            self.root.destroy()
        except Exception:
            pass

    def test_every_page_opens(self):
        for key, title in studio.Studio.PAGE_TITLES:
            self.app.show(key)
            self.root.update_idletasks()
            self.assertEqual(self.app.title_label.cget("text"), title)
            self.assertTrue(self.app.pages[key].winfo_ismapped(), f"{key} page is not shown")

    def test_opening_a_file_puts_it_in_the_editor(self):
        self.app.open_relative("sawtivo.py")
        self.root.update_idletasks()
        self.assertTrue(self.app.editor_path.endswith("sawtivo.py"))
        self.assertIn('APP_NAME = "Sawtivo"', self.app.editor.get("1.0", "end"))

    def test_saving_a_file_writes_it_and_keeps_a_backup(self):
        self.app.open_relative("GUIDE.md")
        self.app.editor.insert("end", "A line added by the test.\n")
        with mock.patch.object(studio.messagebox, "askyesno", return_value=True):
            self.app.save_editor()
        with open(os.path.join(self.folder, "GUIDE.md"), encoding="utf-8") as handle:
            self.assertIn("A line added by the test.", handle.read())
        backups = os.listdir(os.path.join(self.folder, studio.BACKUP_DIR_NAME))
        self.assertTrue(any(name.endswith("GUIDE.md") for name in backups))

    def test_cancelling_the_save_question_writes_nothing(self):
        self.app.open_relative("GUIDE.md")
        self.app.editor.insert("end", "Should not be saved.\n")
        with mock.patch.object(studio.messagebox, "askyesno", return_value=False):
            self.app.save_editor()
        with open(os.path.join(self.folder, "GUIDE.md"), encoding="utf-8") as handle:
            self.assertNotIn("Should not be saved.", handle.read())

    def test_wording_fields_save_into_the_source(self):
        self.app.show("wording")
        self.app.brand_vars["APP_NAME"].set("CallMate")
        self.app.brand_vars["APP_VERSION"].set("2.0.0")
        with mock.patch.object(studio.messagebox, "askyesno", return_value=True):
            self.app.apply_wording()
        self.assertIn('APP_NAME = "CallMate"', studio.read_text(os.path.join(self.folder, "sawtivo.py")))
        self.assertEqual(studio.read_brand(self.folder)["APP_VERSION"], "2.0.0")

    def test_find_and_replace_changes_text_everywhere(self):
        self.app.show("wording")
        self.app.find_var.set("Live call assistant")
        self.app.replace_var.set("Your call helper")
        self.app.preview_replace()
        self.assertIn("Found", self.app.replace_result.cget("text"))
        with mock.patch.object(studio.messagebox, "askyesno", return_value=True):
            self.app.do_replace()
        self.assertIn("Your call helper", studio.read_text(os.path.join(self.folder, "sawtivo.py")))
        self.assertIn("1 place", self.app.replace_result.cget("text"))

    def test_replace_with_nothing_found_says_so(self):
        self.app.show("wording")
        self.app.find_var.set("text that is not there")
        self.app.replace_var.set("x")
        self.app.preview_replace()
        self.assertIn("not found", self.app.replace_result.cget("text"))

    def test_settings_are_saved_to_the_apps_config(self):
        with tempfile.TemporaryDirectory() as appdata, \
                mock.patch.dict(os.environ, {"APPDATA": appdata}):
            self.app._refresh_settings()
            self.app.setting_vars["llm_model"].set("llama-test-model")
            self.app.tone_var.set("short")
            self.app.save_settings()
            with open(os.path.join(appdata, "Sawtivo", "config.json"), encoding="utf-8") as handle:
                saved = json.load(handle)
            self.assertEqual(saved["llm_model"], "llama-test-model")
            self.assertEqual(saved["tone"], "short")

    def test_content_page_saves_the_knowledge_base(self):
        with tempfile.TemporaryDirectory() as appdata, \
                mock.patch.dict(os.environ, {"APPDATA": appdata}):
            self.app.show("content")
            self.app.kb_text.delete("1.0", "end")
            self.app.kb_text.insert("1.0", "We open at 9 and close at 5.")
            with mock.patch.object(studio.messagebox, "askyesno", return_value=True):
                self.app.save_knowledge()
            saved = studio.read_text(os.path.join(appdata, "Sawtivo", "knowledge_base.txt"))
            self.assertIn("We open at 9", saved)

    def test_content_page_saves_the_three_reply_styles(self):
        self.app.show("content")
        self.app.tone_widgets["short"].delete("1.0", "end")
        self.app.tone_widgets["short"].insert("1.0", "Say it in one line.")
        with mock.patch.object(studio.messagebox, "askyesno", return_value=True):
            self.app.save_tones()
        self.assertEqual(studio.tone_lines(self.folder)["short"], "Say it in one line.")

    def test_content_page_refuses_empty_reply_styles(self):
        self.app.show("content")
        self.app.tone_widgets["detailed"].delete("1.0", "end")
        with mock.patch.object(studio.messagebox, "askyesno", return_value=True), \
                mock.patch.object(studio.messagebox, "showwarning") as warned:
            self.app.save_tones()
        self.assertTrue(warned.called)
        self.assertEqual(studio.tone_lines(self.folder)["detailed"], "A few bullets.")

    def test_undo_panel_puts_an_old_file_back(self):
        path = os.path.join(self.folder, "GUIDE.md")
        studio.save_file(path, "a newer version\n", os.path.join(self.folder, studio.BACKUP_DIR_NAME))
        self.app.show("overview")
        self.app._refresh_backups()
        self.assertTrue(self.app.backup_box.cget("values"))
        with mock.patch.object(studio.messagebox, "askyesno", return_value=True):
            self.app.restore_selected_backup()
        self.assertIn("Press the shortcut", studio.read_text(path))

    def test_version_button_moves_the_number_up(self):
        self.app.show("wording")
        self.app.bump_version_clicked()
        self.assertEqual(self.app.brand_vars["APP_VERSION"].get(), "1.0.1")

    def test_release_list_shows_pushed_installers(self):
        release = os.path.join(self.folder, "release")
        os.makedirs(release)
        with open(os.path.join(release, "SawtivoSetup-1.0.1.exe"), "wb") as handle:
            handle.write(b"setup")
        self.app.show("build")
        self.app._refresh_releases()
        self.assertIn("SawtivoSetup-1.0.1.exe", self.app.release_list.get(0))

    def test_the_build_page_offers_no_install_button(self):
        self.app.show("build")
        labels = [button.cget("text").strip().lower() for button in self.app.build_buttons]
        self.assertFalse([label for label in labels if label.startswith("install")], labels)

    def test_building_a_package_leaves_the_file_and_installs_nothing(self):
        os.makedirs(os.path.join(self.folder, "dist"), exist_ok=True)
        with open(os.path.join(self.folder, "dist", "SawtivoSetup.exe"), "wb") as handle:
            handle.write(b"setup")
        self.app.show("build")
        self.app.note_var.set("Faster replies")
        with mock.patch.object(studio, "launch_as_admin") as started, \
                mock.patch.object(studio.messagebox, "showinfo"):
            self.app._finish_push()
        self.assertFalse(started.called, "the admin panel must not install anything")
        made = os.path.join(self.folder, "release", "SawtivoSetup-1.0.0.exe")
        self.assertTrue(os.path.isfile(made))
        self.assertEqual(studio.recent_releases(self.folder)[0]["note"], "Faster replies")

    def test_the_home_page_words_are_saved_into_the_site_files(self):
        self.app.show("website")
        self.app.word_vars["hero.title"].set("A new heading")
        self.app.word_vars["release.downloadUrl"].set("https://new/SawtivoSetup.exe")
        self.app.site_notes_text.delete("1.0", "end")
        self.app.site_notes_text.insert("1.0", "Faster replies\nSmaller window")
        with mock.patch.object(studio.messagebox, "askyesno", return_value=True):
            self.app.save_site_words()
        data = json.loads(studio.read_text(os.path.join(self.folder, "website", "content.json")))
        self.assertEqual(data["hero"]["title"], "A new heading")
        self.assertEqual(data["hero"]["primaryUrl"], "https://new/SawtivoSetup.exe")
        self.assertEqual(data["release"]["notes"], ["Faster replies", "Smaller window"])

    def test_the_live_site_check_shows_the_version_it_serves(self):
        path = os.path.join(self.folder, "deploy.json")
        live = {"hero": {"title": "Live heading"}, "release": {"version": "2.0"}}
        with mock.patch.object(studio.deploy, "settings_path", return_value=path), \
                mock.patch.object(studio.deploy, "fetch_live_content", return_value=live):
            self.app.show("website")
            self.app.deploy_vars["site_url"].set("https://example.test")
            self.app.check_live_site()
        shown = self.app.live_status.cget("text")
        self.assertIn("2.0", shown)
        self.assertIn("Live heading", shown)

    def test_the_live_words_fill_the_boxes(self):
        path = os.path.join(self.folder, "deploy.json")
        live = {
            "hero": {"title": "Live heading", "body": "Live body"},
            "release": {"version": "2.1", "downloadUrl": "https://x/file.exe", "notes": ["One", "Two"]},
        }
        with mock.patch.object(studio.deploy, "settings_path", return_value=path), \
                mock.patch.object(studio.deploy, "fetch_live_content", return_value=live):
            self.app.show("website")
            self.app.deploy_vars["site_url"].set("https://example.test")
            self.app.read_live_words()
        self.assertEqual(self.app.word_vars["hero.title"].get(), "Live heading")
        self.assertEqual(self.app.word_vars["release.version"].get(), "2.1")
        self.assertIn("Two", self.app.site_notes_text.get("1.0", "end"))

    def test_a_connection_code_moves_between_the_two_panels(self):
        self.app.show("website")
        self.app.deploy_vars["github_repo"].set("owner/repo")
        self.app.deploy_vars["github_token"].set("ghp_value")
        self.app.copy_connection_code()
        code = self.root.clipboard_get()
        self.assertTrue(code.startswith("sawtivo1:"))
        self.app.deploy_vars["github_repo"].set("")
        self.root.clipboard_clear()
        self.root.clipboard_append(code)
        self.app.paste_connection_code()
        self.assertEqual(self.app.deploy_vars["github_repo"].get(), "owner/repo")
        self.assertEqual(self.app.deploy_vars["github_token"].get(), "ghp_value")

    def test_website_details_are_saved_and_the_token_is_sealed(self):
        path = os.path.join(self.folder, "deploy.json")
        with mock.patch.object(studio.deploy, "settings_path", return_value=path), \
                mock.patch.object(studio.messagebox, "askyesno", return_value=True):
            self.app.show("website")
            self.app.deploy_vars["github_repo"].set("owner/repo")
            self.app.deploy_vars["github_token"].set("ghp_secret_value")
            self.assertTrue(self.app.save_deploy_settings())
            raw = studio.read_text(path)
            loaded = studio.deploy.load_settings()
        self.assertEqual(loaded["github_repo"], "owner/repo")
        self.assertNotIn("ghp_secret_value", raw)

    def test_the_publish_worker_reports_what_it_sent(self):
        with mock.patch.object(studio.deploy, "publish_website", return_value=["website/index.html"]):
            self.app._publish_worker({}, os.path.join(self.folder, "website"))
        kind, ok, message = self.app._queue.get_nowait()
        self.assertEqual(kind, "__deploy_done__")
        self.assertTrue(ok)
        self.assertIn("Cloudflare", message)

    def test_the_publish_worker_reports_a_refusal(self):
        with mock.patch.object(studio.deploy, "publish_website",
                               side_effect=studio.deploy.DeployError("Add a GitHub token on this page first.")):
            self.app._publish_worker({}, self.folder)
        kind, ok, message = self.app._queue.get_nowait()
        self.assertFalse(ok)
        self.assertIn("GitHub token", message)

    def test_search_panel_finds_a_line_and_opens_it(self):
        self.app.show("files")
        self.app.grep_var.set("APP_VERSION")
        self.app.run_grep()
        self.assertIn("sawtivo.py", self.app.grep_list.get(0))
        self.app.grep_list.selection_set(0)
        self.app._open_grep_selected()
        self.assertTrue(self.app.editor_path.endswith("sawtivo.py"))

    def test_making_a_workspace_switches_the_panel_to_it(self):
        with mock.patch.object(studio, "create_workspace", return_value=self.folder), \
                mock.patch.object(studio.messagebox, "showinfo"):
            self.app.make_workspace()
        self.assertEqual(self.app.project, self.folder)

    def test_one_click_build_queues_three_steps(self):
        queued = []
        with mock.patch.object(self.app, "_run", side_effect=lambda argv, title: queued.append(title)), \
                mock.patch.object(studio, "find_python", return_value="python"):
            self.app.update_app()
        self.assertEqual(queued, ["Checking for mistakes"])
        self.assertEqual(len(self.app._chain), 2)
        self.assertTrue(self.app._install_after_build)


if __name__ == "__main__":
    unittest.main(verbosity=2)
