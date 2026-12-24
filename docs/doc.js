/* Beepad docs: copy buttons, mobile menu, current-section highlight */
document.querySelectorAll('.cb').forEach(function (block) {
  var btn = block.querySelector('button'), pre = block.querySelector('code');
  if (!btn || !pre) return;
  btn.addEventListener('click', function () {
    function flash(w) { btn.textContent = w; setTimeout(function () { btn.textContent = 'Copy'; }, 1600); }
    function select() {
      var r = document.createRange(); r.selectNodeContents(pre);
      var s = getSelection(); s.removeAllRanges(); s.addRange(r); flash('Selected');
    }
    if (navigator.clipboard) navigator.clipboard.writeText(pre.innerText).then(function () { flash('Copied'); }, select);
    else select();
  });
});
var side = document.getElementById('side'), burger = document.getElementById('burger');
if (burger) burger.addEventListener('click', function () { side.classList.toggle('open'); });
var links = [].slice.call(document.querySelectorAll('#nav .sub a')), byId = {};
links.forEach(function (a) {
  byId[a.getAttribute('href').replace(/^.*#/, '')] = a;
  a.addEventListener('click', function () { side.classList.remove('open'); });
});
if ('IntersectionObserver' in window && links.length) {
  var io = new IntersectionObserver(function (es) {
    es.forEach(function (e) {
      if (!e.isIntersecting) return;
      links.forEach(function (l) { l.classList.remove('on'); });
      var a = byId[e.target.id]; if (a) a.classList.add('on');
    });
  }, { rootMargin: '-8% 0px -80% 0px' });
  Object.keys(byId).forEach(function (id) { var el = document.getElementById(id); if (el) io.observe(el); });
}
