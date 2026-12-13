#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Sawtivo
===========
A live call assistant for Windows that listens to the speaker (never your microphone),
keeps the last 35 seconds in RAM only, and answers on demand with one keypress.

Owner and author: Faraz Ahmed Shakeel
Copyright (c) 2026 Faraz Ahmed Shakeel. All rights reserved.
Coded and developed by Faraz Ahmed Shakeel. Do not claim work that is not yours.

Design notes
------------
* Audio lives in a fixed size circular buffer inside this process. No audio is ever
  written to a file, a temp folder, or a cache directory. The only disk writes in the
  whole application are the settings file, the knowledge base, and the log of
  consent decisions.
* Nothing touches the network until you press the hotkey or the button.
* The interface is drawn from a theme token set. Every widget reads its colors from
  exactly one palette, so light and dark modes can never blend.
"""

from __future__ import annotations

import base64
import ctypes
import io
import json
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
import traceback
import wave
from collections import deque
from ctypes import wintypes
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

import tkinter as tk
from tkinter import filedialog
from brand import draw_mark

import numpy as np
import requests

APP_NAME = "Sawtivo"
APP_TAGLINE = "Live call assistant"
APP_VERSION = "1.0.0"
APP_OWNER = "Faraz Ahmed Shakeel"
APP_CREDIT = "Coded and developed by Faraz Ahmed Shakeel. Do not claim work that is not yours."
APP_COPYRIGHT = "Copyright (c) 2026 Faraz Ahmed Shakeel"
APP_LICENSE = "Sawtivo Personal Use License, version 1.0"
APP_ID = "Sawtivo.CallAssistant"
PROJECT_SLUG = "Sawtivo"

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_STT_MODEL = "whisper-large-v3-turbo"
DEFAULT_LLM_MODEL = "llama-3.3-70b-versatile"
# Groq moved llama-3.3-70b-versatile to enterprise plans in August 2026. When a key
# cannot reach the requested model we transparently retry with the open replacements.
FALLBACK_LLM_MODELS: Tuple[str, ...] = ("openai/gpt-oss-120b", "openai/gpt-oss-20b")
TARGET_RATE = 16000
BUFFER_SECONDS_DEFAULT = 35
BUFFER_SECONDS_MIN = 10
BUFFER_SECONDS_MAX = 60
MIN_SNAPSHOT_SECONDS = 0.8
KB_MAX_CHARS_DEFAULT = 12000

# Reply style. The base prompt stays fixed; the tone line only changes length.
TONE_LINES: Dict[str, str] = {
    "short": "Reply style: one short sentence, no bullets. It will be read aloud mid call.",
    "balanced": "Reply style: at most two short sentences, or three brief bullets.",
    "detailed": "Reply style: up to three short sentences, or four brief bullets, ending with one concrete next step.",
}
TONE_LABELS: Dict[str, str] = {"short": "Short", "balanced": "Balanced", "detailed": "Detailed"}

SYSTEM_PROMPT = (
    "You are a live customer service call assistant. You hear what the customer says and "
    "draft the reply the agent reads out loud. Every reply is generated for this exact "
    "question, so answer the customer's actual question in your own words.\n"
    "HOW TO ANSWER:\n"
    "- The company knowledge base is the authority for company specific facts: prices, "
    "policies, delivery times, refund windows, warranty, stock, and account rules. When it "
    "covers the question, use those facts exactly as written.\n"
    "- When the knowledge base does not cover the question, still answer it from general "
    "knowledge the way an experienced agent would: explain how it works, what usually "
    "happens, or the next step the customer should take.\n"
    "- Always give the customer something usable. Never reply with a placeholder, never say "
    "you have no information, and never refuse the question.\n"
    "- Never invent a specific company figure you were not given: no price, date, order "
    "number, discount, stock level, or promise. Give the guidance you can support, then say "
    "the exact detail will be confirmed.\n"
    "- When a question asks about something outside what the knowledge base lists, such as "
    "delivery to another country or another payment method, answer with the nearest fact you "
    "do have and add that the exact case will be checked.\n"
    "- If the question is vague, answer the most likely intent and offer the next step.\n"
    "STYLE:\n"
    "- Maximum 2 short sentences or 3 brief bullet points. Use simple, everyday words so "
    "the reply is easy to read aloud on a call.\n"
    "- State facts positively and directly. Never use litotes or double negatives (say "
    "'common' instead of 'not uncommon').\n"
    "- Never use em dashes (\u2014) or en dashes (\u2013). Use only periods, commas, or "
    "standard hyphens (-) for compound words.\n"
    "- Output ONLY the reply text. No greetings, intros, outros, or filler phrases "
    "(never say 'Sure,' 'Here is the answer,' or 'Based on the policy')."
)

def prompt_for_tone(tone: str) -> str:
    """The house rules plus the length line for the chosen reply style."""
    choice = str(tone or "balanced").lower()
    return SYSTEM_PROMPT + "\n" + TONE_LINES.get(choice, TONE_LINES["balanced"])


STT_PROMPT_HINT = (
    "Customer service phone call. The customer asks about orders, billing, refunds, "
    "delivery, warranty, accounts, cancellations, and pricing."
)

SAMPLE_KNOWLEDGE_BASE = """Sawtivo sample knowledge base
Replace this text with your company policies. One topic per paragraph keeps answers sharp.

REFUNDS
Refunds are issued to the original payment method within 5 business days of approval.
Customers can request a refund within 30 days of delivery when the item is unopened or faulty.
Digital licences are refundable within 14 days if the licence key was never activated.

DELIVERY
Standard delivery arrives in 3 to 5 business days. Express delivery arrives in 1 to 2 business days.
Delivery to remote areas can add one extra business day.
We deliver to every country in the European Union and to the United Kingdom.

WARRANTY
Every hardware product includes a 12 month limited warranty covering manufacturing faults.
The warranty replaces faulty units. Accidental damage is covered by the Care plan.

BILLING
Invoices are emailed on the first day of each month and are also available in the account portal.
We accept Visa, Mastercard, PayPal, and bank transfer.
A failed payment is retried automatically after 3 days.

ACCOUNTS
Password resets arrive by email within 2 minutes. Check the spam folder if the email is missing.
Support can merge duplicate accounts once both email addresses are verified.

CANCELLATION
Monthly plans can be cancelled at any time from the account portal.
Annual plans can be cancelled at any time, and the remaining months are refunded on a pro rata basis.

SUPPORT HOURS
The support team answers calls Monday to Friday, 8am to 8pm local time.
"""


# ----------------------------------------------------------------------------
# Legal documents. These are embedded so the app is self contained when frozen.
# ----------------------------------------------------------------------------

PRIVACY_POLICY = """SAWTIVO PRIVACY POLICY
Version 1.0. Effective 1 December 2026.
Owner: Faraz Ahmed Shakeel

1. AUDIO IS NEVER STORED
Sawtivo captures speaker audio in memory only. The last 35 seconds live in a circular
buffer inside the running program. The buffer is overwritten continuously, and it is
destroyed the moment the program closes. Sawtivo does not create audio files, does not
use temporary audio files, and does not keep recordings of any call.

2. WHEN DATA LEAVES THIS COMPUTER
No network request is made while Sawtivo listens. When you press Get Answer or the
hotkey, the current in-memory buffer is converted to a WAV stream in memory and sent to
Groq for transcription, and the transcript plus your knowledge base is sent to Groq for an
answer. Nothing else is transmitted. The audio buffer is never sent anywhere else.

3. WHAT IS STORED ON DISK
Settings file: the API key (encrypted with Windows DPAPI), model names, window position,
theme, and your layout preferences.
Knowledge base: the text file you edit, stored in your own user profile.
Consent record: which documents you accepted and when.
Sawtivo does not store transcripts or answers.

4. THE API KEY
Your Groq API key is encrypted with Windows Data Protection API, which binds it to your
Windows account. Another Windows account cannot read it. You can replace or clear the key
at any time in Settings, Connection.

5. THIRD PARTY PROCESSING
Audio and text sent to Groq is handled under the Groq privacy policy and terms. Sawtivo
has no servers of its own and receives no copy of your audio, transcript, or answers.

6. YOUR CONTROLS
Stop listening: close Sawtivo, or press the pause control in the header.
Delete data: Settings, About, Delete local data. This removes the settings file and the
knowledge base from your user profile.
Change the endpoint: Settings, Connection accepts any OpenAI compatible endpoint.

7. CHILDREN
Sawtivo is a business tool and is not directed at children under 13.

8. CONTACT
Questions about this policy can be sent to the owner named above.

9. CHANGES
If this policy changes, the version number and the effective date change with it.
"""

TERMS_OF_SERVICE = """SAWTIVO TERMS OF SERVICE
Version 1.0. Effective 1 December 2026.
Owner: Faraz Ahmed Shakeel

1. ACCEPTANCE
By installing or using Sawtivo you agree to these terms and to the Privacy Policy. If
you do not agree, do not install the software.

2. WHAT SAWTIVO IS
Sawtivo is a desktop assistant that listens to speaker output on your computer and
drafts suggested answers from a knowledge base that you supply. Answers are suggestions,
and they can be wrong. You stay responsible for everything you say to a customer.

3. LAWFUL USE AND CALL RECORDING LAW
You must comply with the call recording and monitoring laws that apply to you and to the
person on the other end of the call. In many places all parties must consent to a call
being recorded or transcribed. Sawtivo keeps no recordings, and you are responsible
for how you use the suggestions it produces.

4. ACCOUNTS AND API KEYS
Sawtivo uses a Groq API key that you provide. You are responsible for that account,
for its usage limits, and for any charges that apply. Keep the key private.

5. KNOWLEDGE BASE ACCURACY
Your knowledge base is the authority for company facts such as prices, policies, and
delivery times, and answers use those facts when they apply. Other questions are
answered from general knowledge, and Sawtivo is told never to invent a company number
or promise. Keep the knowledge base current. Sawtivo does not verify that your policies
are legally compliant.

6. NO WARRANTY
The software is provided as is, without warranties of any kind, express or implied,
including fitness for a particular purpose and uninterrupted operation.

7. LIMITATION OF LIABILITY
To the maximum extent permitted by law, the owner is not liable for indirect, incidental,
or consequential damages, nor for lost profits or lost business, arising from use of the
software. Total liability is limited to the amount you paid for the software.

8. UPDATES AND CHANGES
The software and these terms can change. A new version number accompanies a changed
document. Continued use after a change means you accept the new version.

9. TERMINATION
You can stop using Sawtivo at any time by uninstalling it. These terms end when you
stop using the software, apart from sections that by their nature survive.

10. GOVERNING LAW
These terms are governed by the laws of the jurisdiction in which the owner resides,
without regard to conflict of law rules.
"""

LEGAL_NOTICES = """SAWTIVO LEGAL NOTICES
Version 1.0. Effective 1 December 2026.
Owner: Faraz Ahmed Shakeel

TRADEMARKS
Sawtivo is an independent product. It is not affiliated with, endorsed by, or
sponsored by Groq, OpenAI, Microsoft, or any other vendor named in this document.
All third party names are the property of their respective owners.

THIRD PARTY COMPONENTS
Sawtivo uses the following open source components under their own licences:
Python (PSF licence), Tkinter and Tcl/Tk (BSD style licence), NumPy (BSD 3 clause),
Requests (Apache 2.0), PyAudioWPatch and PortAudio (MIT), pynput (LGPL 3.0).
The packaged executable also contains the Python runtime and the NumPy runtime.

AUDIO ROUTING
Sawtivo uses the Windows WASAPI loopback capture path. It captures the audio that your
speakers are playing. It does not open your microphone, and it cannot hear a room.

DATA HANDLING SUMMARY
No audio files are created. No recordings are kept. Text is sent to your configured
endpoint only when you request an answer.

EXPORT CONTROL
This software contains no encryption beyond the Windows Data Protection API that ships
with the operating system, and it is not subject to export restrictions beyond those that
already apply to Windows.

LICENCE
Sawtivo is licensed, not sold, under the Sawtivo Personal Use License, version 1.0.
You may install and use it for your own work. You may not resell it, rent it, or present it
as your own product.

CONTACT
Faraz Ahmed Shakeel, owner and author.
"""

LICENSE_TEXT = """SAWTIVO PERSONAL USE LICENSE
Version 1.0. Effective 1 December 2026.
Owner and author: Faraz Ahmed Shakeel
Copyright (c) 2026 Faraz Ahmed Shakeel. All rights reserved.

1. GRANT
You may install and use Sawtivo on computers that you own or control, for your own
work, free of charge.

2. RESTRICTIONS
You may not sell, resell, rent, lease, sublicense, or redistribute Sawtivo or any part
of it as a product. You may not remove the owner name or copyright notices. You may not
present Sawtivo as your own work.

3. THIRD PARTY SERVICES
Sawtivo works with speech and language services that you connect with your own keys.
Your use of those services is governed by their terms, and their charges are yours.

4. NO WARRANTY AND LIABILITY
The software is provided as is. The owner is not liable for indirect or consequential
damages arising from its use. Total liability is limited to the amount you paid.

5. TERMINATION
This licence ends if you break these terms. On termination you must remove the software.

