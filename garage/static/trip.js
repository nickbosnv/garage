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
        b.addEventListener("click", () => { text.value = p.name; ll.value = p.ll; close(); text.dispatchEvent(new Event("placed", { bubbles: true })); });
        li.append(b);
        return li;
      }));
      list.hidden = !found.length;
    }, 350);
  });
  box.addEventListener("focusout", (ev) => { if (!box.contains(ev.relatedTarget)) setTimeout(close, 200); });
});
// Χάρτης: όλες οι διαδρομές, έντονη η ανοιχτή. Πάτημα στον χάρτη ορίζει το διαλεγμένο σημείο.
const el = document.getElementById("map");
if (el && window.L) {
  const trip = JSON.parse(el.dataset.trip), cards = [...document.querySelectorAll(".routes details")], dark = "#24272b";
  const map = L.map(el, { scrollWheelZoom: false, zoomControl: false }).setView([38.6, 23.6], 6);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 18, referrerPolicy: "strict-origin-when-cross-origin",
    attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>, διαδρομές <a href="https://valhalla.github.io/valhalla/">Valhalla</a>' }).addTo(map);
  map.attributionControl.setPrefix(false);
  const edge = trip.lines.map((l) => L.polyline(l, { interactive: false }).addTo(map));
  const line = trip.lines.map((l, i) => L.polyline(l, { bubblingMouseEvents: false }).addTo(map).on("click", () => { cards[i].open = true; }));
  const booths = L.layerGroup().addTo(map);
  const show = (on) => {
    line.forEach((l, i) => {
      edge[i].setStyle({ color: dark, weight: i === on ? 9 : 6, opacity: i === on ? 1 : .35 });
      l.setStyle({ color: i === on ? "#ffc61a" : "#7d8b97", weight: i === on ? 5 : 4, opacity: 1 });
    });
    edge[on].bringToFront(); line[on].bringToFront();
    booths.clearLayers();
    trip.tolls[on].forEach(([lat, lon, name]) => L.circleMarker([lat, lon], { radius: 6, color: "#fff", weight: 2, fillColor: "#a00000", fillOpacity: 1, bubblingMouseEvents: false }).bindPopup(name).addTo(booths));
  };
  if (line.length) { map.fitBounds(L.featureGroup(line).getBounds(), { padding: [18, 18] }); show(0); }
  cards.forEach((c, i) => c.addEventListener("toggle", () => {
    if (!c.open) return;
    cards.forEach((o) => { if (o !== c) o.open = false; });
    show(i);
  }));

  const pick = document.querySelector(".pick"), again = document.getElementById("again"), routes = document.querySelector(".routes");
  const names = { from: "Από", to: "Προς", stop: "Στάση" }, keys = Object.keys(names), pins = {}, turn = {};
  const text = (k) => document.getElementById("p-" + k), ll = (k) => text(k).nextElementSibling;
  const radio = (k) => pick.querySelector(`[value=${k}]`);
  const draw = (k) => {
    if (pins[k]) { pins[k].remove(); delete pins[k]; }
    if (ll(k).value) pins[k] = L.circleMarker(ll(k).value.split(",").map(Number), { radius: 8, color: dark, weight: 3, fillColor: "#fff", fillOpacity: 1, interactive: false })
      .bindTooltip(names[k], { permanent: true, direction: "top", offset: [0, -8] }).addTo(map);
    radio(k).parentElement.querySelector("small").textContent = text(k).value || (k === "stop" ? "Προαιρετικά" : "Δεν ορίστηκε");
  };
  const changed = (k) => {
    draw(k);
    again.hidden = !text("from").value.trim() || !text("to").value.trim();
    if (routes) routes.classList.add("stale");
  };
  keys.forEach((k) => {
    draw(k);
    text(k).addEventListener("input", () => { turn[k] = (turn[k] || 0) + 1; changed(k); });
    text(k).addEventListener("placed", () => { changed(k); map.setView(pins[k].getLatLng(), Math.max(map.getZoom(), 9)); });
  });
  radio(text("from").value ? "to" : "from").checked = true;
  pick.hidden = false;
  map.on("click", async (ev) => {
    const k = pick.querySelector(":checked").value, at = ev.latlng.wrap(), mine = turn[k] = (turn[k] || 0) + 1;
    ll(k).value = `${at.lat.toFixed(5)},${at.lng.toFixed(5)}`;
    text(k).value = "Σημείο στον χάρτη";
    changed(k);
    if (k === "from" && !text("to").value) radio("to").checked = true;
    try {
      const got = await (await fetch(`/trip/here?lat=${at.lat.toFixed(5)}&lon=${at.lng.toFixed(5)}`)).json();
      if (mine === turn[k]) { text(k).value = got.name; draw(k); }
    } catch { /* μένει ανώνυμο, οι συντεταγμένες αρκούν */ }
  });
}
