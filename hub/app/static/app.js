"use strict";
// Radyodan gelen her metin (gemi adi, cagri mesaji...) guvenilmezdir:
// DOM yalnizca h() ile, yani textContent uzerinden kurulur; innerHTML yok.
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (k === "class") el.className = v;
    else if (k === "style") el.style.cssText = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false)
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  return el;
}
const $ = id => document.getElementById(id);
const fmtTime = ts => new Date(ts * 1000).toLocaleTimeString("tr-TR");
const fmtDate = ts => new Date(ts * 1000).toLocaleString("tr-TR", {weekday: "short", hour: "2-digit", minute: "2-digit"});
const fmtMHz = f => Number(f).toLocaleString("tr-TR", {minimumFractionDigits: 3, maximumFractionDigits: 5});
const num = (v, digits) => Number(v).toLocaleString("tr-TR", {maximumFractionDigits: digits == null ? 3 : digits, useGrouping: false});

let catalog = [], state = null, seq = 0, viewKey = "", cardKey = "", railKey = "", audioKey = "";
let events = [], map = null, markers = {};

// --- hizmet turleri (renk = tur) -----------------------------------------
const SVC = {radio: "yayin", scanner: "hava", acars: "hava", vdl2: "hava", adsb: "hava", ais: "deniz", aprs: "amator",
  pager: "veri", ism: "veri", gsm: "mobil", spectrum: "analiz", iq: "analiz", test: "analiz",
  satdump: "uydu", radiosonde: "uydu", openwebrx: "genel", sdrpp: "genel", phantomsdr: "genel", shinysdr: "genel"};
const svcVar = id => "--svc:var(--" + (SVC[id] || "genel") + ")";

// --- kadran: parcali olcek -----------------------------------------------
// Gercek bir alici kadrani gibi dogrusal degil: servislerin yogun oldugu VHF
// genis, bos araliklar dar. [MHz, konum 0..1]
const SCALE = [[24, 0], [87.5, .05], [108, .19], [174, .56], [400, .62], [470, .76], [860, .81], [960, .885], [1090, .92], [1880, .962], [2200, 1]];
function fx(f) {
  f = Math.max(24, Math.min(2200, f));
  for (let i = 1; i < SCALE.length; i++) if (f <= SCALE[i][0]) {
    const [f0, x0] = SCALE[i - 1], [f1, x1] = SCALE[i];
    return x0 + (x1 - x0) * (f - f0) / (f1 - f0);
  }
  return 1;
}
function xf(x) {
  x = Math.max(0, Math.min(1, x));
  for (let i = 1; i < SCALE.length; i++) if (x <= SCALE[i][1]) {
    const [f0, x0] = SCALE[i - 1], [f1, x1] = SCALE[i];
    return f0 + (f1 - f0) * (x - x0) / (x1 - x0);
  }
  return 2200;
}
const BANDS = [
  {label: "FM yayın", lo: 87.5, hi: 108, svc: "yayin", go: {id: "radio", params: {freq: 93.3, demod: "wbfm"}}, tip: "FM radyo dinle"},
  {label: "Hava bandı", lo: 118, hi: 137, svc: "hava", go: {id: "scanner", preset: "İstanbul hava bandı"}, tip: "Kule ve yaklaşma konuşmalarını tara"},
  {label: "Meteor", lo: 137, hi: 138, svc: "uydu", go: {id: "satdump"}, tip: "Hava uydusu görüntüsü indir (SatDump)"},
  {label: "2 m", lo: 144, hi: 146, svc: "amator", go: {id: "scanner", preset: "Amatör 2 m"}, tip: "Amatör telsiz 2 metre bandını tara"},
  {label: "Deniz", lo: 156, hi: 162.05, svc: "deniz", go: {id: "scanner", preset: "Deniz VHF"}, tip: "Deniz telsiz kanallarını tara"},
  {label: "Sonda", lo: 400, hi: 406, svc: "uydu", go: {id: "radiosonde"}, tip: "Meteoroloji balonlarını izle"},
  {label: "70 cm", lo: 430, hi: 440, svc: "amator", go: {id: "radio", params: {freq: 433.5, demod: "fm"}}, tip: "Amatör telsiz 70 cm"},
  {label: "PMR", lo: 446, hi: 446.2, svc: "amator", go: {id: "scanner", preset: "PMR446 (16 kanal)"}, tip: "El telsizi kanallarını tara"},
  {label: "GSM 900", lo: 925, hi: 960, svc: "mobil", go: {id: "gsm", params: {band: "GSM900"}}, tip: "Çevredeki baz istasyonlarını listele"},
  {label: "DCS 1800", lo: 1805, hi: 1880, svc: "mobil", go: {id: "gsm", params: {band: "DCS1800"}}, tip: "Çevredeki baz istasyonlarını listele"},
];
const PINS = [
  {label: "ACARS", f: 131.725, svc: "hava", go: {id: "acars"}, tip: "Uçak veri mesajlarını çöz"},
  {label: "VDL2", f: 136.975, svc: "hava", go: {id: "vdl2"}, tip: "Uçak sayısal veri bağlantısını çöz"},
  {label: "APRS", f: 144.8, svc: "amator", go: {id: "aprs"}, tip: "Amatör konum paketlerini çöz"},
  {label: "Çağrı", f: 153.35, svc: "veri", go: {id: "pager"}, tip: "Çağrı cihazı mesajlarını çöz"},
  {label: "AIS", f: 162.0, svc: "deniz", go: {id: "ais"}, tip: "Gemileri haritada izle"},
  {label: "433", f: 433.92, svc: "veri", go: {id: "ism", params: {band: "433"}}, tip: "Kablosuz sensörleri çöz"},
  {label: "868", f: 868.3, svc: "veri", go: {id: "ism", params: {band: "868"}}, tip: "Kablosuz sensörleri çöz"},
  {label: "ADS-B", f: 1090, svc: "hava", adsb: true, tip: "Uçak takip haritası"},
  {label: "Hidrojen", f: 1420.4, svc: "analiz", go: {id: "spectrum", params: {start: 1419, end: 1422, bin: 5}}, tip: "Hidrojen çizgisini tara"},
];
const DEFAULT_HINT = "Bir banda ya da servise tıkla; boş bir yere tıklarsan radyo o frekansa ayarlanır.";
const guessDemod = f => f >= 87.5 && f <= 108 ? "wbfm" : f >= 108 && f < 137 ? "am" : "fm";

