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

// --- dil --------------------------------------------------------------------
// Kaynak dil Turkce; sozluk (Turkce metin -> ceviri) sunucudan gelir. Kullanici
// secmediyse sunucu tarayicinin dilini kullanir.
let DICT = {}, LANG = "tr", LANGS = [];
const urlLang = new URLSearchParams(location.search).get("lang") || "";  // paylasilabilir: ?lang=de
const chosenLang = () => { try { return urlLang || localStorage.getItem("lang") || ""; } catch (e) { return urlLang; } };
const t = (s, vars) => {
  const out = DICT[s] || s;
  return vars ? out.replace(/\{(\w+)\}/g, (m, k) => k in vars ? vars[k] : m) : out;
};
const N = s => s;  // sonradan t() ile cevrilecek metni isaretler

const fmtTime = ts => new Date(ts * 1000).toLocaleTimeString(LANG);
const fmtDate = ts => new Date(ts * 1000).toLocaleString(LANG, {weekday: "short", hour: "2-digit", minute: "2-digit"});
const fmtMHz = f => Number(f).toLocaleString(LANG, {minimumFractionDigits: 3, maximumFractionDigits: 5});
const num = (v, digits) => Number(v).toLocaleString(LANG, {maximumFractionDigits: digits == null ? 3 : digits, useGrouping: false});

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
  {label: N("FM yayın"), lo: 87.5, hi: 108, svc: "yayin", go: {id: "radio", params: {freq: 93.3, demod: "wbfm"}}, tip: N("FM radyo dinle")},
  {label: N("Hava bandı"), lo: 118, hi: 137, svc: "hava", go: {id: "scanner", preset: "airband"}, tip: N("Kule ve yaklaşma konuşmalarını tara")},
  {label: "Meteor", lo: 137, hi: 138, svc: "uydu", go: {id: "satdump"}, tip: N("Hava uydusu görüntüsü indir (SatDump)")},
  {label: "2 m", lo: 144, hi: 146, svc: "amator", go: {id: "scanner", preset: "2m"}, tip: N("Amatör telsiz 2 metre bandını tara")},
  {label: N("Deniz"), lo: 156, hi: 162.05, svc: "deniz", go: {id: "scanner", preset: "marine"}, tip: N("Deniz telsiz kanallarını tara")},
  {label: N("Sonda"), lo: 400, hi: 406, svc: "uydu", go: {id: "radiosonde"}, tip: N("Meteoroloji balonlarını izle")},
  {label: "70 cm", lo: 430, hi: 440, svc: "amator", go: {id: "radio", params: {freq: 433.5, demod: "fm"}}, tip: N("Amatör telsiz 70 cm")},
  {label: "PMR", lo: 446, hi: 446.2, svc: "amator", go: {id: "scanner", preset: "pmr"}, tip: N("El telsizi kanallarını tara")},
  {label: "GSM 900", lo: 925, hi: 960, svc: "mobil", go: {id: "gsm", params: {band: "GSM900"}}, tip: N("Çevredeki baz istasyonlarını listele")},
  {label: "DCS 1800", lo: 1805, hi: 1880, svc: "mobil", go: {id: "gsm", params: {band: "DCS1800"}}, tip: N("Çevredeki baz istasyonlarını listele")},
];
const PINS = [
  {label: "ACARS", f: 131.725, svc: "hava", go: {id: "acars"}, tip: N("Uçak veri mesajlarını çöz")},
  {label: "VDL2", f: 136.975, svc: "hava", go: {id: "vdl2"}, tip: N("Uçak sayısal veri bağlantısını çöz")},
  {label: "APRS", f: 144.8, svc: "amator", go: {id: "aprs"}, tip: N("Amatör konum paketlerini çöz")},
  {label: N("Çağrı"), f: 153.35, svc: "veri", go: {id: "pager"}, tip: N("Çağrı cihazı mesajlarını çöz")},
  {label: "AIS", f: 162.0, svc: "deniz", go: {id: "ais"}, tip: N("Gemileri haritada izle")},
  {label: "433", f: 433.92, svc: "veri", go: {id: "ism", params: {band: "433"}}, tip: N("Kablosuz sensörleri çöz")},
  {label: "868", f: 868.3, svc: "veri", go: {id: "ism", params: {band: "868"}}, tip: N("Kablosuz sensörleri çöz")},
  {label: "ADS-B", f: 1090, svc: "hava", adsb: true, tip: N("Uçak takip haritası")},
  {label: N("Hidrojen"), f: 1420.4, svc: "analiz", go: {id: "spectrum", params: {start: 1419, end: 1422, bin: 5}}, tip: N("Hidrojen çizgisini tara")},
];
const DEFAULT_HINT = N("Bir banda ya da servise tıkla; boş bir yere tıklarsan radyo o frekansa ayarlanır.");
const guessDemod = f => f >= 87.5 && f <= 108 ? "wbfm" : f >= 108 && f < 137 ? "am" : "fm";

