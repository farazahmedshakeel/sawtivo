#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Put the two deploy secrets on GitHub, so a push deploys by itself.

The values come from the sealed settings that Studio keeps. Nothing is printed.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import deploy  # noqa: E402

API = "https://api.github.com"


def call(url: str, token: str, payload=None, method: str = "GET"):
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "SawtivoDeploy/1.0",
        "Content-Type": "application/json",
    })
    with urllib.request.urlopen(request, timeout=40) as answer:
        body = answer.read()
    return json.loads(body.decode() or "{}") if body else {}


def seal(public_key_b64: str, value: str) -> str:
    from nacl import encoding, public
    key = public.PublicKey(public_key_b64.encode(), encoding.Base64Encoder())
    sealed = public.SealedBox(key).encrypt(value.encode())
    return base64.b64encode(sealed).decode()


def main() -> int:
    settings = deploy.load_settings()
    token = (settings.get("github_token") or "").strip()
    if not token:
        print("No GitHub token in the sealed settings.")
        return 1
    repo = (settings.get("github_repo") or "farazahmedshakeel/sawtivo").strip()
    cloudflare = (settings.get("cloudflare_token") or "").strip()
    if not cloudflare:
        print("No Cloudflare token in the sealed settings.")
        return 1
    account = (settings.get("cloudflare_account") or "").strip()
    if not account:
        accounts = deploy.list_accounts(cloudflare)
        if not accounts:
            print("The Cloudflare token reaches no account.")
            return 1
        account = accounts[0]["id"]
    key = call(f"{API}/repos/{repo}/actions/secrets/public-key", token)
    for name, value in (("CLOUDFLARE_API_TOKEN", cloudflare), ("CLOUDFLARE_ACCOUNT_ID", account)):
        call(f"{API}/repos/{repo}/actions/secrets/{name}", token, {
            "encrypted_value": seal(key["key"], value),
            "key_id": key["key_id"],
        }, method="PUT")
        print(f"set {name}")
    print(f"done for {repo}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
