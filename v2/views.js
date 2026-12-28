/* CAREER CONTEXT VIEWS: the Career and Stories pages, drawn from a career's records.

   One file, two readers. The Studio serves it inside its own page. Another app imports it, puts views.css beside it
   in a shadow root, and draws into elements of its own, so an improvement made here is an improvement in both.
   Nothing here knows about a server, a framework or the page around it.

     setCareer(state, app)   the records, in the shape /api/state returns them; and what the app can do with them:
                             path(kind, id) says where a thing opens, and `can` lists the actions it answers
     watchViews(root, app)   everything drawn inside root answers the pointer and the keyboard; returns a way to stop.
                             open(kind, id) takes a followed link, act(name, id) takes a pressed action
     drawCareer(host)        the Career page
     drawStoryList(host, …)  the Stories page: the list
     drawSheet(host, …)      and what is open beside it: a story, a role, or what ties several stories together

   A page is drawn whole by one call, so a part added here needs nothing from the app. In a shadow root an app can put
   an element of its own in place of a part, such as a form while something is edited: slot="who" or slot="sheet"; or
   inside a story, by closing it with a fold that holds a <slot>. */

let STATE = null;
let SKILLS = null;
let KIDS = null;
let CAN = new Set();
// The Studio's own addresses, until an app brings its own.
let path = (...parts) => "#/" + parts.filter(x => x !== "" && x != null).map(x => encodeURIComponent(x)).join("/");

export function setCareer(state, app = {}) {
  STATE = state && { person: {}, roles: [], episodes: [], narratives: [], sources: [], ...state };
  SKILLS = KIDS = null;
  if (app.path) path = app.path;
  if (app.can) CAN = new Set(app.can);
}

/* ===== WORDS ===== */
const nf = (n) => Number(n || 0).toLocaleString("en-US");
const plural = (n, one, many = one + "s") => `${nf(n)} ${n === 1 ? one : many}`;
const storyCount = (n) => plural(n, "story", "stories").replace(" ", "\u00a0");   // a count stays with its word
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[c]));
}
function cleanSnippet(s, maxLen = 180) {
  const t = String(s || "").replace(/<[^>]*>/g, " ").replace(/<[^\s>]*$/g, " ").replace(/\s+/g, " ").trim();
  if (t.length <= maxLen) return t;
  return t.slice(0, maxLen).replace(/\s+\S*$/, "").replace(/[\s,;:.\-–—]+$/, "") + "…";
}
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
// "2024-08-03" reads as "3 Aug 2024", wherever it sits in a longer label.
const sayDate = (d) => String(d || "").replace(/\b(\d{4})-(0[1-9]|1[0-2])(?:-(\d{2}))?(?:T[\d:.]+Z?)?\b/g, (_, y, m, day) => `${day ? +day + " " : ""}${MON[+m - 1]} ${y}`);
const shortPeriod = (p) => sayDate((p || "Undated").split(/[·;]/)[0].trim());
const briefPeriod = (p) => shortPeriod(p).replace(/\b(January|February|March|April|June|July|August|September|October|November|December)\b/g, (m) => m.slice(0, 3));

/* ===== ICONS AND CONTROLS ===== */
const ic = (inner) => `<svg class="ic" viewBox="0 0 20 20" aria-hidden="true">${inner}</svg>`;
const ICON = {
  plus: ic('<path class="i-plus" d="M10 4v12M4 10h12"/>'),
  lens: ic('<g class="i-lens"><circle cx="8.8" cy="8.8" r="5.3"/><path d="M12.8 12.8l4 4"/></g>'),
  dots: ic('<g fill="currentColor" stroke="none"><circle class="i-dot1" cx="4.6" cy="10" r="1.5"/><circle cx="10" cy="10" r="1.5"/><circle class="i-dot3" cx="15.4" cy="10" r="1.5"/></g>'),
  prev: ic('<path class="i-prev" d="M12 4.5L6.5 10l5.5 5.5"/>'),
  next: ic('<path class="i-next" d="M8 4.5l5.5 5.5L8 15.5"/>'),
};
// A link to a role, story, theme and so on, and a button that asks the app to do something. The app answers both.
const to = (kind, id = "") => `href="${esc(path(kind, id))}" data-to="${esc(kind)}" data-id="${esc(id)}"`;
const act = (name, id = "") => `type="button" data-act="${esc(name)}" data-id="${esc(id)}"`;
// What can be done to the thing on the page: the first beside its title, the rest behind the dots. An app that cannot do one is not offered it.
function tools(main, rest, id = "") {
  const able = (list) => list.filter(([name]) => CAN.has(name)), first = able(main), more = able(rest);
  if (!first.length && !more.length) return "";
  return `<div class="row tools">${first.map(([name, label]) => `<button class="btn secondary sm" ${act(name, id)}>${label}</button>`).join("")}${more.length ? `
    <details class="more"><summary class="icon-btn" aria-label="More">${ICON.dots}</summary><div class="more-list">${more.map(([name, label]) => `<button ${act(name, id)}>${label}</button>`).join("")}</div></details>` : ""}</div>`;
}

/* The sliding marker behind the current choice in a segmented control */
function slide(box, active, marker) {
  if (!box || !active || !marker || !active.offsetWidth) return;
  const first = marker.style.opacity !== "1";
  if (first) marker.style.transition = "none";
  marker.style.width = active.offsetWidth + "px";
  marker.style.transform = `translateX(${active.offsetLeft}px)`;
  marker.style.opacity = "1";
  if (first) { void marker.offsetWidth; marker.style.transition = ""; }
}
const syncSeg = (seg) => slide(seg, seg.querySelector("button.active"), seg.querySelector(".seg-thumb"));

/* Long text shows its opening lines until it is asked for in full. */
const longText = (text) => `<div class="long"><p class="story-lead">${esc(text)}</p><button class="link-btn" type="button" data-long aria-expanded="false" hidden>Read all</button></div>`;
export function fitLong(root = document) {
  root.querySelectorAll(".long").forEach(box => {
    const p = box.querySelector("p"), more = box.querySelector("[data-long]");
    if (!p.offsetParent) return;   // not on screen: measured when it next is
    box.classList.remove("clamp");
    const long = p.scrollHeight > parseFloat(getComputedStyle(p).lineHeight) * (parseFloat(getComputedStyle(box).getPropertyValue("--lines")) + 1.5);
    more.hidden = !long;
    box.classList.toggle("clamp", long && more.getAttribute("aria-expanded") !== "true");
  });
}
// Runs when an element's width changes, and never twice for one element.
const WIDTHS = new WeakMap();
function onWidth(el, fn) {
  WIDTHS.get(el)?.disconnect();
  if (typeof ResizeObserver === "undefined") return { disconnect() {} };
  let was = null;
  const seen = new ResizeObserver(([entry]) => {
    const now = Math.round(entry.contentRect.width);
    if (now === was) return;
    was = now;           // nought while it is hidden, so what was drawn meanwhile is measured when it is shown
    if (now) fn(now);
  });
  WIDTHS.set(el, seen);
  seen.observe(el);
  return seen;
}

