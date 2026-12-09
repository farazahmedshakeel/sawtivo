/* Day and night on the site, using the same two palettes as the app.
   The choice is kept in this browser. A first visit follows Windows. */

(function () {
  "use strict";

  var KEY = "sawtivoTheme";
  var root = document.documentElement;

  function systemTheme() {
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }

  function paint(theme) {
    root.setAttribute("data-theme", theme);
    var button = document.getElementById("theme-toggle");
    if (!button) return;
    button.textContent = theme === "dark" ? "Light mode" : "Dark mode";
    button.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    button.setAttribute("title", theme === "dark"
      ? "Switch to the daylight palette"
      : "Switch to the midnight palette");
  }

  var saved = null;
  try { saved = window.localStorage.getItem(KEY); } catch (error) { saved = null; }
  paint(saved === "dark" || saved === "light" ? saved : systemTheme());

  document.addEventListener("DOMContentLoaded", function () {
    var button = document.getElementById("theme-toggle");
    if (!button) return;
    paint(root.getAttribute("data-theme") || systemTheme());
    button.addEventListener("click", function () {
      var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      paint(next);
      try { window.localStorage.setItem(KEY, next); } catch (error) { /* private mode */ }
    });
  });
})();
