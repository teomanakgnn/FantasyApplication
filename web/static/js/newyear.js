// Yilbasi penceresi: her cihazda bir kez acilir (?newyear=1 yeniden acar). Bitis saatini sunucu verir; acik kalan
// ya da onbellekten gelen sayfada da gecilmesin diye burada da bakilir.
// window.HLNewYear: pencere kapaninca (ya da hic acilmayacaksa hemen) biter; gunun sorusu ustune acilmasin diye bekler.
(function () {
  const dlg = document.getElementById("ny");
  const KEY = "hl_ny_2027";
  let seen = false;
  try { seen = !!localStorage.getItem(KEY); } catch (e) {}
  const force = new URLSearchParams(location.search).get("newyear") === "1";
  if (!dlg || !dlg.showModal || Date.now() > +dlg.dataset.until || (seen && !force)) return;

  let done, raf = 0;
  window.HLNewYear = new Promise((r) => { done = r; });
  dlg.addEventListener("close", () => { cancelAnimationFrame(raf); done(); });
  dlg.addEventListener("click", (e) => { if (e.target === dlg || e.target.closest("[data-ny-close]")) dlg.close(); });
  setTimeout(() => {
    if (document.querySelector("dialog[open]")) return done();      // ziyaretci bu arada baska pencere actiysa araya girme
    dlg.showModal();
    try { localStorage.setItem(KEY, "1"); } catch (e) {}
    fireworks(dlg.querySelector(".ny-sky"));
  }, 700);

  function fireworks(cv) {
    const w = cv.clientWidth, h = cv.clientHeight, dpr = Math.min(2, window.devicePixelRatio || 1), g = cv.getContext("2d");
    cv.width = w * dpr; cv.height = h * dpr; g.scale(dpr, dpr);
    const COLORS = ["#F9D676", "#FF8A3C", "#FFFFFF", "#7FC4FF", "#FF6F91"], sky = h * .5;
    const rnd = (a, b) => a + Math.random() * (b - a);
    const stars = Array.from({ length: 46 }, () => [rnd(0, w), rnd(0, sky), rnd(.4, 1.3), rnd(.25, .8)]);
    let sparks = [], next = 0, last = performance.now();
    const burst = (x, y, n) => {
      const c = COLORS[Math.floor(Math.random() * COLORS.length)], c2 = COLORS[Math.floor(Math.random() * COLORS.length)], v = rnd(70, 125);
      for (let i = 0; i < n; i++) {
        const a = i / n * Math.PI * 2, s = v * (i % 2 ? 1 : .58);
        sparks.push({ x, y, vx: Math.cos(a) * s, vy: Math.sin(a) * s, life: 1, c: i % 2 ? c : c2 });
      }
    };
    const draw = () => {
      g.clearRect(0, 0, w, h);
      g.fillStyle = "#fff";
      stars.forEach(([x, y, r, o]) => { g.globalAlpha = o; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill(); });
      g.lineCap = "round"; g.lineWidth = 2.2;
      sparks.forEach((p) => {
        g.globalAlpha = Math.max(0, p.life); g.strokeStyle = p.c;
        g.beginPath(); g.moveTo(p.x, p.y); g.lineTo(p.x - p.vx * .13, p.y - p.vy * .13); g.stroke();
      });
      g.globalAlpha = 1;
    };
    const step = (dt) => {
      const drag = Math.pow(.32, dt);
      sparks.forEach((p) => { p.x += p.vx * dt; p.y += p.vy * dt; p.vx *= drag; p.vy = p.vy * drag + 34 * dt; p.life -= dt * .62; });
      sparks = sparks.filter((p) => p.life > 0);
    };
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) {   // hareketsiz: uc patlama donmus halde
      [[.17, .17], [.8, .24], [.5, .08]].forEach(([x, y]) => burst(w * x, h * y, 30));
      for (let i = 0; i < 12; i++) step(.04);
      return draw();
    }
    const loop = (now) => {
      const dt = Math.min(.05, (now - last) / 1000); last = now;
      if (now > next) { burst(rnd(w * .1, w * .9), rnd(h * .05, h * .36), 30); next = now + rnd(420, 900); }
      step(dt); draw();
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
  }
})();
