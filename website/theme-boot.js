/* Runs before the page is drawn, so a saved choice never flashes the other palette.
   The first visit is light. Only a saved choice changes it. */

(function () {
  "use strict";
  var saved = null;
  try { saved = window.localStorage.getItem("sawtivoTheme"); } catch (error) { saved = null; }
  document.documentElement.setAttribute("data-theme", saved === "dark" ? "dark" : "light");
})();
