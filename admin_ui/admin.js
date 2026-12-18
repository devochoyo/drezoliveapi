(function () {
  "use strict";

  var API = "/admin/api";
  var view = document.getElementById("view");
  var navBox = document.getElementById("nav");
  var toastBox = document.getElementById("toast");
  var menuBtn = document.getElementById("menuBtn");
  var scrim = document.getElementById("scrim");
  var mobileTitle = document.getElementById("mobileTitle");
  var refreshTimer = null;
  var toastTimer = null;

  // ===========================================================================
  // DOM helpers. Everything is built with textContent, never with innerHTML.
  // ===========================================================================
  function append(parent, child) {
    if (child === null || child === undefined || child === false) return;
    if (Array.isArray(child)) {
      child.forEach(function (item) { append(parent, item); });
      return;
    }
    parent.appendChild(child.nodeType ? child : document.createTextNode(String(child)));
  }

  function h(tag, attrs) {
    var el = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        var value = attrs[key];
        if (value === null || value === undefined || value === false) return;
        if (key === "class") el.className = value;
        else if (key === "text") el.textContent = value;
        else if (key === "value") el.value = value;
        else if (key === "checked") el.checked = true;
        else if (key.slice(0, 2) === "on" && typeof value === "function") el.addEventListener(key.slice(2), value);
        else el.setAttribute(key, value === true ? "" : value);
      });
    }
    for (var i = 2; i < arguments.length; i++) append(el, arguments[i]);
    return el;
  }

  var SVG_NS = "http://www.w3.org/2000/svg";
  var ICONS = {
    overview: ["M3 3h7v9H3z", "M14 3h7v5h-7z", "M14 12h7v9h-7z", "M3 16h7v5H3z"],
    users: ["M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2", "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z", "M22 21v-2a4 4 0 0 0-3-3.87", "M16 3.13a4 4 0 0 1 0 7.75"],
    coins: ["M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z", "M14.8 9a2 2 0 0 0-1.8-1h-2a2 2 0 0 0 0 4h2a2 2 0 0 1 0 4h-2a2 2 0 0 1-1.8-1", "M12 6v2", "M12 16v2"],
    withdrawals: ["M2 6h20v12H2z", "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z", "M6 12h.01", "M18 12h.01"],
    streams: ["M23 7l-7 5 7 5z", "M1 5h15v14H1z"],
    settings: ["M4 21v-7", "M4 10V3", "M12 21v-9", "M12 8V3", "M20 21v-5", "M20 12V3", "M1 14h6", "M9 8h6", "M17 16h6"],
    packages: ["M21 8l-9-5-9 5v8l9 5 9-5z", "M3 8l9 5 9-5", "M12 13v8"],
    logout: ["M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4", "M16 17l5-5-5-5", "M21 12H9"],
    back: ["M19 12H5", "M12 19l-7-7 7-7"],
    copy: ["M9 9h11v11H9z", "M5 15H4V4h11v1"],
    check: ["M20 6L9 17l-5-5"],
    x: ["M18 6L6 18", "M6 6l12 12"],
    search: ["M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16z", "M21 21l-4.3-4.3"],
    reports: ["M4 22V4", "M4 4h13l-2 4 2 4H4"],
    update: ["M12 19V5", "M5 12l7-7 7 7"],
    layouts: ["M3 3h18v18H3z", "M12 3v18", "M12 12h9"]
  };

  function icon(name, size) {
    var svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("class", "icon");
    svg.setAttribute("width", String(size || 20));
    svg.setAttribute("height", String(size || 20));
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "2");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    (ICONS[name] || []).forEach(function (d) {
      var path = document.createElementNS(SVG_NS, "path");
      path.setAttribute("d", d);
      svg.appendChild(path);
    });
    return svg;
  }

  // ===========================================================================
  // Server calls
  // ===========================================================================
  async function api(method, path, body) {
    var options = {
      method: method,
      credentials: "same-origin",
      headers: { "Accept": "application/json", "X-Requested-With": "XMLHttpRequest" }
    };
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    var response = await fetch(API + path, options);
    var json = null;
    try { json = await response.json(); } catch (error) { json = null; }
    if (response.status === 401) {
      window.location.href = "/admin/login";
      throw new Error("Please log in again.");
    }
    if (!response.ok || !json || json.success === false) {
      throw new Error((json && json.message) || "Something went wrong. Try again.");
    }
    return json.data;
  }

  // ===========================================================================
  // Formatting
  // ===========================================================================
  var numberFormat = new Intl.NumberFormat();
  function num(value) { return numberFormat.format(Number(value || 0)); }

  function money(value, currency) {
    var amount = Number(value || 0);
    try {
      return new Intl.NumberFormat(undefined, { style: "currency", currency: currency || "USD" }).format(amount);
    } catch (error) {
      return amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " " + currency;
    }
  }
  function usd(value) { return money(value, "USD"); }

  function when(value) {
    if (!value) return "-";
    var date = new Date(value);
    if (isNaN(date.getTime())) return "-";
    return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
  }
  function day(value) {
    if (!value) return "-";
    var date = new Date(value);
    if (isNaN(date.getTime())) return "-";
    return new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(date);
  }
  function humanize(key) {
    var text = String(key).replace(/_/g, " ");
    return text.charAt(0).toUpperCase() + text.slice(1);
  }

  function toast(message, isError) {
    toastBox.textContent = message;
    toastBox.className = "toast" + (isError ? " error" : "");
    toastBox.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { toastBox.hidden = true; }, isError ? 6000 : 3200);
  }

  function confirmDialog(options) {
    return new Promise(function (resolve) {
      var previous = document.activeElement;
      var cancel = h("button", { class: "btn", type: "button", text: options.cancelLabel || "Cancel" });
      var ok = h("button", { class: "btn " + (options.danger ? "btn-danger" : "btn-primary"), type: "button", text: options.confirmLabel || "Confirm" });
      var overlay = h("div", { class: "modal-overlay" },
        h("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-label": options.title },
          h("h2", { text: options.title }),
          h("p", { text: options.message }),
          h("div", { class: "modal-actions" }, cancel, ok)));
      function close(result) {
        document.removeEventListener("keydown", onKey);
        overlay.remove();
        if (previous && previous.focus) previous.focus();
        resolve(result);
      }
      function onKey(event) { if (event.key === "Escape") close(false); }
      cancel.addEventListener("click", function () { close(false); });
      ok.addEventListener("click", function () { close(true); });
      overlay.addEventListener("click", function (event) { if (event.target === overlay) close(false); });
      document.addEventListener("keydown", onKey);
      document.body.appendChild(overlay);
      ok.focus();
    });
  }

  // Shows "Loading..." in a container, then the node the task returns (or the error)
  async function run(container, task, silent) {
    if (!silent) container.replaceChildren(h("p", { class: "muted", text: "Loading..." }));
    try {
      var node = await task();
      container.replaceChildren(node);
    } catch (error) {
      container.replaceChildren(h("div", { class: "error-box", text: error.message }));
    }
  }

  function stopTimer() {
    if (refreshTimer) {
      clearInterval(refreshTimer);
      refreshTimer = null;
    }
  }

  // ===========================================================================
  // Reusable pieces
  // ===========================================================================
  var STATUS_TEXT = {
    pending: "Pending", approved: "Approved", processing: "Processing", completed: "Paid", rejected: "Rejected",
    live: "Live", created: "Starting", ended: "Ended", active: "Active", disabled: "Suspended",
    "new": "New", suspended: "Suspended", dismissed: "Dismissed"
  };
  var STATUS_CLASS = {
    pending: "warn", approved: "info", processing: "info", completed: "good", rejected: "bad",
    live: "good", created: "warn", ended: "", active: "good", disabled: "bad",
    "new": "warn", suspended: "bad", dismissed: ""
  };
  function badge(status, label) {
    return h("span", { class: "badge " + (STATUS_CLASS[status] || ""), text: label || STATUS_TEXT[status] || humanize(status) });
  }

  function avatar(user, large) {
    var name = (user.username || "?").trim();
    return h("span", { class: "avatar c" + (Number(user.id) % 6) + (large ? " lg" : ""), "aria-hidden": "true", text: name.charAt(0).toUpperCase() });
  }

  function userCell(user) {
    return h("div", { class: "user-cell" },
      avatar(user),
      h("div", null,
        h("div", { class: "cell-main", text: "@" + user.username }),
        user.email ? h("div", { class: "cell-sub", text: user.email }) : null));
  }

  function userLink(user) {
    return h("a", { href: "#users/" + user.id, text: "@" + user.username });
  }

  function statCell(label, value, sub, dot) {
    return h("div", null,
      h("div", { class: "stat-label" }, dot ? h("span", { class: "live-dot" + (Number(value) > 0 ? " on" : "") }) : null, label),
      h("div", { class: "stat-value", text: typeof value === "number" ? num(value) : value }),
      sub ? h("div", { class: "stat-sub", text: sub }) : null);
  }

  function pageHead(title, subtitle, actions) {
    return h("div", { class: "page-head" },
      h("div", null, h("h1", { text: title }), subtitle ? h("p", { class: "sub", text: subtitle }) : null),
      actions ? h("div", { class: "actions" }, actions) : null);
  }

  function backLink(href, label) {
    return h("a", { class: "back", href: href }, icon("back", 16), label);
  }

  function emptyState(title, text) {
    return h("div", { class: "empty" }, h("h3", { text: title }), h("p", { text: text }));
  }

  // columns: [{ label, num, nowrap, render(row) }]; options.href(row) makes rows clickable
  function table(columns, rows, options) {
    options = options || {};
    var body = h("tbody");
    rows.forEach(function (row) {
      var tr = h("tr");
      if (options.href) {
        tr.className = "clickable";
        tr.addEventListener("click", function (event) {
          if (event.target.closest("a, button, input, select")) return;
          window.location.hash = options.href(row);
        });
      }
      columns.forEach(function (column) {
        var td = h("td", { class: column.num ? "num" : (column.nowrap ? "nowrap" : null), "data-label": column.label || "" });
        append(td, column.render(row));
        tr.appendChild(td);
      });
      body.appendChild(tr);
    });
    return h("div", { class: "table-wrap" },
      h("table", { class: "stack" },
        h("thead", null, h("tr", null, columns.map(function (c) { return h("th", { class: c.num ? "num" : null, text: c.label }); }))),
        body));
  }

  function pager(state, total, reload) {
    var pages = Math.max(1, Math.ceil(total / state.perPage));
    if (pages <= 1) return h("div");
    return h("div", { class: "pager" },
      h("button", { class: "btn btn-small", type: "button", text: "Previous", disabled: state.page <= 1, onclick: function () { state.page -= 1; reload(); } }),
      h("span", { class: "muted small", text: "Page " + state.page + " of " + pages }),
      h("button", { class: "btn btn-small", type: "button", text: "Next", disabled: state.page >= pages, onclick: function () { state.page += 1; reload(); } }));
  }

  // pairs: [[label, text-or-node], ...]. Rows with nothing to show are left out.
  function kv(pairs) {
    var list = h("dl", { class: "kv" });
    pairs.forEach(function (pair) {
      var value = pair[1];
      if (value === null || value === undefined || value === "") return;
      list.appendChild(h("dt", { text: pair[0] }));
      list.appendChild(h("dd", null, value));
    });
    return list;
  }

  function copyButton(text) {
    return h("button", {
      class: "btn btn-small", type: "button", "aria-label": "Copy " + text,
      onclick: async function () {
        try {
          await navigator.clipboard.writeText(String(text));
          toast("Copied to clipboard.");
        } catch (error) {
          toast("Could not copy. Select the text and copy it by hand.", true);
        }
      }
    }, icon("copy", 14), "Copy");
  }

  function bars(rows, colorClass) {
    var max = rows.reduce(function (m, r) { return Math.max(m, r.value); }, 0);
    return h("div", { class: "bars" }, rows.map(function (row) {
      var fill = h("div", { class: "bar-fill" + (colorClass ? " " + colorClass : "") });
      fill.style.width = (max > 0 ? Math.max((row.value / max) * 100, row.value > 0 ? 2 : 0) : 0) + "%";
      return h("div", { class: "bar-row" },
        h("div", { class: "bar-top" }, h("span", { text: row.label }), h("span", { text: row.display })),
        h("div", { class: "bar-track" }, fill));
    }));
  }

  function searchBar(state, placeholder, reload) {
    var input = h("input", { class: "input", type: "search", placeholder: placeholder, "aria-label": placeholder, value: state.search });
    return h("form", {
      class: "toolbar",
      onsubmit: function (event) {
        event.preventDefault();
        state.search = input.value.trim();
        state.page = 1;
        reload();
      }
    }, input, h("button", { class: "btn btn-primary", type: "submit" }, icon("search", 16), "Search"));
  }

  function setBadgeCount(id, count) {
    var badgeEl = document.getElementById(id);
    if (!badgeEl) return;
    badgeEl.textContent = count > 99 ? "99+" : String(count);
    badgeEl.hidden = !(count > 0);
  }
  function setPendingBadge(count) { setBadgeCount("pendingBadge", count); }
  function setReportsBadge(count) { setBadgeCount("reportsBadge", count); }
  function refreshPendingBadge() {
    api("GET", "/overview").then(function (d) {
      setPendingBadge(d.pending_withdrawals || 0);
      setReportsBadge(d.new_reports || 0);
    }).catch(function () { /* ignore */ });
  }

  // Asks the admin for an optional reason, then suspends the account (the user sees the reason on their phone)
  function suspendDialog(user) {
    return new Promise(function (resolve) {
      var reason = h("textarea", { class: "input", rows: "3", maxlength: "255", placeholder: "Reason shown to the user (optional)" });
      var error = h("div", { class: "modal-error", hidden: true });
      var cancel = h("button", { class: "btn", type: "button", text: "Cancel" });
      var ok = h("button", { class: "btn btn-danger", type: "button", text: "Suspend user" });
      var overlay = h("div", { class: "modal-overlay" },
        h("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-label": "Suspend @" + user.username },
          h("h2", { text: "Suspend @" + user.username + "?" }),
          h("p", { text: "Their live ends now, they are logged out and cannot use the app until you restore the account." }),
          error,
          h("div", { class: "field" }, h("label", { text: "Reason" }), reason),
          h("div", { class: "modal-actions" }, cancel, ok)));
      function close(result) {
        document.removeEventListener("keydown", onKey);
        overlay.remove();
        resolve(result);
      }
      function onKey(event) { if (event.key === "Escape") close(false); }
      cancel.addEventListener("click", function () { close(false); });
      overlay.addEventListener("click", function (event) { if (event.target === overlay) close(false); });
      ok.addEventListener("click", async function () {
        ok.disabled = true;
        try {
          await api("POST", "/users/" + user.id + "/suspend", { reason: reason.value.trim() });
          close(true);
        } catch (e) {
          error.textContent = e.message;
          error.hidden = false;
          ok.disabled = false;
        }
      });
      document.addEventListener("keydown", onKey);
      document.body.appendChild(overlay);
      reason.focus();
    });
  }

  // Suspend or restore button; done() runs after a change
  function suspendButton(user, done) {
    if (user.is_active) {
      return h("button", {
        class: "btn btn-danger-outline", type: "button", text: "Suspend user",
        onclick: async function () {
          if (await suspendDialog(user)) { toast("@" + user.username + " was suspended."); refreshPendingBadge(); done(); }
        }
      });
    }
    return h("button", {
      class: "btn btn-good", type: "button", text: "Unsuspend",
      onclick: async function (event) {
        var button = event.currentTarget;
        var yes = await confirmDialog({ title: "Restore @" + user.username + "?", message: "They can log in and go live again.", confirmLabel: "Unsuspend" });
        if (!yes) return;
        button.disabled = true;
        try {
          await api("POST", "/users/" + user.id + "/unsuspend");
          toast("@" + user.username + " was restored.");
          done();
        } catch (error) {
          toast(error.message, true);
          button.disabled = false;
        }
      }
    });
  }

  // ===========================================================================
  // Overview
  // ===========================================================================
  function viewOverview() {
    var root = h("div");
    var body = h("div");
    root.append(pageHead("Overview", "How the platform is doing right now."), body);

    run(body, async function () {
      var d = await api("GET", "/overview");
      setPendingBadge(d.pending_withdrawals || 0);
      setReportsBadge(d.new_reports || 0);
      var pending = d.pending_withdrawals || 0;
      var coins = d.coins;

      return h("div", null,
        pending > 0
          ? h("div", { class: "notice" },
            h("div", null, h("strong", { text: num(pending) + (pending === 1 ? " withdrawal request is" : " withdrawal requests are") }), " waiting for you."),
            h("a", { class: "btn btn-primary", href: "#withdrawals", text: "Review requests" }))
          : null,
        h("div", { class: "strip" },
          statCell("Users", d.users.total, "+" + num(d.users.new_7d) + " in the last 7 days"),
          statCell("Live now", d.live_now, d.live_now === 1 ? "stream on air" : "streams on air", true),
          statCell("Coins purchased", coins.total, num(coins.purchases) + (coins.purchases === 1 ? " purchase" : " purchases") + " in total"),
          statCell("Coins, last 30 days", coins.last_30d, num(coins.today) + " today")),
        h("div", { class: "two-col" },
          h("section", { class: "panel" },
            h("div", { class: "panel-head" }, h("h2", { text: "Coin sales over time" })),
            bars([
              { label: "Today", value: coins.today, display: num(coins.today) },
              { label: "Last 7 days", value: coins.last_7d, display: num(coins.last_7d) },
              { label: "Last 30 days", value: coins.last_30d, display: num(coins.last_30d) },
              { label: "All time", value: coins.total, display: num(coins.total) }
            ], "rose")),
          h("section", { class: "panel" },
            h("div", { class: "panel-head" }, h("h2", { text: "Best-selling packages" })),
            d.by_product.length
              ? bars(d.by_product.slice(0, 6).map(function (p) {
                return { label: p.product_id, value: p.coins, display: num(p.coins) + " coins (" + num(p.purchases) + " sold)" };
              }), "teal")
              : h("p", { class: "muted", text: "No coin purchases yet. They will show up here once users start buying coins." }))));
    });
    return root;
  }

  // ===========================================================================
  // Users
  // ===========================================================================
  function viewUsers() {
    var state = { page: 1, perPage: 25, search: "" };
    var root = h("div");
    var body = h("div");
    root.append(pageHead("Users", "Everyone who has signed up."), searchBar(state, "Search by username, email or ID", load), body);

    function load() {
      run(body, async function () {
        var query = "?page=" + state.page + "&per_page=" + state.perPage + "&search=" + encodeURIComponent(state.search);
        var d = await api("GET", "/users" + query);
        if (!d.users.length) {
          return emptyState(state.search ? "No users match your search" : "No users yet", state.search ? "Try a different username, email or ID." : "People will appear here after they sign up.");
        }
        return h("div", null,
          table([
            { label: "User", render: userCell },
            { label: "Email", render: function (u) { return u.email; } },
            { label: "Country", render: function (u) { return u.country || "-"; } },
            { label: "Coins", num: true, render: function (u) { return num(u.coins); } },
            { label: "Flowers", num: true, render: function (u) { return num(u.flowers); } },
            { label: "Diamonds", num: true, render: function (u) { return num(u.diamonds); } },
            { label: "Coins bought", num: true, render: function (u) { return num(u.coins_purchased); } },
            { label: "Joined", nowrap: true, render: function (u) { return day(u.created_at); } },
            { label: "Status", render: function (u) { return badge(u.is_active ? "active" : "disabled"); } }
          ], d.users, { href: function (u) { return "#users/" + u.id; } }),
          pager(state, d.total, load));
      });
    }
    load();
    return root;
  }

  function viewUserDetail(id) {
    var root = h("div");
    var body = h("div");
    root.append(backLink("#users", "All users"), body);

    run(body, async function () {
      var u = await api("GET", "/users/" + id);
      return h("div", null,
        h("div", { class: "page-head" },
          h("div", { class: "user-cell" },
            avatar(u, true),
            h("div", null, h("h1", { text: "@" + u.username }), h("p", { class: "sub muted", text: u.email }))),
          h("div", { class: "actions" }, badge(u.is_active ? "active" : "disabled"), suspendButton(u, function () { navigate(); }))),
        u.is_active ? null : h("div", { class: "notice" }, "Suspended" + (u.suspension_reason ? ": " + u.suspension_reason : ".")),
        h("div", { class: "strip" },
          statCell("Coins", u.coins),
          statCell("Flowers", u.flowers),
          statCell("Diamonds", u.diamonds, num(u.coins_toward_next_diamond) + " coins toward the next one"),
          statCell("Coins purchased", u.coins_purchased, num(u.purchase_count) + (u.purchase_count === 1 ? " purchase" : " purchases"))),
        h("section", { class: "panel" },
          h("div", { class: "panel-head" }, h("h2", { text: "Profile" })),
          kv([
            ["Email", u.email],
            ["Country", u.country],
            ["Joined", when(u.created_at)],
            ["Bio", u.bio],
            ["Referral code", u.referral_code],
            ["Referred by", u.referred_by ? "@" + u.referred_by : null],
            ["People referred", u.referrals_count ? num(u.referrals_count) : null],
            ["Live stream", u.live_stream ? "#" + u.live_stream.id + " " + u.live_stream.title + " (" + (STATUS_TEXT[u.live_stream.status] || u.live_stream.status) + ")" : null]
          ])),
        h("h2", { class: "section-title", text: "Recent coin purchases" }),
        u.recent_purchases.length
          ? table([
            { label: "Package", render: function (p) { return p.product_id; } },
            { label: "Coins", num: true, render: function (p) { return num(p.coins); } },
            { label: "Order", render: function (p) { return p.order_id || "-"; } },
            { label: "Date", nowrap: true, render: function (p) { return when(p.created_at); } }
          ], u.recent_purchases)
          : h("p", { class: "muted", text: "This user has not bought any coins." }),
        h("h2", { class: "section-title", text: "Withdrawal requests" }),
        u.recent_withdrawals.length
          ? table([
            { label: "Request", render: function (x) { return h("a", { href: "#withdrawals/" + x.id, text: "#" + x.id }); } },
            { label: "Diamonds", num: true, render: function (x) { return num(x.diamonds); } },
            { label: "Amount", num: true, render: function (x) { return usd(x.usd_amount); } },
            { label: "Status", render: function (x) { return badge(x.status); } },
            { label: "Date", nowrap: true, render: function (x) { return when(x.created_at); } }
          ], u.recent_withdrawals)
          : h("p", { class: "muted", text: "This user has not requested a withdrawal." }),
        h("h2", { class: "section-title", text: "Wallet activity" }),
        u.recent_transactions.length
          ? table([
            { label: "Type", render: function (t) { return humanize(t.type); } },
            { label: "Asset", render: function (t) { return humanize(t.asset); } },
            { label: "Amount", num: true, render: function (t) { return (t.amount > 0 ? "+" : "") + num(t.amount); } },
            { label: "Balance after", num: true, render: function (t) { return num(t.balance_after); } },
            { label: "Note", render: function (t) { return t.description || "-"; } },
            { label: "Date", nowrap: true, render: function (t) { return when(t.created_at); } }
          ], u.recent_transactions)
          : h("p", { class: "muted", text: "No wallet activity yet." }));
    });
    return root;
  }

  // ===========================================================================
  // Coin purchases
  // ===========================================================================
  function viewPurchases() {
    var state = { page: 1, perPage: 25, search: "" };
    var root = h("div");
    var body = h("div");
    root.append(pageHead("Coin purchases", "Coins users have bought with real money."), searchBar(state, "Search by user, order ID or package", load), body);

    function load() {
      run(body, async function () {
        var query = "?page=" + state.page + "&per_page=" + state.perPage + "&search=" + encodeURIComponent(state.search);
        var d = await api("GET", "/purchases" + query);
        var s = d.summary;
        return h("div", null,
          h("div", { class: "strip" },
            statCell("Total coins purchased", s.coins_total),
            statCell("Total purchases", s.purchases_total)),
          s.by_product.length
            ? h("section", { class: "panel" },
              h("div", { class: "panel-head" }, h("h2", { text: "By package" })),
              bars(s.by_product.map(function (p) {
                return { label: p.product_id, value: p.coins, display: num(p.coins) + " coins (" + num(p.purchases) + " sold)" };
              }), "teal"))
            : null,
          h("h2", { class: "section-title", text: "All purchases" }),
          d.purchases.length
            ? table([
              { label: "User", render: function (p) { return userLink(p.user); } },
              { label: "Package", render: function (p) { return p.product_id; } },
              { label: "Coins", num: true, render: function (p) { return num(p.coins); } },
              { label: "Order", render: function (p) { return p.order_id || "-"; } },
              { label: "Status", render: function (p) { return badge(p.status, p.status === "completed" ? "Completed" : null); } },
              { label: "Date", nowrap: true, render: function (p) { return when(p.created_at); } }
            ], d.purchases)
            : emptyState(state.search ? "No purchases match your search" : "No coin purchases yet", state.search ? "Try a different name, order ID or package." : "Purchases will appear here as soon as users buy coins."),
          pager(state, d.total, load));
      });
    }
    load();
    return root;
  }

  // ===========================================================================
  // Withdrawal requests: list
  // ===========================================================================
  var WITHDRAWAL_FILTERS = [
    ["pending", "Pending"], ["approved", "Approved"], ["processing", "Processing"],
    ["completed", "Paid"], ["rejected", "Rejected"], ["all", "All"]
  ];

  function localAmountText(w) {
    if (w.local_amount && w.local_currency) return money(w.local_amount, w.local_currency);
    if (w.live_local_amount && w.live_currency) return "about " + money(w.live_local_amount, w.live_currency);
    return null;
  }

  function viewWithdrawals() {
    var state = { page: 1, perPage: 20, status: "pending" };
    var root = h("div");
    var segments = h("div", { class: "segments", role: "tablist" });
    var body = h("div");
    root.append(pageHead("Withdrawal requests", "Users cashing out their diamonds. You pay them by hand, then update the request.",
      h("button", { class: "btn", type: "button", text: "Refresh", onclick: function () { load(); } })), segments, body);

    function drawSegments() {
      segments.replaceChildren.apply(segments, WITHDRAWAL_FILTERS.map(function (f) {
        return h("button", {
          class: "segment" + (state.status === f[0] ? " active" : ""), type: "button", role: "tab",
          "aria-selected": state.status === f[0] ? "true" : "false", text: f[1],
          onclick: function () { state.status = f[0]; state.page = 1; drawSegments(); load(); }
        });
      }));
    }

    function load() {
      run(body, async function () {
        var query = "?page=" + state.page + "&per_page=" + state.perPage + "&status=" + encodeURIComponent(state.status);
        var d = await api("GET", "/withdrawals" + query);
        if (state.status === "pending") setPendingBadge(d.total);
        if (!d.withdrawals.length) {
          if (state.status === "all") return emptyState("No withdrawal requests yet", "When a user cashes out their diamonds, the request shows up here for you to review and pay.");
          if (state.status === "pending") return emptyState("No pending requests", "You are all caught up. New requests show up here as soon as a user cashes out.");
          return emptyState("Nothing here", "There are no " + (STATUS_TEXT[state.status] || state.status).toLowerCase() + " withdrawal requests.");
        }
        return h("div", null,
          table([
            { label: "Request", render: function (w) { return h("div", null, h("a", { class: "cell-main", href: "#withdrawals/" + w.id, text: "#" + w.id }), h("div", { class: "cell-sub", text: when(w.created_at) })); } },
            { label: "User", render: function (w) { return userCell(w.user); } },
            {
              label: "Amount", num: true, render: function (w) {
                var local = localAmountText(w);
                return h("div", null, h("div", { class: "cell-main", text: usd(w.usd_amount) }), local ? h("div", { class: "cell-sub", text: local }) : null);
              }
            },
            {
              label: "Pay to", render: function (w) {
                var m = w.payment_method;
                return m ? h("div", null, h("div", { text: m.bank_name }), h("div", { class: "cell-sub", text: m.country })) : "No payment method";
              }
            },
            { label: "Status", render: function (w) { return badge(w.status); } },
            { label: "", render: function (w) { return h("a", { class: "btn btn-small", href: "#withdrawals/" + w.id, text: "View details" }); } }
          ], d.withdrawals, { href: function (w) { return "#withdrawals/" + w.id; } }),
          pager(state, d.total, load));
      });
    }
    drawSegments();
    load();
    return root;
  }

  // ===========================================================================
  // Withdrawal request: details
  // ===========================================================================
  var WITHDRAWAL_ACTIONS = {
    approved: { label: "Approve request", cls: "btn btn-primary" },
    processing: { label: "Start processing", cls: "btn" },
    completed: {
      label: "Mark as paid", cls: "btn btn-good",
      confirm: { title: "Mark as paid?", message: "Only do this after you have sent the money. The user is told it was paid, and you can't undo it.", button: "Mark as paid" }
    },
    rejected: {
      label: "Reject and refund diamonds", cls: "btn btn-danger-outline",
      confirm: { title: "Reject this request?", message: "The diamonds go back to the user's wallet and they are told the request was rejected. You can't undo it.", button: "Reject request", danger: true }
    }
  };
  var STEPS = [["pending", "Requested"], ["approved", "Approved"], ["processing", "Processing"], ["completed", "Paid"]];

  function timeline(w) {
    var items = [];
    if (w.status === "rejected") {
      items.push(h("li", { class: "done" }, h("span", { class: "tl-dot" }, icon("check", 14)), h("div", null, h("div", { class: "tl-title", text: "Requested" }), h("div", { class: "tl-sub", text: when(w.created_at) }))));
      items.push(h("li", { class: "rejected" }, h("span", { class: "tl-dot" }, icon("x", 14)), h("div", null, h("div", { class: "tl-title", text: "Rejected" }), h("div", { class: "tl-sub", text: when(w.updated_at) }))));
      return h("ol", { class: "timeline" }, items);
    }
    var currentIndex = STEPS.map(function (s) { return s[0]; }).indexOf(w.status);
    STEPS.forEach(function (step, index) {
      var state = index < currentIndex || w.status === "completed" ? "done" : (index === currentIndex ? "current" : "todo");
      var sub = index === 0 ? when(w.created_at) : (index === currentIndex ? "Updated " + when(w.updated_at) : null);
      items.push(h("li", { class: state },
        h("span", { class: "tl-dot" }, state === "done" ? icon("check", 14) : null),
        h("div", null, h("div", { class: "tl-title", text: step[1] }), sub ? h("div", { class: "tl-sub", text: sub }) : null)));
    });
    return h("ol", { class: "timeline" }, items);
  }

  function payToPanel(w) {
    var m = w.payment_method;
    if (!m) return h("p", { class: "muted", text: "This user has no payment method on file, so there is nowhere to send the money. Reject the request or contact the user." });
    var extra = [];
    if (m.extra_details && typeof m.extra_details === "object") {
      Object.keys(m.extra_details).forEach(function (key) {
        var value = m.extra_details[key];
        if (value !== null && value !== undefined && value !== "") extra.push([humanize(key), String(value)]);
      });
    }
    return kv([
      ["Account name", m.account_name],
      ["Bank", m.bank_name],
      ["Account number", h("span", null, h("span", { class: "mono", text: m.account_number }), " ", copyButton(m.account_number))],
      ["Routing number", m.routing_number],
      ["SWIFT code", m.swift_code],
      ["Country", m.country],
      ["Currency", m.currency]
    ].concat(extra));
  }

  function viewWithdrawalDetail(id) {
    var root = h("div");
    var body = h("div");
    root.append(backLink("#withdrawals", "Withdrawal requests"), body);
    load();

    function load(silent) {
      run(body, async function () {
        var data = await api("GET", "/withdrawals/" + id);
        return detailNode(data.withdrawal);
      }, silent);
    }

    function detailNode(w) {
      var note = h("input", { class: "input", type: "text", id: "wdNote", maxlength: "255", value: w.admin_note || "" });
      var actions = h("div", { class: "action-stack" });

      w.allowed_statuses.forEach(function (status) {
        var action = WITHDRAWAL_ACTIONS[status];
        if (!action) return;
        actions.appendChild(h("button", {
          class: action.cls, type: "button", text: action.label,
          onclick: async function (event) {
            var button = event.currentTarget;
            if (action.confirm) {
              var yes = await confirmDialog({ title: action.confirm.title, message: action.confirm.message, confirmLabel: action.confirm.button, danger: action.confirm.danger });
              if (!yes) return;
            }
            button.disabled = true;
            try {
              await api("POST", "/withdrawals/" + w.id + "/status", { status: status, note: note.value.trim() });
              toast("Request #" + w.id + " is now " + (STATUS_TEXT[status] || status).toLowerCase() + ".");
              refreshPendingBadge();
              load(true);
            } catch (error) {
              toast(error.message, true);
              button.disabled = false;
            }
          }
        }));
      });

      var final = w.allowed_statuses.length === 0;
      var local = w.local_amount && w.local_currency ? money(w.local_amount, w.local_currency) : null;
      var live = w.live_local_amount && w.live_currency ? money(w.live_local_amount, w.live_currency) : null;

      return h("div", null,
        h("div", { class: "page-head" },
          h("div", null, h("h1", { text: "Withdrawal request #" + w.id }), h("p", { class: "sub", text: "Requested " + when(w.created_at) })),
          h("div", { class: "actions" }, badge(w.status))),
        h("div", { class: "two-col split" },
          h("div", null,
            h("section", { class: "panel" },
              h("div", { class: "amount", text: usd(w.usd_amount) }),
              h("div", { class: "amount-lines" },
                live ? h("span", null, "Worth about ", h("strong", { text: live }), " in " + w.live_currency + " at today's rate") : null,
                local ? h("span", null, h("strong", { text: local }), " at the time of the request") : null,
                h("span", { text: num(w.diamonds) + " diamonds at " + money(w.usd_per_diamond, "USD") + " each" })),
              h("hr", { class: "divider" }),
              h("h3", { text: "Pay to" }),
              h("div", { class: "panel-note" }),
              payToPanel(w)),
            h("section", { class: "panel" },
              h("h3", { text: "User" }),
              h("div", { class: "panel-note" }),
              h("div", { class: "user-cell" },
                avatar(w.user),
                h("div", null, h("div", { class: "cell-main" }, userLink(w.user)), h("div", { class: "cell-sub", text: w.user.email }))))),
          h("section", { class: "panel" },
            h("h2", { text: "Progress" }),
            h("div", { class: "panel-note" }),
            timeline(w),
            final
              ? h("div", null,
                h("p", { class: "muted", text: w.status === "completed" ? "This request has been paid. No further changes are possible." : "This request was rejected and the diamonds were refunded. No further changes are possible." }),
                w.admin_note ? h("p", { class: "small", text: "Note: " + w.admin_note }) : null)
              : h("div", null,
                h("div", { class: "field" },
                  h("label", { for: "wdNote", text: "Note for the user (optional)" }),
                  note,
                  h("div", { class: "hint", text: "Shown to the user, for example a transfer reference or the reason for a rejection." })),
                actions))));
    }
    return root;
  }

  // ===========================================================================
  // Live streams
  // ===========================================================================
  function viewStreams() {
    var state = { page: 1, perPage: 25, status: "active" };
    var root = h("div");
    var segments = h("div", { class: "segments", role: "tablist" });
    var body = h("div");
    var filters = [["active", "Active"], ["live", "Live only"], ["ended", "Ended"], ["all", "All"]];
    root.append(pageHead("Live streams", "Watch what is on air and end a stream if you need to.",
      h("button", { class: "btn", type: "button", text: "Refresh", onclick: function () { load(); } })), segments, body);

    function drawSegments() {
      segments.replaceChildren.apply(segments, filters.map(function (f) {
        return h("button", {
          class: "segment" + (state.status === f[0] ? " active" : ""), type: "button", role: "tab",
          "aria-selected": state.status === f[0] ? "true" : "false", text: f[1],
          onclick: function () { state.status = f[0]; state.page = 1; drawSegments(); load(); }
        });
      }));
    }

    function load(silent) {
      run(body, async function () {
        var query = "?page=" + state.page + "&per_page=" + state.perPage + "&status=" + encodeURIComponent(state.status);
        var d = await api("GET", "/live-streams" + query);
        if (!d.streams.length) {
          return emptyState(state.status === "ended" ? "No ended streams" : "Nothing is on air", state.status === "ended" ? "Streams that finish will be listed here." : "Active streams show up here, and this list refreshes by itself.");
        }
        return h("div", null,
          table([
            { label: "Stream", render: function (s) { return h("div", null, h("div", { class: "cell-main", text: s.title }), h("div", { class: "cell-sub", text: "#" + s.id })); } },
            { label: "Host", render: function (s) { return userCell(s.host); } },
            { label: "Status", render: function (s) { return badge(s.status); } },
            { label: "Viewers", num: true, render: function (s) { return num(s.viewer_count); } },
            { label: "Likes", num: true, render: function (s) { return num(s.like_count); } },
            { label: "Started", nowrap: true, render: function (s) { return when(s.started_at); } },
            {
              label: "", render: function (s) {
                if (s.status === "ended") return h("span", { class: "muted small", text: "Ended " + when(s.ended_at) });
                return h("button", {
                  class: "btn btn-danger-outline btn-small", type: "button", text: "End stream",
                  onclick: async function (event) {
                    var button = event.currentTarget;
                    var yes = await confirmDialog({
                      title: "End this stream?", message: "\"" + s.title + "\" will stop for the host and everyone watching. The host is told an administrator ended it.",
                      confirmLabel: "End stream", danger: true
                    });
                    if (!yes) return;
                    button.disabled = true;
                    try {
                      await api("POST", "/live-streams/" + s.id + "/end");
                      toast("Stream #" + s.id + " ended.");
                      load();
                    } catch (error) {
                      toast(error.message, true);
                      button.disabled = false;
                    }
                  }
                });
              }
            }
          ], d.streams),
          pager(state, d.total, load));
      }, silent);
    }
    drawSegments();
    load();

    // Keep the list fresh while someone watches the active streams
    refreshTimer = setInterval(function () {
      if (!document.body.contains(root)) { stopTimer(); return; }
      if (state.status === "active" || state.status === "live") load(true);
    }, 15000);
    return root;
  }

  // ===========================================================================
  // Prices and settings
  // ===========================================================================
  function liveRatesPanel(rates) {
    if (rates.available) {
      return h("section", { class: "panel" },
        h("div", { class: "panel-head" }, h("h2", { text: "Currency conversion" }), h("span", { class: "badge good", text: "Automatic" })),
        h("p", { class: "panel-note", text: "Withdrawal amounts are converted into each user's own currency using live market rates, for " + num(rates.currencies) + " currencies worldwide. There is nothing to set up or keep updated." }),
        h("p", { class: "small muted" },
          rates.provider_updated_at ? "Rates last updated " + when(rates.provider_updated_at) + ". " : "",
          h("a", { href: rates.attribution_url, target: "_blank", rel: "noopener noreferrer", text: "Rates by Exchange Rate API" }), "."));
    }
    return h("section", { class: "panel" },
      h("div", { class: "panel-head" }, h("h2", { text: "Currency conversion" }), h("span", { class: "badge warn", text: "Rates unavailable" })),
      h("p", { class: "panel-note", text: "Live exchange rates could not be loaded just now. Withdrawals still work, but local-currency amounts will be missing until the rates load again. The server tries again automatically." }));
  }

  function viewSettings() {
    var root = h("div");
    var body = h("div");
    root.append(pageHead("Prices and settings", "Changes apply straight away, with no app update."), body);

    run(body, async function () {
      var d = await api("GET", "/settings");
      var inputs = {};
      var fields = d.settings.map(function (s) {
        var input = h("input", { class: "input", type: "text", id: "set_" + s.name, value: s.value, inputmode: s.kind === "int" ? "numeric" : "decimal" });
        inputs[s.name] = input;
        return h("div", { class: "field" },
          h("label", { for: "set_" + s.name, text: s.label }),
          input,
          h("div", { class: "hint", text: s.help + " Default: " + s.default + "." }));
      });
      var save = h("button", {
        class: "btn btn-primary", type: "button", text: "Save changes",
        onclick: async function () {
          save.disabled = true;
          try {
            var payload = {};
            Object.keys(inputs).forEach(function (name) { payload[name] = inputs[name].value.trim(); });
            await api("PUT", "/settings", { settings: payload });
            toast("Settings saved.");
            navigate();
          } catch (error) {
            toast(error.message, true);
            save.disabled = false;
          }
        }
      });
      return h("div", null,
        h("section", { class: "panel" },
          h("div", { class: "panel-head" }, h("h2", { text: "Rates and limits" })),
          h("div", { class: "form-grid" }, fields),
          save),
        liveRatesPanel(d.live_rates));
    });
    return root;
  }

  // ===========================================================================
  // Coin packages
  // ===========================================================================
  function viewPackages() {
    var root = h("div");
    var body = h("div");
    root.append(pageHead("Coin packages", "How many coins each store product gives."), body);

    run(body, async function () {
      var d = await api("GET", "/coin-packages");

      var rows = d.packages.map(function (p) {
        var coins = h("input", { class: "input narrow", type: "text", inputmode: "numeric", value: String(p.coins), "aria-label": "Coins for " + p.product_id });
        var order = h("input", { class: "input narrow", type: "text", inputmode: "numeric", value: String(p.sort_order), "aria-label": "Order for " + p.product_id });
        var active = h("input", { type: "checkbox", checked: p.is_active, "aria-label": p.product_id + " is active" });
        var save = h("button", {
          class: "btn btn-small btn-primary", type: "button", text: "Save",
          onclick: async function () {
            save.disabled = true;
            try {
              await api("PUT", "/coin-packages/" + p.id, { coins: coins.value.trim(), sort_order: order.value.trim(), is_active: active.checked });
              toast("Package " + p.product_id + " saved.");
              navigate();
            } catch (error) {
              toast(error.message, true);
              save.disabled = false;
            }
          }
        });
        return { p: p, coins: coins, order: order, active: active, save: save };
      });

      var productId = h("input", { class: "input", type: "text", id: "newProduct", maxlength: "100", placeholder: "coins_500" });
      var newCoins = h("input", { class: "input", type: "text", id: "newCoins", inputmode: "numeric", placeholder: "500" });
      var add = h("button", {
        class: "btn btn-primary", type: "button", text: "Add package",
        onclick: async function () {
          add.disabled = true;
          try {
            await api("POST", "/coin-packages", { product_id: productId.value.trim(), coins: newCoins.value.trim() });
            toast("Package added.");
            navigate();
          } catch (error) {
            toast(error.message, true);
            add.disabled = false;
          }
        }
      });

      return h("div", null,
        h("p", { class: "panel-note", text: "What users pay for a package is set in Google Play Console. Here you choose how many coins each product gives. Product IDs must match the ones in Play Console, and packages that are not active are hidden from the app." }),
        rows.length
          ? table([
            { label: "Product ID", render: function (r) { return h("span", { class: "mono", text: r.p.product_id }); } },
            { label: "Coins", render: function (r) { return r.coins; } },
            { label: "Display order", render: function (r) { return r.order; } },
            { label: "Active", render: function (r) { return r.active; } },
            { label: "", render: function (r) { return r.save; } }
          ], rows)
          : emptyState("No packages yet", "Add your first package below."),
        h("section", { class: "panel" },
          h("div", { class: "panel-head" }, h("h2", { text: "Add a package" })),
          h("div", { class: "form-grid" },
            h("div", { class: "field" }, h("label", { for: "newProduct", text: "Product ID" }), productId, h("div", { class: "hint", text: "Letters, numbers, dots, dashes and underscores." })),
            h("div", { class: "field" }, h("label", { for: "newCoins", text: "Coins" }), newCoins)),
          add));
    });
    return root;
  }

  // ===========================================================================
  // Gift items: the admin sets the price of each gift (in coins)
  // ===========================================================================
  function viewGiftItems() {
    var root = h("div");
    var body = h("div");
    root.append(pageHead("Gift items", "The gifts people send during a live. Each one has its own price in coins."), body);

    run(body, async function () {
      var d = await api("GET", "/gift-items");

      var rows = d.items.map(function (item) {
        var name = h("input", { class: "input", type: "text", maxlength: "40", value: item.name, "aria-label": "Name of " + item.code });
        var cost = h("input", { class: "input narrow", type: "text", inputmode: "numeric", value: String(item.coin_cost), "aria-label": "Price in coins of " + item.name });
        var order = h("input", { class: "input narrow", type: "text", inputmode: "numeric", value: String(item.sort_order), "aria-label": "Order of " + item.name });
        var active = h("input", { type: "checkbox", checked: item.is_active, "aria-label": item.name + " is shown in the app" });
        var save = h("button", {
          class: "btn btn-small btn-primary", type: "button", text: "Save",
          onclick: async function () {
            save.disabled = true;
            try {
              await api("PUT", "/gift-items/" + item.id, { name: name.value.trim(), coin_cost: cost.value.trim(), sort_order: order.value.trim(), is_active: active.checked });
              toast(item.name + " saved.");
              navigate();
            } catch (error) {
              toast(error.message, true);
              save.disabled = false;
            }
          }
        });
        return { item: item, name: name, cost: cost, order: order, active: active, save: save };
      });

      return h("div", null,
        h("p", { class: "panel-note", text: "Set each gift's price in coins. People pay it with coins (or with diamonds at the rate under Prices and settings: 1 diamond = " + d.diamond_to_coins + " coins right now), or send gifts they already own. The person who receives a gift earns diamonds from its coin value. Gifts that are not shown disappear from the app. The picture of each gift is built into the app." }),
        table([
          { label: "Item", render: function (r) { return h("span", { class: "mono", text: r.item.code }); } },
          { label: "Name", render: function (r) { return r.name; } },
          { label: "Price (coins)", render: function (r) { return r.cost; } },
          { label: "Display order", render: function (r) { return r.order; } },
          { label: "Shown in app", render: function (r) { return r.active; } },
          { label: "", render: function (r) { return r.save; } }
        ], rows));
    });
    return root;
  }

  // ===========================================================================
  // App update: the "new version available" prompt
  // ===========================================================================
  // Asks for the Play Store link and the newest version number. Resolves with {url, version} or null.
  function updateDialog(current) {
    return new Promise(function (resolve) {
      var previous = document.activeElement;
      var url = h("input", { class: "input", type: "url", id: "updUrl", placeholder: "https://play.google.com/store/apps/details?id=...", value: current.url || "" });
      var version = h("input", { class: "input", type: "text", id: "updVersion", inputmode: "numeric", placeholder: "e.g. 12", value: current.version ? String(current.version) : "" });
      var errorBox = h("div", { class: "modal-error", hidden: true, role: "alert" });
      var cancel = h("button", { class: "btn", type: "button", text: "Cancel" });
      var ok = h("button", { class: "btn btn-primary", type: "button", text: "Turn on" });
      var overlay = h("div", { class: "modal-overlay" },
        h("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-label": "Turn on the update prompt" },
          h("h2", { text: "Turn on the update prompt" }),
          h("p", { text: "Paste the Play Store link of the app. People open it with the Update button." }),
          errorBox,
          h("div", { class: "field" }, h("label", { for: "updUrl", text: "Play Store link" }), url),
          h("div", { class: "field" }, h("label", { for: "updVersion", text: "Newest version number (build number)" }), version,
            h("div", { class: "hint", text: "The number after the + in the app version, for example 12 for 1.0.3+12. People already on this number or higher never see the prompt." })),
          h("div", { class: "modal-actions" }, cancel, ok)));
      var busy = false;
      function close(result) {
        document.removeEventListener("keydown", onKey);
        overlay.remove();
        if (previous && previous.focus) previous.focus();
        resolve(result);
      }
      function onKey(event) { if (event.key === "Escape" && !busy) close(null); }
      cancel.addEventListener("click", function () { if (!busy) close(null); });
      ok.addEventListener("click", async function () {
        if (busy) return;
        busy = true; ok.disabled = true; errorBox.hidden = true;
        try {
          var n = parseInt(version.value.trim(), 10);
          var d = await api("PUT", "/app-update", { url: url.value.trim(), version: isNaN(n) ? 0 : n, enabled: true });
          close(d);
        } catch (error) {
          errorBox.textContent = error.message; errorBox.hidden = false;
          busy = false; ok.disabled = false;
        }
      });
      document.addEventListener("keydown", onKey);
      document.body.appendChild(overlay);
      url.focus();
    });
  }

  function viewAppUpdate() {
    var root = h("div");
    var body = h("div");
    root.append(pageHead("App update", "Show people a \"new version available\" prompt. It appears when they open the app and while they use it."), body);

    run(body, async function () {
      var d = await api("GET", "/app-update");
      var toggle = h("input", { type: "checkbox", id: "updEnabled", checked: d.enabled, "aria-label": "Show the update prompt" });
      var url = h("input", { class: "input", type: "url", id: "updPageUrl", value: d.url, placeholder: "https://play.google.com/store/apps/details?id=..." });
      var version = h("input", { class: "input narrow", type: "text", id: "updPageVersion", inputmode: "numeric", value: d.version ? String(d.version) : "" });
      var save = h("button", { class: "btn btn-primary", type: "button", text: "Save" });

      toggle.addEventListener("change", async function () {
        toggle.disabled = true;
        try {
          if (toggle.checked) {
            var saved = await updateDialog({ url: url.value.trim() || d.url, version: parseInt(version.value, 10) || d.version });
            if (!saved) { toggle.checked = false; toggle.disabled = false; return; }
            toast("The update prompt is on.");
          } else {
            await api("PUT", "/app-update", { enabled: false });
            toast("The update prompt is off.");
          }
          navigate();
        } catch (error) {
          toast(error.message, true);
          toggle.checked = !toggle.checked;
          toggle.disabled = false;
        }
      });
      save.addEventListener("click", async function () {
        save.disabled = true;
        try {
          var n = parseInt(version.value.trim(), 10);
          await api("PUT", "/app-update", { url: url.value.trim(), version: isNaN(n) ? 0 : n });
          toast("Saved.");
          navigate();
        } catch (error) {
          toast(error.message, true);
          save.disabled = false;
        }
      });

      return h("section", { class: "panel" },
        h("div", { class: "panel-head" }, h("h2", { text: "Update prompt" }), h("label", { class: "inline-check", for: "updEnabled" }, toggle, h("span", { text: d.enabled ? "On" : "Off" }))),
        h("p", { class: "panel-note", text: "When it is on, everyone using an older version sees \"New version available\" with an Update button (opens the link below) and a Skip button (it comes back the next time the app opens). Once someone installs the newest version, they never see it again." }),
        h("div", { class: "form-grid" },
          h("div", { class: "field" }, h("label", { for: "updPageUrl", text: "Play Store link" }), url),
          h("div", { class: "field" }, h("label", { for: "updPageVersion", text: "Newest version number" }), version,
            h("div", { class: "hint", text: "The build number after the + in the app version (1.0.3+12 is 12)." }))),
        h("div", { class: "form-actions" }, save));
    });
    return root;
  }

  // ===========================================================================
  // Layouts: how the pictures are arranged on a live, for each number of people
  // ===========================================================================
  var LAYOUT_NAMES = {
    side: "Side by side", pip: "Picture in picture", column: "Host + guests stacked", top: "Host on top",
    equal: "Equal grid", host_grid: "Host + grid (empty spaces stay)"
  };

  // The same rules as the app (lib/widget/common_widgets.dart, LiveStageGrid). Boxes are fractions of the frame.
  function layoutBoxes(count, mode) {
    var g = 0.02, full = { x: 0, y: 0, w: 1, h: 1 }, boxes = [], blanks = [], i;
    if (count === 2) {
      if (mode === "pip") return { boxes: [full, { x: 0.64, y: 0.66, w: 0.33, h: 0.28 }], blanks: [] };
      return { boxes: [{ x: 0, y: 0, w: 0.49, h: 1 }, { x: 0.51, y: 0, w: 0.49, h: 1 }], blanks: [] };
    }
    if (mode === "equal") {
      var cols = count <= 4 ? 2 : 3, rows = Math.ceil(count / cols);
      var w = (1 - (cols - 1) * g) / cols, hh = (1 - (rows - 1) * g) / rows;
      for (i = 0; i < count; i++) boxes.push({ x: (i % cols) * (w + g), y: Math.floor(i / cols) * (hh + g), w: w, h: hh });
      return { boxes: boxes, blanks: [] };
    }
    if (mode === "top") {
      var k = count - 1, kw = (1 - (k - 1) * g) / k;
      boxes.push({ x: 0, y: 0, w: 1, h: 0.58 });
      for (i = 0; i < k; i++) boxes.push({ x: i * (kw + g), y: 0.6, w: kw, h: 0.4 });
      return { boxes: boxes, blanks: [] };
    }
    var hw = (1 - g) / 2, gx = hw + g, gw = 1 - gx;
    boxes.push({ x: 0, y: 0, w: hw, h: 1 });
    if (count === 3) {
      boxes.push({ x: gx, y: 0, w: gw, h: 0.49 }, { x: gx, y: 0.51, w: gw, h: 0.49 });
      return { boxes: boxes, blanks: [] };
    }
    var cw = (gw - g) / 2, rh = (1 - 3 * g) / 4;
    for (i = 0; i < 8; i++) {
      var slot = { x: gx + (i % 2) * (cw + g), y: Math.floor(i / 2) * (rh + g), w: cw, h: rh };
      if (i < count - 1) boxes.push(slot); else blanks.push(slot);
    }
    return { boxes: boxes, blanks: blanks };
  }

  function layoutPreview(count, mode) {
    var d = layoutBoxes(count, mode);
    var frame = h("div", { class: "lay-frame" });
    function place(b, cls) {
      var el = h("div", { class: cls });
      el.style.left = (b.x * 100) + "%"; el.style.top = (b.y * 100) + "%";
      el.style.width = (b.w * 100) + "%"; el.style.height = (b.h * 100) + "%";
      frame.appendChild(el);
    }
    d.boxes.forEach(function (b, i) { place(b, "lay-box" + (i === 0 ? " host" : "")); });
    d.blanks.forEach(function (b) { place(b, "lay-box blank"); });
    return frame;
  }

  function viewLayouts() {
    var root = h("div");
    var body = h("div");
    root.append(pageHead("Layouts", "Choose how the pictures are arranged on a live, for each number of people. The host always has the big picture and everything stays inside the frame. Applies to every live at once."), body);

    run(body, async function () {
      var d = await api("GET", "/layouts");
      var chosen = Object.assign({}, d.layouts);
      var cards = [];

      Object.keys(d.choices).sort(function (a, b) { return a - b; }).forEach(function (count) {
        var options = h("div", { class: "lay-options" });
        function draw() {
          options.replaceChildren.apply(options, d.choices[count].map(function (mode) {
            return h("button", {
              class: "lay-option" + (chosen[count] === mode ? " selected" : ""), type: "button",
              "aria-pressed": chosen[count] === mode ? "true" : "false",
              onclick: function () { chosen[count] = mode; draw(); }
            }, layoutPreview(Number(count), mode), h("span", { text: LAYOUT_NAMES[mode] || mode }));
          }));
        }
        draw();
        cards.push(h("section", { class: "panel lay-card" }, h("h2", { text: count + " people on stage" }), options));
      });

      var save = h("button", {
        class: "btn btn-primary", type: "button", text: "Save layouts",
        onclick: async function () {
          save.disabled = true;
          try {
            await api("PUT", "/layouts", { layouts: chosen });
            toast("Layouts saved.");
          } catch (error) {
            toast(error.message, true);
          }
          save.disabled = false;
        }
      });
      return h("div", null, h("div", { class: "lay-grid" }, cards), h("div", { class: "form-actions" }, save),
        h("p", { class: "panel-note", text: "With \"Host + grid\", free spaces stay empty until more people join. Phones pick up a change the next time they open a live." }));
    });
    return root;
  }

  // ===========================================================================
  // Credit user (manually add coins to a user's wallet)
  // ===========================================================================
  // Asks for the number of coins. Shows an error inside the dialog if the server refuses.
  // Resolves with the server answer after a successful credit, or null if cancelled.
  function creditDialog(user) {
    return new Promise(function (resolve) {
      var previous = document.activeElement;
      var input = h("input", { class: "input", type: "number", min: "1", step: "1", inputmode: "numeric", placeholder: "e.g. 100", id: "creditCoins" });
      var errorBox = h("div", { class: "modal-error", hidden: true, role: "alert" });
      var cancel = h("button", { class: "btn", type: "button", text: "Cancel" });
      var ok = h("button", { class: "btn btn-primary", type: "button", text: "Credit" });
      var card = h("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-label": "Credit @" + user.username },
        h("h2", { text: "Credit @" + user.username }),
        h("p", { text: "@" + user.username + " currently has " + num(user.coins) + " coins." }),
        errorBox,
        h("div", { class: "field" }, h("label", { for: "creditCoins", text: "Number of coins" }), input),
        h("div", { class: "modal-actions" }, cancel, ok));
      var overlay = h("div", { class: "modal-overlay" }, card);
      var busy = false;

      function close(result) {
        document.removeEventListener("keydown", onKey);
        overlay.remove();
        if (previous && previous.focus) previous.focus();
        resolve(result);
      }
      function onKey(event) { if (event.key === "Escape" && !busy) close(null); }

      function showSuccess(coins, data) {
        card.replaceChildren(h("div", { class: "modal-success" },
          h("div", { class: "tick" }, icon("check", 28)),
          h("h2", { text: "Coins credited" }),
          h("p", { text: num(coins) + " coins were added to @" + user.username + ". New balance: " + num(data.coins) + " coins." }),
          h("div", { class: "modal-actions" }, (function () {
            var done = h("button", { class: "btn btn-primary", type: "button", text: "Done" });
            done.addEventListener("click", function () { close(data); });
            setTimeout(function () { done.focus(); }, 0);
            return done;
          })())));
      }

      async function submit() {
        if (busy) return;
        var text = input.value.trim();
        if (!/^[0-9]+$/.test(text) || Number(text) < 1) {
          errorBox.textContent = "Enter a whole number of coins, 1 or more.";
          errorBox.hidden = false;
          input.focus();
          return;
        }
        busy = true;
        ok.disabled = true;
        cancel.disabled = true;
        ok.textContent = "Crediting...";
        errorBox.hidden = true;
        try {
          var data = await api("POST", "/users/" + user.id + "/credit-coins", { coins: Number(text) });
          showSuccess(Number(text), data);
        } catch (error) {
          errorBox.textContent = error.message;
          errorBox.hidden = false;
          ok.disabled = false;
          cancel.disabled = false;
          ok.textContent = "Credit";
        }
        busy = false;
      }

      cancel.addEventListener("click", function () { close(null); });
      ok.addEventListener("click", submit);
      input.addEventListener("keydown", function (event) { if (event.key === "Enter") { event.preventDefault(); submit(); } });
      overlay.addEventListener("click", function (event) { if (event.target === overlay && !busy) close(null); });
      document.addEventListener("keydown", onKey);
      document.body.appendChild(overlay);
      input.focus();
    });
  }

  function viewCreditUser() {
    var state = { page: 1, perPage: 25, search: "" };
    var root = h("div");
    var body = h("div");
    root.append(pageHead("Credit user", "Find a user and add coins to their wallet."), searchBar(state, "Search by username, email or ID", load), body);

    function load() {
      run(body, async function () {
        var query = "?page=" + state.page + "&per_page=" + state.perPage + "&search=" + encodeURIComponent(state.search);
        var d = await api("GET", "/users" + query);
        if (!d.users.length) {
          return emptyState(state.search ? "No users match your search" : "No users yet", state.search ? "Try a different username, email or ID." : "People will appear here after they sign up.");
        }
        return h("div", null,
          table([
            { label: "User", render: userCell },
            { label: "Coins", num: true, render: function (u) { return num(u.coins); } },
            { label: "", render: function (u) {
              return h("button", {
                class: "btn btn-primary btn-small", type: "button", text: "Credit", disabled: !u.is_active,
                title: u.is_active ? null : "This account is disabled",
                onclick: async function () {
                  var result = await creditDialog(u);
                  if (result) load();
                }
              });
            } }
          ], d.users),
          pager(state, d.total, load));
      });
    }
    load();
    return root;
  }

  // ===========================================================================
  // Reports about live streams
  // ===========================================================================
  var REPORT_FILTERS = [["new", "New"], ["suspended", "Suspended"], ["dismissed", "Dismissed"], ["all", "All"]];

  function viewReports() {
    var state = { page: 1, perPage: 20, status: "new" };
    var root = h("div");
    var segments = h("div", { class: "segments", role: "tablist" });
    var body = h("div");
    root.append(pageHead("Reports", "Lives reported by viewers, and people reported by their host. Suspending logs the person out and ends their live.",
      h("button", { class: "btn", type: "button", text: "Refresh", onclick: function () { load(); } })), segments, body);

    function drawSegments() {
      segments.replaceChildren.apply(segments, REPORT_FILTERS.map(function (f) {
        return h("button", {
          class: "segment" + (state.status === f[0] ? " active" : ""), type: "button", role: "tab",
          "aria-selected": state.status === f[0] ? "true" : "false", text: f[1],
          onclick: function () { state.status = f[0]; state.page = 1; drawSegments(); load(); }
        });
      }));
    }

    function actions(r) {
      var cells = [];
      var done = function () { load(true); };
      if (r.status === "new" && r.target.is_active) cells.push(suspendButton(Object.assign({}, r.target), done));
      if (!r.target.is_active) cells.push(suspendButton(r.target, done));
      if (r.status === "new" && r.stream_status !== "ended") {
        cells.push(h("button", {
          class: "btn btn-small", type: "button", text: "End live",
          onclick: async function (event) {
            var button = event.currentTarget;
            var yes = await confirmDialog({ title: "End this live?", message: "The stream stops for the host and everyone watching.", confirmLabel: "End live", danger: true });
            if (!yes) return;
            button.disabled = true;
            try {
              await api("POST", "/live-streams/" + r.stream_id + "/end");
              toast("Stream #" + r.stream_id + " ended.");
              load(true);
            } catch (error) { toast(error.message, true); button.disabled = false; }
          }
        }));
      }
      if (r.status === "new") {
        cells.push(h("button", {
          class: "btn btn-small", type: "button", text: "Dismiss",
          onclick: async function (event) {
            event.currentTarget.disabled = true;
            try { await api("POST", "/reports/" + r.id + "/dismiss"); load(true); } catch (error) { toast(error.message, true); event.currentTarget.disabled = false; }
          }
        }));
      }
      cells.push(h("a", { class: "btn btn-small", href: "#users/" + r.target.id, text: "View user" }));
      return h("div", { class: "row-actions" }, cells);
    }

    function load(silent) {
      run(body, async function () {
        var query = "?page=" + state.page + "&per_page=" + state.perPage + "&status=" + encodeURIComponent(state.status);
        var d = await api("GET", "/reports" + query);
        setReportsBadge(d.new_count || 0);
        if (!d.reports.length) {
          return emptyState(state.status === "new" ? "No new reports" : "Nothing here", state.status === "new" ? "When someone reports a live, it shows up here." : "There are no reports in this list.");
        }
        return h("div", null,
          table([
            { label: "Reported person", render: function (r) { return h("div", null, userCell(r.target), h("div", { class: "cell-sub", text: r.about_host ? "The host (live reported by a viewer)" : "A viewer or guest (reported by the host)" })); } },
            { label: "From", render: function (r) { return "@" + r.reporter.username; } },
            {
              label: "Reason", render: function (r) {
                return h("div", null, h("div", { class: "cell-main", text: humanize(r.reason) }), h("div", { class: "cell-sub", text: r.details }));
              }
            },
            { label: "Sent", nowrap: true, render: function (r) { return when(r.created_at); } },
            { label: "Status", render: function (r) { return badge(r.status); } },
            { label: "", render: actions }
          ], d.reports),
          pager(state, d.total, load));
      }, silent);
    }
    drawSegments();
    load();
    return root;
  }

  // ===========================================================================
  // Navigation and routing
  // ===========================================================================
  var NAV = [
    { key: "overview", label: "Overview", icon: "overview" },
    { key: "users", label: "Users", icon: "users" },
    { key: "credit", label: "Credit user", icon: "coins" },
    { key: "purchases", label: "Coin purchases", icon: "coins" },
    { key: "withdrawals", label: "Withdrawal requests", icon: "withdrawals", badge: true },
    { key: "streams", label: "Live streams", icon: "streams" },
    { key: "reports", label: "Reports", icon: "reports", badgeId: "reportsBadge" },
    { group: "Configuration" },
    { key: "settings", label: "Prices and settings", icon: "settings" },
    { key: "packages", label: "Coin packages", icon: "packages" },
    { key: "gifts", label: "Gift items", icon: "packages" },
    { key: "layouts", label: "Layouts", icon: "layouts" },
    { key: "update", label: "App update", icon: "update" }
  ];

  var ROUTES = {
    overview: function () { return viewOverview(); },
    users: function (arg) { return arg ? viewUserDetail(arg) : viewUsers(); },
    credit: function () { return viewCreditUser(); },
    purchases: function () { return viewPurchases(); },
    withdrawals: function (arg) { return arg ? viewWithdrawalDetail(arg) : viewWithdrawals(); },
    streams: function () { return viewStreams(); },
    reports: function () { return viewReports(); },
    settings: function () { return viewSettings(); },
    packages: function () { return viewPackages(); },
    gifts: function () { return viewGiftItems(); },
    layouts: function () { return viewLayouts(); },
    update: function () { return viewAppUpdate(); }
  };

  function buildNav() {
    NAV.forEach(function (item) {
      if (item.group) {
        navBox.appendChild(h("div", { class: "nav-group", text: item.group }));
        return;
      }
      navBox.appendChild(h("a", { class: "side-link", href: "#" + item.key, "data-key": item.key },
        icon(item.icon), h("span", { class: "label", text: item.label }),
        item.badge ? h("span", { class: "nav-badge", id: "pendingBadge", hidden: true, "aria-label": "pending requests" }) : null,
        item.badgeId ? h("span", { class: "nav-badge", id: item.badgeId, hidden: true, "aria-label": "new reports" }) : null));
    });
    var logout = document.getElementById("logoutBtn");
    logout.appendChild(icon("logout"));
    logout.appendChild(h("span", { class: "label", text: "Log out" }));
  }

  function setMenu(open) {
    document.body.classList.toggle("nav-open", open);
    menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
    menuBtn.setAttribute("aria-label", open ? "Close menu" : "Open menu");
  }

  function navigate() {
    stopTimer();
    setMenu(false);
    var parts = (window.location.hash || "#overview").slice(1).split("/");
    var key = ROUTES[parts[0]] ? parts[0] : "overview";
    var arg = parts[1] && /^[0-9]+$/.test(parts[1]) ? parts[1] : null;
    navBox.querySelectorAll(".side-link").forEach(function (link) {
      var active = link.getAttribute("data-key") === key;
      link.classList.toggle("active", active);
      if (active) {
        link.setAttribute("aria-current", "page");
        mobileTitle.textContent = link.querySelector(".label").textContent;
      } else {
        link.removeAttribute("aria-current");
      }
    });
    view.replaceChildren(ROUTES[key](arg));
    window.scrollTo(0, 0);
  }

  // Clicking the page you are already on reloads it
  navBox.addEventListener("click", function (event) {
    var link = event.target.closest("a");
    if (!link) return;
    if (link.getAttribute("href") === (window.location.hash || "#overview")) {
      event.preventDefault();
      navigate();
    } else {
      setMenu(false);
    }
  });

  menuBtn.addEventListener("click", function () { setMenu(!document.body.classList.contains("nav-open")); });
  scrim.addEventListener("click", function () { setMenu(false); });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && document.body.classList.contains("nav-open")) {
      setMenu(false);
      menuBtn.focus();
    }
  });

  document.getElementById("logoutBtn").addEventListener("click", async function () {
    try { await api("POST", "/logout"); } catch (error) { /* going to the sign-in page anyway */ }
    window.location.href = "/admin/login";
  });

  buildNav();
  api("GET", "/me")
    .then(function (d) { document.getElementById("adminEmail").textContent = d.email; })
    .catch(function () { /* a 401 already sends the browser to the sign-in page */ });
  refreshPendingBadge();
  setInterval(refreshPendingBadge, 60000);

  window.addEventListener("hashchange", navigate);
  navigate();
})();
