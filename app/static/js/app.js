// Учёт поставок сырья — общий JS
(function () {
  "use strict";
  // HTMX: CSRF-заполнение формы из cookie
  document.addEventListener("htmx:configRequest", function (evt) {
    var csrf = (document.cookie.match(/(?:^|; )milk_csrf=([^;]+)/) || [])[1];
    if (csrf) { evt.detail.headers["X-CSRF-Token"] = csrf; }
  });
  // HTMX: ошибки → toast
  document.addEventListener("htmx:responseError", function (evt) {
    console.error("HTMX error", evt.detail);
    alert("Ошибка запроса: " + (evt.detail.xhr.status || ""));
  });
})();