export function watchViews(root, app = {}) {
  const stop = new AbortController(), on = (el, type, fn, capture = false) => el.addEventListener(type, fn, { signal: stop.signal, capture });
  const settle = () => { root.querySelectorAll(".seg").forEach(syncSeg); fitLong(root); };
  on(root, "click", (e) => {
    const hit = (sel) => e.target.closest?.(sel);
    let el;
    if ((el = hit("[data-long]"))) {
      const open = el.getAttribute("aria-expanded") !== "true";
      el.setAttribute("aria-expanded", open ? "true" : "false");
      el.textContent = open ? "Show less" : "Read all";
      fitLong(root);
    } else if ((el = hit("[data-act]"))) app.act?.(el.dataset.act, el.dataset.id, el);
    else if (app.open && (el = hit("[data-to]")) && !e.button && !(e.ctrlKey || e.metaKey || e.shiftKey || e.altKey)) {
      e.preventDefault();
      app.open(el.dataset.to, el.dataset.id, el);
    }
  });
  // A menu closes on a press outside it, and once something in it is chosen.
  on(document, "click", (e) => {
    const through = e.composedPath();
    root.querySelectorAll("details.more[open]").forEach(d => { if (!through.includes(d) || through.some(n => n.matches?.(".more-list :is(button, a)"))) d.open = false; });
  });
  on(root, "keydown", (e) => {
    // Up and down move through a list; Enter opens what is focused.
    const at = (e.key === "ArrowDown" || e.key === "ArrowUp") && e.target.closest?.(".index-item");
    if (at) {
      const items = [...at.closest(".scroll").querySelectorAll(".index-item")], next = items[items.indexOf(at) + (e.key === "ArrowDown" ? 1 : -1)];
      if (next) { e.preventDefault(); next.focus(); }
      return;
    }
    const menu = e.key === "Escape" && e.target.closest?.("details.more[open]");
    if (!menu) return;
    e.stopPropagation();
    menu.open = false;
    menu.querySelector("summary").focus();
  });

  /* What a mark in a figure stands for, said beside the pointer */
  const tip = document.createElement("div");
  tip.className = "tip";
  root.append(tip);
  on(root, "pointerover", (e) => {
    const el = e.pointerType === "touch" ? null : e.target.closest?.("[data-tip]");
    if (el) tip.textContent = el.dataset.tip;
    tip.classList.toggle("show", !!el);
  });
  on(root, "pointermove", (e) => {
    if (!tip.classList.contains("show")) return;
    const w = tip.offsetWidth, h = tip.offsetHeight;
    const x = Math.min(Math.max(8, e.clientX + 14), innerWidth - w - 8), y = e.clientY + 18 + h > innerHeight ? e.clientY - h - 12 : e.clientY + 18;
    tip.style.transform = `translate(${x}px, ${y}px)`;
  });
  on(root, "pointerleave", () => tip.classList.remove("show"));
  on(document, "scroll", () => tip.classList.remove("show"), true);

  const width = onWidth(root.host || root, settle);
  document.fonts?.ready.then(() => { if (!stop.signal.aborted) settle(); });
  return () => { stop.abort(); width.disconnect(); tip.remove(); };
}

/* ===== CHANNELS: ONE NAME AND ONE COLOUR EACH =====
   A source's channel is whatever its importer wrote ("gdocs", "voice_note", "email"). These fold the spellings
   into one set, and give each a short name and a colour it keeps wherever it is drawn. */
// In the order the colours were checked in: neighbours in this list stay apart for every kind of colour vision.
const CHANNELS = [
  { key: "slack", label: "Slack", match: ["slack", "chat", "teams", "discord"] },
  { key: "notion", label: "Notion", match: ["notion", "wiki", "confluence"] },
  { key: "gdoc", label: "Docs & files", match: ["gdoc", "gdocs", "docs", "drive", "doc", "resume", "note"] },
  { key: "github", label: "GitHub", match: ["github", "git"] },
  { key: "gmail", label: "Email", match: ["gmail", "email", "mail"] },
  { key: "transcript", label: "Transcripts & voice", match: ["transcript", "transcripts", "meeting", "voice_note", "granola", "gong", "fireflies", "otter", "zoom"] },
  { key: "calendar", label: "Calendar", match: ["calendar"] },
  { key: "slides", label: "Slides & Figma", match: ["slides", "figma"] },
  { key: "linear", label: "Linear & Jira", match: ["linear", "jira"] },
  { key: "linkedin", label: "LinkedIn", match: ["linkedin"] },
  { key: "substack", label: "Writing", match: ["substack", "blog", "youtube"] },
  { key: "x", label: "X", match: ["x", "twitter"] },
];
const CH_KEY = new Map(), CH_AT = new Map();
CHANNELS.forEach((c, i) => { CH_AT.set(c.key, i); c.match.forEach(k => CH_KEY.set(k, c.key)); });
function chanKey(raw) {
  const k = String(raw || "").toLowerCase().trim();
  return CH_KEY.get(k) || k || "other";
}
function chanName(key) {
  const known = CHANNELS.find(c => c.key === key);
  if (known) return known.label;
  const scan = (STATE?.channel_scans || []).find(c => String(c.channel).toLowerCase() === key);
  return scan?.label || key.replace(/[_-]+/g, " ").replace(/^\w/, c => c.toUpperCase());
}
const chanHue = (key) => `var(--ch-${CH_AT.has(key) ? key : "other"})`;

/* ===== THE RECORDS: ROLES, THEMES, YEARS AND SKILLS ===== */
const NOW_M = new Date().getFullYear() * 12 + new Date().getMonth();
// "2024-03" -> a month count; a bare year reads as its first month, or its last when it ends a span.
function ym(s, asEnd = false) {
  const m = /^(\d{4})(?:-(\d{2}))?/.exec(s || "");
  return m ? +m[1] * 12 + (m[2] ? +m[2] - 1 : (asEnd ? 11 : 0)) : null;
}
// [first month, month after the last] for a role, story or chapter; null when undated.
function careerSpan(item) {
  const a = ym(item.start_date);
  if (a == null) return null;
  let b = ym(item.end_date, true);
  if (b == null) {
    const open = item.is_current || item.status === "ongoing" || /present|ongoing/i.test(item.period_label || "");
    b = open ? Math.max(NOW_M, a) : a;
  }
  return [a, Math.max(a, b) + 1];
}
// A source's date as a month count: "2024-03", "2024 Q2" (its middle month) or a bare year (its middle).
function srcMonth(d) {
  const m = /^(\d{4})(?:-(\d{2})|\s*Q([1-4]))?/.exec(d || "");
  if (!m) return null;
  return +m[1] * 12 + (m[2] ? +m[2] - 1 : m[3] ? (+m[3] - 1) * 3 + 1 : 6);
}
const byStart = (a, b) => (a.start_date || "9999").localeCompare(b.start_date || "9999");
const careerOf = (kind) => (STATE?.narratives || []).filter(n => n.kind === kind);
const careerThemes = () => careerOf("theme");
const careerEras = () => careerOf("era").sort(byStart);
const eraWord = (n) => /^\d{4}$/.test(n?.period_label || "") ? "Year" : "Era";
const careerChapters = () => careerOf("period").sort(byStart);
const storyById = (id) => STATE.episodes.find(e => e.id === id);
// The stories told as part of this one.
function kidsOf(id) {
  if (!KIDS) {
    KIDS = new Map();
    STATE.episodes.forEach(ep => { if (ep.parent_episode_id) KIDS.set(ep.parent_episode_id, [...(KIDS.get(ep.parent_episode_id) || []), ep]); });
  }
  return KIDS.get(id) || [];
}

