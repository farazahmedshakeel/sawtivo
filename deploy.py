#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Publish the Sawtivo website through GitHub and Cloudflare.

Two jobs, both from this computer:

    GitHub      commit the files in website/ to a repository
    Cloudflare  clear the cache for the zone that serves the site

Cloudflare Pages builds the site from the repository, so a commit is the
deploy. The tokens never leave this machine except in the requests below, and
they are sealed with the Windows Data Protection API in
%APPDATA%\\SawtivoStudio\\deploy.json.

Standard library only, so Studio can use it without extra installs.

Coded and developed by Faraz Ahmed Shakeel. Do not claim work that is not yours.
"""

from __future__ import annotations

import base64
import ctypes
import http.cookiejar
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

GITHUB_API = "https://api.github.com"
CLOUDFLARE_API = "https://api.cloudflare.com/client/v4"
USER_AGENT = "SawtivoStudio/1.0"
SECRET_KEYS = ("github_token", "cloudflare_token")
SETTING_KEYS = ("github_repo", "github_branch", "site_path", "site_url",
                "cloudflare_zone") + SECRET_KEYS
TEXT_SUFFIXES = {".html", ".css", ".js", ".json", ".svg", ".txt", ".xml", ".webmanifest", ""}


class DeployError(Exception):
    """A message a person can read, with no token inside it."""


# ---------------------------------------------------------------------------
# Settings, with the two tokens sealed by Windows
# ---------------------------------------------------------------------------

def studio_data_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "SawtivoStudio")


def settings_path() -> str:
    return os.path.join(studio_data_dir(), "deploy.json")


class _Seal:
    """Small wrapper around CryptProtectData, bound to the Windows account."""

    _ENTROPY = b"SawtivoStudio.deploy.v1"

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_ulong), ("pbData", ctypes.POINTER(ctypes.c_char))]

    @classmethod
    def _blob(cls, data: bytes):
        buffer = ctypes.create_string_buffer(data, len(data))
        return cls._Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))

    @classmethod
    def protect(cls, text: str) -> str:
        if not text:
            return ""
        if os.name != "nt":
            raise DeployError("Saving a token needs Windows. Nothing was written.")
        crypt32 = ctypes.windll.crypt32
        data_in = cls._blob(text.encode("utf-8"))
        entropy = cls._blob(cls._ENTROPY)
        data_out = cls._Blob()
        ok = crypt32.CryptProtectData(ctypes.byref(data_in), "SawtivoStudio",
                                      ctypes.byref(entropy), None, None, 0x41,
                                      ctypes.byref(data_out))
        if not ok:
            raise DeployError("Windows refused to seal the token. Nothing was written.")
        try:
            raw = ctypes.string_at(data_out.pbData, data_out.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(data_out.pbData)
        return "dpapi:" + base64.b64encode(raw).decode("ascii")

    @classmethod
    def unprotect(cls, token: str) -> str:
        if not token:
            return ""
        if not token.startswith("dpapi:"):
            return ""
        if os.name != "nt":
            return ""
        crypt32 = ctypes.windll.crypt32
        try:
            raw = base64.b64decode(token[6:])
        except Exception:
            return ""
        data_in = cls._blob(raw)
        entropy = cls._blob(cls._ENTROPY)
        data_out = cls._Blob()
        ok = crypt32.CryptUnprotectData(ctypes.byref(data_in), None, ctypes.byref(entropy),
                                        None, None, 0x41, ctypes.byref(data_out))
        if not ok:
            return ""
        try:
            return ctypes.string_at(data_out.pbData, data_out.cbData).decode("utf-8", "replace")
        finally:
            ctypes.windll.kernel32.LocalFree(data_out.pbData)


def load_settings(path: Optional[str] = None) -> Dict[str, str]:
    """Read the saved details, with the tokens opened for this Windows user."""
    try:
        with open(path or settings_path(), "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    values = {key: "" for key in SETTING_KEYS}
    values.update({key: str(value) for key, value in data.items() if isinstance(value, str)})
    for key in SECRET_KEYS:
        values[key] = _Seal.unprotect(values.get(key, ""))
    return values


def save_settings(values: Dict[str, str], path: Optional[str] = None) -> str:
    """Write the details back, sealing the tokens before they touch the disk."""
    stored: Dict[str, str] = {}
    for key, value in values.items():
        text = "" if value is None else str(value)
        if key in SECRET_KEYS:
            stored[key] = _Seal.protect(text) if text else ""
        else:
            stored[key] = text
    target = path or settings_path()
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    with open(target, "w", encoding="utf-8") as handle:
        json.dump(stored, handle, indent=2)
    return target


CONNECTION_PREFIX = "sawtivo1:"


def connection_code(values: Dict[str, str]) -> str:
    """One string that carries the whole connection to the other side.

    Studio copies it and the browser admin page pastes it, or the other way
    round, so both always hold the same repository, address and tokens.
    """
    payload = {key: str(values.get(key, "") or "") for key in SETTING_KEYS}
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return CONNECTION_PREFIX + base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def read_connection(text: str) -> Dict[str, str]:
    """Read a code made by connection_code, and refuse anything else."""
    value = "".join(str(text or "").split())
    if not value.startswith(CONNECTION_PREFIX):
        raise DeployError("That is not a Sawtivo connection code. Copy the whole line.")
    body = value[len(CONNECTION_PREFIX):]
    body += "=" * (-len(body) % 4)
    try:
        raw = base64.urlsafe_b64decode(body.encode("ascii")).decode("utf-8")
        data = json.loads(raw)
    except Exception:
        raise DeployError("That connection code is damaged. Copy it again.")
    if not isinstance(data, dict):
        raise DeployError("That connection code is damaged. Copy it again.")
    return {key: str(data.get(key, "") or "") for key in SETTING_KEYS}


# ---------------------------------------------------------------------------
# GitHub
# ---------------------------------------------------------------------------

def parse_repo(text: str) -> Tuple[str, str]:
    """'https://github.com/owner/name' or 'owner/name' -> ('owner', 'name')."""
    value = str(text or "").strip()
    if not value:
        raise DeployError("Add the GitHub repository first, like owner/name.")
    if value.startswith("git@"):
        value = value.split(":", 1)[-1]
    elif "://" in value:
        parts = urllib.parse.urlparse(value)
        value = parts.path
    value = value.strip("/")
    if value.endswith(".git"):
        value = value[:-4]
    pieces = [piece for piece in value.split("/") if piece]
    if len(pieces) < 2:
        raise DeployError("That does not look like owner/name. Example: faraz/sawtivo-site")
    return pieces[0], pieces[1]


def _request(method: str, url: str, token: str, payload: Optional[Any] = None,
             extra_headers: Optional[Dict[str, str]] = None, timeout: int = 40) -> Any:
    """One JSON request. Never puts the token in an error message."""
    body = None
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if extra_headers:
        headers.update(extra_headers)
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        detail = ""
        try:
            parsed = json.loads(error.read().decode("utf-8", "replace"))
            if isinstance(parsed, dict):
                detail = str(parsed.get("message") or "")
                errors = parsed.get("errors")
                if not detail and isinstance(errors, list) and errors:
                    detail = "; ".join(str(item.get("message", item)) for item in errors
                                       if isinstance(item, dict)) or str(errors[0])
                if not detail and not errors:
                    result = parsed.get("result")
                    if isinstance(result, dict):
                        detail = str(result.get("error") or "")
        except Exception:
            detail = ""
        hint = ""
        if error.code in (401, 403):
            hint = " Check that the token is still valid and has the rights this task needs."
        elif error.code == 404:
            hint = " Check the owner, the repository name and the branch."
        elif error.code == 409:
            hint = " The file changed in the repository. Press the button again."
        raise DeployError(f"{method} {url.split('?')[0]} returned {error.code}. {detail}{hint}".strip())
    except urllib.error.URLError as error:
        raise DeployError(f"Could not reach the network. {error.reason}")
    except Exception as error:
        raise DeployError(f"The request failed. {type(error).__name__}: {error}")
    if not raw:
        return {}
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return {}


def _github_headers() -> Dict[str, str]:
    return {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}


def github_file(settings: Dict[str, str], path: str, branch: str) -> Optional[Dict[str, Any]]:
    """The file as GitHub has it now, or None when it does not exist yet."""
    owner, repo = parse_repo(settings.get("github_repo", ""))
    quoted = urllib.parse.quote(path.strip("/"), safe="/")
    url = f"{GITHUB_API}/repos/{owner}/{repo}/contents/{quoted}"
    if branch:
        url += "?ref=" + urllib.parse.quote(branch)
    try:
        data = _request("GET", url, settings.get("github_token", ""), None, _github_headers())
    except DeployError as error:
        if "returned 404" in str(error):
            return None
        raise
    return data if isinstance(data, dict) else None


def put_github_file(settings: Dict[str, str], path: str, content: bytes, message: str) -> str:
    """Create or update one file in the repository. Returns the page address."""
    owner, repo = parse_repo(settings.get("github_repo", ""))
    branch = settings.get("github_branch", "") or "main"
    relative = path.strip("/")
    existing = github_file(settings, relative, branch)
    payload: Dict[str, Any] = {
        "message": message,
        "content": base64.b64encode(content).decode("ascii"),
        "branch": branch,
    }
    if existing and existing.get("sha"):
        payload["sha"] = existing["sha"]
    url = f"{GITHUB_API}/repos/{owner}/{repo}/contents/{urllib.parse.quote(relative, safe='/')}"
    data = _request("PUT", url, settings.get("github_token", ""), payload, _github_headers())
    commit = data.get("commit") if isinstance(data, dict) else None
    if isinstance(commit, dict) and commit.get("html_url"):
        return str(commit["html_url"])
    return f"https://github.com/{owner}/{repo}/commits/{branch}"


def site_files(folder: str) -> List[str]:
    """Every file that belongs on the website, relative and with / separators."""
    found: List[str] = []
    for root, folders, files in os.walk(folder):
        folders[:] = sorted(name for name in folders if not name.startswith("."))
        for name in sorted(files):
            if name.startswith("."):
                continue
            relative = os.path.relpath(os.path.join(root, name), folder).replace("\\", "/")
            if relative.lower() == "readme.md":
                continue
            found.append(relative)
    return found


def publish_website(settings: Dict[str, str], folder: str, message: str = "",
                    files: Optional[List[str]] = None) -> List[str]:
    """Commit every file in ``folder`` to the repository, one commit each.

    Cloudflare Pages watches the branch, so the last commit is the deploy.
    Returns the list of paths that were sent.
    """
    if not settings.get("github_token"):
        raise DeployError("Add a GitHub token on this page first.")
    repo = parse_repo(settings.get("github_repo", ""))
    prefix = (settings.get("site_path") or "").strip("/")
    if not os.path.isdir(folder):
        raise DeployError(f"The website folder was not found at {folder}.")
    targets = files if files is not None else site_files(folder)
    if not targets:
        raise DeployError("The website folder has no files to send.")
    sent: List[str] = []
    for relative in targets:
        source = os.path.join(folder, relative.replace("/", os.sep))
        if not os.path.isfile(source):
            continue
        with open(source, "rb") as handle:
            content = handle.read()
        path = f"{prefix}/{relative}" if prefix else relative
        note = message or f"Update {relative}"
        put_github_file(settings, path, content, f"{note} ({time.strftime('%H:%M')})")
        sent.append(path)
    if not sent:
        raise DeployError("None of the website files could be read.")
    return sent


# ---------------------------------------------------------------------------
# Cloudflare
# ---------------------------------------------------------------------------

def cloudflare_result(token: str, method: str, path: str, payload: Optional[Any] = None) -> Any:
    """One Cloudflare call, with the success flag checked."""
    data = _request(method, f"{CLOUDFLARE_API}{path}", token, payload)
    if not isinstance(data, dict) or data.get("success") is False:
        errors = data.get("errors") if isinstance(data, dict) else None
        detail = errors[0].get("message") if isinstance(errors, list) and errors else ""
        raise DeployError(f"Cloudflare refused the request. {detail}".strip())
    return data.get("result")


def list_zones(token: str) -> List[Dict[str, str]]:
    """The zones the token can reach, so the right id can be picked."""
    if not token:
        raise DeployError("Add a Cloudflare API token first.")
    result = cloudflare_result(token, "GET", "/zones?per_page=50")
    zones: List[Dict[str, str]] = []
    if isinstance(result, list):
        for zone in result:
            if isinstance(zone, dict) and zone.get("id"):
                zones.append({"id": str(zone["id"]), "name": str(zone.get("name", ""))})
    return zones


def list_accounts(token: str) -> List[Dict[str, str]]:
    """The Cloudflare accounts behind the token."""
    if not token:
        raise DeployError("Add a Cloudflare API token first.")
    result = cloudflare_result(token, "GET", "/accounts?per_page=50")
    accounts: List[Dict[str, str]] = []
    if isinstance(result, list):
        for account in result:
            if isinstance(account, dict) and account.get("id"):
                accounts.append({"id": str(account["id"]), "name": str(account.get("name", ""))})
    return accounts


def purge_cloudflare(settings: Dict[str, str], urls: Optional[List[str]] = None) -> str:
    """Clear the cache so the new deploy shows up at once."""
    token = settings.get("cloudflare_token", "")
    zone = (settings.get("cloudflare_zone", "") or "").strip()
    if not token:
        raise DeployError("Add a Cloudflare API token on this page first.")
    if not zone:
        raise DeployError("Add the Cloudflare zone id on this page first.")
    payload: Dict[str, Any] = {"purge_everything": True}
    if urls:
        payload = {"files": [url for url in urls if url]}
    url = f"{CLOUDFLARE_API}/zones/{urllib.parse.quote(zone)}/purge_cache"
    data = _request("POST", url, token, payload)
    if isinstance(data, dict) and data.get("success") is False:
        raise DeployError("Cloudflare refused the cache clear. Check the zone id and the token rights.")
    return "Cache cleared" if not urls else f"Cache cleared for {len(urls)} address(es)"


def fetch_live_content(settings: Dict[str, str]) -> Dict[str, Any]:
    """Read content.json from the live site, so Studio edits what is online."""
    base = (settings.get("site_url") or "").strip()
    if not base:
        raise DeployError("Add the address of the live site first.")
    url = base.rstrip("/") + "/content.json?v=" + str(int(time.time()))
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        raise DeployError(f"The site answered {error.code}. Check the address and that the page is online.")
    except urllib.error.URLError as error:
        raise DeployError(f"Could not reach the site. {error.reason}")
    except Exception as error:
        raise DeployError(f"Could not reach the site. {type(error).__name__}: {error}")
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        raise DeployError("That address did not return the site file. Check the address.")
    if not isinstance(data, dict):
        raise DeployError("That address did not return the site file. Check the address.")
    return data


class AdminSession:
    """Talk to the live admin page with the same pair that opens Studio.

    The site hands back a signed cookie, so the password is used once and is
    never written to disk. One session lives as long as the Studio window.
    """

    def __init__(self, base: str):
        address = str(base or "").strip()
        if not address:
            raise DeployError("Add the address of the live site first.")
        self.base = address.rstrip("/")
        self.user = ""
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, path: str, method: str = "GET",
             payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """One call. Any refusal becomes a DeployError with the site's own words."""
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            self.base + path, data=body, method=method,
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
        try:
            with self.opener.open(request, timeout=30) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            message = ""
            try:
                message = str(json.loads(error.read().decode("utf-8", "replace")).get("error") or "")
            except Exception:
                message = ""
            raise DeployError(message or f"The admin page answered {error.code}.")
        except Exception as error:
            raise DeployError(f"Could not reach the admin page. {error}")
        try:
            data = json.loads(raw.decode("utf-8", "replace"))
        except Exception:
            raise DeployError("The admin page did not answer with the expected data.")
        if not isinstance(data, dict):
            raise DeployError("The admin page did not answer with the expected data.")
        if data.get("ok") is False:
            raise DeployError(str(data.get("error") or "The admin page refused the request."))
        return data

    def login(self, user: str, password: str) -> str:
        data = self.call("/api/admin/login", "POST", {"user": user, "password": password})
        self.user = str(data.get("user") or user)
        return self.user

    def logout(self) -> None:
        try:
            self.call("/api/admin/logout", "POST", {})
        finally:
            self.user = ""
            self.jar.clear()

    def status(self) -> Dict[str, Any]:
        return self.call("/api/admin/status")

    def read_content(self) -> str:
        return str(self.call("/api/admin/content").get("content") or "")

    def save_content(self, text: str, message: str = "Update the site words") -> str:
        data = self.call("/api/admin/content", "PUT", {"content": text, "message": message})
        return str(data.get("message") or "Saved.")


