/* App 2 — Chat with the Hermes agent (text or voice, answer readable or listenable) */
(function () {
  "use strict";
  var log = [], lastAnswer = "", scr;

  function render() {
    scr.set(log.length ? log.map(function (m) {
      return '<div class="msg' + (m.me ? " me" : "") + '"><div class="who">' + (m.me ? "YOU" : "HERMES") + "</div>" + K.esc(m.text) + "</div>";
    }).join("") : "Write (1) or speak (3) to Hermes.", true);
  }

  function send(txt) {
    txt = (txt || "").replace(/^\s+|\s+$/g, "");
    if (!txt) return;
    log.push({ me: true, text: txt }); render();
    K.toast("Hermes is thinking...", 0);
    K.api("POST", "/api/hermes/chat", { text: txt }, function (err, d) {
      K.toast(null);
      if (err) { log.push({ me: false, text: "[error] " + err }); render(); return; }
      lastAnswer = d.answer; log.push({ me: false, text: d.answer }); render();
    }, { timeout: 180000 });
  }
  function write() { K.push(K.prompt({ title: "Message", label: "To Hermes:", voice: true, onDone: send })); }
  function talk() { K.record(function (t) { if (t) send(t); else K.toast("Nothing heard"); }); }   // voice -> sent directly
  function listen() { if (lastAnswer) K.speak(lastAnswer); else K.toast("No answer"); }
  function reset() {
    K.api("POST", "/api/hermes/reset", {}, function () { log = []; lastAnswer = ""; render(); K.toast("New chat"); });
  }

  K.start(function () {
    scr = K.text({
      title: "Hermes AI", html: "", hint: "1:Write 2:Listen 3:Talk 4:New",
      soft: { l: { label: "Write", fn: write }, c: { label: "Talk", fn: talk }, r: { label: "Quit", fn: function () { window.close(); } } },
      onKey: function (e) {
        if (e.key === "1") { write(); return true; }
        if (e.key === "2") { listen(); return true; }
        if (e.key === "3") { talk(); return true; }
        if (e.key === "4") { reset(); return true; }
      },
      onMount: render
    });
    return scr;
  });
})();
