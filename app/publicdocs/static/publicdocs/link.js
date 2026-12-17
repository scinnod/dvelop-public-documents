/* Copies the generated document link into the clipboard (self-hosted, no external resources). */
(function () {
  "use strict";

  Array.prototype.forEach.call(document.querySelectorAll("[data-copy-target]"), function (button) {
    var label = button.querySelector("[data-copy-label]");
    var restore = function () {
      if (label) {
        label.textContent = "Kopieren";
      }
    };
    var report = function (ok) {
      if (label) {
        label.textContent = ok ? "Kopiert" : "Kopieren";
      }
      if (ok) {
        window.setTimeout(restore, 2000);
      }
    };
    var fallback = function () {
      var ok = false;
      try {
        ok = document.execCommand("copy");
      } catch (error) {
        ok = false;
      }
      report(ok);
    };
    button.addEventListener("click", function () {
      var input = document.getElementById(button.getAttribute("data-copy-target"));
      if (!input) {
        return;
      }
      input.focus();
      input.select();
      try {
        input.setSelectionRange(0, input.value.length);
      } catch (error) {
        /* older browsers without a selection API on readonly inputs */
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(input.value).then(function () {
          report(true);
        }, fallback);
      } else {
        fallback();
      }
    });
  });
})();
