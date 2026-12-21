"use strict";
/* Football Analytics – dashboard rozszerzenia Chrome.
   Dane: index.json + league_<KOD>.json generowane przez pipeline (python run_pipeline.py). */

// ---------- przechowywanie ustawień (chrome.storage albo localStorage poza rozszerzeniem) ----------
const store = {
  async get(key, def) {
    try {
      if (globalThis.chrome?.storage?.local) {
        const r = await chrome.storage.local.get(key);
        return r[key] ?? def;
      }
    } catch (e) { /* poza rozszerzeniem */ }
    const v = localStorage.getItem(key);
    return v == null ? def : JSON.parse(v);
  },
  async set(key, val) {
    try {
      if (globalThis.chrome?.storage?.local) return chrome.storage.local.set({ [key]: val });
    } catch (e) { /* poza rozszerzeniem */ }
    localStorage.setItem(key, JSON.stringify(val));
  },
};

// Dane aktualizowane codziennie przez GitHub Actions. Gdy GitHub jest niedostępny – kopia w folderze rozszerzenia.
const REMOTE_DATA = "https://raw.githubusercontent.com/krzysztofzbyrowski/football-xG-analytics-dashboard/main/extension/data/";
const LOCAL_DATA = "data/";

// ---------- stan ----------
const S = {
  base: REMOTE_DATA,
  fallback: false,
  index: null,
  cache: {},
  view: "matches",
  league: null,
  fixture: null,      // wybrany mecz
  team: null,         // wybrana drużyna
  filter: "",
  opts: { mode: "all", last: 0, phase: "all" },
  dismissed: [],
  showDismissed: false,
  ai: { leagues: [], metrics: ["goals", "sot", "corners"], target: "total", thr: 0.7, sort: "prob", edge: "0.1" },
};

const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (v, d = 2) => (v == null || Number.isNaN(v) ? "–" : Number(v).toFixed(d).replace(/\.?0+$/, (m) => (m.startsWith(".") ? "" : m)));
const fmt1 = (v) => (v == null || Number.isNaN(v) ? "–" : Number(v).toFixed(v >= 10 ? 1 : 2));
const pct = (v) => (v == null ? "–" : Math.round(v * 100) + "%");
const DAYS = ["niedziela", "poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota"];
const dayLabel = (iso) => {
  const d = new Date(iso + "T12:00:00");
  const today = new Date(); today.setHours(12, 0, 0, 0);
  const diff = Math.round((d - today) / 864e5);
  const base = `${DAYS[d.getDay()]}, ${d.getDate().toString().padStart(2, "0")}.${(d.getMonth() + 1).toString().padStart(2, "0")}`;
  return diff === 0 ? `Dziś – ${base}` : diff === 1 ? `Jutro – ${base}` : base;
};
const shortDate = (iso) => iso.slice(8, 10) + "." + iso.slice(5, 7);

// ---------- dane ----------
async function loadJSON(name) {
  const url = S.base.replace(/\/?$/, "/") + name;
  const r = await fetch(url, { cache: "no-cache" });
  if (!r.ok) throw new Error(`${r.status} przy pobieraniu ${url}`);
  return r.json();
}
async function league(code) {
  if (!S.cache[code]) S.cache[code] = await loadJSON(`league_${code}.json`);
  return S.cache[code];
}
const metricsOf = (lg) => S.index.metrics.filter((m) => lg.matches.some((x) => x[m.h] != null));
const teamName = (lg, t) => (lg.display && lg.display[t]) || t;

// ---------- statystyki drużyny ----------
/** Mecze drużyny w perspektywie "za/przeciw". venue: all|H|A, last: 0 = wszystkie, phase: all|R|X */
function teamGames(lg, team, { venue = "all", last = 0, phase = "all" } = {}) {
  let games = [];
  for (const m of lg.matches) {
    const isH = m.h === team, isA = m.a === team;
    if (!isH && !isA) continue;
    if (venue === "H" && !isH) continue;
    if (venue === "A" && !isA) continue;
    if (phase === "R" && m.p && m.p !== "R") continue;
    if (phase === "X" && (!m.p || m.p === "R")) continue;
    const f = {}, a = {};
    for (const mt of S.index.metrics) {
      f[mt.key] = isH ? m[mt.h] : m[mt.a];
      a[mt.key] = isH ? m[mt.a] : m[mt.h];
    }
    const gf = f.goals, ga = a.goals;
    games.push({ m, home: isH, opp: isH ? m.a : m.h, f, a, res: gf > ga ? "W" : gf < ga ? "L" : "D" });
  }
  if (last) games = games.slice(-last);
  return games;
}