function launch(go) {
  let params = go.params || {};
  if (go.preset) {
    const it = item(go.id), p = it && it.presets.find(x => x.label === go.preset);
    if (p) params = p.params;
  }
  start(go.id, params);
}

function buildDial() {
  const dial = $("dial"), hint = $("dialHint");
  const say = t => () => { hint.textContent = t; };
  const kids = [];
  const stagger = (items, pos, tops, estimate) => {  // cakisan etiketleri alt satira kaydir
    const lastEnd = tops.map(() => -1e9);
    for (const it of items.slice().sort((a, b) => pos(a) - pos(b))) {
      const w = estimate(it), x = pos(it) * 980;
      let row = lastEnd.findIndex(end => x - w / 2 > end + 4);
      if (row < 0) row = lastEnd.indexOf(Math.min(...lastEnd));
      lastEnd[row] = x + w / 2;
      it.row = row;
    }
  };
  const width = it => it.label.length * 7.2 + 12;
  stagger(BANDS, b => fx((b.lo + b.hi) / 2), [0, 1], width);
  stagger(PINS, p => fx(p.f), [0, 1, 2], width);

  for (const b of BANDS) {
    const x0 = fx(b.lo), x1 = fx(b.hi), mid = (x0 + x1) / 2, top = 6 + b.row * 24;
    const click = ev => { ev.stopPropagation(); launch(b.go); };
    kids.push(h("button", {class: "d-band", style: `left:${x0 * 100}%;width:${(x1 - x0) * 100}%;--svc:var(--${b.svc})`,
      "data-lo": b.lo, "data-hi": b.hi, "aria-label": b.label + ": " + b.tip, onclick: click, onmouseenter: say(`${b.label}, ${num(b.lo)}–${num(b.hi)} MHz. ${b.tip}.`)}));
    kids.push(h("span", {class: "d-lead", style: `left:${mid * 100}%;top:${top + 22}px;height:${58 - top - 22}px;--svc:var(--${b.svc})`}));
    kids.push(h("button", {class: "d-lab", style: `left:${mid * 100}%;top:${top}px;--svc:var(--${b.svc})`, tabindex: "-1",
      onclick: click, onmouseenter: say(`${b.label}, ${num(b.lo)}–${num(b.hi)} MHz. ${b.tip}.`)}, b.label));
  }
  const axis = h("div", {class: "d-axis"});
  for (const [f] of SCALE) axis.append(h("span", {class: "d-tick", style: `left:${fx(f) * 100}%`}),
    h("span", {class: "d-num", style: `left:${Math.min(98.6, Math.max(1.2, fx(f) * 100))}%`}, f.toLocaleString("tr-TR", {useGrouping: false}) + (f === 24 ? " MHz" : "")));
  for (const f of [118, 130, 137, 146, 156, 162, 430, 440, 446]) axis.append(h("span", {class: "d-tick minor", style: `left:${fx(f) * 100}%`}));
  kids.push(axis);
  for (const p of PINS) {
    const x = fx(p.f), top = 136 + p.row * 22;
    const click = ev => { ev.stopPropagation(); p.adsb ? openAdsb() : launch(p.go); };
    const tip = say(`${p.label}, ${fmtMHz(p.f)} MHz. ${p.tip}.`);
    kids.push(h("span", {class: "d-lead", style: `left:${x * 100}%;top:110px;height:${top - 108}px;--svc:var(--${p.svc})`}));
    kids.push(h("button", {class: "d-pin", style: `left:${x * 100}%;--svc:var(--${p.svc})`, "data-id": p.adsb ? "adsb" : p.go.id, "data-lo": p.f - .3, "data-hi": p.f + .3,
      "aria-label": p.label + ": " + p.tip, onclick: click, onmouseenter: tip}));
    kids.push(h("button", {class: "d-lab", style: `left:${x * 100}%;top:${top}px;--svc:var(--${p.svc})`, tabindex: "-1", onclick: click, onmouseenter: tip}, p.label));
  }
  kids.push(h("div", {class: "d-cursor", id: "dCursor"}),
    h("div", {class: "d-needle fixed", id: "needleAdsb", hidden: true}, h("span", {})),
    h("div", {class: "d-needle", id: "needleMode", hidden: true}, h("span", {})));
  dial.replaceChildren(...kids);

  const at = ev => { const r = dial.getBoundingClientRect(); return (ev.clientX - r.left) / r.width; };
  dial.addEventListener("mousemove", ev => {
    $("dCursor").style.left = at(ev) * 100 + "%";
    if (ev.target === dial || ev.target.classList.contains("d-axis"))
      hint.textContent = `${fmtMHz(Math.round(xf(at(ev)) * 40) / 40)} MHz. Tıkla, radyo buraya ayarlansın.`;
  });
  dial.addEventListener("mouseleave", () => { hint.textContent = DEFAULT_HINT; });
  dial.addEventListener("click", ev => {
    if (ev.target.closest("button")) return;
    const f = Math.round(xf(at(ev)) * 40) / 40;   // 25 kHz adim
    start("radio", {freq: f, demod: guessDemod(f)});
  });
}

