const $ = (id) => document.getElementById(id);
let last = 0, changing = false;

async function post(path, body) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  if (!r.ok) $("phase").textContent = (await r.json()).detail || "Erreur";
}

function addLine({ role, text }) {
  const li = document.createElement("li");
  const narrator = role === "NARRATEUR";
  if (narrator) li.className = "narr";
  else {
    const who = document.createElement("span");
    who.className = "who";
    who.textContent = role === "MENEUR" ? "Reachy" : role;
    li.append(who);
  }
  li.append(text);
  $("log").append(li);
  $("log").scrollTop = $("log").scrollHeight;
}

async function poll() {
  try {
    const r = await fetch(`/api/status?after=${last}`);
    if (!r.ok) throw new Error();
    const s = await r.json();
    $("phase").textContent = s.phase;
    $("setup").hidden = s.book && !changing;
    $("game").hidden = !s.book || changing;
    $("place").textContent = s.place || "Où commence l'aventure ?";
    const v = s.voices;
    $("voices").hidden = !v.missing;
    $("voices").textContent = `Voix prêtes : ${v.total - v.missing} sur ${v.total}. Reachy prépare les autres quand la table est calme.`;
    $("answer").hidden = !s.question;
    for (const l of s.lines) { addLine(l); last = l.id; }
  } catch { $("phase").textContent = "Connexion à Reachy…"; }
  setTimeout(poll, 700);
}

async function loadBook(path, message, options) {
  $("pdfmsg").textContent = message;
  $("official").disabled = $("pdf").disabled = true;
  try {
    const r = await fetch(path, { method: "POST", ...options });
    const res = await r.json();
    $("pdfmsg").textContent = r.ok ? "" : res.detail;
    if (r.ok) changing = false;
  } catch { $("pdfmsg").textContent = "Reachy ne répond pas. Réessayez."; }
  $("official").disabled = $("pdf").disabled = false;
}
$("official").onclick = () => loadBook("/api/book/official", "Téléchargement du livre (25 Mo)…");
$("pdf").onchange = async (e) => {
  const file = e.target.files[0];
  if (file) await loadBook("/api/book", "Lecture du livre…", { headers: { "Content-Type": "application/pdf" }, body: file });
  e.target.value = "";
};
$("ask").onsubmit = (e) => {
  e.preventDefault();
  const text = $("text").value.trim();
  if (text) { post("/api/say", { text }); $("text").value = ""; }
};
document.querySelectorAll("[data-say]").forEach((b) => (b.onclick = () => post("/api/say", { text: b.dataset.say })));
$("skip").onclick = () => post("/api/skip");
$("change").onclick = () => { changing = true; };
// Deux clics pour effacer la progression (pas de boîte de dialogue)
let armed = null;
$("new").onclick = () => {
  if (armed) { clearTimeout(armed); armed = null; $("new").textContent = "Nouvelle partie"; $("log").replaceChildren(); post("/api/new"); return; }
  $("new").textContent = "Effacer la progression ?";
  armed = setTimeout(() => { armed = null; $("new").textContent = "Nouvelle partie"; }, 4000);
};
poll();