function aggregate(games) {
  const out = { n: games.length, f: {}, a: {}, t: {}, cnt: {} };
  for (const mt of S.index.metrics) {
    let sf = 0, sa = 0, n = 0;
    for (const g of games) {
      if (g.f[mt.key] == null || g.a[mt.key] == null) continue;
      sf += g.f[mt.key]; sa += g.a[mt.key]; n++;
    }
    out.cnt[mt.key] = n;
    out.f[mt.key] = n ? sf / n : null;
    out.a[mt.key] = n ? sa / n : null;
    out.t[mt.key] = n ? (sf + sa) / n : null;
  }
  const share = (fn) => (games.length ? games.filter(fn).length / games.length : null);
  out.W = games.filter((g) => g.res === "W").length;
  out.D = games.filter((g) => g.res === "D").length;
  out.L = games.filter((g) => g.res === "L").length;
  out.ppg = games.length ? (3 * out.W + out.D) / games.length : null;
  out.o15 = share((g) => g.f.goals + g.a.goals > 1.5);
  out.o25 = share((g) => g.f.goals + g.a.goals > 2.5);
  out.o35 = share((g) => g.f.goals + g.a.goals > 3.5);
  out.btts = share((g) => g.f.goals > 0 && g.a.goals > 0);
  out.cs = share((g) => g.a.goals === 0);
  out.fts = share((g) => g.f.goals === 0);
  out.form = games.slice(-5).map((g) => g.res);
  return out;
}

const hasPhases = (lg) => lg.matches.some((m) => m.p && m.p !== "R");

// ---------- alerty ----------
function renderAlerts() {
  const box = $("#alerts");
  const all = S.index.alerts || [];
  const visible = all.filter((a) => S.showDismissed || !S.dismissed.includes(a.id));
  const hidden = all.length - visible.length;
  let html = visible.map((a) => `
    <div class="alert ${esc(a.level)}">
      <div class="body">
        <div class="title">${a.league ? esc(a.league_name) + ": " : ""}${esc(a.title)}</div>
        ${a.details ? `<div class="details">${esc(a.details)}</div>` : ""}
        ${a.suggestion ? `<div class="sugg">💡 ${esc(a.suggestion)}</div>` : ""}
        <div class="note">od ${esc(a.first_seen || "")}</div>
      </div>
      <button class="x" data-dismiss="${esc(a.id)}" title="Ukryj">✕</button>
    </div>`).join("");
  if (hidden > 0) html += `<div class="alert-summary">Ukryte alerty: ${hidden}. <button data-act="show-dismissed">Pokaż</button></div>`;
  box.innerHTML = html;
}

// ---------- sidebar ----------
function renderSidebar() {
  const q = S.filter.toLowerCase();
  const leagues = S.index.leagues.filter((l) => !q || `${l.country} ${l.name} ${l.code}`.toLowerCase().includes(q));
  const byCountry = new Map();
  for (const l of leagues) {
    if (!byCountry.has(l.country)) byCountry.set(l.country, []);
    byCountry.get(l.country).push(l);
  }
  let html = `<div class="search"><input id="league-search" placeholder="Szukaj ligi…" value="${esc(S.filter)}"></div>`;
  for (const [country, list] of byCountry) {
    html += `<div class="country">${esc(country)}</div>`;
    for (const l of list.sort((a, b) => a.tier - b.tier)) {
      const badge = l.has_xg ? `<span class="badge xg">xG</span>` : l.has_stats ? "" : `<span class="badge" title="Tylko wyniki i kursy">wyniki</span>`;
      html += `<button class="league-item ${S.league?.code === l.code ? "active" : ""}" data-league="${l.code}">
        <span class="name">${esc(l.name)}</span>${badge}<span class="cnt">${l.fixtures || ""}</span></button>`;
      if (S.league?.code === l.code && S.view === "matches") {
        html += `<div class="team-list"><div class="hdr">Drużyny</div>` +
          [...S.league.teams].sort((a, b) => teamName(S.league, a).localeCompare(teamName(S.league, b), "pl"))
            .map((t) => `<button class="team-item ${S.team === t ? "active" : ""}" data-team="${esc(t)}">${esc(teamName(S.league, t))}</button>`).join("") +
          `</div>`;
      }
    }
  }
  $("#sidebar").innerHTML = html;
  const inp = $("#league-search");
  inp.addEventListener("input", (e) => {
    S.filter = e.target.value;
    renderSidebar();
    const i2 = $("#league-search"); i2.focus(); i2.setSelectionRange(i2.value.length, i2.value.length);
  });
}

// ---------- widok: liga ----------
function oddsHtml(m) {
  if (m.o1 == null) return "";
  return `<span class="odd" title="Śr. kurs 1">${fmt(m.o1)}</span><span class="odd" title="Śr. kurs X">${fmt(m.ox)}</span><span class="odd" title="Śr. kurs 2">${fmt(m.o2)}</span>`;
}

