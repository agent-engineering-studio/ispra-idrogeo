// La Mappa dei dati su frane e pericolo: una pagina, un Comune, nessuna allerta.
"use strict";

const COLORS = { P4: "#a50026", P3: "#f46d43", P2: "#fdae61", P1: "#fee08b", AA: "#bdbdbd" };
const STEPS = ["none", "low", "medium", "high", "very high"];
const STEP_CLASS = { none: "class-none", low: "class-low", medium: "class-medium", high: "class-high", "very high": "class-very-high" };
const STEP_COLOR = { none: "#e9ecef", low: "#fee08b", medium: "#fdae61", high: "#f46d43", "very high": "#a50026" };
const KIND = { landslide: "Frana", flood: "Alluvione" };
const PRECISION = { hour: "ora", day: "giorno", interval: "intervallo" };
const SOURCE = { iffi: "IFFI", eventi: "evento" };
// The exposure figures, by hazard: residents (and their share), buildings, cultural heritage.
const EXPOSED = {
  landslide: { residents: "popfr_p3p4", share: "popfrp3p4p", buildings: "ed_fr_p3p4", heritage: "bbccfrp3p4", where: "in pericolo frana P3+P4" },
  flood: { residents: "pop_idr_p2", share: "popidp2_p", buildings: "ed_idr_p2", heritage: "bbcc_id_p2", where: "nello scenario di alluvione P2" },
};
const TOTAL = "pop_res021";
const QUESTIONS = [
  "Quante persone vivono in aree a pericolo frana elevato o molto elevato a {comune}?",
  "Quante frane sono censite a {comune}, e di che tipo?",
  "C'è una frana monitorata a {comune}?",
];
const fmt = (v) => (v === null || v === undefined ? "non disponibile" : typeof v === "number" ? v.toLocaleString("it-IT") : String(v));
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const narrow = () => window.matchMedia("(max-width: 992px)").matches;
const store = {  // per-reader conveniences only: the page works without them
  get(key, fallback) { try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; } },
  set(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* private mode */ } },
};

let config, map, layers = {}, current = 0, last = null;
let exposureKind = store.get("idrogeo.exposure", "landslide");

async function json(url) {
  const r = await fetch(url);
  if (!r.ok) { const e = new Error(`${r.status}`); e.status = r.status; e.body = await r.json().catch(() => ({})); throw e; }
  return r.json();
}

// The name of a layer in the legend, with its key under it. The WMS
// fallback of the landslide hazard has no swatches: its colours are not ours.
function layerLabel(name, kind) {
  const legend = {
    pai: Object.entries(COLORS).map(([k, c]) => `<span class="legend-item"><span class="legend-swatch" style="background:${c}"></span>Frana ${k}</span>`).join(" "),
    iffi: "● frana IFFI",
    dated: "◉ frana datata (ora/giorno) · ○ intervallo · alone = precisione del punto",
  }[kind];
  return esc(name) + (legend ? `<span class="layer-legend">${legend}</span>` : "");
}

function wms(layer, extra = {}) {
  return L.tileLayer.wms(config.wms, { layers: layer, format: "image/png", transparent: true, version: "1.3.0", ...extra });
}

// The legend is always on the map: one checkbox per layer, the key under its name.
function drawLegend() {
  const list = $("legend-list");
  list.innerHTML = "";
  Object.entries(layers).forEach(([label, layer], i) => {
    const row = document.createElement("label");
    row.innerHTML = `<input type="checkbox" id="layer-${i}"><span>${label}</span>`;
    const box = row.querySelector("input");
    box.checked = map.hasLayer(layer);
    box.addEventListener("change", () => (box.checked ? map.addLayer(layer) : map.removeLayer(layer)));
    list.append(row);
  });
}

function legendFold() {
  const box = $("legend-box"), button = $("legend-fold");
  const set = (folded) => {
    box.classList.toggle("folded", folded);
    button.setAttribute("aria-expanded", String(!folded));
    button.setAttribute("aria-label", folded ? "Mostra la legenda" : "Riduci la legenda");
  };
  set(narrow());
  button.addEventListener("click", () => set(!box.classList.contains("folded")));
}

function progress(done, total) {
  $("progress").classList.toggle("on", done < total);
  $("progress").firstElementChild.style.width = `${Math.round((100 * done) / total)}%`;
}

