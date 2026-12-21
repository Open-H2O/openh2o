// help-tooltip.js: a "?" pop-out opens above its mark, from the mark's left edge.
// Two places it cannot stay where CSS puts it:
//   - where that would run past the right edge of the window, it opens from the
//     mark's right edge instead (app.css, `.help-tooltip--end`);
//   - inside a `.table-scroll`, whose own scrolling clips anything that sticks out
//     of it, it is set `position: fixed` at the mark's coordinates, so nothing
//     clips it, and it opens below the mark when there is no room above.
// Checked each time the pointer or the keyboard reaches the mark, so a resize
// needs nothing.
(function () {
    'use strict';
    var MARGIN = 8;
    var GAP = 6;

    function place(e) {
        var tip = e.target && e.target.closest ? e.target.closest('.help-tooltip') : null;
        if (!tip) { return; }
        var text = tip.querySelector('.help-text');
        if (!text) { return; }
        tip.classList.remove('help-tooltip--end');
        ['position', 'left', 'right', 'top', 'bottom'].forEach(function (p) { text.style[p] = ''; });
        var width = document.documentElement.clientWidth;
        if (tip.closest('.table-scroll')) {
            var icon = tip.querySelector('.help-icon').getBoundingClientRect();
            var w = text.offsetWidth, h = text.offsetHeight;
            var left = Math.min(Math.max(icon.left - MARGIN, MARGIN), width - MARGIN - w);
            var top = icon.top - GAP - h;
            if (top < MARGIN) { top = icon.bottom + GAP; }
            text.style.position = 'fixed';
            text.style.left = left + 'px';
            text.style.top = top + 'px';
            text.style.bottom = 'auto';
            return;
        }
        if (text.getBoundingClientRect().right > width - MARGIN) { tip.classList.add('help-tooltip--end'); }
    }

    document.addEventListener('mouseover', place);
    document.addEventListener('focusin', place);
})();