function renderLeague() {
  const lg = S.league;
  const fmtNote = lg.format?.note ? ` · ${esc(lg.format.note)}` : "";
  let html = `<div class="card"><h2>${esc(lg.country)} – ${esc(lg.name)}</h2>
    <div class="sub">Sezon ${esc(lg.season)} · ${lg.teams.length} drużyn · rozegrane mecze: ${lg.matches.length}${fmtNote}
    ${lg.has_stats ? "" : "<br>W tej lidze źródło podaje tylko wyniki i kursy – brak strzałów, rożnych i kartek."}</div></div>`;

  html += `<div class="card"><h3>Nadchodzące mecze</h3>`;
  if (!lg.fixtures.length) {
    html += `<div class="empty">Brak zaplanowanych meczów w najbliższych dniach (przerwa w rozgrywkach albo terminarz nie został jeszcze opublikowany).</div>`;
  } else {
    let lastDay = null;
    lg.fixtures.forEach((f, i) => {
      if (f.d !== lastDay) {
        if (lastDay) html += `</div>`;
        html += `<div class="day"><div class="day-h">${dayLabel(f.d)}</div>`;
        lastDay = f.d;
      }
      html += `<div class="fx" data-fixture="${i}"><span class="time">${esc(f.t || "")}</span>
        <span class="home">${esc(teamName(lg, f.h))}</span><span class="vs">–</span><span class="away">${esc(teamName(lg, f.a))}</span>
        <span class="odds">${oddsHtml(f)}</span></div>`;
    });
    html += `</div>`;
  }
  html += `<div class="note">Godziny w czasie polskim. Kursy: średnia rynkowa 1 / X / 2.</div></div>`;

  const recent = lg.matches.slice(-12).reverse();
  if (recent.length) {
    html += `<div class="card"><h3>Ostatnie wyniki</h3>`;
    recent.forEach((m) => {
      const idx = lg.matches.indexOf(m);
      html += `<div class="fx" data-played="${idx}"><span class="time">${shortDate(m.d)}</span>
        <span class="home">${esc(teamName(lg, m.h))}</span><span class="score">${m.hg}:${m.ag}</span><span class="away">${esc(teamName(lg, m.a))}</span>
        <span class="odds">${m.hxg != null ? `<span class="odd" title="xG">xG ${fmt(m.hxg)}–${fmt(m.axg)}</span>` : ""}</span></div>`;
    });
    html += `</div>`;
  }
  $("#main").innerHTML = html;
}

// ---------- widok: mecz (porównanie) ----------
function controlsHtml(lg, withMode) {
  const seg = (name, opts) => `<div class="seg">${opts.map(([v, l]) => `<button class="${S.opts[name] == v ? "on" : ""}" data-opt="${name}" data-val="${v}">${l}</button>`).join("")}</div>`;
  let h = `<div class="controls">`;
  if (withMode) h += `<span><span class="ctl-label">Porównanie</span>${seg("mode", [["all", "Wszystkie mecze"], ["venue", "Gospodarz u siebie · gość na wyjeździe"]])}</span>`;
  h += `<span><span class="ctl-label">Zakres</span>${seg("last", [[0, "Cały sezon"], [10, "Ostatnie 10"], [5, "Ostatnie 5"]])}</span>`;
  if (hasPhases(lg)) h += `<span><span class="ctl-label">Faza</span>${seg("phase", [["all", "Wszystkie"], ["R", "Zasadnicza"], ["X", "Po podziale / baraże"]])}</span>`;
  return h + `</div>`;
}

function statRow(label, hv, av, nH, nA, digits) {
  const h = hv ?? 0, a = av ?? 0, sum = h + a;
  const ph = sum ? (h / sum) * 100 : 0, pa = sum ? (a / sum) * 100 : 0;
  const show = (v) => (v == null ? "–" : digits === "pct" ? pct(v) : fmt1(v));
  return `<div class="stat"><div class="vals"><span class="l">${show(hv)}</span><span class="c">${esc(label)}</span><span class="r">${show(av)}</span></div>
    <div class="bars"><div class="bar l"><i class="${h >= a && h > 0 ? "hi" : ""}" style="width:${ph}%"></i></div><div class="bar r"><i class="${a >= h && a > 0 ? "hi" : ""}" style="width:${pa}%"></i></div></div></div>`;
}

