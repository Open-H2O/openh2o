// SPDX-License-Identifier: AGPL-3.0-or-later
// A sortable column header (th.th-sortable, role="button") sorts on Enter or
// Space as well as on a click. htmx's own key filter (keyup[key=='Enter'])
// compiles its condition with eval, which the site's Content Security Policy
// refuses, so the key is turned into a click here and the header's hx-trigger
// listens for the click alone. Delegated, so headers swapped in by htmx work.
(function () {
  "use strict";
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Enter" && e.key !== " ") return;
    var th = e.target && e.target.closest ? e.target.closest(".th-sortable[role='button']") : null;
    if (!th || th !== e.target) return;
    e.preventDefault();
    th.click();
  });
})();