async function showComune(code) {
  const mine = ++current;  // a later choice wins: late answers for this one are dropped
  const live = () => mine === current;
  const params = new URLSearchParams(location.search); params.set("comune", code);
  history.replaceState(null, "", `?${params}`);
  for (const l of Object.values(layers)) { map.removeLayer(l); }
  layers = {}; drawLegend(); $("iffi-hint").textContent = "";

  $("layer-state").textContent = "Caricamento dei dati del Comune…";
  progress(0, 4);
  let p;
  try { p = await json(`api/comune/${code}`); } catch {
    if (live()) { $("layer-state").textContent = "I dati di questo Comune non sono disponibili ora. Riprovate tra poco."; progress(1, 1); }
    return;
  }
  if (!live()) { return; }
  last = p;
  $("title").textContent = `Comune di ${p.name}`;
  $("crumbs").textContent = (p.breadcrumb || []).join(" · ");
  document.title = `${p.name} · Mappa dei dati su frane e pericolo`;
  panel(p);  // the panel first: the layers of a large municipality take longer
  if (p.extent) { map.fitBounds([[p.extent[0][1], p.extent[0][0]], [p.extent[1][1], p.extent[1][0]]]); }

  layers[layerLabel("Confine del Comune", "boundary")] = wms("idrogeo:comuni_2019", { CQL_FILTER: `pro_com=${code}`, opacity: 0.3, pane: "boundary" }).addTo(map);
  layers[layerLabel("Pericolo alluvione (WMS IdroGEO)", "flood")] = wms("idrogeo:pericolosita_alluvioni", { opacity: 0.5 }).addTo(map);
  const state = [];
  let done = 1;
  const step = () => { if (live()) { done += 1; progress(done, 4); $("layer-state").textContent = `Caricamento degli strati della mappa… ${done - 1} di 3`; } };
  $("layer-state").textContent = "Caricamento degli strati della mappa… 0 di 3";
  progress(1, 4);
  await Promise.all([
    json(`api/comune/${code}/pai.geojson`).then((g) => {
      if (!live()) { return; }
      layers[layerLabel("Pericolo frana PAI 2024", "pai")] = L.geoJSON(g, {
        style: (f) => ({ color: COLORS[f.properties.class] || "#666", weight: 0.5, fillOpacity: 0.45 }),
        onEachFeature: (f, l) => l.bindPopup(`Pericolo frana <strong>${esc(f.properties.class)}</strong><br><small>${esc(f.properties.citation)}</small>`),
      }).addTo(map);
    }).catch(() => {
      if (!live()) { return; }
      layers[layerLabel("Pericolo frana (WMS IdroGEO)", "pai-wms")] = wms("idrogeo:pericolosita_frane", { opacity: 0.5 }).addTo(map);
      state.push("La mappa PAI 2024 è in caricamento: per ora il pericolo frana viene dal WMS di IdroGEO.");
    }).finally(step),
    json(`api/comune/${code}/iffi.geojson`).then((g) => {
      if (!live()) { return; }
      layers[layerLabel("Frane censite IFFI", "iffi")] = L.geoJSON(g, {
        pointToLayer: (_f, ll) => L.circleMarker(ll, { radius: 3, color: "#5d4037", weight: 1, fillOpacity: 0.8, pane: "points" }),
        onEachFeature: (f, l) => l.bindPopup(`Frana IFFI ${esc(f.properties.id_frana)}<br>${esc(f.properties.type)}`),
      }).addTo(map);
    }).catch(() => state.push("Le frane IFFI sono in caricamento.")).finally(step),
    json(`api/comune/${code}/dated.geojson`).then((g) => {
      if (!live()) { return; }
      const group = L.layerGroup();
      for (const f of g.features) {
        const d = f.properties, ll = [f.geometry.coordinates[1], f.geometry.coordinates[0]];
        if (d.position_m) { L.circle(ll, { radius: d.position_m, color: "#1565c0", weight: 1, fillOpacity: 0.05, interactive: false }).addTo(group); }
        const filled = d.precision !== "interval";
        L.circleMarker(ll, { radius: d.precision === "hour" ? 7 : 6, color: "#1565c0", weight: 2, fillOpacity: filled ? 0.9 : 0, pane: "dated" })
          .bindPopup(`<strong>${esc(d.start)}${d.end !== d.start ? " – " + esc(d.end) : ""}${d.time ? " ore " + esc(d.time) : ""}</strong><br>
            Precisione della data: ${esc(PRECISION[d.precision] || d.precision)} · del punto: ${d.position_m === null ? "non dichiarata" : d.position_m === 0 ? "esatta" : esc(d.position_m) + " m"}<br>
            Fonte: ${esc(SOURCE[d.source] || d.source)} ${esc(d.id)}<br><small>${esc(d.citation)}</small>`)
          .addTo(group);
      }
      layers[layerLabel(`Frane datate (${g.features.length})`, "dated")] = group.addTo(map);
      $("iffi-hint").textContent = `${fmt(g.features.length)} datate`;
    }).catch(() => state.push("Le frane datate non sono disponibili.")).finally(step),
  ]);
  if (!live()) { return; }
  progress(4, 4);
  drawLegend();
  $("layer-state").textContent = state.join(" ");
}