function tunedTo(a) {  // etkin modun kadrandaki yeri: [alt, ust, etiket]
  if (!a || a.kind !== "mode") return null;
  const p = a.params || {};
  if (p.freq != null) return [p.freq, p.freq, fmtMHz(p.freq) + " MHz"];
  if (p.freqs) return [Math.min(...p.freqs), Math.max(...p.freqs), p.freqs.length + " frekans"];
  if (p.start != null) return [p.start, p.end, `${num(p.start)}–${num(p.end)} MHz`];
  const fixed = {ais: [161.975, 162.025, "AIS"], gsm: p.band === "DCS1800" ? [1805, 1880, "DCS 1800"] : [925, 960, "GSM 900"],
    ism: {433: [433.92, 433.92, "433,92 MHz"], 868: [868.3, 868.3, "868,3 MHz"], 315: [315, 315, "315 MHz"], both: [433.92, 868.3, "433 + 868"]}[p.band]};
  return fixed[a.id] || null;
}
function placeNeedle(el, span, label) {
  if (!span) { el.hidden = true; return; }
  const x0 = fx(span[0]), x1 = fx(span[1]);
  el.hidden = false;
  el.style.left = x0 * 100 + "%";
  el.style.width = (x1 - x0) * 100 + "%";
  el.classList.toggle("range", x1 - x0 > .004);
  el.classList.toggle("flip", x0 > .8);
  el.firstChild.textContent = label;
}
function renderDial() {
  const a = state.active;
  placeNeedle($("needleMode"), a && a.status !== "error" ? tunedTo(a) : null, a ? (tunedTo(a) || [])[2] : "");
  placeNeedle($("needleAdsb"), state.adsb.state === "running" ? [1090, 1090] : null, "ADS-B");
  // Bir band ya da servis, alici o an onun frekansindaysa vurgulanir.
  const span = a && a.status !== "error" ? tunedTo(a) : null;
  for (const el of document.querySelectorAll(".d-band,.d-pin")) {
    const hit = span && span[0] <= +el.dataset.hi && span[1] >= +el.dataset.lo && (!el.dataset.id || el.dataset.id === a.id);
    el.classList.toggle("on", !!hit || el.dataset.id === "adsb" && state.adsb.state === "running");
  }
}

