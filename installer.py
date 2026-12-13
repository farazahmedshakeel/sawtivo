#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Sawtivo Setup
=================
A Windows installer wizard that needs administrator permission, shows the Privacy Policy,
Terms of Service, and Legal Notices with required checkmarks, and installs Sawtivo into
Program Files with a proper uninstall entry.

Owner and author: Faraz Ahmed Shakeel
Copyright (c) 2026 Faraz Ahmed Shakeel. All rights reserved.
Coded and developed by Faraz Ahmed Shakeel. Do not claim work that is not yours.

Build:
    pyinstaller --noconsole --onefile --name SawtivoSetup --icon assets\\sawtivo.ico ^
        --add-data "dist\\Sawtivo.exe;payload" installer.py
"""

from __future__ import annotations

import ctypes
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

import tkinter as tk
from tkinter import filedialog

from brand import draw_mark

APP_NAME = "Sawtivo"
APP_VERSION = "1.0.0"
APP_TAGLINE = "Live call assistant"
APP_OWNER = "Faraz Ahmed Shakeel"
APP_COPYRIGHT = "Copyright (c) 2026 Faraz Ahmed Shakeel"
APP_LICENSE = "Sawtivo Personal Use License, version 1.0"
PROJECT_SLUG = "Sawtivo"
EXE_NAME = "Sawtivo.exe"
UNINSTALL_KEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{PROJECT_SLUG}"
DEFAULT_INSTALL_DIR = r"C:\Program Files\Sawtivo"
DOCS_VERSION = "1.0"


# ============================================================================
# Legal documents (kept in sync with sawtivo.py, checked by tests)
# ============================================================================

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

LEGAL_DOCS: Tuple[Tuple[str, str], ...] = (
    ("Privacy Policy", PRIVACY_POLICY),
    ("Terms of Service", TERMS_OF_SERVICE),
    ("Legal Notices", LEGAL_NOTICES),
)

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


# ============================================================================
# Windows helpers
# ============================================================================

def is_admin() -> bool:
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def elevate(arguments: str = "--elevated") -> Tuple[bool, int]:
    try:
        if getattr(sys, "frozen", False):
            target, params = sys.executable, arguments
        else:
            target = sys.executable
            params = f'"{os.path.abspath(sys.argv[0])}" {arguments}'.strip()
        result = ctypes.windll.shell32.ShellExecuteW(None, "runas", target, params, None, 1)
        return result > 32, int(result)
    except Exception:
        return False, -1


def native_message(text: str, title: str = f"{APP_NAME} Setup") -> None:
    try:
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x40)
    except Exception:
        print(text)


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def set_titlebar_dark(widget: Any, dark: bool) -> None:
    try:
        hwnd = ctypes.windll.user32.GetParent(widget.winfo_id())
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
    except Exception:
        pass


def program_data_dir() -> str:
    return os.path.join(os.environ.get("PROGRAMDATA") or r"C:\ProgramData", PROJECT_SLUG)


def local_state_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    path = os.path.join(base, PROJECT_SLUG)
    os.makedirs(path, exist_ok=True)
    return path


def installer_state_path() -> str:
    return os.path.join(local_state_dir(), "installer.json")


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def human_bytes(value: int) -> str:
    if value < 1024:
        return f"{value} B"
    if value < 1024 * 1024:
        return f"{value / 1024:.1f} KB"
    if value < 1024 ** 3:
        return f"{value / (1024 * 1024):.1f} MB"
    return f"{value / (1024 ** 3):.2f} GB"


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def hex_to_rgb(value: str) -> Tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def mix(color_a: str, color_b: str, amount: float) -> str:
    ar, ag, ab = hex_to_rgb(color_a)
    br, bg, bb = hex_to_rgb(color_b)
    return "#%02X%02X%02X" % tuple(int(clamp(round(c), 0, 255)) for c in (
        ar + (br - ar) * amount, ag + (bg - ag) * amount, ab + (bb - ab) * amount,
    ))


# ============================================================================
# Palette (identical tokens to the app)
# ============================================================================

THEMES: Dict[str, Dict[str, Any]] = {
    "light": {
        "name": "Daylight",
        "bg": "#FFFFFF", "surface": "#F7F9F8", "surface_2": "#EDF2EF", "surface_3": "#E2EAE5",
        "border": "#DCE5DF", "border_strong": "#BECCC5", "text": "#0F1613", "text_soft": "#36423C",
        "text_muted": "#646F6A", "accent": "#0E6B52", "accent_hover": "#0B5944",
        "accent_press": "#084334", "accent_soft": "#E6F2EC", "on_accent": "#FFFFFF",
        "success": "#12724F", "success_soft": "#E5F3EC", "warn": "#8F5606", "warn_soft": "#FAF0DD",
        "danger": "#A8202A", "danger_soft": "#FBEBEB", "skeleton_a": "#E9EFEC",
        "skeleton_b": "#F9FBFA", "chip": "#F0F5F2", "dark_titlebar": False,
    },
    "dark": {
        "name": "Midnight",
        "bg": "#0E1311", "surface": "#151C18", "surface_2": "#1B2420", "surface_3": "#232E28",
        "border": "#26322C", "border_strong": "#3A4A42", "text": "#EDF2EF", "text_soft": "#C3CEC8",
        "text_muted": "#8C9B94", "accent": "#45D6A6", "accent_hover": "#5FE4B7",
        "accent_press": "#31BE92", "accent_soft": "#123029", "on_accent": "#04241C",
        "success": "#45D6A6", "success_soft": "#123029", "warn": "#EDB25F", "warn_soft": "#2C2316",
        "danger": "#FF8B84", "danger_soft": "#2E1A19", "skeleton_a": "#1D2622",
        "skeleton_b": "#2B3733", "chip": "#1E2723", "dark_titlebar": True,
    },
}


def theme_tokens(name: str) -> Dict[str, Any]:
    return dict(THEMES["dark" if str(name).lower() == "dark" else "light"])


class Fonts:
    def __init__(self):
        import tkinter.font as tkfont

        families = set(tkfont.families())
        ui = "Segoe UI" if "Segoe UI" in families else "Tahoma"
        display = "Segoe UI Semibold" if "Segoe UI Semibold" in families else ui
        mono = "Consolas" if "Consolas" in families else "Courier New"

        def make(family: str, size: int, weight: str = "normal") -> Any:
            return tkfont.Font(family=family, size=size, weight=weight)

        self.display = make(display, 15, "bold")
        self.title = make(display, 11, "bold")
        self.body = make(ui, 10)
        self.body_bold = make(ui, 10, "bold")
        self.small = make(ui, 9)
        self.small_bold = make(ui, 9, "bold")
        self.eyebrow = make(display, 8, "bold")
        self.button = make(display, 10, "bold")
        self.mono = make(mono, 9)


# ============================================================================
# Widgets
# ============================================================================

def rounded_rect(canvas: Any, x1: float, y1: float, x2: float, y2: float, radius: float, **kwargs: Any) -> int:
    radius = max(0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
    points = [
        x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius,
        x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2,
        x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=24, **kwargs)


def draw_icon(canvas: Any, name: str, cx: float, cy: float, size: float, color: str, width: float = 1.6) -> None:
    import math

    s = size / 2.0
    if name == "check":
        canvas.create_line(cx - s * 0.5, cy + s * 0.02, cx - s * 0.12, cy + s * 0.45, cx + s * 0.55, cy - s * 0.45,
                           fill=color, width=width + 0.4, capstyle="round", joinstyle="round")
    elif name == "chevron":
        canvas.create_line(cx - s * 0.45, cy - s * 0.25, cx, cy + s * 0.3, cx + s * 0.45, cy - s * 0.25,
                           fill=color, width=width, capstyle="round", joinstyle="round")
    elif name == "close":
        canvas.create_line(cx - s * 0.55, cy - s * 0.55, cx + s * 0.55, cy + s * 0.55, fill=color, width=width, capstyle="round")
        canvas.create_line(cx + s * 0.55, cy - s * 0.55, cx - s * 0.55, cy + s * 0.55, fill=color, width=width, capstyle="round")
    elif name == "external":
        canvas.create_line(cx - s * 0.5, cy + s * 0.5, cx + s * 0.45, cy - s * 0.45, fill=color, width=width, capstyle="round")
        canvas.create_line(cx - s * 0.05, cy - s * 0.55, cx + s * 0.55, cy - s * 0.55, cx + s * 0.55, cy + s * 0.05,
                           fill=color, width=width, capstyle="round", joinstyle="round")
        canvas.create_line(cx - s * 0.55, cy - s * 0.2, cx - s * 0.55, cy + s * 0.55, cx + s * 0.2, cy + s * 0.55,
                           fill=color, width=width, capstyle="round", joinstyle="round")
    elif name == "wave":
        for offset, height in ((-0.55, 0.35), (-0.18, 0.72), (0.18, 0.95), (0.55, 0.5)):
            x = cx + s * offset
            canvas.create_line(x, cy - s * height, x, cy + s * height, fill=color, width=width + 0.4, capstyle="round")
    elif name == "shield":
        points = [cx, cy - s * 0.85, cx + s * 0.7, cy - s * 0.5, cx + s * 0.6, cy + s * 0.35, cx, cy + s * 0.85,
                  cx - s * 0.6, cy + s * 0.35, cx - s * 0.7, cy - s * 0.5]
        canvas.create_polygon(points, fill="", outline=color, width=width, smooth=True)
        draw_icon(canvas, "check", cx, cy + s * 0.02, size * 0.55, color, width)
    elif name == "folder":
        canvas.create_line(cx - s * 0.7, cy - s * 0.4, cx - s * 0.2, cy - s * 0.4, cx - s * 0.05, cy - s * 0.15,
                           cx + s * 0.7, cy - s * 0.15, cx + s * 0.7, cy + s * 0.55, cx - s * 0.7, cy + s * 0.55,
                           cx - s * 0.7, cy - s * 0.4, fill=color, width=width, capstyle="round", joinstyle="round")


class Tooltip:
    def __init__(self, widget: Any, text: str, theme: Dict[str, Any], fonts: Fonts):
        self.widget = widget
        self.text = text
        self.theme = theme
        self.fonts = fonts
        self._job: Optional[str] = None
        self._window: Optional[Any] = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", lambda _e: self.hide(), add="+")
        widget.bind("<ButtonPress>", lambda _e: self.hide(), add="+")

    def _schedule(self, _event: Any = None) -> None:
        self.hide()
        try:
            self._job = self.widget.after(400, self.show)
        except Exception:
            self._job = None

    def show(self) -> None:
        if self._window is not None or not self.widget.winfo_exists():
            return
        try:
            window = tk.Toplevel(self.widget)
            window.wm_overrideredirect(True)
            window.configure(bg=self.theme["border_strong"])
            tk.Label(window, text=self.text, font=self.fonts.small, bg=self.theme["surface"], fg=self.theme["text"],
                     padx=9, pady=6, wraplength=280, justify="left").pack(padx=1, pady=1)
            window.update_idletasks()
            x = self.widget.winfo_rootx() + self.widget.winfo_width() // 2 - window.winfo_width() // 2
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 8
            screen_w, screen_h = self.widget.winfo_screenwidth(), self.widget.winfo_screenheight()
            x = int(clamp(x, 8, max(8, screen_w - window.winfo_width() - 8)))
            if y + window.winfo_height() > screen_h - 8:
                y = self.widget.winfo_rooty() - window.winfo_height() - 8
            window.geometry(f"+{int(x)}+{int(y)}")
            self._window = window
        except Exception:
            self._window = None

    def hide(self) -> None:
        if self._job:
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


class Button(tk.Canvas):
    def __init__(self, parent: Any, text: str, command: Optional[Callable[[], None]], app: Any,
                 kind: str = "primary", height: int = 40, icon: str = "", tooltip: str = "",
                 font: Any = None, padx: int = 18, radius: int = 9, width: Optional[int] = None):
        self.app = app
        self.theme = app.theme
        self.text = text
        self.kind = kind
        self.command = command
        self.icon = icon
        self.font = font or app.fonts.button
        self.radius = radius
        self._hover = self._pressed = self._focused = False
        self._enabled = True
        self.padx = padx
        self._fixed_width = width
        super().__init__(parent, height=height, width=self._natural_width(), bg=app.theme["bg"],
                         highlightthickness=0, bd=0,
                         takefocus=1, cursor="hand2" if command else "arrow")
        if tooltip:
            Tooltip(self, tooltip, app.theme, app.fonts)
        self.bind("<Enter>", lambda _e: self._state(hover=True))
        self.bind("<Leave>", lambda _e: self._state(hover=False))
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<FocusIn>", lambda _e: self._state(focus=True))
        self.bind("<FocusOut>", lambda _e: self._state(focus=False))
        self.bind("<Return>", lambda _e: self.invoke())
        self.bind("<space>", lambda _e: self.invoke())
        self.bind("<Configure>", lambda _e: self.redraw())
        self.after(0, self.redraw)

    def _natural_width(self) -> int:
        """The canvas has no text of its own, so its width comes from the label."""
        if self._fixed_width:
            return int(self._fixed_width)
        try:
            text_width = self.font.measure(self.text) if self.text else 0
        except Exception:
            text_width = 8 * len(self.text or "")
        return int(max(56, text_width + self.padx * 2 + (22 if self.icon else 0)))

    def _fit(self) -> None:
        try:
            self.configure(width=self._natural_width())
        except Exception:
            pass

    def _state(self, hover: Optional[bool] = None, focus: Optional[bool] = None):
        if hover is not None:
            self._hover = hover
        if focus is not None:
            self._focused = focus
        self.redraw()

    def _press(self, _event: Any) -> None:
        if not self._enabled:
            return
        self._pressed = True
        self.focus_set()
        self.redraw()

    def _release(self, _event: Any) -> None:
        was = self._pressed
        self._pressed = False
        self.redraw()
        if was:
            self.invoke()

    def invoke(self) -> None:
        if self._enabled and self.command:
            self.command()

    def set_enabled(self, value: bool) -> None:
        self._enabled = bool(value)
        self.configure(cursor="hand2" if (value and self.command) else "arrow")
        self.redraw()

    def set_text(self, value: str) -> None:
        self.text = value
        self._fit()
        self.redraw()

    def set_theme(self, theme: Dict[str, Any]) -> None:
        self.theme = theme
        try:
            self.configure(bg=theme["bg"])
        except Exception:
            pass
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
        if self.kind == "primary":
            fill = theme["accent"] if self._enabled else theme["surface_3"]
            fill = theme["accent_press"] if (self._pressed and self._enabled) else (theme["accent_hover"] if (self._hover and self._enabled) else fill)
            fg = theme["on_accent"] if self._enabled else theme["text_muted"]
            border = fill
        elif self.kind == "danger":
            fill = mix(theme["danger_soft"], theme["danger"], 0.1 if self._pressed else (0.05 if self._hover else 0.0))
            fg = theme["danger"]
            border = mix(theme["danger_soft"], theme["danger"], 0.22)
        elif self.kind == "secondary":
            fill = theme["surface_3"] if self._pressed else (theme["surface_2"] if self._hover else theme["chip"])
            fg = theme["text"] if self._enabled else theme["text_muted"]
            border = theme["border"]
        else:
            fill = theme["surface_2"] if self._pressed else (theme["surface"] if self._hover else theme["bg"])
            fg = theme["text_soft"] if self._enabled else theme["text_muted"]
            border = fill
        rounded_rect(self, 1, 1, width - 1, height - 1, self.radius, fill=fill, outline=border)
        icon_space = 20 if self.icon else 0
        text_w = self.font.measure(self.text)
        start = (width - text_w - icon_space) / 2
        if self.icon:
            draw_icon(self, self.icon, start + 7, height / 2, 14, fg, 1.6)
        self.create_text(start + icon_space + text_w / 2, height / 2, text=self.text, fill=fg, font=self.font)
        if self._focused:
            rounded_rect(self, 3, 3, width - 3, height - 3, max(2, self.radius - 2), fill="", outline=theme["accent"], width=1)


class CheckRow:
    def __init__(self, parent: Any, app: Any, text: str, value: bool, command: Callable[[bool], None],
                 link: Optional[Callable[[], None]] = None, link_text: str = "Read"):
        self.app = app
        self.theme = app.theme
        self.value = bool(value)
        self.command = command
        self._hover = self._focused = False
        self.frame = tk.Frame(parent, bg=app.theme["bg"])
        self.canvas = tk.Canvas(self.frame, width=20, height=20, bg=app.theme["bg"], highlightthickness=0, bd=0,
                                takefocus=1, cursor="hand2")
        self.canvas.pack(side="left", pady=(1, 0))
        self.label = tk.Label(self.frame, text=text, font=app.fonts.body, bg=app.theme["bg"], fg=app.theme["text"],
                              anchor="w", justify="left", cursor="hand2")
        self.label.pack(side="left", padx=(9, 0), fill="x", expand=True)
        self.link_button = None
        if link:
            self.link_button = Button(self.frame, link_text, link, app, kind="ghost", height=24, padx=8, radius=6,
                                      font=app.fonts.small_bold)
            self.link_button.pack(side="right", padx=(6, 0))
        for widget in (self.canvas, self.label):
            widget.bind("<ButtonRelease-1>", lambda _e: self.toggle())
            widget.bind("<Enter>", lambda _e: self._set_hover(True))
            widget.bind("<Leave>", lambda _e: self._set_hover(False))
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

    def set_theme(self, theme: Dict[str, Any]) -> None:
        self.theme = theme
        self.frame.configure(bg=theme["bg"])
        self.canvas.configure(bg=theme["bg"])
        self.label.configure(bg=theme["bg"], fg=theme["text"])
        if self.link_button:
            self.link_button.set_theme(theme)
        self.redraw()

    def redraw(self) -> None:
        theme = self.theme
        self.canvas.delete("all")
        fill = theme["accent"] if self.value else theme["bg"]
        outline = theme["accent"] if self.value or self._hover else theme["border_strong"]
        rounded_rect(self.canvas, 1, 1, 19, 19, 5, fill=fill, outline=outline, width=1.4)
        if self.value:
            draw_icon(self.canvas, "check", 10, 10, 11, theme["on_accent"], 2.0)
        if self._focused:
            rounded_rect(self.canvas, 0, 0, 20, 20, 6, fill="", outline=theme["accent"], width=1)


class ScrollFrame(tk.Frame):
    def __init__(self, parent: Any, app: Any, bg_token: str = "bg", height: int = 0):
        self.app = app
        self.theme = app.theme
        self.bg_token = bg_token
        super().__init__(parent, bg=app.theme[bg_token], height=height)
        from tkinter import ttk

        self.canvas = tk.Canvas(self, bg=app.theme[bg_token], highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview, style="Wl.Vertical.TScrollbar")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=app.theme[bg_token])
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._window, width=e.width))
        self.canvas.bind("<Enter>", lambda _e: self.canvas.bind_all("<MouseWheel>", self._wheel))
        self.canvas.bind("<Leave>", lambda _e: self.canvas.unbind_all("<MouseWheel>"))

    def _wheel(self, event: Any) -> None:
        try:
            if self.inner.winfo_height() > self.canvas.winfo_height():
                self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        except Exception:
            pass

    def set_theme(self, theme: Dict[str, Any]) -> None:
        self.theme = theme
        self.configure(bg=theme[self.bg_token])
        self.canvas.configure(bg=theme[self.bg_token])
        self.inner.configure(bg=theme[self.bg_token])


def apply_ttk(root: Any, theme: Dict[str, Any]) -> None:
    from tkinter import ttk

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass
    # A custom scrollbar style needs a layout before it can be used, otherwise
    # ttk raises "Layout ... not found" the moment one is created.
    try:
        style.layout("Wl.Vertical.TScrollbar", style.layout("Vertical.TScrollbar"))
    except Exception:
        pass
    style.configure("Wl.Vertical.TScrollbar", background=theme["surface_3"], troughcolor=theme["surface"],
                    bordercolor=theme["surface"], arrowcolor=theme["text_muted"], relief="flat", borderwidth=0)
    style.map("Wl.Vertical.TScrollbar", background=[("active", theme["border_strong"])])


# ============================================================================
# Install logic
# ============================================================================

def payload_dir() -> str:
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    return os.path.dirname(os.path.abspath(__file__))


def resource_path(name: str) -> str:
    return os.path.join(payload_dir(), name)


_MARK_IMAGES: Dict[Tuple[int, bool], Any] = {}


def mark_photo(master: Any, size: int, dark: bool) -> Any:
    """Anti-aliased mark for the header, shared with the app and the icon."""
    # An image belongs to the Tcl interpreter that made it, so the window is part
    # of the key: a second window gets its own copy instead of a dead handle.
    key = (size, dark, str(master.tk))
    if key in _MARK_IMAGES:
        return _MARK_IMAGES[key]
    name = f"mark-{'dark' if dark else 'light'}-{size}.png"
    path = resource_path(os.path.join("assets", name))
    image = None
    if os.path.isfile(path):
        try:
            image = tk.PhotoImage(master=master, file=path)
        except Exception:
            image = None
    _MARK_IMAGES[key] = image
    return image


def find_payload() -> Tuple[str, str]:
    """Return (kind, path). kind is exe, source, or missing."""
    candidates = [
        (os.path.join(payload_dir(), "payload", EXE_NAME), "exe"),
        (os.path.join(payload_dir(), EXE_NAME), "exe"),
        (os.path.join(payload_dir(), "dist", EXE_NAME), "exe"),
    ]
    for path, kind in candidates:
        if os.path.isfile(path):
            return kind, path
    source = os.path.join(payload_dir(), "sawtivo.py")
    if os.path.isfile(source):
        return "source", source
    return "missing", ""


def find_python() -> Optional[str]:
    if getattr(sys, "frozen", False):
        return shutil.which("python") or shutil.which("py")
    return sys.executable


def build_command(icon: str) -> List[str]:
    python = find_python() or "python"
    command = [
        python, "-m", "PyInstaller", "--noconsole", "--onefile",
        "--name", "Sawtivo", "--clean", "--noconfirm",
    ]
    if os.path.isfile(icon):
        command += ["--icon", icon, "--add-data", f"{icon};."]
    command.append("sawtivo.py")
    return command


def run_payload_build(report: Callable[[str], None]) -> Tuple[bool, str]:
    command = build_command(resource_path(os.path.join("assets", "sawtivo.ico")))
    report("Building Sawtivo.exe. This takes about a minute.")
    try:
        creation = 0x08000000 if os.name == "nt" else 0
        process = subprocess.run(
            command, cwd=payload_dir(), capture_output=True, text=True, timeout=600,
            creationflags=creation,
        )
    except Exception as error:
        return False, f"The build could not start: {error}"
    if process.returncode != 0:
        tail = (process.stderr or process.stdout or "").strip().splitlines()
        return False, tail[-1] if tail else "PyInstaller returned an error."
    built = os.path.join(payload_dir(), "dist", EXE_NAME)
    if not os.path.isfile(built):
        return False, "PyInstaller finished but no executable appeared."
    return True, built


def write_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\r\n") as handle:
        handle.write(text)


def write_bytes(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)


def write_consent(target: str, consent: Dict[str, bool], skip_system: bool = False) -> str:
    payload = {
        "privacy": bool(consent.get("privacy")),
        "terms": bool(consent.get("terms")),
        "legal": bool(consent.get("legal")),
        "accepted_at": utc_now(),
        "documents_version": DOCS_VERSION,
        "app_version": APP_VERSION,
        "owner": APP_OWNER,
        "installed_to": target,
    }
    base = os.environ.get("SAWTIVO_TEST_DATA") if skip_system else None
    folder = base or program_data_dir()
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "install_consent.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
    return path


def uninstaller_text(target: str) -> str:
    return f"""@echo off
