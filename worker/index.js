/* Sawtivo Worker
   Serves the static site from the assets binding and answers the admin API.
   The admin page signs in with an email and a password. The GitHub token and
   the Cloudflare token stay here as Worker secrets, so nobody pastes them into
   a browser.

   CODED AND DEVELOPED BY Faraz Ahmed Shakeel. Do not claim work that is not yours. */

const SECURITY_HEADERS = {
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "X-Frame-Options": "DENY",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=()"
};

const COOKIE_NAME = "sv_admin";
const SESSION_SECONDS = 12 * 60 * 60;
const DEFAULT_USER = "Frazahmed463@gmail.com";
const DEFAULT_PASSWORD = "Bigdaddy69@@";
// Cloudflare Web Crypto refuses a PBKDF2 count above 100000.
const ROUNDS = 100000;

function json(body, status = 200, extra = {}) {
  return new Response(JSON.stringify(body, null, 2), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      ...SECURITY_HEADERS,
      ...extra
    }
  });
}

function bytesToB64(bytes) {
  let text = "";
  for (const byte of bytes) text += String.fromCharCode(byte);
  return btoa(text);
}

function b64ToBytes(value) {
  const raw = atob(String(value || "").replace(/\s/g, ""));
  const out = new Uint8Array(raw.length);
  for (let index = 0; index < raw.length; index += 1) out[index] = raw.charCodeAt(index);
  return out;
}

function b64url(bytes) {
  return bytesToB64(bytes).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function textToB64(text) {
  return bytesToB64(new TextEncoder().encode(text));
}

function b64ToText(value) {
  return new TextDecoder().decode(b64ToBytes(value));
}

async function sig(env, text) {
  const key = await crypto.subtle.importKey(
    "raw", new TextEncoder().encode(env.SESSION_KEY || "sawtivo-session"),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"]
  );
  return b64url(new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(text))));
}

async function newSession(env) {
  const expiry = String(Math.floor(Date.now() / 1000) + SESSION_SECONDS);
  return `${expiry}.${await sig(env, "admin:" + expiry)}`;
}

function cookieOf(request, name) {
  const header = request.headers.get("Cookie") || "";
  for (const part of header.split(";")) {
    const pieces = part.trim().split("=");
    if (pieces[0] === name) return pieces.slice(1).join("=");
  }
  return "";
}

async function signedIn(request, env) {
  const token = cookieOf(request, COOKIE_NAME);
  const [expiry, signature] = token.split(".");
  if (!expiry || !signature) return false;
  if (Number(expiry) < Math.floor(Date.now() / 1000)) return false;
  return (await sig(env, "admin:" + expiry)) === signature;
}

async function hashPassword(password, saltB64, rounds = ROUNDS) {
  const key = await crypto.subtle.importKey(
    "raw", new TextEncoder().encode(password), "PBKDF2", false, ["deriveBits"]
  );
  const bits = await crypto.subtle.deriveBits(
    { name: "PBKDF2", salt: b64ToBytes(saltB64), iterations: rounds, hash: "SHA-256" },
    key, 256
  );
  return bytesToB64(new Uint8Array(bits));
}

async function readSignin(env) {
  if (!env.SIGNIN) return null;
  const raw = await env.SIGNIN.get("signin");
  if (!raw) return null;
  try {
    const data = JSON.parse(raw);
    return data && data.user && data.hash ? data : null;
  } catch (error) {
    return null;
  }
}

async function writeSignin(env, user, password) {
  if (!env.SIGNIN) throw new Error("The sign in store is not set up yet.");
  const salt = bytesToB64(crypto.getRandomValues(new Uint8Array(16)));
  const record = {
    user,
    salt,
    hash: await hashPassword(password, salt),
    rounds: ROUNDS,
    changed: new Date().toISOString()
  };
  await env.SIGNIN.put("signin", JSON.stringify(record));
  return record;
}

async function checkSignin(env, user, password) {
  const record = await readSignin(env);
  if (!record) {
    const knownUser = env.ADMIN_USER || DEFAULT_USER;
    const knownPassword = env.ADMIN_PASSWORD || DEFAULT_PASSWORD;
    if (user === knownUser && password === knownPassword) {
      try {
        await writeSignin(env, user, password);
      } catch (error) { /* the store is optional on the first run */ }
      return { ok: true, user };
    }
    return { ok: false };
  }
  if (user !== record.user) return { ok: false };
  const hash = await hashPassword(password, record.salt, record.rounds || ROUNDS);
  return { ok: hash === record.hash, user: record.user };
}

function repoParts(env) {
  const value = String(env.GITHUB_REPO || "")
    .trim()
    .replace(/^https:\/\/github\.com\//i, "")
    .replace(/\.git$/i, "")
    .replace(/\/+$/, "");
  const pieces = value.split("/").filter(Boolean);
  return { owner: pieces[0] || "", name: pieces[1] || "", full: value };
}

function ghHeaders(env) {
  return {
    "Authorization": "Bearer " + (env.GITHUB_TOKEN || ""),
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "SawtivoWorker/1.0",
    "Content-Type": "application/json"
  };
}

async function ghRead(env, relative) {
  const { owner, name } = repoParts(env);
  const branch = env.GITHUB_BRANCH || "main";
  const url = `https://api.github.com/repos/${owner}/${name}/contents/${relative}?ref=${encodeURIComponent(branch)}`;
  const response = await fetch(url, { headers: ghHeaders(env) });
  if (response.status === 404) return null;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error((data && data.message) || `GitHub returned ${response.status}`);
  }
  return data;
}