// --- API ------------------------------------------------------------------
function toast(msg) {
  const t = $("toast"); t.textContent = msg; t.style.display = "block";
  clearTimeout(toast.timer); toast.timer = setTimeout(() => { t.style.display = "none"; }, 6000);
}
async function api(path, body, method) {
  const opt = body === undefined ? {method: method || "GET"} :
    {method: method || "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)};
  const res = await fetch(path, opt);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || "Sunucu hatası " + res.status);
  return data;
}
const act = (path, body, method) => api(path, body, method).then(refresh).catch(e => toast(e.message));
const start = (id, params) => act("/api/start", {id, params: params || {}});
const item = id => catalog.find(c => c.id === id);
const hostUrl = port => location.protocol + "//" + location.hostname + ":" + port + "/";
const openAdsb = () => state.adsb.state === "running" ? window.open(hostUrl(state.adsb.port), "_blank", "noopener") : act("/api/adsb", {on: true});
const STATUS = {running: "Çalışıyor", starting: "Başlatılıyor", error: "Hata", finished: "Tamamlandı", stopped: "Kapalı"};

// --- alicilar ---------------------------------------------------------------
function renderReceivers() {
  const a = state.active, adsb = state.adsb, out = [];
  for (const d of state.dongles) {
    const forAdsb = d.role === "adsb" || d.role === "ortak" && !a;
    let lamp = "", what = "Boşta";
    if (forAdsb && adsb.state !== "stopped") { lamp = adsb.state; what = "ADS-B uçak takip, 1090 MHz"; }
    if (d.role !== "adsb" && a) { lamp = a.status === "finished" ? "running" : a.status; what = (item(a.id) || {name: a.id}).name; }
    if (d.role === "ortak" && adsb.paused && a) what += " (ADS-B bekliyor)";
    const kids = [h("span", {class: "lamp " + lamp}), h("div", {}, h("div", {class: "rx-name"}, d.product), h("div", {class: "rx-what"}, what))];
    if (forAdsb) {
      if (adsb.state === "running") kids.push(h("a", {class: "btn sm", href: hostUrl(adsb.port), target: "_blank", rel: "noopener"}, "Haritayı aç"));
      kids.push(h("button", {class: "btn sm", disabled: !!state.switching, onclick: () => act("/api/adsb", {on: adsb.state === "stopped"})},
        adsb.state === "stopped" ? "ADS-B'yi başlat" : "ADS-B'yi durdur"));
    }
    out.push(h("div", {class: "rx", title: `${d.manufacturer} ${d.product}, seri ${d.serial}`}, kids));
  }
  if (!state.dongles.length) out.push(h("div", {class: "rx"}, h("span", {class: "lamp error"}),
    h("div", {}, h("div", {class: "rx-name"}, "Alıcı bulunamadı"), h("div", {class: "rx-what"}, "RTL-SDR'ı USB'ye tak; birkaç saniyede görünür."))));
  $("receivers").replaceChildren(...out);
}

// --- mod listesi ------------------------------------------------------------
function renderRail() {
  const key = (state.active ? state.active.id : "") + "|" + !!state.switching + "|" + catalog.length;
  if (key === railKey) return;
  railKey = key;
  const out = [];
  for (const cat of [...new Set(catalog.map(c => c.category))]) {
    out.push(h("h2", {}, cat));
    for (const c of catalog.filter(x => x.category === cat))
      out.push(h("button", {class: "mode" + (state.active && state.active.id === c.id ? " on" : ""), style: svcVar(c.id),
        disabled: !!state.switching, onclick: () => start(c.id, {})}, h("b", {}, c.name), h("small", {}, c.description)));
  }
  $("rail").replaceChildren(...out);
}

// --- etkin mod karti --------------------------------------------------------
const STEP = {wbfm: .1, am: .025, fm: .0125, usb: .001, lsb: .001};

