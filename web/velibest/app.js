/* App 4 - VeliBest: map, nearby stations, search, bikes and stats */
(function () {
  "use strict";
  var pos = null, posTried = false;       // pos = my position (GPS, else "home" returned by the server)

  function item(s) {
    return { label: K.trunc(s.name, 21),
      sub: K.dist(s.dist_m) + " " + s.dir + " C" + s.mech + " E" + s.ebikes + " D" + s.docks + " S" + s.score + (s.status !== "active" ? " HS" : ""),
      data: s };
  }

  function getPos(cb) {
    if (posTried) return cb();
    posTried = true;
    K.toast("Locating...", 0);
    K.geo(function (p) { K.toast(null); pos = p; cb(); });
  }

  // o: {query, active} -> cb(stations)
  function fetchStations(o, cb) {
    var at = pos ? "&lat=" + pos.lat + "&lon=" + pos.lon : "";
    var url = o.query ? "/api/velib/search?q=" + encodeURIComponent(o.query) + at
      : "/api/velib/nearby?limit=10" + (o.active ? "&active=true" : "") + at;
    K.load("GET", url, null, function (d) { pos = { lat: d.origin.lat, lon: d.origin.lon }; cb(d.stations); });
  }

  function askQuery(cb) {
    K.push(K.prompt({ title: "Search", label: "Station name (voice ok):", voice: true, onDone: function (v) {
      v = (v || "").replace(/^\s+|\s+$/g, ""); if (v) cb(v);
    } }));
  }

  // Station list (nearby / active / search results)
  function openList(o) {
    var stations = [];
    var scr = K.list({
      title: o.title, empty: "No stations", okLabel: "Detail",
      hint: "OK:Detail L:Map *:Refresh #:Search",
      soft: { l: { label: "Map", fn: function () { if (stations.length) map(stations); } } },
      onEnter: function (it) { detail(it.data, stations); },
      onKey: function (e) {
        if (e.key === "*") { reload(); return true; }
        if (e.key === "#") { askQuery(function (q) { o.query = q; o.title = '"' + K.trunc(q, 12) + '"'; reload(); }); return true; }
      }
    });
    function reload() {
      fetchStations(o, function (st) { stations = st; scr.setItems(st.map(item), true); scr.title = o.title; K.refresh(); });
    }
    var m = scr.mount;
    scr.mount = function (root) { m(root); if (!scr.loaded) { scr.loaded = true; getPos(reload); } };
    K.push(scr);
  }

  function detail(s, ctx) {
    var bar = Math.round(100 * (s.mech + s.ebikes) / Math.max(s.capacity, 1));
    var scr = K.text({
      title: K.trunc(s.name, 20), top: true,
      html: "<b>" + K.esc(s.name) + "</b>\n\nDistance: " + K.dist(s.dist_m) + " (" + s.dir + ")\n" +
        "Status   : " + (s.status === "active" ? "ACTIVE" : K.esc(String(s.status).toUpperCase())) + "\n" +
        "Classic  : " + s.mech + "\nE-bike   : " + s.ebikes + "\nDocks    : " + s.docks + " / " + s.capacity +
        "\nScore    : " + s.score + "/10\n" +
        '<div class="bar"><i style="width:' + bar + '%"></i></div>' +
        "Updated: " + K.esc((s.updated || "").substr(11, 5)) + " UTC",
      hint: "1:Map 2:Bikes  Up/Dn",
      soft: { l: { label: "Map", fn: function () { map(ctx, s); } }, c: { label: "Bikes", fn: function () { bikes(s); } }, r: { label: "Back", fn: K.pop } },
      onKey: function (e) {
        if (e.key === "1") { map(ctx, s); return true; }
        if (e.key === "2") { bikes(s); return true; }
      }
    });
    scr.set = scr.set; K.push(scr);
    // "\n" in innerHTML => white-space: pre-wrap (classe .txt)
  }

  // ───────── bikes of a station: best first ─────────
  function bikeItem(b) {
    var kind = b.type === "elec" ? "E" + (b.battery != null ? b.battery + "%" : "") : "M";
    var ok = b.status === "available";
    return { label: (ok ? "#" + b.rank : "HS") + " " + kind + " score " + b.score,
      sub: (ok ? "" : b.status + " ") + "dock " + (b.dock || "?") + " " + (b.rides != null ? b.rides + " rides" : "") +
        (b.last_ride_ago_min != null ? " " + ago(b.last_ride_ago_min) : (ok ? " never rented" : "")), data: b };
  }
  function ago(m) { return m < 60 ? m + "min" : m < 1440 ? Math.floor(m / 60) + "h" : Math.floor(m / 1440) + "d"; }

  function bikes(st) {
    K.load("GET", "/api/velib/station/" + encodeURIComponent(st.id) + "/bikes", null, function (d) {
      K.push(K.list({ title: "Bikes " + K.trunc(st.name, 14), empty: "No bikes available",
        items: d.bikes.map(bikeItem), okLabel: "Stats",
        hint: d.tracked + " tracked / " + d.total + " (up/down)",
        onEnter: function (it) { bikeStats(it.data); } }));
    });
  }

  function bikeStats(b0) {
    K.load("GET", "/api/velib/bike/" + encodeURIComponent(b0.id), null, function (d) {
      var b = d.bike;
      ["rides", "last_ride_local", "last_ride_ago_min"].forEach(function (k) { if (b[k] == null) b[k] = b0[k]; });   // /bikes/{id} does not provide them
      var h = "<b>" + (b.type === "elec" ? "E-BIKE" : "CLASSIC") + " " + K.esc(b.id.replace("bike_", "#")) + "</b>\n" +
        "Score    : " + b.score + "/100\n" +
        '<div class="bar"><i style="width:' + Math.min(b.score, 100) + '%"></i></div>' +
        (b.type === "elec" ? "Battery  : " + (b.battery != null ? b.battery + "%" : "?") + "\n" : "") +
        "Rating   : " + (b.rate != null ? b.rate + "/5" : "-") + "\n" +
        "Dock     : " + (b.dock || "?") + "\nStation  : " + K.esc(K.trunc(b.station_name, 20)) + "\n" +
        "Rides    : " + (b.rides != null ? b.rides : "-") + "\n" +
        "Last ride: " + (b.last_ride_local || "never") + (b.last_ride_ago_min != null ? " (" + ago(b.last_ride_ago_min) + ")" : "") + "\n";
      if (d.rides.length) {
        h += "\n--- LAST RIDES ---\n";
        d.rides.forEach(function (r) {
          h += r.when + "\n " + K.esc(K.trunc(r.start || "?", 16)) + "\n > " + K.esc(K.trunc(r.end || "?", 16)) + "\n " +
            r.min + "min " + r.km + "km " + r.kmh + "km/h\n";
        });
      } else h += "\nNo rides recorded.";
      K.push(K.text({ title: "Bike " + b.id.replace("bike_", "#"), top: true, html: h, hint: "Up/Dn:Scroll" }));
      // scrolling text: back to the top
    });
  }

  // Real map: up to 9 stations + me; `sel` = target station (walking route shown)
  function map(stations, sel) {
    var list = stations.slice(0, 9), idx = 0;
    if (sel) {
      for (var i = 0; i < stations.length; i++) { if (stations[i].id === sel.id) idx = i; }
      if (idx >= 9) { list = stations.slice(0, 8).concat([sel]); idx = 8; }
    }
    var pts = list.map(function (s) {
      return { lat: s.lat, lon: s.lon, label: K.trunc(s.name, 22), sub: K.dist(s.dist_m) + " C" + s.mech + " E" + s.ebikes + " D" + s.docks, data: s };
    });
    K.push(K.map({ title: "Bikes map", origin: pos, points: pts, sel: idx, onSelect: function (p) { detail(p.data, stations); } }));
  }

  // ───────── main menu: map first ─────────
  function main() {
    var items = [
      { label: "Map", sub: "stations around me", fn: function () { getPos(function () { fetchStations({}, function (st) { map(st); }); }); } },
      { label: "Nearby stations", sub: "list", fn: function () { openList({ title: "Bikes" }); } },
      { label: "Search station", sub: "text or voice", fn: function () {
        askQuery(function (q) { openList({ title: '"' + K.trunc(q, 12) + '"', query: q }); }); } },
      { label: "Active stations", sub: "not in maintenance", fn: function () { openList({ title: "Bikes (active)", active: true }); } }
    ];
    return K.list({ title: "VeliBest", items: items, okLabel: "Select", hint: "1-4:Select  OK:Open",
      soft: { r: { label: "Quit", fn: function () { window.close(); } } },
      onEnter: function (it) { it.fn(); } });
  }
  K.start(main);
})();
