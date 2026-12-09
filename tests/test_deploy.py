"""Checks for the GitHub and Cloudflare helpers that publish the website."""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import deploy


SETTINGS = {
    "github_repo": "owner/repo",
    "github_branch": "main",
    "github_token": "ghp_test_token",
    "site_path": "website",
    "site_url": "https://sawtivo.pages.dev",
    "cloudflare_zone": "zone123",
    "cloudflare_token": "cf_test_token",
}


import json


class TestRepoParsing(unittest.TestCase):
    def test_plain_owner_and_name(self):
        self.assertEqual(deploy.parse_repo("owner/repo"), ("owner", "repo"))

    def test_a_github_address_is_accepted(self):
        self.assertEqual(deploy.parse_repo("https://github.com/owner/repo"), ("owner", "repo"))
        self.assertEqual(deploy.parse_repo("https://github.com/owner/repo.git"), ("owner", "repo"))
        self.assertEqual(deploy.parse_repo("git@github.com:owner/repo.git"), ("owner", "repo"))

    def test_a_missing_repository_says_what_to_do(self):
        with self.assertRaises(deploy.DeployError) as caught:
            deploy.parse_repo("")
        self.assertIn("owner/name", str(caught.exception))


class TestSettings(unittest.TestCase):
    def test_tokens_are_sealed_on_disk(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "deploy.json")
            deploy.save_settings(dict(SETTINGS), path)
            raw = open(path, encoding="utf-8").read()
            self.assertNotIn("ghp_test_token", raw)
            self.assertNotIn("cf_test_token", raw)
            data = json.loads(raw)
            self.assertTrue(data["github_token"].startswith("dpapi:"))
            self.assertEqual(data["github_repo"], "owner/repo")

    def test_reading_gives_the_tokens_back(self):
        if os.name != "nt":
            self.skipTest("the Windows protection API is needed")
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "deploy.json")
            deploy.save_settings(dict(SETTINGS), path)
            loaded = deploy.load_settings(path)
            self.assertEqual(loaded["github_token"], "ghp_test_token")
            self.assertEqual(loaded["cloudflare_token"], "cf_test_token")

    def test_missing_file_gives_empty_values(self):
        with tempfile.TemporaryDirectory() as folder:
            loaded = deploy.load_settings(os.path.join(folder, "absent.json"))
        self.assertEqual(loaded["github_repo"], "")
        self.assertEqual(loaded["github_token"], "")

    def test_an_empty_token_stays_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "deploy.json")
            deploy.save_settings({"github_repo": "owner/repo", "github_token": ""}, path)
            data = json.loads(open(path, encoding="utf-8").read())
        self.assertEqual(data["github_token"], "")


class TestConnectionCode(unittest.TestCase):
    def test_one_code_carries_everything_and_comes_back(self):
        code = deploy.connection_code(dict(SETTINGS))
        self.assertTrue(code.startswith("sawtivo1:"))
        self.assertNotIn("\n", code)
        back = deploy.read_connection(code)
        for key in deploy.SETTING_KEYS:
            self.assertEqual(back[key], SETTINGS[key], key)

    def test_whitespace_around_the_code_is_ignored(self):
        code = deploy.connection_code(dict(SETTINGS))
        self.assertEqual(deploy.read_connection("  " + code + "\n")["github_repo"], "owner/repo")

    def test_foreign_text_is_refused(self):
        with self.assertRaises(deploy.DeployError) as caught:
            deploy.read_connection("just some words")
        self.assertIn("not a Sawtivo connection code", str(caught.exception))

    def test_a_damaged_code_is_refused(self):
        with self.assertRaises(deploy.DeployError):
            deploy.read_connection("sawtivo1:%%%notbase64%%%")