function renderActive() {
  const a = state.active, box = $("active");
  if (!a) {
    const key = "idle|" + (state.switching ? state.switching.label : "") + state.shared;
    if (key === cardKey) return;
    cardKey = key;
    box.replaceChildren(h("div", {class: "card idle"},
      h("div", {class: "now-title"}, state.switching ? state.switching.label + "…" : "Alıcı boşta"),
      h("p", {}, state.shared
        ? "Tek alıcı takılı. Bir mod başlattığında ADS-B duraklar, modu durdurduğunda kendiliğinden geri gelir."
        : "Yukarıdaki kadrandan bir yere tıkla ya da soldaki listeden bir mod seç.")));
    return;
  }
  const it = item(a.id) || {name: a.id, schema: [], presets: [], description: ""};
  const key = [a.id, a.status, JSON.stringify(a.params), state.switching ? state.switching.label : "", a.error, !!a.recording].join("|");
  if (key !== cardKey) {
    cardKey = key; audioKey = "";
    const p = a.params || {}, tuned = tunedTo(a);
    const big = p.freq != null
      ? h("div", {class: "now-freq"}, fmtMHz(p.freq), h("small", {}, "MHz"))
      : h("div", {class: "now-title"}, tuned ? tuned[2] : it.name);
    const status = state.switching ? state.switching.label + "…" : STATUS[a.status] || a.status;
    const actions = [];
    if (a.kind === "stack" && a.status === "running")
      actions.push(h("a", {class: "btn go", href: hostUrl(a.port || state.web_port), target: "_blank", rel: "noopener"}, "Arayüzü aç"));
    if (it.audio && a.status === "running")
      actions.push(h("button", {class: "btn rec" + (a.recording ? " on" : ""), onclick: () => act("/api/record", {on: !a.recording})}, a.recording ? "Kaydı bitir" : "Kaydet"));
    actions.push(h("button", {class: "btn stop", disabled: !!state.switching, onclick: () => act("/api/stop", {})}, "Durdur"));
    const kids = [h("div", {class: "now"},
      h("div", {class: "now-main", style: svcVar(a.id)},
        h("div", {class: "now-name"}, h("span", {class: "lamp " + (a.status === "finished" ? "running" : a.status)}), p.freq != null || tuned ? it.name : status),
        big, h("div", {class: "now-sub"}, (p.freq != null || tuned ? status + ". " : "") + it.description)),
      h("div", {class: "now-actions"}, actions))];
    if (a.error) kids.push(h("div", {class: "alert"}, a.error));
    if (it.audio) kids.push(h("div", {class: "listen"},
      h("audio", {id: "player", controls: true, preload: "none"}),
      h("div", {class: "meter"}, h("div", {class: "meter-bar"}, h("i", {id: "lvl"})), h("div", {class: "meter-txt", id: "sq"}, "")),
      p.freq != null && STEP[p.demod || "fm"] ? h("div", {class: "nudge"}, [-1, 1].map(dir => {
        const step = STEP[p.demod || "fm"];
        return h("button", {class: "btn sm", title: (dir < 0 ? "Aşağı " : "Yukarı ") + num(step * 1000) + " kHz",
          onclick: () => start(a.id, Object.assign({}, p, {freq: Math.round((p.freq + dir * step) * 1e5) / 1e5}))}, (dir < 0 ? "− " : "+ ") + num(step * 1000) + " kHz");
      })) : null));
    if (it.schema.length) kids.push(tuneForm(it, p));
    if (it.presets.length) kids.push(presetList(it, p));
    box.replaceChildren(h("div", {class: "card"}, kids));
  }
  if (it.audio) {
    const pl = $("player"), want = a.status === "running" ? a.id + a.since : "";
    if (pl && want !== audioKey) {
      audioKey = want;
      if (want && !location.search.includes("noaudio")) { pl.src = "/stream.mp3?t=" + Date.now(); pl.play().catch(() => {}); } else pl.removeAttribute("src");
    }
    if ($("lvl")) $("lvl").style.width = Math.round(Math.min(1, (a.level || 0) * 1.6) * 100) + "%";
    if ($("sq")) $("sq").textContent = a.status !== "running" ? "" : a.squelch_open ? "Sinyal var" : "Sessiz, susturucu kapalı";
  }
}

function tuneForm(it, params) {
  const form = h("form", {class: "tune"});
  for (const s of it.schema) {
    let input, value = params[s.key];
    const id = "f_" + s.key;
    if (s.type === "choice") {
      input = h("select", {id, name: s.key}, s.options.map(o => h("option", {value: o.value, selected: String(o.value) === String(value)}, o.label)));
    } else {
      if (Array.isArray(value)) value = value.join(", ");
      if (value === "auto") value = "otomatik";
      input = h("input", {id, name: s.key, value: value == null ? "" : value, autocomplete: "off",
        inputmode: s.type === "freqlist" || s.type === "gain" ? "text" : "decimal"});
    }
    form.append(h("div", {class: s.type === "freqlist" ? "wide" : ""}, h("label", {for: id}, s.label), input));
  }
  form.append(h("div", {}, h("button", {class: "btn go", type: "submit"}, "Uygula")));
  form.addEventListener("submit", ev => {
    ev.preventDefault();
    const out = {};
    for (const s of it.schema) {
      const raw = form.elements[s.key].value;
      const opt = s.type === "choice" && s.options.find(o => String(o.value) === raw);
      out[s.key] = opt ? opt.value : raw;
    }
    start(it.id, out);
  });
  return form;
}

