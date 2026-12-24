/* App 3 — Password + 2FA vault. Talks ONLY to the `vault` service (same origin). */
(function () {
  "use strict";
  var menu;

  function group(code) { return code.length === 6 ? code.substr(0, 3) + " " + code.substr(3) : code; }

  // ───────── Live 2FA codes ─────────
  function totpList() {
    K.load("GET", "/api/entries?kind=totp", null, function (es) {
      K.push(K.list({ title: "2FA Codes", items: es.map(function (e) { return { label: K.trunc(e.name, 20), sub: e.user, data: e }; }),
        empty: "No 2FA. Add one (menu 3).", okLabel: "Code",
        soft: { l: { label: "Delete", fn: function () {} } },
        onKey: function (e, s) {
          if (e.key === "SoftLeft" && s.current()) { confirmDel(s.current().data, function () { K.pop(); totpList(); }); return true; }
        },
        onEnter: function (it) { totpView(it.data); } }));
    });
  }

  function totpView(entry) {
    var timer = null, remaining = 0, scr;
    function fetch() {
      K.api("GET", "/api/totp/" + entry.id, null, function (err, d) {
        if (err) { scr.set(K.esc(err)); return; }
        remaining = d.remaining;
        draw(d);
      });
    }
    var cache = null;
    function draw(d) {
      cache = d || cache; if (!cache) return;
      var pct = Math.round(100 * remaining / cache.period);
      scr.set('<div class="center">' + K.esc(cache.name) + '</div><div class="big">' + group(cache.code) + "</div>" +
        '<div class="bar"><i style="width:' + pct + '%"></i></div><div class="center">' + remaining + "s</div>");
    }
    scr = K.text({ title: K.trunc(entry.name, 16), html: "", hint: "OK/5:Refresh",
      onMount: function () {
        fetch();
        timer = setInterval(function () { remaining--; if (remaining <= 0) fetch(); else draw(); }, 1000);
      },
      onUnmount: function () { clearInterval(timer); },
      onKey: function (e) { if (e.key === "5" || e.key === "Enter") { fetch(); return true; } } });
    K.push(scr);
  }

  // ───────── Passwords ─────────
  function pwList() {
    K.load("GET", "/api/entries?kind=pw", null, function (es) {
      K.push(K.list({ title: "Passwords", items: es.map(function (e) { return { label: K.trunc(e.name, 20), sub: e.user, data: e }; }),
        empty: "No passwords.", okLabel: "Open",
        onEnter: function (it) { pwView(it.data.id); } }));
    });
  }

  function pwView(id) {
    K.load("GET", "/api/entries/" + id, null, function (e) {
      var shown = false, hideT = null, scr;
      function draw() {
        var pw = shown ? e.password.replace(/(.{4})/g, "$1 ") : new Array(Math.min(e.password.length, 16) + 1).join("*");
        scr.set("<b>" + K.esc(e.name) + "</b>\n\nUsername:\n" + K.esc(e.user || "-") + "\n\nPassword:\n" +
          '<div class="big" style="font-size:20px;letter-spacing:1px;word-wrap:break-word">' + K.esc(pw) + "</div>" +
          (e.notes ? "\nNotes: " + K.esc(e.notes) : ""));
      }
      function toggle() {
        shown = !shown; clearTimeout(hideT);
        if (shown) hideT = setTimeout(function () { shown = false; draw(); K.toast("Hidden"); }, 10000);   // auto-hide after 10 s
        draw();
      }
      scr = K.text({ title: K.trunc(e.name, 18), html: "", hint: "1:Show/Hide 3:Delete (10s)",
        soft: { l: { label: "View", fn: toggle }, c: { label: "View", fn: toggle }, r: { label: "Back", fn: K.pop } },
        onMount: draw, onUnmount: function () { clearTimeout(hideT); e.password = ""; },
        onKey: function (k) {
          if (k.key === "1") { toggle(); return true; }
          if (k.key === "3") { confirmDel(e, function () { K.pop(); }); return true; }
        } });
      K.push(scr);
    });
  }

  function confirmDel(e, done) {
    K.push(K.prompt({ title: "Delete?", label: "Type 1 to confirm:", onDone: function (v) {
      if (v !== "1") return;
      K.load("DELETE", "/api/entries/" + e.id, null, function () { K.toast("Deleted"); done(); });
    } }));
  }

  // ───────── Add ─────────
  function add(preset) {
    var d = { kind: "pw", name: "", user: "", password: preset || "", secret: "" };
    K.push(K.list({ title: "Add", items: [{ label: "Password", data: "pw" }, { label: "Code 2FA (TOTP)", data: "totp" }],
      onEnter: function (it) {
        d.kind = it.data;
        K.pop();
        ask("Service name:", function (v) {
          d.name = v;
          ask("Username:", function (v2) {
            d.user = v2;
            if (d.kind === "pw") ask("Password:", function (v3) { d.password = v3; save(); }, d.password);
            else ask("Base32 secret or otpauth://", function (v3) { d.secret = v3; save(); });
          });
        });
      } }));
    function ask(label, cb, val) { K.push(K.prompt({ title: "Add", label: label, value: val || "", onDone: cb })); }
    function save() { K.load("POST", "/api/entries", d, function () { K.toast("Saved"); }); }
  }

  // ───────── Generator ─────────
  function generator() {
    var pw = "", scr;
    function gen() { K.api("GET", "/api/generate?length=16", null, function (e, r) { if (!e) { pw = r.password; scr.set('<div class="big" style="font-size:20px;word-wrap:break-word">' + K.esc(pw) + "</div>"); } }); }
    scr = K.text({ title: "Generator", html: "", hint: "1:New 2:Save",
      soft: { l: { label: "New", fn: gen }, c: { label: "Keep", fn: function () { K.pop(); add(pw); } }, r: { label: "Back", fn: K.pop } },
      onMount: gen,
      onKey: function (e) { if (e.key === "1") { gen(); return true; } if (e.key === "2") { K.pop(); add(pw); return true; } } });
    K.push(scr);
  }

  function lock() { K.api("POST", "/api/logout", {}, function () { try { localStorage.removeItem("vault_token"); } catch (e) {} location.reload(); }); }

  K.start(function () {
    var items = [
      { label: "2FA Codes", fn: totpList }, { label: "Passwords", fn: pwList },
      { label: "Add", fn: function () { add(); } }, { label: "Generator", fn: generator },
      { label: "Lock", fn: lock }
    ];
    menu = K.list({ title: "Vault", items: items, okLabel: "Open",
      soft: { r: { label: "Quit", fn: function () { window.close(); } } },
      onEnter: function (it) { it.fn(); } });
    return menu;
  });
})();