6. OWNERSHIP
Sawtivo and its source remain the property of Faraz Ahmed Shakeel.
"""

LEGAL_DOCS: Tuple[Tuple[str, str], ...] = (
    ("Privacy Policy", PRIVACY_POLICY),
    ("Terms of Service", TERMS_OF_SERVICE),
    ("Legal Notices", LEGAL_NOTICES),
)


# ----------------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------------

def app_data_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    path = os.path.join(base, PROJECT_SLUG)
    os.makedirs(path, exist_ok=True)
    return path


def program_data_dir() -> str:
    base = os.environ.get("PROGRAMDATA") or r"C:\ProgramData"
    return os.path.join(base, PROJECT_SLUG)


def install_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def resource_path(name: str) -> str:
    base = getattr(sys, "_MEIPASS", None) or install_dir()
    return os.path.join(base, name)


def asset_path(name: str) -> str:
    """Find a shipped asset whether the app runs from source or from the exe."""
    base = getattr(sys, "_MEIPASS", None) or install_dir()
    for candidate in (
        os.path.join(base, name),
        os.path.join(base, "assets", name),
        os.path.join(install_dir(), name),
        os.path.join(install_dir(), "assets", name),
    ):
        if os.path.isfile(candidate):
            return candidate
    return os.path.join(base, name)


_MARK_IMAGES: Dict[Tuple[int, bool], Any] = {}


def mark_image(master: Any, size: int, dark: bool) -> Any:
    """Anti-aliased mark for the interface, cached per size and palette."""
    key = (size, dark)
    cached = _MARK_IMAGES.get(key)
    if cached is not None:
        return cached
    name = f"mark-{'dark' if dark else 'light'}-{size}.png"
    path = asset_path(name)
    if os.path.isfile(path):
        image = tk.PhotoImage(master=master, file=path)
    else:
        image = None
    _MARK_IMAGES[key] = image
    return image


def draw_brand(canvas: Any, x: float, y: float, size: int, dark: bool, color: str) -> None:
    """Draw the mark on a canvas, preferring the smooth image when it is shipped."""
    image = mark_image(canvas, size, dark)
    if image is not None:
        canvas.create_image(x, y, image=image, anchor="nw", tags="brand-mark")
        return
    draw_mark(canvas, x, y, size, color)


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def human_seconds(value: float) -> str:
    if value < 1:
        return f"{value:.1f}s"
    if value < 10:
        return f"{value:.1f}s"
    return f"{value:.0f}s"


def human_bytes(value: int) -> str:
    if value < 1024:
        return f"{value} B"
    if value < 1024 * 1024:
        return f"{value / 1024:.1f} KB"
    return f"{value / (1024 * 1024):.1f} MB"


# --- color helpers -----------------------------------------------------------

def hex_to_rgb(value: str) -> Tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def rgb_to_hex(rgb: Tuple[float, float, float]) -> str:
    return "#%02X%02X%02X" % tuple(int(clamp(round(c), 0, 255)) for c in rgb)


def mix(color_a: str, color_b: str, amount: float) -> str:
    """Blend color_a toward color_b. amount 0 returns color_a, 1 returns color_b."""
    ar, ag, ab = hex_to_rgb(color_a)
    br, bg, bb = hex_to_rgb(color_b)
    return rgb_to_hex((ar + (br - ar) * amount, ag + (bg - ag) * amount, ab + (bb - ab) * amount))


def relative_luminance(color: str) -> float:
    channels = []
    for raw in hex_to_rgb(color):
        c = raw / 255.0
        channels.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast_ratio(color_a: str, color_b: str) -> float:
    la, lb = relative_luminance(color_a), relative_luminance(color_b)
    lighter, darker = max(la, lb), min(la, lb)
    return (lighter + 0.05) / (darker + 0.05)


# --- answer polishing --------------------------------------------------------

_LITOTES = (
    (r"\bnot uncommon\b", "common"),
    (r"\bnot unusual\b", "usual"),
    (r"\bnot bad\b", "good"),
    (r"\bnot difficult\b", "easy"),
    (r"\bnot impossible\b", "possible"),
    (r"\bnot unlikely\b", "likely"),
    (r"\bnot insignificant\b", "significant"),
    (r"\bnot without (cost|charge)\b", r"has a \1"),
    (r"\bno small (effort|task)\b", r"a major \1"),
    (r"\bnot free\b", "paid"),
    (r"\bnot available\b", "unavailable"),
    (r"\bnot infrequently\b", "often"),
    (r"\bnot seldom\b", "often"),
    (r"\bnot uncommonly\b", "commonly"),
    (r"\bnot unknown\b", "known"),
    (r"\bnot incorrect\b", "correct"),
    (r"\bnot unwise\b", "wise"),
)

_FILLER_PREFIXES = (
    r"sure[,!.]?\s*",
    r"certainly[,!.]?\s*",
    r"of course[,!.]?\s*",
    r"absolutely[,!.]?\s*",
    r"here('s| is) (the|your) answer[:,]?\s*",
    r"based on (the )?(provided )?(company )?(knowledge base|policy)[:,]?\s*",
    r"according to (the )?(policy|knowledge base)[:,]?\s*",
    r"the answer is[:,]?\s*",
)


def polish_answer(text: str) -> str:
    """Enforce the house style on whatever the model returns.

    Removes em and en dashes, removes litotes, strips filler openers, and keeps the
    reply inside the compact card budget. The "not found" reply always survives intact.
    """
    if not text:
        return ""
    cleaned = text.replace("\r\n", "\n").strip()
    for dash in ("\u2014", "\u2013", "\u2012", "\u2011", "\u2010", "\u2015", "\u2212"):
        cleaned = cleaned.replace(dash, "-")
    cleaned = cleaned.replace("\u2018", "'").replace("\u2019", "'")
    cleaned = cleaned.replace("\u201c", '"').replace("\u201d", '"')
    # Drop markdown emphasis but keep bullet structure.
    cleaned = re.sub(r"\*\*(.+?)\*\*", r"\1", cleaned)
    cleaned = re.sub(r"(?<!\S)\*(?!\s)(.+?)(?<!\s)\*(?!\S)", r"\1", cleaned)
    cleaned = re.sub(r"^#{1,6}\s*", "", cleaned, flags=re.MULTILINE)
    # Space out inline dashes that stand in for punctuation.
    cleaned = re.sub(r"\s+-\s+", ", ", cleaned)
    # A dash beside a full stop must not leave ".," or " ," in the reply.
    cleaned = re.sub(r"([,.;:!?])\s*,", r"\1", cleaned)
    cleaned = re.sub(r",\s*,+", ",", cleaned)
    cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)

    normalized_litotes = cleaned
    for pattern, replacement in _LITOTES:
        normalized_litotes = re.sub(pattern, replacement, normalized_litotes, flags=re.IGNORECASE)
    cleaned = normalized_litotes

    for _ in range(4):
        before = cleaned
        for pattern in _FILLER_PREFIXES:
            cleaned = re.sub(r"^" + pattern, "", cleaned, flags=re.IGNORECASE)
        if cleaned == before:
            break

    cleaned = cleaned.strip().strip('"').strip()
    if not cleaned:
        return ""
    # Keep the reply inside roughly three short spoken lines.
    if len(cleaned) > 420:
        cut = cleaned[:420]
        for boundary in ("\n", ". ", "! ", "? "):
            idx = cut.rfind(boundary)
            if idx > 120:
                cleaned = cut[: idx + 1].strip()
                break
        else:
            cleaned = cut.rsplit(" ", 1)[0].rstrip(",;:") + "."

    lines = [ln.strip() for ln in cleaned.split("\n") if ln.strip()]
    if len(lines) > 4:
        lines = lines[:4]
    cleaned = "\n".join(lines)
    if cleaned and cleaned[0].islower():
        cleaned = cleaned[0].upper() + cleaned[1:]
    return cleaned


# --- reply extras ------------------------------------------------------------

def speech_script(text: str, rate: int = 0) -> str:
    """PowerShell that reads the reply with the voice built into Windows.

    The reply goes inside a single quoted string with every apostrophe doubled, so a
    reply can contain quotes and punctuation without breaking the command.
    """
    body = (text or "").strip().replace("'", "''")
    return (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.Rate = {int(clamp(rate, -5, 5))}; "
        f"$s.Speak('{body}')"
    )


def reply_export(answer: str, transcript: str = "", model: str = "", seconds: float = 0.0, at: str = "") -> str:
    """A plain text block for saving one reply together with the words it answered."""
    lines = ["Sawtivo reply"]
    if at:
        lines.append(f"Time: {at}")
    if model:
        lines.append(f"Model: {model}  |  {seconds:.1f}s")
    lines += ["", "Reply", (answer or "").strip()]
    if (transcript or "").strip():
        lines += ["", "What it heard", transcript.strip()]
    return "\n".join(lines).rstrip() + "\n"


class SpeechReader:
    """Reads a reply out loud through the Windows voice, and stops on request."""

    def __init__(self):
        self._process = None
        self._lock = threading.Lock()

    @property
    def speaking(self) -> bool:
        with self._lock:
            return self._process is not None and self._process.poll() is None

    def speak(self, text: str, rate: int = 0) -> bool:
        body = (text or "").strip()
        if not body or os.name != "nt":
            return False
        self.stop()
        try:
            with self._lock:
                self._process = subprocess.Popen(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                     "-Command", speech_script(body, rate)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=0x08000000,
                )
            return True
        except Exception:
            with self._lock:
                self._process = None
            return False

    def stop(self) -> None:
        with self._lock:
            process, self._process = self._process, None
        if process is None:
            return
        try:
            if process.poll() is None:
                process.terminate()
        except Exception:
            pass


# ----------------------------------------------------------------------------
# Windows specific glue
# ----------------------------------------------------------------------------

class DataProtector:
    """Encrypts short strings with the Windows Data Protection API (per user)."""

    _ENTROPY = b"Sawtivo.config.v1"

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    @classmethod
    def _blob(cls, data: bytes) -> "DataProtector._Blob":
        buffer = ctypes.create_string_buffer(data, len(data))
        return cls._Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))

    @classmethod
    def protect(cls, text: str) -> Optional[str]:
        if not text:
            return ""
        if os.name != "nt":
            return None
        try:
            crypt32 = ctypes.windll.crypt32
            kernel32 = ctypes.windll.kernel32
            data_in = cls._blob(text.encode("utf-8"))
            entropy = cls._blob(cls._ENTROPY)
            data_out = cls._Blob()
            ok = crypt32.CryptProtectData(
                ctypes.byref(data_in), "Sawtivo", ctypes.byref(entropy),
                None, None, 0x41, ctypes.byref(data_out),
            )
            if not ok:
                return None
            try:
                raw = ctypes.string_at(data_out.pbData, data_out.cbData)
            finally:
                kernel32.LocalFree(data_out.pbData)
            return base64.b64encode(raw).decode("ascii")
        except Exception:
            return None

    @classmethod
    def unprotect(cls, token: str) -> Optional[str]:
        if not token:
            return ""
        if os.name != "nt":
            return None
        try:
            crypt32 = ctypes.windll.crypt32
            kernel32 = ctypes.windll.kernel32
            data_in = cls._blob(base64.b64decode(token))
            entropy = cls._blob(cls._ENTROPY)
            data_out = cls._Blob()
            ok = crypt32.CryptUnprotectData(
                ctypes.byref(data_in), None, ctypes.byref(entropy),
                None, None, 0x41, ctypes.byref(data_out),
            )
            if not ok:
                return None
            try:
                return ctypes.string_at(data_out.pbData, data_out.cbData).decode("utf-8")
            finally:
                kernel32.LocalFree(data_out.pbData)
        except Exception:
            return None


def enable_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def set_titlebar_dark(widget: Any, dark: bool) -> None:
    if os.name != "nt":
        return
    try:
        hwnd = ctypes.windll.user32.GetParent(widget.winfo_id())
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
            ) == 0:
                break
    except Exception:
        pass


def apply_rounded_corners(window: Any, radius: int = 14) -> None:
    if os.name != "nt":
        return
    try:
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        preference = ctypes.c_int(2)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 33, ctypes.byref(preference), ctypes.sizeof(preference)
        )
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 34, ctypes.byref(ctypes.c_int(radius)), ctypes.sizeof(ctypes.c_int)
        )
    except Exception:
        pass


def elevate_self(arguments: str = "") -> Tuple[bool, int]:
    """Relaunch this executable elevated. Returns (started, errorcode)."""
    if os.name != "nt":
        return False, 0
    try:
        if getattr(sys, "frozen", False):
            target, params = sys.executable, arguments
        else:
            target = sys.executable
            params = f'"{os.path.abspath(sys.argv[0])}" {arguments}'.strip()
        result = ctypes.windll.shell32.ShellExecuteW(None, "runas", target, params, None, 1)
        return result > 32, result
    except Exception:
        return False, -1


def is_admin() -> bool:
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def single_instance_guard() -> Optional[int]:
    """Return a handle that keeps the named mutex alive, or None if another copy runs."""
    if os.name != "nt":
        return 1
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, f"Local\\{PROJECT_SLUG}.SingleInstance")
        if not handle:
            return 1
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return None
        return handle
    except Exception:
        return 1


# ----------------------------------------------------------------------------
# Settings
# ----------------------------------------------------------------------------

DEFAULT_CONFIG: Dict[str, Any] = {
    "groq_key_enc": "",
    "groq_key_plain": "",
    "gladia_key_enc": "",
    "gladia_key_plain": "",
    "base_url": GROQ_BASE_URL,
    "stt_provider": "groq",
    "llm_provider": "groq",
    "stt_model": DEFAULT_STT_MODEL,
    "llm_model": DEFAULT_LLM_MODEL,
    "tone": "balanced",
    "pause_hotkey": "ctrl+shift+p",
    "buffer_seconds": BUFFER_SECONDS_DEFAULT,
    "language": "en",
    "theme": "light",
    "always_on_top": True,
    "hotkey": "ctrl+shift+a",
    "opacity": 1.0,
    "kb_max_chars": KB_MAX_CHARS_DEFAULT,
    "device_name": "",
    "window": {"w": 500, "h": 400, "x": None, "y": None},
    "consent": {"privacy": False, "terms": False, "legal": False, "accepted_at": None, "version": "1.0"},
    "onboarded": False,
    "show_transcript": False,
    "auto_read": False,
    "model_note": "",
}


class Config:
    """JSON settings with the API key encrypted through Windows DPAPI."""

    def __init__(self, path: Optional[str] = None):
        self.path = path or os.path.join(app_data_dir(), "config.json")
        self._data = json.loads(json.dumps(DEFAULT_CONFIG))
        self._lock = threading.RLock()
        self.load()

    # -- io -----------------------------------------------------------------
    def load(self) -> None:
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                stored = json.load(handle)
            if isinstance(stored, dict):
                for key, value in stored.items():
                    if key in self._data and isinstance(self._data[key], dict) and isinstance(value, dict):
                        self._data[key].update(value)
                    else:
                        self._data[key] = value
        except FileNotFoundError:
            pass
        except Exception:
            # A damaged settings file should never block the app.
            try:
                os.replace(self.path, self.path + ".damaged")
            except Exception:
                pass

    def save(self) -> bool:
        with self._lock:
            temp = self.path + ".tmp"
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                with open(temp, "w", encoding="utf-8") as handle:
                    json.dump(self._data, handle, indent=2, ensure_ascii=False)
                os.replace(temp, self.path)
                return True
            except Exception:
                return False

    # -- typed access -------------------------------------------------------
    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = value

    def update(self, values: Dict[str, Any]) -> None:
        with self._lock:
            self._data.update(values)

    def as_dict(self) -> Dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._data))

    # -- api keys -----------------------------------------------------------
    def key_for(self, name: str) -> str:
        """Read a stored provider key, decrypting it when possible."""
        enc_field = f"{name}_key_enc"
        plain_field = f"{name}_key_plain"
        with self._lock:
            encrypted = self._data.get(enc_field) or ""
            plain = self._data.get(plain_field) or ""
        if encrypted:
            recovered = DataProtector.unprotect(encrypted)
            if recovered:
                return recovered
        if plain:
            return plain
        return os.environ.get(f"{name.upper()}_API_KEY", "")

    def set_key_for(self, name: str, value: str) -> None:
        value = (value or "").strip()
        encrypted = DataProtector.protect(value) if value else ""
        with self._lock:
            if value and not encrypted:
                self._data[f"{name}_key_enc"] = ""
                self._data[f"{name}_key_plain"] = value
            else:
                self._data[f"{name}_key_enc"] = encrypted or ""
                self._data[f"{name}_key_plain"] = ""

    @property
    def api_key(self) -> str:
        return self.key_for("groq")

    @api_key.setter
    def api_key(self, value: str) -> None:
        self.set_key_for("groq", value)

    @property
    def gladia_key(self) -> str:
        return self.key_for("gladia")

    @property
    def buffer_seconds(self) -> int:
        try:
            return int(clamp(int(self.get("buffer_seconds", BUFFER_SECONDS_DEFAULT)),
                             BUFFER_SECONDS_MIN, BUFFER_SECONDS_MAX))
        except Exception:
            return BUFFER_SECONDS_DEFAULT

    @property
    def theme(self) -> str:
        return "dark" if str(self.get("theme", "light")).lower() == "dark" else "light"

    def consent_complete(self) -> bool:
        consent = self.get("consent") or {}
        return all(bool(consent.get(key)) for key in ("privacy", "terms", "legal"))


# ----------------------------------------------------------------------------
# Knowledge base
# ----------------------------------------------------------------------------

class KnowledgeBase:
    def __init__(self, path: Optional[str] = None):
        self.path = path or os.path.join(app_data_dir(), "knowledge_base.txt")
        self._text = ""
        self.ensure_sample()

    def ensure_sample(self) -> None:
        if os.path.exists(self.path):
            return
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as handle:
                handle.write(SAMPLE_KNOWLEDGE_BASE)
        except Exception:
            pass

    def load(self) -> str:
        try:
            with open(self.path, "r", encoding="utf-8", errors="replace") as handle:
                self._text = handle.read()
        except FileNotFoundError:
            self._text = SAMPLE_KNOWLEDGE_BASE
        except Exception:
            self._text = self._text or SAMPLE_KNOWLEDGE_BASE
        return self._text

    def save(self, text: str) -> Tuple[bool, str]:
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            self._text = text
            return True, ""
        except Exception as error:
            return False, str(error)

    @property
    def text(self) -> str:
        return self._text

    def payload(self, limit: int = KB_MAX_CHARS_DEFAULT) -> str:
        body = (self._text or "").strip()
        if len(body) > limit:
            body = body[:limit].rsplit("\n", 1)[0]
            body += "\n\n[Knowledge base truncated by Sawtivo]"
        return body

    def stats(self) -> Tuple[int, int]:
        text = self._text or ""
        entries = len([ln for ln in text.splitlines() if ln.strip() and not ln.strip().endswith(":")])
        return len(text), entries


# ----------------------------------------------------------------------------
# Audio: WASAPI loopback into a fixed size circular buffer, RAM only
# ----------------------------------------------------------------------------

class AudioUnavailable(RuntimeError):
    pass


class BufferEmpty(RuntimeError):
    pass


def list_loopback_devices() -> List[Dict[str, Any]]:
    """Enumerate speaker loopback endpoints. Safe to call from the UI thread."""
    devices: List[Dict[str, Any]] = []
    try:
        import pyaudiowpatch as pyaudio
    except Exception as error:
        raise AudioUnavailable(
            "The audio engine is missing. Install PyAudioWPatch, then restart Sawtivo."
        ) from error
    audio = pyaudio.PyAudio()
    try:
        try:
            default_info = audio.get_default_wasapi_loopback()
        except Exception:
            default_info = None
        default_index = default_info["index"] if default_info else -1
        seen = set()
        for info in audio.get_loopback_device_info_generator():
            if info["index"] in seen:
                continue
            seen.add(info["index"])
            devices.append({
                "index": info["index"],
                "name": info["name"],
                "rate": int(info["defaultSampleRate"]),
                "channels": int(info["maxInputChannels"]),
                "default": info["index"] == default_index,
            })
        return devices
    finally:
        audio.terminate()


def _resample(samples: np.ndarray, source_rate: int, target_rate: int) -> np.ndarray:
    """Downsample float32 mono audio. Uses a box filter for whole ratios, linear elsewhere."""
    if source_rate == target_rate or samples.size == 0:
        return samples.astype(np.float32, copy=False)
    if target_rate > source_rate:
        count = int(round(samples.size * target_rate / source_rate))
        if count <= 0:
            return np.zeros(0, dtype=np.float32)
        return np.interp(
            np.linspace(0, samples.size - 1, count, dtype=np.float32),
            np.arange(samples.size, dtype=np.float32),
            samples,
        ).astype(np.float32)
    ratio = source_rate / float(target_rate)
    whole = int(round(ratio))
    if abs(ratio - whole) < 1e-6 and whole >= 2 and samples.size >= whole:
        usable = (samples.size // whole) * whole
        boxed = samples[:usable].reshape(-1, whole).mean(axis=1)
        return boxed.astype(np.float32)
    count = int(samples.size / ratio)
    if count <= 0:
        return np.zeros(0, dtype=np.float32)
    return np.interp(
        np.arange(count, dtype=np.float32) * ratio,
        np.arange(samples.size, dtype=np.float32),
        samples,
    ).astype(np.float32)


class LoopbackCapture:
    """Continuous speaker capture feeding a RAM circular buffer.

    The buffer holds at most `buffer_seconds` of 16 kHz mono PCM. Older audio is
    dropped as new audio arrives, so the process footprint stays flat.
    """

    def __init__(self, buffer_seconds: int = BUFFER_SECONDS_DEFAULT):
        self._lock = threading.RLock()
        self._chunks: "deque[np.ndarray]" = deque()
        self._samples = 0
        self._level = 0.0
        self._stream = None
        self._audio = None
        self._thread: Optional[threading.Thread] = None
        self._reader: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._buffer_seconds = int(buffer_seconds)
        self._paused = threading.Event()
        self.device: Optional[Dict[str, Any]] = None
        self.error: str = ""
        self.reconnects = 0
        self._last_device_error = 0.0
        self.on_state_change: Optional[Callable[[str], None]] = None

    # -- lifecycle ----------------------------------------------------------
    @property
    def buffer_seconds(self) -> int:
        return self._buffer_seconds

    def set_buffer_seconds(self, seconds: int) -> None:
        with self._lock:
            self._buffer_seconds = int(clamp(seconds, BUFFER_SECONDS_MIN, BUFFER_SECONDS_MAX))
            self._trim_locked()

    @property
    def running(self) -> bool:
        return bool(self._stream is not None and not self._stop.is_set())

    @property
    def level(self) -> float:
        return self._level

    def start(self, device_name: str = "") -> bool:
        if self.running:
            return True
        try:
            import pyaudiowpatch as pyaudio
        except Exception as error:
            self.error = (
                "PyAudioWPatch is missing, so speaker capture cannot start. "
                "Install the requirements file, then restart Sawtivo."
            )
            raise AudioUnavailable(self.error) from error

        self._stop.clear()
        self._paused.clear()
        self._audio = pyaudio.PyAudio()
        try:
            info = self._pick_device(device_name)
        except Exception as error:
            self._teardown()
            self.error = str(error)
            raise AudioUnavailable(str(error)) from error

        rate = int(info["defaultSampleRate"])
        channels = max(1, int(info["maxInputChannels"]))
        try:
            # Blocking reads in a reader thread. WASAPI loopback starves a PyAudio
            # callback stream on some drivers, which leaves the buffer empty.
            stream = self._audio.open(
                format=pyaudio.paInt16,
                channels=channels,
                rate=rate,
                input=True,
                input_device_index=int(info["index"]),
                frames_per_buffer=self._chunk_frames(rate),
            )
            stream.start_stream()
        except Exception as error:
            self._teardown()
            self.error = (
                f"Could not open the speaker stream ({error}). "
                "Check that an output device is connected and playing."
            )
            raise AudioUnavailable(self.error) from error

        self._stream = stream
        self.device = info
        self.error = ""
        self._reader = threading.Thread(
            target=self._read_loop, args=(stream, rate, channels), name="sawtivo-audio", daemon=True,
        )
        self._reader.start()
        self._thread = threading.Thread(target=self._supervise, name="sawtivo-audio-watch", daemon=True)
        self._thread.start()
        self._notify("listening")
        return True

    @staticmethod
    def _chunk_frames(rate: int) -> int:
        """About 40 ms of audio per read, rounded to a small block."""
        return max(512, int(rate * 0.04) // 2 * 2)

    def _read_loop(self, stream: Any, rate: int, channels: int) -> None:
        """Pull audio from the loopback stream until the app closes it."""
        frames = self._chunk_frames(rate)
        while not self._stop.is_set():
            try:
                data = stream.read(frames, exception_on_overflow=False)
            except Exception:
                break
            if not data:
                continue
            if self._paused.is_set():
                # Drain the device so it never overflows, but keep the buffer frozen.
                continue
            try:
                raw = np.frombuffer(data, dtype=np.int16)
                if channels > 1:
                    usable = (raw.size // channels) * channels
                    mono = raw[:usable].reshape(-1, channels).astype(np.float32).mean(axis=1)
                else:
                    mono = raw.astype(np.float32)
                if rate != TARGET_RATE:
                    mono = _resample(mono, rate, TARGET_RATE)
                self._push(np.clip(mono, -32768, 32767).astype(np.int16))
            except Exception:
                # A malformed buffer must never stop capture.
                pass

    def _pick_device(self, device_name: str) -> Dict[str, Any]:
        audio = self._audio
        if device_name:
            for info in audio.get_loopback_device_info_generator():
                if info["name"] == device_name:
                    return info
        try:
            return audio.get_default_wasapi_loopback()
        except Exception:
            for info in audio.get_loopback_device_info_generator():
                return info
        raise AudioUnavailable(
            "No speaker loopback device was found. Connect headphones or speakers, play a "
            "sound once, then press Refresh devices."
        )

    def pause(self) -> None:
        """Keep the stream open but stop feeding the buffer."""
        self._paused.set()

    def resume(self) -> None:
        self._paused.clear()

    @property
    def paused(self) -> bool:
        return self._paused.is_set()

    def stop(self) -> None:
        self._stop.set()
        self._paused.clear()
        stream = self._stream
        if stream is not None:
            try:
                stream.stop_stream()
            except Exception:
                pass
        reader = self._reader
        if reader is not None and reader.is_alive() and reader is not threading.current_thread():
            reader.join(timeout=1.0)
        self._teardown()
        self._notify("stopped")

    def _teardown(self) -> None:
        self._close_stream()
        if self._audio is not None:
            try:
                self._audio.terminate()
            except Exception:
                pass
            self._audio = None

    def _close_stream(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                if stream.is_active():
                    stream.stop_stream()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass

    def _notify(self, state: str) -> None:
        callback = self.on_state_change
        if callback:
            try:
                callback(state)
            except Exception:
                pass

    def _supervise(self) -> None:
        """Restart capture if Windows swaps the output device (headset plugged in)."""
        while not self._stop.wait(2.0):
            stream = self._stream
            if stream is None:
                continue
            try:
                healthy = stream.is_active()
            except Exception:
                healthy = False
            if healthy:
                continue
            if time.time() - self._last_device_error < 4.0:
                continue
            self._last_device_error = time.time()
            self.reconnects += 1
            self._notify("reconnecting")
            name = (self.device or {}).get("name", "")
            try:
                self._close_stream()
                self._teardown()
                self._audio = None
                self.start(name)
                self.error = ""
            except Exception as error:
                self.error = f"Audio device changed. Reconnecting ({error})."

    # -- streaming ----------------------------------------------------------
    def _push(self, pcm: np.ndarray) -> None:
        if pcm.size == 0:
            return
        peak = float(np.sqrt(np.mean((pcm.astype(np.float32) / 32768.0) ** 2)))
        with self._lock:
            self._chunks.append(pcm)
            self._samples += pcm.size
            self._trim_locked()
            self._level = max(peak, self._level * 0.82)
        if self._level < 0.0008:
            self._level = 0.0

    def _trim_locked(self) -> None:
        limit = self._buffer_seconds * TARGET_RATE
        while self._samples > limit and self._chunks:
            dropped = self._chunks.popleft()
            self._samples -= dropped.size

    # -- read side ----------------------------------------------------------
    @property
    def seconds_buffered(self) -> float:
        with self._lock:
            return self._samples / float(TARGET_RATE)

    @property
    def memory_bytes(self) -> int:
        with self._lock:
            return self._samples * 2

    def snapshot(self) -> np.ndarray:
        with self._lock:
            if self._samples < int(MIN_SNAPSHOT_SECONDS * TARGET_RATE):
                raise BufferEmpty(
                    "Only a moment of audio is buffered. Wait for the customer to finish "
                    "speaking, then try again."
                )
            return np.concatenate(list(self._chunks)) if self._chunks else np.zeros(0, np.int16)

    def clear(self) -> None:
        with self._lock:
            self._chunks.clear()
            self._samples = 0
            self._level = 0.0

    def wav_bytes(self) -> Tuple[bytes, float]:
        """Return the buffer as an in-memory WAV stream. No file is ever created."""
        pcm = self.snapshot()
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(TARGET_RATE)
            handle.writeframes(pcm.tobytes())
        seconds = pcm.size / float(TARGET_RATE)
        return buffer.getvalue(), seconds


# ----------------------------------------------------------------------------
# Groq client
# ----------------------------------------------------------------------------

class SawtivoError(RuntimeError):
    def __init__(self, message: str, hint: str = "", status: int = 0):
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.status = status


class GroqClient:
    """Thin OpenAI compatible client for Groq, with readable failure messages."""

    def __init__(self, api_key: str, base_url: str = GROQ_BASE_URL, timeout: Tuple[float, float] = (5.0, 45.0)):
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or GROQ_BASE_URL).strip().rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": f"{PROJECT_SLUG}/{APP_VERSION}"})

    # -- plumbing -----------------------------------------------------------
    def _headers(self, json_body: bool = True) -> Dict[str, str]:
        headers = {"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"}
        if json_body:
            headers["Content-Type"] = "application/json"
        return headers

    def _request(self, method: str, path: str, **kwargs: Any) -> Dict[str, Any]:
        if not self.api_key:
            raise SawtivoError(
                "Add your Groq API key in Settings, Connection.",
                "Open Settings with the gear button, paste the key, then press Test connection.",
                401,
            )
        url = f"{self.base_url}{path}"
        try:
            response = self.session.request(method, url, timeout=self.timeout, **kwargs)
        except requests.exceptions.SSLError as error:
            raise SawtivoError("Secure connection failed.", f"TLS error: {error}") from error
        except requests.exceptions.ConnectTimeout as error:
            raise SawtivoError("The endpoint did not answer in time.", "Check your internet connection.") from error
        except requests.exceptions.ReadTimeout as error:
            raise SawtivoError("The endpoint was slow to reply.", "Try again in a moment.") from error
        except requests.exceptions.ConnectionError as error:
            raise SawtivoError(
                "No connection to the API endpoint.",
                "Check your internet connection or the Base URL in Settings.",
            ) from error
        except requests.exceptions.RequestException as error:
            raise SawtivoError("The request failed.", str(error)) from error

        if response.status_code >= 400:
            raise self._error_for(response)
        try:
            payload = response.json()
        except ValueError as error:
            raise SawtivoError("The endpoint returned an unreadable response.", response.text[:200]) from error
        if not isinstance(payload, dict):
            raise SawtivoError("The endpoint returned an unexpected response.")
        return payload

    @staticmethod
    def _error_for(response: requests.Response) -> SawtivoError:
        detail = ""
        code = ""
        try:
            body = response.json()
            error = body.get("error", body) if isinstance(body, dict) else body
            if isinstance(error, dict):
                detail = str(error.get("message") or error.get("detail") or "")
                code = str(error.get("code") or error.get("type") or "")
            elif error:
                detail = str(error)
        except Exception:
            detail = (response.text or "").strip()[:240]

        status = response.status_code
        if status == 401:
            return SawtivoError(
                "The API key was rejected.",
                "Check the key in Settings, Connection. Keys start with gsk_.",
                status,
            )
        if status == 403:
            return SawtivoError("This key cannot use that model.", detail, status)
        if status == 404:
            return SawtivoError(
                "The selected model is not available on this key.",
                detail or "Press Refresh models in Settings to load what this key can use.",
                status,
            )
        if status == 413:
            return SawtivoError("The audio clip is too large for the API.", detail, status)
        if status == 429:
            return SawtivoError(
                "Rate limit reached.",
                detail or "Wait a few seconds, then press Get Answer again.",
                status,
            )
        if status >= 500:
            return SawtivoError("The API had a server error.", detail or "Try again in a moment.", status)
        if status == 400 and "model" in detail.lower():
            return SawtivoError(
                "That model is not available on this key.",
                detail,
                status,
            )
        return SawtivoError(detail or f"The API returned HTTP {status}.", code, status)

    # -- endpoints ----------------------------------------------------------
    def list_models(self) -> List[str]:
        payload = self._request("GET", "/models", headers=self._headers(json_body=False))
        items = payload.get("data") or []
        names = [str(item.get("id")) for item in items if isinstance(item, dict) and item.get("id")]
        return sorted(names)

    def transcribe(self, wav_bytes: bytes, model: str = DEFAULT_STT_MODEL, language: str = "en") -> Tuple[str, float]:
        if not wav_bytes:
            raise SawtivoError("There is no audio to transcribe.")
        started = time.perf_counter()
        data = {
            "model": model,
            "response_format": "json",
            "temperature": "0",
            "prompt": STT_PROMPT_HINT,
        }
        if language:
            data["language"] = language
        files = {"file": ("buffer.wav", wav_bytes, "audio/wav")}
        payload = self._request(
            "POST", "/audio/transcriptions", data=data, files=files,
            headers=self._headers(json_body=False),
        )
        text = str(payload.get("text") or "").strip()
        return text, time.perf_counter() - started

    def answer(
        self,
        transcript: str,
        knowledge: str,
        model: str = DEFAULT_LLM_MODEL,
        temperature: float = 0.15,
        max_tokens: int = 220,
        tone: str = "balanced",
    ) -> Tuple[str, str, float]:
        """Return (answer, model_used, seconds). Retries the next model when unavailable."""
        candidates = [model] + [m for m in FALLBACK_LLM_MODELS if m != model]
        last_error: Optional[SawtivoError] = None
        for index, candidate in enumerate(candidates):
            try:
                return self._answer_once(transcript, knowledge, candidate, temperature, max_tokens, tone)
            except SawtivoError as error:
                unavailable = error.status in (400, 403, 404) and any(
                    token in (error.message + " " + error.hint).lower()
                    for token in ("model", "not available", "not found", "decommission", "access")
                )
                last_error = error
                if not unavailable or index == len(candidates) - 1:
                    raise
        raise last_error or SawtivoError("The answer request failed.")

    def _answer_once(
        self, transcript: str, knowledge: str, model: str, temperature: float, max_tokens: int,
        tone: str = "balanced",
    ) -> Tuple[str, str, float]:
        user_content = (
            f"Company knowledge base:\n{knowledge}\n\n"
            f"Customer call transcript:\n{transcript}\n\n"
            "Answer the customer's question using only the knowledge base."
        )
        body: Dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": prompt_for_tone(tone)},
                {"role": "user", "content": user_content},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "top_p": 0.9,
            "stream": False,
        }
        if model.lower().startswith(("openai/gpt-oss", "qwen/")):
            # Keep reasoning predictable so short replies stay quick.
            body["reasoning_effort"] = "low"
        started = time.perf_counter()
        try:
            payload = self._request("POST", "/chat/completions", headers=self._headers(), json=body)
        except SawtivoError as error:
            if error.status != 400:
                raise
            # Different model families disagree about token parameters.
            body.pop("max_tokens", None)
            body["max_completion_tokens"] = max_tokens
            try:
                payload = self._request("POST", "/chat/completions", headers=self._headers(), json=body)
            except SawtivoError:
                body.pop("max_completion_tokens", None)
                body["max_tokens"] = max_tokens
                payload = self._request("POST", "/chat/completions", headers=self._headers(), json=body)
        elapsed = time.perf_counter() - started
        choices = payload.get("choices") or []
        if not choices:
            raise SawtivoError("The model returned no answer.", "Try pressing Get Answer again.")
        choice = choices[0]
        message = choice.get("message") or {}
        text = str(message.get("content") or "").strip()
        # Reasoning models can spend the whole budget before writing the reply.
        if not text and str(choice.get("finish_reason") or "") == "length":
            retry_body = dict(body)
            retry_body.pop("max_completion_tokens", None)
            retry_body["max_tokens"] = max(max_tokens * 3, 400)
            payload = self._request("POST", "/chat/completions", headers=self._headers(), json=retry_body)
            elapsed = time.perf_counter() - started
            choices = payload.get("choices") or []
            if choices:
                text = str((choices[0].get("message") or {}).get("content") or "").strip()
        if not text:
            raise SawtivoError(
                "The model returned an empty reply.",
                "Pick a different answer model in Settings, Connection, then test again.",
            )
        return text, model, elapsed


# ----------------------------------------------------------------------------
# Gladia client, offered as an alternative transcription provider
# ----------------------------------------------------------------------------

class GladiaClient:
    """Upload, queue, and poll a pre-recorded transcription on Gladia v2."""

    BASE_URL = "https://api.gladia.io"
    POLL_INTERVAL = 0.35

    def __init__(self, api_key: str, base_url: str = BASE_URL, timeout: Tuple[float, float] = (5.0, 60.0)):
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or self.BASE_URL).rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": f"{PROJECT_SLUG}/{APP_VERSION}"})

    def _headers(self) -> Dict[str, str]:
        return {"x-gladia-key": self.api_key, "Accept": "application/json"}

    def list_models(self) -> List[str]:
        return ["gladia-v2-pre-recorded"]

    def check_key(self) -> Tuple[bool, str]:
        """Validate the Gladia key without spending transcription credit."""
        if not self.api_key:
            return False, "Add your Gladia key in Settings, Connection"
        probe = "00000000-0000-0000-0000-000000000000"
        try:
            self._call("GET", f"/v2/pre-recorded/{probe}", headers=self._headers())
            return True, "Key accepted"
        except SawtivoError as error:
            if error.status in (401, 403):
                return False, f"{error.message} {error.hint}".strip()
            if error.status in (404, 400):
                return True, "Key accepted"
            return False, f"{error.message} {error.hint}".strip()

    @staticmethod
    def _error_for(response: requests.Response) -> SawtivoError:
        detail = ""
        try:
            body = response.json()
            if isinstance(body, dict):
                detail = str(body.get("message") or body.get("detail") or body.get("error") or "")[:240]
        except Exception:
            detail = (response.text or "").strip()[:240]
        status = response.status_code
        if status in (401, 403):
            return SawtivoError("Gladia rejected this API key.", detail or "Paste the key from your Gladia dashboard.", status)
        if status == 402:
            return SawtivoError("Gladia reports no remaining credit.", detail, status)
        if status == 429:
            return SawtivoError("Gladia rate limit reached.", detail or "Wait a moment, then try again.", status)
        if status >= 500:
            return SawtivoError("Gladia had a server error.", detail or "Try again in a moment.", status)
        return SawtivoError(detail or f"Gladia returned HTTP {status}.", "", status)

    def _call(self, method: str, path: str, **kwargs: Any) -> Dict[str, Any]:
        if not self.api_key:
            raise SawtivoError("Add your Gladia API key in Settings, Connection.", "Gladia keys are created in the Gladia dashboard.", 401)
        try:
            response = self.session.request(method, f"{self.base_url}{path}", timeout=self.timeout, **kwargs)
        except requests.exceptions.Timeout as error:
            raise SawtivoError("Gladia did not answer in time.", "Check your connection and try again.") from error
        except requests.exceptions.RequestException as error:
            raise SawtivoError("Could not reach Gladia.", str(error)) from error
        if response.status_code >= 400:
            raise self._error_for(response)
        try:
            payload = response.json()
        except ValueError as error:
            raise SawtivoError("Gladia returned an unreadable response.", response.text[:200]) from error
        if not isinstance(payload, dict):
            raise SawtivoError("Gladia returned an unexpected response.")
        return payload

    def transcribe(self, wav_bytes: bytes, model: str = "", language: str = "en", wait_seconds: float = 25.0) -> Tuple[str, float]:
        if not wav_bytes:
            raise SawtivoError("There is no audio to transcribe.")
        started = time.perf_counter()
        uploaded = self._call(
            "POST", "/v2/upload",
            headers=self._headers(),
            files={"audio": ("sawtivo.wav", wav_bytes, "audio/wav")},
        )
        audio_url = uploaded.get("audio_url")
        if not audio_url:
            raise SawtivoError("Gladia did not return an audio URL.", "Try again.")
        payload: Dict[str, Any] = {
            "audio_url": audio_url,
            "language_config": {"languages": [language] if language else ["en"], "code_switching": False},
            "diarization": False,
            "sentences": True,
        }
        job = self._call(
            "POST", "/v2/pre-recorded",
            headers={**self._headers(), "Content-Type": "application/json"},
            json=payload,
        )
        job_id = job.get("id")
        result_url = job.get("result_url")
        if not job_id and result_url:
            job_id = str(result_url).rstrip("/").split("/")[-1]
        if not job_id:
            raise SawtivoError("Gladia did not return a job id.", "Try again.")
        deadline = time.time() + max(6.0, wait_seconds)
        while time.time() < deadline:
            time.sleep(self.POLL_INTERVAL)
            state = self._call("GET", f"/v2/pre-recorded/{job_id}", headers=self._headers())
            status = str(state.get("status") or "").lower()
            if status == "done":
                text = self._extract_text(state)
                return text, time.perf_counter() - started
            if status == "error":
                raise SawtivoError(
                    "Gladia could not transcribe this audio.",
                    str(state.get("error_code") or state.get("error") or "The clip may be silent or unsupported."),
                )
        raise SawtivoError(
            "Gladia took too long to finish.",
            "Gladia queues jobs, so this route is slower than Groq. Try Groq Whisper for instant answers.",
        )

    @staticmethod
    def _extract_text(state: Dict[str, Any]) -> str:
        result = state.get("result") or {}
        if isinstance(result, dict):
            transcription = result.get("transcription") or {}
            if isinstance(transcription, dict):
                text = transcription.get("full_transcript")
                if text:
                    return str(text).strip()
            legacy = result.get("transcript") or {}
            if isinstance(legacy, dict) and legacy.get("full_transcript"):
                return str(legacy["full_transcript"]).strip()
        return ""


# ----------------------------------------------------------------------------
# Engine: snapshot, transcribe, answer, all off the UI thread
# ----------------------------------------------------------------------------

class SawtivoEngine:
    def __init__(self, config: Config, knowledge: KnowledgeBase):
        self.config = config
        self.knowledge = knowledge
        self.capture = LoopbackCapture(config.buffer_seconds)
        self._busy = threading.Lock()
        self.last_meta: Dict[str, Any] = {}
        self.resolved_llm: Optional[str] = None

    # -- capture passthrough ------------------------------------------------
    def start_capture(self) -> bool:
        return self.capture.start(self.config.get("device_name") or "")

    def stop_capture(self) -> None:
        self.capture.stop()

    # -- pipeline -----------------------------------------------------------
    @property
    def busy(self) -> bool:
        return self._busy.locked()

    def process(self, on_done: Callable[[Dict[str, Any]], None], on_error: Callable[[SawtivoError], None]) -> bool:
        """Run the full pipeline on a worker thread. Returns False if already running."""
        if not self._busy.acquire(blocking=False):
            return False
        started = time.perf_counter()
        try:
            wav, seconds = self.capture.wav_bytes()
        except BufferEmpty as error:
            self._busy.release()
            on_error(SawtivoError(str(error), "Keep the call playing for a few seconds first."))
            return False
        except Exception as error:  # pragma: no cover - defensive
            self._busy.release()
            on_error(SawtivoError("Could not read the audio buffer.", str(error)))
            return False

        def worker() -> None:
            try:
                settings = self.snapshot_settings()
                transcript, stt_seconds = self.transcribe(settings, wav)
                client = GroqClient(settings["api_key"], settings["base_url"])
                if not transcript:
                    raise SawtivoError(
                        "Nothing audible was recognised in the last few seconds.",
                        "The customer may have been silent. Keep the call playing and try again.",
                    )
                requested_model = settings["llm_model"]
                answer, model_used, llm_seconds = client.answer(
                    transcript,
                    self.knowledge.payload(int(self.config.get("kb_max_chars") or KB_MAX_CHARS_DEFAULT)),
                    model=self.resolved_llm or requested_model,
                    tone=str(self.config.get("tone") or "balanced"),
                )
                self.resolved_llm = model_used
                polished = polish_answer(answer)
                if not polished:
                    raise SawtivoError(
                        "The model returned an empty reply.",
                        "Press Get Answer again, or pick a different answer model in Settings, Connection.",
                    )
                meta = {
                    "answer": polished,
                    "transcript": transcript,
                    "model": model_used,
                    "requested_model": requested_model,
                    "fallback": model_used != requested_model,
                    "stt_seconds": stt_seconds,
                    "llm_seconds": llm_seconds,
                    "audio_seconds": seconds,
                    "total_seconds": time.perf_counter() - started,
                    "at": utc_now(),
                }
                self.last_meta = meta
                if meta["fallback"]:
                    self.config.set("model_note", f"Using {model_used} because {meta['requested_model']} is unavailable on this key.")
                on_done(meta)
            except SawtivoError as error:
                on_error(error)
            except Exception as error:  # pragma: no cover - unexpected
                on_error(SawtivoError(
                    "Something went wrong while building the answer.",
                    f"{type(error).__name__}: {error}",
                ))
            finally:
                self._busy.release()

        threading.Thread(target=worker, name="sawtivo-pipeline", daemon=True).start()
        return True

    # -- diagnostics --------------------------------------------------------
    def snapshot_settings(self) -> Dict[str, Any]:
        return {
            "api_key": self.config.api_key,
            "gladia_key": self.config.gladia_key,
            "base_url": self.config.get("base_url") or GROQ_BASE_URL,
            "stt_provider": str(self.config.get("stt_provider") or "groq").lower(),
            "stt_model": self.config.get("stt_model") or DEFAULT_STT_MODEL,
            "llm_model": self.config.get("llm_model") or DEFAULT_LLM_MODEL,
            "language": self.config.get("language") or "en",
        }

    def transcribe(self, settings: Dict[str, Any], wav: bytes) -> Tuple[str, float]:
        language = str(settings.get("language") or "en")
        if str(settings.get("stt_provider") or "groq").lower() == "gladia":
            return GladiaClient(str(settings.get("gladia_key") or "")).transcribe(wav, language=language)
        client = GroqClient(str(settings.get("api_key") or ""), str(settings.get("base_url") or GROQ_BASE_URL))
        return client.transcribe(wav, model=str(settings.get("stt_model") or DEFAULT_STT_MODEL), language=language)

    # -- diagnostics --------------------------------------------------------
    def test_connection(self, settings: Dict[str, Any]) -> Dict[str, Any]:
        """Runs the real routes with a silent clip and reports every step."""
        provider = str(settings.get("stt_provider") or "groq").lower()
        base_url = str(settings.get("base_url") or GROQ_BASE_URL)
        report: Dict[str, Any] = {
            "ok": False,
            "endpoint": base_url,
            "provider": provider,
            "models": [],
            "checks": [],
        }

        def entry(check_id: str, label: str, ok: Optional[bool], detail: str, seconds: float = 0.0, model: str = "") -> None:
            report["checks"].append({"id": check_id, "label": label, "ok": ok, "detail": detail, "seconds": seconds, "model": model})

        groq_client = GroqClient(str(settings.get("api_key") or ""), base_url)
        started = time.perf_counter()
        try:
            report["models"] = groq_client.list_models()
            entry("groq", "Groq key", True, f"{len(report['models'])} models available", time.perf_counter() - started)
        except SawtivoError as error:
            entry("groq", "Groq key", False, f"{error.message} {error.hint}".strip(), time.perf_counter() - started)

        gladia_key = str(settings.get("gladia_key") or "")
        if gladia_key:
            started = time.perf_counter()
            ok, detail = GladiaClient(gladia_key).check_key()
            entry("gladia", "Gladia key", ok, detail, time.perf_counter() - started)
        elif provider == "gladia":
            entry("gladia", "Gladia key", False, "Add your Gladia key to use Gladia transcription")
        else:
            entry("gladia", "Gladia key", None, "Not configured, Groq Whisper is in use")

        # A short silent clip proves the transcription route without sending real audio.
        silence = np.zeros(int(TARGET_RATE * 0.6), dtype=np.int16)
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(TARGET_RATE)
            handle.writeframes(silence.tobytes())
        label = "Gladia transcription" if provider == "gladia" else "Groq Whisper"
        try:
            _, stt_seconds = self.transcribe(settings, buffer.getvalue())
            entry("stt", label, True, "Transcription route works", stt_seconds)
        except SawtivoError as error:
            entry("stt", label, False, f"{error.message} {error.hint}".strip())

        try:
            answer, model_used, seconds = groq_client.answer(
                "Test: how long does delivery take?",
                "Standard delivery arrives in 3 to 5 business days.",
                model=str(settings.get("llm_model") or DEFAULT_LLM_MODEL),
                max_tokens=140,
                tone=str(settings.get("tone") or "balanced"),
            )
            entry("llm", "Answer model", bool(answer.strip()), (answer.strip()[:120] or "Empty reply"), seconds, model_used)
        except SawtivoError as error:
            entry("llm", "Answer model", False, f"{error.message} {error.hint}".strip())

        report["ok"] = all(item["ok"] is not False for item in report["checks"])
        return report


# ============================================================================
# Theme
# ============================================================================

THEME_TOKENS: Tuple[str, ...] = (
    "bg", "surface", "surface_2", "surface_3", "border", "border_strong",
    "text", "text_soft", "text_muted", "accent", "accent_hover", "accent_press",
    "accent_soft", "on_accent", "success", "success_soft", "warn", "warn_soft",
    "danger", "danger_soft", "skeleton_a", "skeleton_b", "chip",
)

THEMES: Dict[str, Dict[str, Any]] = {
    "light": {
        "name": "Daylight",
        "bg": "#FFFFFF",
        "surface": "#F7F9F8",
        "surface_2": "#EDF2EF",
        "surface_3": "#E2EAE5",
        "border": "#DCE5DF",
        "border_strong": "#BECCC5",
        "text": "#0F1613",
        "text_soft": "#36423C",
        "text_muted": "#646F6A",
        "accent": "#0E6B52",
        "accent_hover": "#0B5944",
        "accent_press": "#084334",
        "accent_soft": "#E6F2EC",
        "on_accent": "#FFFFFF",
        "success": "#12724F",
        "success_soft": "#E5F3EC",
        "warn": "#8F5606",
        "warn_soft": "#FAF0DD",
        "danger": "#A8202A",
        "danger_soft": "#FBEBEB",
        "skeleton_a": "#E9EFEC",
        "skeleton_b": "#F9FBFA",
        "chip": "#F0F5F2",
        "dark_titlebar": False,
    },
    "dark": {
        "name": "Midnight",
        "bg": "#0E1311",
        "surface": "#151C18",
        "surface_2": "#1B2420",
        "surface_3": "#232E28",
        "border": "#26322C",
        "border_strong": "#3A4A42",
        "text": "#EDF2EF",
        "text_soft": "#C3CEC8",
        "text_muted": "#8C9B94",
        "accent": "#45D6A6",
        "accent_hover": "#5FE4B7",
        "accent_press": "#31BE92",
        "accent_soft": "#123029",
        "on_accent": "#04241C",
        "success": "#45D6A6",
        "success_soft": "#123029",
        "warn": "#EDB25F",
        "warn_soft": "#2C2316",
        "danger": "#FF8B84",
        "danger_soft": "#2E1A19",
        "skeleton_a": "#1D2622",
        "skeleton_b": "#2B3733",
        "chip": "#1E2723",
        "dark_titlebar": True,
    },
}


def theme_tokens(name: str) -> Dict[str, Any]:
    return dict(THEMES["dark" if str(name).lower() == "dark" else "light"])


class Fonts:
    """Font objects for one theme. Kept together so sizes stay in one place."""

    def __init__(self, dpi_scale: float = 1.0):
        import tkinter.font as tkfont

        families = set(tkfont.families())
        ui = "Segoe UI" if "Segoe UI" in families else "Tahoma"
        mono = "Consolas" if "Consolas" in families else "Courier New"
        display = "Segoe UI Semibold" if "Segoe UI Semibold" in families else ui

        def make(family: str, size: int, weight: str = "normal") -> Any:
            return tkfont.Font(family=family, size=size, weight=weight)

        self.display = make(display, 12, "bold")
        self.title = make(display, 10, "bold")
        self.body = make(ui, 10)
        self.body_bold = make(ui, 10, "bold")
        self.small = make(ui, 9)
        self.small_bold = make(ui, 9, "bold")
        self.eyebrow = make(display, 8, "bold")
        self.answer = make(ui, 12)
        self.mono = make(mono, 9)
        self.button = make(display, 10, "bold")
        self.button_large = make(display, 12, "bold")


# ============================================================================
# Widget toolkit: every control reads its colors from the active theme
# ============================================================================

def rounded_rect(canvas: Any, x1: float, y1: float, x2: float, y2: float, radius: float, **kwargs: Any) -> int:
    radius = max(0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
    points = [
        x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius,
        x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2,
        x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=24, **kwargs)


def draw_icon(canvas: Any, name: str, cx: float, cy: float, size: float, color: str, width: float = 1.6) -> List[int]:
    """Vector icons drawn with canvas primitives so no image assets are needed."""
    s = size / 2.0
    ids: List[int] = []
    if name == "gear":
        ids.append(canvas.create_oval(cx - s * 0.42, cy - s * 0.42, cx + s * 0.42, cy + s * 0.42, outline=color, width=width))
        for step in range(8):
            angle = step * 3.14159265 / 4
            ids.append(canvas.create_line(
                cx + s * 0.62 * __import__("math").cos(angle), cy + s * 0.62 * __import__("math").sin(angle),
                cx + s * 0.95 * __import__("math").cos(angle), cy + s * 0.95 * __import__("math").sin(angle),
                fill=color, width=width, capstyle="round",
            ))
    elif name == "pin":
        ids.append(canvas.create_line(cx - s * 0.6, cy - s * 0.55, cx + s * 0.5, cy - s * 0.55, fill=color, width=width, capstyle="round"))
        ids.append(canvas.create_line(cx - s * 0.15, cy - s * 0.55, cx - s * 0.15, cy + s * 0.1, fill=color, width=width, capstyle="round"))
        ids.append(canvas.create_line(cx + s * 0.1, cy - s * 0.55, cx + s * 0.1, cy + s * 0.1, fill=color, width=width, capstyle="round"))
        ids.append(canvas.create_line(cx + s * 0.1, cy + s * 0.1, cx - s * 0.15, cy + s * 0.1, fill=color, width=width, capstyle="round"))
        ids.append(canvas.create_line(cx - s * 0.02, cy + s * 0.1, cx - s * 0.02, cy + s * 0.85, fill=color, width=width, capstyle="round"))
    elif name == "close":
        ids.append(canvas.create_line(cx - s * 0.55, cy - s * 0.55, cx + s * 0.55, cy + s * 0.55, fill=color, width=width, capstyle="round"))
        ids.append(canvas.create_line(cx + s * 0.55, cy - s * 0.55, cx - s * 0.55, cy + s * 0.55, fill=color, width=width, capstyle="round"))
    elif name == "copy":
        ids.append(canvas.create_rectangle(cx - s * 0.62, cy - s * 0.62, cx + s * 0.2, cy + s * 0.2, outline=color, width=width))
        ids.append(canvas.create_line(cx - s * 0.3, cy + s * 0.2, cx - s * 0.3, cy + s * 0.62, fill=color, width=width))
        ids.append(canvas.create_line(cx - s * 0.3, cy + s * 0.62, cx + s * 0.62, cy + s * 0.62, fill=color, width=width))
        ids.append(canvas.create_line(cx + s * 0.62, cy + s * 0.62, cx + s * 0.62, cy - s * 0.3, fill=color, width=width))
        ids.append(canvas.create_line(cx + s * 0.62, cy - s * 0.3, cx + s * 0.2, cy - s * 0.3, fill=color, width=width))
    elif name == "refresh":
        ids.append(canvas.create_arc(cx - s * 0.7, cy - s * 0.7, cx + s * 0.7, cy + s * 0.7, start=40, extent=280, style="arc", outline=color, width=width))
        ids.append(canvas.create_polygon(cx + s * 0.7, cy - s * 0.85, cx + s * 0.95, cy - s * 0.2, cx + s * 0.32, cy - s * 0.3, fill=color, outline=color))
    elif name == "check":
        ids.append(canvas.create_line(cx - s * 0.5, cy + s * 0.02, cx - s * 0.12, cy + s * 0.45, cx + s * 0.55, cy - s * 0.45, fill=color, width=width + 0.4, capstyle="round", joinstyle="round"))
    elif name == "chevron":
        ids.append(canvas.create_line(cx - s * 0.45, cy - s * 0.25, cx, cy + s * 0.3, cx + s * 0.45, cy - s * 0.25, fill=color, width=width, capstyle="round", joinstyle="round"))
    elif name == "minus":
        ids.append(canvas.create_line(cx - s * 0.6, cy, cx + s * 0.6, cy, fill=color, width=width, capstyle="round"))
    elif name == "left":
        ids.append(canvas.create_line(cx + s * 0.22, cy - s * 0.42, cx - s * 0.24, cy, cx + s * 0.22, cy + s * 0.42, fill=color, width=width, capstyle="round", joinstyle="round"))
    elif name == "right":
        ids.append(canvas.create_line(cx - s * 0.22, cy - s * 0.42, cx + s * 0.24, cy, cx - s * 0.22, cy + s * 0.42, fill=color, width=width, capstyle="round", joinstyle="round"))
    elif name == "wave":
        for offset, height in ((-0.55, 0.35), (-0.18, 0.72), (0.18, 0.95), (0.55, 0.5)):
            x = cx + s * offset
            ids.append(canvas.create_line(x, cy - s * height, x, cy + s * height, fill=color, width=width + 0.4, capstyle="round"))
    elif name == "dot":
        ids.append(canvas.create_oval(cx - s * 0.4, cy - s * 0.4, cx + s * 0.4, cy + s * 0.4, fill=color, outline=""))
    elif name == "external":
        ids.append(canvas.create_line(cx - s * 0.5, cy + s * 0.5, cx + s * 0.45, cy - s * 0.45, fill=color, width=width, capstyle="round"))
        ids.append(canvas.create_line(cx - s * 0.05, cy - s * 0.55, cx + s * 0.55, cy - s * 0.55, cx + s * 0.55, cy + s * 0.05, fill=color, width=width, capstyle="round", joinstyle="round"))
        ids.append(canvas.create_line(cx - s * 0.55, cy - s * 0.2, cx - s * 0.55, cy + s * 0.55, cx + s * 0.2, cy + s * 0.55, fill=color, width=width, capstyle="round", joinstyle="round"))
    elif name == "trash":
        ids.append(canvas.create_line(cx - s * 0.55, cy - s * 0.42, cx + s * 0.55, cy - s * 0.42, fill=color, width=width, capstyle="round"))
        ids.append(canvas.create_rectangle(cx - s * 0.4, cy - s * 0.42, cx + s * 0.4, cy + s * 0.6, outline=color, width=width))
        ids.append(canvas.create_line(cx - s * 0.18, cy - s * 0.5, cx + s * 0.18, cy - s * 0.5, fill=color, width=width, capstyle="round"))
    elif name == "speaker":
        ids.append(canvas.create_polygon(
            cx - s * 0.62, cy - s * 0.24, cx - s * 0.22, cy - s * 0.24, cx + s * 0.2, cy - s * 0.62,
            cx + s * 0.2, cy + s * 0.62, cx - s * 0.22, cy + s * 0.24, cx - s * 0.62, cy + s * 0.24,
            fill=color, outline=color,
        ))
        ids.append(canvas.create_arc(cx - s * 0.1, cy - s * 0.38, cx + s * 0.72, cy + s * 0.38, start=-55, extent=110, style="arc", outline=color, width=width))
        ids.append(canvas.create_arc(cx - s * 0.1, cy - s * 0.18, cx + s * 1.0, cy + s * 0.18, start=-50, extent=100, style="arc", outline=color, width=width))
    elif name == "stop":
        ids.append(canvas.create_rectangle(cx - s * 0.42, cy - s * 0.42, cx + s * 0.42, cy + s * 0.42, fill=color, outline=color))
    return ids


class Tooltip:
    """Hover hint with a short delay. Themed, non intrusive, never clips the screen."""

    def __init__(self, widget: Any, text: str, theme: Dict[str, Any], fonts: Fonts, delay: int = 420):
        self.widget = widget
        self.text = text
        self.theme = theme
        self.fonts = fonts
        self.delay = delay
        self._job: Optional[str] = None
        self._window: Optional[Any] = None
        for sequence in ("<Enter>", "<Leave>", "<ButtonPress>", "<Destroy>"):
            widget.bind(sequence, self._on_event, add="+")

    def _on_event(self, event: Any) -> None:
        if event.type == "7":  # Enter
            self._schedule()
        else:
            self.hide()

    def _schedule(self) -> None:
        self.hide()
        try:
            self._job = self.widget.after(self.delay, self.show)
        except Exception:
            self._job = None

    def show(self) -> None:
        if self._window is not None or not self.widget.winfo_exists():
            return
        try:
            import tkinter as tk

            window = tk.Toplevel(self.widget)
            window.wm_overrideredirect(True)
            window.configure(bg=self.theme["border_strong"])
            label = tk.Label(
                window, text=self.text, font=self.fonts.small, justify="left",
                bg=self.theme["surface"], fg=self.theme["text"], padx=9, pady=6,
                wraplength=280,
            )
            label.pack(padx=1, pady=1)
            window.update_idletasks()
            x = self.widget.winfo_rootx() + self.widget.winfo_width() // 2 - window.winfo_width() // 2
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 8
            screen_w = self.widget.winfo_screenwidth()
            screen_h = self.widget.winfo_screenheight()
            x = int(clamp(x, 8, max(8, screen_w - window.winfo_width() - 8)))
            if y + window.winfo_height() > screen_h - 8:
                y = self.widget.winfo_rooty() - window.winfo_height() - 8
            window.geometry(f"+{int(x)}+{int(y)}")
            self._window = window
        except Exception:
            self._window = None

    def hide(self) -> None:
        if self._job is not None:
            try:
                self.widget.after_cancel(self._job)
            except Exception:
                pass
            self._job = None
        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                pass
            self._window = None

    def update_text(self, text: str) -> None:
        self.text = text


class CanvasButton(tk.Canvas):
    """Rounded, theme aware button drawn on a canvas.

    Supports three visual kinds (primary, secondary, ghost), an optional vector icon,
    a shortcut chip, disabled state, keyboard activation and its own tooltip.
    """

    def __init__(
        self,
        parent: Any,
        text: str,
        command: Optional[Callable[[], None]],
        app: Any,
        kind: str = "primary",
        height: int = 40,
        icon: str = "",
        chip: str = "",
        tooltip: str = "",
        font: Any = None,
        padx: int = 18,
        radius: int = 10,
        width: Optional[int] = None,
    ):
        import tkinter as tk

        self.app = app
        self.theme = app.theme
        self.text = text
        self.kind = kind
        self.command = command
        self.icon = icon
        self.chip = chip
        self.font = font or app.fonts.button
        self.padx = padx
        self.radius = radius
        self._hover = False
        self._pressed = False
        self._enabled = True
        self._focused = False
        self._fixed_width = width

        parent_bg = app.theme["bg"]
        super().__init__(
            parent, height=height, bg=parent_bg, highlightthickness=0, bd=0,
            takefocus=1, cursor="hand2" if command else "arrow",
        )
        self._height = height
        self.configure(width=width if width else self._natural_width())
        if tooltip:
            self.tooltip = Tooltip(self, tooltip, app.theme, app.fonts)
        else:
            self.tooltip = None
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", self._on_focus)
        self.bind("<FocusOut>", self._on_blur)
        self.bind("<Return>", lambda _e: self.invoke())
        self.bind("<space>", lambda _e: self.invoke())
        self.bind("<Configure>", lambda _e: self.redraw())
        self.after(0, self.redraw)

    # -- state --------------------------------------------------------------
    def invoke(self) -> None:
        if self._enabled and self.command:
            self.command()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self.configure(cursor="hand2" if (enabled and self.command) else "arrow")
        self.redraw()

    def set_text(self, text: str) -> None:
        self.text = text
        if not self._fixed_width:
            try:
                self.configure(width=self._natural_width())
            except Exception:
                pass
        self.redraw()

    def _natural_width(self) -> int:
        """Width the button needs for its own label, so rows stay even."""
        try:
            text_width = self.font.measure(self.text)
        except Exception:
            text_width = len(self.text) * 8
        total = text_width + self.padx * 2
        if self.icon:
            total += 22
        if self.chip:
            try:
                total += self.app.fonts.eyebrow.measure(self.chip.upper()) + 26
            except Exception:
                total += 60
        return max(46, int(total))

    def set_theme(self, theme: Dict[str, Any]) -> None:
        self.theme = theme
        try:
            self.configure(bg=theme["bg"])
        except Exception:
            self.configure(bg=theme["surface"])
        if self.tooltip:
            self.tooltip.theme = theme
        self.redraw()

    # -- input --------------------------------------------------------------
    def _on_enter(self, _event: Any) -> None:
        self._hover = True
        self.redraw()

    def _on_leave(self, _event: Any) -> None:
        self._hover = False
        self._pressed = False
        self.redraw()

    def _on_press(self, _event: Any) -> None:
        if not self._enabled:
            return
        self._pressed = True
        self.focus_set()
        self.redraw()

    def _on_release(self, _event: Any) -> None:
        was_pressed = self._pressed
        self._pressed = False
        self.redraw()
        if was_pressed and self._inside():
            self.invoke()

    def _inside(self) -> bool:
        try:
            x, y = self.winfo_pointerxy()
            return (self.winfo_rootx() <= x <= self.winfo_rootx() + self.winfo_width()
                    and self.winfo_rooty() <= y <= self.winfo_rooty() + self.winfo_height())
        except Exception:
            return True

    def _on_focus(self, _event: Any) -> None:
        self._focused = True
        self.redraw()

    def _on_blur(self, _event: Any) -> None:
        self._focused = False
        self.redraw()

    # -- paint --------------------------------------------------------------
    def _colors(self) -> Tuple[str, str, str]:
        theme = self.theme
        if self.kind == "primary":
            fill = theme["accent"]
            if not self._enabled:
                fill = theme["surface_3"]
            elif self._pressed:
                fill = theme["accent_press"]
            elif self._hover:
                fill = theme["accent_hover"]
            fg = theme["on_accent"] if self._enabled else theme["text_muted"]
            return fill, fg, fill
        if self.kind == "secondary":
            fill = theme["chip"]
            if not self._enabled:
                fill = theme["surface"]
            elif self._pressed:
                fill = theme["surface_3"]
            elif self._hover:
                fill = theme["surface_2"]
            return fill, theme["text"] if self._enabled else theme["text_muted"], theme["border"]
        if self.kind == "danger":
            fill = theme["danger_soft"] if not self._pressed else mix(theme["danger_soft"], theme["danger"], 0.15)
            if self._hover:
                fill = mix(theme["danger_soft"], theme["danger"], 0.08)
            return fill, theme["danger"], mix(theme["danger_soft"], theme["danger"], 0.22)
        # ghost
        fill = theme["bg"]
        if not self._enabled:
            fill = theme["bg"]
        elif self._pressed:
            fill = theme["surface_2"]
        elif self._hover:
            fill = theme["surface"]
        return fill, theme["text_soft"] if self._enabled else theme["text_muted"], fill

    def redraw(self) -> None:
        try:
            width = self.winfo_width()
            height = self.winfo_height()
        except Exception:
            return
        if width <= 1:
            width = int(self.cget("width")) if self.cget("width") else 160
        if height <= 1:
            height = self._height
        self.delete("all")
        fill, fg, border = self._colors()
        rounded_rect(self, 1, 1, width - 1, height - 1, self.radius, fill=fill, outline=border)
        if self._focused:
            rounded_rect(self, 3, 3, width - 3, height - 3, max(2, self.radius - 2), fill="", outline=fg, width=1)

        has_chip = bool(self.chip) and width > 240
        try:
            text_width_estimate = self.font.measure(self.text)
        except Exception:
            text_width_estimate = len(self.text) * 8
        icon_space = 20 if self.icon else 0
        content_w = text_width_estimate + icon_space + (self.font.measure(self.chip) + 26 if has_chip else 0)
        start_x = (width - content_w) / 2
        cx_text = start_x + icon_space + text_width_estimate / 2
        if not has_chip:
            cx_text = width / 2 + (icon_space / 2 if self.icon else 0)
        if self.icon:
            draw_icon(self, self.icon, start_x + 7, height / 2, 14, fg, 1.7)
        self.create_text(cx_text, height / 2, text=self.text, fill=fg, font=self.font, anchor="center")
        if has_chip:
            chip_font = self.app.fonts.eyebrow
            chip_text = self.chip.upper()
            chip_w = chip_font.measure(chip_text) + 14
            chip_x = min(width - chip_w - 10, cx_text + text_width_estimate / 2 + 14)
            chip_fill = mix(fill, fg, 0.16) if self.kind == "primary" else self.app.theme["surface_2"]
            rounded_rect(self, chip_x, height / 2 - 9, chip_x + chip_w, height / 2 + 9, 5, fill=chip_fill, outline=chip_fill)
            self.create_text(chip_x + chip_w / 2, height / 2, text=chip_text, fill=fg, font=chip_font, anchor="center")


class IconButton(tk.Canvas):
    """Square icon-only button with hover fill and tooltip."""

    def __init__(
        self, parent: Any, icon: str, command: Optional[Callable[[], None]], app: Any,
        tooltip: str = "", size: int = 30, icon_size: float = 15, active: bool = False,
    ):
        import tkinter as tk

        self.app = app
        self.theme = app.theme
        self.icon = icon
        self.command = command
        self.tooltip_text = tooltip
        self.icon_size = icon_size
        self._hover = False
        self._pressed = False
        self._focused = False
        self._active = active
        self._enabled = True
        super().__init__(parent, width=size, height=size, bg=app.theme["bg"], highlightthickness=0, bd=0, takefocus=1, cursor="hand2")
        self.tooltip = Tooltip(self, tooltip, app.theme, app.fonts) if tooltip else None
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<FocusIn>", lambda _e: self._focus(True))
        self.bind("<FocusOut>", lambda _e: self._focus(False))
        self.bind("<Return>", lambda _e: self.command and self.command())
        self.bind("<space>", lambda _e: self.command and self.command())
        self.bind("<Configure>", lambda _e: self.redraw())
        self.after(0, self.redraw)

    def _set_hover(self, value: bool) -> None:
        self._hover = value
        self.redraw()

    def _press(self, _event: Any) -> None:
        self._pressed = True
        self.focus_set()
        self.redraw()

    def _release(self, _event: Any) -> None:
        was = self._pressed
        self._pressed = False
        self.redraw()
        if was and self._enabled and self.command:
            self.command()

    def _focus(self, value: bool) -> None:
        self._focused = value
        self.redraw()

    def set_active(self, active: bool, tooltip: Optional[str] = None) -> None:
        self._active = active
        if tooltip and self.tooltip:
            self.tooltip.update_text(tooltip)
        self.redraw()

    def set_theme(self, theme: Dict[str, Any]) -> None:
        self.theme = theme
        try:
            self.configure(bg=theme["bg"])
        except Exception:
            self.configure(bg=theme["surface"])
        if self.tooltip:
            self.tooltip.theme = theme
        self.redraw()

    def redraw(self) -> None:
        try:
            width, height = self.winfo_width(), self.winfo_height()
        except Exception:
            return
        if width <= 1:
            width = height = 30
        self.delete("all")
        theme = self.theme
        fill = theme["bg"]
        if self._active:
            fill = theme["accent_soft"]
        elif self._pressed:
            fill = theme["surface_3"]
        elif self._hover:
            fill = theme["surface_2"]
        rounded_rect(self, 1, 1, width - 1, height - 1, 8, fill=fill, outline=fill)
        color = theme["accent"] if self._active else (theme["text_soft"] if self._enabled else theme["text_muted"])
        draw_icon(self, self.icon, width / 2, height / 2, self.icon_size, color, 1.6)
        if self._focused:
            rounded_rect(self, 1, 1, width - 1, height - 1, 8, fill="", outline=theme["accent"], width=1)


class LevelMeter(tk.Canvas):
    """Six bar speaker activity meter."""

    BARS = 6

    def __init__(self, parent: Any, app: Any, width: int = 46, height: int = 22, tooltip: str = ""):
        import tkinter as tk

        self.app = app
        self.theme = app.theme
        self._level = 0.0
        self._active = True
        super().__init__(parent, width=width, height=height, bg=app.theme["bg"], highlightthickness=0, bd=0)
        if tooltip:
            self.tooltip = Tooltip(self, tooltip, app.theme, app.fonts)
        self.bind("<Configure>", lambda _e: self.redraw())
        self.after(0, self.redraw)

    def set_level(self, level: float) -> None:
        if abs(level - self._level) > 0.01:
            self._level = level
            self.redraw()

    def set_active(self, active: bool) -> None:
        if active != self._active:
            self._active = active
            self.redraw()

    def set_theme(self, theme: Dict[str, Any]) -> None:
        self.theme = theme
        self.configure(bg=theme["bg"])
        if getattr(self, "tooltip", None):
            self.tooltip.theme = theme
        self.redraw()

    def redraw(self) -> None:
        try:
            width, height = self.winfo_width(), self.winfo_height()
        except Exception:
            return
        if width <= 1:
            width, height = 46, 22
        self.delete("all")
        gap = 3.0
        bar_w = max(2.0, (width - gap * (self.BARS - 1)) / self.BARS)
        active_bars = int(round(clamp(self._level * 3.4, 0, 1) * self.BARS)) if self._active else 0
        for index in range(self.BARS):
            x1 = index * (bar_w + gap)
            fraction = 0.35 + 0.65 * (index + 1) / self.BARS
            bar_h = height * fraction
            y1 = (height - bar_h) / 2
            if index < active_bars:
                color = self.theme["accent"]
            else:
                color = self.theme["border_strong"] if self._active else self.theme["border"]
            rounded_rect(self, x1, y1, x1 + bar_w, y1 + bar_h, min(bar_w / 2, 2.5), fill=color, outline=color)


class StatusBar:
    """Status strip with a state dot, a label, and right aligned metrics."""

    def __init__(self, parent: Any, app: Any):
        import tkinter as tk

        self.app = app
        self.theme = app.theme
        self.state = "starting"
        self.message = "Starting"
        self.metrics = ""
        self._pulse = 0.0
        self._job: Optional[str] = None
        self._click: Optional[Callable[[], None]] = None

        self.frame = tk.Frame(parent, bg=app.theme["bg"])
        self.canvas = tk.Canvas(self.frame, height=28, bg=app.theme["bg"], highlightthickness=0, bd=0, takefocus=0)
        self.label = tk.Label(self.frame, text="Starting", font=app.fonts.small, bg=app.theme["bg"], fg=app.theme["text_soft"], anchor="w")
        self.right = tk.Label(self.frame, text="", font=app.fonts.small, bg=app.theme["bg"], fg=app.theme["text_muted"], anchor="e")
        self.right.pack(side="right", padx=(8, 2))
        self.label.pack(side="left", fill="x", expand=True)
        self.canvas.pack(side="left", padx=(2, 7))
        self.canvas.configure(width=20)
        self.canvas.bind("<Configure>", lambda _e: self.redraw())
        self.after_start()

    def after_start(self) -> None:
        self._tick()

    def configure_click(self, callback: Callable[[], None], tooltip: str) -> None:
        self._click = callback
        for widget in (self.frame, self.label, self.canvas, self.right):
            widget.configure(cursor="hand2")
            widget.bind("<ButtonRelease-1>", lambda _e: callback())
        self.tooltip = Tooltip(self.frame, tooltip, self.theme, self.app.fonts)

    def set(self, state: str, message: str, metrics: Optional[str] = None) -> None:
        self.state = state
        self.message = message
        if metrics is not None:
            self.metrics = metrics
        try:
            self.label.configure(text=message, fg=self._label_color())
            self.right.configure(text=self.metrics)
        except Exception:
            pass
        self.redraw()

    def _label_color(self) -> str:
        if self.state == "error":
            return self.theme["danger"]
        if self.state in ("ready", "listening"):
            return self.theme["text_soft"]
        return self.theme["text_soft"]

    def _dot_color(self) -> str:
        return {
            "listening": self.theme["accent"],
            "processing": self.theme["warn"],
            "ready": self.theme["success"],
            "error": self.theme["danger"],
            "paused": self.theme["text_muted"],
            "reconnecting": self.theme["warn"],
            "starting": self.theme["text_muted"],
        }.get(self.state, self.theme["text_muted"])

    def set_theme(self, theme: Dict[str, Any]) -> None:
        self.theme = theme
        self.frame.configure(bg=theme["bg"])
        self.canvas.configure(bg=theme["bg"])
        self.label.configure(bg=theme["bg"], fg=self._label_color())
        self.right.configure(bg=theme["bg"], fg=theme["text_muted"])
        if getattr(self, "tooltip", None):
            self.tooltip.theme = theme
        self.redraw()

    def redraw(self) -> None:
        try:
            height = self._dot_size()
            self.canvas.delete("all")
            cy = 14
            radius = 4.0
            if self.state in ("processing", "reconnecting"):
                halo = radius + 2.4 + 1.2 * (0.5 + 0.5 * __import__("math").sin(self._pulse))
                self.canvas.create_oval(6 - halo, cy - halo, 6 + halo, cy + halo, outline="", fill=mix(self.theme["bg"], self._dot_color(), 0.22))
            self.canvas.create_oval(6 - radius, cy - radius, 6 + radius, cy + radius, outline="", fill=self._dot_color())
        except Exception:
            pass

    def _dot_size(self) -> int:
        return 28

    def _tick(self) -> None:
        self._pulse += 0.18
        if self.state in ("processing", "reconnecting"):
            self.redraw()
        try:
            self._job = self.app.root.after(70, self._tick)
        except Exception:
            self._job = None


class Skeleton(tk.Canvas):
    """Loading placeholder with a travelling shimmer. Replaces the answer while working."""

    SEGMENTS = 26

    def __init__(self, parent: Any, app: Any, height: int = 120):
        import tkinter as tk

        self.app = app
        self.theme = app.theme
        self._phase = 0.0
        self._running = False
        self._job: Optional[str] = None
        super().__init__(parent, bg=app.theme["surface"], highlightthickness=0, bd=0, height=height)
        self.bind("<Configure>", lambda _e: self.redraw())

    def start(self) -> None:
        self._running = True
        self._phase = 0.0
        self._animate()

    def stop(self) -> None:
        self._running = False
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
            self._job = None

    def set_theme(self, theme: Dict[str, Any]) -> None:
        self.theme = theme
        self.configure(bg=theme["surface"])
        self.redraw()

    def _animate(self) -> None:
        if not self._running:
            return
        self._phase = (self._phase + 0.055) % 1.6
        self.redraw()
        try:
            self._job = self.after(48, self._animate)
        except Exception:
            self._job = None

    def redraw(self) -> None:
        try:
            width, height = self.winfo_width(), self.winfo_height()
        except Exception:
            return
        if width <= 1:
            return
        self.delete("all")
        bars = [(0.94, 10), (0.88, 10), (0.72, 10), (0.46, 10)]
        y = 18
        theme = self.theme
        for row, (fraction, bar_height) in enumerate(bars):
            bar_w = (width - 36) * fraction
            if bar_w <= 0:
                continue
            segments = max(6, int(bar_w / 14))
            seg_w = bar_w / segments
            for segment in range(segments):
                distance = abs((segment / max(1, segments - 1)) - (self._phase / 1.6))
                glow = max(0.0, 1.0 - distance * 2.4)
                color = mix(theme["skeleton_a"], theme["skeleton_b"], glow)
                x1 = 18 + segment * seg_w
                self.create_rectangle(
                    x1, y, x1 + seg_w - 1.5, y + bar_height,
                    fill=color, outline=color,
                )
            y += bar_height + 14
        # Small footer hint so the wait feels intentional.
        self.create_text(18, y + 2, text="Reading the call and checking your knowledge base", anchor="nw", fill=theme["text_muted"], font=self.app.fonts.small)


class ToggleSwitch(tk.Canvas):
    """Pill switch with a sliding knob and an optional label."""

    def __init__(self, parent: Any, app: Any, value: bool, command: Callable[[bool], None], tooltip: str = ""):
        import tkinter as tk

        self.app = app
        self.theme = app.theme
        self.value = bool(value)
        self.command = command
        self._hover = False
        self._focused = False
        super().__init__(parent, width=40, height=22, bg=app.theme["surface"], highlightthickness=0, bd=0, takefocus=1, cursor="hand2")
        self.tooltip = Tooltip(self, tooltip, app.theme, app.fonts) if tooltip else None
        self.bind("<ButtonRelease-1>", lambda _e: self.toggle())
        self.bind("<Return>", lambda _e: self.toggle())
        self.bind("<space>", lambda _e: self.toggle())
        self.bind("<Enter>", lambda _e: self._hovering(True))
        self.bind("<Leave>", lambda _e: self._hovering(False))
        self.bind("<FocusIn>", lambda _e: self._focus(True))
        self.bind("<FocusOut>", lambda _e: self._focus(False))
        self.bind("<Configure>", lambda _e: self.redraw())
        self.after(0, self.redraw)

    def _hovering(self, value: bool) -> None:
        self._hover = value
        self.redraw()

    def _focus(self, value: bool) -> None:
        self._focused = value
        self.redraw()

    def toggle(self) -> None:
        self.value = not self.value
        self.redraw()
        self.command(self.value)

    def set_value(self, value: bool) -> None:
        self.value = bool(value)
        self.redraw()

    def set_theme(self, theme: Dict[str, Any]) -> None:
        self.theme = theme
        self.configure(bg=theme["surface"])
        if self.tooltip:
            self.tooltip.theme = theme
        self.redraw()

    def redraw(self) -> None:
        try:
            width, height = self.winfo_width(), self.winfo_height()
        except Exception:
            return
        if width <= 1:
            return
        self.delete("all")
        theme = self.theme
        track = theme["accent"] if self.value else theme["border_strong"]
        if self._hover:
            track = theme["accent_hover"] if self.value else mix(theme["border_strong"], theme["text_muted"], 0.3)
        rounded_rect(self, 1, 3, width - 1, height - 3, (height - 6) / 2, fill=track, outline=track)
        knob = height - 10
        cx = width - knob / 2 - 5 if self.value else knob / 2 + 5
        self.create_oval(cx - knob / 2, height / 2 - knob / 2, cx + knob / 2, height / 2 + knob / 2, fill=theme["bg"], outline=theme["bg"])
        if self._focused:
            self.create_oval(1, 1, width - 1, height - 1, outline=theme["accent"], width=1)


class CheckRow:
    """Checkbox row that accepts rich mouse and keyboard input."""

    def __init__(self, parent: Any, app: Any, text: str, value: bool, command: Callable[[bool], None], link: Optional[Callable[[], None]] = None, link_text: str = "Read"):
        import tkinter as tk

        self.app = app
        self.theme = app.theme
        self.value = bool(value)
        self.command = command
        self.text = text
        self.link = link
        self._hover = False
        self._focused = False
        self.frame = tk.Frame(parent, bg=app.theme["bg"])
        self.canvas = tk.Canvas(self.frame, width=20, height=20, bg=app.theme["bg"], highlightthickness=0, bd=0, takefocus=1, cursor="hand2")
        self.canvas.pack(side="left", pady=(1, 0))
        self.label = tk.Label(self.frame, text=text, font=app.fonts.body, bg=app.theme["bg"], fg=app.theme["text"], anchor="w", justify="left", cursor="hand2")
        self.label.pack(side="left", padx=(9, 0), fill="x", expand=True)
        self.link_button: Optional[CanvasButton] = None
        if link:
            self.link_button = CanvasButton(self.frame, link_text, link, app, kind="ghost", height=24, padx=8, radius=6, font=app.fonts.small_bold)
            self.link_button.pack(side="right", padx=(6, 0))
        self.canvas.bind("<ButtonRelease-1>", lambda _e: self.toggle())
        self.label.bind("<ButtonRelease-1>", lambda _e: self.toggle())
        self.label.bind("<Enter>", lambda _e: self._set_hover(True))
        self.label.bind("<Leave>", lambda _e: self._set_hover(False))
        self.canvas.bind("<Enter>", lambda _e: self._set_hover(True))
        self.canvas.bind("<Leave>", lambda _e: self._set_hover(False))
        self.canvas.bind("<Return>", lambda _e: self.toggle())
        self.canvas.bind("<space>", lambda _e: self.toggle())
        self.canvas.bind("<FocusIn>", lambda _e: self._focus(True))
        self.canvas.bind("<FocusOut>", lambda _e: self._focus(False))
        self.canvas.bind("<Configure>", lambda _e: self.redraw())
        self.canvas.after(0, self.redraw)

    def _set_hover(self, value: bool) -> None:
        self._hover = value
        self.redraw()

    def _focus(self, value: bool) -> None:
        self._focused = value
        self.redraw()

    def toggle(self) -> None:
        self.value = not self.value
        self.redraw()
        self.command(self.value)

    def set_value(self, value: bool, notify: bool = False) -> None:
        self.value = bool(value)
        self.redraw()
        if notify:
            self.command(self.value)

    def set_theme(self, theme: Dict[str, Any]) -> None:
        self.theme = theme
        self.frame.configure(bg=theme["bg"])
        self.canvas.configure(bg=theme["bg"])
        self.label.configure(bg=theme["bg"], fg=theme["text"])
        if self.link_button:
            self.link_button.set_theme(theme)
        self.redraw()

    def redraw(self) -> None:
        self.canvas.delete("all")
        theme = self.theme
        fill = theme["accent"] if self.value else theme["bg"]
        outline = theme["accent"] if self.value else (theme["accent"] if self._hover else theme["border_strong"])
        rounded_rect(self.canvas, 1, 1, 19, 19, 5, fill=fill, outline=outline, width=1.4)
        if self.value:
            draw_icon(self.canvas, "check", 10, 10, 11, theme["on_accent"], 2.0)
        if self._focused:
            rounded_rect(self.canvas, 0, 0, 20, 20, 6, fill="", outline=theme["accent"], width=1)


# ============================================================================
# Shared window helpers
# ============================================================================

class LookBook:
    """Remembers widget option to theme token mappings so a theme change is exact."""

    def __init__(self, theme: Dict[str, Any], fonts: Fonts):
        self.theme = theme
        self.fonts = fonts
        self._entries: List[Tuple[Any, Dict[str, str]]] = []

    def add(self, widget: Any, **mapping: str) -> Any:
        self._entries.append((widget, mapping))
        return widget

    def clear(self) -> None:
        self._entries.clear()

    def prune(self) -> None:
        alive: List[Tuple[Any, Dict[str, str]]] = []
        for widget, mapping in self._entries:
            try:
                if widget.winfo_exists():
                    alive.append((widget, mapping))
            except Exception:
                continue
        self._entries = alive

    def apply(self, theme: Dict[str, Any], fonts: Fonts) -> None:
        self.theme = theme
        self.fonts = fonts
        self.prune()
        for widget, mapping in self._entries:
            options: Dict[str, Any] = {}
            for option, token in mapping.items():
                if option == "font":
                    options["font"] = getattr(fonts, token, fonts.body)
                elif token in theme:
                    options[option] = theme[token]
            if not options:
                continue
            try:
                widget.configure(**options)
            except Exception:
                pass


class ReadOnlyText(tk.Text):
    """Selectable, copyable text that refuses edits. Keeps normal state so selection works."""

    ALLOWED_KEYS = {"Left", "Right", "Up", "Down", "Home", "End", "Prior", "Next", "Shift_L", "Shift_R", "Control_L", "Control_R"}

    def __init__(self, parent: Any, app: Any, **kwargs: Any):
        self.app = app
        super().__init__(
            parent,
            wrap=kwargs.pop("wrap", "word"),
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=0,
            pady=0,
            spacing1=1,
            spacing3=3,
            cursor="xterm",
            takefocus=1,
            **kwargs,
        )
        self.bind("<Key>", self._block_edits)
        self.bind("<<Paste>>", lambda _e: "break")
        self.bind("<<Cut>>", lambda _e: "break")
        self._menu = tk.Menu(self, tearoff=0)
        self.bind("<Button-3>", self._popup)

    def _block_edits(self, event: Any) -> Optional[str]:
        if event.keysym in self.ALLOWED_KEYS:
            return None
        if (event.state & 0x4) and event.keysym.lower() in ("c", "a"):
            return None
        return "break"

    def _popup(self, event: Any) -> None:
        theme = self.app.theme
        self._menu.configure(bg=theme["surface"], fg=theme["text"], activebackground=theme["accent_soft"], activeforeground=theme["text"], bd=1, relief="solid")
        self._menu.delete(0, "end")
        self._menu.add_command(label="Copy", command=lambda: self.event_generate("<<Copy>>"))
        self._menu.add_command(label="Select all", command=lambda: self.tag_add("sel", "1.0", "end-1c"))
        try:
            self._menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._menu.grab_release()

    def set_text(self, text: str, color: Optional[str] = None) -> None:
        self.configure(state="normal")
        self.delete("1.0", "end")
        self.insert("1.0", text)
        if color:
            self.configure(fg=color)
        self.yview_moveto(0)

    def set_editable_style(self, editable: bool) -> None:
        self.configure(cursor="xterm" if editable else "arrow")


# ============================================================================
# Hotkey helpers
# ============================================================================

_MODIFIERS = {
    "ctrl": "<ctrl>", "control": "<ctrl>", "shift": "<shift>", "alt": "<alt>",
    "win": "<cmd>", "super": "<cmd>", "meta": "<cmd>",
}
_NAMED_KEYS = {
    "space": "<space>", "tab": "<tab>", "enter": "<enter>", "return": "<enter>",
    "esc": "<esc>", "escape": "<esc>", "up": "<up>", "down": "<down>",
    "left": "<left>", "right": "<right>", "home": "<home>", "end": "<end>",
    "insert": "<insert>", "delete": "<delete>", "backspace": "<backspace>",
}


def humanize_hotkey(combo: str) -> str:
    parts = [part.strip() for part in str(combo or "").split("+") if part.strip()]
    label = {"ctrl": "Ctrl", "control": "Ctrl", "shift": "Shift", "alt": "Alt", "win": "Win", "super": "Win", "meta": "Win"}
    rendered = [label.get(part.lower(), part.upper() if len(part) == 1 else part.capitalize()) for part in parts]
    return " + ".join(rendered)


def to_pynput_hotkey(combo: str) -> str:
    parts = [part.strip().lower() for part in str(combo or "").split("+") if part.strip()]
    if not parts:
        raise ValueError("Hotkey is empty")
    modifiers = [_MODIFIERS[part] for part in parts[:-1] if part in _MODIFIERS]
    key = parts[-1]
    if key in _MODIFIERS:
        raise ValueError("Hotkey needs a normal key at the end")
    if len(key) == 1:
        token = key
    elif key in _NAMED_KEYS:
        token = _NAMED_KEYS[key]
    elif re.fullmatch(r"f\d{1,2}", key):
        token = f"<{key}>"
    else:
        token = f"<{key}>"
    if not modifiers:
        raise ValueError("Hotkey needs at least one modifier such as Ctrl or Shift")
    return "+".join(modifiers + [token])


def split_hotkey(combo: str) -> Tuple[Tuple[str, ...], str]:
    """Return (modifiers, key) for a combo such as ctrl+shift+a."""
    parts = [part.strip().lower() for part in str(combo or "").split("+") if part.strip()]
    if not parts:
        raise ValueError("Hotkey is empty")
    if parts[-1] in _MODIFIERS:
        raise ValueError("Hotkey needs a normal key at the end")
    modifiers = tuple(parts[:-1])
    for part in modifiers:
        if part not in _MODIFIERS:
            raise ValueError(f"Unsupported modifier: {part}")
    if not modifiers:
        raise ValueError("Hotkey needs at least one modifier such as Ctrl or Shift")
    return modifiers, parts[-1]


_KEY_CODES = {
    "space": 0x20, "tab": 0x09, "enter": 0x0D, "return": 0x0D, "esc": 0x1B,
    "escape": 0x1B, "backspace": 0x08, "tab": 0x09, "insert": 0x2D,
    "delete": 0x2E, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
}


def hotkey_key_code(key: str) -> Optional[int]:
    """Windows virtual key code for the non modifier half of a combo."""
    if len(key) == 1 and key.isalnum():
        return ord(key.upper())
    if key in _KEY_CODES:
        return _KEY_CODES[key]
    match = re.fullmatch(r"f(\d{1,2})", key)
    if match and 1 <= int(match.group(1)) <= 24:
        return 0x6F + int(match.group(1))
    return None


class HotkeyWatcher:
    """Global shortcut that matches key codes instead of characters.

    pynput's own combination helper compares the character a key produces.
    Windows reports Ctrl+Shift+A as the control character \\x01, so a letter
    shortcut never matched. Comparing virtual key codes keeps the shortcut
    working with every modifier, layout and keyboard language.
    """

    def __init__(self, combo: str, callback: Callable[[], None]):
        self.modifiers, self.key = split_hotkey(combo)
        self.code = hotkey_key_code(self.key)
        if self.code is None:
            raise ValueError(f"Unsupported key: {self.key}")
        self.callback = callback
        self.listener: Any = None
        self._held: set = set()
        self.daemon = True

    @staticmethod
    def _modifier_of(key: Any) -> Optional[str]:
        from pynput import keyboard

        for name, keys in (
            ("ctrl", (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r)),
            ("shift", (keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r)),
            ("alt", (keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr)),
            ("win", (keyboard.Key.cmd, keyboard.Key.cmd_l, keyboard.Key.cmd_r)),
        ):
            if key in keys:
                return name
        return None

    @staticmethod
    def _code_of(key: Any) -> Optional[int]:
        code = getattr(key, "vk", None)
        if code is None:
            value = getattr(key, "value", None)
            code = getattr(value, "vk", None)
        return code

    def _on_press(self, key: Any) -> None:
        name = self._modifier_of(key)
        if name:
            self._held.add(name)
            return
        if self._held != set(self.modifiers):
            return
        if self._code_of(key) != self.code:
            return
        try:
            self.callback()
        except Exception:
            pass

    def _on_release(self, key: Any) -> None:
        name = self._modifier_of(key)
        if name:
            self._held.discard(name)

    def start(self) -> None:
        from pynput import keyboard

        self.listener = keyboard.Listener(on_press=self._on_press, on_release=self._on_release)
        self.listener.daemon = True
        self.listener.start()

    def stop(self) -> None:
        if self.listener is not None:
            try:
                self.listener.stop()
            except Exception:
                pass
            self.listener = None


# ============================================================================
# Main overlay window
# ============================================================================

class MainWindow:
    def __init__(self, config: Config, knowledge: KnowledgeBase, engine: SawtivoEngine):
        self.config = config
        self.knowledge = knowledge
        self.engine = engine
        self.capture = engine.capture
        # The Tk root has to exist before any font object is measured.
        self.root = tk.Tk()
        self.theme = theme_tokens(config.theme)
        self.fonts = Fonts()
        self.look = LookBook(self.theme, self.fonts)
        self.custom: List[Any] = []
        self.processing = False
        self.answer = ""
        self.transcript = ""
        self.model_used = ""
        self.last_latency = 0.0
        self.status = "starting"
        self.status_detail = ""
        self.history: List[Dict[str, Any]] = []
        self.history_index = -1
        self._hotkey: Any = None
        self._hotkey_error = ""
        self._pause_hotkey: Any = None
        self._closed = False
        self._results: "queue.Queue[Tuple[Callable[[Any], None], Any]]" = queue.Queue()
        self._toast_job: Optional[str] = None
        self._geom_job: Optional[str] = None
        self.last_error: Optional[SawtivoError] = None
        self._settings: Optional["SettingsWindow"] = None
        self._onboard: Optional["OnboardingWindow"] = None
        self.speech = SpeechReader()

        self._setup_root()
        self._build()
        self.apply_theme()
        self._install_hotkey()
        self._install_pause_hotkey()
        self.root.after(120, self._start_capture)
        self.root.after(90, self._poll)
        if self.needs_onboarding():
            self.root.after(420, self.open_onboarding)

    # -- window -------------------------------------------------------------
    def _setup_root(self) -> None:
        root = self.root
        root.title(f"{APP_NAME} - {APP_TAGLINE}")
        root.minsize(430, 350)
        root.configure(bg=self.theme["bg"])
        window = self.config.get("window") or {}
        width = int(window.get("w") or 500)
        height = int(window.get("h") or 400)
        screen_w = root.winfo_screenwidth()
        screen_h = root.winfo_screenheight()
        width = int(clamp(width, 430, screen_w - 40))
        height = int(clamp(height, 350, screen_h - 80))
        x = window.get("x")
        y = window.get("y")
        if x is None or y is None:
            x = screen_w - width - 48
            y = max(40, int(screen_h * 0.12))
        x = int(clamp(x, 0, screen_w - width))
        y = int(clamp(y, 0, screen_h - height))
        root.geometry(f"{width}x{height}+{x}+{y}")
        root.attributes("-topmost", bool(self.config.get("always_on_top", True)))
        opacity = float(self.config.get("opacity", 1.0) or 1.0)
        if 0.55 <= opacity < 1.0:
            try:
                root.attributes("-alpha", opacity)
            except Exception:
                pass
        icon = asset_path("sawtivo.ico")
        if os.path.exists(icon):
            try:
                root.iconbitmap(icon)
            except Exception:
                pass
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Configure>", self._on_configure)
        root.report_callback_exception = self._report_exception
        root.bind("<Control-comma>", lambda _e: self.open_settings())

    def _report_exception(self, exc_type: Any, exc: Any, tb: Any) -> None:
        traceback.print_exception(exc_type, exc, tb)
        try:
            self._show_error(SawtivoError(
                "Sawtivo hit an unexpected problem.",
                "The call buffer is still running. Try the action again, or restart the app.",
            ))
        except Exception:
            pass

    def _on_configure(self, event: Any) -> None:
        if event.widget is not self.root or self._closed:
            return
        if self._geom_job:
            try:
                self.root.after_cancel(self._geom_job)
            except Exception:
                pass
        self._geom_job = self.root.after(700, self._save_geometry)

    def _save_geometry(self) -> None:
        self._geom_job = None
        if self._closed:
            return
        try:
            self.config.set("window", {
                "w": self.root.winfo_width(),
                "h": self.root.winfo_height(),
                "x": self.root.winfo_x(),
                "y": self.root.winfo_y(),
            })
            self.config.save()
        except Exception:
            pass

    # -- build --------------------------------------------------------------
    def _build(self) -> None:
        theme, fonts = self.theme, self.fonts
        self.container = self.look.add(tk.Frame(self.root, bg=theme["bg"]), bg="bg")
        self.container.pack(fill="both", expand=True, padx=16, pady=(12, 10))

        # Header ----------------------------------------------------------
        self.header = self.look.add(tk.Frame(self.container, bg=theme["bg"]), bg="bg")
        self.header.pack(fill="x")
        self.logo = self.look.add(tk.Canvas(self.header, width=26, height=26, bg=theme["bg"], highlightthickness=0, bd=0), bg="bg")
        self.logo.pack(side="left", pady=(2, 0))
        self.brand = self.look.add(tk.Frame(self.header, bg=theme["bg"]), bg="bg")
        self.brand.pack(side="left", padx=(9, 0))
        self.brand_name = self.look.add(tk.Label(self.brand, text=APP_NAME, bg=theme["bg"], fg=theme["text"], font=fonts.display, anchor="w"), bg="bg", fg="text", font="display")
        self.brand_name.pack(anchor="w")
        self.brand_tag = self.look.add(tk.Label(
            self.brand, text="LIVE CALL ASSISTANT", bg=theme["bg"], fg=theme["text_muted"],
            font=fonts.eyebrow, anchor="w",
        ), bg="bg", fg="text_muted", font="eyebrow")
        self.brand_tag.pack(anchor="w")

        self.controls = self.look.add(tk.Frame(self.header, bg=theme["bg"]), bg="bg")
        self.controls.pack(side="right", anchor="n")
        self.meter = LevelMeter(self.controls, self, tooltip="Speaker activity. Sawtivo listens to what your speakers play, never to your microphone. Audio stays in RAM.")
        self.meter.pack(side="left", padx=(0, 6), pady=(3, 0))
        self.pin_button = IconButton(self.controls, "pin", self.toggle_pin, self, tooltip="Keep this window above other apps", size=28, icon_size=14)
        self.pin_button.pack(side="left", padx=1)
        self.settings_button = IconButton(self.controls, "gear", self.open_settings, self, tooltip="Settings and API connection", size=28, icon_size=15)
        self.settings_button.pack(side="left", padx=1)
        self.close_button = IconButton(self.controls, "close", self.close, self, tooltip="Close Sawtivo and wipe the audio buffer", size=28, icon_size=13)
        self.close_button.pack(side="left", padx=1)
        self.custom.extend([self.meter, self.pin_button, self.settings_button, self.close_button])

        # Answer card -----------------------------------------------------
        self.card = self.look.add(
            tk.Frame(self.container, bg=theme["surface"], highlightthickness=1,
                     highlightbackground=theme["border"], highlightcolor=theme["border"]),
            bg="surface", highlightbackground="border", highlightcolor="border",
        )
        self.card.pack(fill="both", expand=True, pady=(13, 0))
        self.card.grid_columnconfigure(0, weight=1)
        self.card.grid_rowconfigure(1, weight=1)

        self.card_head = self.look.add(tk.Frame(self.card, bg=theme["surface"]), bg="surface")
        self.card_head.grid(row=0, column=0, sticky="ew", padx=14, pady=(11, 4))
        self.card_eyebrow = self.look.add(tk.Label(
            self.card_head, text="SUGGESTED REPLY", bg=theme["surface"], fg=theme["text_muted"],
            font=fonts.eyebrow, anchor="w",
        ), bg="surface", fg="text_muted", font="eyebrow")
        self.card_eyebrow.pack(side="left")
        self.card_actions = self.look.add(tk.Frame(self.card_head, bg=theme["surface"]), bg="surface")
        self.card_actions.pack(side="right")
        self.speak_button = IconButton(self.card_actions, "speaker", self.toggle_read_aloud, self, tooltip="Read this reply aloud", size=24, icon_size=13)
        self.speak_button.pack(side="left")
        self.save_button = IconButton(self.card_actions, "save", self.save_answer, self, tooltip="Save this reply as a text file", size=24, icon_size=13)
        self.save_button.pack(side="left")
        self.copy_button = IconButton(self.card_actions, "copy", self.copy_answer, self, tooltip="Copy this reply", size=24, icon_size=13)
        self.copy_button.pack(side="left")
        self.custom.extend([self.speak_button, self.save_button, self.copy_button])
        self.history_next = IconButton(self.card_actions, "right", lambda: self.show_history(1), self, tooltip="Newer answer", size=24, icon_size=12)
        self.history_label = self.look.add(tk.Label(self.card_actions, text="", bg=theme["surface"], fg=theme["text_muted"], font=fonts.small, padx=2), bg="surface", fg="text_muted", font="small")
        self.history_prev = IconButton(self.card_actions, "left", lambda: self.show_history(-1), self, tooltip="Earlier answer", size=24, icon_size=12)
        self.custom.extend([self.history_prev, self.history_next])

        self.content = self.look.add(tk.Frame(self.card, bg=theme["surface"]), bg="surface")
        self.content.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 12))
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(0, weight=1)

        # A short requested height keeps the primary button on screen; the grid
        # cell still gives the reader all the room the window can spare.
        self.answer_text = ReadOnlyText(self.content, self, height=4)
        self.answer_text.grid(row=0, column=0, sticky="nsew")

        self.skeleton = Skeleton(self.content, self)
        self.custom.append(self.skeleton)

        self.empty = self.look.add(tk.Frame(self.content, bg=theme["surface"]), bg="surface")
        self.empty.grid_rowconfigure(0, weight=1)
        self.empty.grid_rowconfigure(3, weight=1)
        self.empty.grid_columnconfigure(0, weight=1)
        self.empty_title = self.look.add(tk.Label(self.empty, text="No reply yet", bg=theme["surface"], fg=theme["text"], font=fonts.title), bg="surface", fg="text", font="title")
        self.empty_title.grid(row=1, column=0, pady=(0, 3))
        self.empty_hint = self.look.add(tk.Label(
            self.empty, text="Press Get Answer when the customer asks something.",
            bg=theme["surface"], fg=theme["text_muted"], font=fonts.small,
        ), bg="surface", fg="text_muted", font="small")
        self.empty_hint.grid(row=2, column=0)

        self.error_box = self.look.add(tk.Frame(self.content, bg=theme["surface"]), bg="surface")
        self.error_box.grid_columnconfigure(0, weight=1)

        # Transcript row --------------------------------------------------
        self.transcript_row = self.look.add(tk.Frame(self.container, bg=theme["bg"]), bg="bg")
        self.transcript_row.pack(fill="x", pady=(9, 0))
        self.heard_button = CanvasButton(
            self.transcript_row, "What it heard", self.toggle_transcript, self,
            kind="ghost", height=24, padx=4, font=self.fonts.small_bold, icon="chevron",
            tooltip="Show the transcript Sawtivo used for the last reply",
        )
        self.heard_button.pack(side="left")
        self.custom.append(self.heard_button)
        self.model_chip = self.look.add(tk.Label(
            self.transcript_row, text="", bg=theme["chip"], fg=theme["text_muted"],
            font=fonts.mono, padx=8, pady=2,
        ), bg="chip", fg="text_muted", font="mono")
        # Packed only once a reply names a model, so no empty pill sits here.
        self.model_chip_tooltip = Tooltip(self.model_chip, "Model used for the last reply", theme, fonts)

        self.transcript_frame = self.look.add(tk.Frame(self.card, bg=theme["surface_2"]), bg="surface_2")
        self.transcript_text = ReadOnlyText(self.transcript_frame, self, height=3, wrap="word")
        self.transcript_text.pack(fill="both", expand=True, padx=10, pady=8)
        self.transcript_open = False

        # Primary action --------------------------------------------------
        self.cta = CanvasButton(
            self.container, "Get Answer", self.trigger, self, kind="primary",
            height=46, chip=humanize_hotkey(self.config.get("hotkey")),
            font=self.fonts.button_large, radius=11,
            tooltip="Send the last 35 seconds for an answer. Nothing is sent before you press this.",
        )
        self.cta.pack(fill="x", pady=(11, 0))
        self.custom.append(self.cta)

        # Footer ----------------------------------------------------------
        self.footer = self.look.add(tk.Frame(self.container, bg=theme["bg"]), bg="bg")
        self.footer.pack(fill="x", pady=(9, 0))
        self.hairline = self.look.add(tk.Frame(self.footer, height=1, bg=theme["border"]), bg="border")
        self.hairline.pack(fill="x", pady=(0, 6))
        self.status = "starting"
        self.status_bar = StatusBar(self.footer, self)
        self.custom.append(self.status_bar)
        self.status_bar.frame.pack(fill="x")
        self.status_bar.configure_click(self.toggle_listening, "Click to pause or resume listening")
        self._refresh_status()

        self._show_panel("empty")
        self._context_menu = tk.Menu(self.root, tearoff=0)
        self.root.bind("<Button-3>", self._show_context_menu)

    # -- theme --------------------------------------------------------------
    def apply_theme(self) -> None:
        self.theme = theme_tokens(self.config.theme)
        self.fonts = Fonts()
        self.look.apply(self.theme, self.fonts)
        theme, fonts = self.theme, self.fonts
        self.root.configure(bg=theme["bg"])
        for widget in self.custom:
            try:
                widget.set_theme(theme) if hasattr(widget, "set_theme") else None
            except Exception:
                pass
        try:
            self.answer_text.configure(
                bg=theme["surface"], fg=theme["text"], font=fonts.answer,
                selectbackground=theme["accent_soft"], selectforeground=theme["text"],
                inactiveselectbackground=mix(theme["accent_soft"], theme["surface"], 0.35),
                insertbackground=theme["text"],
            )
            self.transcript_text.configure(
                bg=theme["surface_2"], fg=theme["text_soft"], font=fonts.mono,
                selectbackground=theme["accent_soft"], selectforeground=theme["text"],
                inactiveselectbackground=mix(theme["accent_soft"], theme["surface_2"], 0.35),
                insertbackground=theme["text"],
            )
            self.model_chip.configure(font=fonts.mono)
        except Exception:
            pass
        self.cta.chip = humanize_hotkey(self.config.get("hotkey"))
        platform_titlebar = self.platform_titlebar
        platform_titlebar()
        self.draw_logo()
        last_error = getattr(self, "last_error", None)
        if last_error is not None:
            try:
                self._build_error_panel(last_error)
            except Exception:
                pass
        if hasattr(self, "_toast"):
            try:
                self._toast.configure(bg=theme["surface_3"], fg=theme["text"], font=self.fonts.small_bold)
            except Exception:
                pass
        self._style_context_menu()
        self.pin_button.set_active(bool(self.config.get("always_on_top")), "Window stays above other apps" if self.config.get("always_on_top") else "Keep this window above other apps")
        self._refresh_status()
        self._render_transcript_state()
        if self._settings is not None and getattr(self._settings, "alive", False):
            self._settings.refresh_theme()
        if self._onboard is not None and getattr(self._onboard, "alive", False):
            self._onboard.refresh_theme()

    def platform_titlebar(self) -> None:
        set_titlebar_dark(self.root, bool(self.theme.get("dark_titlebar")))

    def draw_logo(self) -> None:
        self.logo.delete("all")
        dark = str(self.theme.get("name", "")).lower() == "midnight"
        draw_brand(self.logo, 1, 1, 24, dark, self.theme["accent"])

    def _style_context_menu(self) -> None:
        theme = self.theme
        try:
            self._context_menu.configure(
                bg=theme["surface"], fg=theme["text"],
                activebackground=theme["accent_soft"], activeforeground=theme["text"],
                bd=1, relief="solid",
            )
        except Exception:
            pass

    def _show_context_menu(self, event: Any) -> None:
        menu = self._context_menu
        menu.delete(0, "end")
        menu.add_command(label="Get answer", command=self.trigger)
        menu.add_command(label="Copy reply", command=self.copy_answer)
        menu.add_command(label="Read reply aloud", command=self.toggle_read_aloud)
        menu.add_command(label="Save reply", command=self.save_answer)
        menu.add_command(label="Copy what it heard", command=self.copy_transcript)
        menu.add_separator()
        menu.add_command(label="How to use Sawtivo", command=self.open_guide)
        menu.add_command(label="Settings", command=self.open_settings)
        menu.add_command(label=("Switch to dark theme" if self.config.theme == "light" else "Switch to light theme"), command=self.toggle_theme)
        menu.add_separator()
        menu.add_command(label="Close Sawtivo", command=self.close)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def toggle_theme(self) -> None:
        self.set_theme("dark" if self.config.theme == "light" else "light")

    def set_theme(self, name: str) -> None:
        name = "dark" if str(name).lower() == "dark" else "light"
        if name == self.config.theme:
            return
        self.config.set("theme", name)
        self.config.save()
        self.apply_theme()

    # -- capture ------------------------------------------------------------
    def _start_capture(self) -> None:
        if self._closed:
            return
        self.capture.on_state_change = self._capture_state_changed
        try:
            self.capture.start(self.config.get("device_name") or "")
            self.status = "listening"
        except AudioUnavailable as error:
            self._show_error(SawtivoError("Speaker capture could not start.", str(error)))
        except Exception as error:
            self._show_error(SawtivoError("Speaker capture could not start.", str(error)))
        self._refresh_status()

    def _capture_state_changed(self, state: str) -> None:
        if self._closed:
            return
        try:
            self.root.after(0, self._apply_capture_state, state)
        except Exception:
            pass

    def _apply_capture_state(self, state: str) -> None:
        if self._closed or self.processing:
            return
        if state == "listening":
            self.status = "listening"
        elif state == "reconnecting":
            self.status = "reconnecting"
        elif state == "stopped":
            self.status = "paused"
        self._refresh_status()

    def toggle_listening(self) -> None:
        # Pause keeps the stream open and simply stops feeding the buffer, which is
        # instant and avoids restarting the audio device during a live call.
        if not self.capture.running:
            self._start_capture()
            self.toast("Listening" if self.capture.running else "Could not start listening")
            return
        if self.capture.paused:
            self.capture.resume()
            self.status = "listening"
            self.toast("Listening")
        else:
            self.capture.pause()
            self.status = "paused"
            self.toast("Listening paused")
        self._refresh_status()

    # -- status -------------------------------------------------------------
    def _status_text(self) -> str:
        if self.status == "listening":
            return "Buffering audio..."
        if self.status == "paused":
            return "Listening paused. Click to resume."
        if self.status == "processing":
            return "Processing..."
        if self.status == "reconnecting":
            return "Audio device changed, reconnecting..."
        if self.status == "ready":
            return "Ready"
        if self.status == "error":
            return self.status_detail or "Something needs attention"
        return "Starting audio..."

    def _metrics_text(self) -> str:
        seconds = self.capture.seconds_buffered
        return f"{seconds:.0f}s in RAM  |  {human_bytes(self.capture.memory_bytes)}"

    def _refresh_status(self) -> None:
        if self._closed:
            return
        try:
            self.status_bar.set(self.status, self._status_text(), self._metrics_text())
        except Exception:
            pass
        self.meter.set_active(self.status != "paused")

    def _poll(self) -> None:
        if self._closed:
            return
        self._drain_results()
        try:
            self.meter.set_level(self.capture.level)
            if not self.processing and self.status not in ("error",):
                self.status_bar.set(self.status, self._status_text(), self._metrics_text())
        except Exception:
            pass
        try:
            self.root.after(90, self._poll)
        except Exception:
            pass

    # -- content ------------------------------------------------------------
    def _show_panel(self, name: str) -> None:
        panels = {"text": self.answer_text, "skeleton": self.skeleton, "empty": self.empty, "error": self.error_box}
        for key, widget in panels.items():
            try:
                if key == name:
                    widget.grid(row=0, column=0, sticky="nsew")
                else:
                    widget.grid_remove()
            except Exception:
                pass
        if name == "skeleton":
            self.skeleton.start()
        else:
            self.skeleton.stop()

    def _show_error(self, error: SawtivoError) -> None:
        self.last_error = error
        self._build_error_panel(error)
        self._show_panel("error")
        self.status = "error"
        self.status_detail = error.message
        self.processing = False
        self.cta.set_enabled(True)
        self.cta.set_text("Get Answer")
        self._refresh_status()

    def _build_error_panel(self, error: SawtivoError) -> None:
        theme, fonts = self.theme, self.fonts
        for child in self.error_box.winfo_children():
            child.destroy()
        title = tk.Label(self.error_box, text=error.message, bg=theme["surface"], fg=theme["danger"], font=fonts.body_bold, anchor="w", justify="left", wraplength=380)
        title.grid(row=0, column=0, sticky="w", pady=(2, 2))
        if error.hint:
            hint = tk.Label(self.error_box, text=error.hint, bg=theme["surface"], fg=theme["text_muted"], font=fonts.small, anchor="w", justify="left", wraplength=380)
            hint.grid(row=1, column=0, sticky="w", pady=(0, 8))
        actions = tk.Frame(self.error_box, bg=theme["surface"])
        actions.grid(row=2, column=0, sticky="w")
        retry = CanvasButton(actions, "Try again", self.trigger, self, kind="secondary", height=30, padx=12, radius=8, font=fonts.small_bold)
        retry.pack(side="left")
        settings = CanvasButton(actions, "Open settings", self.open_settings, self, kind="ghost", height=30, padx=10, radius=8, font=fonts.small_bold)
        settings.pack(side="left", padx=(4, 0))
        settings_window = CanvasButton(actions, "Audio settings", lambda: self.open_settings("capture"), self, kind="ghost", height=30, padx=10, radius=8, font=fonts.small_bold)
        settings_window.pack(side="left", padx=(4, 0))
        self.custom.extend([retry, settings, settings_window])

    def _set_model_chip(self, chip: str) -> None:
        """Show which model answered, and take the pill away when nothing did."""
        try:
            self.model_chip.configure(text=chip, padx=8 if chip else 0)
            if chip:
                if not self.model_chip.winfo_ismapped():
                    self.model_chip.pack(side="right", pady=(2, 0))
            else:
                self.model_chip.pack_forget()
        except Exception:
            pass

    def _render_transcript_state(self) -> None:
        if self.transcript:
            self.transcript_text.configure(fg=self.theme["text_soft"])
            self.transcript_text.set_text(self.transcript)
        else:
            self.transcript_text.set_text("No transcript yet.", color=self.theme["text_muted"])
        self.heard_button.set_text("Hide transcript" if self.transcript_open else "What it heard")

    def toggle_transcript(self) -> None:
        self.transcript_open = not self.transcript_open
        if self.transcript_open:
            self.transcript_frame.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 12))
            self._grow_window(86)
        else:
            self.transcript_frame.grid_remove()
            self._grow_window(-86)
        self.heard_button.set_text("Hide transcript" if self.transcript_open else "What it heard")
        self._render_transcript_state()

    def _grow_window(self, delta: int) -> None:
        try:
            width, height = self.root.winfo_width(), self.root.winfo_height()
            x, y = self.root.winfo_x(), self.root.winfo_y()
            screen_h = self.root.winfo_screenheight()
            new_height = int(clamp(height + delta, 350, screen_h - 60))
            self.root.geometry(f"{width}x{new_height}+{x}+{y}")
        except Exception:
            pass

    # -- actions ------------------------------------------------------------
    def trigger(self) -> None:
        if self._closed:
            return
        if self.processing:
            self.toast("Still working on the last question")
            return
        if not self.config.api_key:
            self.toast("Add your API key first")
            self.open_settings("connection")
            return
        if not self.capture.running:
            self._start_capture()
            if not self.capture.running:
                self._show_error(SawtivoError("Speaker capture is not running.", self.capture.error or "Open Settings, Capture to choose an output device."))
                return
        self.processing = True
        self.cta.set_enabled(False)
        self.cta.set_text("Working...")
        self.answer_text.set_text("")
        self._show_panel("skeleton")
        self.status = "processing"
        self.status_detail = ""
        self._refresh_status()
        started = self.engine.process(
            on_done=lambda meta: self._deliver(self._on_answer, meta),
            on_error=lambda error: self._deliver(self._on_error, error),
        )
        if not started:
            self.processing = False
            self.cta.set_enabled(True)
            self.cta.set_text("Get Answer")
            self.status = "listening" if self.capture.running else "paused"

    def _deliver(self, callback: Callable[[Any], None], payload: Any) -> None:
        # Worker threads only ever touch this queue. The UI thread drains it.
        self._results.put((callback, payload))

    def _drain_results(self) -> None:
        while True:
            try:
                callback, payload = self._results.get_nowait()
            except queue.Empty:
                break
            try:
                callback(payload)
            except Exception:
                traceback.print_exc()

    def _on_answer(self, meta: Dict[str, Any]) -> None:
        if self._closed:
            return
        self.processing = False
        self.answer = meta.get("answer", "")
        self.transcript = meta.get("transcript", "")
        self.model_used = meta.get("model", "")
        self.last_latency = float(meta.get("total_seconds") or 0.0)
        self.answer_text.set_text(self.answer, color=self.theme["text"])
        self._show_panel("text")
        self.status = "ready"
        self.status_detail = ""
        self.cta.set_enabled(True)
        self.cta.set_text("Get Answer")
        chip = f"{self.model_used}  {self.last_latency:.1f}s" if self.model_used else ""
        self._set_model_chip(chip)
        if chip:
            fallback = meta.get("fallback")
            self.model_chip_tooltip.update_text(
                f"Answered by {self.model_used} in {self.last_latency:.1f}s. "
                + (f"{meta.get('requested_model')} is not available on this key, so Sawtivo used the next working model." if fallback else "Speech to text took %.1fs." % float(meta.get("stt_seconds") or 0))
            )
        self._remember_answer(meta)
        self._render_transcript_state()
        self._refresh_status()
        if meta.get("fallback"):
            self.toast(f"Used {self.model_used}, your chosen model is unavailable", 3400)
        if bool(self.config.get("auto_read")):
            self.root.after(150, self.toggle_read_aloud)

    # -- history ------------------------------------------------------------
    def _remember_answer(self, meta: Dict[str, Any]) -> None:
        """Keep the last answers in RAM so they can be walked back during a call."""
        if not self.answer:
            return
        self.history.append({
            "answer": self.answer,
            "transcript": self.transcript,
            "model": self.model_used,
            "seconds": self.last_latency,
            "fallback": bool(meta.get("fallback")),
            "stt_seconds": float(meta.get("stt_seconds") or 0.0),
        })
        del self.history[:-10]
        self.history_index = len(self.history) - 1
        self._refresh_history()

    def _refresh_history(self) -> None:
        if not hasattr(self, "history_label"):
            return
        total = len(self.history)
        if total <= 1 or self.history_index < 0:
            self.history_label.configure(text="")
            self.history_prev.pack_forget()
            self.history_next.pack_forget()
            return
        self.history_prev.pack(side="left", padx=(0, 2))
        self.history_label.pack(side="left")
        self.history_next.pack(side="left", padx=(2, 0))
        self.history_label.configure(text=f"{self.history_index + 1}/{total}")

    def show_history(self, step: int) -> None:
        """Move one answer back or forward without calling the network."""
        if not self.history:
            return
        index = max(0, min(len(self.history) - 1, self.history_index + step))
        if index == self.history_index:
            return
        self.history_index = index
        entry = self.history[index]
        self.answer = entry["answer"]
        self.transcript = entry["transcript"]
        self.model_used = entry["model"]
        self.last_latency = entry["seconds"]
        self.answer_text.set_text(self.answer, color=self.theme["text"])
        self._show_panel("text")
        chip = f"{self.model_used}  {self.last_latency:.1f}s" if self.model_used else ""
        self._set_model_chip(chip)
        self.status = "ready"
        self._render_transcript_state()
        self._refresh_status()
        self._refresh_history()

    def _on_error(self, error: SawtivoError) -> None:
        if self._closed:
            return
        self.processing = False
        self._show_error(error)

    def copy_answer(self) -> None:
        if not self.answer:
            self.toast("Nothing to copy yet")
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.answer)
            self.toast("Reply copied")
        except Exception:
            self.toast("The clipboard is busy, try again")

    # -- read aloud and save ------------------------------------------------
    def toggle_read_aloud(self) -> None:
        """Read the reply out with the Windows voice, or stop a reading in progress."""
        if self.speech.speaking:
            self._stop_reading()
            return
        if not self.answer:
            self.toast("Nothing to read yet")
            return
        if not self.speech.speak(self.answer):
            self.toast("The Windows voice is not available")
            return
        self._set_speak_icon("stop", "Stop reading")
        self.toast("Reading the reply")
        self._watch_speech()

    def _set_speak_icon(self, icon: str, tooltip: str = "") -> None:
        try:
            self.speak_button.icon = icon
            if tooltip and self.speak_button.tooltip:
                self.speak_button.tooltip.update_text(tooltip)
            self.speak_button.redraw()
        except Exception:
            pass

    def _watch_speech(self) -> None:
        """Put the button back to normal once the voice finishes on its own."""
        if self._closed:
            return
        try:
            if self.speech.speaking:
                self.root.after(400, self._watch_speech)
            else:
                self._set_speak_icon("speaker", "Read this reply aloud")
        except Exception:
            pass

    def _stop_reading(self) -> None:
        self.speech.stop()
        self._set_speak_icon("speaker", "Read this reply aloud")

    def save_answer(self) -> None:
        """Write the reply, the words it answered, and the model to a text file."""
        if not self.answer:
            self.toast("Nothing to save yet")
            return
        name = datetime.now().strftime("Sawtivo reply %Y-%m-%d %H%M.txt")
        try:
            path = filedialog.asksaveasfilename(
                parent=self.root, title="Save reply", defaultextension=".txt",
                initialfile=name,
                initialdir=os.path.join(os.path.expanduser("~"), "Documents"),
                filetypes=[("Text file", "*.txt"), ("All files", "*.*")],
            )
        except Exception:
            path = ""
        if not path:
            return
        block = reply_export(self.answer, self.transcript, self.model_used, self.last_latency, utc_now())
        try:
            with open(path, "w", encoding="utf-8", newline="\r\n") as handle:
                handle.write(block)
            self.toast(f"Saved to {os.path.basename(path)}")
        except Exception as error:
            self.toast(f"Could not save ({error})")

    def copy_transcript(self) -> None:
        text = (self.transcript or "").strip()
        if not text:
            self.toast("Nothing was heard yet")
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.toast("Transcript copied")
        except Exception:
            self.toast("The clipboard is busy, try again")

    def toast(self, message: str, duration: int = 1900) -> None:
        try:
            if self._toast_job is not None:
                self.root.after_cancel(self._toast_job)
        except Exception:
            pass
        if not hasattr(self, "_toast"):
            self._toast = tk.Label(self.root, font=self.fonts.small_bold, bd=0)
        self._toast.configure(
            text=message, bg=self.theme["surface_3"], fg=self.theme["text"],
            padx=12, pady=6, font=self.fonts.small_bold,
        )
        self._toast.place(relx=0.5, rely=1.0, anchor="s", y=-64)
        self._toast.lift()
        self._toast_job = self.root.after(duration, self._hide_toast)

    def _hide_toast(self) -> None:
        self._toast_job = None
        try:
            self._toast.place_forget()
        except Exception:
            pass

    def toggle_pin(self) -> None:
        value = not bool(self.config.get("always_on_top"))
        self.config.set("always_on_top", value)
        self.config.save()
        try:
            self.root.attributes("-topmost", value)
        except Exception:
            pass
        self.pin_button.set_active(value, "Window stays above other apps" if value else "Keep this window above other apps")
        self.toast("Pinned above other apps" if value else "Pin released")

    # -- hotkey -------------------------------------------------------------
    def _install_hotkey(self) -> None:
        self._stop_hotkey()
        self._stop_pause_hotkey()
        combo = self.config.get("hotkey") or "ctrl+shift+a"
        try:
            self._hotkey = HotkeyWatcher(combo, self._hotkey_fired)
            self._hotkey.start()
            self._hotkey_error = ""
        except Exception as error:
            self._hotkey = None
            self._hotkey_error = str(error)

    def _install_pause_hotkey(self) -> None:
        self._stop_pause_hotkey()
        combo = self.config.get("pause_hotkey") or "ctrl+shift+p"
        try:
            self._pause_hotkey = HotkeyWatcher(combo, self._pause_fired)
            self._pause_hotkey.start()
        except Exception:
            self._pause_hotkey = None

    def _stop_pause_hotkey(self) -> None:
        if self._pause_hotkey is not None:
            try:
                self._pause_hotkey.stop()
            except Exception:
                pass
            self._pause_hotkey = None

    def _pause_fired(self) -> None:
        self._deliver(lambda _payload: self.toggle_listening(), None)

    def _stop_hotkey(self) -> None:
        if self._hotkey is not None:
            try:
                self._hotkey.stop()
            except Exception:
                pass
            self._hotkey = None

    def _hotkey_fired(self) -> None:
        # This runs on the listener thread. Tk calls belong on the UI thread, so
        # the request goes through the same queue the worker results use.
        self._deliver(lambda _payload: self.trigger(), None)

    # -- child windows ------------------------------------------------------
    def open_settings(self, section: str = "connection") -> None:
        if self._settings is not None and getattr(self._settings, "alive", False):
            self._settings.show_section(section)
            self._settings.focus()
            return
        self._settings = SettingsWindow(self, section)

    def open_guide(self) -> None:
        existing = getattr(self, "_guide", None)
        if existing is not None and getattr(existing, "alive", False):
            try:
                existing.win.deiconify()
                existing.win.lift()
            except Exception:
                pass
            return
        self._guide = GuideWindow(self)
        self.config.set("guide_seen", True)
        self.config.save()

    def open_onboarding(self) -> None:
        if self._onboard is not None and getattr(self._onboard, "alive", False):
            self._onboard.focus()
            return
        self._onboard = OnboardingWindow(self)

    def onboarding_finished(self, groq_key: str, gladia_key: str, consent: Dict[str, Any], provider: str = "groq") -> None:
        if groq_key:
            self.config.set_key_for("groq", groq_key)
        if gladia_key:
            self.config.set_key_for("gladia", gladia_key)
        self.config.set("consent", consent)
        self.config.set("stt_provider", "gladia" if provider == "gladia" else "groq")
        self.config.set("onboarded", True)
        self.config.save()
        self.config.load()
        self._refresh_status()
        self.toast("Sawtivo is ready")
        if not self.config.get("guide_seen"):
            self.root.after(500, self.open_guide)

    def needs_onboarding(self) -> bool:
        if not self.config.get("onboarded") or not self.config.consent_complete():
            return True
        if str(self.config.get("stt_provider") or "groq") == "gladia":
            return not (self.config.api_key or self.config.gladia_key)
        return not self.config.api_key

    # -- close --------------------------------------------------------------
    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._save_geometry()
        try:
            self.capture.stop()
        except Exception:
            pass
        self._stop_hotkey()
        self._stop_pause_hotkey()
        try:
            self.speech.stop()
        except Exception:
            pass
        try:
            self.capture.clear()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> None:
        self.root.mainloop()


# ============================================================================
# Dialogs and settings
# ============================================================================

def apply_ttk_theme(root: Any, theme: Dict[str, Any]) -> None:
    """Style the few ttk widgets so they match the active palette exactly."""
    try:
        from tkinter import ttk
    except Exception:
        return
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure(
        "Wl.TCombobox",
        fieldbackground=theme["surface"], background=theme["surface"],
        foreground=theme["text"], arrowcolor=theme["text_muted"],
        bordercolor=theme["border"], lightcolor=theme["surface"],
        darkcolor=theme["surface"], selectbackground=theme["accent_soft"],
        selectforeground=theme["text"], padding=7, relief="flat", borderwidth=1,
    )
    style.map(
        "Wl.TCombobox",
        fieldbackground=[("readonly", theme["surface"]), ("disabled", theme["surface_2"])],
        foreground=[("disabled", theme["text_muted"])],
        bordercolor=[("focus", theme["accent"])],
        arrowcolor=[("active", theme["accent"])],
    )
    root.option_add("*TCombobox*Listbox.background", theme["surface"])
    root.option_add("*TCombobox*Listbox.foreground", theme["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", theme["accent_soft"])
    root.option_add("*TCombobox*Listbox.selectForeground", theme["text"])
    root.option_add("*TCombobox*Listbox.borderWidth", 1)
    root.option_add("*TCombobox*Listbox.font", "TkDefaultFont")


class SlimScrollbar(tk.Canvas):
    """Arrow free scrollbar with a soft rounded thumb, drawn in the palette colours."""

    def __init__(self, parent: Any, app: Any, command: Callable[..., Any], width: int = 8, bg_token: str = "bg"):
        self.app = app
        self.theme = app.theme
        self.bg_token = bg_token
        self.command = command
        self._first = 0.0
        self._last = 1.0
        self._thumb: Tuple[float, float] = (0.0, 0.0)
        self._grab: Optional[float] = None
        self._hover = False
        super().__init__(parent, width=width, highlightthickness=0, bd=0, bg=self.theme[bg_token])
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)

    # -- drawing ------------------------------------------------------------
    def set(self, first: Any, last: Any) -> None:
        """Same contract as a Tk scrollbar, so it can be a yscrollcommand."""
        try:
            self._first, self._last = float(first), float(last)
        except Exception:
            return
        self._draw()

    def _draw(self) -> None:
        try:
            self.delete("all")
            width = self.winfo_width() or int(self.cget("width"))
            height = self.winfo_height()
            if height <= 1:
                return
            span = self._last - self._first
            if span >= 0.999:
                self._thumb = (0.0, 0.0)
                return
            span = max(span, 0.08)
            first = clamp(self._first, 0.0, max(0.0, 1.0 - span))
            inset = 2.0
            top = inset + (height - inset * 2) * first
            bottom = top + max(22.0, (height - inset * 2) * span)
            bottom = min(bottom, height - inset)
            self._thumb = (top, bottom)
            color = self.theme["border_strong"] if (self._hover or self._grab is not None) else self.theme["surface_3"]
            rounded_rect(self, inset, top, width - inset, bottom, min(4.0, (width - inset * 2) / 2), fill=color, outline=color)
        except Exception:
            pass

    # -- interaction --------------------------------------------------------
    def _on_enter(self, _event: Any) -> None:
        self._hover = True
        self._draw()

    def _on_leave(self, _event: Any) -> None:
        self._hover = False
        self._draw()

    def _on_press(self, event: Any) -> None:
        top, bottom = self._thumb
        if top <= event.y <= bottom:
            self._grab = event.y - top
        else:
            self._grab = max(0.0, (bottom - top) / 2)
            self._on_drag(event)

    def _on_drag(self, event: Any) -> None:
        if self._grab is None:
            return
        height = self.winfo_height()
        span = max(self._last - self._first, 0.08)
        travel = max(1.0, height - 4.0 - (height - 4.0) * span)
        position = clamp((event.y - self._grab - 2.0) / travel, 0.0, 1.0)
        try:
            self.command("moveto", position)
        except Exception:
            pass

    def _on_release(self, _event: Any) -> None:
        if self._grab is None:
            return
        self._grab = None
        self._draw()

    def set_theme(self, theme: Dict[str, Any]) -> None:
        self.theme = theme
        self.configure(bg=theme[self.bg_token])
        self._draw()


class ScrollFrame(tk.Frame):
    """Vertical scroller whose inner frame holds normal widgets."""

    def __init__(self, parent: Any, app: Any, bg_token: str = "bg"):
        self.app = app
        self.theme = app.theme
        self.bg_token = bg_token
        super().__init__(parent, bg=self.theme[bg_token])

        self.canvas = tk.Canvas(self, bg=self.theme[bg_token], highlightthickness=0, bd=0)
        self.scrollbar = SlimScrollbar(self, app, self.canvas.yview, width=8, bg_token=bg_token)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=self.theme[bg_token])
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind("<Enter>", lambda _e: self._bind_wheel())
        self.canvas.bind("<Leave>", lambda _e: self._unbind_wheel())

    def _on_inner(self, _event: Any) -> None:
        try:
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        except Exception:
            pass

    def _on_canvas(self, event: Any) -> None:
        try:
            self.canvas.itemconfigure(self._window, width=event.width)
        except Exception:
            pass

    def _bind_wheel(self) -> None:
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)

    def _unbind_wheel(self) -> None:
        self.canvas.unbind_all("<MouseWheel>")

    def _on_wheel(self, event: Any) -> None:
        try:
            if self.inner.winfo_height() <= self.canvas.winfo_height():
                return
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        except Exception:
            pass

    def set_theme(self, theme: Dict[str, Any]) -> None:
        self.theme = theme
        self.configure(bg=theme[self.bg_token])
        self.canvas.configure(bg=theme[self.bg_token])
        self.inner.configure(bg=theme[self.bg_token])
        self.scrollbar.set_theme(theme)


class SegmentedControl(tk.Canvas):
    """Two to four exclusive options drawn as a single segmented pill."""

    def __init__(self, parent: Any, app: Any, options: List[Tuple[str, str]], value: str, command: Callable[[str], None], height: int = 34):
        self.app = app
        self.theme = app.theme
        self.options = options
        self.value = value
        self.command = command
        self._height = height
        self._hover_index = -1
        self._focused = False
        super().__init__(parent, width=1, height=height, bg=app.theme["surface"], highlightthickness=0, bd=0, takefocus=1, cursor="hand2")
        self.bind("<Configure>", lambda _e: self.redraw())
        self.bind("<ButtonRelease-1>", self._on_click)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda _e: self._set_hover(-1))
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<Left>", lambda _e: self._step(-1))
        self.bind("<Right>", lambda _e: self._step(1))
        self.after(0, self.redraw)

    def _set_hover(self, index: int) -> None:
        self._hover_index = index
        self.redraw()

    def _set_focus(self, value: bool) -> None:
        self._focused = value
        self.redraw()

    def _on_motion(self, event: Any) -> None:
        self._set_hover(self._index_at(event.x))

    def _index_at(self, x: int) -> int:
        width = self.winfo_width()
        if width <= 1 or not self.options:
            return -1
        slot = width / len(self.options)
        return int(clamp(x // slot, 0, len(self.options) - 1))

    def _on_click(self, event: Any) -> None:
        index = self._index_at(event.x)
        if 0 <= index < len(self.options):
            self.select(self.options[index][0])

    def _step(self, delta: int) -> None:
        keys = [key for key, _label in self.options]
        try:
            index = keys.index(self.value)
        except ValueError:
            index = 0
        self.select(keys[int(clamp(index + delta, 0, len(keys) - 1))])

    def select(self, value: str, notify: bool = True) -> None:
        self.value = value
        self.redraw()
        if notify:
            self.command(value)

    def set_theme(self, theme: Dict[str, Any]) -> None:
        self.theme = theme
        self.configure(bg=theme["surface"])
        self.redraw()

    def redraw(self) -> None:
        width = self.winfo_width()
        height = self.winfo_height()
        if width <= 1:
            return
        self.delete("all")
        theme = self.theme
        rounded_rect(self, 1, 1, width - 1, height - 1, 8, fill=theme["surface_2"], outline=theme["border"])
        slot = (width - 6) / max(1, len(self.options))
        for index, (key, label) in enumerate(self.options):
            x1 = 3 + index * slot
            x2 = x1 + slot - 2
            selected = key == self.value
            if selected:
                fill = theme["bg"]
                outline = theme["border"]
            elif index == self._hover_index:
                fill = theme["surface_3"]
                outline = fill
            else:
                fill = theme["surface_2"]
                outline = fill
            rounded_rect(self, x1, 3, x2, height - 3, 6, fill=fill, outline=outline)
            self.create_text(
                (x1 + x2) / 2, height / 2, text=label,
                fill=theme["text"] if selected else theme["text_muted"],
                font=self.app.fonts.small_bold, anchor="center",
            )
        if self._focused:
            rounded_rect(self, 1, 1, width - 1, height - 1, 8, fill="", outline=theme["accent"], width=1)


class ModalDialog:
    """Small themed dialog base used for legal text, confirmations, and notices."""

    def __init__(self, parent: MainWindow, title: str, width: int = 640, height: int = 560, modal: bool = True):
        self.main = parent
        self.theme = parent.theme
        self.fonts = parent.fonts
        self.alive = True
        self.win = tk.Toplevel(parent.root)
        self.win.title(f"{APP_NAME} - {title}")
        self.win.configure(bg=self.theme["bg"])
        self.win.minsize(460, 360)
        self.win.geometry(f"{width}x{height}")
        self.win.transient(parent.root)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.win.bind("<Escape>", lambda _e: self.close())
        parent_x = parent.root.winfo_rootx()
        parent_y = parent.root.winfo_rooty()
        parent_w = parent.root.winfo_width()
        parent_h = parent.root.winfo_height()
        x = int(clamp(parent_x + (parent_w - width) // 2, 0, self.win.winfo_screenwidth() - width))
        y = int(clamp(parent_y + (parent_h - height) // 3, 0, self.win.winfo_screenheight() - height - 40))
        self.win.geometry(f"+{x}+{y}")
        if modal:
            try:
                self.win.grab_set()
            except Exception:
                pass
        set_titlebar_dark(self.win, bool(self.theme.get("dark_titlebar")))
        apply_rounded_corners(self.win)
        self.body = tk.Frame(self.win, bg=self.theme["bg"])
        self.body.pack(fill="both", expand=True, padx=20, pady=16)

    def header(self, title: str, subtitle: str = "") -> None:
        tk.Label(self.body, text=title, bg=self.theme["bg"], fg=self.theme["text"], font=self.fonts.display, anchor="w").pack(fill="x")
        if subtitle:
            tk.Label(self.body, text=subtitle, bg=self.theme["bg"], fg=self.theme["text_muted"], font=self.fonts.small, anchor="w", justify="left", wraplength=560).pack(fill="x", pady=(3, 0))

    def close(self) -> None:
        self.alive = False
        try:
            self.win.grab_release()
        except Exception:
            pass
        try:
            self.win.destroy()
        except Exception:
            pass


class LegalWindow(ModalDialog):
    def __init__(self, parent: MainWindow, title: str, text: str):
        super().__init__(parent, title, width=680, height=600)
        self.header(title, "Version 1.0. Accepted at install time and whenever this document changes.")
        card = tk.Frame(self.body, bg=self.theme["surface"], highlightthickness=1, highlightbackground=self.theme["border"])
        card.pack(fill="both", expand=True, pady=(14, 14))
        scroller = ScrollFrame(card, parent, bg_token="surface")
        scroller.pack(fill="both", expand=True, padx=2, pady=2)
        view = ReadOnlyText(scroller.inner, parent, wrap="word")
        view.pack(fill="both", expand=True, padx=14, pady=12)
        view.configure(bg=self.theme["surface"], fg=self.theme["text_soft"], font=self.fonts.small)
        view.set_text(text)
        row = tk.Frame(self.body, bg=self.theme["bg"])
        row.pack(fill="x")
        CanvasButton(row, "Close", self.close, parent, kind="primary", height=38, padx=18, radius=9, font=self.fonts.button).pack(side="right")
        CanvasButton(row, "Copy text", lambda: self._copy(text), parent, kind="secondary", height=38, padx=14, radius=9, font=self.fonts.small_bold).pack(side="right", padx=(0, 8))

    def _copy(self, text: str) -> None:
        try:
            self.main.root.clipboard_clear()
            self.main.root.clipboard_append(text)
            self.main.toast("Copied to clipboard")
        except Exception:
            pass


GUIDE_SECTIONS: Tuple[Dict[str, Any], ...] = (
    {
        "title": "What Sawtivo is",
        "body": (
            "Sawtivo listens to the sound coming out of your speakers, which is the customer on a "
            "call, a video, or a voice note. It keeps the last 35 seconds in memory and drafts a "
            "short reply the moment you ask for one. It never listens to your microphone, so your "
            "own voice and your room stay private."
        ),
    },
    {
        "title": "Before your first call",
        "items": (
            "Open Connection and paste a Groq API key. Press Test connection until every row is green.",
            "Open Capture and check that the output device is the one your calls play through, usually your speakers or headset.",
            "Open Knowledge base and paste your real facts: delivery times, return windows, prices, opening hours. Sawtivo treats this as the authority for company facts.",
            "Open Answer and keep the shortcut at Ctrl + Shift + A unless it clashes with another app.",
        ),
    },
    {
        "title": "During a call",
        "items": (
            "Let the customer finish the question. The status line shows how much audio is buffered.",
            "Press Get Answer or Ctrl + Shift + A. The reply appears in about a second.",
            "Read it out, or press the copy button and paste it into your chat window.",
            "Press Ctrl + Shift + P to pause listening while you talk privately, and the same shortcut to resume.",
            "Press What it heard if you want to see the exact words Sawtivo worked from.",
        ),
    },
    {
        "title": "Where it works",
        "body": (
            "Any sound your speakers play: Snapchat and WhatsApp calls, Teams, Zoom, a CRM softphone, "
            "YouTube, a recorded voicemail, or a training video. If you wear headphones, Sawtivo "
            "follows the headphones automatically. If a call goes silent when you switch devices, "
            "open Capture and press Refresh devices."
        ),
    },
    {
        "title": "Tips that make answers better",
        "items": (
            "Keep the knowledge base short and factual. One line per policy beats a long page.",
            "Wait until the customer stops talking. Long questions need the full buffer.",
            "No reply yet means the buffer is still filling. Give it a few seconds of speech.",
            "Press Get Answer again after the customer says more. It always works from the newest audio.",
            "Use the arrow buttons in the reply card to walk back through earlier answers in the same call.",
            "Pin the window so it stays above your CRM, and lower the opacity if it covers a form.",
            "Choose Detailed when you need a next step in the reply, Short when you are reading aloud fast.",
        ),
    },
    {
        "title": "What it never does",
        "items": (
            "It never records your microphone or your room.",
            "It never writes audio to disk. The buffer lives in RAM and is overwritten every few seconds.",
            "It never calls the internet while it is only listening. A request is sent only when you press Get Answer.",
            "It never invents policy. When a company detail is missing it offers to confirm it rather than guessing.",
        ),
    },
    {
        "title": "If something looks wrong",
        "items": (
            "Silent meter: the wrong output device is selected, or nothing is playing. Refresh devices in Capture.",
            "A key error: open Connection and press Test connection to see which route failed.",
            "Answers feel generic: add the missing fact to the knowledge base and save it.",
            "Window lost its place: open Settings, Answer, and set opacity back to 100 percent.",
        ),
    },
)


class GuideWindow(ModalDialog):
    """The plain language handbook, reachable at any time."""

    def __init__(self, parent: MainWindow):
        super().__init__(parent, "How to use Sawtivo", width=760, height=650)
        self.header("How to use Sawtivo", "Two minutes of reading, then it runs itself during calls.")
        card = tk.Frame(self.body, bg=self.theme["surface"], highlightthickness=1, highlightbackground=self.theme["border"])
        card.pack(fill="both", expand=True, pady=(12, 12))
        scroller = ScrollFrame(card, parent, bg_token="surface")
        scroller.pack(fill="both", expand=True, padx=2, pady=2)
        inner = scroller.inner
        for index, section in enumerate(GUIDE_SECTIONS):
            block = tk.Frame(inner, bg=self.theme["surface"])
            block.pack(fill="x", padx=16, pady=(14 if index else 12, 4))
            tk.Label(block, text=section["title"], bg=self.theme["surface"], fg=self.theme["text"], font=self.fonts.title, anchor="w").pack(fill="x")
            if section.get("body"):
                tk.Label(
                    block, text=section["body"], bg=self.theme["surface"], fg=self.theme["text_soft"],
                    font=self.fonts.small, anchor="w", justify="left", wraplength=640,
                ).pack(fill="x", pady=(4, 0))
            for item in section.get("items", ()):
                row = tk.Frame(block, bg=self.theme["surface"])
                row.pack(fill="x", pady=(3, 0))
                tk.Label(row, text="\u2022", bg=self.theme["surface"], fg=self.theme["accent"], font=self.fonts.small_bold, anchor="nw").pack(side="left", padx=(2, 7))
                tk.Label(
                    row, text=item, bg=self.theme["surface"], fg=self.theme["text_soft"],
                    font=self.fonts.small, anchor="w", justify="left", wraplength=610,
                ).pack(side="left", fill="x", expand=True)
        row = tk.Frame(self.body, bg=self.theme["bg"])
        row.pack(fill="x")
        CanvasButton(row, "Close", self.close, parent, kind="primary", height=38, padx=18, radius=9, font=self.fonts.button).pack(side="right")
        CanvasButton(row, "Open settings", lambda: (self.close(), parent.open_settings("connection")), parent, kind="secondary", height=38, padx=14, radius=9, font=self.fonts.small_bold).pack(side="right", padx=(0, 8))


class NoticeDialog(ModalDialog):
    def __init__(self, parent: MainWindow, title: str, message: str, detail: str = "", kind: str = "info", confirm_label: str = "", on_confirm: Optional[Callable[[], None]] = None):
        super().__init__(parent, title, width=470, height=260 if not detail else 300)
        self.header(title)
        color = {"danger": self.theme["danger"], "warn": self.theme["warn"], "info": self.theme["text_soft"]}.get(kind, self.theme["text_soft"])
        tk.Label(self.body, text=message, bg=self.theme["bg"], fg=color, font=self.fonts.body, anchor="w", justify="left", wraplength=410).pack(fill="x", pady=(12, 4))
        if detail:
            tk.Label(self.body, text=detail, bg=self.theme["bg"], fg=self.theme["text_muted"], font=self.fonts.small, anchor="w", justify="left", wraplength=410).pack(fill="x")
        row = tk.Frame(self.body, bg=self.theme["bg"])
        row.pack(side="bottom", fill="x", pady=(18, 0))

        def accept() -> None:
            if on_confirm:
                on_confirm()
            self.close()

        CanvasButton(row, confirm_label or "OK", accept, parent, kind="danger" if kind == "danger" else "primary", height=36, padx=16, radius=9, font=self.fonts.button).pack(side="right")
        if on_confirm:
            CanvasButton(row, "Cancel", self.close, parent, kind="ghost", height=36, padx=12, radius=9, font=self.fonts.small_bold).pack(side="right", padx=(0, 6))


class HotkeyDialog(ModalDialog):
    """Captures a new global shortcut from real key presses."""

    def __init__(self, parent: MainWindow, current: str, on_accept: Callable[[str], None]):
        super().__init__(parent, "Change shortcut", width=440, height=250)
        self.on_accept = on_accept
        self.captured = ""
        self.header("Change shortcut", "Press the key combination you want to use during calls.")
        self.preview = tk.Label(self.body, text=humanize_hotkey(current), bg=self.theme["surface"], fg=self.theme["text"], font=self.fonts.display, pady=16)
        self.preview.pack(fill="x", pady=(16, 8))
        self.hint = tk.Label(self.body, text="Hold Ctrl, Shift, or Alt and press a key. Esc cancels.", bg=self.theme["bg"], fg=self.theme["text_muted"], font=self.fonts.small)
        self.hint.pack(fill="x")
        row = tk.Frame(self.body, bg=self.theme["bg"])
        row.pack(side="bottom", fill="x")
        self.save_button = CanvasButton(row, "Use shortcut", self._accept, parent, kind="primary", height=36, padx=16, radius=9, font=self.fonts.button)
        self.save_button.pack(side="right")
        self.save_button.set_enabled(False)
        CanvasButton(row, "Cancel", self.close, parent, kind="ghost", height=36, padx=10, radius=9, font=self.fonts.small_bold).pack(side="right", padx=(0, 6))
        self.win.bind("<KeyPress>", self._on_key)
        self.win.after(120, lambda: self.win.focus_force())

    def _on_key(self, event: Any) -> None:
        if event.keysym == "Escape":
            self.close()
            return
        modifiers = []
        state = event.state
        if state & 0x4:
            modifiers.append("ctrl")
        if state & 0x1:
            modifiers.append("shift")
        if state & 0x8 or state & 0x20000:
            modifiers.append("alt")
        keysym = event.keysym
        if keysym in ("Control_L", "Control_R", "Shift_L", "Shift_R", "Alt_L", "Alt_R", "Super_L", "Super_R", "Win_L"):
            return
        if not modifiers:
            self.hint.configure(text="Add Ctrl, Shift, or Alt. A single key would fire while you type.", fg=self.theme["warn"])
            return
        key = keysym.lower()
        if len(key) > 1:
            if key.startswith("f") and key[1:].isdigit():
                pass
            elif key in ("space", "tab", "enter", "return", "escape", "home", "end", "insert", "delete", "up", "down", "left", "right"):
                key = "enter" if key == "return" else ("esc" if key == "escape" else key)
            else:
                return
        combo = "+".join(modifiers + [key])
        try:
            to_pynput_hotkey(combo)
        except Exception as error:
            self.hint.configure(text=str(error), fg=self.theme["danger"])
            return
        self.captured = combo
        self.preview.configure(text=humanize_hotkey(combo), fg=self.theme["text"])
        self.hint.configure(text="Press Use shortcut to apply this combination.", fg=self.theme["text_muted"])
        self.save_button.set_enabled(True)

    def _accept(self) -> None:
        if self.captured:
            self.on_accept(self.captured)
        self.close()


class SettingsWindow:
    """Full settings surface. Every section is rebuilt from the active palette."""

    SECTIONS: Tuple[Tuple[str, str, str], ...] = (
        ("connection", "Connection", "gear"),
        ("capture", "Capture", "wave"),
        ("answer", "Answer", "check"),
        ("knowledge", "Knowledge base", "doc"),
        ("appearance", "Appearance", "dot"),
        ("about", "About", "external"),
    )

    def __init__(self, main: MainWindow, section: str = "connection"):
        self.main = main
        self.config = main.config
        self.knowledge = main.knowledge
        self.engine = main.engine
        self.theme = main.theme
        self.fonts = main.fonts
        self.section = section if any(key == section for key, _l, _i in self.SECTIONS) else "connection"
        self.alive = True
        self._gen = 0
        self._testing = False
        self._queue: "queue.Queue[Tuple[Callable[..., None], Tuple[Any, ...]]]" = queue.Queue()
        self.report: Optional[Dict[str, Any]] = None
        self._look = LookBook(self.theme, self.fonts)
        self._custom: List[Any] = []
        self._wrap_job: Optional[str] = None
        self._wrap_passes = 0
        self.vars: Dict[str, Any] = {}
        self.entries: Dict[str, Any] = {}
        self.kb_editor: Optional[tk.Text] = None
        self.nav_items: Dict[str, Any] = {}
        self.devices: List[Dict[str, Any]] = []
        self.draft: Dict[str, Any] = {
            "groq_key": self.config.api_key,
            "gladia_key": self.config.gladia_key,
            "base_url": str(self.config.get("base_url") or GROQ_BASE_URL),
            "stt_provider": str(self.config.get("stt_provider") or "groq"),
            "stt_model": str(self.config.get("stt_model") or DEFAULT_STT_MODEL),
            "llm_model": str(self.config.get("llm_model") or DEFAULT_LLM_MODEL),
            "buffer_seconds": self.config.buffer_seconds,
            "device_name": str(self.config.get("device_name") or ""),
            "language": str(self.config.get("language") or "en"),
            "kb_max_chars": int(self.config.get("kb_max_chars") or KB_MAX_CHARS_DEFAULT),
            "hotkey": str(self.config.get("hotkey") or "ctrl+shift+a"),
            "tone": str(self.config.get("tone") or "balanced"),
            "always_on_top": bool(self.config.get("always_on_top")),
            "opacity": float(self.config.get("opacity") or 1.0),
            "theme": self.config.theme,
            "kb_text": self.knowledge.load(),
            "show_transcript": bool(self.config.get("show_transcript")),
        }
        self.win = tk.Toplevel(main.root)
        self.win.title(f"{APP_NAME} - Settings")
        self.win.configure(bg=self.theme["bg"])
        self.win.minsize(700, 540)
        width, height = 900, 640
        screen_w, screen_h = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        width = int(clamp(width, 700, screen_w - 60))
        height = int(clamp(height, 540, screen_h - 80))
        self._size = (width, height)
        x = int(clamp(main.root.winfo_rootx() - 140, 0, max(0, screen_w - width)))
        y = int(clamp(main.root.winfo_rooty() - 40, 0, max(0, screen_h - height - 40)))
        self.win.geometry(f"{width}x{height}+{x}+{y}")
        self.win.transient(main.root)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.win.bind("<Escape>", lambda _e: self.close())
        set_titlebar_dark(self.win, bool(self.theme.get("dark_titlebar")))
        apply_rounded_corners(self.win)
        self.build()
        self._drain_queue()

    def _drain_queue(self) -> None:
        while True:
            try:
                callback, args = self._queue.get_nowait()
            except queue.Empty:
                break
            try:
                callback(*args)
            except Exception:
                traceback.print_exc()
        if self.alive:
            try:
                self.win.after(90, self._drain_queue)
            except Exception:
                pass

    # -- chrome -------------------------------------------------------------
    def build(self) -> None:
        self._gen += 1
        for child in self.win.winfo_children():
            child.destroy()
        self._custom.clear()
        self.nav_items.clear()
        self.entries.clear()
        self.kb_editor = None
        self._look.clear()
        theme, fonts = self.theme, self.fonts
        self.win.configure(bg=theme["bg"])
        apply_ttk_theme(self.win, theme)

        shell = self._look.add(tk.Frame(self.win, bg=theme["bg"]), bg="bg")
        shell.pack(fill="both", expand=True)
        shell.grid_columnconfigure(1, weight=1)
        shell.grid_rowconfigure(0, weight=1)

        rail = self._look.add(tk.Frame(shell, bg=theme["surface"], width=214), bg="surface")
        rail.grid(row=0, column=0, sticky="ns")
        # The rail manages its buttons with pack, so pack propagation is the
        # one that has to be frozen for the width to hold.
        rail.pack_propagate(False)
        rail.grid_propagate(False)
        self._look.add(tk.Frame(shell, bg=theme["border"], width=1), bg="border").grid(row=0, column=1, sticky="nsw")
        rail_head = self._look.add(tk.Frame(rail, bg=theme["surface"]), bg="surface")
        rail_head.pack(fill="x", padx=18, pady=(20, 6))
        self._look.add(tk.Label(rail_head, text="SETTINGS", bg=theme["surface"], fg=theme["text_muted"], font=fonts.eyebrow, anchor="w"), bg="surface", fg="text_muted", font="eyebrow").pack(anchor="w")
        brand_row = self._look.add(tk.Frame(rail_head, bg=theme["surface"]), bg="surface")
        brand_row.pack(anchor="w", pady=(2, 0))
        mark_canvas = tk.Canvas(brand_row, width=22, height=22, bg=theme["surface"], highlightthickness=0, bd=0)
        mark_canvas.pack(side="left")
        draw_brand(mark_canvas, 1, 1, 20, bool(theme.get("dark_titlebar")), theme["accent"])
        self._look.add(tk.Label(brand_row, text=APP_NAME, bg=theme["surface"], fg=theme["text"], font=fonts.display, anchor="w"), bg="surface", fg="text", font="display").pack(side="left", padx=(8, 0))

        for key, label, icon in self.SECTIONS:
            item = NavItem(rail, self, label, icon, key, lambda k=key: self.show_section(k))
            item.pack(fill="x", padx=10, pady=1)
            item.set_active(key == self.section)
            self.nav_items[key] = item
            self._custom.append(item)

        rail_footer = self._look.add(tk.Frame(rail, bg=theme["surface"]), bg="surface")
        rail_footer.pack(side="bottom", fill="x", padx=18, pady=16)
        self._look.add(tk.Label(rail_footer, text=APP_OWNER, bg=theme["surface"], fg=theme["text_muted"], font=fonts.small, anchor="w"), bg="surface", fg="text_muted", font="small").pack(anchor="w")
        self._look.add(tk.Label(rail_footer, text=f"Version {APP_VERSION}", bg=theme["surface"], fg=theme["text_muted"], font=fonts.small, anchor="w"), bg="surface", fg="text_muted", font="small").pack(anchor="w")

        body = self._look.add(tk.Frame(shell, bg=theme["bg"]), bg="bg")
        body.grid(row=0, column=1, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(1, weight=1)

        head = self._look.add(tk.Frame(body, bg=theme["bg"]), bg="bg")
        head.grid(row=0, column=0, sticky="ew", padx=24, pady=(18, 10))
        titles = {
            "connection": ("Connection", "Choose where audio is transcribed and which model writes the answer. Test a key before you rely on it."),
            "capture": ("Capture", "Sawtivo listens to what your speakers play. Your microphone is never opened."),
            "answer": ("Answer", "Control the reply style, shortcut, and window behaviour."),
            "knowledge": ("Knowledge base", "This text is the authority for company facts. Keep it current and specific."),
            "appearance": ("Appearance", "Pick one palette. Light is the default, dark is optional, and both stay consistent."),
            "about": ("About", f"{APP_NAME} {APP_VERSION}. Coded and developed by {APP_OWNER}."),
        }
        self.section_title = self._look.add(tk.Label(head, text=titles[self.section][0], bg=theme["bg"], fg=theme["text"], font=fonts.display, anchor="w"), bg="bg", fg="text", font="display")
        self.section_title.pack(anchor="w")
        subtitle = self._look.add(tk.Label(head, text=titles[self.section][1], bg=theme["bg"], fg=theme["text_muted"], font=fonts.small, anchor="w", justify="left", wraplength=520), bg="bg", fg="text_muted", font="small")
        subtitle.pack(anchor="w", pady=(4, 0))
        head.bind("<Configure>", lambda event, label=subtitle: label.configure(wraplength=max(200, event.width - 4)), add="+")

        self.scroller = ScrollFrame(body, self, bg_token="bg")
        self.scroller.grid(row=1, column=0, sticky="nsew", padx=(24, 12), pady=(0, 8))
        self.content = self.scroller.inner
        self.scroller.canvas.bind("<Configure>", self._schedule_wraps, add="+")

        bar = self._look.add(tk.Frame(body, bg=theme["bg"]), bg="bg")
        bar.grid(row=2, column=0, sticky="ew", padx=24, pady=(6, 16))
        self.save_status = self._look.add(tk.Label(bar, text="", bg=theme["bg"], fg=theme["text_muted"], font=fonts.small, anchor="w"), bg="bg", fg="text_muted", font="small")
        self.save_status.pack(side="left")
        self.save_button = CanvasButton(bar, "Save changes", self.save, self.main, kind="primary", height=38, padx=18, radius=9, font=self.fonts.button, tooltip="Write these settings to your local profile")
        self.save_button.pack(side="right")
        self._custom.append(self.save_button)
        close_button = CanvasButton(bar, "Close", self.close, self.main, kind="ghost", height=38, padx=12, radius=9, font=self.fonts.small_bold, tooltip="Close settings. Unsaved edits are discarded.")
        close_button.pack(side="right", padx=(0, 6))
        self._custom.append(close_button)

        self._render_section()

    def _render_section(self) -> None:
        for child in self.content.winfo_children():
            child.destroy()
        self._custom = [item for item in self._custom if getattr(item, "winfo_exists", lambda: True)()]
        builder = {
            "connection": self._section_connection,
            "capture": self._section_capture,
            "answer": self._section_answer,
            "knowledge": self._section_knowledge,
            "appearance": self._section_appearance,
            "about": self._section_about,
        }[self.section]
        builder(self.content)
        try:
            self.scroller.canvas.yview_moveto(0)
        except Exception:
            pass
        self._wrap_passes = 0
        try:
            self.content.after_idle(self._schedule_wraps)
        except Exception:
            pass

    def show_section(self, section: str) -> None:
        if section not in self.nav_items:
            return
        self._capture_edits()
        self.section = section
        for key, item in self.nav_items.items():
            item.set_active(key == section)
        self.build()

    def _capture_edits(self) -> None:
        try:
            if self.kb_editor is not None and self.kb_editor.winfo_exists():
                self.draft["kb_text"] = self.kb_editor.get("1.0", "end-1c")
        except Exception:
            pass

    def _schedule_wraps(self, _event: Any = None) -> None:
        """Reflow after the window settles, not during the resize event."""
        try:
            if self._wrap_job:
                self.win.after_cancel(self._wrap_job)
        except Exception:
            pass
        try:
            self._wrap_job = self.win.after(24, self._fit_wraps)
        except Exception:
            self._wrap_job = None

    def _fit_wraps(self, _event: Any = None) -> None:
        """Re-wrap every label to the width its parent actually has.

        Settings are resizable, so fixed wrap widths would clip text in a narrow
        window. Each label is measured against its own container instead.
        """
        self._wrap_job = None
        try:
            viewport = self.scroller.canvas.winfo_width()
        except Exception:
            viewport = 0
        if viewport <= 1:
            return
        self._fit_branch(self.content, viewport)
        try:
            overflow = self.content.winfo_reqwidth() > viewport + 2
        except Exception:
            overflow = False
        if overflow and self._wrap_passes < 3:
            # A card can only shrink once its own labels have re-wrapped, so give
            # the layout one more pass instead of leaving clipped text.
            self._wrap_passes += 1
            self._wrap_job = self.win.after(24, self._fit_wraps)

    def _fit_branch(self, parent: Any, viewport: int, depth: int = 0) -> None:
        try:
            children = parent.winfo_children()
        except Exception:
            return
        # Anything inside a card loses the card padding to borders and insets.
        ceiling = max(160, viewport - (36 if depth else 4))
        for child in children:
            try:
                if isinstance(child, tk.Label):
                    room = child.master.winfo_width()
                    target = ceiling if room <= 1 else min(ceiling, max(160, room - 6))
                    current = int(child.cget("wraplength") or 0)
                    if not current:
                        if child.winfo_reqwidth() > target:
                            child.configure(wraplength=target)
                    elif abs(current - target) > 2:
                        child.configure(wraplength=target)
                self._fit_branch(child, viewport, depth + 1)
            except Exception:
                continue

    def refresh_theme(self) -> None:
        if not self.alive:
            return
        self._capture_edits()
        self._gen += 1
        self.theme = self.main.theme
        self.fonts = self.main.fonts
        self._look = LookBook(self.theme, self.fonts)
        try:
            size = (self.win.winfo_width(), self.win.winfo_height())
        except Exception:
            size = self._size
        self.build()
        try:
            # Keep whatever size the reader chose instead of jumping to the
            # rebuild's natural width.
            self.win.geometry(f"{max(int(size[0]), 700)}x{max(int(size[1]), 540)}")
        except Exception:
            pass
        set_titlebar_dark(self.win, bool(self.theme.get("dark_titlebar")))

    def focus(self) -> None:
        try:
            self.win.deiconify()
            self.win.lift()
            self.win.focus_force()
        except Exception:
            pass

    def close(self) -> None:
        self.alive = False
        try:
            self.win.destroy()
        except Exception:
            pass

    # -- field helpers ------------------------------------------------------
    def _label(self, parent: Any, text: str, token: str = "text", font: str = "body_bold") -> Any:
        return self._look.add(tk.Label(parent, text=text, bg=self.theme["bg"], fg=self.theme[token], font=getattr(self.fonts, font), anchor="w", justify="left"), bg="bg", fg=token, font=font)

    def _hint(self, parent: Any, text: str) -> Any:
        return self._look.add(tk.Label(parent, text=text, bg=self.theme["bg"], fg=self.theme["text_muted"], font=self.fonts.small, anchor="w", justify="left", wraplength=480), bg="bg", fg="text_muted", font="small")

    def _entry(self, parent: Any, key: str, show: Optional[str] = None, width: int = 40) -> tk.Entry:
        entry = tk.Entry(
            parent, textvariable=self.vars[key], show=show or "", width=width,
            font=self.fonts.body, bg=self.theme["surface"], fg=self.theme["text"],
            insertbackground=self.theme["text"], relief="flat", bd=0,
            highlightthickness=1, highlightbackground=self.theme["border"],
            highlightcolor=self.theme["accent"],
        )
        entry.pack(side="left", fill="x", expand=True, ipady=5)
        self.entries[key] = entry
        return entry

    def _string_var(self, key: str) -> Any:
        var = tk.StringVar(value=str(self.draft.get(key, "")))
        var.trace_add("write", lambda *_a: self.draft.__setitem__(key, var.get()))
        self.vars[key] = var
        return var

    def _card(self, parent: Any) -> tk.Frame:
        card = self._look.add(
            tk.Frame(parent, bg=self.theme["surface"], highlightthickness=1, highlightbackground=self.theme["border"]),
            bg="surface", highlightbackground="border",
        )
        card.pack(fill="x", pady=(0, 12))
        inner = self._look.add(tk.Frame(card, bg=self.theme["surface"]), bg="surface")
        inner.pack(fill="both", expand=True, padx=16, pady=14)
        return inner

    # -- section: connection ------------------------------------------------
    def _section_connection(self, parent: Any) -> None:
        theme, fonts = self.theme, self.fonts
        self._label(parent, "Speech to text provider", "text_muted", "eyebrow").pack(fill="x", pady=(0, 6))
        card = self._card(parent)
        segmented = SegmentedControl(
            card, self.main,
            [("groq", "Groq Whisper"), ("gladia", "Gladia")],
            self.draft["stt_provider"],
            self._on_provider_change,
        )
        segmented.pack(fill="x", pady=(0, 10))
        self._custom.append(segmented)
        self._hint(card, "Groq Whisper answers in about one second. Gladia queues jobs, so it is slower, and it is here for testing an alternative provider.").pack(fill="x")

        self._label(parent, "Groq API key", "text_muted", "eyebrow").pack(fill="x", pady=(4, 6))
        card = self._card(parent)
        row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        row.pack(fill="x")
        self._string_var("groq_key")
        self._entry(row, "groq_key", show="*")
        reveal = IconButton(row, "dot", self._toggle_reveal, self.main, tooltip="Show or hide the key", size=28, icon_size=12)
        reveal.pack(side="right", padx=(6, 0))
        self._custom.append(reveal)
        self.groq_key_entry = self.entries["groq_key"]
        self._hint(card, "Key looks like gsk_... . It is encrypted with Windows DPAPI and never leaves your computer except in requests to the endpoint below.").pack(fill="x", pady=(8, 0))

        self._label(parent, "Gladia API key (optional)", "text_muted", "eyebrow").pack(fill="x", pady=(4, 6))
        card = self._card(parent)
        row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        row.pack(fill="x")
        self._string_var("gladia_key")
        self._entry(row, "gladia_key", show="*")
        gladia_reveal = IconButton(row, "dot", self._toggle_gladia_reveal, self.main, tooltip="Show or hide the Gladia key", size=28, icon_size=12)
        gladia_reveal.pack(side="right", padx=(6, 0))
        self._custom.append(gladia_reveal)

        self._label(parent, "Endpoint and models", "text_muted", "eyebrow").pack(fill="x", pady=(4, 6))
        card = self._card(parent)
        self._string_var("base_url")
        base_row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        base_row.pack(fill="x", pady=(0, 4))
        self._entry(base_row, "base_url")
        self._hint(card, "Any OpenAI compatible endpoint works for the answer model. Groq is the default.").pack(fill="x", pady=(0, 10))
        models_row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        models_row.pack(fill="x")
        self._label(models_row, "Transcription model", "text_soft", "small_bold").pack(anchor="w", pady=(0, 4))
        self._string_var("stt_model")
        stt_combo = ComboboxField(models_row, self, "stt_model", [DEFAULT_STT_MODEL, "whisper-large-v3"])
        stt_combo.pack(fill="x", pady=(0, 8))
        self._label(models_row, "Answer model", "text_soft", "small_bold").pack(anchor="w", pady=(0, 4))
        self._string_var("llm_model")
        llm_combo = ComboboxField(models_row, self, "llm_model", [DEFAULT_LLM_MODEL] + list(FALLBACK_LLM_MODELS))
        llm_combo.pack(fill="x")
        self._hint(card, "Groq retired llama-3.3-70b-versatile for most plans in August 2026. When your key cannot reach it, Sawtivo uses openai/gpt-oss-120b automatically.").pack(fill="x", pady=(8, 0))

        action_row = self._look.add(tk.Frame(parent, bg=theme["bg"]), bg="bg")
        action_row.pack(fill="x", pady=(0, 10))
        self.test_button = CanvasButton(action_row, "Test connection", self.run_test, self.main, kind="primary", height=38, padx=16, radius=9, font=self.fonts.button, tooltip="Sends a short silent clip and a test question to confirm every route works")
        self.test_button.pack(side="left")
        self._custom.append(self.test_button)
        refresh = CanvasButton(action_row, "Refresh models", self.refresh_models, self.main, kind="secondary", height=38, padx=14, radius=9, font=self.fonts.small_bold, icon="refresh", tooltip="Load the model list this key can actually use")
        refresh.pack(side="left", padx=(8, 0))
        self._custom.append(refresh)

        self.report_host = self._look.add(tk.Frame(parent, bg=theme["bg"]), bg="bg")
        self.report_host.pack(fill="x")
        if self._testing:
            self._render_testing()
        elif self.report:
            self._render_report(self.report)

    def _on_provider_change(self, value: str) -> None:
        self.draft["stt_provider"] = value
        self.save_status.configure(text="Provider selected. Save changes to apply.")

    def _toggle_reveal(self) -> None:
        for entry in (getattr(self, "groq_key_entry", None),):
            if entry is None or not entry.winfo_exists():
                continue
            entry.configure(show="" if entry.cget("show") else "*")

    def _toggle_gladia_reveal(self) -> None:
        for key in ("gladia_key",):
            entry = self.entries.get(key)
            if entry is not None and entry.winfo_exists():
                entry.configure(show="" if entry.cget("show") else "*")

    def _draft_settings(self) -> Dict[str, Any]:
        return {
            "api_key": str(self.vars.get("groq_key").get() if self.vars.get("groq_key") else self.draft["groq_key"]).strip(),
            "gladia_key": str(self.vars.get("gladia_key").get() if self.vars.get("gladia_key") else self.draft["gladia_key"]).strip(),
            "base_url": (str(self.vars.get("base_url").get()) if self.vars.get("base_url") else self.draft["base_url"]).strip(),
            "stt_provider": str(self.draft.get("stt_provider") or "groq"),
            "stt_model": (str(self.vars.get("stt_model").get()) if self.vars.get("stt_model") else self.draft["stt_model"]).strip() or DEFAULT_STT_MODEL,
            "llm_model": (str(self.vars.get("llm_model").get()) if self.vars.get("llm_model") else self.draft["llm_model"]).strip() or DEFAULT_LLM_MODEL,
            "language": str(self.draft.get("language") or "en"),
        }

    def run_test(self) -> None:
        if self._testing:
            return
        settings = self._draft_settings()
        self._testing = True
        self.report = None
        self.test_button.set_enabled(False)
        self.test_button.set_text("Testing...")
        self._render_testing()
        gen = self._gen

        def worker() -> None:
            try:
                report = self.engine.test_connection(settings)
            except Exception as error:
                report = {"ok": False, "checks": [{"id": "fatal", "label": "Test failed", "ok": False, "detail": str(error), "seconds": 0.0}], "models": []}
            self._queue.put((self._finish_test, (report, gen)))

        threading.Thread(target=worker, name="sawtivo-test", daemon=True).start()

    def _finish_test(self, report: Dict[str, Any], gen: int) -> None:
        self._testing = False
        if not self.alive or gen != self._gen:
            return
        self.report = report
        try:
            self.test_button.set_enabled(True)
            self.test_button.set_text("Test connection")
        except Exception:
            pass
        self._render_report(report)
        self.save_status.configure(text="All routes passed" if report.get("ok") else "Some routes need attention")

    def _render_testing(self) -> None:
        for child in self.report_host.winfo_children():
            child.destroy()
        card = self._look.add(tk.Frame(self.report_host, bg=self.theme["surface"], highlightthickness=1, highlightbackground=self.theme["border"]), bg="surface", highlightbackground="border")
        card.pack(fill="x")
        inner = self._look.add(tk.Frame(card, bg=self.theme["surface"]), bg="surface")
        inner.pack(fill="both", expand=True, padx=16, pady=14)
        self._label(inner, "Checking keys, transcription, and the answer model", "text_soft", "body_bold").pack(anchor="w")
        skeleton = Skeleton(inner, self.main, height=70)
        skeleton.pack(fill="x", pady=(8, 0))
        skeleton.start()
        self._custom.append(skeleton)

    def _render_report(self, report: Dict[str, Any]) -> None:
        if not getattr(self, "report_host", None) or not self.report_host.winfo_exists():
            return
        for child in self.report_host.winfo_children():
            child.destroy()
        card = self._look.add(tk.Frame(self.report_host, bg=self.theme["surface"], highlightthickness=1, highlightbackground=self.theme["border"]), bg="surface", highlightbackground="border")
        card.pack(fill="x")
        inner = self._look.add(tk.Frame(card, bg=self.theme["surface"]), bg="surface")
        inner.pack(fill="both", expand=True, padx=16, pady=12)
        head = self._look.add(tk.Frame(inner, bg=self.theme["surface"]), bg="surface")
        head.pack(fill="x", pady=(0, 6))
        status_text = "Everything works" if report.get("ok") else "Fix the red rows to continue"
        token = "success" if report.get("ok") else "danger"
        self._look.add(tk.Label(head, text=status_text, bg=self.theme["surface"], fg=self.theme[token], font=self.fonts.body_bold, anchor="w"), bg="surface", fg=token, font="body_bold").pack(side="left")
        if report.get("endpoint"):
            self._look.add(tk.Label(head, text=report["endpoint"], bg=self.theme["surface"], fg=self.theme["text_muted"], font=self.fonts.mono, anchor="e"), bg="surface", fg="text_muted", font="mono").pack(side="right")
        for item in report.get("checks", []):
            self._render_check(inner, item)
        if report.get("models"):
            self._look.add(tk.Label(inner, text="Models on this key: " + ", ".join(report["models"][:6]) + ("..." if len(report["models"]) > 6 else ""), bg=self.theme["surface"], fg=self.theme["text_muted"], font=self.fonts.small, anchor="w", justify="left", wraplength=520), bg="surface", fg="text_muted", font="small").pack(fill="x", pady=(8, 0))

    def _render_check(self, parent: Any, item: Dict[str, Any]) -> None:
        theme = self.theme
        row = self._look.add(tk.Frame(parent, bg=theme["surface"]), bg="surface")
        row.pack(fill="x", pady=3)
        ok = item.get("ok")
        color = theme["success"] if ok is True else (theme["danger"] if ok is False else theme["text_muted"])
        dot = tk.Canvas(row, width=12, height=12, bg=theme["surface"], highlightthickness=0, bd=0)
        dot.pack(side="left", padx=(0, 8), pady=(4, 0))
        dot.create_oval(2, 2, 10, 10, outline="", fill=color)
        text = self._look.add(tk.Frame(row, bg=theme["surface"]), bg="surface")
        text.pack(side="left", fill="x", expand=True)
        self._look.add(tk.Label(text, text=item.get("label", ""), bg=theme["surface"], fg=theme["text"], font=self.fonts.small_bold, anchor="w"), bg="surface", fg="text", font="small_bold").pack(anchor="w")
        self._look.add(tk.Label(text, text=str(item.get("detail") or ""), bg=theme["surface"], fg=theme["text_muted"], font=self.fonts.small, anchor="w", justify="left", wraplength=430), bg="surface", fg="text_muted", font="small").pack(anchor="w")
        seconds = float(item.get("seconds") or 0.0)
        if seconds > 0:
            self._look.add(tk.Label(row, text=f"{seconds:.2f}s", bg=theme["surface"], fg=theme["text_muted"], font=self.fonts.mono, anchor="e"), bg="surface", fg="text_muted", font="mono").pack(side="right", padx=(8, 0), pady=(2, 0))

    def refresh_models(self) -> None:
        settings = self._draft_settings()
        self.save_status.configure(text="Loading models...")

        def worker() -> None:
            try:
                models = GroqClient(settings["api_key"], settings["base_url"]).list_models()
                error = ""
            except SawtivoError as exc:
                models, error = [], f"{exc.message} {exc.hint}".strip()
            except Exception as exc:
                models, error = [], str(exc)
            self._queue.put((self._apply_models, (models, error)))

        threading.Thread(target=worker, name="sawtivo-models", daemon=True).start()

    def _apply_models(self, models: List[str], error: str) -> None:
        if not self.alive:
            return
        if error:
            self.save_status.configure(text=error[:110], fg=self.theme["danger"])
            return
        stt_models = [m for m in models if "whisper" in m.lower()]
        llm_models = [m for m in models if "whisper" not in m.lower()]
        for key, values in (("stt_model", stt_models), ("llm_model", llm_models)):
            widget = self.entries.get(key)
            if widget is not None:
                try:
                    widget.configure(values=values)
                except Exception:
                    pass
        self.draft["_model_list"] = models
        self.save_status.configure(
            text=f"{len(models)} models loaded. Pick one, then save.",
            fg=self.theme["text_muted"],
        )

    # -- section: capture ---------------------------------------------------
    def _section_capture(self, parent: Any) -> None:
        theme, fonts = self.theme, self.fonts
        try:
            self.devices = list_loopback_devices()
            device_error = ""
        except Exception as error:
            self.devices, device_error = [], str(error)

        self._label(parent, "Output device to listen to", "text_muted", "eyebrow").pack(fill="x", pady=(0, 6))
        card = self._card(parent)
        row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        row.pack(fill="x")
        names = [f"{d['name']}" for d in self.devices]
        current = str(self.draft.get("device_name") or "")
        if current not in names:
            current = names[0] if names else "No loopback device found"
        device_var = tk.StringVar(value=current)
        self.vars["device_name"] = device_var
        device_var.trace_add("write", lambda *_a: self.draft.__setitem__("device_name", device_var.get()))
        combo = ComboboxField(row, self, "device_name", names)
        combo.pack(side="left", fill="x", expand=True)
        refresh = CanvasButton(row, "Refresh", self._refresh_devices, self.main, kind="secondary", height=32, padx=10, radius=8, font=self.fonts.small_bold, icon="refresh")
        refresh.pack(side="right", padx=(8, 0))
        self._custom.append(refresh)
        if device_error:
            self._hint(card, device_error).pack(fill="x", pady=(8, 0))
        else:
            self._hint(card, "Choose the endpoint that plays your customer's voice. Headset loops appear once the headset is connected.").pack(fill="x", pady=(8, 0))

        self._label(parent, "Memory buffer", "text_muted", "eyebrow").pack(fill="x", pady=(4, 6))
        card = self._card(parent)
        slider_row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        slider_row.pack(fill="x")
        seconds_var = tk.IntVar(value=int(self.draft["buffer_seconds"]))
        self.vars["buffer_seconds"] = seconds_var
        value_label = self._look.add(tk.Label(slider_row, text=f"{seconds_var.get()} seconds", bg=theme["surface"], fg=theme["text"], font=self.fonts.body_bold, anchor="e"), bg="surface", fg="text", font="body_bold")
        value_label.pack(side="right")
        scale = tk.Scale(
            slider_row, from_=BUFFER_SECONDS_MIN, to=BUFFER_SECONDS_MAX, orient="horizontal",
            variable=seconds_var, showvalue=False, bg=theme["surface"], fg=theme["text"],
            troughcolor=theme["surface_3"], activebackground=theme["accent"],
            highlightthickness=0, bd=0, sliderrelief="flat", sliderlength=18,
            command=lambda v: self._on_buffer_change(int(float(v)), value_label),
        )
        scale.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self._custom.append(scale)
        memory_label = self._look.add(tk.Label(card, text="", bg=theme["surface"], fg=theme["text_muted"], font=self.fonts.small, anchor="w"), bg="surface", fg="text_muted", font="small")
        memory_label.pack(fill="x", pady=(6, 0))
        self._memory_label = memory_label
        self._on_buffer_change(seconds_var.get(), value_label)
        self._hint(card, "Only this much audio is kept, and only in RAM. Older audio is overwritten as the call continues. Closed, the buffer disappears.").pack(fill="x", pady=(6, 0))

        self._label(parent, "Live check", "text_muted", "eyebrow").pack(fill="x", pady=(4, 6))
        card = self._card(parent)
        live_row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        live_row.pack(fill="x")
        meter = LevelMeter(live_row, self.main, width=90, height=26)
        meter.pack(side="left")
        self._custom.append(meter)
        self.live_label = self._look.add(tk.Label(live_row, text="", bg=theme["surface"], fg=theme["text_muted"], font=self.fonts.small, anchor="w"), bg="surface", fg="text_muted", font="small")
        self.live_label.pack(side="left", padx=(12, 0))
        buttons = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        buttons.pack(fill="x", pady=(10, 0))
        start_stop = CanvasButton(buttons, "Pause listening" if self.main.capture.running else "Start listening", self._toggle_capture, self.main, kind="secondary", height=34, padx=12, radius=8, font=self.fonts.small_bold)
        start_stop.pack(side="left")
        self._custom.append(start_stop)
        self.capture_button = start_stop
        open_sound = CanvasButton(buttons, "Windows sound settings", lambda: self._open_windows("ms-settings:sound"), self.main, kind="ghost", height=34, padx=10, radius=8, font=self.fonts.small_bold, icon="external")
        open_sound.pack(side="left", padx=(6, 0))
        self._custom.append(open_sound)
        self._poll_live()

    def _on_buffer_change(self, value: int, label: Any) -> None:
        value = int(clamp(value, BUFFER_SECONDS_MIN, BUFFER_SECONDS_MAX))
        self.draft["buffer_seconds"] = value
        try:
            label.configure(text=f"{value} seconds")
            self._memory_label.configure(text=f"Buffer size in RAM: {human_bytes(value * TARGET_RATE * 2)} at 16 kHz mono")
        except Exception:
            pass

    def _poll_live(self) -> None:
        if not self.alive or self.section != "capture":
            return
        try:
            capture = self.main.capture
            for widget in self._custom:
                if isinstance(widget, LevelMeter):
                    widget.set_level(capture.level)
            self.live_label.configure(
                text=("Listening. " if capture.running else "Stopped. ") + f"{capture.seconds_buffered:.0f}s buffered",
                fg=self.theme["text_soft"] if capture.running else self.theme["text_muted"],
            )
            self.win.after(120, self._poll_live)
        except Exception:
            pass

    def _toggle_capture(self) -> None:
        self.main.toggle_listening()
        if hasattr(self, "capture_button"):
            try:
                self.capture_button.set_text("Pause listening" if self.main.capture.running else "Start listening")
            except Exception:
                pass

    def _refresh_devices(self) -> None:
        self._capture_edits()
        self.build()

    def _open_windows(self, target: str) -> None:
        try:
            os.startfile(target)
        except Exception:
            self.main.toast("Windows refused to open that page")

    # -- section: answer ----------------------------------------------------
    def _section_answer(self, parent: Any) -> None:
        theme, fonts = self.theme, self.fonts
        self._label(parent, "Shortcut", "text_muted", "eyebrow").pack(fill="x", pady=(0, 6))
        card = self._card(parent)
        row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        row.pack(fill="x")
        self.hotkey_label = self._look.add(tk.Label(row, text=humanize_hotkey(self.draft["hotkey"]), bg=theme["surface"], fg=theme["text"], font=self.fonts.display, anchor="w"), bg="surface", fg="text", font="display")
        self.hotkey_label.pack(side="left")
        change = CanvasButton(row, "Change shortcut", self._change_hotkey, self.main, kind="secondary", height=34, padx=12, radius=8, font=self.fonts.small_bold)
        change.pack(side="right")
        self._custom.append(change)
        self._hint(card, f"A global shortcut, so it works while your CRM is focused. {humanize_hotkey(self.config.get('pause_hotkey') or 'ctrl+shift+p')} pauses and resumes listening.").pack(fill="x", pady=(8, 0))

        self._label(parent, "Reply style", "text_muted", "eyebrow").pack(fill="x", pady=(4, 6))
        card = self._card(parent)
        tone_row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        tone_row.pack(fill="x")
        self.tone_buttons: Dict[str, Any] = {}
        for value in ("short", "balanced", "detailed"):
            chosen = str(self.draft.get("tone") or "balanced") == value
            button = CanvasButton(
                tone_row, TONE_LABELS[value], lambda v=value: self._choose_tone(v), self.main,
                kind="primary" if chosen else "secondary", height=32, padx=14, radius=8,
                font=self.fonts.small_bold, tooltip=TONE_LINES[value],
            )
            button.pack(side="left", padx=(0, 6))
            self.tone_buttons[value] = button
            self._custom.append(button)
        self._hint(card, "Short keeps replies to one line, Balanced to two, Detailed adds a next step. The rules for accuracy and clean speech stay the same.").pack(fill="x", pady=(10, 0))

        self._label(parent, "Behaviour", "text_muted", "eyebrow").pack(fill="x", pady=(4, 6))
        card = self._card(parent)
        pin_row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        pin_row.pack(fill="x", pady=(0, 10))
        self._look.add(tk.Label(pin_row, text="Keep window above other apps", bg=theme["surface"], fg=theme["text"], font=self.fonts.body, anchor="w"), bg="surface", fg="text", font="body").pack(side="left")
        pin_toggle = ToggleSwitch(pin_row, self.main, bool(self.draft["always_on_top"]), self._on_pin_toggle, tooltip="Pinned windows stay visible during calls")
        pin_toggle.pack(side="right")
        self._custom.append(pin_toggle)

        read_row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        read_row.pack(fill="x", pady=(0, 10))
        self._look.add(tk.Label(read_row, text="Read each reply aloud automatically", bg=theme["surface"], fg=theme["text"], font=self.fonts.body, anchor="w"), bg="surface", fg="text", font="body").pack(side="left")
        read_toggle = ToggleSwitch(
            read_row, self.main, bool(self.draft.get("auto_read", self.config.get("auto_read"))),
            self._on_auto_read, tooltip="Uses the voice already installed with Windows",
        )
        read_toggle.pack(side="right")
        self._custom.append(read_toggle)

        opacity_row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        opacity_row.pack(fill="x", pady=(0, 6))
        self._look.add(tk.Label(opacity_row, text="Window opacity", bg=theme["surface"], fg=theme["text"], font=self.fonts.body, anchor="w"), bg="surface", fg="text", font="body").pack(side="left")
        opacity_var = tk.IntVar(value=int(round(float(self.draft["opacity"]) * 100)))
        self.vars["opacity"] = opacity_var
        opacity_label = self._look.add(tk.Label(opacity_row, text=f"{opacity_var.get()}%", bg=theme["surface"], fg=theme["text_muted"], font=self.fonts.small_bold, anchor="e"), bg="surface", fg="text_muted", font="small_bold")
        opacity_label.pack(side="right")
        scale = tk.Scale(
            opacity_row, from_=70, to=100, orient="horizontal", variable=opacity_var, showvalue=False,
            bg=theme["surface"], fg=theme["text"], troughcolor=theme["surface_3"],
            activebackground=theme["accent"], highlightthickness=0, bd=0, sliderrelief="flat", sliderlength=16,
            command=lambda v: self._on_opacity(int(float(v)), opacity_label),
        )
        scale.pack(side="left", fill="x", expand=True, padx=12)
        self._custom.append(scale)

        self._label(parent, "Reply language and limits", "text_muted", "eyebrow").pack(fill="x", pady=(4, 6))
        card = self._card(parent)
        lang_row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        lang_row.pack(fill="x", pady=(0, 10))
        self._label(lang_row, "Spoken language", "text_soft", "small_bold").pack(side="left")
        language_names = {"en": "English", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian", "pt": "Portuguese", "nl": "Dutch", "ar": "Arabic", "hi": "Hindi", "ur": "Urdu", "tr": "Turkish", "pl": "Polish"}
        language_var = tk.StringVar(value=language_names.get(self.draft["language"], "English"))
        self.vars["language_name"] = language_var
        lang_combo = ComboboxField(lang_row, self, "language_name", list(language_names.values()), width=16)
        lang_combo.pack(side="right")
        self._language_map = {label: code for code, label in language_names.items()}
        language_var.trace_add("write", lambda *_a: self.draft.__setitem__("language", self._language_map.get(language_var.get(), "en")))

        chars_row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        chars_row.pack(fill="x")
        self._label(chars_row, "Knowledge base characters per request", "text_soft", "small_bold").pack(side="left")
        chars_var = tk.StringVar(value=str(self.draft["kb_max_chars"]))
        self.vars["kb_max_chars"] = chars_var
        chars_var.trace_add("write", lambda *_a: self.draft.__setitem__("kb_max_chars", self._safe_int(chars_var.get(), KB_MAX_CHARS_DEFAULT)))
        entry = tk.Entry(
            chars_row, textvariable=chars_var, width=8, font=self.fonts.body, justify="right",
            bg=theme["surface"], fg=theme["text"], insertbackground=theme["text"], relief="flat", bd=0,
            highlightthickness=1, highlightbackground=theme["border"], highlightcolor=theme["accent"],
        )
        entry.pack(side="right", ipady=4)
        self.entries["kb_max_chars"] = entry
        self._hint(card, "A larger window helps long policies, but it costs tokens. 12000 characters is a good balance.").pack(fill="x", pady=(8, 0))

        self._label(parent, "System prompt", "text_muted", "eyebrow").pack(fill="x", pady=(4, 6))
        card = self._card(parent)
        preview = self._look.add(tk.Label(card, text=SYSTEM_PROMPT.splitlines()[0] + " ...", bg=theme["surface"], fg=theme["text_soft"], font=self.fonts.small, anchor="w", justify="left", wraplength=500), bg="surface", fg="text_soft", font="small")
        preview.pack(fill="x")
        view = CanvasButton(card, "View full prompt", self._view_prompt, self.main, kind="ghost", height=32, padx=10, radius=8, font=self.fonts.small_bold, icon="doc")
        view.pack(anchor="w", pady=(8, 0))
        self._custom.append(view)
        self._hint(card, "Fixed on purpose. The rules keep replies short, dash free, and free of litotes so you can read them aloud.").pack(fill="x", pady=(8, 0))

    def _safe_int(self, value: str, fallback: int) -> int:
        try:
            return int(float(value))
        except Exception:
            return fallback

    def _on_auto_read(self, value: bool) -> None:
        self.draft["auto_read"] = value
        self.save_status.configure(text="Auto read updated. Save to keep it.")

    def _on_pin_toggle(self, value: bool) -> None:
        self.draft["always_on_top"] = value
        try:
            self.main.root.attributes("-topmost", value)
        except Exception:
            pass
        self.save_status.configure(text="Window pin updated. Save to keep it.")

    def _on_opacity(self, value: int, label: Any) -> None:
        self.draft["opacity"] = value / 100.0
        try:
            label.configure(text=f"{value}%")
            self.main.root.attributes("-alpha", value / 100.0)
        except Exception:
            pass

    def _change_hotkey(self) -> None:
        def accept(combo: str) -> None:
            self.draft["hotkey"] = combo
            try:
                self.hotkey_label.configure(text=humanize_hotkey(combo))
            except Exception:
                pass
            self.save_status.configure(text="Shortcut captured. Save changes to apply.")

        HotkeyDialog(self.main, self.draft["hotkey"], accept)

    def _view_prompt(self) -> None:
        LegalWindow(self.main, "System prompt", SYSTEM_PROMPT)

    # -- section: knowledge -------------------------------------------------
    def _section_knowledge(self, parent: Any) -> None:
        theme, fonts = self.theme, self.fonts
        self._label(parent, "Knowledge base file", "text_muted", "eyebrow").pack(fill="x", pady=(0, 6))
        card = self._card(parent)
        path_row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        path_row.pack(fill="x", pady=(0, 10))
        self._look.add(tk.Label(path_row, text=self.knowledge.path, bg=theme["surface"], fg=theme["text_muted"], font=self.fonts.mono, anchor="w", justify="left"), bg="surface", fg="text_muted", font="mono").pack(fill="x")
        open_folder = CanvasButton(path_row, "Open folder", self._open_folder, self.main, kind="ghost", height=28, padx=8, radius=7, font=self.fonts.small_bold, icon="external")
        open_folder.pack(anchor="w", pady=(6, 0))
        self._custom.append(open_folder)

        editor_card = self._look.add(tk.Frame(card, bg=theme["surface_2"], highlightthickness=1, highlightbackground=theme["border"]), bg="surface_2", highlightbackground="border")
        editor_card.pack(fill="both", expand=True)
        editor = tk.Text(
            editor_card, width=1, height=13, wrap="word", font=self.fonts.mono,
            bg=theme["surface_2"], fg=theme["text"], insertbackground=theme["text"],
            relief="flat", bd=0, highlightthickness=0, padx=12, pady=10,
            selectbackground=theme["accent_soft"], selectforeground=theme["text"], undo=True,
        )
        scrollbar = SlimScrollbar(editor_card, self, editor.yview, width=8, bg_token="surface_2")
        scrollbar.pack(side="right", fill="y", pady=6, padx=(0, 4))
        editor.configure(yscrollcommand=scrollbar.set)
        editor.pack(side="left", fill="both", expand=True)
        self._custom.append(scrollbar)
        editor.insert("1.0", self.draft["kb_text"])
        self.kb_editor = editor
        editor.bind("<<Modified>>", self._on_kb_modified)
        editor.edit_modified(False)

        self.kb_stats = self._look.add(tk.Label(card, text="", bg=theme["surface"], fg=theme["text_muted"], font=self.fonts.small, anchor="w", justify="left"), bg="surface", fg="text_muted", font="small")
        self.kb_stats.pack(fill="x", pady=(8, 0))
        stats_row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        stats_row.pack(fill="x", pady=(6, 0))
        sample = CanvasButton(stats_row, "Insert sample", self._insert_sample, self.main, kind="ghost", height=28, padx=8, radius=7, font=self.fonts.small_bold)
        sample.pack(side="right")
        self._custom.append(sample)
        save_kb = CanvasButton(stats_row, "Save", self.save, self.main, kind="secondary", height=28, padx=10, radius=7, font=self.fonts.small_bold, tooltip="Write the knowledge base to your local profile")
        save_kb.pack(side="right", padx=(0, 6))
        self._custom.append(save_kb)
        self._update_kb_stats()

    def _on_kb_modified(self, _event: Any) -> None:
        if self.kb_editor is None:
            return
        if self.kb_editor.edit_modified():
            self.draft["kb_text"] = self.kb_editor.get("1.0", "end-1c")
            self._update_kb_stats()
            self.kb_editor.edit_modified(False)

    def _update_kb_stats(self) -> None:
        try:
            text = self.draft["kb_text"]
            chars = len(text)
            entries = len([line for line in text.splitlines() if line.strip()])
            limit = int(self.draft.get("kb_max_chars") or KB_MAX_CHARS_DEFAULT)
            state = "over the request limit" if chars > limit else "within the request limit"
            self.kb_stats.configure(
                text=f"{chars} characters, {entries} lines, {state}",
                fg=self.theme["warn"] if chars > limit else self.theme["text_muted"],
            )
        except Exception:
            pass

    def _insert_sample(self) -> None:
        if self.kb_editor is None:
            return
        self.kb_editor.delete("1.0", "end")
        self.kb_editor.insert("1.0", SAMPLE_KNOWLEDGE_BASE)
        self.draft["kb_text"] = SAMPLE_KNOWLEDGE_BASE
        self._update_kb_stats()

    def _open_folder(self) -> None:
        try:
            os.startfile(os.path.dirname(self.knowledge.path))
        except Exception:
            self.main.toast("Could not open the folder")

    # -- section: appearance ------------------------------------------------
    def _section_appearance(self, parent: Any) -> None:
        theme, fonts = self.theme, self.fonts
        self._label(parent, "Palette", "text_muted", "eyebrow").pack(fill="x", pady=(0, 8))
        row = self._look.add(tk.Frame(parent, bg=theme["bg"]), bg="bg")
        row.pack(fill="x", pady=(0, 12))
        for name, label, description in (
            ("light", "Daylight", "White surfaces, deep green accent. The default."),
            ("dark", "Midnight", "Charcoal surfaces, mint accent for late shifts."),
        ):
            card = ThemePreview(row, self.main, name, label, description, self._choose_theme)
            card.pack(side="left", fill="both", expand=True, padx=(0, 10) if name == "light" else (0, 0))
            self._custom.append(card)
        self._hint(parent, "Both palettes use the same token names, so a color from one can never leak into the other. Switching rebuilds the interface from the selected palette.").pack(fill="x")

        self._label(parent, "Privacy reminder", "text_muted", "eyebrow").pack(fill="x", pady=(16, 6))
        card = self._card(parent)
        for line in (
            "Audio is captured from your speakers only.",
            "The last 35 seconds live in RAM and are overwritten as the call continues.",
            "Nothing is written to disk until you press Get Answer.",
        ):
            self._look.add(tk.Label(card, text="-  " + line, bg=theme["surface"], fg=theme["text_soft"], font=self.fonts.small, anchor="w", justify="left", wraplength=520), bg="surface", fg="text_soft", font="small").pack(fill="x", pady=1)

    def _choose_theme(self, name: str) -> None:
        if name == self.draft["theme"]:
            return
        self.draft["theme"] = name
        self.config.set("theme", name)
        self.config.save()
        self.main.apply_theme()
        self.save_status.configure(text=f"{THEMES[name]['name']} palette active")

    def _choose_tone(self, value: str) -> None:
        if str(self.draft.get("tone") or "balanced") == value:
            return
        self.draft["tone"] = value
        for name, button in getattr(self, "tone_buttons", {}).items():
            button.kind = "primary" if name == value else "secondary"
            button.redraw()
        self.save_status.configure(text=f"{TONE_LABELS.get(value, value)} replies selected. Save changes to apply.")

    # -- section: about -----------------------------------------------------
    def _section_about(self, parent: Any) -> None:
        theme, fonts = self.theme, self.fonts
        card = self._card(parent)
        logo_row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        logo_row.pack(fill="x")
        logo = tk.Canvas(logo_row, width=40, height=40, bg=theme["surface"], highlightthickness=0, bd=0)
        logo.pack(side="left")
        draw_brand(logo, 2, 2, 36, bool(theme.get("dark_titlebar")), theme["accent"])
        titles = self._look.add(tk.Frame(logo_row, bg=theme["surface"]), bg="surface")
        titles.pack(side="left", padx=(12, 0))
        self._look.add(tk.Label(titles, text=APP_NAME, bg=theme["surface"], fg=theme["text"], font=self.fonts.display, anchor="w"), bg="surface", fg="text", font="display").pack(anchor="w")
        self._look.add(tk.Label(titles, text=f"Version {APP_VERSION}  |  {APP_TAGLINE}", bg=theme["surface"], fg=theme["text_muted"], font=self.fonts.small, anchor="w"), bg="surface", fg="text_muted", font="small").pack(anchor="w")
        self._look.add(tk.Label(card, text=f"Owner and author: {APP_OWNER}", bg=theme["surface"], fg=theme["text_soft"], font=self.fonts.body, anchor="w"), bg="surface", fg="text_soft", font="body").pack(fill="x", pady=(14, 2))
        self._look.add(tk.Label(card, text=APP_CREDIT, bg=theme["surface"], fg=theme["text_soft"], font=self.fonts.small, anchor="w", wraplength=520, justify="left"), bg="surface", fg="text_soft", font="small").pack(fill="x", pady=(0, 6))
        self._look.add(tk.Label(card, text=APP_COPYRIGHT, bg=theme["surface"], fg=theme["text_muted"], font=self.fonts.small, anchor="w"), bg="surface", fg="text_muted", font="small").pack(fill="x")
        self._look.add(tk.Label(card, text=f"Licence: {APP_LICENSE}", bg=theme["surface"], fg=theme["text_muted"], font=self.fonts.small, anchor="w"), bg="surface", fg="text_muted", font="small").pack(fill="x", pady=(0, 2))

        self._label(parent, "Help", "text_muted", "eyebrow").pack(fill="x", pady=(4, 6))
        card = self._card(parent)
        help_row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        help_row.pack(fill="x")
        guide = CanvasButton(help_row, "How to use Sawtivo", self.main.open_guide, self.main, kind="primary", height=34, padx=13, radius=8, font=self.fonts.small_bold, icon="doc", tooltip="Open the plain language handbook")
        guide.pack(side="left")
        self._custom.append(guide)
        self._hint(card, "Covers setup, a first call, the shortcuts, and what to do when an answer looks wrong.").pack(fill="x", pady=(8, 0))

        self._label(parent, "Documents", "text_muted", "eyebrow").pack(fill="x", pady=(4, 6))
        card = self._card(parent)
        documents = list(LEGAL_DOCS) + [("Licence", LICENSE_TEXT)]
        columns = 2
        grid = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        grid.pack(fill="x")
        for index, (title, text) in enumerate(documents):
            button = CanvasButton(grid, title, lambda t=title, x=text: LegalWindow(self.main, t, x), self.main, kind="secondary", height=32, padx=9, radius=8, font=self.fonts.small_bold)
            button.grid(row=index // columns, column=index % columns, sticky="w", padx=(0, 6), pady=(0, 6))
            self._custom.append(button)
        self._hint(card, "The same documents are accepted with checkboxes during installation.").pack(fill="x", pady=(8, 0))

        self._label(parent, "Local data", "text_muted", "eyebrow").pack(fill="x", pady=(4, 6))
        card = self._card(parent)
        row = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        row.pack(fill="x")
        folder = CanvasButton(row, "Open data folder", self._open_data_folder, self.main, kind="secondary", height=32, padx=10, radius=8, font=self.fonts.small_bold, icon="external")
        folder.pack(side="left")
        self._custom.append(folder)
        delete = CanvasButton(row, "Delete local data", self._confirm_delete, self.main, kind="danger", height=32, padx=10, radius=8, font=self.fonts.small_bold, icon="trash", tooltip="Removes settings and the knowledge base from your profile")
        delete.pack(side="left", padx=(8, 0))
        self._custom.append(delete)
        self._hint(card, f"Settings live in {app_data_dir()}. Deleting them signs the app out of your keys and returns the sample knowledge base.").pack(fill="x", pady=(8, 0))

    def _open_data_folder(self) -> None:
        try:
            os.startfile(app_data_dir())
        except Exception:
            self.main.toast("Could not open the folder")

    def _confirm_delete(self) -> None:
        def run() -> None:
            removed = []
            for path in (self.config.path, self.knowledge.path):
                try:
                    if os.path.exists(path):
                        os.remove(path)
                        removed.append(os.path.basename(path))
                except Exception:
                    pass
            self.main.toast(f"Removed {', '.join(removed)}" if removed else "Nothing to remove")
            self.main.close()

        NoticeDialog(
            self.main, "Delete local data",
            "This removes your settings file and the knowledge base from your Windows profile.",
            "The app will close. Your API keys are deleted, so you must paste them again next time.",
            kind="danger", confirm_label="Delete and close", on_confirm=run,
        )

    # -- save ---------------------------------------------------------------
    def save(self) -> None:
        self._capture_edits()
        settings = self._draft_settings()
        problems = []
        if not settings["api_key"] and settings["stt_provider"] == "groq":
            problems.append("Add a Groq API key, or switch the provider to Gladia.")
        if settings["stt_provider"] == "gladia" and not settings["gladia_key"]:
            problems.append("Add a Gladia API key to use Gladia transcription.")
        try:
            to_pynput_hotkey(self.draft["hotkey"])
        except Exception as error:
            problems.append(str(error))

        if problems:
            self.save_status.configure(text=problems[0], fg=self.theme["danger"])
            return

        config = self.config
        config.set_key_for("groq", settings["api_key"])
        config.set_key_for("gladia", settings["gladia_key"])
        config.set("base_url", settings["base_url"] or GROQ_BASE_URL)
        config.set("stt_provider", settings["stt_provider"])
        config.set("stt_model", settings["stt_model"])
        config.set("llm_model", settings["llm_model"])
        config.set("language", settings["language"])
        config.set("buffer_seconds", int(self.draft["buffer_seconds"]))
        config.set("device_name", "" if str(self.draft.get("device_name", "")).startswith("No loopback") else self.draft.get("device_name", ""))
        config.set("kb_max_chars", int(clamp(int(self.draft.get("kb_max_chars") or KB_MAX_CHARS_DEFAULT), 1000, 60000)))
        config.set("hotkey", self.draft["hotkey"])
        config.set("tone", str(self.draft.get("tone") or "balanced"))
        config.set("always_on_top", bool(self.draft["always_on_top"]))
        config.set("auto_read", bool(self.draft.get("auto_read", False)))
        config.set("opacity", float(self.draft["opacity"]))
        config.set("theme", self.draft["theme"])
        saved = config.save()

        ok, error = self.knowledge.save(self.draft["kb_text"])
        self.engine.capture.set_buffer_seconds(int(self.draft["buffer_seconds"]))
        self.engine.resolved_llm = None
        device_changed = (config.get("device_name") or "") != (self.main.capture.device or {}).get("name", "")
        if device_changed or not self.main.capture.running:
            try:
                self.main.capture.stop()
                self.main.capture.start(config.get("device_name") or "")
            except Exception as exc:
                error = error or str(exc)
        self.main._install_hotkey()
        self.main._install_pause_hotkey()
        self.main.apply_theme()
        self.main.cta.chip = humanize_hotkey(self.draft["hotkey"])
        self.main.cta.redraw()
        self.main._refresh_status()

        if not saved:
            self.save_status.configure(text=f"Could not write settings: {self.config.path}", fg=self.theme["danger"])
            return
        if not ok:
            self.save_status.configure(text=f"Settings saved. Knowledge base failed: {error}", fg=self.theme["warn"])
            return
        self.main.toast("Settings saved")
        self.build()
        self.save_status.configure(text="Saved", fg=self.theme["success"])


class NavItem(tk.Canvas):
    """Rail entry with icon, label, hover fill, and a focus ring."""

    def __init__(self, parent: Any, settings: SettingsWindow, label: str, icon: str, key: str, command: Callable[[], None]):
        self.settings = settings
        self.main = settings.main
        self.app = settings.main
        self.theme = settings.theme
        self.label = label
        self.icon = icon
        self.key = key
        self.command = command
        self._active = False
        self._hover = False
        self._focused = False
        super().__init__(parent, height=34, bg=settings.theme["surface"], highlightthickness=0, bd=0, takefocus=1, cursor="hand2")
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", lambda _e: self.command())
        self.bind("<Return>", lambda _e: self.command())
        self.bind("<space>", lambda _e: self.command())
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<Configure>", lambda _e: self.redraw())

    def _set_hover(self, value: bool) -> None:
        self._hover = value
        self.redraw()

    def _set_focus(self, value: bool) -> None:
        self._focused = value
        self.redraw()

    def set_active(self, active: bool) -> None:
        self._active = active
        self.redraw()

    def set_theme(self, theme: Dict[str, Any]) -> None:
        self.theme = theme
        try:
            self.configure(bg=theme["surface"])
        except Exception:
            pass
        self.redraw()

    def redraw(self) -> None:
        try:
            width, height = self.winfo_width(), self.winfo_height()
        except Exception:
            return
        if width <= 1:
            width, height = 176, 34
        self.delete("all")
        theme = self.theme
        fill = theme["accent_soft"] if self._active else (theme["surface_2"] if self._hover else theme["surface"])
        rounded_rect(self, 1, 2, width - 1, height - 2, 8, fill=fill, outline=fill)
        color = theme["accent"] if self._active else theme["text_soft"]
        draw_icon(self, self.icon, 20, height / 2, 13, color, 1.5)
        self.create_text(38, height / 2, text=self.label, anchor="w", fill=color, font=self.main.fonts.small_bold)
        if self._active:
            rounded_rect(self, 4, height / 2 - 6, 6, height / 2 + 6, 1, fill=theme["accent"], outline=theme["accent"])
        if self._focused:
            rounded_rect(self, 1, 2, width - 1, height - 2, 8, fill="", outline=theme["accent"], width=1)


def ComboboxField(parent: Any, settings: "SettingsWindow", key: str, values: List[str], width: int = 0) -> Any:
    """Read only dropdown stored in the settings entry registry."""
    from tkinter import ttk

    widget = ttk.Combobox(
        parent, textvariable=settings.vars.get(key), values=values,
        style="Wl.TCombobox", state="readonly", font=settings.fonts.body,
    )
    if width:
        widget.configure(width=width)
    settings.entries[key] = widget
    return widget


class ThemePreview(tk.Canvas):
    """Miniature interface used to pick a palette."""

    def __init__(self, parent: Any, main: MainWindow, theme_name: str, label: str, description: str, on_pick: Callable[[str], None]):
        self.main = main
        self.theme_name = theme_name
        self.palette = theme_tokens(theme_name)
        self.active = main.config.theme == theme_name
        self.label_text = label
        self.description = description
        self.on_pick = on_pick
        self.hover = False
        self.focused = False
        super().__init__(parent, width=150, height=172, bg=main.theme["bg"], highlightthickness=0, bd=0, takefocus=1, cursor="hand2")
        self.bind("<Enter>", lambda _e: self._hovering(True))
        self.bind("<Leave>", lambda _e: self._hovering(False))
        self.bind("<ButtonRelease-1>", lambda _e: on_pick(theme_name))
        self.bind("<Return>", lambda _e: on_pick(theme_name))
        self.bind("<space>", lambda _e: on_pick(theme_name))
        self.bind("<FocusIn>", lambda _e: self._focusing(True))
        self.bind("<FocusOut>", lambda _e: self._focusing(False))
        self.bind("<Configure>", lambda _e: self.redraw())

    def _hovering(self, value: bool) -> None:
        self.hover = value
        self.redraw()

    def _focusing(self, value: bool) -> None:
        self.focused = value
        self.redraw()

    def set_theme(self, theme: Dict[str, Any]) -> None:
        self.configure(bg=theme["bg"])
        self.redraw()

    def redraw(self) -> None:
        try:
            width, height = self.winfo_width(), self.winfo_height()
        except Exception:
            return
        if width <= 1:
            return
        outer = self.main.theme
        p = self.palette
        self.delete("all")
        border = p["accent"] if self.active else (outer["border_strong"] if self.hover else outer["border"])
        rounded_rect(self, 1, 1, width - 1, height - 1, 10, fill=outer["surface"], outline=border, width=2 if self.active else 1)
        # Mini window preview.
        pad = 12
        preview_w = min(width - pad * 2, 150)
        rounded_rect(self, pad, pad, pad + preview_w, pad + 62, 6, fill=p["bg"], outline=p["border"])
        self.create_rectangle(pad + 8, pad + 8, pad + 34, pad + 11, fill=p["text"], outline=p["text"])
        self.create_rectangle(pad + 8, pad + 16, pad + 54, pad + 18, fill=p["text_muted"], outline=p["text_muted"])
        rounded_rect(self, pad + 8, pad + 25, pad + preview_w - 8, pad + 47, 4, fill=p["surface"], outline=p["border"])
        self.create_rectangle(pad + 14, pad + 32, pad + preview_w - 26, pad + 34, fill=p["text_soft"], outline=p["text_soft"])
        self.create_rectangle(pad + 14, pad + 38, pad + preview_w - 46, pad + 40, fill=p["text_muted"], outline=p["text_muted"])
        rounded_rect(self, pad + 8, pad + 51, pad + 62, pad + 60, 4, fill=p["accent"], outline=p["accent"])
        self.create_text(pad, pad + 84, text=self.label_text, anchor="nw", fill=outer["text"], font=self.main.fonts.title)
        self.create_text(pad, pad + 104, text=self.description, anchor="nw", fill=outer["text_muted"], font=self.main.fonts.small, width=max(120, width - pad * 2 - 20))
        if self.active:
            rounded_rect(self, width - 34, pad - 2, width - pad, pad + 16, 6, fill=p["accent_soft"], outline=p["accent_soft"])
            draw_icon(self, "check", width - 34 + 13, pad + 7, 10, p["accent"], 1.8)
        if self.focused:
            rounded_rect(self, 2, 2, width - 2, height - 2, 9, fill="", outline=outer["accent"], width=1)


# ============================================================================
# First run: consent, key, and a working test
# ============================================================================

def record_consent(consent: Dict[str, bool]) -> bool:
    """Write an audit trail of which documents the user accepted."""
    payload = {
        "privacy": bool(consent.get("privacy")),
        "terms": bool(consent.get("terms")),
        "legal": bool(consent.get("legal")),
        "accepted_at": utc_now(),
        "app_version": APP_VERSION,
        "documents_version": "1.0",
        "owner": APP_OWNER,
    }
    try:
        with open(os.path.join(app_data_dir(), "consent.json"), "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
        return True
    except Exception:
        return False


def read_installer_consent() -> Optional[Dict[str, Any]]:
    path = os.path.join(program_data_dir(), "install_consent.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if all(bool(data.get(key)) for key in ("privacy", "terms", "legal")):
            return data
    except Exception:
        pass
    return None


def open_url(url: str) -> None:
    try:
        if os.name == "nt":
            os.startfile(url)
        else:
            import webbrowser
            webbrowser.open(url)
    except Exception:
        pass


class OnboardingWindow:
    """Three short steps: what it does, what you agree to, and a working key."""

    def __init__(self, main: MainWindow):
        self.main = main
        self.config = main.config
        self.theme = main.theme
        self.fonts = main.fonts
        self.alive = True
        self.step = 1
        self.consent = {"privacy": False, "terms": False, "legal": False, "version": "1.0", "accepted_at": None}
        self.groq_key = main.config.api_key
        self.gladia_key = main.config.gladia_key
        self.provider = str(main.config.get("stt_provider") or "groq")
        self.testing = False
        self.test_report: Optional[Dict[str, Any]] = None
        self._custom: List[Any] = []
        self._look = LookBook(self.theme, self.fonts)
        self.checks: Dict[str, Any] = {}

        installer = read_installer_consent()
        if installer:
            self.consent.update({"privacy": True, "terms": True, "legal": True})
            self.step = 3

        self.win = tk.Toplevel(main.root)
        self.win.title(f"{APP_NAME} - Setup")
        self.win.configure(bg=self.theme["bg"])
        self.win.minsize(560, 520)
        width, height = 620, 600
        screen_w, screen_h = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        width = min(width, screen_w - 80)
        height = min(height, screen_h - 80)
        x = int(clamp(main.root.winfo_rootx() + (main.root.winfo_width() - width) // 2, 0, screen_w - width))
        y = int(clamp(main.root.winfo_rooty() + (main.root.winfo_height() - height) // 2, 0, screen_h - height - 40))
        self.win.geometry(f"{width}x{height}+{x}+{y}")
        self.win.transient(main.root)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        set_titlebar_dark(self.win, bool(self.theme.get("dark_titlebar")))
        apply_rounded_corners(self.win)
        self.build()

    def refresh_theme(self) -> None:
        self.theme = self.main.theme
        self.fonts = self.main.fonts
        self.win.configure(bg=self.theme["bg"])
        set_titlebar_dark(self.win, bool(self.theme.get("dark_titlebar")))
        self.build()

    # -- chrome -------------------------------------------------------------
    def build(self) -> None:
        for child in self.win.winfo_children():
            child.destroy()
        self._custom.clear()
        self._look.clear()
        self.checks.clear()
        theme, fonts = self.theme, self.fonts
        apply_ttk_theme(self.win, theme)
        shell = self._look.add(tk.Frame(self.win, bg=theme["bg"]), bg="bg")
        shell.pack(fill="both", expand=True, padx=24, pady=20)

        head = self._look.add(tk.Frame(shell, bg=theme["bg"]), bg="bg")
        head.pack(fill="x")
        self._look.add(tk.Label(head, text="SET UP SAWTIVO", bg=theme["bg"], fg=theme["text_muted"], font=fonts.eyebrow, anchor="w"), bg="bg", fg="text_muted", font="eyebrow").pack(anchor="w")
        self._look.add(tk.Label(head, text="Two minutes to a calmer call", bg=theme["bg"], fg=theme["text"], font=fonts.display, anchor="w"), bg="bg", fg="text", font="display").pack(anchor="w", pady=(2, 0))

        steps = self._look.add(tk.Frame(shell, bg=theme["bg"]), bg="bg")
        steps.pack(fill="x", pady=(14, 4))
        for index, label in enumerate(("Welcome", "Consent", "API key"), start=1):
            active = index == self.step
            done = index < self.step
            token_bg = "accent_soft" if active else ("surface_2" if done else "bg")
            pill = self._look.add(tk.Label(
                steps, text=f"{index}. {label}", bg=theme[token_bg], fg=theme["accent"] if active else (theme["text_soft"] if done else theme["text_muted"]),
                font=fonts.small_bold, padx=10, pady=4,
            ), bg=token_bg, fg="accent" if active else ("text_soft" if done else "text_muted"), font="small_bold")
            pill.pack(side="left", padx=(0, 6))

        self.content = self._look.add(tk.Frame(shell, bg=theme["bg"]), bg="bg")
        self.content.pack(fill="both", expand=True, pady=(12, 0))

        footer = self._look.add(tk.Frame(shell, bg=theme["bg"]), bg="bg")
        footer.pack(fill="x", pady=(14, 0))
        self.hint_label = self._look.add(tk.Label(footer, text="", bg=theme["bg"], fg=theme["text_muted"], font=fonts.small, anchor="w", justify="left", wraplength=320), bg="bg", fg="text_muted", font="small")
        self.hint_label.pack(side="left")
        self.primary = CanvasButton(footer, "Continue", self.next_step, self.main, kind="primary", height=40, padx=20, radius=9, font=fonts.button)
        self.primary.pack(side="right")
        self._custom.append(self.primary)
        self.back_button = CanvasButton(footer, "Back", self.previous_step, self.main, kind="ghost", height=40, padx=12, radius=9, font=fonts.small_bold)
        if self.step > 1:
            self.back_button.pack(side="right", padx=(0, 6))
        self._custom.append(self.back_button)

        {1: self._step_welcome, 2: self._step_consent, 3: self._step_key}[self.step](self.content)
        self._update_primary()

    def _update_primary(self) -> None:
        try:
            if self.step == 3:
                self.primary.set_text("Finish setup")
                ready = bool((self.groq_key if self.provider == "groq" else self.gladia_key).strip())
                self.primary.set_enabled(ready)
                self.hint_label.configure(
                    text="Add a key to finish, or press Skip for now." if not ready else "The key is stored encrypted with Windows DPAPI.",
                    fg=self.theme["text_muted"],
                )
            else:
                self.primary.set_text("Continue")
                ready = True if self.step == 1 else all(self.consent.get(k) for k in ("privacy", "terms", "legal"))
                self.primary.set_enabled(ready)
        except Exception:
            pass

    # -- steps --------------------------------------------------------------
    def _step_welcome(self, parent: Any) -> None:
        theme, fonts = self.theme, self.fonts
        card = self._look.add(tk.Frame(parent, bg=theme["surface"], highlightthickness=1, highlightbackground=theme["border"]), bg="surface", highlightbackground="border")
        card.pack(fill="both", expand=True)
        inner = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        inner.pack(fill="both", expand=True, padx=18, pady=16)
        rows = (
            ("wave", "Hears the customer, not you", "Sawtivo captures speaker output through Windows loopback. Your microphone stays closed."),
            ("dot", "Answers on demand", "Press Ctrl + Shift + A during a call. Nothing is sent until you ask."),
            ("check", "Memory only", "The last 35 seconds live in RAM and are overwritten. No audio file is ever created."),
        )
        for icon, title, text in rows:
            row = self._look.add(tk.Frame(inner, bg=theme["surface"]), bg="surface")
            row.pack(fill="x", pady=6)
            canvas = tk.Canvas(row, width=30, height=30, bg=theme["surface"], highlightthickness=0, bd=0)
            canvas.pack(side="left", anchor="n")
            rounded_rect(canvas, 1, 1, 29, 29, 8, fill=theme["accent_soft"], outline=theme["accent_soft"])
            draw_icon(canvas, icon, 15, 15, 14, theme["accent"], 1.6)
            text_col = self._look.add(tk.Frame(row, bg=theme["surface"]), bg="surface")
            text_col.pack(side="left", fill="x", expand=True, padx=(10, 0))
            self._look.add(tk.Label(text_col, text=title, bg=theme["surface"], fg=theme["text"], font=fonts.body_bold, anchor="w"), bg="surface", fg="text", font="body_bold").pack(anchor="w")
            self._look.add(tk.Label(text_col, text=text, bg=theme["surface"], fg=theme["text_muted"], font=fonts.small, anchor="w", justify="left", wraplength=430), bg="surface", fg="text_muted", font="small").pack(anchor="w")

        note = self._look.add(tk.Frame(inner, bg=theme["accent_soft"]), bg="accent_soft")
        note.pack(fill="x", pady=(12, 0))
        self._look.add(tk.Label(
            note, text="Answers are suggestions. Sawtivo treats your knowledge base as the authority for company facts, answers other questions from general knowledge, and never invents a price or promise.",
            bg=theme["accent_soft"], fg=theme["text_soft"], font=fonts.small,
            padx=12, pady=10, anchor="w", justify="left", wraplength=440,
        ), bg="accent_soft", fg="text_soft", font="small").pack(fill="x")

    def _step_consent(self, parent: Any) -> None:
        theme, fonts = self.theme, self.fonts
        card = self._look.add(tk.Frame(parent, bg=theme["surface"], highlightthickness=1, highlightbackground=theme["border"]), bg="surface", highlightbackground="border")
        card.pack(fill="both", expand=True)
        inner = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        inner.pack(fill="both", expand=True, padx=18, pady=16)
        self._look.add(tk.Label(
            inner, text="Read and accept all three documents to continue.", bg=theme["surface"],
            fg=theme["text_soft"], font=fonts.small, anchor="w", justify="left", wraplength=460,
        ), bg="surface", fg="text_soft", font="small").pack(fill="x", pady=(0, 10))
        texts = {title: text for title, text in LEGAL_DOCS}
        for key, doc_title, label in (
            ("privacy", "Privacy Policy", "I accept the Privacy Policy"),
            ("terms", "Terms of Service", "I accept the Terms of Service"),
            ("legal", "Legal Notices", "I accept the Legal Notices"),
        ):
            row = CheckRow(
                inner, self.main, label, bool(self.consent.get(key)),
                lambda value, k=key: self._set_consent(k, value),
                link=lambda t=doc_title, x=texts[doc_title]: LegalWindow(self.main, t, x),
                link_text="Read",
            )
            row.frame.pack(fill="x", pady=5)
            self.checks[key] = row
            self._custom.append(row)
        self._look.add(tk.Label(
            inner, text="You keep responsibility for call recording rules where you work, and for everything you say to a customer.",
            bg=theme["surface"], fg=theme["text_muted"], font=fonts.small, anchor="w", justify="left", wraplength=460,
        ), bg="surface", fg="text_muted", font="small").pack(fill="x", pady=(12, 0))

    def _set_consent(self, key: str, value: bool) -> None:
        self.consent[key] = bool(value)
        self._update_primary()

    def _step_key(self, parent: Any) -> None:
        theme, fonts = self.theme, self.fonts
        card = self._look.add(tk.Frame(parent, bg=theme["surface"], highlightthickness=1, highlightbackground=theme["border"]), bg="surface", highlightbackground="border")
        card.pack(fill="both", expand=True)
        inner = self._look.add(tk.Frame(card, bg=theme["surface"]), bg="surface")
        inner.pack(fill="both", expand=True, padx=18, pady=16)

        self._look.add(tk.Label(inner, text="Speech to text provider", bg=theme["surface"], fg=theme["text_muted"], font=fonts.eyebrow, anchor="w"), bg="surface", fg="text_muted", font="eyebrow").pack(anchor="w", pady=(0, 6))
        segmented = SegmentedControl(inner, self.main, [("groq", "Groq Whisper"), ("gladia", "Gladia")], self.provider, self._set_provider)
        segmented.pack(fill="x", pady=(0, 12))
        self._custom.append(segmented)

        self._look.add(tk.Label(inner, text="Groq API key", bg=theme["surface"], fg=theme["text_muted"], font=fonts.eyebrow, anchor="w"), bg="surface", fg="text_muted", font="eyebrow").pack(anchor="w", pady=(0, 4))
        self.groq_var = tk.StringVar(value=self.groq_key)
        self.groq_var.trace_add("write", lambda *_a: self._on_key_change("groq", self.groq_var.get()))
        groq_entry = tk.Entry(
            inner, textvariable=self.groq_var, show="*", font=self.fonts.body,
            bg=theme["surface_2"], fg=theme["text"], insertbackground=theme["text"],
            relief="flat", bd=0, highlightthickness=1, highlightbackground=theme["border"], highlightcolor=theme["accent"],
        )
        groq_entry.pack(fill="x", ipady=6, pady=(0, 6))

        self._look.add(tk.Label(inner, text="Gladia API key (optional)", bg=theme["surface"], fg=theme["text_muted"], font=fonts.eyebrow, anchor="w"), bg="surface", fg="text_muted", font="eyebrow").pack(anchor="w", pady=(6, 4))
        self.gladia_var = tk.StringVar(value=self.gladia_key)
        self.gladia_var.trace_add("write", lambda *_a: self._on_key_change("gladia", self.gladia_var.get()))
        gladia_entry = tk.Entry(
            inner, textvariable=self.gladia_var, show="*", font=self.fonts.body,
            bg=theme["surface_2"], fg=theme["text"], insertbackground=theme["text"],
            relief="flat", bd=0, highlightthickness=1, highlightbackground=theme["border"], highlightcolor=theme["accent"],
        )
        gladia_entry.pack(fill="x", ipady=6, pady=(0, 8))

        link_row = self._look.add(tk.Frame(inner, bg=theme["surface"]), bg="surface")
        link_row.pack(fill="x")
        groq_link = CanvasButton(link_row, "Get a Groq key", lambda: open_url("https://console.groq.com/keys"), self.main, kind="ghost", height=30, padx=8, radius=7, font=self.fonts.small_bold, icon="external")
        groq_link.pack(side="left")
        self._custom.append(groq_link)
        gladia_link = CanvasButton(link_row, "Get a Gladia key", lambda: open_url("https://app.gladia.io/"), self.main, kind="ghost", height=30, padx=8, radius=7, font=self.fonts.small_bold, icon="external")
        gladia_link.pack(side="left", padx=(4, 0))
        self._custom.append(gladia_link)

        self.report_host = self._look.add(tk.Frame(inner, bg=theme["surface"]), bg="surface")
        self.report_host.pack(fill="x", pady=(10, 0))
        if self.testing:
            self._render_testing()
        elif self.test_report:
            self._render_report(self.test_report)

        self.skip_button = CanvasButton(
            self.content, "Skip for now, I will add a key in Settings", self.finish,
            self.main, kind="ghost", height=30, padx=4, radius=8, font=self.fonts.small,
        )
        self.skip_button.pack(anchor="w", pady=(10, 0))
        self._custom.append(self.skip_button)

    def _set_provider(self, value: str) -> None:
        self.provider = value
        self._update_primary()

    def _on_key_change(self, which: str, value: str) -> None:
        if which == "groq":
            self.groq_key = value.strip()
        else:
            self.gladia_key = value.strip()
        self._update_primary()

    def _render_testing(self) -> None:
        for child in self.report_host.winfo_children():
            child.destroy()
        self._look.add(tk.Label(self.report_host, text="Testing the route with a silent clip", bg=self.theme["surface"], fg=self.theme["text_soft"], font=self.fonts.small), bg="surface", fg="text_soft", font="small").pack(anchor="w")
        skeleton = Skeleton(self.report_host, self.main, height=44)
        skeleton.pack(fill="x", pady=(4, 0))
        skeleton.start()
        self._custom.append(skeleton)

    def _render_report(self, report: Dict[str, Any]) -> None:
        if not self.alive:
            return
        for child in self.report_host.winfo_children():
            child.destroy()
        for item in report.get("checks", []):
            ok = item.get("ok")
            color = self.theme["success"] if ok is True else (self.theme["danger"] if ok is False else self.theme["text_muted"])
            row = self._look.add(tk.Frame(self.report_host, bg=self.theme["surface"]), bg="surface")
            row.pack(fill="x", pady=2)
            dot = tk.Canvas(row, width=10, height=10, bg=self.theme["surface"], highlightthickness=0, bd=0)
            dot.pack(side="left", pady=(4, 0), padx=(0, 7))
            dot.create_oval(1, 1, 9, 9, outline="", fill=color)
            self._look.add(tk.Label(
                row, text=f"{item.get('label')}: {item.get('detail')}", bg=self.theme["surface"],
                fg=self.theme["text_soft"], font=self.fonts.small, anchor="w", justify="left", wraplength=440,
            ), bg="surface", fg="text_soft", font="small").pack(side="left", fill="x", expand=True)

    # -- navigation ---------------------------------------------------------
    def next_step(self) -> None:
        if self.step == 1:
            self.step = 2
            self.build()
            return
        if self.step == 2:
            if not all(self.consent.get(k) for k in ("privacy", "terms", "legal")):
                self.hint_label.configure(text="All three documents need a checkmark.", fg=self.theme["warn"])
                return
            self.step = 3
            self.build()
            return
        self.finish()

    def previous_step(self) -> None:
        self.step = max(1, self.step - 1)
        self.build()

    def finish(self) -> None:
        provider = self.provider
        if not all(self.consent.get(k) for k in ("privacy", "terms", "legal")):
            self.hint_label.configure(text="All three documents need a checkmark.", fg=self.theme["warn"])
            return
        self.consent["accepted_at"] = utc_now()
        record_consent(self.consent)
        self.main.onboarding_finished(self.groq_key.strip(), self.gladia_key.strip(), self.consent, provider)
        self.close()

    def close(self) -> None:
        self.alive = False
        try:
            self.win.destroy()
        except Exception:
            pass


# ============================================================================
# Entry point
# ============================================================================

def print_diagnostics() -> int:
    print(f"{APP_NAME} {APP_VERSION}  ({APP_OWNER})")
    print(f"Settings: {os.path.join(app_data_dir(), 'config.json')}")
    config = Config()
    print(f"Theme: {config.theme}   Provider: {config.get('stt_provider')}   Buffer: {config.buffer_seconds}s")
    print(f"Groq key: {'set' if config.api_key else 'missing'}   Gladia key: {'set' if config.gladia_key else 'missing'}")
    try:
        for device in list_loopback_devices():
            marker = "default" if device["default"] else "       "
            print(f"  [{marker}] #{device['index']} {device['name']}  {device['rate']} Hz  {device['channels']} ch")
    except Exception as error:
        print(f"  Audio enumeration failed: {error}")
    return 0


def run_test_cli() -> int:
    config = Config()
    engine = SawtivoEngine(config, KnowledgeBase())
    report = engine.test_connection(engine.snapshot_settings())
    for item in report.get("checks", []):
        if item.get("ok") is True:
            state = "PASS"
        elif item.get("ok") is False:
            state = "FAIL"
        else:
            state = "SKIP"
        seconds = f" {item.get('seconds'):.2f}s" if item.get("seconds") else ""
        print(f"[{state}] {item.get('label')}: {item.get('detail')}{seconds}")
    print("RESULT:", "ok" if report.get("ok") else "needs attention")
    return 0 if report.get("ok") else 1


def attach_console() -> None:
    """The packaged app has no console, so command line runs borrow one."""
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return
    try:
        if ctypes.windll.kernel32.GetConsoleWindow():
            return
        ctypes.windll.kernel32.AllocConsole()
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        sys.stderr = sys.stdout
    except Exception:
        pass


def main(argv: Optional[List[str]] = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if any(flag in arguments for flag in ("--version", "--diagnose", "--test", "--set-key", "--set-provider")):
        attach_console()

    if "--version" in arguments:
        print(f"{APP_NAME} {APP_VERSION}")
        return 0
    if "--diagnose" in arguments:
        return print_diagnostics()
    if "--test" in arguments:
        return run_test_cli()
    if "--set-key" in arguments:
        config = Config()
        try:
            assignment = arguments[arguments.index("--set-key") + 1]
            name, value = assignment.split("=", 1)
            name = name.strip().lower()
            if name not in ("groq", "gladia"):
                print("Provider must be groq or gladia")
                return 2
            config.set_key_for(name, value.strip())
            print("Key saved" if config.save() else "Could not write settings")
            return 0
        except Exception as error:
            print(f"Usage: --set-key groq=KEY or --set-key gladia=KEY ({error})")
            return 2
    if "--set-provider" in arguments:
        config = Config()
        try:
            value = arguments[arguments.index("--set-provider") + 1].strip().lower()
            if value not in ("groq", "gladia"):
                print("Provider must be groq or gladia")
                return 2
            config.set("stt_provider", value)
            config.save()
            print(f"Provider set to {value}")
            return 0
        except Exception:
            print("Usage: --set-provider groq|gladia")
            return 2

    enable_dpi_awareness()
    guard = single_instance_guard()
    if guard is None:
        try:
            from tkinter import messagebox
            root = tk.Tk()
            root.withdraw()
            messagebox.showinfo(APP_NAME, f"{APP_NAME} is already running.\n\nPress Ctrl + Shift + A to ask for an answer.")
            root.destroy()
        except Exception:
            print(f"{APP_NAME} is already running.")
        return 0
    config = Config()
    knowledge = KnowledgeBase()
    engine = SawtivoEngine(config, knowledge)
    app = MainWindow(config, knowledge, engine)
    try:
        app.run()
    finally:
        if os.name == "nt" and guard:
            try:
                ctypes.windll.kernel32.CloseHandle(guard)
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())


