// "Motion" temasi: sayfa acilirken buyuk sayilar sifirdan sayarak dolar.
// Yalnizca bu temada yuklenir; "hareketi azalt" acikken hicbir sey yapmaz.
(function () {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  var NUM = /-?\d+(?:[.,]\d+)?/g;
  function run(el) {
    var text = el.textContent;
    if (!/\d/.test(text) || text.length > 24 || el.children.length) return;
    var parts = [], last = 0, m;
    NUM.lastIndex = 0;
    while ((m = NUM.exec(text))) {
      parts.push(text.slice(last, m.index));
      parts.push({ v: parseFloat(m[0].replace(",", ".")), d: (m[0].split(/[.,]/)[1] || "").length, sep: m[0].indexOf(",") > -1 ? "," : "." });
      last = m.index + m[0].length;
    }
    parts.push(text.slice(last));
    var t0 = null, dur = 900;
    function frame(t) {
      if (t0 === null) t0 = t;
      var k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3);
      el.textContent = parts.map(function (p) {
        return typeof p === "string" ? p : (p.v * e).toFixed(p.d).replace(".", p.sep);
      }).join("");
      if (k < 1) requestAnimationFrame(frame); else el.textContent = text;
    }
    requestAnimationFrame(frame);
  }
  function start() {
    document.querySelectorAll(".kpi-value, .game-score, .leader-score").forEach(function (el) {
      if (!el.classList.contains("hidden-score")) run(el);
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
