(function () {
  "use strict";

  var form = document.getElementById("loginForm");
  var errorBox = document.getElementById("error");
  var button = document.getElementById("submit");

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    errorBox.textContent = "";
    button.disabled = true;

    fetch("/admin/api/login", {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-Requested-With": "XMLHttpRequest"
      },
      body: JSON.stringify({
        email: form.elements.email.value,
        password: form.elements.password.value
      })
    })
      .then(function (response) {
        return response.json().catch(function () { return null; }).then(function (json) {
          return { ok: response.ok, json: json };
        });
      })
      .then(function (result) {
        if (result.ok && result.json && result.json.success) {
          window.location.href = "/admin";
          return;
        }
        errorBox.textContent = (result.json && result.json.message) || "Login failed.";
        button.disabled = false;
      })
      .catch(function () {
        errorBox.textContent = "Could not reach the server.";
        button.disabled = false;
      });
  });
})();