// Skills as recorded on stories: each with the stories that show it and how it was applied there.
function careerSkills() {
  if (SKILLS) return SKILLS;
  const map = new Map();
  (STATE?.episodes || []).forEach(ep => (ep.capabilities || []).forEach(raw => {
    const cap = typeof raw === "string" ? { name: raw } : (raw || {});
    const name = (cap.name || "").trim();
    if (!name) return;
    const entry = map.get(name.toLowerCase()) || { name, kind: cap.kind || "", uses: [] };
    entry.uses.push({ ep, cap });
    map.set(name.toLowerCase(), entry);
  }));
  return SKILLS = [...map.values()].sort((a, b) => b.uses.length - a.uses.length || a.name.localeCompare(b.name));
}

// The stories a role, theme, skill, era, chapter or year takes in.
export function scopeStories(kind, id) {
  const eps = STATE?.episodes || [];
  const within = (span) => !span ? [] : eps.filter(ep => { const sp = careerSpan(ep); return !!sp && sp[0] < span[1] && sp[1] > span[0]; });
  if (kind === "role") return eps.filter(ep => ep.role_id === id);
  if (kind === "theme") { const n = careerThemes().find(x => x.id === id); return n ? eps.filter(ep => n.episode_ids.includes(ep.id)) : []; }
  if (kind === "skill") { const sk = careerSkills().find(x => x.name === id); return sk ? [...new Set(sk.uses.map(u => u.ep))] : []; }
  if (kind === "era") { const n = careerEras().find(x => x.id === id); return n ? within(careerSpan(n)) : []; }
  if (kind === "period") {
    const n = careerChapters().find(x => x.id === id);
    const own = n ? eps.filter(ep => n.episode_ids.includes(ep.id)) : [];
    return own.length || !n ? own : within(careerSpan(n));
  }
  if (kind === "year") return within([+id * 12, (+id + 1) * 12]);
  return [];
}
// What the list is narrowed to, in words: ["Theme", its title]. Null when it no longer exists.
export function scopeLabel(sc) {
  if (!sc || !STATE) return null;
  const { kind, id } = sc, named = (word, n) => n ? [word, n.title] : null;
  if (kind === "role") { const r = (STATE.roles || []).find(x => x.id === id); return r ? ["Role", [r.title, r.organization].filter(Boolean).join(" · ")] : null; }
  if (kind === "theme") return named("Theme", careerThemes().find(x => x.id === id));
  if (kind === "skill") { const sk = careerSkills().find(x => x.name === id); return sk ? ["Skill", sk.name] : null; }
  if (kind === "era") { const n = careerEras().find(x => x.id === id); return named(eraWord(n), n); }
  if (kind === "period") return named("Chapter", careerChapters().find(x => x.id === id));
  if (kind === "year") return id ? ["Year", String(id)] : null;
  return null;
}

/* ===== CAREER ===== */
export function drawCareer(host) {
  if (!host.firstElementChild) host.innerHTML = '<slot name="who"><div></div></slot><section aria-label="Career over time"></section><div></div><div></div>';
  const [who, timeline, lenses, arcs] = host.children;
  drawWho(who.firstElementChild);
  drawTimeline(timeline);
  drawLenses(lenses);
  drawArcs(arcs);
  fitLong(host);
}

/* ===== CAREER: WHO THIS IS ===== */
function drawWho(host) {
  const person = STATE.person || {}, lead = person.name || person.headline, told = person.headline || person.overview_l1, rest = [["new-role", "New role"], ["import", "Import from Career Context"]];
  const menu = told ? tools([], [["edit-profile", "Edit profile"], ...rest]) : tools([["edit-profile", "Write an overview"]], rest);
  host.classList.add("who");
  host.innerHTML = `<h2${person.name ? "" : ' class="said"'}>${esc(lead || "Career")}</h2>
    ${person.name && person.headline ? `<p class="who-line">${esc(person.headline)}</p>` : ""}
    ${person.overview_l1 ? `<div class="who-text long"><p>${esc(person.overview_l1)}</p><button class="link-btn" type="button" data-long aria-expanded="false" hidden>Read all</button></div>` : ""}${menu}`;
}

/* ===== CAREER: THE LONG VIEW =====
   One time axis: the sources by channel in colour, and under them the roles or the major stories, newest first.
   Quiet years are drawn narrow so the busy ones have room. */
let TIMELINE = "";   // "roles" | "stories"; the first that has something to show until one is picked
const SLIM = 720;    // under this width the bars sit below their names; views.css turns at the same place

// Layers of a stacked area, smoothed between points. X and Y map a slot and a value to the drawing.
function stackedPaths(layers, X, Y, x0, x1, H) {
  const below = new Array(layers[0]?.[1].length || 0).fill(0);
  const line = (vals, back) => {
    const pts = [[x0, H], ...vals.map((v, i) => [X(i), Y(v)]), [x1, H]];
    if (back) pts.reverse();
    return pts.map((p, i) => {
      if (!i) return `${p[0].toFixed(1)} ${p[1].toFixed(1)}`;
      const a = pts[i - 1], mx = ((a[0] + p[0]) / 2).toFixed(1);
      return `C${mx} ${a[1].toFixed(1)} ${mx} ${p[1].toFixed(1)} ${p[0].toFixed(1)} ${p[1].toFixed(1)}`;
    }).join("");
  };
  return layers.map(([k, arr]) => {
    const lower = [...below];
    arr.forEach((n, i) => { below[i] += n; });
    return `<path data-ch="${esc(k)}" style="fill:${chanHue(k)}" d="M${line(below, false)}L${line(lower, true)}Z"/>`;
  }).join("");
}
const quarterSay = (q) => `${Math.floor(q / 4)} Q${(q % 4) + 1}`;
const mixSay = (mix) => [...mix].sort((a, b) => b[1] - a[1]).map(([k, n]) => `${chanName(k)} ${nf(n)}`).join("\n");