def check_github(settings: Dict[str, str]) -> str:
    """Read the repository back so the owner sees the real name and branch."""
    owner, repo = parse_repo(settings.get("github_repo", ""))
    data = _request("GET", f"{GITHUB_API}/repos/{owner}/{repo}", settings.get("github_token", ""),
                    None, _github_headers())
    if not isinstance(data, dict) or not data.get("full_name"):
        raise DeployError("GitHub did not describe the repository. Check the token rights.")
    branch = settings.get("github_branch") or data.get("default_branch") or "main"
    return f"{data['full_name']} on {branch}"


# ---------------------------------------------------------------------------
# The build files people download
# ---------------------------------------------------------------------------
# The app, its installer and Studio live on one GitHub release, so every file
# has a fixed address that works from any computer. Cloudflare serves the site;
# GitHub serves the files. GitHub allows 2 GB for one file, so the setup fits
# with room to spare, and a Worker request never has to carry it.

RELEASE_TAG = "app"
RELEASE_NAME = "Sawtivo for Windows"
PUBLIC_ASSET = "SawtivoSetup.exe"


def _gh_url(settings: Dict[str, str], path: str) -> str:
    owner, repo = parse_repo(settings.get("github_repo", ""))
    return f"{GITHUB_API}/repos/{owner}/{repo}{path}"