function launch(go) {
  let params = go.params || {};
  if (go.preset) {
    const it = item(go.id), p = it && it.presets.find(x => x.key === go.preset);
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
    h("span", {class: "d-num", style: `left:${Math.min(98.6, Math.max(1.2, fx(f) * 100))}%`}, num(f) + (f === 24 ? " MHz" : "")));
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
      hint.textContent = t("{f} MHz. Tıkla, radyo buraya ayarlansın.", {f: fmtMHz(Math.round(xf(at(ev)) * 40) / 40)});
  });
  dial.addEventListener("mouseleave", () => { hint.textContent = t(DEFAULT_HINT); });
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
  if (p.freqs) return [Math.min(...p.freqs), Math.max(...p.freqs), t("{n} frekans", {n: p.freqs.length})];
  if (p.start != null) return [p.start, p.end, `${num(p.start)}–${num(p.end)} MHz`];
  const fixed = {ais: [161.975, 162.025, "AIS"], gsm: p.band === "DCS1800" ? [1805, 1880, "DCS 1800"] : [925, 960, "GSM 900"],
    ism: {433: [433.92, 433.92, num(433.92) + " MHz"], 868: [868.3, 868.3, num(868.3) + " MHz"], 315: [315, 315, "315 MHz"], both: [433.92, 868.3, "433 + 868"]}[p.band]};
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
  const opt = body === undefined ? {method: method || "GET", headers: {}} :
    {method: method || "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)};
  if (chosenLang()) opt.headers["X-Lang"] = chosenLang();
  const res = await fetch(path, opt);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || t("Sunucu hatası {code}", {code: res.status}));
  return data;
}
const act = (path, body, method) => api(path, body, method).then(refresh).catch(e => toast(e.message));
const start = (id, params) => act("/api/start", {id, params: params || {}});
const item = id => catalog.find(c => c.id === id);
const hostUrl = port => location.protocol + "//" + location.hostname + ":" + port + "/";
const openAdsb = () => state.adsb.state === "running" ? window.open(hostUrl(state.adsb.port), "_blank", "noopener") : act("/api/adsb", {on: true});
const STATUS = {running: N("Çalışıyor"), starting: N("Başlatılıyor"), error: N("Hata"), finished: N("Tamamlandı"), stopped: N("Kapalı")};