async function ghWrite(env, relative, text, message) {
  const { owner, name } = repoParts(env);
  const branch = env.GITHUB_BRANCH || "main";
  const existing = await ghRead(env, relative);
  const body = { message, content: textToB64(text), branch };
  if (existing && existing.sha) body.sha = existing.sha;
  const url = `https://api.github.com/repos/${owner}/${name}/contents/${relative}`;
  const response = await fetch(url, {
    method: "PUT",
    headers: ghHeaders(env),
    body: JSON.stringify(body)
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error((data && data.message) || `GitHub returned ${response.status}`);
  }
  return data;
}

async function readContent(env) {
  const response = await env.ASSETS.fetch(new Request("https://assets.local/content.json"));
  if (!response.ok) throw new Error("content.json is not in the site files");
  return response.json();
}

/* The words in the repository are the newest words. A save from the admin page
   lands there, so the site reads them from GitHub for a minute before asking again. */
let contentCache = { at: 0, text: "" };

async function liveContent(env) {
  if (!env.GITHUB_TOKEN) return "";
  const now = Date.now();
  if (contentCache.text && now - contentCache.at < 60000) return contentCache.text;
  const file = await ghRead(env, `${env.SITE_PATH || "website"}/content.json`);
  if (!file || !file.content) return "";
  const text = b64ToText(file.content);
  JSON.parse(text);
  contentCache = { at: now, text };
  return text;
}

async function purgeCache(env) {
  if (!env.CLOUDFLARE_TOKEN) return "The Cloudflare token is not set on the Worker. Nothing was sent.";
  if (!env.CLOUDFLARE_ZONE) return "There is no domain on Cloudflare yet. The cache clear is not needed.";
  const response = await fetch(
    `https://api.cloudflare.com/client/v4/zones/${encodeURIComponent(env.CLOUDFLARE_ZONE)}/purge_cache`,
    {
      method: "POST",
      headers: {
        "Authorization": "Bearer " + env.CLOUDFLARE_TOKEN,
        "Content-Type": "application/json"
      },
      body: JSON.stringify({ purge_everything: true })
    }
  );
  const data = await response.json().catch(() => null);
  if (!response.ok || !data || data.success === false) {
    const why = data && data.errors && data.errors.length ? data.errors[0].message : `Cloudflare returned ${response.status}`;
    throw new Error(why);
  }
  return "The cache is clear. Load the site in a new tab.";
}

async function adminRoute(request, env, url) {
  const path = url.pathname;

  if (path === "/api/admin/session") {
    return json({
      signedIn: await signedIn(request, env),
      user: (await readSignin(env) || {}).user || env.ADMIN_USER || DEFAULT_USER
    });
  }

  if (path === "/api/admin/login" && request.method === "POST") {
    const body = await request.json().catch(() => ({}));
    const user = String(body.user || "").trim();
    const password = String(body.password || "");
    if (!user || !password) return json({ ok: false, error: "Type the email and the password." }, 400);
    const result = await checkSignin(env, user, password);
    if (!result.ok) return json({ ok: false, error: "That email and password do not match." }, 401);
    const token = await newSession(env);
    return json({ ok: true, user: result.user }, 200, {
      "Set-Cookie": `${COOKIE_NAME}=${token}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=${SESSION_SECONDS}`
    });
  }

  if (path === "/api/admin/logout" && request.method === "POST") {
    return json({ ok: true }, 200, {
      "Set-Cookie": `${COOKIE_NAME}=; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=0`
    });
  }

  if (!(await signedIn(request, env))) {
    return json({ ok: false, error: "Sign in first." }, 401);
  }

  if (path === "/api/admin/status") {
    const { full } = repoParts(env);
    let version = "";
    try {
      version = String(((await readContent(env)).release || {}).version || "");
    } catch (error) { /* the site still answers */ }
    return json({
      ok: true,
      repo: full,
      branch: env.GITHUB_BRANCH || "main",
      folder: env.SITE_PATH || "website",
      githubReady: Boolean(env.GITHUB_TOKEN && full.indexOf("/") > 0),
      cacheReady: Boolean(env.CLOUDFLARE_TOKEN && env.CLOUDFLARE_ZONE),
      version
    });
  }

  /* The build files sit on one GitHub release, so a big setup never goes
     through the Worker. This route only lists them, with the address of each. */
  if (path === "/api/admin/files") {
    const { owner, name, full } = repoParts(env);
    if (!env.GITHUB_TOKEN || !full) {
      return json({ ok: false, error: "The Worker has no GitHub token yet, so the file list cannot be read." }, 503);
    }
    const response = await fetch(
      `https://api.github.com/repos/${owner}/${name}/releases/tags/app`,
      { headers: ghHeaders(env) }
    );
    if (response.status === 404) {
      return json({ ok: true, release: "", files: [], note: "No build files are on the release yet." });
    }
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      const why = (data && data.message) || `GitHub returned ${response.status}`;
      return json({ ok: false, error: why }, 502);
    }
    const files = ((data && data.assets) || []).map((asset) => ({
      name: String(asset.name || ""),
      size: Number(asset.size || 0),
      updated: String(asset.updated_at || ""),
      public: String(asset.name || "") === "SawtivoSetup.exe",
      download: String(asset.browser_download_url || "")
    })).sort((left, right) => left.name.localeCompare(right.name));
    return json({
      ok: true,
      release: data && data.html_url ? String(data.html_url) : "",
      page: `https://github.com/${owner}/${name}/releases/latest`,
      files
    });
  }

  if (path === "/api/admin/content" && request.method === "GET") {
    const relative = `${env.SITE_PATH || "website"}/content.json`;
    if (env.GITHUB_TOKEN) {
      try {
        const file = await ghRead(env, relative);
        if (file && file.content) {
          return json({ ok: true, source: "github", content: b64ToText(file.content) });
        }
      } catch (error) { /* fall back to the copy the site serves */ }
    }
    const response = await env.ASSETS.fetch(new Request("https://assets.local/content.json"));
    if (!response.ok) return json({ ok: false, error: "content.json is not in the site files." }, 500);
    return json({ ok: true, source: "site", content: await response.text() });
  }

  if (path === "/api/admin/content" && request.method === "PUT") {
    if (!env.GITHUB_TOKEN) {
      return json({ ok: false, error: "The Worker has no GitHub token yet, so the change cannot be saved." }, 503);
    }
    const body = await request.json().catch(() => ({}));
    let parsed = null;
    try {
      parsed = JSON.parse(String(body.content || ""));
    } catch (error) {
      return json({ ok: false, error: "The page text is not valid JSON." }, 400);
    }
    if (!parsed || typeof parsed !== "object") {
      return json({ ok: false, error: "The page text is not valid JSON." }, 400);
    }
    const relative = `${env.SITE_PATH || "website"}/content.json`;
    const note = String(body.message || "Update the site words");
    const result = await ghWrite(env, relative, JSON.stringify(parsed, null, 2) + "\n", note);
    const link = result && result.commit && result.commit.html_url ? result.commit.html_url : "";
    contentCache = { at: 0, text: "" };
    return json({ ok: true, commit: link, message: "Saved. The site shows the new words now." });
  }

  if (path === "/api/admin/signin" && request.method === "POST") {
    const body = await request.json().catch(() => ({}));
    const user = String(body.user || "").trim();
    const password = String(body.password || "");
    if (user.length < 3 || user.indexOf(" ") >= 0) {
      return json({ ok: false, error: "The email needs 3 characters and no space." }, 400);
    }
    if (password.length < 6) {
      return json({ ok: false, error: "The password needs 6 characters." }, 400);
    }
    try {
      await writeSignin(env, user, password);
    } catch (error) {
      return json({ ok: false, error: String(error.message || error) }, 500);
    }
    const token = await newSession(env);
    return json({ ok: true, user }, 200, {
      "Set-Cookie": `${COOKIE_NAME}=${token}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=${SESSION_SECONDS}`
    });
  }

  if (path === "/api/admin/cache" && request.method === "POST") {
    try {
      return json({ ok: true, message: await purgeCache(env) });
    } catch (error) {
      return json({ ok: false, error: String(error.message || error) }, 502);
    }
  }

  return json({ ok: false, error: "No such route" }, 404);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (url.pathname.startsWith("/api/admin/")) {
      try {
        return await adminRoute(request, env, url);
      } catch (error) {
        return json({ ok: false, error: String(error.message || error) }, 500);
      }
    }

    if (url.pathname === "/content.json") {
      try {
        const text = await liveContent(env);
        if (text) {
          return new Response(text, {
            status: 200,
            headers: {
              "Content-Type": "application/json; charset=utf-8",
              "Cache-Control": "no-store",
              ...SECURITY_HEADERS
            }
          });
        }
      } catch (error) { /* fall back to the copy that came with the Worker */ }
    }

    if (url.pathname === "/api/health") {
      try {
        const content = await readContent(env);
        const release = content.release || {};
        const hero = content.hero || {};
        return json({
          ok: true,
          site: "sawtivo",
          version: release.version || "",
          heading: hero.title || "",
          checked: new Date().toISOString()
        });
      } catch (error) {
        return json({ ok: false, site: "sawtivo", error: String(error.message || error) }, 500);
      }
    }

    if (url.pathname.startsWith("/api/")) {
      return json({ ok: false, error: "No such route" }, 404);
    }

    const response = await env.ASSETS.fetch(request);
    const headers = new Headers(response.headers);
    for (const [name, value] of Object.entries(SECURITY_HEADERS)) headers.set(name, value);
    return new Response(response.body, { status: response.status, headers });
  }
};
