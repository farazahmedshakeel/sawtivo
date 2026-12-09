"""Automated checks for Sawtivo. Run with: python -m unittest discover -s tests -v"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np

import sawtivo
import installer


def read(path: str) -> str:
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


class TestAnswerStyle(unittest.TestCase):
    def test_dashes_are_removed(self):
        self.assertNotIn("\u2011", sawtivo.polish_answer("No\u2011contact delivery is standard."))
        result = sawtivo.polish_answer("Refunds take \u2014 five days. Delivery takes \u2013 three days.")
        self.assertNotIn("\u2014", result)
        self.assertNotIn("\u2013", result)

    def test_dash_beside_a_full_stop_leaves_no_double_punctuation(self):
        result = sawtivo.polish_answer("Cancelling refunds the unused portion. \u2014 The exact amount depends on the start date.")
        self.assertNotIn(".,", result)
        self.assertNotIn(" ,", result)
        self.assertEqual(
            result,
            "Cancelling refunds the unused portion. The exact amount depends on the start date.",
        )

    def test_litotes_become_positive(self):
        self.assertEqual(sawtivo.polish_answer("That is not uncommon."), "That is common.")
        self.assertEqual(sawtivo.polish_answer("The delay is not unusual."), "The delay is usual.")

    def test_filler_openers_are_stripped(self):
        result = sawtivo.polish_answer("Sure, here is the answer: Refunds take five days.")
        self.assertEqual(result, "Refunds take five days.")
        result = sawtivo.polish_answer("Based on the policy, we deliver in three days.")
        self.assertEqual(result, "We deliver in three days.")

    def test_model_text_is_never_replaced_with_a_canned_reply(self):
        # The reply comes from the model, so nothing gets swapped for a fixed sentence.
        self.assertEqual(sawtivo.polish_answer("Not found in policy."), "Not found in policy.")
        self.assertEqual(sawtivo.polish_answer("not found in the policy"), "Not found in the policy")
        self.assertFalse(hasattr(sawtivo, "NOT_FOUND_ANSWER"))

    def test_answer_is_trimmed_and_capitalised(self):
        result = sawtivo.polish_answer("  " + "word " * 200)
        self.assertLessEqual(len(result), 421)
        self.assertTrue(result[0].isupper())

    def test_empty_answer_is_empty(self):
        self.assertEqual(sawtivo.polish_answer("   "), "")

    def test_system_prompt_keeps_the_house_rules(self):
        prompt = sawtivo.SYSTEM_PROMPT
        for phrase in ("Maximum 2 short sentences", "Never use litotes", "em dashes"):
            self.assertIn(phrase, prompt)

    def test_system_prompt_answers_the_question_instead_of_a_canned_reply(self):
        prompt = sawtivo.SYSTEM_PROMPT
        # The model must generate the reply, so no canned not-found line is forced.
        self.assertNotIn("not found in policy", prompt.lower())
        self.assertNotIn("I do not have that detail here", prompt)
        self.assertIn("answer the customer's actual question in your own words", prompt)
        self.assertIn("knowledge base is the authority for company specific facts", prompt)
        self.assertIn("still answer it from general knowledge", prompt)
        self.assertIn("Never invent a specific company figure", prompt)
        self.assertIn("Never reply with a placeholder", prompt)


class TestPalette(unittest.TestCase):
    def test_both_themes_share_tokens_and_values(self):
        light, dark = sawtivo.THEMES["light"], sawtivo.THEMES["dark"]
        for token in sawtivo.THEME_TOKENS:
            self.assertIn(token, light)
            self.assertIn(token, dark)
        self.assertNotEqual(light["bg"], dark["bg"])
        self.assertEqual(light["name"], "Daylight")
        self.assertEqual(dark["name"], "Midnight")

    def test_contrast_meets_readability(self):
        for name, theme in sawtivo.THEMES.items():
            with self.subTest(theme=name):
                self.assertGreaterEqual(sawtivo.contrast_ratio(theme["text"], theme["bg"]), 7.0)
                self.assertGreaterEqual(sawtivo.contrast_ratio(theme["text_muted"], theme["bg"]), 4.5)
                self.assertGreaterEqual(sawtivo.contrast_ratio(theme["on_accent"], theme["accent"]), 4.5)
                self.assertGreaterEqual(sawtivo.contrast_ratio(theme["text"], theme["surface"]), 7.0)
                self.assertGreaterEqual(sawtivo.contrast_ratio(theme["danger"], theme["bg"]), 4.5)

    def test_mix_returns_expected_bounds(self):
        self.assertEqual(sawtivo.mix("#000000", "#FFFFFF", 0.0), "#000000")
        self.assertEqual(sawtivo.mix("#000000", "#FFFFFF", 1.0), "#FFFFFF")
        self.assertEqual(sawtivo.mix("#000000", "#FFFFFF", 0.5), "#808080")


class TestConfig(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.mkdtemp(prefix="sawtivo-cfg-")
        self.path = os.path.join(self.temp, "config.json")

    def tearDown(self):
        shutil.rmtree(self.temp, ignore_errors=True)

    def test_key_round_trip_is_encrypted(self):
        config = sawtivo.Config(self.path)
        config.api_key = "gsk_test_value_123"
        config.save()
        raw = read(self.path)
        self.assertNotIn("gsk_test_value_123", raw)
        again = sawtivo.Config(self.path)
        self.assertEqual(again.api_key, "gsk_test_value_123")

    def test_provider_keys_are_separate(self):
        config = sawtivo.Config(self.path)
        config.set_key_for("groq", "gsk_one")
        config.set_key_for("gladia", "gladia_two")
        config.save()
        again = sawtivo.Config(self.path)
        self.assertEqual(again.api_key, "gsk_one")
        self.assertEqual(again.gladia_key, "gladia_two")
        self.assertNotEqual(again.api_key, again.gladia_key)

    def test_buffer_seconds_are_clamped(self):
        config = sawtivo.Config(self.path)
        config.set("buffer_seconds", 500)
        self.assertEqual(config.buffer_seconds, sawtivo.BUFFER_SECONDS_MAX)
        config.set("buffer_seconds", 1)
        self.assertEqual(config.buffer_seconds, sawtivo.BUFFER_SECONDS_MIN)

    def test_consent_requires_all_three(self):
        config = sawtivo.Config(self.path)
        self.assertFalse(config.consent_complete())
        config.set("consent", {"privacy": True, "terms": True, "legal": True})
        self.assertTrue(config.consent_complete())
        config.set("consent", {"privacy": True, "terms": True, "legal": False})
        self.assertFalse(config.consent_complete())

    def test_damaged_file_does_not_crash(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        config = sawtivo.Config(self.path)
        self.assertEqual(config.buffer_seconds, sawtivo.BUFFER_SECONDS_DEFAULT)


class TestKnowledgeBase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.mkdtemp(prefix="sawtivo-kb-")
        self.path = os.path.join(self.temp, "knowledge_base.txt")

    def tearDown(self):
        shutil.rmtree(self.temp, ignore_errors=True)

    def test_sample_is_created_when_missing(self):
        base = sawtivo.KnowledgeBase(self.path)
        self.assertTrue(os.path.exists(self.path))
        self.assertIn("REFUNDS", base.load())

    def test_payload_is_capped(self):
        base = sawtivo.KnowledgeBase(self.path)
        base.save("a" * 5000)
        payload = base.payload(1000)
        self.assertLess(len(payload), 1100)
        self.assertIn("truncated", payload)

    def test_stats_count_lines(self):
        base = sawtivo.KnowledgeBase(self.path)
        base.save("One\n\nTwo\nThree\n")
        chars, lines = base.stats()
        self.assertEqual(lines, 3)
        self.assertEqual(chars, len("One\n\nTwo\nThree\n"))


class TestGuide(unittest.TestCase):
    def test_guide_covers_the_whole_story(self):
        titles = [section["title"] for section in sawtivo.GUIDE_SECTIONS]
        for expected in ("What Sawtivo is", "Before your first call", "During a call", "Where it works"):
            self.assertIn(expected, titles)

    def test_every_guide_section_has_content(self):
        for section in sawtivo.GUIDE_SECTIONS:
            self.assertTrue(section.get("body") or section.get("items"), section.get("title"))
            for item in section.get("items", ()):
                self.assertGreater(len(item), 20)

    def test_guide_names_the_real_shortcuts(self):
        text = json.dumps(sawtivo.GUIDE_SECTIONS)
        self.assertIn(sawtivo.humanize_hotkey("ctrl+shift+a"), text)
        self.assertIn("Ctrl + Shift + P", text)
        self.assertIn("Snapchat", text)


class TestAudioBuffer(unittest.TestCase):
    def test_resample_length(self):
        self.assertEqual(len(sawtivo._resample(np.zeros(48000, dtype=np.float32), 48000, 16000)), 16000)
        self.assertEqual(len(sawtivo._resample(np.zeros(44100, dtype=np.float32), 44100, 16000)), 16000)

    def test_buffer_never_exceeds_window(self):
        capture = sawtivo.LoopbackCapture(10)
        chunk = np.zeros(sawtivo.TARGET_RATE * 2, dtype=np.int16)
        for _ in range(8):
            capture._push(chunk)
        self.assertLessEqual(capture.seconds_buffered, 10.0)
        self.assertAlmostEqual(capture.seconds_buffered, 10.0, delta=0.05)
        self.assertEqual(capture.memory_bytes, 10 * sawtivo.TARGET_RATE * 2)

    def test_wav_is_built_in_memory_only(self):
        capture = sawtivo.LoopbackCapture(5)
        capture._push((np.sin(np.arange(sawtivo.TARGET_RATE * 2) / 20) * 8000).astype(np.int16))
        before = set(os.listdir(os.environ.get("TEMP", ".")))
        data, seconds = capture.wav_bytes()
        after = set(os.listdir(os.environ.get("TEMP", ".")))
        self.assertEqual(before, after)
        self.assertAlmostEqual(seconds, 2.0, delta=0.01)
        with wave.open(io.BytesIO(data), "rb") as handle:
            self.assertEqual(handle.getnchannels(), 1)
            self.assertEqual(handle.getsampwidth(), 2)
            self.assertEqual(handle.getframerate(), sawtivo.TARGET_RATE)

    def test_empty_buffer_raises(self):
        capture = sawtivo.LoopbackCapture(5)
        with self.assertRaises(sawtivo.BufferEmpty):
            capture.snapshot()

    def test_capture_follows_the_default_output_endpoint(self):
        """Whatever Windows plays through the speakers is what gets heard."""
        default = {"index": 7, "name": "Speakers (Realtek(R) Audio) [Loopback]", "defaultSampleRate": 48000.0}
        other = {"index": 9, "name": "Headphones [Loopback]", "defaultSampleRate": 44100.0}

        class Fake:
            def get_default_wasapi_loopback(self_inner):
                return default

            def get_loopback_device_info_generator(self_inner):
                yield other

        capture = sawtivo.LoopbackCapture(35)
        capture._audio = Fake()
        # No device chosen means follow the default output, so any app that plays
        # sound (a browser video, a chat call, a CRM softphone) is captured.
        self.assertIs(capture._pick_device(""), default)
        # A named device is still honoured when the reader picked one.
        self.assertIs(capture._pick_device("Headphones [Loopback]"), other)
        self.assertIs(capture._pick_device("missing device"), default)

    def test_capture_falls_back_to_any_loopback(self):
        only = {"index": 3, "name": "Line out [Loopback]", "defaultSampleRate": 48000.0}

        class Fake:
            def get_default_wasapi_loopback(self_inner):
                raise OSError("no default endpoint")

            def get_loopback_device_info_generator(self_inner):
                yield only

        capture = sawtivo.LoopbackCapture(35)
        capture._audio = Fake()
        self.assertIs(capture._pick_device(""), only)

    def test_source_never_mentions_audio_files(self):
        source = read(os.path.join(ROOT, "sawtivo.py"))
        self.assertNotIn("tempfile", source)
        self.assertNotIn("NamedTemporaryFile", source)
        for match in re.finditer(r"wave\.open\(([^\n]+)", source):
            self.assertIn("buffer", match.group(1).lower(), match.group(1))


class TestHotkeys(unittest.TestCase):
    def test_conversion(self):
        self.assertEqual(sawtivo.to_pynput_hotkey("ctrl+shift+a"), "<ctrl>+<shift>+a")
        self.assertEqual(sawtivo.to_pynput_hotkey("ctrl+space"), "<ctrl>+<space>")
        self.assertEqual(sawtivo.to_pynput_hotkey("alt+f4"), "<alt>+<f4>")

    def test_invalid_combinations(self):
        with self.assertRaises(ValueError):
            sawtivo.to_pynput_hotkey("a")
        with self.assertRaises(ValueError):
            sawtivo.to_pynput_hotkey("ctrl")

    def test_humanize(self):
        self.assertEqual(sawtivo.humanize_hotkey("ctrl+shift+a"), "Ctrl + Shift + A")


class TestGroqErrors(unittest.TestCase):
    class FakeResponse:
        def __init__(self, status, payload):
            self.status_code = status
            self._payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

    def test_error_messages(self):
        cases = {
            401: "API key was rejected",
            429: "Rate limit",
            404: "not available",
            413: "too large",
            500: "server error",
        }
        for status, expected in cases.items():
            response = self.FakeResponse(status, {"error": {"message": "detail", "code": "x"}})
            error = sawtivo.GroqClient._error_for(response)
            self.assertIn(expected, error.message + " " + error.hint, status)

    def test_missing_key_is_friendly(self):
        client = sawtivo.GroqClient("")
        with self.assertRaises(sawtivo.SawtivoError) as context:
            client.list_models()
        self.assertIn("Settings", context.exception.hint + context.exception.message)


class TestAnswerRequest(unittest.TestCase):
    class FakeResponse:
        status_code = 200
        text = "{}"

        def json(self):
            return {"choices": [{"message": {"content": "Returns take 5 days."}}], "model": "test-model"}

    def test_tone_reaches_the_system_prompt_without_a_config_object(self):
        """The client is built with a key, not a Config, so the tone must be passed in."""
        sent = {}
        client = sawtivo.GroqClient("key")

        def fake_request(method, url, **kwargs):
            sent["body"] = kwargs.get("json")
            return self.FakeResponse()

        client.session.request = fake_request
        answer, model, _seconds = client.answer("how long?", "Returns take 5 days.", tone="short")
        self.assertEqual(answer, "Returns take 5 days.")
        self.assertEqual(model, sawtivo.DEFAULT_LLM_MODEL)
        system = sent["body"]["messages"][0]
        self.assertEqual(system["role"], "system")
        self.assertEqual(system["content"], sawtivo.prompt_for_tone("short"))


class TestLegalDocuments(unittest.TestCase):
    def test_app_and_installer_match(self):
        for title, text in sawtivo.LEGAL_DOCS:
            installer_text = dict(installer.LEGAL_DOCS)[title]
            self.assertEqual(text, installer_text, title)
        self.assertEqual(sawtivo.LICENSE_TEXT, installer.LICENSE_TEXT)

    def test_exported_files_match(self):
        for name, text in (
            ("PRIVACY_POLICY.txt", sawtivo.PRIVACY_POLICY),
            ("TERMS_OF_SERVICE.txt", sawtivo.TERMS_OF_SERVICE),
            ("LEGAL_NOTICES.txt", sawtivo.LEGAL_NOTICES),
            ("LICENSE.txt", sawtivo.LICENSE_TEXT),
        ):
            path = os.path.join(ROOT, name)
            self.assertTrue(os.path.exists(path), name)
            self.assertEqual(read(path).strip(), text.strip(), name)

    def test_documents_are_clean_copy(self):
        for name in ("README.md", "PRIVACY_POLICY.txt", "TERMS_OF_SERVICE.txt", "LEGAL_NOTICES.txt", "LICENSE.txt"):
            body = read(os.path.join(ROOT, name))
            self.assertNotIn("\u2014", body, name)
            self.assertNotIn("\u2013", body, name)
            for phrase in ("not uncommon", "not unusual", "no small"):
                self.assertNotIn(phrase, body.lower(), name)

    def test_documents_name_the_owner(self):
        for text in (sawtivo.PRIVACY_POLICY, sawtivo.TERMS_OF_SERVICE, sawtivo.LEGAL_NOTICES, sawtivo.LICENSE_TEXT):
            self.assertIn("Faraz Ahmed Shakeel", text)
        self.assertIn("Faraz Ahmed Shakeel", sawtivo.APP_OWNER)


class TestInstaller(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.mkdtemp(prefix="sawtivo-inst-")
        self.target = os.path.join(self.temp, "Sawtivo")
        os.makedirs(self.target, exist_ok=True)
        self.payload = os.path.join(self.temp, "Fake.exe")
        with open(self.payload, "wb") as handle:
            handle.write(b"MZ fake payload for the installer test")
        self.data = os.path.join(self.temp, "data")
        os.environ["SAWTIVO_TEST_DATA"] = self.data
        self.events = []

    def tearDown(self):
        os.environ.pop("SAWTIVO_TEST_DATA", None)
        shutil.rmtree(self.temp, ignore_errors=True)

    def test_rehearsal_install_leaves_no_shortcuts(self):
        """A test install must not point the real desktop at a folder it deletes."""
        calls = []
        original = installer.create_shortcut
        installer.create_shortcut = lambda *a, **k: (calls.append(a), (True, ""))[1]
        try:
            result = installer.install_worker({
                "target": self.target,
                "payload_kind": "exe",
                "payload_path": self.payload,
                "consent": {"privacy": True, "terms": True, "legal": True},
                "desktop_shortcut": True,
                "start_menu_shortcut": True,
                "startup": False,
                "launch": True,
                "skip_system": True,
            }, lambda kind, payload: None)
        finally:
            installer.create_shortcut = original
        self.assertTrue(result["ok"], result.get("errors"))
        self.assertEqual(calls, [])

    def test_install_copies_everything_and_reports(self):
        result = installer.install_worker({
            "target": self.target,
            "payload_kind": "exe",
            "payload_path": self.payload,
            "consent": {"privacy": True, "terms": True, "legal": True},
            "desktop_shortcut": False,
            "start_menu_shortcut": False,
            "startup": False,
            "launch": False,
            "skip_system": True,
        }, lambda kind, payload: self.events.append((kind, payload)))
        self.assertTrue(result["ok"], result.get("errors"))
        for name in ("Sawtivo.exe", "PRIVACY_POLICY.txt", "TERMS_OF_SERVICE.txt", "LEGAL_NOTICES.txt",
                     "LICENSE.txt", "knowledge_base.txt", "Uninstall.bat", "install_manifest.json"):
            self.assertTrue(os.path.exists(os.path.join(self.target, name)), name)
        manifest = json.loads(read(os.path.join(self.target, "install_manifest.json")))
        self.assertEqual(manifest["owner"], "Faraz Ahmed Shakeel")
        self.assertEqual(manifest["version"], installer.APP_VERSION)
        uninstaller = read(os.path.join(self.target, "Uninstall.bat"))
        self.assertIn("reg delete", uninstaller)
        self.assertIn(self.target, uninstaller)
        consent_path = os.path.join(self.data, "install_consent.json")
        consent = json.loads(read(consent_path))
        self.assertTrue(consent["privacy"] and consent["terms"] and consent["legal"])
        self.assertEqual(consent["owner"], "Faraz Ahmed Shakeel")
        self.assertTrue(any(kind == "done" for kind, _payload in self.events))

    def test_knowledge_base_is_preserved_on_upgrade(self):
        custom = os.path.join(self.target, "knowledge_base.txt")
        with open(custom, "w", encoding="utf-8") as handle:
            handle.write("MY OWN POLICY")
        installer.install_worker({
            "target": self.target, "payload_kind": "exe", "payload_path": self.payload,
            "consent": {"privacy": True, "terms": True, "legal": True},
            "desktop_shortcut": False, "start_menu_shortcut": False, "startup": False,
            "launch": False, "skip_system": True,
        }, lambda *_args: None)
        self.assertEqual(read(custom).strip(), "MY OWN POLICY")

    def test_missing_payload_fails_with_a_clear_message(self):
        original = installer.run_payload_build
        installer.run_payload_build = lambda report: (False, "no build tools available")
        try:
            result = installer.install_worker({
            "target": self.target, "payload_kind": "missing", "payload_path": "",
            "consent": {"privacy": True, "terms": True, "legal": True},
            "desktop_shortcut": False, "start_menu_shortcut": False, "startup": False,
                "launch": False, "skip_system": True,
            }, lambda *_args: None)
        finally:
            installer.run_payload_build = original
        self.assertFalse(result["ok"])
        self.assertTrue(result["errors"])
        self.assertIn("Could not build", result["errors"][0])

    def test_consent_documents_are_all_shown(self):
        titles = [title for title, _text in installer.LEGAL_DOCS]
        self.assertEqual(titles, ["Privacy Policy", "Terms of Service", "Legal Notices"])


class TestPackaging(unittest.TestCase):
    def test_icon_exists(self):
        self.assertTrue(os.path.exists(os.path.join(ROOT, "assets", "sawtivo.ico")))

    def test_requirements_are_pinned(self):
        for name in ("requirements.txt", "requirements-build.txt"):
            for line in read(os.path.join(ROOT, name)).splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    self.assertRegex(line, r"^[A-Za-z0-9_.-]+==[0-9][^\s]*$", line)

    def test_single_file_app(self):
        source = read(os.path.join(ROOT, "sawtivo.py"))
        self.assertIn("def main(", source)
        self.assertIn('if __name__ == "__main__"', source)
        self.assertIn("SYSTEM_PROMPT", source)


class TestReplyExtras(unittest.TestCase):
    def test_speech_script_escapes_apostrophes(self):
        script = sawtivo.speech_script("It's ready, the customer's order is out.")
        self.assertIn("System.Speech", script)
        self.assertIn("It''s ready", script)
        self.assertNotIn("It's ready", script)

    def test_speech_script_keeps_rate_in_range(self):
        self.assertIn("$s.Rate = 5;", sawtivo.speech_script("hello", rate=99))
        self.assertIn("$s.Rate = -5;", sawtivo.speech_script("hello", rate=-99))

    def test_reply_export_keeps_reply_and_transcript(self):
        block = sawtivo.reply_export(
            "Refund takes 5 days.", "Will I get a refund?", "openai/gpt-oss-120b", 1.234,
            "2026-12-07T10:00:00+00:00",
        )
        self.assertTrue(block.startswith("Sawtivo reply"))
        self.assertIn("Refund takes 5 days.", block)
        self.assertIn("Will I get a refund?", block)
        self.assertIn("openai/gpt-oss-120b", block)
        self.assertIn("1.2s", block)
        self.assertTrue(block.endswith("\n"))

    def test_reply_export_without_transcript_skips_that_section(self):
        block = sawtivo.reply_export("Hello there.")
        self.assertNotIn("What it heard", block)
        self.assertIn("Hello there.", block)

    def test_speech_reader_ignores_empty_text(self):
        self.assertFalse(sawtivo.SpeechReader().speak("   "))

    def test_speech_reader_stops_the_running_voice(self):
        class FakeProcess:
            def __init__(self):
                self.terminated = False

            def poll(self):
                return None

            def terminate(self):
                self.terminated = True

        reader = sawtivo.SpeechReader()
        fake = FakeProcess()
        reader._process = fake
        self.assertTrue(reader.speaking)
        reader.stop()
        self.assertTrue(fake.terminated)
        self.assertFalse(reader.speaking)

    def test_auto_read_setting_defaults_to_off(self):
        self.assertIn("auto_read", sawtivo.DEFAULT_CONFIG)
        self.assertFalse(sawtivo.DEFAULT_CONFIG["auto_read"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
