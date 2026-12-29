// Ροή ανάμεσα στις καρτέλες: η σελίδα γλιστρά, η βελόνα παίρνει φόρα, και αλλάζεις καρτέλα σέρνοντας.
// Φορτώνεται στο <head> χωρίς defer: το pagereveal έρχεται πριν από την πρώτη εικόνα της σελίδας.
(() => {
  const root = document.documentElement, still = matchMedia("(prefers-reduced-motion: reduce)");
  const ANGLES = [-72, -36, 0, 36, 72], tab = root.dataset.tab === undefined ? null : Number(root.dataset.tab);
  const needle = () => document.querySelector(".needle");
  const angleNow = (el) => { const m = new DOMMatrix(getComputedStyle(el).transform); return Math.atan2(m.b, m.a) * 180 / Math.PI; };
  const last = JSON.parse(sessionStorage.getItem("flow") || "null");
  let started = false, going = false;

  const leave = () => { if (tab !== null && needle()) sessionStorage.setItem("flow", JSON.stringify({ tab, angle: angleNow(needle()), flick: going })); };
  addEventListener("pageswap", leave);
  addEventListener("pagehide", leave);

  // Μικρή φόρα προς τα πίσω, επιτάχυνση, λίγο παραπάνω, και κάθεται.
  const sweep = () => {
    const el = needle();
    if (started || !el || !last || still.matches) return;
    started = true;
    const from = last.angle, to = ANGLES[tab], way = to - from;
    if (Math.abs(way) < 1) return;
    const at = (deg, offset, easing) => ({ transform: `rotate(${deg}deg)`, offset, easing });
    el.animate([at(from, 0, "ease-out"), at(from - Math.sign(way) * 5, .14, "cubic-bezier(.7,0,.3,1)"),
      at(to + Math.sign(way) * Math.min(9, Math.abs(way) / 5), .68, "ease-in-out"), at(to - Math.sign(way) * 2.5, .86, "ease-in-out"), at(to, 1)], { duration: 680 });
  };
  addEventListener("pagereveal", (ev) => {
    if (!ev.viewTransition) return;
    if (last && tab !== null && last.tab !== tab) {
      root.dataset.go = tab > last.tab ? "next" : "back";
      if (last.flick) root.dataset.flick = ""; // το δάχτυλο έδωσε ήδη τη φόρα
    }
    ev.viewTransition.ready.then(sweep, sweep);
    ev.viewTransition.finished.finally(() => { delete root.dataset.go; delete root.dataset.flick; });
  });
  addEventListener("load", () => setTimeout(sweep, 60)); // browser χωρίς μεταβάσεις σελίδων: κινείται μόνο η βελόνα

  // Σύρσιμο με το δάχτυλο. Η φωτογραφία μένει έξω: ανοίγει μόνο με το κουμπί της.
  if (root.dataset.swipe === undefined) return;
  const SKIP = "#map, .chips, .garage, .tabs, input, select, textarea, #trip", stops = [0, 1, 3, 4];
  let start = null, dx = 0;
  const parts = () => document.querySelectorAll("body > main, body > .road");
  const move = (x) => parts().forEach((el) => { el.style.transform = x ? `translateX(${x}px)` : ""; });
  const target = (d) => stops[stops.indexOf(tab) + (d < 0 ? 1 : -1)];
  const link = (n) => document.querySelectorAll(".tabs a")[n];
  const reset = () => { move(0); if (needle()) needle().style.transform = ""; start = null; dx = 0; going = false; };
  const settle = () => {
    const from = dx * (target(dx) === undefined ? .18 : .6), el = needle(), deg = angleNow(el);
    reset();
    if (still.matches) return;
    const spring = { duration: 280, easing: "cubic-bezier(.2,.9,.3,1)" };
    parts().forEach((p) => p.animate([{ transform: `translateX(${from}px)` }, { transform: "none" }], spring));
    el.animate([{ transform: `rotate(${deg}deg)` }, { transform: `rotate(${ANGLES[tab]}deg)` }], spring);
  };
  addEventListener("pageshow", reset);
  addEventListener("touchstart", (ev) => {
    const t = ev.touches[0];
    if (going) return;
    if (start && start.drag) settle(); // δεύτερο δάχτυλο: άκυρο
    start = null;
    // οι άκρες της οθόνης ανήκουν στο «πίσω» του κινητού
    if (ev.touches.length > 1 || t.clientX < 24 || t.clientX > innerWidth - 24 || ev.target.closest(SKIP)) return;
    start = { x: t.clientX, y: t.clientY, time: ev.timeStamp, drag: false };
    dx = 0;
  }, { passive: true });
  addEventListener("touchmove", (ev) => {
    if (!start || going) return;
    const t = ev.touches[0], x = t.clientX - start.x, y = t.clientY - start.y;
    if (!start.drag) {
      if (Math.hypot(x, y) < 12) return;
      if (Math.abs(x) < 1.5 * Math.abs(y)) { start = null; return; }
      start.drag = true;
    }
    dx = x;
    const to = target(dx);
    move(dx * (to === undefined ? .18 : .6));
    const share = Math.min(1, Math.abs(dx) / innerWidth);
    needle().style.transform = `rotate(${ANGLES[tab] + (to === undefined ? -Math.sign(dx) * 8 : ANGLES[to] - ANGLES[tab]) * share}deg)`;
  }, { passive: true });
  addEventListener("touchend", (ev) => {
    if (!start || !start.drag) { start = null; return; }
    const fast = Math.abs(dx) / Math.max(1, ev.timeStamp - start.time) > .45, to = target(dx);
    if (to !== undefined && (Math.abs(dx) > innerWidth * .28 || (fast && Math.abs(dx) > 40))) {
      going = true;
      location.href = link(to).href;
      setTimeout(() => { if (going) settle(); }, 6000); // δεν απάντησε ο server
    } else settle();
  });
  addEventListener("touchcancel", () => { if (start && start.drag) settle(); start = null; });
})();
