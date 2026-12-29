// Ανεφοδιασμός: από ποσότητα/τιμή/σύνολο υπολογίζει το τρίτο. Ο server ξαναϋπολογίζει και ελέγχει.
const num = (el) => { let t = el.value.replace(/[\s€]/g, ""); if (t.includes(",")) t = t.replace(/\./g, "").replace(",", "."); return parseFloat(t) || 0; };
const form = document.querySelector("form[data-fuel]");
if (form) {
  const f = { qty: form.qty, price: form.price, cost: form.cost };
  const order = Object.keys(f).filter((k) => f[k].value);
  const calc = () => {
    const [a, b] = order.slice(-2);
    if (!b) return;
    const third = Object.keys(f).find((k) => k !== a && k !== b);
    const q = num(f.qty), p = num(f.price), c = num(f.cost);
    const value = third === "cost" ? q * p : third === "price" ? (q ? c / q : 0) : (p ? c / p : 0);
    f[third].value = value ? value.toFixed(third === "price" ? 3 : 2).replace(".", ",") : "";
  };
  for (const key in f) f[key].addEventListener("input", () => {
    const at = order.indexOf(key); if (at >= 0) order.splice(at, 1);
    if (f[key].value) order.push(key);
    calc();
  });
}
// Αποφυγή διπλής αποθήκευσης με διπλό πάτημα.
document.querySelectorAll("form").forEach((el) => el.addEventListener("submit", (ev) => {
  if (el.dataset.sent) { ev.preventDefault(); return; }
  el.dataset.sent = "1";
  if (el.dataset.busy) el.querySelector("button").textContent = el.dataset.busy;
}));
addEventListener("pageshow", () => document.querySelectorAll("form").forEach((el) => delete el.dataset.sent));
// Πόσες φωτογραφίες διαλέχτηκαν.
document.querySelectorAll("input[type=file]").forEach((el) => el.addEventListener("change", () => {
  const n = el.files.length;
  el.closest("label").classList.toggle("has", n > 0);
  el.closest("label").querySelector("[data-picked]").textContent = !n ? "Δεν διάλεξες αρχείο" : n === 1 ? "1 αρχείο έτοιμο" : `${n} αρχεία έτοιμα`;
}));
