#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Send the Worker and the site files to Cloudflare from this PC.

The Cloudflare token is read from the sealed settings that Studio keeps, so the
token is never typed here and never printed.
"""

from __future__ import annotations

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import deploy  # noqa: E402


def main() -> int:
    settings = deploy.load_settings()
    token = (settings.get("cloudflare_token") or "").strip()
    if not token:
        print("No Cloudflare token in the sealed settings.")
        return 1
    account = (settings.get("cloudflare_account") or "").strip()
    if not account:
        accounts = deploy.list_accounts(token)
        if not accounts:
            print("The token reaches no Cloudflare account.")
            return 1
        account = accounts[0]["id"]
    env = dict(os.environ)
    env["CLOUDFLARE_API_TOKEN"] = token
    env["CLOUDFLARE_ACCOUNT_ID"] = account
    worker = os.path.join(ROOT, "worker")
    result = subprocess.run(
        ["npx", "--yes", "wrangler@latest", "deploy"],
        cwd=worker, env=env, shell=(os.name == "nt"),
    )
    print("wrangler exit:", result.returncode)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