class TestPublishing(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        for name, text in (("index.html", "<html></html>"), ("styles.css", "body{}"),
                           ("README.md", "# notes")):
            with open(os.path.join(self.folder, name), "w", encoding="utf-8") as handle:
                handle.write(text)
        os.makedirs(os.path.join(self.folder, "assets"))
        with open(os.path.join(self.folder, "assets", "mark.png"), "wb") as handle:
            handle.write(b"\x89PNG")

    def test_every_site_file_is_committed_under_the_folder(self):
        calls = []

        def fake(method, url, token, payload=None, extra_headers=None, timeout=40):
            calls.append((method, url, token, payload, extra_headers))
            if method == "GET":
                return {}
            return {"commit": {"html_url": "https://github.com/owner/repo/commit/abc"}}

        with mock.patch.object(deploy, "_request", side_effect=fake):
            sent = deploy.publish_website(dict(SETTINGS), self.folder)

        self.assertIn("website/index.html", sent)
        self.assertIn("website/assets/mark.png", sent)
        self.assertNotIn("website/README.md", sent)
        puts = [call for call in calls if call[0] == "PUT"]
        self.assertEqual(len(puts), 3)
        self.assertTrue(all(call[2] == "ghp_test_token" for call in puts))
        body = puts[0][3]
        self.assertEqual(body["branch"], "main")
        self.assertTrue(body["message"].startswith("Update "))

    def test_publishing_without_a_token_says_what_is_missing(self):
        with self.assertRaises(deploy.DeployError) as caught:
            deploy.publish_website({"github_repo": "owner/repo"}, self.folder)
        self.assertIn("GitHub token", str(caught.exception))

    def test_publishing_from_a_missing_folder_is_refused(self):
        with self.assertRaises(deploy.DeployError):
            deploy.publish_website(dict(SETTINGS), os.path.join(self.folder, "absent"))

    def test_a_rejected_commit_reports_the_status_without_the_token(self):
        import urllib.error

        def fake(*_args, **_kwargs):
            raise deploy.DeployError("PUT https://api.github.com/repos/owner/repo/contents/x returned 401. Bad credentials")

        with mock.patch.object(deploy, "_request", side_effect=fake):
            with self.assertRaises(deploy.DeployError) as caught:
                deploy.publish_website(dict(SETTINGS), self.folder)
        self.assertNotIn("ghp_test_token", str(caught.exception))


class TestCloudflare(unittest.TestCase):
    def test_the_cache_clear_uses_the_zone_and_the_token(self):
        seen = {}

        def fake(method, url, token, payload=None, extra_headers=None, timeout=40):
            seen.update({"method": method, "url": url, "token": token, "payload": payload})
            return {"success": True}

        with mock.patch.object(deploy, "_request", side_effect=fake):
            message = deploy.purge_cloudflare(dict(SETTINGS))
        self.assertIn("zone123", seen["url"])
        self.assertTrue(seen["url"].endswith("/purge_cache"))
        self.assertEqual(seen["payload"], {"purge_everything": True})
        self.assertEqual(seen["token"], "cf_test_token")
        self.assertIn("cleared", message.lower())

    def test_a_missing_zone_is_refused(self):
        with self.assertRaises(deploy.DeployError) as caught:
            deploy.purge_cloudflare({"cloudflare_token": "cf_test_token"})
        self.assertIn("zone", str(caught.exception).lower())

    def test_a_refused_clear_is_reported(self):
        with mock.patch.object(deploy, "_request", return_value={"success": False}):
            with self.assertRaises(deploy.DeployError):
                deploy.purge_cloudflare(dict(SETTINGS))


class FakeResponse:
    def __init__(self, payload: bytes):
        self.payload = payload

    def read(self):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class TestLiveSite(unittest.TestCase):
    def test_the_live_words_are_read_from_the_site(self):
        payload = json.dumps({"hero": {"title": "Live heading"}, "release": {"version": "2.0"}}).encode()
        with mock.patch.object(deploy.urllib.request, "urlopen", return_value=FakeResponse(payload)) as opened:
            data = deploy.fetch_live_content({"site_url": "https://site.pages.dev"})
        self.assertEqual(data["hero"]["title"], "Live heading")
        asked = opened.call_args[0][0].full_url
        self.assertIn("https://site.pages.dev/content.json", asked)
        self.assertIn("v=", asked)

    def test_a_missing_address_says_what_to_do(self):
        with self.assertRaises(deploy.DeployError) as caught:
            deploy.fetch_live_content({"site_url": ""})
        self.assertIn("live site", str(caught.exception).lower())

    def test_a_missing_page_is_reported(self):
        import urllib.error
        error = urllib.error.HTTPError("https://x/content.json", 404, "Not Found", {}, None)
        with mock.patch.object(deploy.urllib.request, "urlopen", side_effect=error):
            with self.assertRaises(deploy.DeployError) as caught:
                deploy.fetch_live_content({"site_url": "https://x"})
        self.assertIn("404", str(caught.exception))

    def test_a_page_that_is_not_the_content_file_is_refused(self):
        with mock.patch.object(deploy.urllib.request, "urlopen",
                               return_value=FakeResponse(b"<html>hello</html>")):
            with self.assertRaises(deploy.DeployError):
                deploy.fetch_live_content({"site_url": "https://x"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
