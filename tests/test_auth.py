#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The sign in that guards Sawtivo Studio."""

import os
import shutil
import tempfile
import unittest

import auth


class TestSignIn(unittest.TestCase):
    def setUp(self) -> None:
        self.home = tempfile.mkdtemp()
        self.previous = os.environ.get("APPDATA")
        os.environ["APPDATA"] = self.home

    def tearDown(self) -> None:
        if self.previous is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = self.previous
        shutil.rmtree(self.home, ignore_errors=True)

    def test_first_pair_is_the_default(self) -> None:
        self.assertTrue(auth.verify(auth.DEFAULT_USER, auth.DEFAULT_PASSWORD))
        self.assertFalse(auth.verify(auth.DEFAULT_USER, "wrong"))
        self.assertEqual(auth.current_user(), auth.DEFAULT_USER)

    def test_new_pair_needs_no_old_password(self) -> None:
        auth.save_signin("Owner", "newpass123")
        self.assertTrue(auth.verify("Owner", "newpass123"))
        self.assertFalse(auth.verify(auth.DEFAULT_USER, auth.DEFAULT_PASSWORD))
        self.assertFalse(auth.verify("Owner", "wrong"))

    def test_password_is_never_written_as_text(self) -> None:
        path = auth.save_signin("Owner", "newpass123")
        with open(path, "r", encoding="utf-8") as handle:
            saved = handle.read()
        self.assertNotIn("newpass123", saved)
        self.assertIn("hash", saved)

    def test_weak_pair_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            auth.save_signin("ab", "newpass123")
        with self.assertRaises(ValueError):
            auth.save_signin("Owner", "123")

    def test_studio_has_the_sign_in_page(self) -> None:
        import studio
        self.assertIn("signin", dict(studio.Studio.PAGE_TITLES))


def tk_available() -> bool:
    try:
        import tkinter as tk
        root = tk.Tk()
        root.destroy()
        return True
    except Exception:
        return False


@unittest.skipUnless(tk_available(), "Tk needs a screen")
class TestLoginGate(unittest.TestCase):
    def setUp(self) -> None:
        self.home = tempfile.mkdtemp()
        self.previous = os.environ.get("APPDATA")
        os.environ["APPDATA"] = self.home

    def tearDown(self) -> None:
        if self.previous is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = self.previous
        shutil.rmtree(self.home, ignore_errors=True)

    def test_wrong_pair_then_the_right_one(self) -> None:
        import tkinter as tk
        import studio
        root = tk.Tk()
        root.withdraw()
        gate = studio.LoginGate(root)
        gate.user_var.set(auth.DEFAULT_USER)
        gate.password_var.set("wrong")
        gate.submit()
        self.assertFalse(gate.allowed)
        self.assertFalse(gate.finished.get())
        gate.password_var.set(auth.DEFAULT_PASSWORD)
        gate.submit()
        self.assertTrue(gate.allowed)
        self.assertTrue(gate.finished.get())
        root.destroy()


if __name__ == "__main__":
    unittest.main()