function drawTimeline(host) {
  host.classList.add("cmap", "block");
  let slim = host.clientWidth > 0 && host.clientWidth <= SLIM;
  onWidth(host, (w) => { if ((w <= SLIM) !== slim) { slim = w <= SLIM; lay(); } });
  const lay = () => layTimeline(host, slim);
  lay();
}
function layTimeline(host, narrow) {
  const roles = (STATE.roles || []).map(r => ({ r, span: careerSpan(r) })).filter(x => x.span);
  const eps = STATE.episodes.map(ep => ({ ep, span: careerSpan(ep) })).filter(x => x.span);
  const chapters = careerChapters().map(n => ({ n, span: careerSpan(n) })).filter(x => x.span);
  const spans = [...roles, ...eps, ...chapters].map(x => x.span);
  if (!spans.length) { host.innerHTML = ""; return; }
  const lo = Math.min(...spans.map(sp => sp[0])), hi = Math.max(NOW_M + 1, ...spans.map(sp => sp[1]));
  const y0 = Math.floor(lo / 12), y1 = Math.floor((hi - 1) / 12);
  const dated = (STATE.sources || []).map(s => ({ s, m: srcMonth(s.event_date) }))
    .filter(x => x.m != null && x.m >= y0 * 12 && x.m < (y1 + 1) * 12);

  // Years with dated work get full width; years that only carry a long role are drawn narrower.
  const startsIn = (x, y, maxLen) => Math.floor(x.span[0] / 12) === y && x.span[1] - x.span[0] <= maxLen;
  const years = [];
  for (let y = y0; y <= y1; y++) {
    years.push({ y, dense: dated.some(x => Math.floor(x.m / 12) === y) || eps.some(x => startsIn(x, y, 36)) || chapters.some(x => startsIn(x, y, 6)) });
  }
  const anyDense = years.some(v => v.dense), quiet = narrow ? 0.12 : 0.18;
  let total = 0;
  years.forEach(v => { v.w = !anyDense || v.dense ? 1 : quiet; v.at = total; total += v.w; });
  const pos = (m) => {
    const v = years[Math.min(Math.max(Math.floor(m / 12) - y0, 0), years.length - 1)];
    return ((v.at + v.w * Math.min(Math.max((m - v.y * 12) / 12, 0), 1)) / total) * 100;
  };
  const place = (span) => `left:${pos(span[0]).toFixed(3)}%;width:calc(${(pos(span[1]) - pos(span[0])).toFixed(3)}% - 2px)`;
  const pct = (n) => ((n / total) * 100).toFixed(3);
  const short = (y) => "’" + String(y).slice(2);
  // A year is only named where the whole of its name fits.
  const axisWidth = host.clientWidth * (narrow ? 1 : 0.66), fits = (text, w) => !axisWidth || (w / total) * axisWidth >= text.length * 7 + 10;
  const tip = (...parts) => esc(parts.filter(Boolean).join("\n"));

  const byId = new Map(STATE.episodes.map(e => [e.id, e])), majors = STATE.episodes.filter(e => !e.parent_episode_id || !byId.has(e.parent_episode_id));
  const views = [["roles", "Roles", roles.length], ["stories", "Stories", eps.length]].filter(v => v[2]);
  const view = views.some(v => v[0] === TIMELINE) ? TIMELINE : views[0]?.[0];
  const axis = `<div class="cm-track cm-axis">${years.map((v, i) => {
    if (v.w < 1) {
      // One label for a whole run of quiet years.
      if (i && years[i - 1].w < 1) return "";
      let j = i;
      while (j + 1 < years.length && years[j + 1].w < 1) j++;
      const w = years[j].at + years[j].w - v.at, names = [short(v.y) + (j > i ? "–" + short(years[j].y) : ""), short(v.y)];
      return `<span class="cm-year" style="left:${pct(v.at)}%;width:${pct(w)}%">${names.find(name => fits(name, w)) || ""}</span>`;
    }
    return `<a class="cm-year" style="left:${pct(v.at)}%;width:${pct(v.w)}%" aria-label="${v.y}" ${to("year", v.y)}>${narrow && years.length > 6 ? short(v.y) : v.y}</a>`;
  }).join("")}</div>`;
  let stream = "", key = "";

  // Sources by quarter, one layer per channel.
  if (dated.length > 1) {
    const q0 = y0 * 4, nq = (y1 + 1) * 4 - q0, byCh = new Map(), totals = new Array(nq).fill(0);
    dated.forEach(x => {
      const k = chanKey(x.s.channel), arr = byCh.get(k) || new Array(nq).fill(0), q = Math.floor(x.m / 3) - q0;
      arr[q] += 1;
      totals[q] += 1;
      byCh.set(k, arr);
    });
    const sum = (arr) => arr.reduce((s, n) => s + n, 0), max = Math.max(...totals), H = 280;
    const layers = [...byCh.entries()].sort((a, b) => sum(b[1]) - sum(a[1]));
    const first = totals.findIndex(n => n > 0), last = totals.length - 1 - [...totals].reverse().findIndex(n => n > 0);
    const cut = layers.map(([k, arr]) => [k, arr.slice(first, last + 1)]);
    const paths = stackedPaths(cut, (i) => pos((q0 + first + i) * 3 + 1.5) * 10, (n) => H - (n / max) * (H - 4), pos((q0 + first) * 3) * 10, pos((q0 + last + 1) * 3) * 10, H);
    const cols = totals.map((n, q) => !n ? "" : `<rect x="${(pos((q0 + q) * 3) * 10).toFixed(1)}" y="0" width="${((pos((q0 + q + 1) * 3) - pos((q0 + q) * 3)) * 10).toFixed(1)}" height="${H}"
      data-tip="${tip(`${quarterSay(q0 + q)} · ${plural(n, "source")}`, mixSay(layers.map(([k, arr]) => [k, arr[q]]).filter(x => x[1])))}"/>`).join("");
    const undated = STATE.sources.length - dated.length;
    stream = `<div class="cm-track cm-stream" role="img" aria-label="${dated.length} dated sources by quarter"><svg viewBox="0 0 1000 ${H}" preserveAspectRatio="none">${paths}${cols}</svg></div>`;
    key = `<div class="stream-key">${layers.map(([k]) => `<a class="key" ${to("sources", k)} data-key="${esc(k)}"><i class="sw" style="--c:${chanHue(k)}"></i>${esc(chanName(k))}</a>`).join("")}${undated ? `<span class="meta">${nf(undated)} undated, not shown</span>` : ""}</div>`;
  }

  // One bar each, over the span of the work beneath it, with its dates beside the bar where there is room.
  const newest = (a, b) => b.span[1] - a.span[1] || b.span[0] - a.span[0];
  const beside = (span) => {
    const a = pos(span[0]), b = pos(span[1]);
    return b < 74 ? ["", `left:calc(${b.toFixed(2)}% + 10px)`] : a > 26 ? ["", `right:calc(${(100 - a).toFixed(2)}% + 12px)`] : [" in", `left:calc(${a.toFixed(2)}% + 12px)`];
  };
  let rows = [];
  const line = (link, title, sub, period, span, now) => {
    const at = span ? beside(span) : ["", "left:0"];
    rows.push(`<a class="cm-row cm-line${now ? " now" : ""}" ${link}>
      <span class="cm-name"><b>${esc(title)}</b>${sub ? `<small>${esc(sub)}</small>` : ""}<small class="cm-date">${esc(briefPeriod(period))}</small></span>
      <span class="cm-track">${span ? `<i class="cm-bar" style="${place(span)}"></i>` : ""}<span class="cm-when${at[0]}" style="${at[1]}">${esc(briefPeriod(period))}</span></span></a>`);
  };
  const draw = {
    roles() {
      const drawn = new Set(roles.map(x => x.r.id)), undated = (STATE.roles || []).filter(r => !drawn.has(r.id)).map(r => ({ r, span: null }));
      [...roles.sort(newest), ...undated].forEach(({ r, span }) => {
        const told = topsOf(scopeStories("role", r.id)).length;
        line(to("role", r.id), r.organization || r.title, [r.organization ? r.title : "", told ? storyCount(told) : ""].filter(Boolean).join(" · "), r.period_label, span, r.is_current);
      });
    },
    stories() {
      const spanOf = new Map(eps.map(x => [x.ep.id, x.span])), LANES = 14;
      const lanes = majors.map(ep => {
        const all = [ep, ...kidsOf(ep.id)].map(e => spanOf.get(e.id)).filter(Boolean);
        return all.length ? { ep, span: [Math.min(...all.map(sp => sp[0])), Math.max(...all.map(sp => sp[1]))] } : null;
      }).filter(Boolean).sort(newest);
      lanes.slice(0, LANES).forEach(({ ep, span }) => line(to("story", ep.id), ep.title, "", ep.period_label, span, false));
      if (lanes.length > LANES) rows.push(`<div class="cm-row"><div><a class="link-btn" ${to("stories")}>${lanes.length - LANES} more in Stories</a></div></div>`);
    },
  };
  // One rule for a run of quiet years, and one for each year with room of its own.
  const rules = years.filter((v, i) => v.w === 1 || !i || years[i - 1].w === 1);
  host.innerHTML = `<h3>Timeline</h3><div class="cm-grid"><div class="cm-rules">${rules.map(v => `<i style="left:${pct(v.at)}%"></i>`).join("")}</div>
    <div class="cm-row cm-top" style="--row:1"><div class="cm-side">${key}${views.length > 1 ? `<div class="seg" role="group" aria-label="Show on the timeline"><span class="seg-thumb"></span>${views.map(v =>
      `<button type="button" data-timeline="${v[0]}">${v[1]}</button>`).join("")}</div>` : ""}</div><div class="cm-main">${stream}${axis}</div></div>
    <div class="cm-rows"></div></div>`;
  // Only the rows change with the choice; the sources above them stay as they are.
  const show = (which) => {
    TIMELINE = which;
    rows = [];
    draw[which]?.();
    host.querySelector(".cm-grid").style.setProperty("--n", rows.length + 1);
    host.querySelector(".cm-rows").innerHTML = rows.map((html, i) => html.replace(/class="/, `style="--row:${i + 2}" class="`)).join("");
    host.querySelectorAll("[data-timeline]").forEach(b => {
      b.classList.toggle("active", b.dataset.timeline === which);
      b.setAttribute("aria-pressed", b.dataset.timeline === which);
      b.onclick = () => show(b.dataset.timeline);
    });
    host.querySelectorAll(".seg").forEach(syncSeg);
  };
  show(view);
  // A channel in the key picks its own layer out of the chart.
  host.querySelectorAll("[data-key]").forEach(a => ["pointerenter", "pointerleave", "focus", "blur"].forEach(ev => a.addEventListener(ev, () => {
    const on = ev === "pointerenter" || ev === "focus";
    host.querySelectorAll(".cm-stream path").forEach(p => p.classList.toggle("off", on && p.dataset.ch !== a.dataset.key));
  })));
}

/* What each year was about, newest first; then the themes that run through the stories, side by side. Each one opens
   in Stories, a year with its chapters. */
function drawLenses(host) {
  const count = (kind, id) => { const n = scopeStories(kind, id).length; return n ? storyCount(n) : ""; };
  const placed = new Set(), years = [];
  const eras = careerEras(), chapters = careerChapters();
  eras.forEach(n => {
    const sp = careerSpan(n), own = !sp ? [] : chapters.filter(c => { const m = careerSpan(c); return m && !placed.has(c.id) && m[0] >= sp[0] && m[0] < sp[1]; });
    own.forEach(c => placed.add(c.id));
    years.push({ at: sp ? sp[0] : 0, when: n.period_label, title: n.title, link: ["era", n.id], n: count("era", n.id), own });
  });
  // Chapters outside every era go under the year they began in.
  chapters.filter(c => !placed.has(c.id)).forEach(c => {
    const y = (c.start_date || "").slice(0, 4), same = years.find(v => v.year === y);
    if (same) same.own.push(c); else years.push({ year: y, at: y ? +y * 12 : 0, when: y || "Undated", title: "", link: y ? ["year", y] : null, n: y ? count("year", y) : "", own: [c] });
  });
  // A stretch of time without a title of its own is named by its chapters.
  const yearly = years.sort((a, b) => b.at - a.at).map(v => {
    const link = !v.title && v.own.length === 1 ? ["period", v.own[0].id] : v.link, tag = link ? "a" : "div";
    return `<${tag}${link ? ` ${to(...link)}` : ""} class="yr"><time>${esc(v.when)}</time><b>${esc(v.title || v.own.map(c => c.title).join(" · "))}</b><small>${v.n}</small></${tag}>`;
  }).join("");
  const themes = careerThemes().map(n => `<li><a class="theme" ${to("theme", n.id)}><b>${esc(n.title)}</b>${n.summary_l1 ? `<span>${esc(n.summary_l1)}</span>` : ""}<small>${count("theme", n.id)}</small></a></li>`).join("");

  host.classList.add("lenses");
  host.innerHTML = (yearly ? `<section class="block"><h3>Year by year</h3>${yearly}</section>` : "")
    + (themes ? `<section class="block"><div class="block-head"><h3>Themes</h3><div class="strip-go"><button type="button" class="icon-btn" data-strip="-1" aria-label="Earlier themes">${ICON.prev}</button><button type="button" class="icon-btn" data-strip="1" aria-label="More themes">${ICON.next}</button></div></div>
      <ul class="strip">${themes}</ul></section>` : "");
  const strip = host.querySelector(".strip");
  if (!strip) return;
  const [prev, next] = host.querySelectorAll("[data-strip]");
  const sync = () => {
    const end = strip.scrollWidth - strip.clientWidth;
    prev.parentElement.hidden = end < 2;
    prev.disabled = strip.scrollLeft < 2;
    next.disabled = strip.scrollLeft > end - 2;
    strip.classList.toggle("more-left", !prev.disabled);
    strip.classList.toggle("more-right", !next.disabled);
  };
  strip.addEventListener("scroll", sync, { passive: true });
  // A theme reached with the keyboard comes fully into view.
  strip.addEventListener("focusin", (e) => { if (e.target.matches(":focus-visible")) e.target.parentElement.scrollIntoView({ block: "nearest", inline: "center" }); });
  onWidth(host, sync);
  [prev, next].forEach(b => {
    b.onclick = () => strip.scrollBy({ left: +b.dataset.strip * Math.max(1, Math.floor(strip.clientWidth / strip.firstElementChild.offsetWidth)) * strip.firstElementChild.offsetWidth, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
  });
}

// Other ways the same material has been told: per story, and for the career as a whole.
function tellingHTML(n) {
  return `<details class="thread-more telling"><summary>${esc([n.audience, cleanSnippet(n.title, 120)].filter(Boolean).join(" · "))}</summary>
    ${n.summary_l1 ? `<p>${esc(n.summary_l1)}</p>` : ""}
    ${n.points.length ? `<ul>${n.points.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
    ${n.approach_l1 ? `<p>${esc(n.approach_l1)}</p>` : ""}
    ${n.questions.length ? `<p class="meta">Open: ${esc(n.questions.join(" · "))}</p>` : ""}</details>`;
}
function drawArcs(host) {
  const items = [...careerOf("arc"), ...careerOf("telling").filter(n => !n.episode_ids.length)];
  if (!items.length) { host.innerHTML = ""; return; }
  const groups = [...new Set(items.map(n => n.audience || "Other"))];
  const wasOpen = !!host.querySelector("details[open]");
  host.classList.add("arcs");
  host.innerHTML = `<details class="fold"${wasOpen ? " open" : ""}><summary>Other ways to tell it <span>${items.length}</span></summary><div class="fold-body">${groups.map(g => `
    <div class="arc-group"><h4 class="part-h">${esc(g)}</h4>${items.filter(n => (n.audience || "Other") === g).map(n => `
      <div class="arc"><strong>${esc(n.title)}</strong>${n.period_label ? `<span class="meta">${esc(n.period_label)}</span>` : ""}
        ${n.summary_l1 ? `<p>${esc(n.summary_l1)}</p>` : ""}${n.points.map(x => `<p>${esc(x)}</p>`).join("")}</div>`).join("")}</div>`).join("")}</div></details>`;
}

/* ===== STORIES: THE LIST =====
   Major stories in rank order. Sub-stories are listed on their story's page, and join this list while one of them is
   open; a filter shows every match. A story opened from a role, theme, skill or stretch of time keeps the list to the
   stories beside it there, in the order they happened.
     open   the story on the page      scope  { kind, id } the list is narrowed to
     flag   (story) => { text, bad }, a short state the app wants beside a story's dates */
const topsOf = (eps) => { const ids = new Set(eps.map(e => e.id)); return eps.filter(e => !ids.has(e.parent_episode_id)); };
// "2022–2026": enough to place a story in a list; its own page has the full dates.
function yearsOf(ep) {
  const sp = careerSpan(ep);
  return sp ? [...new Set([Math.floor(sp[0] / 12), Math.floor((sp[1] - 1) / 12)])].join("–") : ep.period_label ? shortPeriod(ep.period_label) : "";
}
export function drawStoryList(host, { open = "", scope = null, flag } = {}) {
  if (!host.querySelector(".story-items")) {
    host.classList.add("story-list");
    host.innerHTML = `<div class="pane-tools"><div class="search-field">${ICON.lens}<input type="search" placeholder="Filter" aria-label="Filter stories"></div></div>
      <div class="story-scope"></div><div class="story-items scroll" data-group="major"></div>`;
  }
  const field = host.querySelector("input"), eps = STATE.episodes, byId = new Map(eps.map(e => [e.id, e]));
  let wait = null;
  field.oninput = () => { clearTimeout(wait); wait = setTimeout(() => drawStoryList(host, { open, scope, flag }), 90); };
  host.querySelector(".pane-tools").classList.toggle("hidden", eps.length < 6);
  const rankOf = new Map((STATE.ranking?.stories || []).map(x => [x.id, x]));
  const byRank = (a, b) => (rankOf.get(a.id)?.rank ?? 999) - (rankOf.get(b.id)?.rank ?? 999);

  const label = scopeLabel(scope), inScope = label ? new Set(scopeStories(scope.kind, scope.id).map(ep => ep.id)) : null;
  const words = eps.length < 6 ? [] : field.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const list = eps.filter(ep => {
    if (inScope && !inScope.has(ep.id)) return false;
    if (!words.length) return true;
    const hay = [ep.title, ep.summary_l1, ep.outcome_l1, byId.get(ep.parent_episode_id)?.title, ...(ep.tags || [])].join(" ").toLowerCase();
    return words.every(w => hay.includes(w));
  });
  host.querySelector(".story-scope").innerHTML = label ? `<div class="index-clear">
      <a class="index-scope" ${to(scope.kind, scope.id)}><i>${label[0]}</i>${esc(label[1])}</a>
      <button class="link-btn" ${act("clear-scope")}>All stories</button></div>` : "";

  const item = (ep, sub) => {
    const active = ep.id === open, state = flag?.(ep);
    return `
    <a class="index-item ${sub ? "sub-item" : ""} ${active ? "active" : ""}" ${to("story", ep.id)}${active ? ' aria-current="true"' : ""}>
      <span class="index-title">${esc(ep.title)}</span>
      <span class="index-sub">${esc(yearsOf(ep))}${state ? `<span class="flagged${state.bad ? " bad" : ""}">${esc(state.text)}</span>` : ""}</span>
    </a>`;
  };
  const none = (text) => `<p class="index-none">${text}</p>`;
  // Whoever is reading down the list with the keyboard keeps their place in it.
  const show = (html) => {
    const items = host.querySelector(".story-items"), held = host.getRootNode().activeElement, id = items.contains(held) ? held.dataset.id : null;
    items.innerHTML = html;
    if (id) [...items.querySelectorAll("a")].find(a => a.dataset.id === id)?.focus({ preventScroll: true });
  };
  if (inScope) return show([...list].sort(byStart).map(ep => item(ep, false)).join("") || none(words.length ? "No matching stories" : "No stories here yet"));
  const family = byId.get(open)?.parent_episode_id || "", kept = new Set(list.map(e => e.id));
  show(eps.filter(ep => !ep.parent_episode_id || !byId.has(ep.parent_episode_id)).sort(byRank).map(m => {
    const kids = list.filter(ep => ep.parent_episode_id === m.id).sort(byRank);
    if (!kept.has(m.id) && !kids.length) return "";
    return item(m, false) + (words.length || m.id === family ? kids : []).map(k => item(k, true)).join("");
  }).join("") || none(words.length ? "No matching stories" : "No stories yet"));
}

/* ===== STORIES: WHAT IS OPEN BESIDE THE LIST =====
   `folds` are the app's own closing sections for a story, each [key, title, count, html]. */
export function drawSheet(host, kind, id, { folds = [] } = {}) {
  let sheet = host.querySelector(":scope > slot > .sheet");
  if (!sheet) {   // the first time, or after the app used this place for something else
    host.innerHTML = '<slot name="sheet"><div class="sheet"></div></slot>';
    sheet = host.firstElementChild.firstElementChild;
  }
  if (kind === "story") drawStory(sheet, id, folds);
  else if (kind === "role") drawRole(sheet, id);
  else drawThread(sheet, kind, id);
  if (kind !== "story") delete sheet.dataset.story;
  fitLong(host);
}

/* ===== STORIES: ONE STORY, THE RESULT FIRST ===== */
// Figures carry a result, so they are set apart from the sentence around them. Years, quarters and days are not figures.
const FIGURE = /((?<![\p{L}\d.,-])(?<!(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\p{L}*\.?\s)(?:[$£€]\s?)?\d+(?:,\d{3})*(?:\.\d+)?(?:\s?%|[xkKmMbB]\b|\+)?(?![\d-]))/u;
function figures(text) {
  return String(text || "").split(FIGURE).map((bit, i) => i % 2 && !/^(19|20)\d\d$/.test(bit) ? `<b>${esc(bit)}</b>` : esc(bit)).join("");
}
const part = (title, body, n = null) => `<section class="part"><h4>${title}${n != null ? ` <span>${n}</span>` : ""}</h4>${body}</section>`;
const para = (text) => String(text || "").split(/\n{2,}/).filter(x => x.trim()).map(x => `<p>${esc(x)}</p>`).join("");
const plainList = (items) => `<ul class="plain">${items.map(x => `<li>${esc(x)}</li>`).join("")}</ul>`;
const numbered = (items) => `<ol class="decisions-list">${items.map(d => `<li>${esc(d)}</li>`).join("")}</ol>`;
const foldHTML = (key, title, n, body) => `<details class="fold" data-fold="${key}"><summary>${title} <span>${n}</span></summary><div class="fold-body">${body}</div></details>`;
const sheetHead = (meta, title, actions = "") => `<div class="sheet-head"><div><div class="sheet-meta">${esc(meta.filter(Boolean).join(" · "))}</div><h3 tabindex="-1">${esc(title)}</h3></div>${actions}</div>`;
const step = (ep, text = "", kids = kidsOf(ep.id).length) => `<li><a class="thread-step" ${to("story", ep.id)}>
    <span class="thread-when">${esc(briefPeriod(ep.period_label))}</span>
    <span class="thread-what"><strong>${esc(ep.title)}</strong>${text || kids ? `<span>${text ? esc(cleanSnippet(text, 200)) : plural(kids, "sub-story", "sub-stories")}</span>` : ""}</span>
  </a></li>`;
const steps = (eps) => eps.length ? `<ol class="thread-list">${eps.map(ep => step(ep)).join("")}</ol>` : "";
const skillChip = (name) => `<a class="chip" ${to("skill", name)}>${esc(name)}</a>`;

function storyMeta(ep) {
  const role = (STATE.roles || []).find(r => r.id === ep.role_id), named = [ep.role_title, ep.organization].filter(Boolean).join(", ");
  return [role ? `<a ${to("role", role.id)}>${esc([role.title, role.organization].filter(Boolean).join(", "))}</a>` : esc(named),
    ep.period_label ? esc(shortPeriod(ep.period_label)) : "", ep.status && ep.status !== "shipped" ? esc(ep.status[0].toUpperCase() + ep.status.slice(1)) : ""].filter(Boolean).join(" · ");
}

function drawStory(host, id, own) {
  const ep = storyById(id);
  if (!ep) { host.innerHTML = ""; return; }
  const parent = ep.parent_episode_id ? storyById(ep.parent_episode_id) : null, kids = kidsOf(ep.id);
  const signals = careerOf("signal").filter(n => n.episode_ids.includes(ep.id));
  const tellings = careerOf("telling").filter(n => n.episode_ids.includes(ep.id));
  const skills = [...new Set((ep.capabilities || []).map(c => typeof c === "string" ? c : c?.name).filter(Boolean))];
  const known = new Map(careerSkills().map(s => [s.name.toLowerCase(), s.name]));

  const folds = [ep.shared_credit_l1 ? foldHTML("credit", "Shared credit", "", para(ep.shared_credit_l1)) : "",
    (ep.limits || []).length ? foldHTML("limits", "Limits", ep.limits.length, plainList(ep.limits)) : "",
    (ep.questions || []).length ? foldHTML("questions", "Open questions", ep.questions.length, plainList(ep.questions)) : "",
    ...own.map(f => foldHTML(...f)),
    tellings.length ? foldHTML("tellings", "Other tellings", tellings.length, tellings.map(tellingHTML).join("")) : ""].join("");

  // Folds stay open across a save, so a change does not close the list it was made in.
  const wasOpen = host.dataset.story === ep.id ? [...host.querySelectorAll(".fold[open]")].map(d => d.dataset.fold) : [];
  host.innerHTML = `
    ${parent ? `<a class="relay-parent-btn" ${to("story", parent.id)}><span aria-hidden="true">↑</span>${esc(parent.title)}</a>` : ""}
    <div class="sheet-head"><div><div class="sheet-meta">${storyMeta(ep)}</div><h3 tabindex="-1">${esc(ep.title)}</h3></div>${tools([["edit-story", "Edit"]], [["remove-story", "Remove story"]], ep.id)}</div>
    ${ep.outcome_l1 || signals.length ? part("Result", `${ep.outcome_l1 ? `<p class="story-outcome">${figures(ep.outcome_l1)}</p>` : ""}${
      signals.map(n => `<p class="lead-with"><b>Lead with ${esc(n.title)}</b>${n.summary_l1 ? ` ${esc(n.summary_l1)}` : ""}</p>`).join("")}`) : ""}
    ${ep.summary_l1 ? part("What happened", longText(ep.summary_l1)) : ""}
    ${ep.context_l1 ? part("Context", longText(ep.context_l1)) : ""}
    ${ep.contribution_l1 ? part("My part", longText(ep.contribution_l1)) : ""}
    ${(ep.decisions || []).length ? part("Key decisions", numbered(ep.decisions)) : ""}
    ${kids.length ? part("Supporting sub-stories &amp; tasks", `${steps(kids)}${CAN.has("add-part") ? `
      <button class="link-btn add-part" ${act("add-part", ep.id)}>${ICON.plus}Add a sub-story</button>` : ""}`, kids.length) : ""}
    ${skills.length ? part("Skills", `<div class="chips">${skills.map(s => skillChip(known.get(s.trim().toLowerCase()) || s)).join("")}</div>`) : ""}
    ${folds ? `<div class="folds">${folds}</div>` : ""}`;
  host.dataset.story = ep.id;
  wasOpen.forEach(k => { const d = host.querySelector(`.fold[data-fold="${k}"]`); if (d) d.open = true; });
}

/* ===== STORIES: A ROLE, OR WHAT TIES SEVERAL STORIES TOGETHER ===== */
function drawRole(host, id) {
  const r = (STATE.roles || []).find(x => x.id === id);
  if (!r) { host.innerHTML = ""; return; }
  const told = scopeStories("role", r.id), tops = topsOf(told).sort(byStart), stats = r.portfolio_stats || [];
  host.innerHTML = `
    ${sheetHead(["Role", r.title ? r.organization : "", r.period_label ? shortPeriod(r.period_label) : "", tops.length ? storyCount(tops.length) : ""], r.title || r.organization,
      tools([["edit-role", "Edit"]], [["story-in-role", "New story in this role"], ["remove-role", "Remove role"]], r.id))}
    ${r.summary_l1 ? `<p class="story-lead">${esc(r.summary_l1)}</p>` : ""}
    ${stats.length ? part("Scale", `<ul class="plain">${stats.map(s => `<li>${figures(s)}</li>`).join("")}</ul>`) : ""}
    ${r.scope_l2 ? part("Confidential-safe wording", para(r.scope_l2)) : ""}
    ${tops.length ? part("Stories", steps(tops)) : ""}`;
}

function drawThread(host, kind, id) {
  const epsById = new Map(STATE.episodes.map(e => [e.id, e]));
  host.innerHTML = "";
  const chapterBody = (n) => {
    const points = n.points.filter(x => x !== n.summary_l1), eps = n.episode_ids.map(e => epsById.get(e)).filter(Boolean);
    return `
      ${n.summary_l1 ? `<p>${esc(n.summary_l1)}</p>` : ""}
      ${points.length ? plainList(points) : ""}
      ${(n.tension_l1 || n.approach_l1) ? `<div class="callout-strip">
        ${n.tension_l1 ? `<div><strong>Tension</strong>${esc(n.tension_l1)}</div>` : ""}
        ${n.approach_l1 ? `<div><strong>Approach</strong>${esc(n.approach_l1)}</div>` : ""}</div>` : ""}
      ${n.questions.length ? `<details class="thread-more"><summary>Open questions (${n.questions.length})</summary><ul>${n.questions.map(q => `<li>${esc(q)}</li>`).join("")}</ul></details>` : ""}
      ${eps.length ? `<div class="thread-links">${eps.map(ep => `<a class="pill clickable" ${to("story", ep.id)}>${esc(ep.title)}</a>`).join("")}</div>` : ""}`;
  };
  const quoted = (title, items) => items.length ? `<div class="folds"><details class="fold"><summary>${title} <span>${items.length}</span></summary><div class="fold-body"><ul class="plain">${items.map(x =>
    `<li><strong>${esc(x.ep.title)}:</strong> ${esc(x.text)}</li>`).join("")}</ul></div></details></div>` : "";

  if (kind === "theme") {
    const t = careerThemes().find(x => x.id === id);
    if (!t) return;
    const eps = t.episode_ids.map(e => epsById.get(e)).filter(Boolean).sort(byStart), names = new Set(eps.map(ep => ep.id));
    const yrs = eps.flatMap(ep => { const sp = careerSpan(ep); return sp ? [Math.floor(sp[0] / 12), Math.floor((sp[1] - 1) / 12)] : []; });
    const range = yrs.length ? [...new Set([Math.min(...yrs), Math.max(...yrs)])].join("–") : "";
    const skills = careerSkills().filter(sk => sk.uses.some(u => names.has(u.ep.id)));
    const sources = new Set(eps.flatMap(ep => ep.source_refs || []));
    host.innerHTML = `${sheetHead(["Theme", range, storyCount(eps.length), sources.size ? plural(sources.size, "source") : ""], t.title)}
      ${t.summary_l1 ? `<p class="story-lead">${esc(t.summary_l1)}</p>` : ""}
      ${eps.length ? part("Stories", steps(eps)) : ""}
      ${skills.length ? part("Skills", `<div class="chips">${skills.map(sk => skillChip(sk.name)).join("")}</div>`) : ""}
      ${quoted("Key decisions", eps.flatMap(ep => (ep.decisions || []).map(text => ({ ep, text }))))}`;
    return;
  }
  if (kind === "skill") {
    const sk = careerSkills().find(x => x.name === id);
    if (!sk) return;
    const uses = [...sk.uses].sort((a, b) => byStart(a.ep, b.ep));
    host.innerHTML = `${sheetHead(["Skill", storyCount(uses.length)], sk.name)}
      <ol class="thread-list">${uses.map(u => step(u.ep, u.cap.application || u.ep.outcome_l1)).join("")}</ol>
      ${quoted("Help and limits", uses.flatMap(u => [u.cap.assistance, ...(u.cap.limits || [])].filter(Boolean).map(text => ({ ep: u.ep, text }))))}`;
    return;
  }
  if (kind === "period") {
    const n = careerChapters().find(x => x.id === id);
    if (n) host.innerHTML = `${sheetHead(["Chapter", n.period_label], n.title)}<section class="chapter">${chapterBody(n)}</section>`;
    return;
  }
  // A year or an era: what it was about, its chapters in order, then the stories that ran through it.
  const era = kind === "era" ? careerEras().find(x => x.id === id) : null;
  const span = era ? careerSpan(era) : [id * 12, (+id + 1) * 12];
  const within = (sp) => !!sp && !!span && sp[0] < span[1] && sp[1] > span[0];
  const leads = era ? [era] : careerEras().filter(n => within(careerSpan(n)));
  const chapters = careerChapters().filter(n => within(careerSpan(n)));
  const eps = STATE.episodes.filter(ep => within(careerSpan(ep))).sort(byStart);
  const roles = (STATE.roles || []).filter(r => within(careerSpan(r)));
  const srcs = span ? STATE.sources.filter(s => { const m = srcMonth(s.event_date); return m != null && m >= span[0] && m < span[1]; }).length : 0;
  host.innerHTML = `${sheetHead([era ? eraWord(era) : "Year", era?.period_label, storyCount(eps.length), srcs ? plural(srcs, "source") : ""], era ? era.title : String(id))}
    ${leads.map(n => `${era ? "" : `<h4 class="part-h">${esc(n.title)}</h4>`}${n.summary_l1 ? `<p class="story-lead">${esc(n.summary_l1)}</p>` : ""}${n.points.length ? plainList(n.points) : ""}`).join("")}
    ${roles.length ? part("Roles", `<div class="chips">${roles.map(r => `<a class="chip" ${to("role", r.id)}>${esc([r.title, r.organization].filter(Boolean).join(", "))}</a>`).join("")}</div>`) : ""}
    ${chapters.length ? part("Chapters", `<div class="chapters">${chapters.map(n => `<details class="fold"><summary><small>${esc(n.period_label)}</small>${esc(n.title)}</summary><div class="fold-body chapter">${chapterBody(n)}</div></details>`).join("")}</div>`) : ""}
    ${eps.length ? part("Stories", steps(topsOf(eps))) : ""}
    ${!chapters.length && !eps.length && !leads.length ? '<p class="meta">Nothing here yet</p>' : ""}`;
}
