/* Runs before the page is drawn, so a saved choice never flashes the other palette. */

(function () {
  "use strict";
  try {
    var saved = window.localStorage.getItem("sawtivoTheme");
    if (saved === "dark" || saved === "light") {
      document.documentElement.setAttribute("data-theme", saved);
    }
  } catch (error) { /* private mode */ }
})();