// Residents, buildings and cultural heritage under one hazard; the reader
// switches hazard. A key the answer lacks reads as a missing value.
function keyFigures(exposure, kind) {
  const found = Object.fromEntries(exposure.map((e) => [e.key, e]));
  const value = (key) => found[key]?.value ?? null;
  const k = EXPOSED[kind];
  const share = value(k.share);
  const tile = (key, label) => `<div class="tile"><div class="tile-value">${esc(fmt(value(key)))}</div><div class="tile-label">${label}</div></div>`;
  return `<div class="tiles" aria-label="Esposti ${esc(k.where)}">
      ${tile(k.residents, `residenti${share === null ? "" : `<br>${esc(fmt(share))}% del totale`}`)}
      ${tile(k.buildings, "edifici")}
      ${tile(k.heritage, "beni culturali")}
    </div>
    <p class="exposure-total">${esc(k.where[0].toUpperCase() + k.where.slice(1))}, su ${esc(fmt(value(TOTAL)))} ${esc((found[TOTAL]?.label || "residenti").toLowerCase())}.</p>`;
}

function exposureToggle() {
  const buttons = [...document.querySelectorAll("#exposure-kind button")];
  const set = (kind) => {
    exposureKind = kind; store.set("idrogeo.exposure", kind);
    for (const b of buttons) { b.setAttribute("aria-pressed", String(b.dataset.kind === kind)); }
    if (last) { $("exposure").innerHTML = keyFigures(last.exposure, kind); }
  };
  buttons.forEach((b) => b.addEventListener("click", () => set(b.dataset.kind)));
  set(exposureKind in EXPOSED ? exposureKind : "landslide");
}

// The plain-language line under each class.
function sentence(kind, c) {
  if (c.share === null) { return "Dato non disponibile per questo Comune."; }
  const pct = `${fmt(Math.round(c.share * 10) / 10)}%`;
  return kind === "landslide"
    ? `Il <strong>${esc(pct)}</strong> del territorio è in pericolo frana elevato o molto elevato (P3+P4, mappa PAI 2024).`
    : `Il <strong>${esc(pct)}</strong> del territorio è nello scenario di alluvione P2 (tempo di ritorno 100–200 anni).`;
}

// The questions: which ones are open is remembered for this reader.
function sections() {
  const open = store.get("idrogeo.sections", []);
  for (const d of document.querySelectorAll("#sections details")) {
    d.open = open.includes(d.id);
    d.addEventListener("toggle", () => store.set("idrogeo.sections", [...document.querySelectorAll("#sections details[open]")].map((x) => x.id)));
  }
}

function panelToggle() {
  const button = $("panel-toggle");
  button.addEventListener("click", () => {
    const closed = document.body.classList.toggle("panel-closed");
    const label = closed ? "Apri il pannello dei dati" : "Chiudi il pannello dei dati";
    button.setAttribute("aria-expanded", String(!closed)); button.setAttribute("aria-label", label);
    button.title = label; button.textContent = closed ? "»" : "«";
    map.invalidateSize();
  });
}

// On a phone the panel is a sheet: the handle raises and lowers it.
function sheet(open) {
  const now = open ?? !document.body.classList.contains("sheet-open");
  document.body.classList.toggle("sheet-open", now);
  $("handle").setAttribute("aria-expanded", String(now));
  $("handle").setAttribute("aria-label", now ? "Riduci il pannello dei dati" : "Espandi il pannello dei dati");
}