function renderMatch() {
  const lg = S.league, f = S.fixture;
  const venueMode = S.opts.mode === "venue";
  const optsH = { venue: venueMode ? "H" : "all", last: S.opts.last, phase: S.opts.phase };
  const optsA = { venue: venueMode ? "A" : "all", last: S.opts.last, phase: S.opts.phase };
  // Dla rozegranego meczu bierzemy tylko mecze sprzed niego
  const cutoff = f.played ? f.d : null;
  const lgView = cutoff ? { ...lg, matches: lg.matches.filter((m) => m.d < cutoff) } : lg;
  const gH = teamGames(lgView, f.h, optsH), gA = teamGames(lgView, f.a, optsA);
  const sH = aggregate(gH), sA = aggregate(gA);
  const mets = metricsOf(lg);

  const formHtml = (arr) => `<div class="form">${arr.map((r) => `<span class="f ${r}">${{ W: "Z", D: "R", L: "P" }[r]}</span>`).join("")}</div>`;
  let html = `<button class="back" data-act="back">← ${esc(lg.name)}</button>
  <div class="card"><div class="match-head">
    <div><div class="team" data-team="${esc(f.h)}">${esc(teamName(lg, f.h))}</div>${formHtml(sH.form)}</div>
    <div class="mid">${f.played ? `<div class="big">${f.hg}:${f.ag}</div>` : ""}${dayLabel(f.d)}${f.t ? ", " + esc(f.t) : ""}<br>${esc(lg.country)} – ${esc(lg.name)}
      ${f.o1 != null ? `<div class="odds" style="justify-content:center;margin-top:6px;display:flex;gap:4px">${oddsHtml(f)}</div>` : ""}</div>
    <div><div class="team" data-team="${esc(f.a)}">${esc(teamName(lg, f.a))}</div>${formHtml(sA.form)}</div>
  </div>
  ${controlsHtml(lg, true)}
  <div class="legend"><span><b>${esc(teamName(lg, f.h))}</b> – ${venueMode ? "mecze u siebie" : "wszystkie mecze"} (${sH.n})</span>
    <span>${venueMode ? "mecze na wyjeździe" : "wszystkie mecze"} (${sA.n}) – <b>${esc(teamName(lg, f.a))}</b></span></div>
  ${f.played ? `<div class="note">To rozegrany mecz – statystyki liczone z meczów sprzed ${shortDate(f.d)}.</div>` : ""}
  </div>`;

  html += `<div class="grid2"><div class="card"><h3>Średnio na mecz</h3>`;
  html += `<div class="sec-h">Zdobyte / wykonane</div>`;
  mets.forEach((mt) => { html += statRow(mt.label, sH.f[mt.key], sA.f[mt.key]); });
  html += `<div class="sec-h">Stracone / przeciwnika</div>`;
  mets.forEach((mt) => { html += statRow(mt.label, sH.a[mt.key], sA.a[mt.key]); });
  html += `<div class="sec-h">Suma w meczach drużyny</div>`;
  mets.forEach((mt) => { html += statRow(mt.label, sH.t[mt.key], sA.t[mt.key]); });
  html += `</div><div>`;

  html += `<div class="card"><h3>Wyniki i trendy</h3>`;
  html += statRow("Punkty na mecz", sH.ppg, sA.ppg);
  html += statRow("Wygrane", sH.n ? sH.W / sH.n : null, sA.n ? sA.W / sA.n : null, 0, 0, "pct");
  html += statRow("Remisy", sH.n ? sH.D / sH.n : null, sA.n ? sA.D / sA.n : null, 0, 0, "pct");
  html += statRow("Porażki", sH.n ? sH.L / sH.n : null, sA.n ? sA.L / sA.n : null, 0, 0, "pct");
  html += statRow("Powyżej 1,5 gola", sH.o15, sA.o15, 0, 0, "pct");
  html += statRow("Powyżej 2,5 gola", sH.o25, sA.o25, 0, 0, "pct");
  html += statRow("Powyżej 3,5 gola", sH.o35, sA.o35, 0, 0, "pct");
  html += statRow("Obie strzelą", sH.btts, sA.btts, 0, 0, "pct");
  html += statRow("Czyste konto", sH.cs, sA.cs, 0, 0, "pct");
  html += statRow("Bez strzelonego gola", sH.fts, sA.fts, 0, 0, "pct");
  html += `</div>`;

  if (f.pred && !f.played) html += predictionCard(lg, f);
  html += `</div></div>`;

  html += `<div class="grid2">${lastGamesCard(lg, f.h, gH)}${lastGamesCard(lg, f.a, gA)}</div>`;
  $("#main").innerHTML = html;
}

function predictionCard(lg, f) {
  let h = `<div class="card"><h3>Przewidywania modelu dla tego meczu</h3><div class="pred">`;
  for (const mt of S.index.metrics) {
    const p = f.pred[mt.key];
    if (!p) continue;
    let lines = "";
    if (p.lines) {
      lines = p.lines.total.map(([l, po]) => {
        const best = Math.max(po, 1 - po);
        return `<span class="pill ${best >= 0.75 ? "hot" : ""}" title="P(powyżej ${l}) = ${pct(po)}">${po >= 0.5 ? "+" : "−"}${String(l).replace(".", ",")} ${pct(best)}</span>`;
      }).join("");
    }
    h += `<div class="pred-item"><div class="k">${esc(mt.label)} – suma (gosp. / gość)</div>
      <div class="v">${fmt(p.exp.total)} <span class="sub">(${fmt(p.exp.home)} / ${fmt(p.exp.away)})</span></div>
      ${lines ? `<div class="ln">${lines}</div>` : ""}
      ${p.markets ? `<div class="ln"><span class="pill">1: ${pct(p.markets["1"])}</span><span class="pill">X: ${pct(p.markets.X)}</span><span class="pill">2: ${pct(p.markets["2"])}</span><span class="pill">Obie strzelą: ${pct(p.markets.btts)}</span></div>` : ""}
    </div>`;
  }
  return h + `</div><div class="note">„+8,5 72%” = 72% szans na więcej niż 8,5; „−8,5 72%” = 72% szans na mniej. Szczegóły i filtrowanie: zakładka Tryb AI.</div></div>`;
}