function presetList(it, cur) {
  const dl = h("dl", {class: "presets"});
  for (const group of [...new Set(it.presets.map(p => p.group))]) {
    dl.append(h("dt", {}, group), h("dd", {}, it.presets.filter(p => p.group === group).map(p =>
      h("button", {class: "btn sm", type: "button", onclick: () => start(it.id, Object.assign({}, cur, p.params))}, p.label))));
  }
  return dl;
}

// --- veri gorunumleri -------------------------------------------------------
const COLS = {
  ais: [["name", "Ad"], ["mmsi", "MMSI"], ["speed", "Hız (kn)"], ["course", "Rota"], ["destination", "Varış"], ["count", "Mesaj"], ["ts", "Son"]],
  aprs: [["src", "Çağrı adı"], ["dst", "Hedef"], ["path", "Yol"], ["text", "İçerik"], ["count", "Paket"], ["ts", "Son"]],
  ism: [["model", "Cihaz"], ["id", "Kimlik"], ["channel", "Kanal"], ["fields", "Veri"], ["level", "RSSI"], ["count", "Adet"], ["ts", "Son"]],
  gsm: [["arfcn", "ARFCN"], ["freq", "MHz"], ["operator", "Operatör"], ["mcc", "MCC"], ["mnc", "MNC"], ["lac", "LAC"], ["cid", "Hücre"], ["level", "Güç"]],
  acars: [["ts", "Saat"], ["freq", "MHz"], ["tail", "Tescil"], ["flight", "Uçuş"], ["label", "Etiket"], ["text", "Mesaj"]],
  vdl2: [["ts", "Saat"], ["freq", "MHz"], ["src", "Kaynak"], ["dst", "Hedef"], ["kind", "Tür"], ["tail", "Tescil"], ["flight", "Uçuş"], ["text", "Mesaj"]],
  pager: [["ts", "Saat"], ["proto", "Protokol"], ["address", "Adres"], ["kind", "Tür"], ["text", "Mesaj"]],
};
const ENTITY = new Set(["ais", "aprs", "ism", "gsm"]);
const WAITING = {
  ais: "Henüz gemi yok. AIS dikey polarizasyonlu bir VHF anteni ve denizi gören bir konum ister.",
  aprs: "Henüz paket yok. APRS trafiği seyrektir; birkaç dakika bekle.",
  ism: "Henüz cihaz duyulmadı. Sensörler genelde 30–60 saniyede bir yayın yapar.",
  gsm: "Tarama sürüyor. Bulunan hücreler burada listelenecek.",
  acars: "Henüz mesaj yok. ACARS için üstünden uçak geçmesi ve hava bandı anteni gerekir.",
  vdl2: "Henüz mesaj yok. VDL2 için üstünden uçak geçmesi ve hava bandı anteni gerekir.",
  pager: "Henüz çağrı yok. Frekansın bölgende kullanıldığından emin ol.",
};
function cell(key, v) {
  if (v == null || v === "") return "";
  if (v instanceof Node) return v;
  if (key === "ts") return fmtTime(v);
  if (key === "fields") return Object.entries(v).map(([k, x]) => k + ": " + x).join(", ");
  return typeof v === "object" ? JSON.stringify(v) : v;
}
function tableOf(cols, rows, emptyText) {
  if (!rows.length) return h("p", {class: "empty"}, emptyText || "Henüz veri yok.");
  return h("div", {class: "scroll"}, h("table", {},
    h("thead", {}, h("tr", {}, cols.map(c => h("th", {}, c[1])))),
    h("tbody", {}, rows.map(r => h("tr", {}, cols.map(c => h("td", {}, cell(c[0], r[c[0]]))))))));
}

function setupView() {
  const a = state.active, it = a && item(a.id);
  const key = a && it && it.kind === "mode" && it.view !== "audio" ? a.id + a.since : "";
  if (key === viewKey) return;
  viewKey = key; events = []; markers = {};
  if (map) { map.remove(); map = null; }
  if (!key) { $("view").replaceChildren(); return; }
  const kids = [];
  if (it.view === "map") kids.push(h("div", {id: "map"}));
  if (it.view === "spectrum") kids.push(h("canvas", {class: "scope", id: "plot", width: 1200, height: 230}),
    h("canvas", {class: "scope", id: "fall", width: 1200, height: 220}), h("div", {class: "peaks", id: "peaks"}));
  kids.push(h("div", {id: "data"}));
  $("view").replaceChildren(h("div", {class: "card", style: "margin-top:14px"}, kids));
  if (it.view === "map" && window.L) {
    map = L.map("map").setView([41.0, 29.0], 9);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {maxZoom: 18, attribution: "© OpenStreetMap katkıcıları"}).addTo(map);
  }
}