function panel(p) {
  const share = (c) => (c.share === null ? "n.d." : fmt(Math.round(c.share * 10) / 10) + "%");
  const classes = Object.entries(p.predisposition);
  $("predisposition").innerHTML = classes.map(([k, c]) =>
    `<div class="pred-card" title="${esc(c.measures)}">
       <div class="pred-top"><span class="pred-kind">${KIND[k]}</span>
         <span class="class-badge ${c.step ? STEP_CLASS[c.step] : "class-na"}">${esc(c.label)}</span>
         <span class="pred-share">${esc(share(c))}</span></div>
       <div class="pred-scale" aria-hidden="true">${STEPS.map((s) => `<span class="${s === c.step ? "on" : ""}" style="background:${STEP_COLOR[s]}"></span>`).join("")}</div>
       <p class="pred-text">${sentence(k, c)}</p>
     </div>`).join("");
  $("measures").innerHTML = classes.map(([k, c]) => `<p>${KIND[k]}: ${esc(c.measures)}: ${esc(share(c))}</p>`).join("");
  $("rule").textContent = `Regola: ${config.rule}. ${config.note}`;
  $("exposure").innerHTML = keyFigures(p.exposure, exposureKind);
  $("ai-questions").innerHTML = QUESTIONS.map((q) => `<li>«${esc(q.replace("{comune}", p.name))}»</li>`).join("");
  const i = p.iffi;
  const most = Math.max(1, ...i.by_type.map((t) => t.n || 0));
  $("iffi").innerHTML = `<div class="tiles iffi-counts">
      <div class="tile"><div class="tile-value">${esc(fmt(i.landslides))}</div><div class="tile-label">frane IFFI</div></div>
      <div class="tile"><div class="tile-value">${esc(fmt(i.events))}</div><div class="tile-label">eventi</div></div>
      <div class="tile"><div class="tile-value">${esc(fmt(i.monitored))}</div><div class="tile-label">monitorate</div></div>
    </div>
    <ul class="bars">${i.by_type.map((t) => `<li><span>${esc(t.type)}</span><span class="bar"><span style="width:${Math.round((100 * (t.n || 0)) / most)}%"></span></span><b>${esc(fmt(t.n))}</b></li>`).join("")}</ul>`;
  const trust = p.reliability;
  $("notes").innerHTML = trust ? trust.notes.map((n) => `<li>${esc(n)}</li>`).join("") : "<li>Non disponibile per questo Comune.</li>";
  $("not-measured").innerHTML = trust ? trust.not_measured.map((n) => `<li>${esc(n)}</li>`).join("") +
    `<li>tabella costruita il ${esc(trust.built_on)}</li>` : "";
  $("citations").innerHTML = Object.values(p.citations).map((c) => `<li>${esc(c)}</li>`).join("");
  $("retrieved").textContent = `Dati letti da IdroGEO il ${p.retrieved_at}.`;
  const base = `api/comune/${p.code}`;
  $("csv").href = `${base}/dati.csv`;
  $("downloads").innerHTML = [
    [`${base}/dati.csv`, "Dati del Comune · CSV"], [`${base}/iffi.geojson`, "Frane IFFI · GeoJSON (CC BY-SA 4.0)"],
    [`${base}/pai.geojson`, "Pericolo frana PAI 2024 · GeoJSON (CC BY 4.0)"], [`${base}/dated.geojson`, "Frane datate · GeoJSON (CC BY-SA 4.0)"],
  ].map(([u, t]) => `<li><a href="${u}" download>${t}</a></li>`).join("");
}

async function contract() {
  const dot = (ok) => {
    $("contract-dot").className = ok ? "ok" : "ko";
    $("contract-label").textContent = ok ? "IdroGEO ok" : "IdroGEO non risponde come previsto";
  };
  try {
    const c = await json("api/contract");
    $("contract").innerHTML = c.checks.map((k) => `<li>${k.ok ? "✅" : "❌"} ${esc(k.name)}${k.detail ? ` <small class="text-muted">${esc(k.detail)}</small>` : ""}</li>`).join("");
    $("contract-time").textContent = `Controllato il ${c.checked_at}.`;
    dot(c.checks.every((k) => k.ok));
  } catch { $("contract").innerHTML = "<li>❌ IdroGEO non risponde.</li>"; dot(false); }
}

async function start() {
  config = await json("api/config");
  $("ente").textContent = config.ente; for (const a of document.querySelectorAll("#bulletin, .note-bulletin")) { a.href = config.bulletin; } $("limen").href = config.limen;
  map = L.map("map", { zoomControl: false });
  L.control.zoom({ position: "topright" }).addTo(map);
  map.createPane("boundary").style.zIndex = 450;  // above the hazard polygons
  map.createPane("points").style.zIndex = 460;    // the IFFI landslides above the polygons
  map.createPane("dated").style.zIndex = 470;     // the dated ones on top: same place, the date wins
  L.tileLayer(config.tiles, { attribution: `${config.tiles_credit} · Dati ISPRA IdroGEO`, maxZoom: 18 }).addTo(map);
  sections(); panelToggle(); legendFold(); exposureToggle();
  $("handle").addEventListener("click", () => sheet());
  const code = Number(new URLSearchParams(location.search).get("comune")) || config.comune;
  $("q").addEventListener("input", async (e) => {
    const found = await json(`api/find?q=${encodeURIComponent(e.target.value)}`).catch(() => []);
    $("found").innerHTML = found.map((m) => `<option value="${esc(m.name)}" data-code="${m.code}">`).join("");
  });
  $("search").addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = $("q").value.trim();
    if (!q) { $("q").focus(); return; }
    const [first] = await json(`api/find?q=${encodeURIComponent(q)}`).catch(() => []);
    if (!first) { $("layer-state").textContent = `Nessun Comune trovato per «${q}».`; return; }
    $("q").value = ""; $("q").blur(); sheet(false);
    showComune(first.code);
  });
  await showComune(code);
  contract();
}

start();
