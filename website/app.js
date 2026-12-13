/* Fills the page from content.json, so the owner can change words without
   touching the markup. The HTML already holds the same text, so the page reads
   well even if this file does not load.

   CODED AND DEVELOPED BY Faraz Ahmed Shakeel. Do not claim work that is not yours. */

(function () {
  "use strict";

  var ICONS = [
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M12 3a9 9 0 0 0-9 9v5a2 2 0 0 0 2 2h1a1 1 0 0 0 1-1v-5a1 1 0 0 0-1-1H4"/><path d="M20 12h-2a1 1 0 0 0-1 1v5a1 1 0 0 0 1 1h1a2 2 0 0 0 2-2v-5a9 9 0 0 0-9-9"/></svg>',
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M4 7h16M4 12h10M4 17h7"/><circle cx="18" cy="16" r="3"/><path d="M18 19v3"/></svg>',
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M4 5h16v11H4z"/><path d="M8 20h8M12 16v4"/><path d="M7.5 11h3l1.5-3 2 5 1.2-2H17"/></svg>'
  ];
  var CHECK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 12.5l5 5L20 6.5"/></svg>';

  function pick(data, path) {
    return path.split(".").reduce(function (value, key) {
      return value && typeof value === "object" ? value[key] : undefined;
    }, data);
  }

  function text(value) {
    return value === undefined || value === null ? "" : String(value);
  }

  function setText(selector, value) {
    var node = document.querySelector(selector);
    if (node && text(value)) node.textContent = text(value);
  }

  function element(tag, className, content) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (content !== undefined) node.textContent = content;
    return node;
  }

  function renderText(data) {
    document.querySelectorAll("[data-c]").forEach(function (node) {
      var value = pick(data, node.getAttribute("data-c"));
      if (text(value)) node.textContent = text(value);
    });
  }

  function renderHero(data) {
    var primary = document.getElementById("hero-download");
    var guide = document.getElementById("hero-guide");
    var download = text(pick(data, "hero.primaryUrl")) || text(pick(data, "release.downloadUrl"));
    if (primary && download) {
      primary.setAttribute("href", /^#/.test(download) ? download : download);
      if (!/^#/.test(download)) {
        primary.setAttribute("rel", "noopener");
        primary.setAttribute("download", "");
      }
    }
    if (guide) {
      var href = text(pick(data, "hero.secondaryUrl"));
      if (href) guide.setAttribute("href", href);
    }
    setText("#hero-version", pick(data, "release.version"));
  }

  function renderMeasure(data) {
    var host = document.getElementById("measure-list");
    var items = pick(data, "measure");
    if (!host || !Array.isArray(items) || !items.length) return;
    host.replaceChildren();
    items.forEach(function (item) {
      var block = document.createElement("div");
      block.appendChild(element("strong", "", text(item.value)));
      block.appendChild(element("span", "", text(item.label)));
      host.appendChild(block);
    });
  }

  function renderFeatures(data) {
    var host = document.getElementById("feature-list");
    var items = pick(data, "features");
    if (!host || !Array.isArray(items) || !items.length) return;
    host.replaceChildren();
    items.forEach(function (item, index) {
      var card = element("article", "card");
      var icon = element("div", "icon");
      icon.innerHTML = ICONS[index % ICONS.length];
      card.appendChild(icon);
      card.appendChild(element("h3", "", text(item.title)));
      card.appendChild(element("p", "", text(item.body)));
      host.appendChild(card);
    });
  }

  function renderFlow(data) {
    var host = document.getElementById("flow-list");
    var items = pick(data, "flow");
    if (!host || !Array.isArray(items) || !items.length) return;
    host.replaceChildren();
    items.forEach(function (item) {
      var card = element("article");
      card.appendChild(element("h3", "", text(item.title)));
      card.appendChild(element("p", "", text(item.body)));
      host.appendChild(card);
    });
  }

  function renderSafety(data) {
    var host = document.getElementById("safety-list");
    var items = pick(data, "safety");
    if (!host || !Array.isArray(items) || !items.length) return;
    host.replaceChildren();
    items.forEach(function (line) {
      var row = element("li");
      var mark = element("span");
      mark.innerHTML = CHECK;
      row.appendChild(mark.firstChild);
      row.appendChild(element("span", "", text(line)));
      host.appendChild(row);
    });
  }

  function renderRelease(data) {
    var link = text(pick(data, "release.downloadUrl"));
    var big = document.getElementById("big-download");
    if (big && link) {
      big.setAttribute("href", link);
      big.setAttribute("rel", "noopener");
      big.setAttribute("download", "");
    }
    setText("#release-version", pick(data, "release.version"));
    setText("#release-size", pick(data, "release.size"));
    setText("#release-date", pick(data, "release.date"));
    setText("#release-needs", pick(data, "release.requirements"));
    var notes = pick(data, "release.notes");
    var host = document.getElementById("release-notes");
    if (host && Array.isArray(notes) && notes.length) {
      host.replaceChildren();
      notes.forEach(function (line) { host.appendChild(element("li", "", text(line))); });
    }
  }

  function renderFaq(data) {
    var host = document.getElementById("faq-list");
    var items = pick(data, "faq");
    if (!host || !Array.isArray(items) || !items.length) return;
    host.replaceChildren();
    items.forEach(function (item) {
      var box = document.createElement("details");
      box.appendChild(element("summary", "", text(item.q)));
      box.appendChild(element("p", "", text(item.a)));
      host.appendChild(box);
    });
  }

  function renderFooter(data) {
    setText("#footer-owner", pick(data, "footer.owner"));
    setText("#footer-note", pick(data, "footer.note"));
    var github = document.getElementById("footer-github");
    var repo = text(pick(data, "footer.githubUrl"));
    if (github && repo) github.setAttribute("href", repo);
    var mail = document.getElementById("footer-mail");
    var email = text(pick(data, "footer.email"));
    if (mail && email) mail.setAttribute("href", "mailto:" + email);
    var year = document.getElementById("year");
    if (year) year.textContent = String(new Date().getFullYear());
  }

  function apply(data) {
    if (!data || typeof data !== "object") return;
    renderText(data);
    renderHero(data);
    renderMeasure(data);
    renderFeatures(data);
    renderFlow(data);
    renderSafety(data);
    renderRelease(data);
    renderFaq(data);
    renderFooter(data);
  }

  document.querySelectorAll("[data-c], #year").forEach(function () {});
  var fallback = document.getElementById("year");
  if (fallback) fallback.textContent = String(new Date().getFullYear());

  fetch("content.json", { cache: "no-store" })
    .then(function (response) { return response.ok ? response.json() : null; })
    .then(apply)
    .catch(function () { /* the markup already has the words */ });
})();