async function pollData() {
  const a = state && state.active, it = a && item(a.id);
  if (!a || !it || it.kind !== "mode" || !viewKey) return;
  const r = await api("/api/events?since=" + seq);
  seq = r.seq;
  events = events.concat(r.events).slice(-300);
  if (r.sweep) drawSweep(r.sweep);
  const data = $("data"); if (!data) return;
  const cols = COLS[a.id];
  if (ENTITY.has(a.id)) {
    const ents = (await api("/api/entities")).items.sort((x, y) => y.ts - x.ts);
    const done = events.filter(e => e.done).slice(-1).map(e => h("p", {class: "empty"}, e.text));
    data.replaceChildren(...done, tableOf(cols, ents, done.length ? "" : WAITING[a.id]));
    if (map) drawMap(ents);
  } else if (cols) {
    data.replaceChildren(tableOf(cols, events.slice().reverse(), WAITING[a.id]));
  } else if (it.view !== "spectrum") {
    const rows = events.filter(e => e.text).slice(-60).reverse();
    data.replaceChildren(rows.length ? h("div", {class: "scroll lines"}, rows.map(e => h("div", {}, h("time", {}, fmtTime(e.ts)), e.text)))
      : h("p", {class: "empty"}, "Henüz çıktı yok."));
  } else if (!r.sweep && !$("plot").dataset.drawn) {
    data.replaceChildren(h("p", {class: "empty"}, "İlk tarama birkaç saniye sürer."));
  }
}

function drawMap(ents) {
  const pts = [];
  for (const e of ents) {
    if (e.lat == null || e.lon == null) continue;
    pts.push([e.lat, e.lon]);
    const label = (e.name || e.key) + (e.speed != null ? ", " + e.speed + " kn" : "");
    if (markers[e.key]) markers[e.key].setLatLng([e.lat, e.lon]).setTooltipContent(label);
    else markers[e.key] = L.circleMarker([e.lat, e.lon], {radius: 6, color: "#0b8a8a", weight: 2, fillOpacity: .65}).bindTooltip(label).addTo(map);
  }
  if (pts.length && !map._fitted) { map.fitBounds(pts, {maxZoom: 11, padding: [30, 30]}); map._fitted = true; }
}

function heat(t) {  // 0..1 -> koyu mavi, camgobegi, sari, kirmizi
  const stops = [[7, 11, 15], [18, 60, 120], [20, 150, 150], [235, 200, 70], [224, 48, 30]];
  const x = Math.max(0, Math.min(.999, t)) * (stops.length - 1), i = Math.floor(x), k = x - i;
  return stops[i].map((c, j) => Math.round(c + (stops[i + 1][j] - c) * k));
}
function drawSweep(s) {
  const plot = $("plot"), fall = $("fall"); if (!plot) return;
  plot.dataset.drawn = "1"; $("data").replaceChildren();
  const db = s.db, n = db.length, lo = Math.min(...db), hi = Math.max(...db), span = Math.max(10, hi - lo);
  const ctx = plot.getContext("2d"), W = plot.width, H = plot.height, top = 12, bot = H - 24;
  ctx.clearRect(0, 0, W, H);
  ctx.font = '12px "Archivo", sans-serif'; ctx.fillStyle = "#8ea0b0"; ctx.strokeStyle = "#1d2a36"; ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const y = top + (bot - top) * i / 4;
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
    ctx.fillText((hi - span * i / 4).toFixed(0) + " dB", 6, y - 3);
  }
  const f0 = s.start / 1e6, f1 = (s.start + s.step * n) / 1e6;
  for (let i = 0; i <= 6; i++) {
    const label = num(f0 + (f1 - f0) * i / 6, f1 - f0 < 5 ? 3 : 1);
    ctx.fillText(label, Math.min(W - ctx.measureText(label).width - 4, Math.max(4, W * i / 6 - 14)), H - 7);
  }
  const yOf = v => top + (bot - top) * (hi - v) / span;
  ctx.beginPath(); ctx.moveTo(0, bot);
  db.forEach((v, i) => ctx.lineTo(W * (i + .5) / n, yOf(v)));
  ctx.lineTo(W, bot); ctx.closePath(); ctx.fillStyle = "rgba(63,192,192,.16)"; ctx.fill();
  ctx.beginPath(); db.forEach((v, i) => { const x = W * (i + .5) / n; i ? ctx.lineTo(x, yOf(v)) : ctx.moveTo(x, yOf(v)); });
  ctx.strokeStyle = "#3fc0c0"; ctx.lineWidth = 1.4; ctx.stroke();

  const fc = fall.getContext("2d"), ROW = 4;
  fc.drawImage(fall, 0, 0, fall.width, fall.height - ROW, 0, ROW, fall.width, fall.height - ROW);
  const row = fc.createImageData(fall.width, 1);
  for (let x = 0; x < fall.width; x++) {
    const c = heat((db[Math.min(n - 1, Math.floor(x * n / fall.width))] - lo) / span);
    row.data.set([c[0], c[1], c[2], 255], x * 4);
  }
  for (let y = 0; y < ROW; y++) fc.putImageData(row, 0, y);

  $("peaks").replaceChildren(s.peaks && s.peaks.length
    ? h("dl", {class: "presets"}, h("dt", {}, "En güçlü sinyaller"), h("dd", {}, s.peaks.map(p =>
      h("button", {class: "btn sm", title: "Radyo alıcıda dinle", onclick: () => start("radio", {freq: p.mhz, demod: guessDemod(p.mhz)})},
        `${fmtMHz(p.mhz)} MHz, +${num(p.above, 1)} dB`))))
    : h("p", {class: "empty"}, "Gürültünün belirgin üstünde sinyal yok. Kazancı artırmayı ya da anteni kontrol etmeyi dene."));
}