def release_assets(settings: Dict[str, str], tag: str = RELEASE_TAG) -> List[Dict[str, Any]]:
    """The files on the release, newest first. An empty list when there is none."""
    if not settings.get("github_token"):
        raise DeployError("Add a GitHub token first, so the files can be read.")
    try:
        data = _request("GET", _gh_url(settings, f"/releases/tags/{urllib.parse.quote(tag)}"),
                        settings["github_token"], None, _github_headers())
    except DeployError as error:
        if "returned 404" in str(error):
            return []
        raise
    assets = data.get("assets") if isinstance(data, dict) else None
    found: List[Dict[str, Any]] = []
    for asset in assets or []:
        if not isinstance(asset, dict) or not asset.get("name"):
            continue
        found.append({
            "name": str(asset["name"]),
            "size": int(asset.get("size") or 0),
            "updated": str(asset.get("updated_at") or ""),
            "id": int(asset.get("id") or 0),
            "download": str(asset.get("browser_download_url") or ""),
        })
    found.sort(key=lambda item: item["name"].lower())
    return found


def ensure_release(settings: Dict[str, str], tag: str = RELEASE_TAG) -> Dict[str, Any]:
    """Make the release if it is not there, and return it."""
    if not settings.get("github_token"):
        raise DeployError("Add a GitHub token first, so the files can be sent.")
    url = _gh_url(settings, f"/releases/tags/{urllib.parse.quote(tag)}")
    try:
        data = _request("GET", url, settings["github_token"], None, _github_headers())
        if isinstance(data, dict) and data.get("id"):
            return data
    except DeployError as error:
        if "returned 404" not in str(error):
            raise
    payload = {
        "tag_name": tag,
        "name": RELEASE_NAME,
        "body": "The Sawtivo setup, the app on its own and Sawtivo Studio.",
        "draft": False,
        "prerelease": False,
        "make_latest": "true",
    }
    data = _request("POST", _gh_url(settings, "/releases"), settings["github_token"],
                    payload, _github_headers())
    if not isinstance(data, dict) or not data.get("id"):
        raise DeployError("GitHub did not make the release. Check the token rights.")
    return data


