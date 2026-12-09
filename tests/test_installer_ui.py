"""Checks on the setup window itself, so its buttons stay visible and usable."""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import installer


def tk_available() -> bool:
    try:
        import tkinter

        root = tkinter.Tk()
        root.destroy()
        return True
    except Exception:
        return False


@unittest.skipUnless(tk_available(), "a display is needed to build the setup window")
class TestInstallerLayout(unittest.TestCase):
    def _window(self, page: str, size: str = "760x600"):
        window = installer.InstallerWindow(start_page=page)
        window.root.geometry(size)
        window.root.update_idletasks()
        window.root.update()
        return window

    def test_buttons_have_a_usable_width(self):
        window = self._window("welcome")
        try:
            for button in window.buttons:
                self.assertGreater(button.winfo_width(), 20, f"button {getattr(button, 'text', '')!r} is too narrow")
                self.assertGreater(button.winfo_height(), 20)
        finally:
            window.root.destroy()

    def test_continue_and_install_buttons_are_inside_the_window(self):
        for page, expected in (("welcome", "Continue"), ("install", "Install Sawtivo")):
            window = self._window(page)
            try:
                labels = [button.text for button in window.buttons]
                self.assertIn(expected, labels)
                button = next(b for b in window.buttons if b.text == expected)
                root = window.root
                bottom = (button.winfo_rooty() - root.winfo_rooty()) + button.winfo_height()
                right = (button.winfo_rootx() - root.winfo_rootx()) + button.winfo_width()
                self.assertLessEqual(bottom, root.winfo_height(), f"{expected} is cut off at the bottom")
                self.assertLessEqual(right, root.winfo_width(), f"{expected} is cut off on the right")
            finally:
                window.root.destroy()

    def test_button_width_follows_its_label(self):
        window = self._window("welcome")
        try:
            button = next(b for b in window.buttons if b.text == "Continue")
            narrow = button.winfo_width()
            button.set_text("Continue with the installation of Sawtivo")
            window.root.update_idletasks()
            self.assertGreater(button.winfo_width(), narrow)
        finally:
            window.root.destroy()

    def test_every_page_has_a_way_forward(self):
        pairs = {
            "welcome": "Continue",
            "agreements": "Tick all three documents to continue",
            "install": "Install Sawtivo",
        }
        for page, label in pairs.items():
            window = self._window(page)
            try:
                labels = [button.text for button in window.buttons]
                self.assertTrue(
                    any(label in item or item in ("Continue", "Back") for item in labels),
                    f"{page} page has no forward button: {labels}",
                )
                self.assertIn(label, labels, f"{page} page is missing {label!r}: {labels}")
            finally:
                window.root.destroy()


def find_widgets(widget, kind):
    found = []
    for child in widget.winfo_children():
        if isinstance(child, kind):
            found.append(child)
        found.extend(find_widgets(child, kind))
    return found


@unittest.skipUnless(tk_available(), "a display is needed to build the setup window")
class TestAgreementsPage(unittest.TestCase):
    def setUp(self):
        self.window = installer.InstallerWindow(start_page="agreements")
        self.window.root.geometry("760x600")
        self.window.root.update_idletasks()
        self.window.root.update()
        self.root = self.window.root

    def tearDown(self):
        self.root.destroy()

    def test_all_three_checkmarks_are_inside_the_window(self):
        for key in ("privacy", "terms", "legal"):
            row = self.window.checks[key]
            self.assertTrue(row.frame.winfo_ismapped(), f"{key} row is not shown")
            bottom = (row.frame.winfo_rooty() - self.root.winfo_rooty()) + row.frame.winfo_height()
            self.assertLessEqual(bottom, self.root.winfo_height(), f"{key} row is cut off at the bottom")

    def test_ticking_all_three_enables_the_accept_button(self):
        for key in ("privacy", "terms", "legal"):
            self.window.checks[key].toggle()
        button = self.window._accept_button
        self.assertIn("I accept", button.text)
        self.assertTrue(button._enabled)

    def test_document_preview_scrolls_with_the_wheel(self):
        views = find_widgets(self.window.body, installer.tk.Text)
        self.assertTrue(views, "the document preview is missing")
        bound = [view for view in views if view.bind("<MouseWheel>")]
        self.assertTrue(bound, "the document preview does not listen to the mouse wheel")


class TestUpgradeWhileRunning(unittest.TestCase):
    def test_wait_for_unlock_accepts_a_free_file(self):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "Sawtivo.exe")
            with open(path, "wb") as handle:
                handle.write(b"exe")
            self.assertTrue(installer.wait_for_unlock(path, seconds=1))
            self.assertTrue(installer.wait_for_unlock(os.path.join(folder, "missing.exe"), seconds=1))

    def test_running_app_pids_is_a_list(self):
        pids = installer.running_app_pids("definitely-not-running.exe")
        self.assertIsInstance(pids, list)
        self.assertEqual(pids, [])

    def test_install_steps_include_closing_the_running_app(self):
        with open(os.path.join(ROOT, "installer.py"), encoding="utf-8") as handle:
            source = handle.read()
        self.assertIn('step("close"', source)
        self.assertIn("def close_running_app", source)
        self.assertIn("def wait_for_unlock", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
