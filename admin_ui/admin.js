(function () {
  "use strict";

  const API = "/admin/api";
  const view = document.getElementById("view");
  const nav = document.getElementById("nav");
  const toastBox = document.getElementById("toast");
  let refreshTimer = null;
  let toastTimer = null;

  // ===========================================================================
  // Small helpers (everything is built with textContent, never innerHTML)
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
    const el = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        const value = attrs[key];
        if (value === null || value === undefined || value === false) return;
        if (key === "class") el.className = value;
        else if (key === "text") el.textContent = value;
        else if (key === "value") el.value = value;
        else if (key === "checked") el.checked = true;
        else if (key.slice(0, 2) === "on" && typeof value === "function") el.addEventListener(key.slice(2), value);
        else el.setAttribute(key, value === true ? "" : value);
      });
    }
    for (let i = 2; i < arguments.length; i++) append(el, arguments[i]);
    return el;
  }

  async function api(method, path, body) {
    const options = {
      method: method,
      credentials: "same-origin",
      headers: { "Accept": "application/json", "X-Requested-With": "XMLHttpRequest" }
    };
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    const response = await fetch(API + path, options);
    let json = null;
    try { json = await response.json(); } catch (error) { json = null; }
    if (response.status === 401) {
      window.location.href = "/admin/login";
      throw new Error("Please log in again.");
    }
    if (!response.ok || !json || json.success === false) {
      throw new Error((json && json.message) || "Request failed.");
    }
    return json.data;
  }

  const numberFormat = new Intl.NumberFormat();
  function num(value) { return numberFormat.format(Number(value || 0)); }
  function usd(value) {
    return "$" + Number(value || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  function when(value) { return value ? new Date(value).toLocaleString() : "-"; }
  function orDash(value) { return value === null || value === undefined || value === "" ? "-" : value; }

  function toast(message, isError) {
    toastBox.textContent = message;
    toastBox.className = "toast" + (isError ? " error" : "");
    toastBox.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { toastBox.hidden = true; }, isError ? 6000 : 3000);
  }

  // Shows "Loading..." in a container, then the node the task returns (or the error)
  async function run(container, task, silent) {
    if (!silent) container.replaceChildren(h("p", { class: "muted", text: "Loading..." }));
    try {
      const node = await task();
      container.replaceChildren(node);
    } catch (error) {
      container.replaceChildren(h("div", { class: "card error", text: error.message }));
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
  const STATUS_CLASS = {
    pending: "warn", approved: "info", processing: "info", completed: "good", rejected: "bad",
    live: "good", created: "warn", ended: "", active: "good", disabled: "bad"
  };

  function badge(text) {
    return h("span", { class: "badge " + (STATUS_CLASS[text] || ""), text: text });
  }

  function stat(label, value, sub) {
    return h("div", { class: "stat" },
      h("div", { class: "stat-label", text: label }),
      h("div", { class: "stat-value", text: value }),
      sub ? h("div", { class: "stat-sub", text: sub }) : null);
  }

  function table(columns, rows, emptyText) {
    if (!rows.length) return h("p", { class: "muted", text: emptyText || "Nothing to show." });
    return h("div", { class: "table-wrap" },
      h("table", null,
        h("thead", null,
          h("tr", null, columns.map(function (c) { return h("th", { class: c.num ? "num" : null, text: c.label }); }))),
        h("tbody", null,
          rows.map(function (row) {
            return h("tr", null, columns.map(function (c) {
              return h("td", { class: c.num ? "num" : (c.nowrap ? "nowrap" : null) }, c.render(row));
            }));
          }))));
  }

  function pager(state, total, reload) {
    const pages = Math.max(1, Math.ceil(total / state.perPage));
    return h("div", { class: "pager" },
      h("button", {
        class: "btn", type: "button", text: "Previous", disabled: state.page <= 1,
        onclick: function () { state.page -= 1; reload(); }
      }),
      h("span", { class: "muted small", text: "Page " + state.page + " of " + pages + " (" + num(total) + " total)" }),
      h("button", {
        class: "btn", type: "button", text: "Next", disabled: state.page >= pages,
        onclick: function () { state.page += 1; reload(); }
      }));
  }

  function kv(pairs) {
    return h("dl", { class: "kv" }, pairs.map(function (pair) {
      return [h("dt", { text: pair[0] }), h("dd", null, pair[1] === null || pair[1] === undefined || pair[1] === "" ? "-" : pair[1])];
    }));
  }

  function userCell(user) {
    return h("div", null,
      h("div", { text: user.full_name }),
      h("div", { class: "muted small", text: "@" + user.username }));
  }

  function userLink(user) {
    return h("a", {
      href: "#users",
      text: user.full_name + " (@" + user.username + ")",
      onclick: function (event) { event.preventDefault(); showUser(user.id); }
    });
  }

  function copyButton(text) {
    return h("button", {
      class: "btn btn-small", type: "button", text: "Copy",
      onclick: async function () {
        try {
          await navigator.clipboard.writeText(String(text));
          toast("Copied.");
        } catch (error) {
          toast("Could not copy. Select the text and copy it by hand.", true);
        }
      }
    });
  }

  function filterSelect(options, current, onChange) {
    const select = h("select", {
      class: "input", "aria-label": "Filter",
      onchange: function () { onChange(select.value); }
    }, options.map(function (o) { return h("option", { value: o[0], text: o[1] }); }));
    select.value = current;
    return select;
  }

  function refreshButton(onClick) {
    return h("button", { class: "btn", type: "button", text: "Refresh", onclick: onClick });
  }

  // ===========================================================================
  // Overview
  // ===========================================================================
  function productTable(rows) {
    return table([
      { label: "Product", render: function (r) { return h("span", { class: "mono", text: r.product_id }); } },
      { label: "Purchases", num: true, render: function (r) { return num(r.purchases); } },
      { label: "Coins", num: true, render: function (r) { return num(r.coins); } }
    ], rows, "No purchases yet.");
  }

  function overviewNode(d) {
    const w = d.withdrawals;
    return h("div", null,
      h("div", { class: "grid" },
        stat("Total users", num(d.users.total), num(d.users.new_7d) + " new in the last 7 days"),
        stat("Live now", num(d.live_now)),
        stat("Coins purchased (all time)", num(d.coins.total), num(d.coins.purchases) + " purchases"),
        stat("Coins today", num(d.coins.today)),
        stat("Coins (last 7 days)", num(d.coins.last_7d)),
        stat("Coins (last 30 days)", num(d.coins.last_30d))),
      h("h2", { text: "Withdrawals" }),
      h("div", { class: "grid" },
        stat("Pending", num(w.pending.count), usd(w.pending.usd)),
        stat("In progress", num(w.in_progress.count), usd(w.in_progress.usd)),
        stat("Completed", num(w.completed.count), usd(w.completed.usd)),
        stat("Rejected", num(w.rejected.count), usd(w.rejected.usd))),
      w.pending.count > 0
        ? h("p", null, h("a", { class: "btn btn-primary", href: "#withdrawals", text: "Review pending withdrawals" }))
        : null,
      h("h2", { class: "section-title", text: "Coin purchases by package" }),
      productTable(d.by_product));
  }

  function viewOverview() {
    const root = h("div");
    const body = h("div");
    root.append(
      h("div", { class: "page-head" }, h("h1", { text: "Overview" }), refreshButton(load)),
      body);
    function load() { run(body, async function () { return overviewNode(await api("GET", "/overview")); }); }
    load();
    return root;
  }

  // ===========================================================================
  // Users
  // ===========================================================================
  function viewUsers() {
    const state = { page: 1, perPage: 25, search: "" };
    const root = h("div");
    const body = h("div");
    const input = h("input", { class: "input", type: "search", placeholder: "Search name, username, email or ID" });
    const form = h("form", {
      class: "toolbar",
      onsubmit: function (event) {
        event.preventDefault();
        state.search = input.value.trim();
        state.page = 1;
        load();
      }
    }, input, h("button", { class: "btn btn-primary", type: "submit", text: "Search" }));
    root.append(h("div", { class: "page-head" }, h("h1", { text: "Users" })), form, body);

    function load() {
      run(body, async function () {
        const query = "?page=" + state.page + "&per_page=" + state.perPage + "&search=" + encodeURIComponent(state.search);
        const d = await api("GET", "/users" + query);
        return h("div", null,
          table([
            { label: "ID", render: function (u) { return u.id; } },
            { label: "User", render: userCell },
            { label: "Email", render: function (u) { return u.email; } },
            { label: "Country", render: function (u) { return orDash(u.country); } },
            { label: "Coins", num: true, render: function (u) { return num(u.coins); } },
            { label: "Flowers", num: true, render: function (u) { return num(u.flowers); } },
            { label: "Diamonds", num: true, render: function (u) { return num(u.diamonds); } },
            { label: "Coins bought", num: true, render: function (u) { return num(u.coins_purchased); } },
            { label: "Joined", nowrap: true, render: function (u) { return when(u.created_at); } },
            { label: "Status", render: function (u) { return badge(u.is_active ? "active" : "disabled"); } },
            {
              label: "", render: function (u) {
                return h("button", { class: "btn btn-small", type: "button", text: "View", onclick: function () { showUser(u.id); } });
              }
            }
          ], d.users, "No users found."),
          pager(state, d.total, load));
      });
    }
    load();
    return root;
  }

  function showUser(id) {
    stopTimer();
    view.replaceChildren(viewUserDetail(id));
    window.scrollTo(0, 0);
  }

  function viewUserDetail(id) {
    const root = h("div");
    const body = h("div");
    root.append(
      h("div", { class: "page-head" },
        h("h1", { text: "User #" + id }),
        h("button", { class: "btn", type: "button", text: "Back", onclick: function () { navigate(); } })),
      body);

    run(body, async function () {
      const u = await api("GET", "/users/" + id);
      return h("div", null,
        h("div", { class: "card" },
          h("h2", { text: u.full_name }),
          kv([
            ["Username", "@" + u.username],
            ["Email", u.email],
            ["Country", u.country],
            ["Joined", when(u.created_at)],
            ["Status", badge(u.is_active ? "active" : "disabled")],
            ["Bio", u.bio],
            ["Referral code", u.referral_code],
            ["Referred by", u.referred_by ? "@" + u.referred_by : null],
            ["People referred", num(u.referrals_count)],
            ["Live stream", u.live_stream ? "#" + u.live_stream.id + " " + u.live_stream.title + " (" + u.live_stream.status + ")" : null]
          ])),
        h("div", { class: "grid" },
          stat("Coins", num(u.coins)),
          stat("Flowers", num(u.flowers)),
          stat("Diamonds", num(u.diamonds), num(u.flowers_toward_next_diamond) + " flowers toward the next"),
          stat("Coins purchased", num(u.coins_purchased), num(u.purchase_count) + " purchases")),
        h("h2", { text: "Recent purchases" }),
        table([
          { label: "ID", render: function (p) { return p.id; } },
          { label: "Product", render: function (p) { return p.product_id; } },
          { label: "Coins", num: true, render: function (p) { return num(p.coins); } },
          { label: "Order", render: function (p) { return orDash(p.order_id); } },
          { label: "Date", nowrap: true, render: function (p) { return when(p.created_at); } }
        ], u.recent_purchases, "No purchases."),
        h("h2", { text: "Recent withdrawals" }),
        table([
          { label: "ID", render: function (x) { return x.id; } },
          { label: "Diamonds", num: true, render: function (x) { return num(x.diamonds); } },
          { label: "USD", num: true, render: function (x) { return usd(x.usd_amount); } },
          { label: "Status", render: function (x) { return badge(x.status); } },
          { label: "Date", nowrap: true, render: function (x) { return when(x.created_at); } }
        ], u.recent_withdrawals, "No withdrawals."),
        h("h2", { text: "Recent wallet activity" }),
        table([
          { label: "Type", render: function (t) { return t.type; } },
          { label: "Asset", render: function (t) { return t.asset; } },
          { label: "Amount", num: true, render: function (t) { return (t.amount > 0 ? "+" : "") + num(t.amount); } },
          { label: "Balance", num: true, render: function (t) { return num(t.balance_after); } },
          { label: "Note", render: function (t) { return orDash(t.description); } },
          { label: "Date", nowrap: true, render: function (t) { return when(t.created_at); } }
        ], u.recent_transactions, "No wallet activity."));
    });
    return root;
  }

  // ===========================================================================
  // Coin purchases
  // ===========================================================================
  function viewPurchases() {
    const state = { page: 1, perPage: 25, search: "" };
    const root = h("div");
    const body = h("div");
    const input = h("input", { class: "input", type: "search", placeholder: "Search user, order id or product" });
    const form = h("form", {
      class: "toolbar",
      onsubmit: function (event) {
        event.preventDefault();
        state.search = input.value.trim();
        state.page = 1;
        load();
      }
    }, input, h("button", { class: "btn btn-primary", type: "submit", text: "Search" }));
    root.append(h("div", { class: "page-head" }, h("h1", { text: "Coin purchases" })), form, body);

    function load() {
      run(body, async function () {
        const query = "?page=" + state.page + "&per_page=" + state.perPage + "&search=" + encodeURIComponent(state.search);
        const d = await api("GET", "/purchases" + query);
        return h("div", null,
          h("div", { class: "grid" },
            stat("Total coins purchased", num(d.summary.coins_total)),
            stat("Total purchases", num(d.summary.purchases_total))),
          h("h2", { text: "By package" }),
          productTable(d.summary.by_product),
          h("h2", { class: "section-title", text: "All purchases" }),
          table([
            { label: "ID", render: function (p) { return p.id; } },
            { label: "User", render: function (p) { return userLink(p.user); } },
            { label: "Product", render: function (p) { return p.product_id; } },
            { label: "Coins", num: true, render: function (p) { return num(p.coins); } },
            { label: "Order", render: function (p) { return orDash(p.order_id); } },
            { label: "Status", render: function (p) { return badge(p.status); } },
            { label: "Date", nowrap: true, render: function (p) { return when(p.created_at); } }
          ], d.purchases, "No purchases found."),
          pager(state, d.total, load));
      });
    }
    load();
    return root;
  }

  // ===========================================================================
  // Withdrawals (manual processing)
  // ===========================================================================
  const WITHDRAWAL_ACTIONS = {
    approved: { label: "Approve", cls: "btn btn-primary", confirm: null },
    processing: { label: "Mark as processing", cls: "btn", confirm: null },
    completed: {
      label: "Mark as paid", cls: "btn btn-good",
      confirm: "Confirm that you have paid this user. This cannot be undone."
    },
    rejected: {
      label: "Reject and refund diamonds", cls: "btn btn-danger",
      confirm: "Reject this withdrawal and return the diamonds to the user's wallet?"
    }
  };

  function withdrawalCard(w, reload) {
    const method = w.payment_method;
    const local = w.local_amount ? w.local_amount + " " + w.local_currency : null;
    const note = h("input", {
      class: "input", type: "text", maxlength: "255", value: w.admin_note || "",
      placeholder: "Note (the user can see this)"
    });

    const actions = h("div", { class: "wd-actions" });
    w.allowed_statuses.forEach(function (status) {
      const action = WITHDRAWAL_ACTIONS[status];
      if (!action) return;
      actions.appendChild(h("button", {
        class: action.cls, type: "button", text: action.label,
        onclick: async function (event) {
          const button = event.currentTarget;
          if (action.confirm && !window.confirm(action.confirm)) return;
          button.disabled = true;
          try {
            await api("POST", "/withdrawals/" + w.id + "/status", { status: status, note: note.value.trim() });
            toast("Withdrawal #" + w.id + " is now " + status + ".");
            reload();
          } catch (error) {
            toast(error.message, true);
            button.disabled = false;
          }
        }
      }));
    });

    const bank = method
      ? kv([
        ["Account name", method.account_name],
        ["Bank", method.bank_name],
        ["Account number", [h("span", { class: "mono", text: method.account_number }), copyButton(method.account_number)]],
        ["Routing number", method.routing_number],
        ["SWIFT code", method.swift_code],
        ["Country / currency", method.country + " / " + method.currency],
        ["Extra details", method.extra_details ? JSON.stringify(method.extra_details) : null]
      ])
      : h("p", { class: "muted", text: "This user has no payment method on file." });

    return h("div", { class: "card" },
      h("div", { class: "wd-head" },
        h("div", null,
          h("div", { class: "wd-amount", text: usd(w.usd_amount) + (local ? "  |  " + local : "") }),
          h("div", { class: "muted small", text: "Request #" + w.id + " - " + when(w.created_at) })),
        badge(w.status)),
      kv([
        ["User", userLink(w.user)],
        ["Email", w.user.email],
        ["Diamonds", num(w.diamonds)],
        ["Rate used", "$" + w.usd_per_diamond + " per diamond"]
      ]),
      h("h3", { text: "Pay to" }),
      bank,
      w.allowed_statuses.length
        ? h("div", { class: "wd-note" }, note)
        : (w.admin_note ? kv([["Note", w.admin_note]]) : null),
      actions.childNodes.length ? actions : null);
  }

  function viewWithdrawals() {
    const state = { page: 1, perPage: 20, status: "pending" };
    const root = h("div");
    const body = h("div");
    const select = filterSelect([
      ["pending", "Pending"], ["approved", "Approved"], ["processing", "Processing"],
      ["completed", "Completed"], ["rejected", "Rejected"], ["all", "All"]
    ], state.status, function (value) {
      state.status = value;
      state.page = 1;
      load();
    });
    root.append(
      h("div", { class: "page-head" }, h("h1", { text: "Withdrawals" }), refreshButton(load)),
      h("div", { class: "toolbar" }, select),
      body);

    function load() {
      run(body, async function () {
        const query = "?page=" + state.page + "&per_page=" + state.perPage + "&status=" + encodeURIComponent(state.status);
        const d = await api("GET", "/withdrawals" + query);
        if (!d.withdrawals.length) return h("p", { class: "muted", text: "No withdrawals with this status." });
        return h("div", null,
          d.withdrawals.map(function (w) { return withdrawalCard(w, load); }),
          pager(state, d.total, load));
      });
    }
    load();
    return root;
  }

  // ===========================================================================
  // Live streams
  // ===========================================================================
  function viewStreams() {
    const state = { page: 1, perPage: 25, status: "active" };
    const root = h("div");
    const body = h("div");
    const select = filterSelect([
      ["active", "Active (live or waiting to start)"], ["live", "Live only"], ["ended", "Ended"], ["all", "All"]
    ], state.status, function (value) {
      state.status = value;
      state.page = 1;
      load();
    });
    root.append(
      h("div", { class: "page-head" }, h("h1", { text: "Live streams" }), refreshButton(function () { load(); })),
      h("div", { class: "toolbar" }, select),
      body);

    function load(silent) {
      run(body, async function () {
        const query = "?page=" + state.page + "&per_page=" + state.perPage + "&status=" + encodeURIComponent(state.status);
        const d = await api("GET", "/live-streams" + query);
        return h("div", null,
          table([
            { label: "ID", render: function (s) { return s.id; } },
            { label: "Title", render: function (s) { return s.title; } },
            { label: "Host", render: function (s) { return userLink(s.host); } },
            { label: "Status", render: function (s) { return badge(s.status); } },
            { label: "Viewers", num: true, render: function (s) { return num(s.viewer_count); } },
            { label: "Likes", num: true, render: function (s) { return num(s.like_count); } },
            { label: "Started", nowrap: true, render: function (s) { return when(s.started_at); } },
            {
              label: "", render: function (s) {
                if (s.status === "ended") return h("span", { class: "muted small", text: "Ended " + when(s.ended_at) });
                return h("button", {
                  class: "btn btn-danger btn-small", type: "button", text: "End stream",
                  onclick: async function (event) {
                    const button = event.currentTarget;
                    if (!window.confirm("End \"" + s.title + "\" for the host and everyone watching?")) return;
                    button.disabled = true;
                    try {
                      await api("POST", "/live-streams/" + s.id + "/end");
                      toast("Live stream #" + s.id + " ended.");
                      load();
                    } catch (error) {
                      toast(error.message, true);
                      button.disabled = false;
                    }
                  }
                });
              }
            }
          ], d.streams, "No live streams here."),
          pager(state, d.total, load));
      }, silent);
    }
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
  function ratesCard(d) {
    const inputs = {};
    const fields = d.settings.map(function (s) {
      const input = h("input", {
        class: "input", type: "text", value: s.value,
        inputmode: s.kind === "int" ? "numeric" : "decimal"
      });
      inputs[s.name] = input;
      return h("div", { class: "field" },
        h("label", { text: s.label }),
        input,
        h("div", { class: "hint", text: s.help + " Default: " + s.default + "." }));
    });
    const save = h("button", {
      class: "btn btn-primary", type: "button", text: "Save changes",
      onclick: async function () {
        save.disabled = true;
        try {
          const payload = {};
          Object.keys(inputs).forEach(function (name) { payload[name] = inputs[name].value.trim(); });
          await api("PUT", "/settings", { settings: payload });
          toast("Saved. The new values apply immediately.");
          navigate();
        } catch (error) {
          toast(error.message, true);
          save.disabled = false;
        }
      }
    });
    return h("div", { class: "card" }, h("h2", { text: "Rates and limits" }), fields, save);
  }

  function exchangeRatesCard(d) {
    const code = h("input", { class: "input narrow", type: "text", maxlength: "3", placeholder: "NGN" });
    const rate = h("input", { class: "input narrow", type: "text", inputmode: "decimal", placeholder: "1500" });
    const add = h("button", {
      class: "btn btn-primary", type: "button", text: "Save rate",
      onclick: async function () {
        const currency = code.value.trim().toLowerCase();
        if (!/^[a-z]{3}$/.test(currency)) {
          toast("Enter a 3-letter currency code, for example NGN.", true);
          return;
        }
        add.disabled = true;
        try {
          const payload = {};
          payload["usd_to_" + currency] = rate.value.trim();
          await api("PUT", "/settings", { settings: payload });
          toast("Exchange rate saved.");
          navigate();
        } catch (error) {
          toast(error.message, true);
          add.disabled = false;
        }
      }
    });

    return h("div", { class: "card" },
      h("h2", { text: "Exchange rates" }),
      h("p", { class: "muted small", text: "Used to show users what their withdrawal is worth in local currency. 1 USD = this many units." }),
      table([
        { label: "Currency", render: function (r) { return r.currency; } },
        { label: "1 USD =", num: true, render: function (r) { return r.rate; } },
        { label: "Updated", nowrap: true, render: function (r) { return when(r.updated_at); } },
        {
          label: "", render: function (r) {
            return h("button", {
              class: "btn btn-small", type: "button", text: "Remove",
              onclick: async function () {
                if (!window.confirm("Remove the " + r.currency + " exchange rate?")) return;
                try {
                  await api("DELETE", "/exchange-rates/" + encodeURIComponent(r.currency));
                  toast("Exchange rate removed.");
                  navigate();
                } catch (error) {
                  toast(error.message, true);
                }
              }
            });
          }
        }
      ], d.exchange_rates, "No exchange rates set yet."),
      h("div", { class: "inline-form" },
        h("div", { class: "field" }, h("label", { text: "Currency code" }), code),
        h("div", { class: "field" }, h("label", { text: "1 USD =" }), rate),
        add));
  }

  function packagesCard(d) {
    const rows = d.packages.map(function (p) {
      const coins = h("input", { class: "input narrow", type: "text", inputmode: "numeric", value: String(p.coins) });
      const order = h("input", { class: "input narrow", type: "text", inputmode: "numeric", value: String(p.sort_order) });
      const active = h("input", { type: "checkbox", checked: p.is_active });
      const save = h("button", {
        class: "btn btn-small btn-primary", type: "button", text: "Save",
        onclick: async function () {
          save.disabled = true;
          try {
            await api("PUT", "/coin-packages/" + p.id, {
              coins: coins.value.trim(),
              sort_order: order.value.trim(),
              is_active: active.checked
            });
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

    const productId = h("input", { class: "input", type: "text", maxlength: "100", placeholder: "coins_50" });
    const newCoins = h("input", { class: "input narrow", type: "text", inputmode: "numeric", placeholder: "50" });
    const add = h("button", {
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

    return h("div", { class: "card" },
      h("h2", { text: "Coin packages" }),
      h("p", { class: "muted small", text: "The money users pay is set in Google Play Console. Here you choose how many coins each product gives. Product IDs must match the Play Console products. Packages that are not active are hidden from the app." }),
      table([
        { label: "Product ID", render: function (r) { return h("span", { class: "mono", text: r.p.product_id }); } },
        { label: "Coins", render: function (r) { return r.coins; } },
        { label: "Order", render: function (r) { return r.order; } },
        { label: "Active", render: function (r) { return r.active; } },
        { label: "", render: function (r) { return r.save; } }
      ], rows, "No packages."),
      h("h3", { text: "Add a package" }),
      h("div", { class: "inline-form" },
        h("div", { class: "field" }, h("label", { text: "Product ID" }), productId),
        h("div", { class: "field" }, h("label", { text: "Coins" }), newCoins),
        add));
  }

  function viewSettings() {
    const root = h("div");
    const rates = h("div");
    const packages = h("div");
    root.append(h("div", { class: "page-head" }, h("h1", { text: "Prices and settings" })), rates, packages);
    run(rates, async function () {
      const d = await api("GET", "/settings");
      return h("div", null, ratesCard(d), exchangeRatesCard(d));
    });
    run(packages, async function () { return packagesCard(await api("GET", "/coin-packages")); });
    return root;
  }

  // ===========================================================================
  // Navigation
  // ===========================================================================
  const TABS = {
    overview: viewOverview,
    users: viewUsers,
    purchases: viewPurchases,
    withdrawals: viewWithdrawals,
    streams: viewStreams,
    settings: viewSettings
  };

  function navigate() {
    stopTimer();
    const name = (window.location.hash || "#overview").replace("#", "").split("/")[0];
    const key = TABS[name] ? name : "overview";
    nav.querySelectorAll("a").forEach(function (link) {
      link.classList.toggle("active", link.dataset.tab === key);
    });
    view.replaceChildren(TABS[key]());
    window.scrollTo(0, 0);
  }

  // Clicking the tab you are already on reloads it (also leaves a user's detail page)
  nav.addEventListener("click", function (event) {
    const link = event.target.closest("a");
    if (link && link.getAttribute("href") === (window.location.hash || "#overview")) {
      event.preventDefault();
      navigate();
    }
  });

  document.getElementById("logoutBtn").addEventListener("click", async function () {
    try { await api("POST", "/logout"); } catch (error) { /* going to the login page anyway */ }
    window.location.href = "/admin/login";
  });

  api("GET", "/me")
    .then(function (d) { document.getElementById("adminEmail").textContent = d.email; })
    .catch(function () { /* a 401 already sends the browser to the login page */ });

  window.addEventListener("hashchange", navigate);
  navigate();
})();
