#!/usr/bin/env python3
"""Seal a Cloudflare token in the Studio store and show the zones it can reach.

The token comes from the environment, never from the command line, and it is
never printed. Usage:

    SAWTIVO_CF_TOKEN=... python tools/set_cloudflare.py
    SAWTIVO_CF_TOKEN=... SAWTIVO_CF_ZONE=<id> python tools/set_cloudflare.py

With no zone id, the script only lists the zones so the right one can be picked.
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import deploy


def main() -> int:
    stored = deploy.load_settings()
    token = os.environ.get("SAWTIVO_CF_TOKEN", "").strip() or stored.get("cloudflare_token", "")
    if not token:
        print("No token in SAWTIVO_CF_TOKEN and none saved. Nothing was done.")
        return 1
    try:
        zones = deploy.list_zones(token)
    except deploy.DeployError as error:
        print(f"The token was not accepted: {error}")
        return 1
    print(f"The token works. It can see {len(zones)} zone(s):")
    for zone in zones:
        print(f"  {zone['name']}   {zone['id']}")
    try:
        accounts = deploy.list_accounts(token)
        print(f"It can see {len(accounts)} account(s):")
        for account in accounts:
            print(f"  {account['name']}   {account['id']}")
    except deploy.DeployError as error:
        print(f"Accounts could not be listed: {error}")
    zone = os.environ.get("SAWTIVO_CF_ZONE", "").strip()
    settings = deploy.load_settings()
    settings["cloudflare_token"] = token
    if zone:
        settings["cloudflare_zone"] = zone
    path = deploy.save_settings(settings)
    print(f"Saved sealed at {path}" + (f" with zone {zone}." if zone else " without a zone."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
