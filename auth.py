#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Who may open Sawtivo Studio.

One user name and one password. The first launch uses the pair below. The
person who is already signed in can change both from the Studio panel, and the
old password is not asked for, because the panel already proves who it is.

The first pair is the owner email and the setup password. The password is never
kept as text. Only a PBKDF2 hash and a random salt are written, in
%APPDATA%\\SawtivoStudio\\signin.json. The same pair opens the website admin
page.

Coded and developed by Faraz Ahmed Shakeel. Do not claim work that is not yours.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime
from typing import Any, Dict

DEFAULT_USER = "Frazahmed463@gmail.com"
DEFAULT_PASSWORD = "Bigdaddy69@@"
ITERATIONS = 240_000
KEY_BYTES = 32
MIN_USER = 3
MIN_PASSWORD = 6


def signin_path() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "SawtivoStudio", "signin.json")


def _hash(password: str, salt: bytes, iterations: int = ITERATIONS) -> str:
    raw = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, KEY_BYTES)
    return base64.b64encode(raw).decode("ascii")


def load_signin(path: str = "") -> Dict[str, Any]:
    """The saved record, or an empty dict when nobody has changed it yet."""
    try:
        with open(path or signin_path(), "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        return {}
    if not isinstance(data, dict) or not data.get("user") or not data.get("hash"):
        return {}
    return data


def current_user(path: str = "") -> str:
    return str(load_signin(path).get("user") or DEFAULT_USER)


def check_choice(user: str, password: str) -> str:
    """A message for the person, or an empty string when the pair is usable."""
    user = str(user or "").strip()
    password = str(password or "")
    if len(user) < MIN_USER:
        return f"The user name needs at least {MIN_USER} characters."
    if " " in user:
        return "The user name cannot hold a space."
    if len(password) < MIN_PASSWORD:
        return f"The password needs at least {MIN_PASSWORD} characters."
    return ""


def save_signin(user: str, password: str, path: str = "") -> str:
    """Keep a new pair. No old password is needed. Returns the file path."""
    user = str(user or "").strip()
    problem = check_choice(user, password)
    if problem:
        raise ValueError(problem)
    salt = secrets.token_bytes(16)
    record = {
        "user": user,
        "salt": base64.b64encode(salt).decode("ascii"),
        "hash": _hash(password, salt),
        "rounds": ITERATIONS,
        "changed": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    target = path or signin_path()
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    with open(target, "w", encoding="utf-8") as handle:
        json.dump(record, handle, indent=2)
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return target


def verify(user: str, password: str, path: str = "") -> bool:
    """True when this pair opens the panel."""
    record = load_signin(path)
    if not record:
        return (str(user or "").strip() == DEFAULT_USER
                and str(password or "") == DEFAULT_PASSWORD)
    if str(user or "").strip() != str(record.get("user")):
        return False
    try:
        salt = base64.b64decode(str(record.get("salt") or ""))
        rounds = int(record.get("rounds") or ITERATIONS)
    except Exception:
        return False
    if not salt:
        return False
    return hmac.compare_digest(_hash(str(password or ""), salt, rounds), str(record.get("hash")))
