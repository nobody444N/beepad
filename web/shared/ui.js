/* KaiOS 2.5 mini-framework (Gecko 48) — pure ES5, no dependencies.
 * Screen stack, focus lists (inverse video), text/voice input, TTS, same-origin API. */
(function (w) {
  "use strict";
  var K = w.K = {};
  var stack = [], cur = null, toastT = null, audio = null;
  var $ = function (id) { return document.getElementById(id); };

  K.esc = function (s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  };
  K.pad2 = function (n) { return (n < 10 ? "0" : "") + n; };
  K.trunc = function (s, n) { s = String(s || ""); return s.length > n ? s.substr(0, n - 1) + "~" : s; };
  K.dist = function (m) { return m < 1000 ? m + "m" : (m / 1000).toFixed(1) + "km"; };
  K.hhmm = function (ts) { var d = new Date(ts); return K.pad2(d.getHours()) + ":" + K.pad2(d.getMinutes()); };

  // ───────── network ─────────
  K.api = function (method, url, body, cb, opts) {
    opts = opts || {};
    var x = new XMLHttpRequest();
    x.open(method, url, true);
    x.withCredentials = true;
    if (w.K_VAULT) { try { var vt = w.localStorage.getItem("vault_token"); if (vt) x.setRequestHeader("X-Vault-Token", vt); } catch (e) {} }
    x.timeout = opts.timeout || 90000;
    if (opts.blob) x.responseType = "blob";
    var payload = null;
    if (opts.raw) { x.setRequestHeader("Content-Type", opts.raw); payload = body; }
    else if (body != null) { x.setRequestHeader("Content-Type", "application/json"); payload = JSON.stringify(body); }
    x.onload = function () {
      if (x.status === 401 && !opts.noauth) {
        return K.login(function () { K.api(method, url, body, cb, opts); });
      }
      var data = null;
      if (opts.blob && x.status < 300) data = x.response;
      else { try { data = JSON.parse(x.responseText); } catch (e) {} }
      if (x.status >= 200 && x.status < 300) cb(null, data);
      else cb((data && data.detail) || ("Error " + x.status), null);
    };
    x.onerror = function () { cb("Network unavailable", null); };
    x.ontimeout = function () { cb("Timed out", null); };
    x.send(payload);
  };
  // Same, with a "Loading..." toast and errors shown as a toast
  K.load = function (method, url, body, cb, opts) {
    K.toast("Loading...", 0);
    K.api(method, url, body, function (err, d) {
      K.toast(null);
      if (err) { K.toast(err, 2500); return; }
      cb(d);
    }, opts);
  };

  // ───────── toast ─────────
  K.toast = function (msg, ms) {
    var t = $("toast");
    clearTimeout(toastT);
    if (!msg) { t.style.display = "none"; return; }
    t.textContent = msg; t.style.display = "block";
    if (ms !== 0) toastT = setTimeout(function () { t.style.display = "none"; }, ms || 1500);
  };

  // ───────── screen stack ─────────
  function paint() {
    var s = cur;
    $("ttl").innerHTML = (s.tag ? '<span class="net">' + K.esc(s.tag) + "</span>" : "") + K.esc(s.title || "");
    var soft = s.soft || {};
    $("sl").textContent = soft.l ? soft.l.label : "";
    $("sc").textContent = soft.c ? soft.c.label : "";
    $("sr").textContent = soft.r ? soft.r.label : "";
    $("hint").textContent = s.hint || "";
    setTimeout(K.sb, 0);
  }
  K.refresh = paint;
  // Keeps the selected row visible by adjusting scrollTop ourselves (reliable everywhere)
  K.reveal = function (row) {
    var v = $("view"); if (!row || !v) return;
    var top = row.offsetTop, bot = top + row.offsetHeight;
    if (top < v.scrollTop) v.scrollTop = top; else if (bot > v.scrollTop + v.clientHeight) v.scrollTop = bot - v.clientHeight;
  };
  // Scrollbar: visible as soon as content overflows the screen
  K.sb = function () {
    var v = $("view"), b = $("sb"); if (!v || !b) return;
    var sh = v.scrollHeight, ch = v.clientHeight;
    if (sh <= ch + 2) { b.style.display = "none"; return; }
    var th = Math.max(16, Math.round(ch * ch / sh)), max = sh - ch;
    b.style.display = "block"; b.style.height = th + "px";
    b.style.top = (v.offsetTop + 3 + Math.round((ch - th - 2) * (v.scrollTop / max))) + "px";
  };
  K.push = function (s) {
    if (cur && cur.unmount) cur.unmount(true);
    if (cur) stack.push(cur);
    cur = s;
    var v = $("view"); v.innerHTML = "";
    s.root = v;
    s.mount(v);
    paint();
  };
  K.pop = function () {
    if (cur && cur.unmount) cur.unmount(false);
    if (!stack.length) {
      if (cur && cur.isLogin) { cur = null; $("view").innerHTML = ""; return; }   // do not close during login
      try { w.close(); } catch (e) {}
      return;
    }
    cur = stack.pop();
    var v = $("view"); v.innerHTML = "";
    cur.root = v;
    cur.mount(v);
    paint();
  };
  K.popTo = function (n) { while (stack.length > n) { K.pop(); } };
  K.depth = function () { return stack.length; };

  // ───────── focus list (inverse video) ─────────
  // o: {title, items:[{label, sub, data}], onEnter(item,i), soft:{l,r}, hint, empty, numbers, onKey(e)}
  K.list = function (o) {
    var s = { title: o.title, soft: {}, hint: o.hint || "1-9:Select  OK:Open  <-:Back", idx: o.idx || 0, items: o.items || [] };
    s.soft.c = { label: o.okLabel || "OK" };
    if (o.soft && o.soft.l) s.soft.l = o.soft.l;
    s.soft.r = (o.soft && o.soft.r) || { label: "Back", fn: K.pop };
    function draw() {
      var h = "";
      if (!s.items.length) h = '<div class="empty">' + K.esc(o.empty || "(empty)") + "</div>";
      for (var i = 0; i < s.items.length; i++) {
        var it = s.items[i];
        if (it.av != null) {          // rich row: initials | name + preview | time + badge
          h += '<div class="row it' + (it.unread ? " unread" : "") + (i === s.idx ? " sel" : "") + '" id="r' + i + '">' +
            '<div class="av' + (it.grp ? " grp" : "") + '">' + K.esc(it.av) + '</div><div class="tx"><span class="t">' + K.esc(it.label) +
            "</span>" + (it.sub ? '<span class="s">' + K.esc(it.sub) + "</span>" : "") + '</div><div class="mt">' + K.esc(it.meta || "") +
            (it.badge ? '<br><span class="bdg">' + it.badge + "</span>" : (it.meta2 ? "<br>" + K.esc(it.meta2) : "")) + "</div></div>";
          continue;
        }
        h += '<div class="row' + (i === s.idx ? " sel" : "") + '" id="r' + i + '"><span class="t">' +
          (o.numbers !== false && i < 9 ? '<span class="n">' + (i + 1) + "</span>" : (o.numbers !== false ? '<span class="n"> </span>' : "")) +
          K.esc(it.label) + "</span>" + (it.sub ? '<span class="s">' + K.esc(it.sub) + "</span>" : "") + "</div>";
      }
      s.root.innerHTML = h;
      var e = $("r" + s.idx); if (e) K.reveal(e);
    }
    function move(d) {
      if (!s.items.length) return;
      s.idx = (s.idx + d + s.items.length) % s.items.length; // wraps around
      var rows = s.root.getElementsByClassName("row");
      for (var i = 0; i < rows.length; i++) rows[i].className = rows[i].className.replace(/ sel\b/g, "") + (i === s.idx ? " sel" : "");
      var e = $("r" + s.idx); if (e) K.reveal(e);
      if (s.idx === 0) s.root.scrollTop = 0;
    }
    s.mount = function () { draw(); };
    s.setItems = function (items, keep) { s.items = items; if (!keep || s.idx >= items.length) s.idx = 0; if (s.root) draw(); };
    s.current = function () { return s.items[s.idx]; };
    s.key = function (e) {
      if (o.onKey && o.onKey(e, s)) return true;
      switch (e.key) {
        case "ArrowDown": move(1); return true;
        case "ArrowUp": move(-1); return true;
        case "Enter": if (s.items[s.idx] && o.onEnter) o.onEnter(s.items[s.idx], s.idx); return true;
        default:
          if (o.numbers !== false && /^[1-9]$/.test(e.key)) {
            var n = parseInt(e.key, 10) - 1;
            if (n < s.items.length) { s.idx = n; draw(); if (o.onEnter) o.onEnter(s.items[n], n); }
            return true;
          }
      }
      return false;
    };
    return s;
  };

  // ───────── scrolling text ─────────
  // o: {title, html | text, soft, hint, onKey, onMount}
  K.text = function (o) {
    var s = { title: o.title, soft: o.soft || { r: { label: "Back", fn: K.pop } }, hint: o.hint || "Up/Down:Scroll" };
    if (!s.soft.r) s.soft.r = { label: "Back", fn: K.pop };
    s.mount = function (root) {
      root.innerHTML = '<div class="txt" id="tx"></div>';
      s.set(o.html != null ? o.html : K.esc(o.text || ""), !o.top);
      if (o.onMount) o.onMount(s);
    };
    s.set = function (html, bottom) {
      $("tx").innerHTML = html;
      s.root.scrollTop = bottom ? 1e6 : 0;
      K.sb();
    };
    s.key = function (e) {
      if (o.onKey && o.onKey(e, s)) return true;
      if (e.key === "ArrowDown") { s.root.scrollTop += 44; return true; }
      if (e.key === "ArrowUp") { s.root.scrollTop -= 44; return true; }
      return false;
    };
    s.unmount = function () { if (o.onUnmount) o.onUnmount(); };
    return s;
  };

  // ───────── input: native T9 keyboard (input) or voice (Whisper) ─────────
  // o: {title, label, value, password, voice:true, onDone(text)}
  K.prompt = function (o) {
    var s = { title: o.title, hint: (o.voice ? "T9 keyboard or L:Voice  OK:OK" : "OK:OK") + (o.emoji ? "  Up:Emoji" : ""), soft: {} };
    if (o.voice) s.soft.l = { label: "Voice", fn: function () { s.voice(); } };
    s.soft.c = { label: "OK", fn: function () { s.done(); } };
    s.soft.r = { label: "Cancel", fn: K.pop };
    s.mount = function (root) {
      root.innerHTML = '<div class="lbl">' + K.esc(o.label || "") + '</div><input class="in" id="inp" type="' +
        (o.password ? "password" : "text") + '" autocomplete="off" autocapitalize="off">';
      var i = $("inp"); i.value = o.value || ""; setTimeout(function () { i.focus(); }, 30);
    };
    s.done = function () {
      var v = $("inp").value;
      K.pop();
      if (o.onDone) o.onDone(v);
    };
    s.voice = function () {
      K.record(function (txt) {
        if (txt) { $("inp").value = (o.append ? $("inp").value + " " : "") + txt; }
        if (o.autoSend && txt) s.done(); else $("inp").focus();
      });
    };
    s.key = function (e) {
      if (e.key === "Enter") { s.done(); return true; }
      if (e.key === "Backspace" && !$("inp").value) { K.pop(); return true; }
      if (o.emoji && e.key === "ArrowUp") {
        o.value = $("inp").value;
        K.emoji(function (em) { o.value = (o.value || "") + em; var i = $("inp"); if (i) { i.value = o.value; i.focus(); } });
        return true;
      }
      return "native";   // let the field handle the rest (digits, T9, erase)
    };
    return s;
  };

  // ───────── voice recording -> /api/stt ─────────
  // opts.raw: no transcription, cb(blob, durationMs) — to send a voice message
  K.record = function (cb, opts) {
    opts = opts || {};
    var rec = null, chunks = [], stream = null, state = "init", t0 = 0;
    var s = { title: "Voice", hint: "OK:Stop  <-:Cancel", soft: { c: { label: "STOP" } } };
    s.mount = function (root) {
      root.innerHTML = '<div class="center" style="padding-top:60px"><div class="big blink">REC</div><div id="rs">Speak...</div></div>';
      if (state !== "init") return;
      if (!navigator.mediaDevices || !w.MediaRecorder) { K.pop(); K.toast("Mic not supported"); return; }
      navigator.mediaDevices.getUserMedia({ audio: true }).then(function (st) {
        stream = st; rec = new MediaRecorder(st); state = "rec";
        rec.ondataavailable = function (ev) { if (ev.data && ev.data.size) chunks.push(ev.data); };
        rec.onstop = function () {
          stream.getTracks().forEach(function (t) { t.stop(); });
          if (state === "cancel") return;
          var blob = new Blob(chunks, { type: rec.mimeType || "audio/ogg" });
          if (opts.raw) { K.pop(); cb(blob, Date.now() - t0); return; }
          var rs = $("rs"); if (rs) rs.textContent = "Transcribing...";
          K.api("POST", "/api/stt", blob, function (err, d) {
            K.pop();
            if (err) { K.toast(err, 2500); return; }
            cb((d && d.text) || "");
          }, { raw: blob.type || "audio/ogg" });
        };
        t0 = Date.now();
        rec.start();
      }, function () { K.pop(); K.toast("Mic denied"); });
    };
    s.stop = function () { if (rec && state === "rec") { state = "stop"; rec.stop(); } };
    s.soft.c.fn = s.stop;
    s.key = function (e) {
      if (e.key === "Enter") { s.stop(); return true; }
      if (e.key === "Backspace" || e.key === "SoftRight") {
        state = "cancel"; try { rec && rec.stop(); } catch (x) {}
        K.pop(); return true;
      }
      return true;
    };
    K.push(s);
  };

  // ───────── TTS : /api/tts (Piper) -> <audio> ─────────
  K.stopSpeak = function () { if (audio) { try { audio.pause(); } catch (e) {} audio = null; } if (K.onStop) K.onStop(); };
  K.speak = function (text, ttsUrl) {
    K.stopSpeak();
    K.toast("Synthesizing...", 0);
    K.api("POST", ttsUrl || "/api/tts", { text: String(text).substr(0, 1200) }, function (err, blob) {
      K.toast(null);
      if (err) { K.toast(err, 2500); return; }
      audio = new Audio(URL.createObjectURL(blob));
      audio.play();
      K.toast("Playing (key * = stop)", 1500);
    }, { blob: true });
  };

  // plays an audio file from the server, speed rate (1 or 2); * stops
  K.play = function (url, rate, onend, onprog) {
    K.stopSpeak();
    var a = new Audio(url);
    rate = rate || 1;
    a.defaultPlaybackRate = rate;
    a.addEventListener("loadedmetadata", function () { a.playbackRate = rate; });
    a.addEventListener("ended", function () { if (audio === a) audio = null; if (onend) onend(); });
    a.addEventListener("timeupdate", function () { if (onprog && audio === a) onprog(a.currentTime, a.duration); });
    audio = a;
    a.play();
    a.playbackRate = rate;
    K.toast("Playing x" + rate + " (* = stop)", 1500);
  };

  // ───────── emoji : 3x3 grid mapped to the keypad (1-9 = insert), left/right = page ─────────
  var EMO = [
    ["faces", "😀 😃 😄 😁 😆 😅 😂 😊 😉 😍 😘 😎 🤔 😐 😢 😭 😡 😱 😴 🙄 😇 😋 😜 🙃 😬 😳 😤"],
    ["gestures", "👍 👎 👌 ✌ 🤞 👏 🙏 💪 👋 🤝 ✋ 👀 🙌 ☝ 👇 👉 👈 🤙"],
    ["hearts", "❤ 💔 💕 💖 💙 💚 💛 💜 🔥 ✨ ⭐ 🎉 🎂 🎁 💯 ✅ ❌ ❓"],
    ["objects", "☕ 🍺 🍕 🍔 🍰 🚗 🚲 🚆 ✈ 🏠 📱 💻 📷 🎵 ⚽ 🌞 🌙 ☔ 🌸 🐶 🐱"]
  ];
  function recentEmo() { try { return (w.localStorage.getItem("emo_recent") || "").split(" ").filter(Boolean); } catch (e) { return []; } }
  K.emoji = function (cb) {
    var pages = [], rec = recentEmo();
    if (rec.length) pages.push({ tab: "recent", list: rec.slice(0, 9) });
    EMO.forEach(function (c) {
      var l = c[1].split(" ");
      for (var i = 0; i < l.length; i += 9) pages.push({ tab: c[0], list: l.slice(i, i + 9), n: i / 9 + 1, of: Math.ceil(l.length / 9) });
    });
    var p = 0, s = { title: "Emoji", hint: "1-9 insert  </> page", soft: { c: { label: "" }, r: { label: "Back", fn: K.pop } } };
    function draw() {
      var pg = pages[p], h = '<div class="emo">';
      for (var i = 0; i < 9; i++) h += "<div><small>" + (i + 1) + "</small>" + (pg.list[i] || "") + "</div>";
      h += '</div><div class="tabs">';
      var tabs = [];
      pages.forEach(function (x) { if (tabs.indexOf(x.tab) < 0) tabs.push(x.tab); });
      tabs.forEach(function (t) { h += '<span class="' + (t === pg.tab ? "on" : "") + '">' + t + (t === pg.tab && pg.of > 1 ? " " + pg.n + "/" + pg.of : "") + "</span>"; });
      s.root.innerHTML = h + "</div>";
    }
    s.mount = function () { draw(); };
    s.key = function (e) {
      if (/^[1-9]$/.test(e.key)) {
        var em = pages[p].list[parseInt(e.key, 10) - 1];
        if (!em) return true;
        var r = recentEmo().filter(function (x) { return x !== em; }); r.unshift(em);
        try { w.localStorage.setItem("emo_recent", r.slice(0, 9).join(" ")); } catch (er) {}
        K.pop(); cb(em); return true;
      }
      if (e.key === "ArrowRight" || e.key === "ArrowDown") { p = (p + 1) % pages.length; draw(); return true; }
      if (e.key === "ArrowLeft" || e.key === "ArrowUp") { p = (p - 1 + pages.length) % pages.length; draw(); return true; }
      return false;
    };
    K.push(s);
  };

  // ───────── login (master password, HttpOnly cookie set by the server) ─────────
  var loginOpen = false, loginWaiters = [];
  K.login = function (cb) {
    loginWaiters.push(cb);
    if (loginOpen) return;
    loginOpen = true;
    function ask() {
      var p = K.prompt({ title: "Login", label: "Master password:", password: true,
        onDone: function (pw) {
          K.toast("Logging in...", 0);
          K.api("POST", w.K_LOGIN || "/api/login", { password: pw }, function (err, d) {
            K.toast(null);
            if (err) { K.toast(err, 2500); setTimeout(ask, 50); return; }
            if (w.K_VAULT && d && d.token) { try { w.localStorage.setItem("vault_token", d.token); } catch (e) {} }
            // "Secure" cookie on an http:// page: the browser drops it, the session does not hold.
            if (d && d.secure_cookie && w.location.protocol === "http:") {
              K.push(K.text({ title: "Login failed", top: true, soft: { r: { label: "", fn: function () {} } },
                text: "Password correct, but the browser rejects the session: the server requires HTTPS.\n\n" +
                  "- Open the address over https:// (Tailscale Funnel)\n" +
                  "- or, for a local network test, set COOKIE_SECURE=false in .env then: docker compose up -d" }));
              return;
            }
            loginOpen = false;
            var ws = loginWaiters; loginWaiters = [];
            for (var i = 0; i < ws.length; i++) ws[i]();
          }, { noauth: true });
        } });
      p.isLogin = true;
      p.hint = "OK:OK";
      p.soft.r = { label: "", fn: function () {} };
      p.key = (function (orig) { return function (e) { return (e.key === "Backspace" && !$("inp").value) ? true : orig(e); }; })(p.key);
      K.push(p);
    }
    ask();
  };

  // ───────── KaiOS Web Activity: take a photo / pick a file ─────────
  // K.pick("record", {type:"photos"}, cb) = camera · K.pick("pick", {type:[...]}, cb) = gallery / files
  // cb(blob, name); blob.type = MIME
  K.pick = function (name, data, cb) {
    if (!w.MozActivity) { K.toast("Not supported here (phone needed)", 2500); return; }
    var a;
    try { a = new w.MozActivity({ name: name, data: data }); } catch (e) { K.toast("Unavailable", 2000); return; }
    a.onsuccess = function () {
      var r = this.result || {}, b = r.blob || r.file || null;
      if (!b) { K.toast("Nothing received"); return; }
      cb(b, b.name || r.name || "");
    };
    a.onerror = function () { /* cancelled by the user */ };
  };

  // ───────── geolocation (falls back to the server-side "home" position) ─────────
  K.geo = function (cb) {
    if (!navigator.geolocation) return cb(null);
    var done = false;
    function fin(p) { if (!done) { done = true; cb(p); } }
    setTimeout(function () { fin(null); }, 9000);
    navigator.geolocation.getCurrentPosition(function (p) {
      fin({ lat: p.coords.latitude, lon: p.coords.longitude });
    }, function () { fin(null); }, { timeout: 8000, maximumAge: 120000 });
  };

  // ───────── tile map (server proxy, LCD-recolored background) ─────────
  // o: {title, origin:{lat,lon}|null, points:[{lat,lon,label,sub,data}], sel:0, onSelect(point)}
  // Arrows = pan · # / * = zoom · 1-9 = point · 0 = my position · OK = details
  var TS = 256;
  function wx(lon, z) { return (lon + 180) / 360 * TS * Math.pow(2, z); }
  function wy(lat, z) { var r = lat * Math.PI / 180; return (1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2 * TS * Math.pow(2, z); }
  function unx(x, z) { return x / (TS * Math.pow(2, z)) * 360 - 180; }
  function uny(y, z) { var n = Math.PI - 2 * Math.PI * y / (TS * Math.pow(2, z)); return 180 / Math.PI * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n))); }
  K.meters = function (a, b, c, d) {
    var R = 6371000, r = Math.PI / 180, dp = (c - a) * r, dl = (d - b) * r;
    var h = Math.sin(dp / 2) * Math.sin(dp / 2) + Math.cos(a * r) * Math.cos(c * r) * Math.sin(dl / 2) * Math.sin(dl / 2);
    return 2 * R * Math.asin(Math.sqrt(h));
  };
  K.compass = function (a, b, c, d) {
    var r = Math.PI / 180, y = Math.sin((d - b) * r) * Math.cos(c * r);
    var x = Math.cos(a * r) * Math.sin(c * r) - Math.sin(a * r) * Math.cos(c * r) * Math.cos((d - b) * r);
    var br = (Math.atan2(y, x) / r + 360) % 360;
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][Math.floor((br + 22.5) / 45) % 8];
  };

  K.map = function (o) {
    var W = 230, H = 160, pts = o.points || [], sel = o.sel || 0, me = o.origin || null, z = 16, c = { lat: 0, lon: 0 };
    var imgs = {}, nimgs = 0, watchId = null, s;

    function fit() {            // max zoom containing me + all points; center = midpoint
      var all = pts.slice(); if (me) all.push(me);
      if (!all.length) return;
      for (z = 18; z > 12; z--) {
        var minx = 1e12, maxx = -1e12, miny = 1e12, maxy = -1e12;
        for (var i = 0; i < all.length; i++) {
          var x = wx(all[i].lon, z), y = wy(all[i].lat, z);
          minx = Math.min(minx, x); maxx = Math.max(maxx, x); miny = Math.min(miny, y); maxy = Math.max(maxy, y);
        }
        if (maxx - minx < W - 50 && maxy - miny < H - 50) break;
      }
      var mx = 0, my = 0;
      var x1 = 1e12, x2 = -1e12, y1 = 1e12, y2 = -1e12;
      for (var j = 0; j < all.length; j++) {
        x1 = Math.min(x1, wx(all[j].lon, z)); x2 = Math.max(x2, wx(all[j].lon, z));
        y1 = Math.min(y1, wy(all[j].lat, z)); y2 = Math.max(y2, wy(all[j].lat, z));
      }
      c.lon = unx((x1 + x2) / 2, z); c.lat = uny((y1 + y2) / 2, z);
    }
    function tile(tz, tx, ty) {
      var k = tz + "/" + tx + "/" + ty;
      if (imgs[k]) return imgs[k];
      if (nimgs > 30) { imgs = {}; nimgs = 0; }
      var im = new Image();
      im.onload = function () { im.ok = true; draw(); };
      im.src = "/tiles/" + k + ".png";
      imgs[k] = im; nimgs++;
      return im;
    }
    function draw() {
      var cv = $("mapcv"); if (!cv) return;
      var g = cv.getContext("2d"), cx = wx(c.lon, z), cy = wy(c.lat, z), x0 = cx - W / 2, y0 = cy - H / 2, i, n = Math.pow(2, z);
      g.fillStyle = "#C7CEB2"; g.fillRect(0, 0, W, H);
      for (var ty = Math.floor(y0 / TS); ty <= Math.floor((y0 + H) / TS); ty++) {
        for (var tx = Math.floor(x0 / TS); tx <= Math.floor((x0 + W) / TS); tx++) {
          if (tx < 0 || ty < 0 || tx >= n || ty >= n) continue;
          var im = tile(z, tx, ty);
          if (im.ok) g.drawImage(im, Math.round(tx * TS - x0), Math.round(ty * TS - y0));
        }
      }
      function px(p) { return [Math.max(8, Math.min(W - 8, wx(p.lon, z) - x0)), Math.max(8, Math.min(H - 8, wy(p.lat, z) - y0))]; }
      var tp = pts[sel], t = tp && px(tp), m = me && px(me);
      if (t && m) {                                   // route to the target
        g.strokeStyle = "#E3E8D0"; g.lineWidth = 5; g.beginPath(); g.moveTo(m[0], m[1]); g.lineTo(t[0], t[1]); g.stroke();
        g.strokeStyle = "#1A2410"; g.lineWidth = 2; g.beginPath(); g.moveTo(m[0], m[1]); g.lineTo(t[0], t[1]); g.stroke();
      }
      g.font = "bold 11px monospace";
      for (i = 0; i < pts.length; i++) {
        var q = px(pts[i]);
        g.fillStyle = i === sel ? "#1A2410" : "#E3E8D0"; g.strokeStyle = "#1A2410"; g.lineWidth = 2;
        g.fillRect(q[0] - 8, q[1] - 8, 16, 16); g.strokeRect(q[0] - 8, q[1] - 8, 16, 16);
        g.fillStyle = i === sel ? "#E3E8D0" : "#1A2410";
        if (pts.length > 1 || true) g.fillText(String(i + 1), q[0] - 3, q[1] + 4);
      }
      if (m) {                                        // you: filled ringed dot
        g.fillStyle = "#E3E8D0"; g.beginPath(); g.arc(m[0], m[1], 7, 0, 6.3); g.fill();
        g.fillStyle = "#1A2410"; g.beginPath(); g.arc(m[0], m[1], 4, 0, 6.3); g.fill();
      }
      g.strokeStyle = "#1A2410"; g.lineWidth = 2; g.strokeRect(1, 1, W - 2, H - 2);
      info();
    }
    function info() {
      var e = $("mapinfo"), p = pts[sel]; if (!e || !p) return;
      var h = '<div class="row sel"><span class="t">' + (sel + 1) + " " + K.esc(p.label) + "</span>" +
        (p.sub ? '<span class="s">' + K.esc(p.sub) + "</span>" : "") + "</div>";
      if (me) {
        var d = Math.round(K.meters(me.lat, me.lon, p.lat, p.lon));
        h += '<div class="row"><span class="t">' + K.dist(d) + " toward " + K.compass(me.lat, me.lon, p.lat, p.lon) +
          " ~" + Math.max(1, Math.round(d / 80)) + "min walk</span></div>";
      } else h += '<div class="row"><span class="s">Position unknown (GPS...)</span></div>';
      e.innerHTML = h + '<div class="s" style="padding:2px 4px;font-weight:normal">(c) OpenStreetMap  z' + z + "</div>";
    }
    function pan(dx, dy) {
      c.lon = unx(wx(c.lon, z) + dx, z); c.lat = uny(wy(c.lat, z) + dy, z); draw();
    }
    function zoom(d) { var nz = Math.max(12, Math.min(18, z + d)); if (nz !== z) { z = nz; draw(); } }
    function goto_(p) { if (p) { c.lat = p.lat; c.lon = p.lon; draw(); } }

    s = K.text({
      title: o.title || "Map", top: true, hint: "Arrows:Move  #:Zoom+ *:Zoom-  0:Me",
      html: '<canvas id="mapcv" width="' + W + '" height="' + H + '"></canvas><div id="mapinfo"></div>',
      soft: { l: { label: "Zoom+", fn: function () { zoom(1); } }, c: { label: o.onSelect ? "Details" : "" }, r: { label: "Back", fn: K.pop } },
      onMount: function () {
        fit(); if (pts[sel]) { /* keep the global fit */ }
        draw();
        if (navigator.geolocation && navigator.geolocation.watchPosition) {
          watchId = navigator.geolocation.watchPosition(function (p) {
            var first = !me; me = { lat: p.coords.latitude, lon: p.coords.longitude };
            if (first) fit();
            draw();
          }, function () {}, { enableHighAccuracy: true, maximumAge: 15000 });
        }
      },
      onUnmount: function () { if (watchId != null && navigator.geolocation) navigator.geolocation.clearWatch(watchId); },
      onKey: function (e) {
        switch (e.key) {
          case "ArrowLeft": pan(-40, 0); return true;
          case "ArrowRight": pan(40, 0); return true;
          case "ArrowUp": pan(0, -40); return true;
          case "ArrowDown": pan(0, 40); return true;
          case "#": zoom(1); return true;
          case "*": zoom(-1); return true;
          case "0": goto_(me || pts[sel]); return true;
          case "Enter": if (o.onSelect && pts[sel]) o.onSelect(pts[sel]); return true;
        }
        if (/^[1-9]$/.test(e.key) && +e.key <= pts.length) { sel = +e.key - 1; goto_(pts[sel]); return true; }
        return false;
      }
    });
    return s;
  };

  // ───────── global keyboard ─────────
  document.addEventListener("keydown", function (e) {
    if (!cur) return;
    var k = e.key;
    if (k === "*" && audio) { K.stopSpeak(); e.preventDefault(); return; }
    var inField = e.target && e.target.tagName === "INPUT";
    var r = cur.key ? cur.key(e) : false;
    if (r === "native" && inField) {
      // let keystrokes through, except soft keys
      if (k === "SoftLeft" || k === "F1") { if (cur.soft.l && cur.soft.l.fn) { cur.soft.l.fn(); e.preventDefault(); } }
      else if (k === "SoftRight" || k === "F2") { if (cur.soft.r && cur.soft.r.fn) { cur.soft.r.fn(); e.preventDefault(); } }
      return;
    }
    if (r) { e.preventDefault(); return; }
    var soft = cur.soft || {};
    if ((k === "SoftLeft" || k === "F1") && soft.l && soft.l.fn) { soft.l.fn(); e.preventDefault(); }
    else if ((k === "SoftRight" || k === "F2") && soft.r && soft.r.fn) { soft.r.fn(); e.preventDefault(); }
    else if (k === "Enter" && soft.c && soft.c.fn) { soft.c.fn(); e.preventDefault(); }
    else if (k === "Backspace" || k === "Escape") { e.preventDefault(); K.pop(); }
  }, true);

  // ───────── clock + init ─────────
  function clock() { var d = new Date(); var c = $("clk"); if (c) c.textContent = K.pad2(d.getHours()) + ":" + K.pad2(d.getMinutes()); }
  K.start = function (firstScreen) {
    document.body.innerHTML = '<div id="app"><div id="hdr"><span id="ttl"></span><span id="clk"></span></div>' +
      '<div id="view"></div><div id="hint"></div><div id="soft"><span id="sl"></span><span id="sc"></span><span id="sr"></span></div>' +
      '<div id="sb"></div><div id="cut"></div><div id="toast"></div></div>';
    $("view").addEventListener("scroll", K.sb);
    clock(); setInterval(clock, 20000);
    // Check the session before showing anything
    K.api("GET", w.K_ME || "/api/me", null, function () { K.push(firstScreen()); }, {});
  };
})(window);
