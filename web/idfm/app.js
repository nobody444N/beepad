/* App 5 - IDFM: next departures (2 h) by station, transport type or location */
(function () {
  "use strict";
  var Q = encodeURIComponent;

  function stopItems(a) { return a.map(function (s) { return { label: K.trunc(s.name, 21), sub: (s.town || "") + (s.dist_m != null ? " " + K.dist(s.dist_m) : ""), data: s }; }); }

  // ───────── next departures over 2 h ─────────
  function departures(stop, line) {
    var timer = null, scr;
    function load(silent) {
      var url = "/api/idfm/departures?stop_id=" + Q(stop.id) + "&minutes=120" + (line ? "&line=" + Q(line) : "");
      var fn = silent ? K.api : null;
      function show(d) {
        var head = '<div class="who" style="text-decoration:none">Updated ' + d.now + (line ? " - line " + K.esc(line) : "") + " (2h)</div>";
        if (!d.departures.length) { scr.set(head + "No departures" + (line ? " for line " + K.esc(line) : "") + " in the next 2 hours."); return; }
        var h = head;
        d.departures.forEach(function (p) {
          var when = p.at_stop ? "at platform" : p.in_min < 1 ? "imminent" : p.in_min < 60 ? "in " + p.in_min + " min" : "in " + Math.floor(p.in_min / 60) + "h" + (p.in_min % 60 < 10 ? "0" : "") + (p.in_min % 60);
          var first = "<b>" + p.time + "</b> <b>" + K.esc(p.line || "?") + "</b> " + K.esc(K.trunc((p.dir || "").replace(/\s*\([^)]*\)\s*$/, ""), 22));
          var det = [];
          if (p.cancelled) det.push("CANCELLED");
          else {
            det.push(when);
            if (p.delay_min > 1) det.push("delay " + p.delay_min + " min");
            if (!p.realtime) det.push("scheduled");
          }
          if (p.platform) det.push("PLATFORM " + K.esc(p.platform));
          if (p.train) det.push("train no. " + K.esc(p.train));
          h += '<div class="msg">' + (p.cancelled ? "<s>" + first + "</s>" : first) +
            '<div class="who" style="text-decoration:none">' + det.join(" - ") + "</div></div>";
        });
        if (!d.has_platforms) h += '<div class="who" style="text-decoration:none">Platforms: announced shortly before departure.</div>';
        scr.set(h);
      }
      if (silent) K.api("GET", url, null, function (e, d) { if (!e) show(d); });
      else {
        K.toast("Loading...", 0);
        K.api("GET", url, null, function (e, d) {
          K.toast(null);
          if (e) { scr.set("Error: " + K.esc(String(e)) + "<br><br>5: retry"); return; }
          show(d);
        });
      }
    }
    scr = K.text({
      title: (line ? line + " " : "") + K.trunc(stop.name, line ? 14 : 18), html: "", hint: "1:Map 5:Refresh Up/Dn:Scroll",
      soft: { l: { label: "Refresh", fn: load }, c: { label: "Map", fn: function () { mapOne(stop); } }, r: { label: "Back", fn: K.pop } },
      onKey: function (e) { if (e.key === "5") { load(); return true; } if (e.key === "1") { mapOne(stop); return true; } },
      onMount: function () { load(); timer = setInterval(function () { load(true); }, 30000); },
      onUnmount: function () { clearInterval(timer); }
    });
    K.push(scr);
  }

  function stopList(title, stops, origin, line) {
    var geo = stops.some(function (x) { return x.lat; });
    var scr = K.list({
      title: title, items: stopItems(stops), empty: "No stops", okLabel: "Departures",
      hint: geo ? "OK:Departures  L:Map" : "OK:Departures",
      soft: geo ? { l: { label: "Map" } } : null,
      onEnter: function (it) { departures(it.data, line); },
      onKey: function (e) { if (geo && e.key === "SoftLeft") { stopMap(stops, origin || null); return true; } }
    });
    K.push(scr);
    return scr;
  }

  function pt(s) { return { lat: +s.lat, lon: +s.lon, label: K.trunc(s.name, 22), sub: (s.dist_m != null ? K.dist(s.dist_m) + " " : "") + (s.town || ""), data: s }; }
  // Map of several stops (+ me). Enter = departures of the selected stop.
  function stopMap(stops, origin) {
    var pts = stops.filter(function (s) { return s.lat; }).slice(0, 9).map(pt);
    if (!pts.length) { K.toast("No coordinates"); return; }
    K.push(K.map({ title: "Stops map", origin: origin, points: pts, onSelect: function (p) { departures(p.data); } }));
  }
  // Map of a single stop: to walk there
  function mapOne(stop) {
    if (!stop.lat) { K.toast("No coordinates"); return; }
    K.push(K.map({ title: K.trunc(stop.name, 16), origin: null, points: [pt(stop)] }));
  }

  // ───────── 1. By station (T9 text or voice) ─────────
  function byStation(type) {
    K.push(K.prompt({ title: "Station", label: "Station name:", voice: true, autoSend: false,
      onDone: function (q) {
        q = (q || "").replace(/^\s+|\s+$/g, "").replace(/[.,;]+$/, "");
        if (!q) return;
        K.load("GET", "/api/idfm/search?q=" + Q(q) + (type ? "&type=" + type : ""), null, function (r) {
          stopList("Results", r);
        });
      } }));
  }

  // ───────── 2. By transport type -> line -> station ─────────
  function byType() {
    K.load("GET", "/api/idfm/types", null, function (types) {
      K.push(K.list({ title: "Transport type", items: types.map(function (t) { return { label: t.label, data: t }; }),
        onEnter: function (it) {
          var t = it.data.key;
          K.load("GET", "/api/idfm/lines?type=" + t, null, function (ls) {
            K.push(K.list({ title: it.data.label + ": line", items: ls.map(function (l) { return { label: l.line, sub: l.name, data: l }; }),
              onEnter: function (li) { stationsOfLine(t, li.data.line); } }));
          });
        } }));
    });
  }
  function stationsOfLine(t, line, q) {
    K.load("GET", "/api/idfm/stops?type=" + t + "&line=" + Q(line) + (q ? "&q=" + Q(q) : ""), null, function (r) {
      var scr = stopList("Line " + line, r, null, line);
      scr.soft.l = { label: "Filter", fn: function () {
        K.push(K.prompt({ title: "Filter", label: "Name (voice ok):", voice: true, onDone: function (v) { K.pop(); stationsOfLine(t, line, v); } }));
      } };
      K.refresh();
    });
  }

  // ───────── 3. By location (drop-down menu) ─────────
  function byPlace() {
    K.load("GET", "/api/idfm/places", null, function (places) {
      K.push(K.list({ title: "Location", items: places.map(function (p) { return { label: K.trunc(p.name, 22), data: p }; }),
        hint: "OK:Select  L:My position",
        soft: { l: { label: "GPS" } },
        onKey: function (e) { if (e.key === "SoftLeft") { gps(); return true; } },
        onEnter: function (it) { near(it.data.lat, it.data.lon, it.data.name); } }));
    });
  }
  function gps() { K.toast("Locating...", 0); K.geo(function (p) { K.toast(null); if (p) near(p.lat, p.lon, "Around me"); else near(null, null, "Home"); }); }
  function near(lat, lon, title) {
    var u = "/api/idfm/nearby?radius=600" + (lat != null ? "&lat=" + lat + "&lon=" + lon : "");
    K.load("GET", u, null, function (d) { stopList(K.trunc(title, 18), d.stops, d.origin); });
  }

  // ───────── 4. Route: departure (station or GPS) -> arrival ─────────
  function clean(n) { return (n || "").replace(/\s*\([^)]*\)\s*$/, ""); }

  function pickStop(title, withGps, cb) {
    function bySearch() {
      K.push(K.prompt({ title: title, label: "Station name:", voice: true,
        onDone: function (q) {
          q = (q || "").replace(/^\s+|\s+$/g, "").replace(/[.,;]+$/, "");
          if (!q) return;
          K.load("GET", "/api/idfm/search?q=" + Q(q), null, function (r) {
            K.push(K.list({ title: title, items: stopItems(r), empty: "Aucun arret", okLabel: "Select",
              onEnter: function (it) { K.pop(); cb({ id: it.data.id, name: it.data.name }); } }));
          });
        } }));
    }
    function byGps() {
      K.toast("Locating...", 0);
      K.geo(function (p) {
        K.toast(null);
        if (!p) { K.toast("Position unavailable", 2500); return; }
        cb({ id: p.lat + "," + p.lon, name: "My GPS position" });
      });
    }
    if (!withGps) { bySearch(); return; }
    K.push(K.list({ title: title, okLabel: "Select", hint: "1-2:Select  OK:Open",
      items: [{ label: "A station", sub: "text or voice", data: { fn: bySearch } }, { label: "My GPS position", sub: "GPS", data: { fn: byGps } }],
      onEnter: function (it) { K.pop(); it.data.fn(); } }));
  }

  function summary(j) {
    var pts = j.sections.filter(function (x) { return x.type === "pt"; }).map(function (x) { return x.line; });
    return (j.duration_min < 60 ? j.duration_min + "min" : Math.floor(j.duration_min / 60) + "h" + (j.duration_min % 60 < 10 ? "0" : "") + (j.duration_min % 60)) +
      " - " + (pts.length ? pts.join("+") : "on foot") + (j.transfers ? " - " + j.transfers + " transfers" : (pts.length ? " - direct" : ""));
  }

  function journeyDetail(j, a, b) {
    var h = '<div class="who" style="text-decoration:none">' + K.esc(K.trunc(a.name, 14)) + " > " + K.esc(K.trunc(clean(b.name), 14)) +
      "<br>Departs <b>" + j.dep + "</b> - arrives <b>" + j.arr + "</b> (" + j.duration_min + " min, walk " + j.walk_min + " min)</div>";
    j.sections.forEach(function (s) {
      if (s.type === "walk") {
        h += '<div class="msg">Walk <b>' + s.min + " min</b> to " + K.esc(K.trunc(clean(s.to), 22)) + "</div>";
      } else {
        h += '<div class="msg"><b>' + s.dep + "</b> <b>" + K.esc(s.mode ? s.line + "" : s.line) + "</b> " + K.esc(K.trunc(clean(s.from), 20)) +
          '<div class="who" style="text-decoration:none">to ' + K.esc(K.trunc(clean(s.dir), 20)) + " - " + s.stops + " stop" + (s.stops > 1 ? "s" : "") +
          "<br>arrives <b>" + s.arr + "</b> " + K.esc(K.trunc(clean(s.to), 20)) + "</div></div>";
      }
    });
    K.push(K.text({ title: "Route", html: h, top: true, hint: "Up/Dn:Scroll  <-:Back" }));
  }

  function itinerary() {
    pickStop("From", true, function (a) {
      pickStop("To", false, function (b) {
        K.load("GET", "/api/idfm/journeys?from=" + Q(a.id) + "&to=" + Q(b.id) + "&count=3", null, function (d) {
          var js = d.journeys || [];
          K.push(K.list({ title: K.trunc(clean(a.name), 8) + ">" + K.trunc(clean(b.name), 10), empty: "No route", okLabel: "Detail",
            hint: "1-3:Select  OK:Detail  <-:Back",
            items: js.map(function (j) { return { label: j.dep + " > " + j.arr, sub: summary(j), data: j }; }),
            onEnter: function (it) { journeyDetail(it.data, a, b); } }));
        });
      });
    });
  }

  // ───────── main menu: map first ─────────
  function aroundMe() {
    K.toast("Locating...", 0);
    K.geo(function (p) {
      K.toast(null);
      K.load("GET", "/api/idfm/nearby?radius=800" + (p ? "&lat=" + p.lat + "&lon=" + p.lon : ""), null, function (d) { stopMap(d.stops, p || d.origin); });
    });
  }
  function main() {
    var items = [
      { label: "Map", sub: "stops around me", fn: aroundMe },
      { label: "Search station", sub: "text or voice", fn: function () { byStation(); } },
      { label: "By type", sub: "Metro / RER / Transilien", fn: byType },
      { label: "By location", sub: "places list / GPS", fn: byPlace },
      { label: "Route", sub: "from A to B", fn: itinerary }
    ];
    return K.list({ title: "IDFM", items: items, okLabel: "Select", hint: "1-5:Select  OK:Open",
      soft: { r: { label: "Quit", fn: function () { window.close(); } } },
      onEnter: function (it) { it.fn(); } });
  }
  K.start(main);
})();
