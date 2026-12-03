"use strict";

document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (event) => {
        if (!window.confirm("Gỡ robot này khỏi tài khoản?")) {
            event.preventDefault();
        }
    });
});
