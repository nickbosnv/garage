// Προτάσεις τοποθεσιών: μέσω του server μας, με μικρή αναμονή ώστε να μη φεύγει αίτημα σε κάθε γράμμα.
document.querySelectorAll("[data-place]").forEach((box) => {
  const [text, ll] = box.querySelectorAll("input"), list = box.querySelector("ul");
  let timer, turn = 0;
  const close = () => { list.hidden = true; list.replaceChildren(); };
  text.addEventListener("input", () => {
    ll.value = "";
    clearTimeout(timer);
    const mine = ++turn, q = text.value.trim();
    if (q.length < 3) { close(); return; }
    timer = setTimeout(async () => {
      let found = [];
      try { found = await (await fetch("/trip/places?q=" + encodeURIComponent(q))).json(); } catch { /* χωρίς προτάσεις */ }
      if (mine !== turn) return;
      list.replaceChildren(...found.map((p) => {
        const li = document.createElement("li"), b = document.createElement("button"), s = document.createElement("small");
        b.type = "button"; b.textContent = p.name; s.textContent = p.area; b.append(s);
        b.addEventListener("click", () => { text.value = p.name; ll.value = p.ll; close(); });
        li.append(b);
        return li;
      }));
      list.hidden = !found.length;
    }, 350);
  });
  box.addEventListener("focusout", (ev) => { if (!box.contains(ev.relatedTarget)) setTimeout(close, 200); });
});
// Χάρτης: όλες οι διαδρομές, έντονη η ανοιχτή.
const el = document.getElementById("map");
if (el) {
  const trip = JSON.parse(el.dataset.trip), cards = [...document.querySelectorAll(".routes details")];
  const map = L.map(el, { scrollWheelZoom: false, zoomControl: false });
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 18, referrerPolicy: "strict-origin-when-cross-origin",
    attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>, διαδρομές <a href="https://valhalla.github.io/valhalla/">Valhalla</a>' }).addTo(map);
  map.attributionControl.setPrefix(false);
  const edge = trip.lines.map((l) => L.polyline(l, { interactive: false }).addTo(map));
  const line = trip.lines.map((l, i) => L.polyline(l).addTo(map).on("click", () => { cards[i].open = true; }));
  const booths = L.layerGroup().addTo(map);
  trip.ends.forEach((p) => L.circleMarker(p.map(Number), { radius: 8, color: "#24272b", weight: 3, fillColor: "#fff", fillOpacity: 1 }).addTo(map));
  const show = (on) => {
    line.forEach((l, i) => {
      edge[i].setStyle({ color: "#24272b", weight: i === on ? 9 : 6, opacity: i === on ? 1 : .35 });
      l.setStyle({ color: i === on ? "#ffc61a" : "#7d8b97", weight: i === on ? 5 : 4, opacity: 1 });
    });
    edge[on].bringToFront(); line[on].bringToFront();
    booths.clearLayers();
    trip.tolls[on].forEach(([lat, lon, name]) => L.circleMarker([lat, lon], { radius: 6, color: "#fff", weight: 2, fillColor: "#a00000", fillOpacity: 1 }).bindPopup(name).addTo(booths));
  };
  map.fitBounds(L.featureGroup(line).getBounds(), { padding: [18, 18] });
  show(0);
  cards.forEach((c, i) => c.addEventListener("toggle", () => {
    if (!c.open) return;
    cards.forEach((o) => { if (o !== c) o.open = false; });
    show(i);
  }));
}