// --- alicilar ---------------------------------------------------------------
function renderReceivers() {
  const a = state.active, adsb = state.adsb, out = [];
  for (const d of state.dongles) {
    const forAdsb = d.role === "adsb" || d.role === "ortak" && !a;
    let lamp = "", what = t("Boşta");
    if (forAdsb && adsb.state !== "stopped") { lamp = adsb.state; what = t("ADS-B uçak takip, 1090 MHz"); }
    if (d.role !== "adsb" && a) { lamp = a.status === "finished" ? "running" : a.status; what = (item(a.id) || {name: a.id}).name; }
    if (d.role === "ortak" && adsb.paused && a) what = t("{what} (ADS-B bekliyor)", {what});
    const kids = [h("span", {class: "lamp " + lamp}), h("div", {}, h("div", {class: "rx-name"}, d.product), h("div", {class: "rx-what"}, what))];
    if (forAdsb) {
      if (adsb.state === "running") kids.push(h("a", {class: "btn sm", href: hostUrl(adsb.port), target: "_blank", rel: "noopener"}, t("Haritayı aç")));
      kids.push(h("button", {class: "btn sm", disabled: !!state.switching, onclick: () => act("/api/adsb", {on: adsb.state === "stopped"})},
        adsb.state === "stopped" ? t("ADS-B'yi başlat") : t("ADS-B'yi durdur")));
    }
    out.push(h("div", {class: "rx", title: t("{device}, seri {serial}", {device: d.manufacturer + " " + d.product, serial: d.serial})}, kids));
  }
  if (!state.dongles.length) out.push(h("div", {class: "rx"}, h("span", {class: "lamp error"}),
    h("div", {}, h("div", {class: "rx-name"}, t("Alıcı bulunamadı")), h("div", {class: "rx-what"}, t("RTL-SDR'ı USB'ye tak; birkaç saniyede görünür.")))));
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
      h("div", {class: "now-title"}, state.switching ? state.switching.label + "…" : t("Alıcı boşta")),
      h("p", {}, state.shared
        ? t("Tek alıcı takılı. Bir mod başlattığında ADS-B duraklar, modu durdurduğunda kendiliğinden geri gelir.")
        : t("Yukarıdaki kadrandan bir yere tıkla ya da soldaki listeden bir mod seç."))));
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
    const status = state.switching ? state.switching.label + "…" : t(STATUS[a.status] || a.status);
    const actions = [];
    if (a.kind === "stack" && a.status === "running")
      actions.push(h("a", {class: "btn go", href: hostUrl(a.port || state.web_port), target: "_blank", rel: "noopener"}, t("Arayüzü aç")));
    if (it.audio && a.status === "running")
      actions.push(h("button", {class: "btn rec" + (a.recording ? " on" : ""), onclick: () => act("/api/record", {on: !a.recording})}, a.recording ? t("Kaydı bitir") : t("Kaydet")));
    actions.push(h("button", {class: "btn stop", disabled: !!state.switching, onclick: () => act("/api/stop", {})}, t("Durdur")));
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
        return h("button", {class: "btn sm", title: dir < 0 ? t("Aşağı {khz} kHz", {khz: num(step * 1000)}) : t("Yukarı {khz} kHz", {khz: num(step * 1000)}),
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
    if ($("sq")) $("sq").textContent = a.status !== "running" ? "" : a.squelch_open ? t("Sinyal var") : t("Sessiz, susturucu kapalı");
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
      if (value === "auto") value = t("otomatik");
      input = h("input", {id, name: s.key, value: value == null ? "" : value, autocomplete: "off",
        inputmode: s.type === "freqlist" || s.type === "gain" ? "text" : "decimal"});
    }
    form.append(h("div", {class: s.type === "freqlist" ? "wide" : ""}, h("label", {for: id}, s.label), input));
  }
  form.append(h("div", {}, h("button", {class: "btn go", type: "submit"}, t("Uygula"))));
  form.addEventListener("submit", ev => {
    ev.preventDefault();
    const out = {};
    for (const s of it.schema) {
      const raw = form.elements[s.key].value;
      const opt = s.type === "choice" && s.options.find(o => String(o.value) === raw);
      out[s.key] = opt ? opt.value : s.type === "gain" && raw.trim().toLowerCase() === t("otomatik").toLowerCase() ? "auto" : raw;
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
  ais: [["name", N("Ad")], ["mmsi", "MMSI"], ["speed", N("Hız (kn)")], ["course", N("Rota")], ["destination", N("Varış")], ["count", N("Mesaj")], ["ts", N("Son")]],
  aprs: [["src", N("Çağrı adı")], ["dst", N("Hedef")], ["path", N("Yol")], ["text", N("İçerik")], ["count", N("Paket")], ["ts", N("Son")]],
  ism: [["model", N("Cihaz")], ["id", N("Kimlik")], ["channel", N("Kanal")], ["fields", N("Veri")], ["level", "RSSI"], ["count", N("Adet")], ["ts", N("Son")]],
  gsm: [["arfcn", "ARFCN"], ["freq", "MHz"], ["operator", N("Operatör")], ["mcc", "MCC"], ["mnc", "MNC"], ["lac", "LAC"], ["cid", N("Hücre")], ["level", N("Güç")]],
  acars: [["ts", N("Saat")], ["freq", "MHz"], ["tail", N("Tescil")], ["flight", N("Uçuş")], ["label", N("Etiket")], ["text", N("Mesaj")]],
  vdl2: [["ts", N("Saat")], ["freq", "MHz"], ["src", N("Kaynak")], ["dst", N("Hedef")], ["kind", N("Tür")], ["tail", N("Tescil")], ["flight", N("Uçuş")], ["text", N("Mesaj")]],
  pager: [["ts", N("Saat")], ["proto", N("Protokol")], ["address", N("Adres")], ["kind", N("Tür")], ["text", N("Mesaj")]],
};
const ENTITY = new Set(["ais", "aprs", "ism", "gsm"]);
const WAITING = {
  ais: N("Henüz gemi yok. AIS dikey polarizasyonlu bir VHF anteni ve denizi gören bir konum ister."),
  aprs: N("Henüz paket yok. APRS trafiği seyrektir; birkaç dakika bekle."),
  ism: N("Henüz cihaz duyulmadı. Sensörler genelde 30–60 saniyede bir yayın yapar."),
  gsm: N("Tarama sürüyor. Bulunan hücreler burada listelenecek."),
  acars: N("Henüz mesaj yok. ACARS için üstünden uçak geçmesi ve hava bandı anteni gerekir."),
  vdl2: N("Henüz mesaj yok. VDL2 için üstünden uçak geçmesi ve hava bandı anteni gerekir."),
  pager: N("Henüz çağrı yok. Frekansın bölgende kullanıldığından emin ol."),
};
function cell(key, v) {
  if (v == null || v === "") return "";
  if (v instanceof Node) return v;
  if (key === "ts") return fmtTime(v);
  if (key === "fields") return Object.entries(v).map(([k, x]) => k + ": " + x).join(", ");
  return typeof v === "object" ? JSON.stringify(v) : v;
}
function tableOf(cols, rows, emptyText) {
  if (!rows.length) return h("p", {class: "empty"}, emptyText || t("Henüz veri yok."));
  return h("div", {class: "scroll"}, h("table", {},
    h("thead", {}, h("tr", {}, cols.map(c => h("th", {}, t(c[1]))))),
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
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {maxZoom: 18, attribution: t("© OpenStreetMap katkıcıları")}).addTo(map);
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
    data.replaceChildren(...done, tableOf(cols, ents, done.length ? "" : t(WAITING[a.id])));
    if (map) drawMap(ents);
  } else if (cols) {
    data.replaceChildren(tableOf(cols, events.slice().reverse(), t(WAITING[a.id])));
  } else if (it.view !== "spectrum") {
    const rows = events.filter(e => e.text).slice(-60).reverse();
    data.replaceChildren(rows.length ? h("div", {class: "scroll lines"}, rows.map(e => h("div", {}, h("time", {}, fmtTime(e.ts)), e.text)))
      : h("p", {class: "empty"}, t("Henüz çıktı yok.")));
  } else if (!r.sweep && !$("plot").dataset.drawn) {
    data.replaceChildren(h("p", {class: "empty"}, t("İlk tarama birkaç saniye sürer.")));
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
    ? h("dl", {class: "presets"}, h("dt", {}, t("En güçlü sinyaller")), h("dd", {}, s.peaks.map(p =>
      h("button", {class: "btn sm", title: t("Radyo alıcıda dinle"), onclick: () => start("radio", {freq: p.mhz, demod: guessDemod(p.mhz)})},
        `${fmtMHz(p.mhz)} MHz, +${num(p.above, 1)} dB`))))
    : h("p", {class: "empty"}, t("Gürültünün belirgin üstünde sinyal yok. Kazancı artırmayı ya da anteni kontrol etmeyi dene.")));
}

// --- alt sekmeler -----------------------------------------------------------
async function loadPasses() {
  try {
    const r = await api("/api/passes");
    $("passes").replaceChildren(tableOf([["sat", N("Uydu")], ["start", N("Başlangıç")], ["dur", N("Süre")], ["max_elevation", N("En yüksek açı")], ["note", N("Ne alınır")], ["go", ""]],
      r.passes.slice(0, 12).map(p => ({sat: p.sat, start: fmtDate(p.rise), dur: t("{n} dk", {n: Math.round((p.set - p.rise) / 60)}), max_elevation: p.max_elevation + "°", note: p.note,
        go: p.sat === "ISS" ? h("button", {class: "btn sm", onclick: () => start("radio", {freq: p.freq, demod: "fm"})}, t("{f} MHz'i dinle", {f: fmtMHz(p.freq)})) : ""})),
      t("Önümüzdeki 48 saatte 10°'nin üstünde geçiş yok ya da yörünge verisi indirilemedi (internet gerekir).")));
  } catch (e) { $("passes").replaceChildren(h("p", {class: "empty"}, t("Geçişler hesaplanamadı: {error}", {error: e.message}))); }
}
async function loadRecs() {
  try {
    const r = await api("/api/recordings");
    $("recs").replaceChildren(tableOf([["name", N("Dosya")], ["size", N("Boyut")], ["when", N("Tarih")], ["ops", ""]], r.items.slice(0, 60).map(f => ({
      name: h("a", {href: "/recordings/" + encodeURIComponent(f.name)}, f.name),
      size: num(f.size / 1e6, 1) + " MB", when: fmtDate(f.mtime),
      ops: h("button", {class: "btn sm", onclick: () => confirm(t("{name} silinsin mi?", {name: f.name})) && api("/api/recordings/" + encodeURIComponent(f.name), {}, "DELETE").then(loadRecs).catch(e => toast(e.message))}, t("Sil"))})),
      t("Kayıt yok. Bir ses modunda Kaydet'e bas ya da Ham IQ kaydı al.")));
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
      : h("p", {class: "empty"}, t("Henüz olay yok.")));
    await pollData();
  } catch (e) {
    $("receivers").replaceChildren(h("div", {class: "rx"}, h("span", {class: "lamp error"}),
      h("div", {}, h("div", {class: "rx-name"}, t("Hub'a ulaşılamıyor")), h("div", {class: "rx-what"}, t("Bağlantı geri gelince kendiliğinden düzelir.")))));
  }
}
(async function init() {
  try {
    const i = await api("/api/i18n");
    DICT = i.strings; LANG = i.lang; LANGS = i.languages;
  } catch (e) { /* sozluk yoksa kaynak dilde devam et */ }
  document.documentElement.lang = LANG;
  for (const el of document.querySelectorAll("[data-i18n]")) el.textContent = t(el.dataset.i18n);
  for (const el of document.querySelectorAll("[data-i18n-label]")) el.setAttribute("aria-label", t(el.dataset.i18nLabel));
  for (const x of [...BANDS, ...PINS]) { x.label = t(x.label); x.tip = t(x.tip); }
  const pick = $("lang");
  pick.replaceChildren(...LANGS.map(l => h("option", {value: l.code, selected: l.code === LANG}, l.name)));
  pick.addEventListener("change", () => { try { localStorage.setItem("lang", pick.value); } catch (e) { /* gizli sekme */ } location.reload(); });
  try { catalog = (await api("/api/catalog")).items; } catch (e) { toast(e.message); }
  buildDial();
  await refresh();
  setInterval(refresh, 1500); setInterval(loadRecs, 8000); setInterval(loadPasses, 600000);
  loadRecs(); loadPasses();
})();