setlocal
title Sawtivo Uninstall
net session >nul 2>&1
if not "%errorlevel%"=="0" (
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)
echo Removing Sawtivo...
taskkill /IM {EXE_NAME} /F >nul 2>&1
reg delete "HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{PROJECT_SLUG}" /f >nul 2>&1
reg delete "HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\Run" /v {PROJECT_SLUG} /f >nul 2>&1
del /f /q "%USERPROFILE%\\Desktop\\{PROJECT_SLUG}.lnk" >nul 2>&1
del /f /q "%APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs\\{PROJECT_SLUG}.lnk" >nul 2>&1
del /f /q "{target}\\{EXE_NAME}" >nul 2>&1
del /f /q "{target}\\*.txt" >nul 2>&1
del /f /q "{target}\\*.json" >nul 2>&1
del /f /q "{target}\\*.ico" >nul 2>&1
if exist "{target}\\knowledge_base.txt" del /f /q "{target}\\knowledge_base.txt" >nul 2>&1
rd /s /q "{target}" >nul 2>&1
echo.
echo Sawtivo was removed. Your API key and knowledge base stay in your AppData folder.
echo Delete %%APPDATA%%\\{PROJECT_SLUG} yourself if you also want those gone.
echo.
pause
"""


def create_shortcut(link_path: str, target: str, working_dir: str, description: str) -> Tuple[bool, str]:
    script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{link_path}'); "
        f"$s.TargetPath = '{target}'; "
        f"$s.WorkingDirectory = '{working_dir}'; "
        f"$s.IconLocation = '{target}'; "
        f"$s.Description = '{description}'; "
        "$s.Save()"
    )
    try:
        creation = 0x08000000 if os.name == "nt" else 0
        result = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                                capture_output=True, text=True, timeout=60, creationflags=creation)
        if result.returncode != 0:
            return False, (result.stderr or "PowerShell failed").strip()[:200]
        return True, ""
    except Exception as error:
        return False, str(error)


def register_uninstaller(target: str, size_kb: int, skip_system: bool = False) -> Tuple[bool, str]:
    if skip_system or os.name != "nt":
        return True, "skipped"
    import winreg

    exe = os.path.join(target, EXE_NAME)
    try:
        key = winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, UNINSTALL_KEY, 0, winreg.KEY_WRITE)
        with key:
            values = {
                "DisplayName": APP_NAME,
                "DisplayVersion": APP_VERSION,
                "Publisher": APP_OWNER,
                "DisplayIcon": f"{exe},0",
                "InstallLocation": target,
                "InstallDate": datetime.now().strftime("%Y%m%d"),
                "UninstallString": f'"{os.path.join(target, "Uninstall.bat")}"',
                "QuietUninstallString": f'"{os.path.join(target, "Uninstall.bat")}"',
                "EstimatedSize": int(size_kb),
                "Comments": f"{APP_TAGLINE}. Audio never touches the disk.",
            }
            for name, value in values.items():
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, str(value))
            winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)
        return True, ""
    except Exception as error:
        return False, f"Could not write the uninstall entry: {error}"


def unregister_uninstaller(skip_system: bool = False) -> Tuple[bool, str]:
    if skip_system or os.name != "nt":
        return True, "skipped"
    import winreg

    try:
        winreg.DeleteKey(winreg.HKEY_LOCAL_MACHINE, UNINSTALL_KEY)
        return True, ""
    except FileNotFoundError:
        return True, ""
    except Exception as error:
        return False, str(error)


def set_startup(enabled: bool, exe: str, skip_system: bool = False) -> Tuple[bool, str]:
    if skip_system or os.name != "nt":
        return True, "skipped"
    import winreg

    try:
        key = winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE)
        with key:
            if enabled:
                winreg.SetValueEx(key, PROJECT_SLUG, 0, winreg.REG_SZ, f'"{exe}"')
            else:
                try:
                    winreg.DeleteValue(key, PROJECT_SLUG)
                except FileNotFoundError:
                    pass
        return True, ""
    except Exception as error:
        return False, f"Could not change the startup entry: {error}"


def directory_size(path: str) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def running_app_pids(exe_name: str = EXE_NAME) -> List[int]:
    """Process ids of the app itself, so an upgrade can close it before copying."""
    if os.name != "nt":
        return []
    try:
        output = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {exe_name}", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=20, creationflags=0x08000000,
        ).stdout or ""
    except Exception:
        return []
    pids = []
    for line in output.splitlines():
        parts = [piece.strip('"') for piece in line.split('","')]
        if len(parts) >= 2 and parts[0].lower() == exe_name.lower() and parts[1].isdigit():
            pids.append(int(parts[1]))
    return pids


def close_running_app(exe_name: str = EXE_NAME) -> List[int]:
    """Close a running copy of the app so its exe can be replaced."""
    closed = running_app_pids(exe_name)
    for pid in closed:
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, timeout=20, creationflags=0x08000000)
        except Exception:
            pass
    return closed


def wait_for_unlock(path: str, seconds: float = 10.0) -> bool:
    """Wait until a file can be written again, after the app that held it was closed."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        if not os.path.exists(path):
            return True
        try:
            with open(path, "r+b"):
                return True
        except OSError:
            time.sleep(0.25)
    return not os.path.exists(path)