function lastGamesCard(lg, team, games) {
  const mets = metricsOf(lg).filter((m) => ["goals", "xg", "sot", "shots", "corners", "yellow"].includes(m.key));
  let h = `<div class="card"><h3>${esc(teamName(lg, team))} – mecze (${games.length})</h3><div class="tbl-wrap"><table class="tbl"><tr><th>Data</th><th class="l">Rywal</th><th></th>`;
  h += mets.map((m) => `<th title="${esc(m.label)}: za – przeciw">${esc(m.label)}</th>`).join("") + `</tr>`;
  [...games].reverse().forEach((g) => {
    h += `<tr><td>${shortDate(g.m.d)}</td><td class="l">${g.home ? "" : "@ "}${esc(teamName(lg, g.opp))}</td><td><span class="res ${g.res}">${{ W: "Z", D: "R", L: "P" }[g.res]}</span></td>`;
    h += mets.map((m) => `<td>${g.f[m.key] ?? "–"}–${g.a[m.key] ?? "–"}</td>`).join("") + `</tr>`;
  });
  return h + `</table></div><div class="note">Wartości: drużyna – rywal. „@” = mecz na wyjeździe.</div></div>`;
}

// ---------- widok: drużyna ----------
function renderTeam() {
  const lg = S.league, team = S.team;
  const base = { last: S.opts.last, phase: S.opts.phase };
  const all = aggregate(teamGames(lg, team, base));
  const home = aggregate(teamGames(lg, team, { ...base, venue: "H" }));
  const away = aggregate(teamGames(lg, team, { ...base, venue: "A" }));
  const mets = metricsOf(lg);
  const nextFx = lg.fixtures.findIndex((f) => f.h === team || f.a === team);

  let h = `<button class="back" data-act="back">← ${esc(lg.name)}</button>
    <div class="card"><h2>${esc(teamName(lg, team))}</h2>
    <div class="sub">${esc(lg.country)} – ${esc(lg.name)} · ${all.n} meczów · bilans ${all.W}-${all.D}-${all.L} · ${fmt(all.ppg)} pkt/mecz</div>
    ${nextFx >= 0 ? `<div style="margin-top:8px"><button class="btn" data-fixture="${nextFx}">Następny mecz: ${esc(teamName(lg, lg.fixtures[nextFx].h))} – ${esc(teamName(lg, lg.fixtures[nextFx].a))} (${shortDate(lg.fixtures[nextFx].d)})</button></div>` : ""}
    ${controlsHtml(lg, false)}</div>`;

  h += `<div class="card"><h3>Średnio na mecz</h3><div class="tbl-wrap"><table class="tbl">
    <tr><th>Wskaźnik</th><th>Ogółem za</th><th>Ogółem przeciw</th><th>U siebie za</th><th>U siebie przeciw</th><th>Wyjazd za</th><th>Wyjazd przeciw</th><th>Suma w meczu</th></tr>`;
  mets.forEach((m) => {
    h += `<tr><td>${esc(m.label)}</td><td>${fmt1(all.f[m.key])}</td><td>${fmt1(all.a[m.key])}</td><td>${fmt1(home.f[m.key])}</td><td>${fmt1(home.a[m.key])}</td><td>${fmt1(away.f[m.key])}</td><td>${fmt1(away.a[m.key])}</td><td>${fmt1(all.t[m.key])}</td></tr>`;
  });
  const prow = (label, k) => `<tr><td>${label}</td><td colspan="2">${pct(all[k])}</td><td colspan="2">${pct(home[k])}</td><td colspan="2">${pct(away[k])}</td><td></td></tr>`;
  h += prow("Powyżej 2,5 gola", "o25") + prow("Obie strzelą", "btts") + prow("Czyste konto", "cs");
  h += `</table></div></div>`;
  h += lastGamesCard(lg, team, teamGames(lg, team, base));
  $("#main").innerHTML = h;
}

// ---------- tryb AI ----------
function binIndex(p) {
  const b = S.index.bins;
  let i = 0;
  for (let k = 0; k < b.length; k++) if (p >= b[k]) i = k;
  return i;
}
function histRate(lg, metric, target, p) {
  const i = binIndex(p);
  const own = lg.backtest?.[metric]?.[target]?.bins?.[i];
  if (own && own[0] >= 40) return { rate: own[1] / own[0], n: own[0], scope: "ta liga" };
  const all = S.index.backtest_all?.[metric]?.[target]?.bins?.[i];
  if (all && all[0]) return { rate: all[1] / all[0], n: all[0], scope: "wszystkie ligi" };
  return null;
}

