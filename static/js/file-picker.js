// file-picker.js: once a file is chosen in a styled file picker, the name beside
// the button reads as confirmed (app.css, `.file-picker-name.has-file`). The
// page's own script writes the name; this only marks it.
(function () {
    'use strict';
    document.addEventListener('change', function (e) {
        var input = e.target;
        if (!input || input.type !== 'file') { return; }
        var picker = input.closest('.file-picker');
        var name = picker && picker.querySelector('.file-picker-name');
        if (name) { name.classList.toggle('has-file', !!(input.files && input.files.length)); }
    });
})();
