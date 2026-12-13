#!/usr/bin/env python3
"""Check the whole save path: sign in, save a word, read the live file, put it back."""

import http.cookiejar
import json
import urllib.request

BASE = "https://sawtivo.obiz.workers.dev"
JAR = http.cookiejar.CookieJar()
OPEN = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(JAR))


def call(path, data=None, method=None):
    body = json.dumps(data).encode("utf-8") if data is not None else None
    request = urllib.request.Request(
        BASE + path, data=body, method=method or ("POST" if data is not None else "GET"),
        headers={"Content-Type": "application/json", "User-Agent": "SawtivoCheck/1.0"})
    with OPEN.open(request, timeout=60) as response:
        return json.loads(response.read())


def live():
    request = urllib.request.Request(BASE + "/content.json",
                                     headers={"User-Agent": "SawtivoCheck/1.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read())


print("login:", call("/api/admin/login", {"user": "Frazahmed463@gmail.com", "password": "Bigdaddy69@@"}))
print("status:", call("/api/admin/status"))
loaded = call("/api/admin/content")
print("source:", loaded["source"])

data = json.loads(loaded["content"])
original = data["hero"]["eyebrow"]
data["hero"]["eyebrow"] = "Windows 10 and 11 PCs"
print("save:", call("/api/admin/content",
                    {"content": json.dumps(data, indent=2) + "\n", "message": "Check the save path"},
                    method="PUT"))
print("live eyebrow:", live()["hero"]["eyebrow"])

data["hero"]["eyebrow"] = original
print("put back:", call("/api/admin/content",
                        {"content": json.dumps(data, indent=2) + "\n", "message": "Put the small line back"},
                        method="PUT"))
print("live eyebrow now:", live()["hero"]["eyebrow"])
