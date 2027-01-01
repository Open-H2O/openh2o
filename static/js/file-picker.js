// file-picker.js: once a file is chosen in a styled file picker, the name beside
// the button reads as confirmed (app.css, `.file-picker-name.has-file`). A name
// with `data-empty` is written here too; elsewhere the page's own script writes it.
(function () {
    'use strict';
    document.addEventListener('change', function (e) {
        var input = e.target;
        if (!input || input.type !== 'file') { return; }
        var picker = input.closest('.file-picker');
        var name = picker && picker.querySelector('.file-picker-name');
        if (name && name.dataset.empty) {
            name.textContent = input.files && input.files.length ? input.files[0].name : name.dataset.empty;
        }
        if (name) { name.classList.toggle('has-file', !!(input.files && input.files.length)); }
    });
})();
