/* The site admin. Sign in with the email and password, then edit the page.
   Every save goes to the Worker, the Worker commits content.json with its own
   token, and Cloudflare deploys the commit. No key is typed in this page. */

(function () {
  "use strict";

  var content = null;
  var statusNode = document.getElementById("status");
  var loginStatus = document.getElementById("login-status");
  var signinStatus = document.getElementById("signin-status");

  function say(message, kind, node) {
    var target = node || statusNode;
    target.textContent = message || "";
    target.className = "status" + (kind ? " " + kind : "");
  }

  async function api(path, options) {
    var settings = Object.assign({ credentials: "same-origin" }, options || {});
    if (settings.body && typeof settings.body !== "string") {
      settings.headers = Object.assign({ "Content-Type": "application/json" }, settings.headers || {});
      settings.body = JSON.stringify(settings.body);
    }
    var response = await fetch(path, settings);
    var data = null;
    try { data = await response.json(); } catch (error) { data = null; }
    if (!response.ok) {
      var detail = data && data.error ? data.error : "The server answered " + response.status;
      throw new Error(detail);
    }
    return data || {};
  }

  function pick(object, path) {
    return path.split(".").reduce(function (value, key) {
      return value && typeof value === "object" ? value[key] : undefined;
    }, object);
  }

  function put(object, path, value) {
    var parts = path.split(".");
    var node = object;
    parts.slice(0, -1).forEach(function (key) {
      if (!node[key] || typeof node[key] !== "object") node[key] = {};
      node = node[key];
    });
    node[parts[parts.length - 1]] = value;
  }

  function fillContentFields() {
    document.querySelectorAll("[data-content]").forEach(function (field) {
      var value = pick(content, field.getAttribute("data-content"));
      field.value = value === undefined || value === null ? "" : String(value);
    });
    var notes = document.getElementById("notes");
    if (notes) {
      var lines = pick(content, "release.notes");
      notes.value = Array.isArray(lines) ? lines.join("\n") : "";
    }
  }

  function collectContentFields() {
    document.querySelectorAll("[data-content]").forEach(function (field) {
      put(content, field.getAttribute("data-content"), field.value);
    });
    var notes = document.getElementById("notes");
    if (notes) {
      put(content, "release.notes", notes.value.split("\n").map(function (line) {
        return line.trim();
      }).filter(Boolean));
    }
  }

  function field(labelText, value, onInput, multiline) {
    var wrap = document.createElement("div");
    wrap.className = "field";
    var label = document.createElement("label");
    label.textContent = labelText;
    var input = document.createElement(multiline ? "textarea" : "input");
    input.value = value || "";
    input.addEventListener("input", function () { onInput(input.value); });
    wrap.appendChild(label);
    wrap.appendChild(input);
    return wrap;
  }

  var LISTS = {
    features: { host: "feature-fields", head: "Feature", body: "Description", add: "Add a feature", keys: ["title", "body"] },
    flow: { host: "flow-fields", head: "Moment", body: "What happens", add: "Add a moment", keys: ["title", "body"] },
    measure: { host: "measure-fields", head: "Figure", body: "What it means", add: "Add a figure", keys: ["value", "label"] },
    faq: { host: "faq-fields", head: "Question", body: "Answer", add: "Add a question", keys: ["q", "a"] }
  };

  function drawList(key) {
    var config = LISTS[key];
    var host = document.getElementById(config.host);
    if (!host || !content) return;
    var items = Array.isArray(pick(content, key)) ? pick(content, key) : [];
    var headKey = config.keys[0];
    var bodyKey = config.keys[1];

    host.replaceChildren();
    items.forEach(function (item, index) {
      var box = document.createElement("div");
      box.className = "panel";
      box.appendChild(field(config.head + " " + (index + 1), item[headKey], function (value) {
        item[headKey] = value;
        put(content, key, items);
      }));
      box.appendChild(field(config.body, item[bodyKey], function (value) {
        item[bodyKey] = value;
        put(content, key, items);
      }, true));
      var remove = document.createElement("button");
      remove.type = "button";
      remove.className = "button button-quiet";
      remove.textContent = "Remove this one";
      remove.addEventListener("click", function () {
        items.splice(index, 1);
        put(content, key, items);
        drawList(key);
      });
      box.appendChild(remove);
      host.appendChild(box);
    });
    var add = document.createElement("button");
    add.type = "button";
    add.className = "button button-quiet";
    add.textContent = config.add;
    add.addEventListener("click", function () {
      var blank = {};
      blank[headKey] = "";
      blank[bodyKey] = "";
      items.push(blank);
      put(content, key, items);
      drawList(key);
    });
    host.appendChild(add);
  }

  function renderLists() {
    Object.keys(LISTS).forEach(drawList);
  }

  function fillSafety() {
    var box = document.getElementById("safety");
    if (!box || !content) return;
    var lines = pick(content, "safety");
    box.value = Array.isArray(lines) ? lines.join("\n") : "";
  }

  function collectSafety() {
    var box = document.getElementById("safety");
    if (!box || !content) return;
    put(content, "safety", box.value.split("\n").map(function (line) {
      return line.trim();
    }).filter(Boolean));
  }

  async function loadStatus() {
    try {
      var data = await api("/api/admin/status");
      document.getElementById("fact-repo").textContent = data.repo || "not set";
      document.getElementById("fact-branch").textContent = data.branch || "main";
      document.getElementById("fact-folder").textContent = data.folder || "website";
      document.getElementById("fact-version").textContent = data.version || "unknown";
      var notes = [];
      notes.push(data.githubReady ? "GitHub is connected on the server." : "The server has no GitHub token yet, so a save cannot be kept.");
      notes.push(data.cacheReady ? "The cache clear is ready." : "The cache clear needs a domain on Cloudflare.");
      say(notes.join(" "), data.githubReady ? "good" : "warn", document.getElementById("status-note"));
      document.getElementById("save").disabled = !data.githubReady;
    } catch (error) {
      say("Could not read the server status: " + error.message, "bad", document.getElementById("status-note"));
    }
  }

  function humanSize(bytes) {
    var value = Number(bytes) || 0;
    if (value >= 1024 * 1024) return (value / (1024 * 1024)).toFixed(1) + " MB";
    if (value >= 1024) return Math.round(value / 1024) + " KB";
    return value + " B";
  }

  async function loadFiles() {
    var host = document.getElementById("file-facts");
    var note = document.getElementById("files-note");
    if (!host) return;
    say("Checking the files", "", note);
    try {
      var data = await api("/api/admin/files");
      host.replaceChildren();
      (data.files || []).forEach(function (file) {
        var row = document.createElement("div");
        var name = document.createElement("dt");
        name.textContent = file.name;
        var value = document.createElement("dd");
        var link = document.createElement("a");
        link.href = file.download;
        link.textContent = "Download" + "  " + humanSize(file.size);
        link.target = "_blank";
        link.rel = "noopener";
        value.appendChild(link);
        value.appendChild(document.createTextNode(file.public ? "  Everyone can get this one." : "  For the owner."));
        row.appendChild(name);
        row.appendChild(value);
        host.appendChild(row);
      });
      if (data.page) document.getElementById("open-release").href = data.page;
      if (!data.files || !data.files.length) {
        say(data.note || "No build files are there yet. Send them from Sawtivo Studio.", "warn", note);
      } else {
        say(data.files.length + " files. Each link works from any computer.", "good", note);
      }
    } catch (error) {
      say("Could not read the files: " + error.message, "bad", note);
    }
  }

  async function loadContent() {
    say("Loading the page words");
    var data = await api("/api/admin/content");
    content = JSON.parse(data.content);
    fillContentFields();
    fillSafety();
    renderLists();
    say("Loaded the words from the " + (data.source === "github" ? "repository" : "live site") + ".", "good");
  }

  async function save() {
    if (!content) {
      say("Press Load the current file first.", "bad");
      return;
    }
    collectContentFields();
    collectSafety();
    say("Saving");
    try {
      var data = await api("/api/admin/content", {
        method: "PUT",
        body: { content: JSON.stringify(content, null, 2) + "\n", message: "Update the site words" }
      });
      say("Saved. " + (data.commit ? data.commit : "Cloudflare deploys this commit now."), "good");
    } catch (error) {
      say("Could not save: " + error.message, "bad");
    }
  }

  async function saveSignin() {
    var user = document.getElementById("new-user").value.trim();
    var first = document.getElementById("new-password").value;
    var second = document.getElementById("new-password-2").value;
    if (first !== second) {
      say("The two passwords are different.", "bad", signinStatus);
      return;
    }
    try {
      var data = await api("/api/admin/signin", { method: "POST", body: { user: user, password: first } });
      document.getElementById("new-password").value = "";
      document.getElementById("new-password-2").value = "";
      say("Saved. The new pair works now, here and in Studio.", "good", signinStatus);
      document.getElementById("user").value = data.user;
    } catch (error) {
      say("Could not save the pair: " + error.message, "bad", signinStatus);
    }
  }

  async function purge() {
    say("Clearing the cache");
    try {
      var data = await api("/api/admin/cache", { method: "POST" });
      say(data.message || "The cache is clear.", "good", document.getElementById("status-note"));
    } catch (error) {
      say("Could not clear the cache: " + error.message, "bad", document.getElementById("status-note"));
    }
  }

  function showApp(signedIn) {
    document.getElementById("login-panel").hidden = signedIn;
    document.getElementById("admin-app").hidden = !signedIn;
    document.getElementById("sign-out").hidden = !signedIn;
  }

  async function signIn(event) {
    event.preventDefault();
    var user = document.getElementById("user").value.trim();
    var password = document.getElementById("password").value;
    say("Checking");
    try {
      await api("/api/admin/login", { method: "POST", body: { user: user, password: password } });
      document.getElementById("password").value = "";
      document.getElementById("new-user").value = user;
      showApp(true);
      say("Signed in.", "good", loginStatus);
      await loadStatus();
      loadFiles();
      try { await loadContent(); } catch (error) { say(error.message, "bad"); }
    } catch (error) {
      say(error.message, "bad", loginStatus);
    }
  }

  async function signOut() {
    try { await api("/api/admin/logout", { method: "POST" }); } catch (error) { /* the cookie also expires */ }
    content = null;
    showApp(false);
    say("Signed out.", "good", loginStatus);
  }

  function wire() {
    document.getElementById("login-form").addEventListener("submit", signIn);
    document.getElementById("sign-out").addEventListener("click", signOut);
    document.getElementById("save").addEventListener("click", save);
    document.getElementById("reload").addEventListener("click", function () {
      loadContent().catch(function (error) { say("Could not load: " + error.message, "bad"); });
    });
    document.getElementById("save-signin").addEventListener("click", saveSignin);
    document.getElementById("purge").addEventListener("click", purge);
    var refreshFiles = document.getElementById("refresh-files");
    if (refreshFiles) refreshFiles.addEventListener("click", loadFiles);
    document.getElementById("copy-download").addEventListener("click", function () {
      var link = document.getElementById("downloadUrl").value.trim();
      if (!link) return;
      navigator.clipboard.writeText(link).then(function () {
        say("Download link copied.", "good");
      }).catch(function () {
        window.prompt("Copy the download link:", link);
      });
    });
    document.getElementById("open-site").setAttribute("href", "./");
  }

  wire();
  api("/api/admin/session").then(function (data) {
    if (!data.signedIn) {
      showApp(false);
      return;
    }
    showApp(true);
    document.getElementById("new-user").value = data.user || "";
    loadStatus();
    loadFiles();
    loadContent().catch(function (error) { say(error.message, "bad"); });
  }).catch(function () {
    showApp(false);
    say("The server did not answer. Check the site address.", "bad", loginStatus);
  });
})();