async function renderAI() {
  const ai = S.ai;
  const lgs = S.index.leagues;
  const groups = new Map();
  lgs.forEach((l) => { if (!groups.has(l.country)) groups.set(l.country, []); groups.get(l.country).push(l); });
  const leagueChips = lgs.map((l) => `<button class="chip ${ai.leagues.includes(l.code) ? "on" : ""} ${l.fixtures ? "" : "dim"}" data-ai-league="${l.code}" title="${l.fixtures} nadchodzących meczów">${esc(l.country)} · ${esc(l.name)}${l.fixtures ? ` (${l.fixtures})` : ""}</button>`).join("");
  const metricChips = S.index.metrics.filter((m) => m.count).map((m) => `<button class="chip ${ai.metrics.includes(m.key) ? "on" : ""}" data-ai-metric="${m.key}">${esc(m.label)}</button>`).join("");
  const seg = (name, opts) => `<div class="seg">${opts.map(([v, l]) => `<button class="${ai[name] == v ? "on" : ""}" data-ai-opt="${name}" data-val="${v}">${l}</button>`).join("")}</div>`;

  let html = `<div class="card"><h2>Tryb AI – przewidywania</h2>
    <div class="sub">Model liczy oczekiwaną wartość wskaźnika z siły „za” gospodarza u siebie i „przeciw” gościa na wyjeździe (i odwrotnie), uwzględniając wielkość próbki. Prawdopodobieństwo linii pochodzi z rozkładu Poissona albo ujemnego dwumianowego. Obok każdego typu pokazuje, jak często typy o podobnej pewności trafiały historycznie w tym sezonie (backtest).</div>
    <div class="sec-h">Ligi <button class="small-btn" data-act="ai-all">zaznacz wszystkie z meczami</button><button class="small-btn" data-act="ai-none">wyczyść</button></div>
    <div class="chips">${leagueChips}</div>
    <div class="sec-h">Wskaźniki</div><div class="chips">${metricChips}</div>
    <div class="ai-row">
      <label>Czego dotyczy ${seg("target", [["total", "Suma meczu"], ["home", "Gospodarz"], ["away", "Gość"], ["any", "Wszystko"]])}</label>
      <label>Min. prawdopodobieństwo <input type="range" min="0.6" max="0.95" step="0.05" value="${ai.thr}" id="ai-thr"> <b id="ai-thr-v">${pct(ai.thr)}</b></label>
      <label title="O ile punktów procentowych prawdopodobieństwo musi przewyższać przeciętny mecz tej ligi">Na tle ligi ${seg("edge", [["0", "wszystkie"], ["0.1", "+10 pp"], ["0.2", "+20 pp"]])}</label>
      <label>Sortuj ${seg("sort", [["prob", "wg prawdopodobieństwa"], ["date", "wg daty"]])}</label>
    </div></div>`;

  if (!ai.leagues.length || !ai.metrics.length) {
    $("#main").innerHTML = html + `<div class="card empty">Wybierz co najmniej jedną ligę i jeden wskaźnik.</div>`;
    return;
  }
  $("#main").innerHTML = html + `<div class="card empty">Liczenie…</div>`;

  const picks = [];
  for (const code of ai.leagues) {
    let lg;
    try { lg = await league(code); } catch (e) { continue; }
    lg.fixtures.forEach((f, fi) => {
      if (!f.pred) return;
      for (const mk of ai.metrics) {
        const p = f.pred[mk];
        if (!p?.lines) continue;
        const targets = ai.target === "any" ? ["total", "home", "away"] : [ai.target];
        for (const tg of targets) {
          const lines = p.lines[tg];
          // najbardziej "wymagająca" linia, która wciąż spełnia próg – osobno dla powyżej i poniżej
          // i która wyraźnie odbiega od przeciętnego meczu w lidze (b = P dla średniej ligi)
          const edge = +ai.edge;
          const over = lines.filter(([, po, b]) => po >= ai.thr && po - (b ?? 0) >= edge).sort((a, b) => b[0] - a[0])[0];
          const under = lines.filter(([, po, b]) => 1 - po >= ai.thr && (b ?? 1) - po >= edge).sort((a, b) => a[0] - b[0])[0];
          const common = { lg, f, fi, mk, tg, exp: p.exp[tg], avg: p.avg?.[tg], n: p.n };
          if (over) picks.push({ ...common, line: over[0], dir: "over", p: over[1], base: over[2] });
          if (under) picks.push({ ...common, line: under[0], dir: "under", p: 1 - under[1], base: under[2] == null ? null : 1 - under[2] });
        }
      }
    });
  }
  picks.sort(ai.sort === "date" ? (a, b) => (a.f.d + (a.f.t || "")).localeCompare(b.f.d + (b.f.t || "")) || b.p - a.p : (a, b) => b.p - a.p);

  const metricLabel = Object.fromEntries(S.index.metrics.map((m) => [m.key, m.label]));
  const tgLabel = { total: "suma meczu", home: "gospodarz", away: "gość" };
  let t = `<div class="card"><h3>Typy spełniające kryteria: ${picks.length}</h3>`;
  if (!picks.length) {
    t += `<div class="empty">Brak typów powyżej progu. Obniż próg albo wybierz inne ligi lub wskaźniki (ligi bez nadchodzących meczów nie dają typów).</div>`;
  } else {
    t += `<div class="picks"><div class="pick head"><span>Termin</span><span>Mecz i typ</span><span>Prawdop.</span><span>Przeciętny mecz ligi</span><span>Historycznie</span></div>`;
    for (const k of picks.slice(0, 300)) {
      const { lg, f } = k;
      const cls = k.p >= 0.9 ? "p90" : k.p >= 0.8 ? "p80" : k.p >= 0.7 ? "p70" : "p60";
      const hr = histRate(lg, k.mk, k.tg, k.p);
      const hrCls = hr ? (hr.rate >= k.p - 0.03 ? "good" : hr.rate >= k.p - 0.08 ? "mid" : "bad") : "";
      t += `<div class="pick" data-ai-open="${lg.code}|${k.fi}">
        <span class="when">${shortDate(f.d)}<br>${esc(f.t || "")}</span>
        <span><b>${esc(teamName(lg, f.h))} – ${esc(teamName(lg, f.a))}</b> <span class="sub">${esc(lg.country)} · ${esc(lg.name)}</span>
          <div class="what">${esc(metricLabel[k.mk])} (${tgLabel[k.tg]}): <b>${k.dir === "over" ? "powyżej" : "poniżej"} ${String(k.line).replace(".", ",")}</b> · oczekiwane ${fmt(k.exp)}${k.avg != null ? ` (śr. ligi ${fmt(k.avg)})` : ""}</div>
          <div class="why">${esc(explain(lg, f, k.mk, k.tg))}</div></span>
        <span class="prob ${cls}">${pct(k.p)}</span>
        <span class="sub">${k.base != null ? pct(k.base) : "–"}</span>
        <span>${hr ? `<span class="hist ${hrCls}">${pct(hr.rate)} trafień</span><div class="sub">${hr.n} typów, ${hr.scope}</div>` : "–"}</span>
      </div>`;
    }
    t += `</div>`;
    if (picks.length > 300) t += `<div class="note">Pokazano 300 z ${picks.length} typów – podnieś próg, żeby zawęzić listę.</div>`;
  }
  t += `<div class="note disclaimer">To model statystyczny oparty wyłącznie na tegorocznych średnich drużyn. Nie uwzględnia składów, kontuzji, motywacji ani pogody. Kolumna „Historycznie” pokazuje, jak często typy o podobnej pewności sprawdzały się w tym sezonie.</div></div>`;
  $("#main").innerHTML = html + t;
}