def _send_bytes(settings: Dict[str, str], url: str, blob: bytes) -> Dict[str, Any]:
    """One binary upload, with the token kept out of every message."""
    headers = {
        "Authorization": "Bearer " + settings.get("github_token", ""),
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": USER_AGENT,
        "Content-Type": "application/octet-stream",
        "Content-Length": str(len(blob)),
    }
    request = urllib.request.Request(url, data=blob, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        detail = ""
        try:
            parsed = json.loads(error.read().decode("utf-8", "replace"))
            if isinstance(parsed, dict):
                detail = str(parsed.get("message") or "")
        except Exception:
            detail = ""
        raise DeployError(f"GitHub refused the file. {error.code}. {detail}".strip())
    except urllib.error.URLError as error:
        raise DeployError(f"Could not reach GitHub. {error.reason}")
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def upload_release_file(settings: Dict[str, str], path: str, name: str = "",
                        tag: str = RELEASE_TAG, keep_old: bool = False,
                        report=None) -> Dict[str, Any]:
    """Put one file on the release, replacing the file with the same name.

    ``report`` is called with a short line before each step, so a window can
    show progress on a slow upload.
    """
    if not os.path.isfile(path):
        raise DeployError(f"There is no file at {path}.")
    asset = (name or os.path.basename(path)).strip().replace("/", "-")
    if not asset:
        raise DeployError("The file needs a name.")
    release = ensure_release(settings, tag)
    if report:
        report(f"Checking {asset}")
    for existing in release_assets(settings, tag):
        if existing["name"].lower() == asset.lower() and not keep_old:
            if report:
                report(f"Replacing the old {asset}")
            _request("DELETE", _gh_url(settings, f"/releases/assets/{existing['id']}"),
                     settings["github_token"], None, _github_headers())
    with open(path, "rb") as handle:
        blob = handle.read()
    if report:
        report(f"Sending {asset}, {len(blob) / (1024 * 1024):.1f} MB")
    url = ("https://uploads.github.com/repos/{owner}/{repo}/releases/{id}/assets?name={name}"
           ).format(owner=parse_repo(settings.get("github_repo", ""))[0],
                    repo=parse_repo(settings.get("github_repo", ""))[1],
                    id=release["id"], name=urllib.parse.quote(asset))
    data = _send_bytes(settings, url, blob)
    if not data.get("name"):
        raise DeployError(f"GitHub did not keep {asset}. Try again.")
    if report:
        report(f"{asset} is on the site")
    return {"name": str(data["name"]), "size": int(data.get("size") or len(blob)),
            "download": str(data.get("browser_download_url") or "")}


def release_download_url(settings: Dict[str, str], name: str = "") -> str:
    """The one address that always serves the newest file with that name."""
    owner, repo = parse_repo(settings.get("github_repo", ""))
    base = f"https://github.com/{owner}/{repo}/releases/latest/download"
    if not name:
        return f"https://github.com/{owner}/{repo}/releases/latest"
    return f"{base}/{urllib.parse.quote(name)}"


def download_release_file(settings: Dict[str, str], name: str, folder: str,
                          report=None) -> str:
    """Save a copy of one download on this PC. Returns the file path."""
    target = os.path.join(folder, os.path.basename(name))
    os.makedirs(folder, exist_ok=True)
    url = release_download_url(settings, name)
    if report:
        report(f"Taking a copy of {name}")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=300) as response, open(target, "wb") as handle:
            shutil_copy(response, handle)
    except urllib.error.HTTPError as error:
        raise DeployError(f"The download answered {error.code}. Send the files first.")
    except urllib.error.URLError as error:
        raise DeployError(f"Could not reach the download. {error.reason}")
    if os.path.getsize(target) == 0:
        raise DeployError("The download was empty. Try again.")
    if report:
        report(f"Saved {target}")
    return target


def shutil_copy(source, target) -> None:
    """Copy a download in blocks, so a big file needs little memory."""
    while True:
        block = source.read(1024 * 256)
        if not block:
            break
        target.write(block)


def check_download(settings: Dict[str, str], name: str) -> str:
    """Ask the download address what it would send, without taking the file."""
    url = release_download_url(settings, name)
    request = urllib.request.Request(url, method="GET", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=40) as response:
            size = int(response.headers.get("Content-Length") or 0)
    except urllib.error.HTTPError as error:
        raise DeployError(f"The download address answered {error.code}. Send the files first.")
    except urllib.error.URLError as error:
        raise DeployError(f"Could not reach the download address. {error.reason}")
    return f"The download answers. {name}, {size / (1024 * 1024):.1f} MB"
