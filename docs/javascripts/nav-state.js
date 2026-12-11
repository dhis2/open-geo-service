// Keep sidebar sections open across pages until the reader closes them. Material opens only the
// current page's section; this remembers every open one for the browser tab's session.
(function () {
  var KEY = "ogs-docs-open-sections";

  function load() {
    try {
      return JSON.parse(sessionStorage.getItem(KEY)) || [];
    } catch (e) {
      return [];
    }
  }

  function save(ids) {
    sessionStorage.setItem(KEY, JSON.stringify(ids));
  }

  function toggles() {
    return document.querySelectorAll(".md-sidebar--primary input.md-nav__toggle[id^='__nav']");
  }

  // Reopen the sections the reader left open, and remember the one this page opened.
  function restore() {
    var ids = load();
    toggles().forEach(function (toggle) {
      if (ids.indexOf(toggle.id) !== -1) toggle.checked = true;
      else if (toggle.checked) ids.push(toggle.id);
    });
    save(ids);
  }

  document.addEventListener("change", function (event) {
    var toggle = event.target;
    if (!toggle.classList || !toggle.classList.contains("md-nav__toggle") || !toggle.id) return;
    if (!toggle.closest(".md-sidebar--primary")) return;
    var ids = load().filter(function (id) {
      return id !== toggle.id;
    });
    if (toggle.checked) ids.push(toggle.id);
    save(ids);
  });

  // With navigation.instant the page is replaced without a reload, so restore on each one.
  if (typeof document$ !== "undefined") {
    document$.subscribe(restore);
  } else {
    document.addEventListener("DOMContentLoaded", restore);
  }
})();