def install_worker(options: Dict[str, Any], emit: Callable[[str, Any], None]) -> Dict[str, Any]:
    """Copy every file, register the app, and report each step. Runs off the UI thread."""
    target = options["target"]
    payload_kind = options["payload_kind"]
    payload_path = options["payload_path"]
    skip_system = bool(options.get("skip_system"))
    result: Dict[str, Any] = {"ok": False, "target": target, "errors": []}

    def step(key: str, state: str, detail: str = "") -> None:
        emit("step", {"key": key, "state": state, "detail": detail})

    def finish(ok: bool, error: str = "") -> Dict[str, Any]:
        result["ok"] = ok
        if error:
            result["errors"].append(error)
        emit("done", result)
        return result

    try:
        step("checks", "running")
        drive = os.path.splitdrive(os.path.abspath(target))[0] or "C:"
        try:
            free = shutil.disk_usage(drive).free
        except Exception:
            free = 5 * 1024 ** 3
        if free < 80 * 1024 * 1024:
            return finish(False, f"Not enough free space on {drive}. Sawtivo needs about 80 MB.")
        step("checks", "done", f"{human_bytes(free)} free on {drive}")

        step("payload", "running")
        if payload_kind == "exe" and os.path.isfile(payload_path):
            payload_exe = payload_path
            step("payload", "done", os.path.basename(payload_path))
        else:
            emit("log", "The app executable is missing, building it now.")
            ok, built = run_payload_build(lambda message: emit("log", message))
            if not ok:
                return finish(False, f"Could not build {EXE_NAME}: {built}")
            payload_exe = built
            step("payload", "done", "built with PyInstaller")

        step("folder", "running")
        try:
            os.makedirs(target, exist_ok=True)
        except Exception as error:
            return finish(False, f"Cannot create {target}. Run setup as administrator. ({error})")
        step("folder", "done", target)

        step("close", "running")
        installed_exe = os.path.join(target, EXE_NAME)
        if skip_system:
            step("close", "done", "skipped for this test")
        else:
            # An upgrade usually runs while the old copy is open, and Windows will
            # not let setup overwrite a running exe. Close it, then wait for the
            # file handle to be released before copying.
            closed = close_running_app()
            wait_for_unlock(installed_exe)
            step("close", "done", f"closed {len(closed)} running copy" if closed else "no running copy")

        step("copy", "running")
        try:
            shutil.copy2(payload_exe, installed_exe)
        except PermissionError:
            return finish(False, "Sawtivo is still running. Close it, then run setup again.")
        except Exception as error:
            return finish(False, f"Could not write {installed_exe} ({error})")
        icon_source = resource_path(os.path.join("assets", "sawtivo.ico"))
        if not os.path.isfile(icon_source):
            icon_source = os.path.join(os.path.dirname(payload_exe), "sawtivo.ico")
        if os.path.isfile(icon_source):
            shutil.copy2(icon_source, os.path.join(target, "sawtivo.ico"))
        write_text(os.path.join(target, "PRIVACY_POLICY.txt"), PRIVACY_POLICY)
        write_text(os.path.join(target, "TERMS_OF_SERVICE.txt"), TERMS_OF_SERVICE)
        write_text(os.path.join(target, "LEGAL_NOTICES.txt"), LEGAL_NOTICES)
        write_text(os.path.join(target, "LICENSE.txt"), LICENSE_TEXT)
        knowledge_path = os.path.join(target, "knowledge_base.txt")
        if not os.path.exists(knowledge_path):
            write_text(knowledge_path, SAMPLE_KNOWLEDGE_BASE)
        write_text(os.path.join(target, "Uninstall.bat"), uninstaller_text(target))
        total = directory_size(target)
        write_text(os.path.join(target, "install_manifest.json"), json.dumps({
            "app": APP_NAME,
            "version": APP_VERSION,
            "owner": APP_OWNER,
            "installed_at": utc_now(),
            "target": target,
            "files": sorted(os.listdir(target)),
            "size_bytes": total,
        }, indent=2))
        step("copy", "done", human_bytes(total))

        step("consent", "running")
        try:
            consent_path = write_consent(target, options.get("consent") or {}, skip_system)
            step("consent", "done", os.path.basename(os.path.dirname(consent_path)))
        except Exception as error:
            step("consent", "warn", f"Consent record skipped ({error})")

        step("registry", "running")
        ok, error = register_uninstaller(target, max(1, directory_size(target) // 1024), skip_system)
        if not ok:
            return finish(False, error)
        step("registry", "done", "Add or remove programs entry" if not skip_system else "skipped for this test")

        step("shortcuts", "running")
        notes = []
        if skip_system:
            # A rehearsal install must never leave a shortcut behind on the real
            # desktop or Start menu, or it would point at a folder that gets deleted.
            step("shortcuts", "done", "skipped for this test")
        else:
            if options.get("desktop_shortcut"):
                desktop = os.path.join(os.environ.get("USERPROFILE") or os.path.expanduser("~"), "Desktop")
                ok, error = create_shortcut(os.path.join(desktop, f"{PROJECT_SLUG}.lnk"),
                                            os.path.join(target, EXE_NAME), target, f"{APP_NAME} - {APP_TAGLINE}")
                notes.append("desktop" if ok else f"desktop failed: {error}")
            if options.get("start_menu_shortcut"):
                menu = os.path.join(os.environ.get("APPDATA") or "", "Microsoft", "Windows", "Start Menu", "Programs")
                ok, error = create_shortcut(os.path.join(menu, f"{PROJECT_SLUG}.lnk"),
                                            os.path.join(target, EXE_NAME), target, f"{APP_NAME} - {APP_TAGLINE}")
                notes.append("start menu" if ok else f"start menu failed: {error}")
            step("shortcuts", "done", ", ".join(notes) if notes else "none requested")

        step("startup", "running")
        ok, error = set_startup(bool(options.get("startup")), os.path.join(target, EXE_NAME), skip_system)
        step("startup", "done" if ok else "warn", "starts with Windows" if options.get("startup") else "off")

        if options.get("launch") and not skip_system:
            emit("log", "Starting Sawtivo.")
            try:
                os.startfile(os.path.join(target, EXE_NAME))
            except Exception as error:
                emit("log", f"Could not start the app automatically ({error}).")

        return finish(True)
    except Exception as error:
        traceback.print_exc()
        return finish(False, f"{type(error).__name__}: {error}")


def silent_install(target: str, skip_system: bool = False) -> int:
    consent = {"privacy": True, "terms": True, "legal": True}
    kind, path = find_payload()
    options = {
        "target": target, "payload_kind": kind, "payload_path": path, "consent": consent,
        "desktop_shortcut": True, "start_menu_shortcut": True, "startup": False,
        "launch": False, "skip_system": skip_system,
    }

    def emit(kind_: str, payload_: Any) -> None:
        if kind_ == "step" and isinstance(payload_, dict):
            print(f"[{payload_['state']:>7}] {payload_['key']}: {payload_.get('detail', '')}")
        elif kind_ == "log":
            print(f"          {payload_}")
        elif kind_ == "done":
            print("RESULT:", "installed" if payload_.get("ok") else "failed")

    result = install_worker(options, emit)
    if not result.get("ok"):
        for error in result.get("errors", []):
            print("ERROR:", error)
    return 0 if result.get("ok") else 1


# ============================================================================
# Wizard
# ============================================================================

STEPS: Tuple[Tuple[str, str], ...] = (
    ("welcome", "Welcome"),
    ("agreements", "Agreements"),
    ("install", "Install"),
    ("finish", "Finish"),
)


class InstallerWindow:
    def __init__(self, start_page: str = "welcome", test_mode: bool = False):
        self.test_mode = test_mode
        self.state = {
            "theme": self._load_theme(),
            "page": start_page,
            "consent": {"privacy": False, "terms": False, "legal": False},
            "doc": "Privacy Policy",
            "target": DEFAULT_INSTALL_DIR if not test_mode else os.path.join(
                os.environ.get("TEMP") or os.path.expanduser("~"), "SawtivoInstallTest"),
            "desktop_shortcut": True,
            "start_menu_shortcut": True,
            "startup": False,
            "launch": True,
            "installing": False,
            "installed": False,
            "error": "",
            "steps": {},
            "log": [],
            "payload_kind": "",
            "payload_path": "",
        }
        self.theme = theme_tokens(self.state["theme"])
        self.root = tk.Tk()
        self.fonts = Fonts()
        self.queue: "queue.Queue[Tuple[str, Any]]" = queue.Queue()
        self.alive = True
        self.checks: Dict[str, CheckRow] = {}
        self.buttons: List[Button] = []
        self.payload_kind, self.payload_path = find_payload()
        self.state["payload_kind"], self.state["payload_path"] = self.payload_kind, self.payload_path
        self._configure_root()
        self.build()
        self.root.after(80, self._drain)

    # -- window -------------------------------------------------------------
    def _load_theme(self) -> str:
        try:
            with open(installer_state_path(), "r", encoding="utf-8") as handle:
                return "dark" if str(json.load(handle).get("theme", "light")).lower() == "dark" else "light"
        except Exception:
            return "light"

    def _save_theme(self) -> None:
        try:
            with open(installer_state_path(), "w", encoding="utf-8") as handle:
                json.dump({"theme": self.state["theme"]}, handle)
        except Exception:
            pass

    def _configure_root(self) -> None:
        self.root.title(f"{APP_NAME} Setup {APP_VERSION}")
        self.root.configure(bg=self.theme["bg"])
        self.root.minsize(760, 600)
        width, height = 860, 660
        screen_w, screen_h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        width = int(clamp(width, 760, screen_w - 60))
        height = int(clamp(height, 600, screen_h - 80))
        x = (screen_w - width) // 2
        y = max(20, (screen_h - height) // 2 - 20)
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        icon = resource_path(os.path.join("assets", "sawtivo.ico"))
        if os.path.isfile(icon):
            try:
                self.root.iconbitmap(icon)
            except Exception:
                pass
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.report_callback_exception = self._report_exception

    def _report_exception(self, exc_type: Any, exc: Any, tb: Any) -> None:
        traceback.print_exception(exc_type, exc, tb)
        try:
            self.error_label.configure(text=f"{exc_type.__name__}: {exc}", fg=self.theme["danger"])
        except Exception:
            pass

    # -- build --------------------------------------------------------------
    def build(self) -> None:
        for child in self.root.winfo_children():
            child.destroy()
        self.buttons.clear()
        self.checks.clear()
        self.theme = theme_tokens(self.state["theme"])
        self.root.configure(bg=self.theme["bg"])
        apply_ttk(self.root, self.theme)
        set_titlebar_dark(self.root, bool(self.theme.get("dark_titlebar")))
        theme, fonts = self.theme, self.fonts

        shell = tk.Frame(self.root, bg=theme["bg"])
        shell.pack(fill="both", expand=True, padx=26, pady=20)
        shell.grid_columnconfigure(0, weight=1)
        shell.grid_rowconfigure(2, weight=1)

        header = tk.Frame(shell, bg=theme["bg"])
        header.grid(row=0, column=0, sticky="ew")
        mark = tk.Canvas(header, width=34, height=34, bg=theme["bg"], highlightthickness=0, bd=0)
        mark.pack(side="left")
        photo = mark_photo(mark, 30, bool(theme.get("dark_titlebar")))
        if photo is not None:
            mark.create_image(2, 2, image=photo, anchor="nw")
        else:
            draw_mark(mark, 2, 2, 30, theme["accent"])
        titles = tk.Frame(header, bg=theme["bg"])
        titles.pack(side="left", padx=(12, 0))
        tk.Label(titles, text=f"{APP_NAME} Setup", bg=theme["bg"], fg=theme["text"], font=fonts.display,
                 anchor="w").pack(anchor="w")
        tk.Label(titles, text=f"{APP_TAGLINE}  |  Version {APP_VERSION}  |  {APP_OWNER}", bg=theme["bg"],
                 fg=theme["text_muted"], font=fonts.small, anchor="w").pack(anchor="w")

        theme_button = Button(header, "Midnight" if self.state["theme"] == "light" else "Daylight",
                              self.toggle_theme, self, kind="secondary", height=32, padx=12, radius=8,
                              font=fonts.small_bold, tooltip="Switch between the light and dark installer palette")
        theme_button.pack(side="right")
        self.buttons.append(theme_button)

        rail = tk.Frame(shell, bg=theme["bg"])
        rail.grid(row=1, column=0, sticky="ew", pady=(16, 14))
        for index, (key, label) in enumerate(STEPS, start=1):
            active = key == self.state["page"]
            done = STEPS.index((key, label)) < self._page_index()
            chip_bg = "accent_soft" if active else ("surface_2" if done else "bg")
            chip = tk.Label(rail, text=f"{index}. {label}", bg=theme[chip_bg],
                            fg=theme["accent"] if active else (theme["text_soft"] if done else theme["text_muted"]),
                            font=fonts.small_bold, padx=10, pady=5)
            chip.pack(side="left", padx=(0, 8))

        body = tk.Frame(shell, bg=theme["bg"])
        body.grid(row=2, column=0, sticky="nsew")
        self.body = body

        footer = tk.Frame(shell, bg=theme["bg"])
        footer.grid(row=3, column=0, sticky="ew", pady=(14, 0))
        self.error_label = tk.Label(footer, text=self.state["error"], bg=theme["bg"], fg=theme["danger"],
                                    font=fonts.small, anchor="w", justify="left", wraplength=460)
        self.error_label.pack(side="left")

        if self.state["page"] == "welcome":
            self._footer_button(footer, "Exit", self.close, kind="ghost", icon="close")
            self._footer_button(footer, "Continue", lambda: self.go("agreements"), kind="primary")
        elif self.state["page"] == "agreements":
            self._footer_button(footer, "Back", lambda: self.go("welcome"), kind="ghost", icon="chevron")
            self._accept_button = self._footer_button(footer, "I accept these three documents",
                                                      lambda: self.go("install"), kind="primary")
        elif self.state["page"] == "install":
            self._footer_button(footer, "Back", lambda: self.go("agreements"), kind="ghost", icon="chevron")
            install_button = self._footer_button(footer, "Install Sawtivo", self.start_install, kind="primary")
            install_button.set_enabled(self._can_install())
        elif self.state["page"] == "finish":
            self._footer_button(footer, "Close", self.close, kind="ghost")
            if self.state["installed"]:
                self._footer_button(footer, "Open Sawtivo", self.launch_app, kind="primary", icon="external")

        builder = {
            "welcome": self.page_welcome,
            "agreements": self.page_agreements,
            "install": self.page_install,
            "finish": self.page_finish,
        }[self.state["page"]]
        builder(body)
        if self.state["page"] == "agreements":
            self._update_accept()

    def _page_index(self) -> int:
        order = [key for key, _label in STEPS]
        try:
            return order.index(self.state["page"])
        except ValueError:
            return 0

    def _footer_button(self, parent: Any, text: str, command: Callable[[], None], kind: str,
                       icon: str = "") -> Button:
        button = Button(parent, text, command, self, kind=kind, height=42, padx=18, radius=9,
                        icon=icon, font=self.fonts.button)
        button.pack(side="right", padx=(8, 0))
        self.buttons.append(button)
        return button

    # -- pages --------------------------------------------------------------
    def page_welcome(self, parent: Any) -> None:
        theme, fonts = self.theme, self.fonts
        tk.Label(parent, text="A calmer way to answer calls", bg=theme["bg"], fg=theme["text"],
                 font=fonts.display, anchor="w").pack(fill="x")
        tk.Label(parent, text="Sawtivo listens to your speakers, keeps the last 35 seconds in memory, and answers when you press the shortcut.",
                 bg=theme["bg"], fg=theme["text_muted"], font=fonts.body, anchor="w", justify="left",
                 wraplength=600).pack(fill="x", pady=(6, 12))

        # The note is claimed from the bottom first, so the checks can never
        # grow tall enough to push it out of sight.
        note = tk.Frame(parent, bg=theme["accent_soft"])
        note.pack(side="bottom", fill="x", pady=(14, 0))
        tk.Label(note, text="What setup does: installs Sawtivo to Program Files, adds a Start menu shortcut, writes the three legal documents, and registers an uninstaller. Your API keys stay in your own Windows profile.",
                 bg=theme["accent_soft"], fg=theme["text_soft"], font=fonts.small, anchor="w", justify="left",
                 wraplength=520, padx=14, pady=12).pack(fill="x")

        card = tk.Frame(parent, bg=theme["surface"], highlightthickness=1, highlightbackground=theme["border"])
        card.pack(fill="both", expand=True)
        inner = tk.Frame(card, bg=theme["surface"])
        inner.pack(fill="both", expand=True, padx=20, pady=16)

        checks = [
            ("Windows 10 or newer", self._windows_ok(), self._windows_detail()),
            ("Administrator permission", is_admin(), "Needed to write to Program Files" if is_admin() else "Restart setup with administrator permission"),
            ("Installer payload", self.payload_kind == "exe", os.path.basename(self.payload_path) if self.payload_path else "The app executable is missing"),
            ("Free disk space", self._disk_ok(), self._disk_detail()),
        ]
        for index, (label, ok, detail) in enumerate(checks):
            row = tk.Frame(inner, bg=theme["surface"])
            row.pack(fill="x", pady=(4, 0))
            dot = tk.Canvas(row, width=12, height=12, bg=theme["surface"], highlightthickness=0, bd=0)
            dot.pack(side="left", padx=(0, 10), pady=(4, 0))
            dot.create_oval(2, 2, 10, 10, outline="", fill=theme["success"] if ok else theme["warn"])
            tk.Label(row, text=label, bg=theme["surface"], fg=theme["text"], font=fonts.body_bold,
                     anchor="w").pack(side="left")
            # Detail follows the label on the same line, which keeps all four
            # checks on screen even on a short laptop display.
            tk.Label(row, text=detail, bg=theme["surface"], fg=theme["text_muted"], font=fonts.small,
                     anchor="w", justify="left").pack(side="left", padx=(10, 0))

        if self.payload_kind != "exe":
            build_card = tk.Frame(inner, bg=theme["warn_soft"])
            build_card.pack(fill="x", pady=(12, 0))
            tk.Label(build_card, text="The packaged app was not found next to setup.",
                     bg=theme["warn_soft"], fg=theme["text_soft"], font=fonts.body_bold, anchor="w").pack(
                fill="x", padx=14, pady=(10, 2))
            command = " ".join(build_command(resource_path(os.path.join("assets", "sawtivo.ico"))))
            tk.Label(build_card, text=command, bg=theme["warn_soft"], fg=theme["text_muted"], font=fonts.mono,
                     anchor="w", justify="left", wraplength=700).pack(fill="x", padx=14)
            tk.Label(build_card, text="Setup can run this command for you, then continue.",
                     bg=theme["warn_soft"], fg=theme["text_muted"], font=fonts.small, anchor="w").pack(
                fill="x", padx=14, pady=(4, 10))



    def page_agreements(self, parent: Any) -> None:
        theme, fonts = self.theme, self.fonts
        from tkinter import ttk

        # The three checkmarks are claimed from the bottom first, so a short
        # window can never hide them behind the footer: the document view is
        # what shrinks instead.
        consent_card = tk.Frame(parent, bg=theme["bg"])
        consent_card.pack(side="bottom", fill="x", pady=(12, 0))
        labels = {
            "privacy": "I have read and accept the Privacy Policy",
            "terms": "I have read and accept the Terms of Service",
            "legal": "I have read and accept the Legal Notices",
        }
        for key, label in labels.items():
            row = CheckRow(consent_card, self, label, bool(self.state["consent"].get(key)),
                           lambda value, k=key: self._set_consent(k, value),
                           link=lambda k=key: self._select_doc({"privacy": "Privacy Policy", "terms": "Terms of Service", "legal": "Legal Notices"}[k]),
                           link_text="Review")
            row.frame.pack(fill="x", pady=3)
            self.checks[key] = row

        layout = tk.Frame(parent, bg=theme["bg"])
        layout.pack(fill="both", expand=True)
        layout.grid_columnconfigure(1, weight=1)
        layout.grid_rowconfigure(0, weight=1)

        doc_list = tk.Frame(layout, bg=theme["bg"], width=200)
        doc_list.grid(row=0, column=0, sticky="ns", padx=(0, 14))
        doc_list.grid_propagate(False)
        tk.Label(doc_list, text="DOCUMENTS", bg=theme["bg"], fg=theme["text_muted"], font=fonts.eyebrow,
                 anchor="w").pack(fill="x", pady=(0, 8))
        for title, _text in LEGAL_DOCS:
            active = self.state["doc"] == title
            button = Button(doc_list, title, lambda t=title: self._select_doc(t), self,
                            kind="secondary" if active else "ghost", height=34, padx=10, radius=8,
                            font=fonts.small_bold)
            button.pack(fill="x", pady=2)
            self.buttons.append(button)

        preview_card = tk.Frame(layout, bg=theme["surface"], highlightthickness=1, highlightbackground=theme["border"])
        preview_card.grid(row=0, column=1, sticky="nsew")
        preview_card.grid_rowconfigure(1, weight=1)
        preview_card.grid_columnconfigure(0, weight=1)
        title, text = next((t, x) for t, x in LEGAL_DOCS if t == self.state["doc"])
        head = tk.Frame(preview_card, bg=theme["surface"])
        head.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 4))
        tk.Label(head, text=title, bg=theme["surface"], fg=theme["text"], font=fonts.title, anchor="w").pack(side="left")
        tk.Label(head, text="Version 1.0", bg=theme["surface"], fg=theme["text_muted"], font=fonts.small,
                 anchor="e").pack(side="right")
        scroller = tk.Frame(preview_card, bg=theme["surface"])
        scroller.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 10))
        scroller.grid_rowconfigure(0, weight=1)
        scroller.grid_columnconfigure(0, weight=1)
        view = tk.Text(scroller, wrap="word", font=fonts.small, bg=theme["surface"], fg=theme["text_soft"],
                       relief="flat", bd=0, highlightthickness=0, padx=10, pady=6, height=8,
                       selectbackground=theme["accent_soft"], selectforeground=theme["text"])
        bar = ttk.Scrollbar(scroller, orient="vertical", command=view.yview, style="Wl.Vertical.TScrollbar")
        view.configure(yscrollcommand=bar.set)
        bar.grid(row=0, column=1, sticky="ns")
        view.grid(row=0, column=0, sticky="nsew")
        view.insert("1.0", text)
        view.configure(state="disabled")
        # A disabled Text ignores the wheel itself, so scroll it by hand. Without
        # this the documents could only be moved with the scrollbar.
        for target in (view, preview_card):
            target.bind("<MouseWheel>", lambda event, v=view: (v.yview_scroll(int(-1 * (event.delta / 120)), "units"), "break")[1])

    def _select_doc(self, title: str) -> None:
        self.state["doc"] = title
        self.rebuild_body_only()

    def rebuild_body_only(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()
        self.buttons = [b for b in self.buttons if b.winfo_exists() and b not in self._body_buttons()]
        self.checks.clear()
        {
            "welcome": self.page_welcome,
            "agreements": self.page_agreements,
            "install": self.page_install,
            "finish": self.page_finish,
        }[self.state["page"]](self.body)

    def _body_buttons(self) -> List[Button]:
        found: List[Button] = []

        def walk(widget: Any) -> None:
            for child in widget.winfo_children():
                if isinstance(child, Button):
                    found.append(child)
                walk(child)

        walk(self.body)
        return found

    def page_install(self, parent: Any) -> None:
        theme, fonts = self.theme, self.fonts
        card = tk.Frame(parent, bg=theme["surface"], highlightthickness=1, highlightbackground=theme["border"])
        card.pack(fill="x", pady=(0, 12))
        inner = tk.Frame(card, bg=theme["surface"])
        inner.pack(fill="x", padx=18, pady=16)
        tk.Label(inner, text="INSTALL LOCATION", bg=theme["surface"], fg=theme["text_muted"], font=fonts.eyebrow,
                 anchor="w").pack(fill="x", pady=(0, 6))
        row = tk.Frame(inner, bg=theme["surface"])
        row.pack(fill="x")
        self.path_var = tk.StringVar(value=self.state["target"])
        entry = tk.Entry(row, textvariable=self.path_var, font=fonts.body, bg=theme["surface_2"], fg=theme["text"],
                         insertbackground=theme["text"], relief="flat", bd=0, highlightthickness=1,
                         highlightbackground=theme["border"], highlightcolor=theme["accent"])
        entry.pack(side="left", fill="x", expand=True, ipady=6)
        self.path_var.trace_add("write", lambda *_a: self._set_target(self.path_var.get()))
        browse = Button(row, "Browse", self._browse, self, kind="secondary", height=34, padx=12, radius=8,
                        font=fonts.small_bold, icon="folder")
        browse.pack(side="right", padx=(8, 0))
        self.buttons.append(browse)
        tk.Label(inner, text=f"About {human_bytes(self._payload_size())} on disk. Setup needs administrator permission to write here.",
                 bg=theme["surface"], fg=theme["text_muted"], font=fonts.small, anchor="w").pack(fill="x", pady=(8, 0))

        options_card = tk.Frame(parent, bg=theme["surface"], highlightthickness=1, highlightbackground=theme["border"])
        options_card.pack(fill="x", pady=(0, 12))
        options_inner = tk.Frame(options_card, bg=theme["surface"])
        options_inner.pack(fill="x", padx=18, pady=14)
        tk.Label(options_inner, text="OPTIONS", bg=theme["surface"], fg=theme["text_muted"], font=fonts.eyebrow,
                 anchor="w").pack(fill="x", pady=(0, 6))
        for key, label, value in (
            ("desktop_shortcut", "Create a desktop shortcut", self.state["desktop_shortcut"]),
            ("start_menu_shortcut", "Create a Start menu shortcut", self.state["start_menu_shortcut"]),
            ("startup", "Start Sawtivo when Windows starts", self.state["startup"]),
            ("launch", "Open Sawtivo when setup finishes", self.state["launch"]),
        ):
            row = CheckRow(options_inner, self, label, value, lambda v, k=key: self._set_option(k, v))
            row.frame.pack(fill="x", pady=3)
            self.checks[key] = row

        privacy = tk.Frame(parent, bg=theme["accent_soft"])
        privacy.pack(fill="x")
        tk.Label(privacy, text="Sawtivo never writes audio to disk. Setup only copies program files, legal documents, and a sample knowledge base.",
                 bg=theme["accent_soft"], fg=theme["text_soft"], font=fonts.small, anchor="w", justify="left",
                 wraplength=740, padx=14, pady=12).pack(fill="x")

    def page_finish(self, parent: Any) -> None:
        if self.state["installing"] and not self.state["installed"]:
            self._render_progress()
            return
        theme, fonts = self.theme, self.fonts
        ok = self.state["installed"]
        card = tk.Frame(parent, bg=theme["surface"], highlightthickness=1, highlightbackground=theme["border"])
        card.pack(fill="both", expand=True)
        inner = tk.Frame(card, bg=theme["surface"])
        inner.pack(fill="both", expand=True, padx=22, pady=20)
        mark = tk.Canvas(inner, width=44, height=44, bg=theme["surface"], highlightthickness=0, bd=0)
        mark.pack(anchor="w")
        rounded_rect(mark, 1, 1, 43, 43, 12, fill=theme["success_soft"] if ok else theme["danger_soft"],
                     outline=theme["success_soft"] if ok else theme["danger_soft"])
        draw_icon(mark, "check" if ok else "close", 22, 22, 20,
                  theme["success"] if ok else theme["danger"], 2.0)
        tk.Label(inner, text="Sawtivo is installed" if ok else "Setup did not finish",
                 bg=theme["surface"], fg=theme["text"], font=fonts.display, anchor="w").pack(fill="x", pady=(12, 4))
        detail = (f"Installed to {self.state['target']}. The shortcut is ready, and the uninstaller is in Add or remove programs."
                  if ok else (self.state["error"] or "Check the log for the failing step."))
        tk.Label(inner, text=detail, bg=theme["surface"], fg=theme["text_muted"], font=fonts.body, anchor="w",
                 justify="left", wraplength=740).pack(fill="x")

        if self.state["log"]:
            log_card = tk.Frame(inner, bg=theme["surface_2"])
            log_card.pack(fill="both", expand=True, pady=(16, 0))
            log_text = tk.Text(log_card, height=10, wrap="word", font=fonts.mono, bg=theme["surface_2"],
                               fg=theme["text_soft"], relief="flat", bd=0, highlightthickness=0, padx=12, pady=10)
            log_text.pack(fill="both", expand=True)
            log_text.insert("1.0", "\n".join(self.state["log"]))
            log_text.configure(state="disabled")

        next_steps = tk.Frame(inner, bg=theme["surface"])
        next_steps.pack(fill="x", pady=(16, 0))
        tk.Label(next_steps, text="Add your API key on first launch. Settings, Connection, then Test connection.",
                 bg=theme["surface"], fg=theme["text_soft"], font=fonts.small, anchor="w").pack(fill="x")
        if ok:
            row = tk.Frame(next_steps, bg=theme["surface"])
            row.pack(fill="x", pady=(10, 0))
            folder = Button(row, "Open install folder", self._open_target, self, kind="secondary", height=32,
                            padx=12, radius=8, font=fonts.small_bold, icon="folder")
            folder.pack(side="left")
            self.buttons.append(folder)

    # -- state changes ------------------------------------------------------
    def _windows_ok(self) -> bool:
        try:
            return sys.getwindowsversion().major >= 10
        except Exception:
            return True

    def _windows_detail(self) -> str:
        try:
            version = sys.getwindowsversion()
            return f"Detected build {version.build}"
        except Exception:
            return "Windows"

    def _disk_ok(self) -> bool:
        try:
            return shutil.disk_usage(os.path.splitdrive(os.path.abspath(self.state["target"]))[0] or "C:").free > 80 * 1024 ** 2
        except Exception:
            return True

    def _disk_detail(self) -> str:
        try:
            free = shutil.disk_usage(os.path.splitdrive(os.path.abspath(self.state["target"]))[0] or "C:").free
            return f"{human_bytes(free)} available"
        except Exception:
            return ""

    def _payload_size(self) -> int:
        try:
            return os.path.getsize(self.state["payload_path"]) if self.state["payload_path"] else 80 * 1024 ** 2
        except Exception:
            return 80 * 1024 ** 2

    def _set_consent(self, key: str, value: bool) -> None:
        self.state["consent"][key] = bool(value)
        self._update_accept()

    def _update_accept(self) -> None:
        ready = all(self.state["consent"].get(key) for key in ("privacy", "terms", "legal"))
        try:
            self._accept_button.set_enabled(ready)
            self._accept_button.set_text(
                "I accept these three documents" if ready else "Tick all three documents to continue"
            )
        except Exception:
            pass

    def _set_option(self, key: str, value: bool) -> None:
        self.state[key] = bool(value)

    def _set_target(self, value: str) -> None:
        self.state["target"] = value

    def _browse(self) -> None:
        selected = filedialog.askdirectory(initialdir=os.path.dirname(self.state["target"]) or "C:\\",
                                           title="Choose where Sawtivo is installed")
        if selected:
            selected = os.path.normpath(selected)
            if not selected.lower().endswith(PROJECT_SLUG.lower()):
                selected = os.path.join(selected, PROJECT_SLUG)
            self.state["target"] = selected
            try:
                self.path_var.set(selected)
            except Exception:
                pass

    def _can_install(self) -> bool:
        target = self.state["target"].strip()
        if not target:
            return False
        if not all(self.state["consent"].get(key) for key in ("privacy", "terms", "legal")):
            return False
        if self.state["payload_kind"] == "exe":
            return True
        return bool(find_python())

    # -- navigation ---------------------------------------------------------
    def go(self, page: str) -> None:
        if page == "install" and not all(self.state["consent"].get(key) for key in ("privacy", "terms", "legal")):
            self.state["error"] = "All three documents need a checkmark before setup continues."
            self.build()
            return
        self.state["page"] = page
        self.state["error"] = ""
        self.build()

    def toggle_theme(self) -> None:
        self.state["theme"] = "dark" if self.state["theme"] == "light" else "light"
        self._save_theme()
        self.build()

    # -- install ------------------------------------------------------------
    def start_install(self) -> None:
        if self.state["installing"] or not self._can_install():
            return
        self.state["installing"] = True
        self.state["error"] = ""
        self.state["steps"] = {}
        self.state["log"] = []
        options = {
            "target": self.state["target"],
            "payload_kind": self.state["payload_kind"],
            "payload_path": self.state["payload_path"],
            "consent": dict(self.state["consent"]),
            "desktop_shortcut": self.state["desktop_shortcut"],
            "start_menu_shortcut": self.state["start_menu_shortcut"],
            "startup": self.state["startup"],
            "launch": self.state["launch"],
            "skip_system": self.test_mode,
        }
        self.state["page"] = "finish"
        self.build()
        self._render_progress()
        threading.Thread(target=lambda: install_worker(options, self._emit), name="sawtivo-install", daemon=True).start()

    def _emit(self, kind: str, payload: Any) -> None:
        self.queue.put((kind, payload))

    def _drain(self) -> None:
        while True:
            try:
                kind, payload = self.queue.get_nowait()
            except queue.Empty:
                break
            if kind == "step":
                self.state["steps"][payload["key"]] = payload
                self.state["log"].append(f"[{payload['state']:>7}] {payload['key']}: {payload.get('detail', '')}")
                self._render_progress()
            elif kind == "log":
                self.state["log"].append(f"          {payload}")
                self._render_progress()
            elif kind == "done":
                self.state["installing"] = False
                self.state["installed"] = bool(payload.get("ok"))
                self.state["error"] = "; ".join(payload.get("errors", [])) if not payload.get("ok") else ""
                if payload.get("ok"):
                    self.state["log"].append("[   done] Installation finished")
                self.build()
            if not self.alive:
                return
        if self.alive:
            self.root.after(90, self._drain)

    def _render_progress(self) -> None:
        if self.state["page"] != "finish" or self.state["installed"] or not self.state["installing"]:
            return
        for child in self.body.winfo_children():
            child.destroy()
        theme, fonts = self.theme, self.fonts
        card = tk.Frame(self.body, bg=theme["surface"], highlightthickness=1, highlightbackground=theme["border"])
        card.pack(fill="both", expand=True)
        inner = tk.Frame(card, bg=theme["surface"])
        inner.pack(fill="both", expand=True, padx=22, pady=20)
        tk.Label(inner, text="Installing Sawtivo", bg=theme["surface"], fg=theme["text"],
                 font=fonts.display, anchor="w").pack(fill="x")
        tk.Label(inner, text="Writing program files, legal documents, and the uninstall entry.",
                 bg=theme["surface"], fg=theme["text_muted"], font=fonts.small, anchor="w").pack(fill="x", pady=(3, 12))

        steps = list(self.state["steps"].values())
        total = 8
        completed = len([item for item in steps if item["state"] == "done"])
        progress = tk.Canvas(inner, height=8, bg=theme["surface"], highlightthickness=0, bd=0)
        progress.pack(fill="x", pady=(0, 14))
        width = max(200, self.root.winfo_width() - 110)
        progress.configure(width=width)
        rounded_rect(progress, 0, 1, width, 7, 4, fill=theme["surface_2"], outline=theme["surface_2"])
        filled = int(width * (completed / total)) if total else 0
        if filled > 2:
            rounded_rect(progress, 0, 1, filled, 7, 4, fill=theme["accent"], outline=theme["accent"])

        for item in steps:
            row = tk.Frame(inner, bg=theme["surface"])
            row.pack(fill="x", pady=2)
            color = {"done": theme["success"], "running": theme["accent"], "warn": theme["warn"],
                     "error": theme["danger"]}.get(item["state"], theme["text_muted"])
            dot = tk.Canvas(row, width=10, height=10, bg=theme["surface"], highlightthickness=0, bd=0)
            dot.pack(side="left", padx=(0, 8), pady=(4, 0))
            dot.create_oval(1, 1, 9, 9, outline="", fill=color)
            label = item["key"].replace("_", " ").title()
            tk.Label(row, text=label, bg=theme["surface"], fg=theme["text"], font=fonts.small_bold,
                     anchor="w", width=18).pack(side="left")
            tk.Label(row, text=item.get("detail", ""), bg=theme["surface"], fg=theme["text_muted"],
                     font=fonts.small, anchor="w").pack(side="left")

        if self.state["log"]:
            log_card = tk.Frame(inner, bg=theme["surface_2"])
            log_card.pack(fill="both", expand=True, pady=(14, 0))
            text = tk.Text(log_card, height=8, wrap="word", font=fonts.mono, bg=theme["surface_2"],
                           fg=theme["text_soft"], relief="flat", bd=0, highlightthickness=0, padx=12, pady=10)
            text.pack(fill="both", expand=True)
            text.insert("1.0", "\n".join(self.state["log"][-14:]))
            text.see("end")
            text.configure(state="disabled")

    # -- actions ------------------------------------------------------------
    def launch_app(self) -> None:
        try:
            os.startfile(os.path.join(self.state["target"], EXE_NAME))
        except Exception as error:
            self.state["error"] = f"Could not start the app ({error})"
            self.build()

    def _open_target(self) -> None:
        try:
            os.startfile(self.state["target"])
        except Exception:
            pass

    def close(self) -> None:
        self.alive = False
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> None:
        self.root.mainloop()


# ============================================================================
# Entry point
# ============================================================================

def main(argv: Optional[List[str]] = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if "--version" in arguments:
        print(f"{APP_NAME} Setup {APP_VERSION}")
        return 0
    if "--test-install" in arguments:
        index = arguments.index("--test-install")
        target = arguments[index + 1] if len(arguments) > index + 1 else os.path.join(
            os.environ.get("TEMP") or os.path.expanduser("~"), "SawtivoInstallTest")
        os.environ["SAWTIVO_TEST_DATA"] = os.path.join(target, "_consent")
        return silent_install(target, skip_system=True)
    if "--silent" in arguments:
        if not is_admin():
            started, code = elevate("--silent")
            return 0 if started else code
        index = arguments.index("--silent")
        target = arguments[index + 1] if len(arguments) > index + 1 else DEFAULT_INSTALL_DIR
        return silent_install(target, skip_system=False)

    enable_dpi_awareness()
    if os.name == "nt" and not is_admin():
        started, code = elevate("--elevated")
        if not started:
            native_message(
                "Sawtivo Setup needs administrator permission to install into Program Files.\n\n"
                "Setup will close now. Run it again and choose Yes on the Windows prompt.",
                f"{APP_NAME} Setup",
            )
        return 0 if started else code

    window = InstallerWindow()
    window.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())