function explain(lg, f, mk, tg) {
  const gH = aggregate(teamGames(lg, f.h, { venue: "H" }));
  const gA = aggregate(teamGames(lg, f.a, { venue: "A" }));
  const H = teamName(lg, f.h), A = teamName(lg, f.a);
  const v = (x) => fmt1(x);
  if (tg === "home") return `${H} u siebie: śr. ${v(gH.f[mk])}; ${A} na wyjeździe pozwala rywalom na śr. ${v(gA.a[mk])}.`;
  if (tg === "away") return `${A} na wyjeździe: śr. ${v(gA.f[mk])}; ${H} u siebie pozwala rywalom na śr. ${v(gH.a[mk])}.`;
  return `Suma w meczach: ${H} u siebie śr. ${v(gH.t[mk])} (${v(gH.f[mk])}+${v(gH.a[mk])}), ${A} na wyjeździe śr. ${v(gA.t[mk])} (${v(gA.f[mk])}+${v(gA.a[mk])}).`;
}

// ---------- render główny ----------
function render() {
  document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.view === S.view));
  renderSidebar();
  if (S.view === "ai") return renderAI();
  if (!S.league) {
    $("#main").innerHTML = `<div class="card"><h2>Wybierz ligę</h2><div class="sub">Po lewej znajdziesz wszystkie ligi. Liczba obok nazwy to liczba nadchodzących meczów. Oznaczenie „xG” = liga z danymi xG; „wyniki” = źródło podaje tylko wyniki i kursy.</div></div>` + upcomingOverview();
    return;
  }
  if (S.fixture) return renderMatch();
  if (S.team) return renderTeam();
  renderLeague();
}

function upcomingOverview() {
  const list = S.index.leagues.filter((l) => l.fixtures).sort((a, b) => (a.next_date || "").localeCompare(b.next_date || ""));
  if (!list.length) return "";
  return `<div class="card"><h3>Ligi z najbliższymi meczami</h3><table class="tbl"><tr><th>Liga</th><th>Mecze</th><th>Najbliższy</th><th>Rozegrane</th></tr>` +
    list.map((l) => `<tr class="click" data-league="${l.code}"><td>${esc(l.country)} – ${esc(l.name)}</td><td>${l.fixtures}</td><td>${l.next_date ? shortDate(l.next_date) : "–"}</td><td>${l.matches}</td></tr>`).join("") + `</table></div>`;
}