// --- alt sekmeler -----------------------------------------------------------
async function loadPasses() {
  try {
    const r = await api("/api/passes");
    $("passes").replaceChildren(tableOf([["sat", "Uydu"], ["start", "Başlangıç"], ["dur", "Süre"], ["max_elevation", "En yüksek açı"], ["note", "Ne alınır"], ["go", ""]],
      r.passes.slice(0, 12).map(p => ({sat: p.sat, start: fmtDate(p.rise), dur: Math.round((p.set - p.rise) / 60) + " dk", max_elevation: p.max_elevation + "°", note: p.note,
        go: p.sat === "ISS" ? h("button", {class: "btn sm", onclick: () => start("radio", {freq: p.freq, demod: "fm"})}, "145,800 MHz'i dinle") : ""})),
      "Önümüzdeki 48 saatte 10°'nin üstünde geçiş yok ya da yörünge verisi indirilemedi (internet gerekir)."));
  } catch (e) { $("passes").replaceChildren(h("p", {class: "empty"}, "Geçişler hesaplanamadı: " + e.message)); }
}
async function loadRecs() {
  try {
    const r = await api("/api/recordings");
    $("recs").replaceChildren(tableOf([["name", "Dosya"], ["size", "Boyut"], ["when", "Tarih"], ["ops", ""]], r.items.slice(0, 60).map(f => ({
      name: h("a", {href: "/recordings/" + encodeURIComponent(f.name)}, f.name),
      size: (f.size / 1e6).toLocaleString("tr-TR", {maximumFractionDigits: 1}) + " MB", when: fmtDate(f.mtime),
      ops: h("button", {class: "btn sm", onclick: () => confirm(f.name + " silinsin mi?") && api("/api/recordings/" + encodeURIComponent(f.name), {}, "DELETE").then(loadRecs).catch(e => toast(e.message))}, "Sil")})),
      "Kayıt yok. Bir ses modunda Kaydet'e bas ya da Ham IQ kaydı al."));
  } catch (e) { /* sonraki turda yeniden denenir */ }
}
for (const tab of document.querySelectorAll(".tabs button")) tab.addEventListener("click", () => {
  for (const t of document.querySelectorAll(".tabs button")) {
    t.setAttribute("aria-selected", t === tab);
    $(t.dataset.tab).hidden = t !== tab;
  }
});

// --- dongu ------------------------------------------------------------------
async function refresh() {
  try {
    state = await api("/api/state");
    renderReceivers(); renderDial(); renderRail(); renderActive(); setupView();
    $("hublog").replaceChildren(state.log.length
      ? h("div", {class: "lines"}, state.log.slice().reverse().map(l => h("div", {}, h("time", {}, fmtTime(l.ts)), l.text)))
      : h("p", {class: "empty"}, "Henüz olay yok."));
    await pollData();
  } catch (e) {
    $("receivers").replaceChildren(h("div", {class: "rx"}, h("span", {class: "lamp error"}),
      h("div", {}, h("div", {class: "rx-name"}, "Hub'a ulaşılamıyor"), h("div", {class: "rx-what"}, "Bağlantı geri gelince kendiliğinden düzelir."))));
  }
}
(async function init() {
  try { catalog = (await api("/api/catalog")).items; } catch (e) { toast(e.message); }
  buildDial();
  await refresh();
  setInterval(refresh, 1500); setInterval(loadRecs, 8000); setInterval(loadPasses, 600000);
  loadRecs(); loadPasses();
})();
