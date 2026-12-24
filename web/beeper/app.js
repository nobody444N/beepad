/* App 1 — Beeper / Matrix (E2EE handled server-side by matrix-nio) */
(function () {
  "use strict";
  var roomsScreen = null;

  // initials of a name ("Alice Martin" -> AM, "family" -> FA)
  function initials(n) {
    var w = String(n || "?").replace(/[^A-Za-z0-9\u00C0-\u017F ]+/g, " ").replace(/^\s+|\s+$/g, "").split(/\s+/);
    var r = w.length > 1 ? w[0].charAt(0) + w[1].charAt(0) : (w[0] || "?").substr(0, 2);
    return (r || "?").toUpperCase();
  }
  // short time: 14:09 today, "yesterday", weekday, otherwise 12/12
  function when(ts) {
    if (!ts) return "";
    var d = new Date(ts), now = new Date(), day = 864e5;
    var d0 = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
    if (ts >= d0) return K.hhmm(ts);
    if (ts >= d0 - day) return "yesterday";
    if (ts >= d0 - 6 * day) return ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][d.getDay()];
    return K.pad2(d.getDate()) + "/" + K.pad2(d.getMonth() + 1);
  }
  // ✓ sent, ✓✓ read; in a group, the name of the last message's author
  function roomItem(r) {
    var who = r.last_me ? "me " + (r.last_read ? "\u2713\u2713" : "\u2713") + " : " : (!r.dm && r.last_from ? r.last_from + " : " : "");
    return { av: initials(r.name), grp: !r.dm, label: r.name, sub: who + (r.last || ""), meta: when(r.ts),
      badge: r.unread || 0, meta2: r.net, unread: !!r.unread, data: r };
  }

  // ───────── search: existing rooms + directory (new chat) ─────────
  function search() {
    K.push(K.prompt({ title: "Search", label: "Name or contact:", voice: true,
      onDone: function (q) {
        q = (q || "").replace(/^\s+|\s+$/g, "");
        if (q.length < 2) { K.toast("2 letters minimum"); return; }
        K.load("GET", "/api/matrix/search?q=" + encodeURIComponent(q), null, function (d) {
          var items = [];
          d.rooms.forEach(function (r) { var it = roomItem(r); it.data = { room: r }; items.push(it); });
          d.users.forEach(function (u) {
            items.push({ av: "+", label: u.name, sub: u.room_id ? "existing chat" : "new chat",
              data: u.room_id ? { room: { id: u.room_id, name: u.name, net: "MX" } } : { user: u } });
          });
          K.push(K.list({ title: "Results", items: items, empty: "No results", okLabel: "Open",
            hint: "1-9:Select  OK:Open  <-:Back",
            onEnter: function (it) {
              if (it.data.room) { openRoom(it.data.room); return; }
              K.load("POST", "/api/matrix/dm", { user_id: it.data.user.user_id }, function (room) { openRoom(room); });
            } }));
        });
      } }));
  }

  function loadRooms() {
    K.load("GET", "/api/matrix/rooms", null, function (rooms) {
      roomsScreen.setItems(rooms.map(roomItem), true);
    });
  }

  function mainScreen() {
    roomsScreen = K.list({
      title: "Beeper", empty: "No chats (syncing...)", okLabel: "Open",
      hint: "0 search  # refresh",
      soft: { l: { label: "Search", fn: search }, r: { label: "Quit", fn: function () { window.close(); } } },
      onKey: function (e) {
        if (e.key === "0") { search(); return true; }
        if (e.key === "#") { loadRooms(); return true; }
        return false;
      },
      onEnter: function (it) { openRoom(it.data); }
    });
    var m = roomsScreen.mount;
    roomsScreen.mount = function (root) { m(root); if (!roomsScreen.loaded) { roomsScreen.loaded = true; loadRooms(); } };
    return roomsScreen;
  }

  function mediaUrl(m, mode) { return "/api/matrix/media/" + encodeURIComponent(m.id) + "?mode=" + mode; }
  var pos = 0, rateNow = 1;   // progress (0..1) of the voice message being played
  function mmss(sec) { sec = sec || 0; return Math.floor(sec / 60) + ":" + ("0" + (sec % 60)).slice(-2); }
  var SEG = 12;   // segments of the voice message bar
  function segs(n) { var h = ""; for (var i = 0; i < SEG; i++) h += i < n ? '<i class="on"></i>' : "<i></i>"; return h; }
  // bubble contents; playing = id of the voice message being played; group = show the author
  function bubble(m, playing, group) {
    var h = group && !m.me ? '<span class="who">' + K.esc(m.from) + "</span>" : "", on = playing === m.id;
    if (m.media === "image") {
      h += '<img src="' + mediaUrl(m, "thumb") + '" alt="[image]">';
    } else if (m.media === "audio") {
      h += '<div class="vc"><span class="pl">' + (on ? "\u275A\u275A" : "\u25B6") + '</span><span class="sg">' + segs(on ? Math.round(pos * SEG) : 0) +
        '</span><span class="tm">' + (on ? mmss(Math.round(pos * (m.dur || 0))) + "/" : "") + mmss(m.dur) + "</span></div>" +
        (m.tr ? '<span class="tr">' + K.esc(m.tr) + "</span>" : "");
    } else {
      h += K.esc(m.body);
    }
    return h + '<span class="ft">' + K.hhmm(m.ts) + (m.me ? (m.read ? " \u2713\u2713" : " \u2713") : "") +
      (on && rateNow > 1 ? " \u00B7 x" + rateNow : "") + "</span>";
  }
  function dayLabel(ts) {
    var d = new Date(ts), now = new Date();
    var d0 = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
    if (ts >= d0) return "Today";
    if (ts >= d0 - 864e5) return "Yesterday";
    return K.pad2(d.getDate()) + "/" + K.pad2(d.getMonth() + 1) + "/" + d.getFullYear();
  }
  function fmt(msgs, sel, playing, group, more) {
    if (!msgs.length) return '<div class="empty">(no messages)</div>';
    var h = '<div class="chat">' + (more ? '<div class="more">\u25B2 older messages</div>' : ""), last = "";
    msgs.forEach(function (m, i) {
      var dl = dayLabel(m.ts);
      if (dl !== last) { h += '<div class="day"><span>' + dl + "</span></div>"; last = dl; }
      h += '<div class="m' + (m.me ? " me" : "") + (i === sel ? " sel" : "") + '" id="m' + i + '"><div class="bb">' + bubble(m, playing, group) + "</div></div>";
    });
    return h + "</div>";
  }
  var PAGE = 10;

  function openRoom(room) {
    var data = [], scr, cursor = null, more = false, busy = false, sel = 0, playing = null;

    function refresh() {
      K.load("GET", "/api/matrix/rooms/" + encodeURIComponent(room.id) + "/messages?limit=" + PAGE, null, function (d) {
        data = d.messages; cursor = d.end; more = !!d.more;
        sel = Math.max(0, data.length - 1);
        draw(true);
      });
    }
    // scrolling up at the top of the list: load 10 more older messages
    function older() {
      if (!more || busy || !cursor) return;
      busy = true;
      K.load("GET", "/api/matrix/rooms/" + encodeURIComponent(room.id) + "/messages?limit=" + PAGE +
        "&before=" + encodeURIComponent(cursor), null, function (d) {
        busy = false;
        data = d.messages.concat(data); cursor = d.end; more = !!d.more;
        sel += d.messages.length;
        draw(false);
        reveal();
      });
    }
    function write() {
      K.push(K.prompt({ title: K.trunc(room.name, 14), label: "Message:", voice: true, emoji: true,
        onDone: function (txt) {
          txt = (txt || "").replace(/^\s+|\s+$/g, "");
          if (!txt) return;
          K.load("POST", "/api/matrix/rooms/" + encodeURIComponent(room.id) + "/send", { text: txt }, function () {
            K.toast("Sent", 1000); refresh();
          });
        } }));
    }
    var base = "/api/matrix/rooms/" + encodeURIComponent(room.id);
    var MAXB = 25 * 1024 * 1024;

    function sendBlob(kind, blob, name, durMs) {
      if (!blob || !blob.size) { K.toast("Empty file"); return; }
      if (blob.size > MAXB) { K.toast("Too big (25 MB max)", 2500); return; }
      var url = base + "/send_media?kind=" + kind + "&name=" + encodeURIComponent(name || "") +
        (durMs ? "&duration=" + Math.round(durMs) : "");
      K.load("POST", url, blob, function () { K.toast("Sent", 1200); refresh(); },
        { raw: blob.type || "application/octet-stream", timeout: 180000 });
    }
    function sendVoice() {
      K.record(function (blob, ms) {
        if (ms < 700) { K.toast("Too short"); return; }
        sendBlob("voice", blob, "voice.ogg", ms);
      }, { raw: true });
    }
    function sendPhoto() {
      K.pick("record", { type: "photos" }, function (b, n) { sendBlob("image", b, n || "photo.jpg"); });
    }
    function sendGallery() {
      K.pick("pick", { type: ["image/jpeg", "image/png", "image/gif"] }, function (b, n) { sendBlob("image", b, n || "image.jpg"); });
    }
    function sendFile() {
      K.pick("pick", { type: ["audio/*", "video/*", "application/pdf", "text/plain", "text/vcard"] },
        function (b, n) { sendBlob(/^image\//.test(b.type) ? "image" : "file", b, n || "file"); });
    }
    function sendPosition() {
      K.toast("Location...", 0);
      K.geo(function (p) {
        K.toast(null);
        if (!p) { K.toast("Location unavailable", 2500); return; }
        K.load("POST", base + "/send_location", { lat: p.lat, lon: p.lon }, function () {
          K.toast("Location sent", 1500); refresh();
        });
      });
    }
    function attach() {
      var items = [
        { label: "Voice message", sub: "record and send", data: { fn: sendVoice } },
        { label: "Photo", sub: "camera", data: { fn: sendPhoto } },
        { label: "Gallery", sub: "existing image", data: { fn: sendGallery } },
        { label: "File", sub: "audio, video, pdf, text", data: { fn: sendFile } },
        { label: "Location", sub: "my location", data: { fn: sendPosition } }
      ];
      var menu = K.list({
        title: "Attach", items: items, okLabel: "Send", hint: "1-5:Select OK:Send <-:Back",
        soft: { r: { label: "Back", fn: K.pop } },
        onEnter: function (it) { K.pop(); it.data.fn(); }
      });
      K.push(menu);
    }
    // ---- bubble display; Up/Down = select a message ----
    function draw(bottom) {
      scr.set(fmt(data, sel, playing, !room.dm, more), !!bottom);
      // a thumbnail finishing loading enlarges its bubble: keep the selected message visible
      hookImgs(scr.root);
      reveal();
      softLabel();
    }
    function hookImgs(el) {
      var ims = el.getElementsByTagName("img");
      for (var k = 0; k < ims.length; k++) ims[k].addEventListener("load", function () { reveal(); updCut(); });
    }
    function reveal() { var e = document.getElementById("m" + sel); if (e) K.reveal(e); }
    function redraw(i) {
      var e = document.getElementById("m" + i);
      if (!e) return;
      e.className = "m" + (data[i].me ? " me" : "") + (i === sel ? " sel" : "");
      e.firstChild.innerHTML = bubble(data[i], playing, !room.dm);
      hookImgs(e);
    }
    function softLabel() {
      var m = data[sel];
      scr.soft.c = { label: !m ? "" : m.media === "audio" ? (playing === m.id ? "Stop" : "Listen") : m.media === "image" ? "View" : "Read", fn: action };
      scr.hint = m && m.media === "audio" ? (playing === m.id ? "OK stop  6 x2  9 text  * stop" : "OK listen  6 x2  9 text") :
        "1 write  3 refresh  4 attach";
      K.refresh();
      updCut();
    }
    // "▼ more" banner when the selected message continues below the screen
    function updCut() {
      var c = document.getElementById("cut"), v = scr.root, e = document.getElementById("m" + sel);
      if (!c) return;
      if (!e || !v || e.offsetTop + e.offsetHeight <= v.scrollTop + v.clientHeight + 2) { c.style.display = "none"; return; }
      c.style.top = (v.offsetTop + v.clientHeight - 14) + "px";
      c.textContent = "\u25BC rest of message (down)";
      c.style.display = "block";
    }
    // a message taller than the screen is read by scrolling before moving to the next one
    function select(d) {
      var v = scr.root, e = document.getElementById("m" + sel);
      if (e) {
        var top = e.offsetTop, bot = top + e.offsetHeight;
        if (d > 0 && bot > v.scrollTop + v.clientHeight + 2) { v.scrollTop = Math.min(v.scrollTop + 50, bot - v.clientHeight + 14); updCut(); return; }
        if (d < 0 && top < v.scrollTop - 2) { v.scrollTop = Math.max(v.scrollTop - 50, top); updCut(); return; }
      }
      var n = sel + d;
      if (n < 0) { older(); return; }
      if (n >= data.length) return;
      var o = sel; sel = n; redraw(o); redraw(sel);
      var ne = document.getElementById("m" + sel);       // going up: we land at the bottom of the previous message
      if (ne) { if (ne.offsetHeight > v.clientHeight) v.scrollTop = d < 0 ? ne.offsetTop + ne.offsetHeight - v.clientHeight : ne.offsetTop; else K.reveal(ne); }
      softLabel();
    }
    function stopped() { var p = playing; playing = null; for (var i = 0; i < data.length; i++) if (data[i].id === p) redraw(i); softLabel(); }
    K.onStop = function () { if (playing) stopped(); };
    function playAt(i, rate) {
      var m = data[i];
      var o = sel;
      K.stopSpeak();
      sel = i; pos = 0; rateNow = rate;
      playing = m.id;
      redraw(o); redraw(sel); reveal(); softLabel();
      K.play(mediaUrl(m, "full"), rate, function () {
        if (playing !== m.id) return;
        stopped();
        var n = sel + 1;                                   // consecutive voice messages: automatic chaining
        if (n < data.length && data[n].media === "audio") playAt(n, rate);
      }, function (t, d) {
        if (playing !== m.id || !d) return;
        pos = Math.min(1, t / d);
        var e = document.getElementById("m" + sel);
        if (!e) return;
        var sg = e.getElementsByClassName("sg")[0], tm = e.getElementsByClassName("tm")[0], n = Math.round(pos * SEG);
        if (sg && sg.getElementsByClassName("on").length !== n) sg.innerHTML = segs(n);
        if (tm) tm.textContent = mmss(Math.round(t)) + "/" + mmss(Math.round(d));
      });
    }
    function playSel(rate) {
      var m = data[sel];
      if (!m || m.media !== "audio") return;
      if (playing === m.id && !rate) { K.stopSpeak(); return; }
      playAt(sel, rate || 1);
    }
    function transcribeSel() {
      var m = data[sel];
      if (!m || m.media !== "audio" || m.tr) return;
      K.toast("Transcription...", 0);
      K.load("POST", "/api/matrix/media/" + encodeURIComponent(m.id) + "/transcribe", {}, function (r) {
        K.toast(null);
        m.tr = r.text || "(unintelligible)";
        redraw(sel); reveal();
      });
    }
    // viewer: untinted image on a neutral background; # zoom +, * zoom -, arrows move, 0 fit
    function showImage(m) {
      var v = { title: "Image", hint: "# zoom+  * zoom-  arrows  0 fit", soft: { r: { label: "Back", fn: K.pop } } };
      var im, box, fit = 1, z = 1, x = 0, y = 0;
      function place() {
        if (!im || !im.naturalWidth) return;
        var w = im.naturalWidth * fit * z, h = im.naturalHeight * fit * z, bw = box.clientWidth, bh = box.clientHeight;
        // center if smaller than the screen, otherwise clamp panning to the edges
        x = w <= bw ? (bw - w) / 2 : Math.min(0, Math.max(bw - w, x));
        y = h <= bh ? (bh - h) / 2 : Math.min(0, Math.max(bh - h, y));
        im.style.width = Math.round(w) + "px"; im.style.height = Math.round(h) + "px";
        im.style.left = Math.round(x) + "px"; im.style.top = Math.round(y) + "px";
        v.soft.c = { label: z > 1 ? "x" + (Math.round(z * 10) / 10) : "" };
        K.refresh();
      }
      function zoom(f) {
        var nz = Math.max(1, Math.min(8, z * f)), cx = box.clientWidth / 2, cy = box.clientHeight / 2;
        x = cx - (cx - x) * nz / z; y = cy - (cy - y) * nz / z;   // zoom around the screen center
        z = nz; place();
      }
      v.mount = function (root) {
        root.innerHTML = '<div class="iv"><img alt=""></div>';
        box = root.firstChild; im = box.firstChild;
        im.addEventListener("load", function () {
          fit = Math.min(box.clientWidth / im.naturalWidth, box.clientHeight / im.naturalHeight, 1);
          place();
        });
        im.addEventListener("error", function () { K.toast("Image unavailable", 2500); });
        im.src = mediaUrl(m, "full");
      };
      v.key = function (e) {
        var step = 48;
        switch (e.key) {
          case "#": case "3": zoom(1.5); return true;
          case "*": case "1": zoom(1 / 1.5); return true;
          case "0": case "5": z = 1; place(); return true;
          case "ArrowLeft": x += step; place(); return true;
          case "ArrowRight": x -= step; place(); return true;
          case "ArrowUp": y += step; place(); return true;
          case "ArrowDown": y -= step; place(); return true;
        }
        return false;
      };
      K.push(v);
    }
    function action() {
      var m = data[sel];
      if (!m) return;
      if (m.media === "audio") playSel(1);
      else if (m.media === "image") showImage(m);
      else K.speak((m.me ? "" : m.from + " : ") + m.body);
    }
    scr = K.text({
      title: room.name,
      html: "", hint: "1 write  3 refresh  4 attach",
      onUnmount: function () { var c = document.getElementById("cut"); if (c) c.style.display = "none"; },
      soft: { l: { label: "Write", fn: write }, c: { label: "Read", fn: action }, r: { label: "Back", fn: function () { K.stopSpeak(); K.onStop = null; K.pop(); } } },
      onKey: function (e) {
        if (e.key === "ArrowUp") { select(-1); return true; }
        if (e.key === "ArrowDown") { select(1); return true; }
        if (e.key === "1") { write(); return true; }
        if (e.key === "3") { refresh(); return true; }
        if (e.key === "4") { attach(); return true; }
        if (e.key === "6") { playSel(2); return true; }
        if (e.key === "9") { transcribeSel(); return true; }
        return false;
      },
      onMount: function () { if (!data.length) refresh(); else draw(false); }
    });
    scr.tag = room.net;
    K.push(scr);
  }

  K.start(mainScreen);
})();