// ---------- zdarzenia ----------
document.addEventListener("click", async (e) => {
  const el = e.target.closest("[data-view],[data-league],[data-team],[data-fixture],[data-played],[data-act],[data-opt],[data-dismiss],[data-ai-league],[data-ai-metric],[data-ai-opt],[data-ai-open]");
  if (!el) return;
  const d = el.dataset;
  if (d.view) { S.view = d.view; render(); return; }
  if (d.dismiss) { S.dismissed.push(d.dismiss); await store.set("dismissed", S.dismissed); renderAlerts(); return; }
  if (d.league) {
    S.view = "matches";
    S.league = await league(d.league); S.fixture = null; S.team = null; S.opts.phase = "all";
    render(); window.scrollTo(0, 0); return;
  }
  if (d.team) { S.team = d.team; S.fixture = null; render(); window.scrollTo(0, 0); return; }
  if (d.fixture !== undefined) { S.fixture = S.league.fixtures[+d.fixture]; S.team = null; render(); window.scrollTo(0, 0); return; }
  if (d.played !== undefined) { S.fixture = { ...S.league.matches[+d.played], played: true }; S.team = null; render(); window.scrollTo(0, 0); return; }
  if (d.opt) { S.opts[d.opt] = isNaN(+d.val) ? d.val : +d.val; render(); return; }
  if (d.aiLeague) { toggle(S.ai.leagues, d.aiLeague); await saveAI(); renderAI(); return; }
  if (d.aiMetric) { toggle(S.ai.metrics, d.aiMetric); await saveAI(); renderAI(); return; }
  if (d.aiOpt) { S.ai[d.aiOpt] = d.val; await saveAI(); renderAI(); return; }
  if (d.aiOpen) {
    const [code, fi] = d.aiOpen.split("|");
    S.view = "matches"; S.league = await league(code); S.fixture = S.league.fixtures[+fi]; S.team = null;
    render(); window.scrollTo(0, 0); return;
  }
  if (d.act === "back") { if (S.fixture && S.team) { S.fixture = null; } else { S.fixture = null; S.team = null; } render(); return; }
  if (d.act === "show-dismissed") { S.showDismissed = true; renderAlerts(); return; }
  if (d.act === "ai-all") { S.ai.leagues = S.index.leagues.filter((l) => l.fixtures).map((l) => l.code); await saveAI(); renderAI(); return; }
  if (d.act === "ai-none") { S.ai.leagues = []; await saveAI(); renderAI(); return; }
});
document.addEventListener("input", async (e) => {
  if (e.target.id === "ai-thr") {
    S.ai.thr = +e.target.value; $("#ai-thr-v").textContent = pct(S.ai.thr);
  }
});
document.addEventListener("change", async (e) => {
  if (e.target.id === "ai-thr") { await saveAI(); renderAI(); }
});
const toggle = (arr, v) => { const i = arr.indexOf(v); i >= 0 ? arr.splice(i, 1) : arr.push(v); };
const saveAI = () => store.set("ai", S.ai);

$("#settings-btn").addEventListener("click", () => {
  $("#data-url").value = S.base === REMOTE_DATA ? "" : S.base;
  $("#show-dismissed").checked = S.showDismissed;
  $("#settings").showModal();
});
$("#settings").addEventListener("close", async () => {
  if ($("#settings").returnValue !== "save") return;
  const url = $("#data-url").value.trim();
  S.showDismissed = $("#show-dismissed").checked;
  await store.set("dataUrl", url);
  if ((url || REMOTE_DATA) !== S.base) { S.base = url || REMOTE_DATA; S.cache = {}; S.league = null; S.fixture = null; S.team = null; await init(); }
  else renderAlerts();
});

// ---------- start ----------
async function init() {
  S.fallback = false;
  try {
    S.index = await loadJSON("index.json");
  } catch (err) {
    if (S.base === LOCAL_DATA) {
      $("#main").innerHTML = `<div class="card"><h2>Nie udało się wczytać danych</h2><div class="sub">${esc(err.message)}<br>Uruchom <code>python run_pipeline.py</code> albo sprawdź adres danych w ustawieniach (⚙).</div></div>`;
      return;
    }
    // GitHub niedostępny (brak internetu, repozytorium jeszcze puste) – kopia lokalna
    const remote = S.base;
    S.base = LOCAL_DATA; S.cache = {}; S.fallback = true;
    try {
      S.index = await loadJSON("index.json");
    } catch (err2) {
      $("#main").innerHTML = `<div class="card"><h2>Nie udało się wczytać danych</h2><div class="sub">Adres: ${esc(remote)} – ${esc(err.message)}<br>Kopia lokalna: ${esc(err2.message)}</div></div>`;
      return;
    }
  }
  const valid = new Set(S.index.leagues.map((l) => l.code));
  S.ai.leagues = S.ai.leagues.filter((c) => valid.has(c));
  if (!S.ai.leagues.length) S.ai.leagues = S.index.leagues.filter((l) => l.fixtures && l.has_stats).map((l) => l.code);
  $("#meta").textContent = `Sezon ${S.index.season} · dane z ${S.index.generated_at}` +
    (S.fallback ? " · kopia lokalna (GitHub niedostępny)" : S.base === LOCAL_DATA ? " · dane lokalne" : "");
  renderAlerts();
  render();
}

(async () => {
  S.base = (await store.get("dataUrl", "")) || REMOTE_DATA;
  S.dismissed = await store.get("dismissed", []);
  S.ai = { ...S.ai, ...(await store.get("ai", {})) };
  S.ai.thr = +S.ai.thr;
  await init();
})();
