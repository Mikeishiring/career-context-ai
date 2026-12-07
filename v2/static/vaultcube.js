/* Home as a glass cube. vault3d.js loads this unless the page asks for the older safe with ?vault=safe.
   One story sits at the centre as a lit core. Each side of the cube is a different glass showing that story at one
   level: Sources (smoked), Private (clear), Confidential-safe (frosted), Public (opal). Turning the cube changes the
   level: click it, drag it, or use the picker. Each work channel is a tile on the floor, cabled into one corner of the plinth; light runs down the cable,
   across the plinth and up into the core. The text is real HTML laid onto each pane; three.js draws the rest.
   Reads window.VAULT (state, data, icons, still, render) and registers itself as VAULT.three. The page's own click
   handling still runs the product actions (data-vedit, data-vfix, data-vdraft, data-vgo). */
const V = window.VAULT, host = document.getElementById("vault");

const FACES = [
  { k: "src", name: "Sources", who: "", css: "#ff9d5c" },
  { k: "l1", name: "Private", who: "Only you", css: "#ffc46e" },
  { k: "l2", name: "Confidential-safe", who: "Hiring managers and their AI", css: "#86e2bd" },
  { k: "l3", name: "Public", who: "Anyone", css: "#f3f0e4" },
];
const WORD = { ready: "ready", missing: "not written", blocked: "has blocked terms", stale: "needs update" };
const svg = (d) => `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
const ICON = {
  src: svg('<path d="M2.5 5 8 2.5 13.5 5 8 7.5z"/><path d="M2.5 8 8 10.5 13.5 8M2.5 11 8 13.5 13.5 11"/>'),
  l1: svg('<rect x="3" y="7" width="10" height="7" rx="2"/><path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2"/>'),
  l2: svg('<rect x="2.5" y="2.5" width="11" height="11" rx="2.5"/><path d="M5 8.5 8.5 5M7.5 11 11 7.5"/>'),
  l3: svg('<circle cx="8" cy="8" r="5.5"/><path d="M2.5 8h11M8 2.5c2 2 2 9 0 11M8 2.5c-2 2-2 9 0 11"/>'),
};

/* Nested under #vault.cube so these rules outrank the page's own rules for buttons and focus inside #vault */
const CSS = `
#vault.cube { position: relative; padding: 0; overflow: hidden; height: clamp(580px, 58vw, 680px); aspect-ratio: auto; border-radius: var(--r-stage, 14px); background: #060a08;
@media (max-width: 640px) { height: 620px; }
> :not(.vc) { display: none !important; }
.vc { position: absolute; inset: 0; border-radius: inherit; color: #f6f0e2; cursor: grab; touch-action: pan-y; -webkit-user-select: none; user-select: none; -webkit-tap-highlight-color: transparent; font-family: var(--sans, system-ui, sans-serif); }
.vc.drag { cursor: grabbing; }
.vc.drag :is(.vc-face, .vc-app) { pointer-events: none; }
.vc > canvas { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
:where(.vc button) { font: inherit; color: inherit; cursor: pointer; }
.vc::after { content: ""; position: absolute; inset: 0; border-radius: inherit; box-shadow: inset 0 0 0 1px rgba(255,255,255,.07); pointer-events: none; }
.vc :focus-visible { outline: 2px solid #ffd58a; outline-offset: 3px; }
.vc-stop:focus-visible, .vc-key:focus-visible, .vc-pause:focus-visible { border-radius: 999px; }

/* A side of the cube. Its top strip names the level, the clear band under it shows the core, the plate carries the text. */
.vc-face { position: absolute; left: 0; top: 0; width: var(--f); height: var(--f); box-sizing: border-box; transform-origin: 0 0; will-change: transform, opacity; visibility: hidden;
  display: grid; grid-template-rows: auto calc(var(--f) * .245) minmax(0, 1fr); padding: calc(var(--f) * .055) calc(var(--f) * .07) calc(var(--f) * .06);
  font-size: clamp(12.5px, calc(var(--f) / 27), 16px); line-height: 1.5; --ink: #f6f0e2; --mute: rgba(246,240,226,.72); color: var(--ink); }
.vc-face::before { content: ""; position: absolute; inset: 2.6%; border-radius: 5px; pointer-events: none;
  background: linear-gradient(transparent calc(40% - 1px), var(--seam, rgba(255,255,255,.3)) calc(40% - 1px), var(--seam, rgba(255,255,255,.3)) 40%, transparent 40%),
    linear-gradient(var(--head) 0, transparent 17%, transparent 40%, var(--plate) 40%); }
.vc-face::after { content: ""; position: absolute; inset: 2.6%; border-radius: 5px; pointer-events: none; box-shadow: inset 0 0 0 1px rgba(255,255,255,.07), inset 0 1px 0 rgba(255,255,255,.2); }
.vc-face > * { position: relative; }
.vc-face.src { --head: rgba(20,11,4,.78); --plate: rgba(20,11,4,.86); --seam: rgba(255,196,140,.22); }
.vc-face.l1 { --head: rgba(4,10,8,.78); --plate: rgba(4,10,8,.82); --seam: rgba(255,220,160,.22); }
.vc-face.l2 { --head: rgba(4,10,8,.7); --plate: rgba(229,243,236,.92); --seam: rgba(255,255,255,.85); }
.vc-face.l2 .vc-body { --ink: #14271f; --mute: #40564b; color: var(--ink); }
.vc-face.l3 { --head: rgba(255,253,247,.92); --plate: rgba(255,253,247,.95); --ink: #1b221e; --mute: #5c635d; }
.vc-face.l3::before { background: radial-gradient(34% 20% at 50% 30%, rgba(255,214,150,.9), rgba(255,236,200,.5) 55%, transparent), rgba(255,253,247,.93); }

.vc-head { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; column-gap: .55em; align-items: start; }
.vc-head svg { width: 1.15em; height: 1.15em; margin-top: .2em; opacity: .9; }
.vc-head b { display: block; font-family: var(--serif, Georgia, serif); font-size: 1.16em; line-height: 1.3; letter-spacing: -.01em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.vc-head small { display: block; font-size: .8em; color: var(--mute); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.vc-head small em { font-style: normal; font-weight: 650; color: #ffb454; }
.vc-head small em.bad { color: #ff8f80; }
.vc-face.l3 .vc-head small em { color: #8a4b10; }
.vc-face.l3 .vc-head small em.bad { color: #a93226; }
.vc-key { border: 1px solid rgba(255,255,255,.3); background: rgba(255,255,255,.08); border-radius: 999px; padding: .2em .85em; font-size: .86em; font-weight: 620; white-space: nowrap;
  transition: background 140ms, border-color 140ms, transform 120ms cubic-bezier(.16,1,.3,1); }
.vc-key:hover { background: rgba(255,255,255,.18); border-color: rgba(255,255,255,.55); }
.vc-key:active { transform: scale(.97); }
.vc-body .vc-key, .vc-face.l3 .vc-key { border-color: color-mix(in srgb, var(--ink) 30%, transparent); background: color-mix(in srgb, var(--ink) 7%, transparent); }
.vc-body .vc-key:hover, .vc-face.l3 .vc-key:hover { background: color-mix(in srgb, var(--ink) 15%, transparent); border-color: color-mix(in srgb, var(--ink) 55%, transparent); }
.vc-key.go, .vc-body .vc-key.go { background: #f2b65a; border-color: #f2b65a; color: #1a1206; }
.vc-key.go:hover, .vc-body .vc-key.go:hover { background: #ffca7a; border-color: #ffca7a; }

.vc-body { grid-row: 3; min-height: 0; overflow: hidden; display: flex; flex-direction: column; padding-top: .9em; }
.vc-body h3 { margin: 0 0 .3em; font-family: var(--serif, Georgia, serif); font-size: 1.24em; line-height: 1.24; letter-spacing: -.018em; font-weight: 700; color: inherit;
  display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; text-wrap: balance; }
.vc-body p { margin: 0; font-size: .95em; color: inherit; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 5; overflow: hidden; }
.vc-body p.vc-none { color: var(--mute); }
.vc-acts { margin-top: auto; padding-top: .55em; display: flex; flex-wrap: wrap; gap: .4em .7em; align-items: center; font-size: .9em; }
.vc-acts small { color: var(--mute); }
.vc-term { color: #ffe3b0; border-bottom: 1.5px solid rgba(255,196,110,.85); }
.vc-frost { display: inline; white-space: nowrap; border: 0; border-radius: 3px; padding: 0 .16em; margin: 0 -.04em; font: inherit; line-height: inherit; color: #14271f;
  background: rgba(255,255,255,.78); box-shadow: inset 0 -1.5px 0 rgba(20,39,31,.3); transition: background 140ms, color 140ms, box-shadow 140ms; }
.vc-frost:hover { background: #fff; box-shadow: inset 0 -2px 0 rgba(20,39,31,.55); }
.vc-frost[aria-pressed="true"] { background: #24160a; color: #ffe3b0; box-shadow: none; }
.vc-face.l3 .vc-frost { background: rgba(20,39,31,.07); }
.vc-face.l3 .vc-frost:hover { background: rgba(20,39,31,.12); }
.vc-crack { background: #fbe4e1; color: #a93226; border-radius: 3px; padding: 0 .16em; font-weight: 650; box-shadow: inset 0 -1.5px 0 rgba(169,50,38,.5); }
.vc-src { list-style: none; margin: 0; padding: 0; }
.vc-src li { border-bottom: 1px solid rgba(255,255,255,.12); }
.vc-src li:last-child { border-bottom: 0; }
.vc-srow { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: .65em; align-items: center; width: 100%; padding: .36em .35em; border: 0; border-radius: 6px; background: none; text-align: left; font-size: .95em;
  transition: background 140ms, opacity 160ms; }
.vc-srow:hover, .vc-srow.on { background: rgba(255,255,255,.11); }
.vc.dim .vc-srow:not(.on) { opacity: .45; }
.vc-srow span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.vc-srow i { width: 1.6em; height: 1.6em; display: grid; place-items: center; border-radius: .42em; background: #f4efe4; color: #181a1b; }
.vc-srow i svg { width: 1.05em; height: 1.05em; display: block; }
.vc-face.fresh .vc-body { animation: vc-ink 380ms cubic-bezier(.16,1,.3,1) both; }

/* The level picker under the cube */
.vc-turn { position: absolute; left: var(--tx, 50%); top: var(--ty, 80%); transform: translateX(-50%); display: flex; gap: .2rem; padding: .26rem; border-radius: 999px; cursor: default;
  background: rgba(8,14,12,.6); box-shadow: inset 0 0 0 1px rgba(255,255,255,.1); max-width: calc(100% - 16px); opacity: var(--rise, 1); }
.vc-stop { border: 0; background: none; border-radius: 999px; padding: .42rem .95rem; font-size: .92rem; font-weight: 620; color: rgba(246,240,226,.78); white-space: nowrap;
  transition: color 140ms, background 180ms, transform 120ms cubic-bezier(.16,1,.3,1); }
.vc-stop:hover, .vc-stop.peek { color: #fff; background: rgba(255,255,255,.12); }
.vc-stop:active { transform: scale(.97); }
.vc-stop[aria-checked="true"], .vc-stop[aria-checked="true"]:hover { background: var(--c); color: #16110a; }
.vc-dot { display: inline-block; width: .44em; height: .44em; border-radius: 50%; margin-left: .5em; vertical-align: .14em; background: #ffb454; }
.vc-dot.blocked { background: #ff6b5c; }
.vc-dot.missing { background: none; box-shadow: inset 0 0 0 1.5px currentColor; opacity: .75; }
.vc-stop[aria-checked="true"] .vc-dot { background: #7a3a10; }
.vc-stop[aria-checked="true"] .vc-dot.blocked { background: #a93226; }
.vc-stop[aria-checked="true"] .vc-dot.missing { background: none; }
.vc.wide .vc-turn { flex-direction: column; align-items: stretch; gap: .15rem; border-radius: 18px; transform: none; }
.vc.wide .vc-stop { display: flex; align-items: center; justify-content: space-between; gap: .8rem; padding: .5rem .95rem; text-align: left; }
.vc.narrow .vc-turn { display: grid; grid-template-columns: 1fr 1fr; border-radius: 20px; width: min(310px, calc(100% - 24px)); }
.vc.narrow .vc-stop { padding: .5rem .6rem; font-size: .86rem; min-height: 44px; }

/* Channels. Each tile in the scene has a button laid over it; with room, its name sits beside it */
.vc-apps { opacity: var(--rise, 1); }
.vc-app { position: absolute; padding: 0; border: 0; background: none; border-radius: 22%; }
.vc-app::before { content: ""; position: absolute; inset: -6px; }
.vc-app > span { position: absolute; right: calc(100% + var(--gap, 12px)); top: 50%; transform: translateY(-50%); text-align: right; white-space: nowrap; line-height: 1.25; }
.vc-app b { display: block; font-size: .84rem; font-weight: 620; color: rgba(246,240,226,.72); transition: color 160ms; }
.vc-app small { position: absolute; right: 0; top: 100%; font-size: .74rem; color: rgba(246,240,226,.76); opacity: 0; transition: opacity 160ms; }
.vc-app.on b { color: #fff; }
.vc-app.on small { opacity: 1; }
.vc-app.none b { color: rgba(246,240,226,.56); }
.vc.dim .vc-app:not(.on) b { color: rgba(246,240,226,.5); }
.vc:not(.wide) .vc-app > span { right: auto; left: 50%; top: auto; bottom: calc(100% + 8px); transform: translateX(-50%); text-align: center; padding: .32rem .6rem .36rem; border-radius: 9px;
  background: rgba(8,14,12,.92); box-shadow: inset 0 0 0 1px rgba(255,255,255,.14); opacity: 0; pointer-events: none; transition: opacity 140ms; z-index: 3; }
.vc:not(.wide) .vc-app.on > span { opacity: 1; }
.vc:not(.wide) .vc-app b { color: #fff; }
.vc:not(.wide) .vc-app small { position: static; display: block; opacity: 1; }
.vc:not(.wide) .vc-app.l > span { left: 0; transform: none; text-align: left; }
.vc:not(.wide) .vc-app.r > span { left: auto; right: 0; transform: none; text-align: right; }
/* The scene keeps moving, so it can be stopped */
.vc-pause { position: absolute; right: 12px; top: 12px; width: 34px; height: 34px; display: grid; place-items: center; padding: 0; border: 0; border-radius: 50%; background: rgba(8,14,12,.5); color: rgba(246,240,226,.74);
  box-shadow: inset 0 0 0 1px rgba(255,255,255,.1); opacity: var(--rise, 1); transition: color 140ms, background 140ms, transform 120ms cubic-bezier(.16,1,.3,1); }
.vc-pause:hover { color: #fff; background: rgba(255,255,255,.14); }
.vc-pause:active { transform: scale(.94); }
.vc-pause svg { width: 14px; height: 14px; display: block; }
.vc.narrow .vc-pause { width: 44px; height: 44px; left: 6px; right: auto; top: 6px; }
@media (prefers-reduced-motion: reduce) { .vc-face.fresh .vc-body { animation: none; } .vc-stop, .vc-key, .vc-srow, .vc-pause, .vc-app b, .vc-app small, .vc-app > span { transition: none; } }
}
@keyframes vc-ink { from { opacity: 0; transform: translateY(5px); filter: blur(4px); } }
`;

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const lit = (t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const smooth = (a, b, x) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };

/* Map a square of side f onto four screen points (top-left, top-right, bottom-left, bottom-right) */
function onto(f, q) {
  const adj = (m) => [m[4] * m[8] - m[5] * m[7], m[2] * m[7] - m[1] * m[8], m[1] * m[5] - m[2] * m[4], m[5] * m[6] - m[3] * m[8], m[0] * m[8] - m[2] * m[6], m[2] * m[3] - m[0] * m[5], m[3] * m[7] - m[4] * m[6], m[1] * m[6] - m[0] * m[7], m[0] * m[4] - m[1] * m[3]];
  const mul = (a, b) => { const c = Array(9); for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) c[3 * i + j] = a[3 * i] * b[j] + a[3 * i + 1] * b[3 + j] + a[3 * i + 2] * b[6 + j]; return c; };
  const basis = (p) => { const m = [p[0][0], p[1][0], p[2][0], p[0][1], p[1][1], p[2][1], 1, 1, 1], a = adj(m), x = p[3][0], y = p[3][1];
    return mul(m, [a[0] * x + a[1] * y + a[2], 0, 0, 0, a[3] * x + a[4] * y + a[5], 0, 0, 0, a[6] * x + a[7] * y + a[8]]); };
  const t = mul(basis(q), adj(basis([[0, 0], [f, 0], [0, f], [f, f]]))).map((x, _, all) => x / all[8]);
  return `matrix3d(${t[0]},${t[3]},0,${t[6]},${t[1]},${t[4]},0,${t[7]},0,0,1,0,${t[2]},${t[5]},0,1)`;
}

if (V && host) boot();

async function boot() {
  let THREE, Rounded, FX = null;
  try { THREE = await import("three"); ({ RoundedBoxGeometry: Rounded } = await import("three/addons/geometries/RoundedBoxGeometry.js")); }
  catch (err) { console.info("3D scene unavailable; showing the drawn version.", err); return; }
  try { FX = Object.assign({}, ...await Promise.all(["EffectComposer", "RenderPass", "UnrealBloomPass", "OutputPass", "ShaderPass"].map((n) => import(`three/addons/postprocessing/${n}.js`)))); }
  catch (err) { console.info("Post-processing unavailable; rendering directly.", err); }
  start(THREE, FX, Rounded);
}

function start(THREE, FX, Rounded) {
  const style = document.createElement("style"); style.textContent = CSS; document.head.appendChild(style);
  const ui = document.createElement("div"); ui.className = "vc";
  ui.innerHTML = `<canvas aria-hidden="true"></canvas><div class="vc-apps" role="group" aria-label="Work channels"></div>${FACES.map((f) => `<article class="vc-face ${f.k}" aria-label="${f.name}"></article>`).join("")}<div class="vc-turn" role="radiogroup" aria-label="Who is reading"></div><button type="button" class="vc-pause"></button>`;
  host.appendChild(ui); host.classList.add("cube");
  const canvas = ui.querySelector("canvas"), faceEls = [...ui.querySelectorAll(".vc-face")], turn = ui.querySelector(".vc-turn"), appsEl = ui.querySelector(".vc-apps"), pauseEl = ui.querySelector(".vc-pause");
  const fail = (err) => { console.info("The cube could not start; showing the drawn version.", err); host.classList.remove("cube"); ui.remove(); style.remove(); V.three = null; V.render(); };

  let renderer;
  try { renderer = new THREE.WebGLRenderer({ canvas, antialias: !FX, powerPreference: "high-performance" }); } catch (err) { return fail(err); }
  renderer.setPixelRatio(1);
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap; renderer.shadowMap.autoUpdate = false;
  renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.05;

  /* The cube is 2 across and centred on the origin. The camera sits above and to the right of it but looks straight
     ahead, with its frustum shifted (a shift lens): the front pane stays an exact square on screen, so its text is
     never skewed, while the lid, the next side and the inside still show depth. Moving the pointer moves the camera,
     not the pane. */
  const A = 2, h = 1, D = 7, CX = 1.9, CY = 2.9, Q = Math.PI / 2, PHI = [-2 * Q, -Q, 0, Q], FLOOR = -h - 0.3, PL = 1.08, TOP = FLOOR + 0.1;
  const BG = new THREE.Color(0x060a08);
  const scene = new THREE.Scene(); scene.background = BG; scene.fog = new THREE.Fog(BG, 11, 32);
  const camera = new THREE.PerspectiveCamera(30, 1, 0.5, 60);
  const studio = new THREE.Scene();
  studio.add(new THREE.Mesh(new THREE.BoxGeometry(44, 26, 44), new THREE.MeshBasicMaterial({ color: 0x0b100e, side: THREE.BackSide })));
  const softbox = (w, hh, x, y, z, i) => { const m = new THREE.Mesh(new THREE.PlaneGeometry(w, hh), new THREE.MeshBasicMaterial({ color: new THREE.Color(i, i * 0.98, i * 0.93), side: THREE.DoubleSide })); m.position.set(x, y, z); m.lookAt(0, 0, 0); studio.add(m); };
  softbox(16, 5, 0, 9, -14, 7); softbox(14, 5, 0, 12, 4, 6); softbox(2.5, 12, -15, 3, 8, 5); softbox(2, 12, 15, 2, 6, 3);
  scene.environment = new THREE.PMREMGenerator(renderer).fromScene(studio, 0.03).texture; scene.environmentIntensity = 0.55;

  /* Glass: one kind per side, clear on the lid and base */
  const glass = (o) => new THREE.MeshPhysicalMaterial({ color: 0xffffff, transmission: 1, roughness: 0.03, thickness: 0.06, ior: 1.5, specularIntensity: 1, ...o });
  const PANE = [
    glass({ color: 0xf0c890, roughness: 0.18, thickness: 0.2, attenuationColor: new THREE.Color(0xd08a3c), attenuationDistance: 1.6 }),
    glass({}),
    glass({ color: 0xeaf7f0, roughness: 0.52, thickness: 0.5 }),
    glass({ transmission: 0.8, roughness: 0.95, thickness: 1.2, emissive: 0xfff0d8, emissiveIntensity: 0.4 }),
  ];
  const cube = new THREE.Group(), panes = new THREE.Group(); scene.add(cube); cube.add(panes);
  const paneGeo = new THREE.BoxGeometry(A - 0.06, A - 0.06, 0.03);
  PHI.forEach((phi, i) => { const m = new THREE.Mesh(paneGeo, PANE[i]); m.position.set(Math.sin(phi) * (h - 0.015), 0, Math.cos(phi) * (h - 0.015)); m.rotation.y = phi; panes.add(m); });
  [1, -1].forEach((s) => { const m = new THREE.Mesh(paneGeo, PANE[1]); m.position.y = s * (h - 0.015); m.rotation.x = Q; panes.add(m); });
  /* Seams of light along the twelve edges */
  const rodMat = new THREE.MeshBasicMaterial({ toneMapped: false }), t = 0.017;
  [["x", new THREE.BoxGeometry(A + t, t, t)], ["y", new THREE.BoxGeometry(t, A + t, t)], ["z", new THREE.BoxGeometry(t, t, A + t)]].forEach(([ax, geo]) => {
    for (const a of [-1, 1]) for (const b of [-1, 1]) { const m = new THREE.Mesh(geo, rodMat);
      m.position.set(ax === "x" ? 0 : a * h, ax === "y" ? 0 : ax === "x" ? a * h : b * h, ax === "z" ? 0 : b * h); cube.add(m); }
  });

  /* The core: the story itself. A lit crystal, a ring for each level, and a mote for each source. It keeps its own
     slow motion while the glass turns around it, and it is the only light in the room. */
  const core = new THREE.Group(); scene.add(core);
  const nucleus = new THREE.Mesh(new THREE.IcosahedronGeometry(0.17, 1), new THREE.MeshStandardMaterial({ color: 0x1a1206, emissive: 0xffc070, emissiveIntensity: 2.4, roughness: 0.3, flatShading: true }));
  core.add(nucleus);
  const lamp = new THREE.PointLight(0xffd7a0, 30, 11, 2); lamp.castShadow = true; lamp.shadow.mapSize.set(1024, 1024); lamp.shadow.bias = -0.003; lamp.shadow.radius = 2.5; lamp.shadow.camera.near = 0.3; lamp.shadow.camera.far = 18; core.add(lamp);
  const rings = FACES.slice(1).map((f, i) => { const m = new THREE.Mesh(new THREE.TorusGeometry(0.46 + i * 0.13, 0.0065, 8, 160), new THREE.MeshBasicMaterial({ toneMapped: false }));
    m.userData = { base: new THREE.Color(f.css), a: [1.1, 0.4, -0.7][i], b: [0.3, -0.9, 0.6][i], w: [0.21, -0.16, 0.12][i], lift: 1 }; core.add(m); return m; });
  const N = 72, motes = new THREE.InstancedMesh(new THREE.SphereGeometry(0.014, 8, 6), new THREE.MeshBasicMaterial({ toneMapped: false }), N); core.add(motes);
  const orbit = Array.from({ length: N }, () => ({ r: 0.3 + Math.random() * 0.55, inc: (Math.random() - 0.5) * 2.4, node: Math.random() * 6.283, ph: Math.random() * 6.283, w: (0.25 + Math.random() * 0.5) * (Math.random() < 0.5 ? -1 : 1), s: 1, k: 1, ch: null }));

  /* The room: a dark polished floor that mirrors whatever glows, and a plinth the cube floats over. Everything the
     channels send arrives at one corner of the plinth, crosses it along an inlaid line and climbs a filament to the core. */
  const floorMat = new THREE.MeshStandardMaterial({ color: 0x0b120f, roughness: 0.75, envMapIntensity: 0.12 });
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(120, 120), floorMat);
  floor.rotation.x = -Q; floor.position.y = FLOOR; floor.receiveShadow = true; scene.add(floor);
  const mcam = new THREE.PerspectiveCamera(), mirrorRT = new THREE.WebGLRenderTarget(2, 2, { type: THREE.HalfFloatType, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter });
  const uMirror = { value: mirrorRT.texture }, uShine = { value: 0.55 };
  let mirror = true;
  floorMat.onBeforeCompile = (sh) => {
    sh.uniforms.tMirror = uMirror; sh.uniforms.uShine = uShine;
    sh.vertexShader = sh.vertexShader.replace("#include <common>", "#include <common>\nvarying vec4 vClip; varying vec2 vFloor;")
      .replace("#include <project_vertex>", "#include <project_vertex>\nvClip = gl_Position; vFloor = (modelMatrix * vec4(transformed, 1.0)).xz;");
    sh.fragmentShader = sh.fragmentShader.replace("#include <common>", "#include <common>\nuniform sampler2D tMirror; uniform float uShine; varying vec4 vClip; varying vec2 vFloor;")
      .replace("#include <opaque_fragment>", `vec2 muv = vClip.xy / vClip.w * 0.5 + 0.5; muv.y = 1.0 - muv.y;
        vec3 seen = texture2D(tMirror, muv, 1.0).rgb * 0.36;
        seen += (texture2D(tMirror, muv + vec2(0.007, 0.004), 2.0).rgb + texture2D(tMirror, muv + vec2(-0.007, 0.004), 2.0).rgb
          + texture2D(tMirror, muv + vec2(0.0, -0.012), 2.0).rgb + texture2D(tMirror, muv + vec2(0.0, 0.016), 2.5).rgb) * 0.16;
        outgoingLight += seen * uShine * (1.0 - smoothstep(1.5, 3.6, length(vFloor))) * (0.35 + 0.65 * pow(1.0 - clamp(dot(normalize(vViewPosition), normal), 0.0, 1.0), 2.0));
        #include <opaque_fragment>`);
  };
  const brass = new THREE.MeshStandardMaterial({ color: 0xb98a3c, metalness: 1, roughness: 0.4 });
  const plinth = new THREE.Mesh(new Rounded(PL * 2, 0.1, PL * 2, 4, 0.025), new THREE.MeshStandardMaterial({ color: 0x1d1a15, metalness: 0.7, roughness: 0.42 }));
  plinth.position.y = FLOOR + 0.05; plinth.castShadow = plinth.receiveShadow = true; scene.add(plinth);
  const feedMat = new THREE.MeshBasicMaterial({ toneMapped: false });
  const inlay = new THREE.Mesh(new THREE.BoxGeometry(PL * 1.26, 0.006, 0.022), feedMat); inlay.position.set(-PL * 0.445, TOP + 0.003, PL * 0.445); inlay.rotation.y = Q / 2; scene.add(inlay);
  const hub = new THREE.Mesh(new THREE.TorusGeometry(0.085, 0.009, 8, 40), feedMat); hub.position.y = TOP + 0.006; hub.rotation.x = Q; scene.add(hub);
  const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.007, 0.007, 1, 8), feedMat); stem.scale.y = -0.2 - TOP; stem.position.y = (TOP - 0.2) / 2; scene.add(stem);
  const sparkGeo = new THREE.SphereGeometry(0.03, 12, 8);
  const feed = Array.from({ length: 8 }, () => { const m = new THREE.Mesh(sparkGeo, new THREE.MeshBasicMaterial({ toneMapped: false })); m.visible = false; m.scale.setScalar(0.75); scene.add(m); return { m, u: -1 }; });
  const feedAt = (u, out) => u < 0.5 ? out.set(-PL * 0.89 * (1 - u * 2), TOP + 0.02, PL * 0.89 * (1 - u * 2)) : out.set(0, TOP + (u - 0.5) * 2 * (-0.2 - TOP), 0);
  const appGroup = new THREE.Group(), tileGroup = new THREE.Group(); scene.add(appGroup, tileGroup);
  const tileGeo = new Rounded(1, 1, 0.16, 5, 0.08), logoGeo = new THREE.PlaneGeometry(0.62, 0.62), ferruleGeo = new THREE.CylinderGeometry(0.025, 0.025, 0.08, 14);
  const contact = (() => { const c = document.createElement("canvas"); c.width = c.height = 64; const g = c.getContext("2d"), r = g.createRadialGradient(32, 32, 2, 32, 32, 31);
    r.addColorStop(0, "rgba(0,0,0,.75)"); r.addColorStop(0.55, "rgba(0,0,0,.32)"); r.addColorStop(1, "rgba(0,0,0,0)"); g.fillStyle = r; g.fillRect(0, 0, 64, 64); return new THREE.CanvasTexture(c); })();
  const contactGeo = new THREE.PlaneGeometry(1, 1);

  /* Finish: glow on the light, then a faint vignette and grain */
  const LENS = { uniforms: { tDiffuse: { value: null } },
    vertexShader: "varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }",
    fragmentShader: "uniform sampler2D tDiffuse; varying vec2 vUv; float rnd(vec2 p){ return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); } void main(){ vec4 c = texture2D(tDiffuse, vUv); vec2 d = vUv - 0.5; float v = smoothstep(0.7, 0.1, dot(d, d)); c.rgb *= mix(0.72, 1.0, v); c.rgb += (rnd(vUv * vec2(1731.0, 977.0)) - 0.5) * 0.014; gl_FragColor = c; }" };
  let composer = null, bloom = null, fx = false, slow = 0;
  if (FX) try {
    composer = new FX.EffectComposer(renderer, new THREE.WebGLRenderTarget(2, 2, { type: THREE.HalfFloatType, samples: 4 }));
    composer.addPass(new FX.RenderPass(scene, camera));
    bloom = new FX.UnrealBloomPass(new THREE.Vector2(2, 2), 0.42, 0.6, 0.9); composer.addPass(bloom);
    composer.addPass(new FX.OutputPass()); composer.addPass(new FX.ShaderPass(LENS)); fx = true;
  } catch (err) { composer = null; console.info("Post-processing failed to start; rendering directly.", err); }
  let shade = true; /* the lantern shadows are redrawn only while something that casts one is moving */
  function draw() {
    renderer.shadowMap.needsUpdate = shade; shade = false;
    if (mirror) { /* what the floor would see: the scene from below, without the glass, its frame or the tiles */
      const bg = scene.background; scene.background = null; cube.visible = floor.visible = tileGroup.visible = false;
      renderer.setRenderTarget(mirrorRT); renderer.setClearColor(0x000000, 1); renderer.clear(); renderer.render(scene, mcam);
      renderer.setRenderTarget(null); scene.background = bg; cube.visible = floor.visible = tileGroup.visible = true;
    }
    if (fx) composer.render(); else renderer.render(scene, camera);
  }

  /* What the vault holds, read the way the page reads it */
  const story = () => V.data.stories.find((s) => s.id === V.state.story) || null;
  const ready = (s, k) => k === "l1" || k === "src" ? "ready" : !s[k] ? "missing" : s[k].leaks.length ? "blocked" : s[k].stale ? "stale" : "ready";
  function hits(v) {
    const seen = new Map();
    (v?.leaks || []).forEach((f) => { const k = String(f.matched || "").toLowerCase(); if (!k) return;
      const x = seen.get(k) || { t: f.matched, r: f.suggested_replacement, n: 0, fix: f.kind === "sensitive_term" && new RegExp(lit(f.matched), "i").test(v.title + "\n" + v.text) };
      x.n++; seen.set(k, x); });
    return [...seen.values()];
  }
  /* Private terms are marked on the private side; on the outer sides their replacements are frosted and any leak is flagged */
  function paint(text, tier) {
    const pats = [];
    V.data.terms.forEach((x) => { if (tier === "l1") pats.push({ s: x.t, kind: "term", x }); else pats.push({ s: x.r, kind: "frost", x }, { s: x.t, kind: "crack", x }); });
    pats.sort((a, b) => b.s.length - a.s.length);
    if (!pats.length) return esc(text);
    const re = new RegExp(pats.map((p) => lit(p.s)).join("|"), "gi");
    let out = "", at = 0, m;
    while ((m = re.exec(text))) {
      if (!m[0]) { re.lastIndex++; continue; }
      const p = pats.find((q) => q.s.toLowerCase() === m[0].toLowerCase());
      out += esc(text.slice(at, m.index)) + (p.kind === "frost"
        ? `<button type="button" class="vc-frost" aria-pressed="false" data-t="${esc(p.x.t)}" data-r="${esc(m[0])}" title="Show the private term">${esc(m[0])}</button>`
        : `<span class="vc-${p.kind}">${esc(m[0])}</span>`);
      at = m.index + m[0].length;
    }
    return out + esc(text.slice(at));
  }
  const head = (f, who, flag, action) => `<div class="vc-head">${ICON[f.k]}<div><b>${f.name}</b><small>${[esc(who), flag].filter(Boolean).join(" · ")}</small></div>${action}</div>`;
  function faceHTML(f, s) {
    if (!s) { const to = V.data.sourceCount ? ["episodes", "Add a story"] : ["sources", "Add a source"];
      return head(f, f.who, "", "") + `<div class="vc-body"><p class="vc-none">No stories yet.</p><div class="vc-acts"><button type="button" class="vc-key go" data-vgo="${to[0]}">${to[1]}</button></div></div>`; }
    if (f.k === "src") {
      const byId = new Map(V.data.sources.map((x) => [x.id, x])), mine = s.refs.map((id) => byId.get(id)).filter(Boolean);
      return head(f, mine.length ? "In this story" : "", "", `<button type="button" class="vc-key" data-vgo="sources">Open</button>`) + `<div class="vc-body">` + (mine.length
        ? `<ul class="vc-src">${mine.slice(0, 5).map((x) => `<li><button type="button" class="vc-srow" data-ch="${esc(x.ch)}"><i>${V.icons[x.ch] || ICON.src}</i><span>${esc(x.title)}</span></button></li>`).join("")}</ul>${mine.length > 5 ? `<div class="vc-acts"><small>${mine.length - 5} more</small></div>` : ""}`
        : `<p class="vc-none">No sources linked to this story yet.</p>`) + `</div>`;
    }
    const v = s[f.k], r = ready(s, f.k), found = f.k === "l1" ? [] : hits(v);
    const flag = r === "blocked" ? `<em class="bad">${found.length} blocked</em>` : r === "stale" ? "<em>Needs update</em>" : r === "missing" ? "<em>Not written</em>" : "";
    const fixes = found.map((x) => `<span class="vc-crack">${esc(x.t)}</span><small>${x.n}×</small>${x.fix ? `<button type="button" class="vc-key" data-vfix="${esc(x.t)}" data-with="${esc(x.r)}">Replace with “${esc(x.r)}”</button>` : ""}`).join("");
    const body = !v ? `<p class="vc-none">No ${f.k === "l2" ? "confidential-safe" : "public"} version yet.</p><div class="vc-acts"><button type="button" class="vc-key go" data-vdraft>Auto-sanitize from private</button></div>`
      : `<h3>${f.k === "l1" ? esc(v.title) : paint(v.title, f.k)}</h3><p>${paint(v.text, f.k)}</p>${fixes ? `<div class="vc-acts">${fixes}</div>` : ""}`;
    return head(f, f.who, flag, v ? `<button type="button" class="vc-key" data-vedit>Open</button>` : "") + `<div class="vc-body">${body}</div>`;
  }

  /* State and motion */
  const spring = (k, c) => ({ x: 0, v: 0, t: 0, k, c });
  const sTh = spring(150, 21), flare = spring(60, 9), look = { x: 0, y: 0, tx: 0, ty: 0 };
  let W = 1, H = 1, F = 400, fx0 = 0, fy0 = 0, rowY = 0, mode = 2, face = Math.max(1, FACES.findIndex((f) => f.k === V.state.tier)), lastTier = V.state.tier, lastStory = null;
  let drag = null, swallow = 0, peekStop = -1, lastHeld = -1, pinned = null, hover = null, apps = [], owned = [], sig = null;
  let paused = false; try { paused = localStorage.getItem("vault-motion") === "off"; } catch { /* storage is unavailable */ }
  const still = () => V.still || paused;
  let last = 0, drawn = 0, awake = 0, tuned = false, swift = true, clock = 0, spin = 0, wake = still() ? 9 : 0, seen = true, placed = "", placedApps = "", shown = [], shownTurn = "";
  const hue = new THREE.Color(FACES[face].css), tone = FACES.map((f) => new THREE.Color(f.css)), col = new THREE.Color(), mat = new THREE.Matrix4(), v3 = new THREE.Vector3();
  sTh.x = sTh.t = -PHI[face];
  const frontOf = (th) => ((Math.round(-th / Q) + 2) % 4 + 4) % 4;
  const aim = (i) => { const want = -PHI[i]; sTh.t = want + Math.round((sTh.x - want) / (4 * Q)) * 4 * Q; };
  const px = (x, y, z) => { v3.set(x, y, z).project(camera); return [(v3.x + 1) / 2 * W, (1 - v3.y) / 2 * H]; };

  /* Channels: a tile per channel standing on the floor, its logo on the front, cabled into the plinth's corner.
     Rebuilt when the channels or the stage size change, because each tile is placed from where it should sit on screen. */
  const logos = new Map();
  const logoMat = (key) => {
    if (!logos.has(key)) { const c = document.createElement("canvas"); c.width = c.height = 192; const tex = new THREE.CanvasTexture(c); tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 4; const im = new Image();
      im.onload = () => { c.getContext("2d").drawImage(im, 0, 0, 192, 192); tex.needsUpdate = true; if (still()) requestAnimationFrame(draw); };
      im.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent((V.icons[key] || ICON.src).replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" width="192" height="192" ').replace(/currentColor/g, "#181a1b"));
      logos.set(key, new THREE.MeshBasicMaterial({ map: tex, transparent: true, toneMapped: false })); }
    return logos.get(key);
  };
  /* The point on the floor that shows at a given place on the stage, with the camera at rest */
  const floorAt = (sx, sy) => { const ppu = F / A, X = -h + (sx - fx0) / ppu, Y = h - (sy - fy0) / ppu, k = (FLOOR - CY) / (Y - CY); return [CX + k * (X - CX), h + D - k * D]; };
  function build() {
    const list = V.data.channels || [], n = list.length, s = [0.3, 0.32, 0.34][mode];
    sig = list.map((c) => c.id).join();
    owned.forEach((o) => o.dispose()); owned = []; appGroup.clear(); tileGroup.clear(); appsEl.innerHTML = "";
    const colX = Math.max(56, fx0 - Math.min(150, Math.max(100, F * 0.3))), yNear = fy0 + F + 22, stepY = n > 1 ? Math.min(86, (yNear - fy0 - F * 0.14) / (n - 1)) : 0, gapX = Math.min(58, (W - 36) / Math.max(1, n));
    if (n) { const len = n * 0.044 + 0.06, block = new THREE.Mesh(mode ? new Rounded(0.15, 0.14, len, 3, 0.02) : new Rounded(len, 0.14, 0.15, 3, 0.02), brass); owned.push(block.geometry);
      block.position.set(mode ? -PL - 0.035 : -PL + len / 2 - 0.02, FLOOR + 0.07, mode ? PL - len / 2 + 0.02 : PL + 0.035); block.castShadow = true; appGroup.add(block); }
    apps = list.map((c, i) => {
      const [x, z] = mode ? floorAt(colX, yNear - i * stepY) : floorAt(W / 2 + (i - (n - 1) / 2) * gapX, rowY);
      const end = mode ? new THREE.Vector3(-PL - 0.14, FLOOR + 0.06, PL - 0.03 - i * 0.044) : new THREE.Vector3(-PL + 0.03 + i * 0.044, FLOOR + 0.06, PL + 0.14);
      const from = new THREE.Vector3(x, FLOOR + 0.017, z - 0.08 * s - 0.01), lay = FLOOR + 0.017, dx = Math.max(0.05, end.x - from.x), bend = Math.max(-1, Math.min(1, mode ? (from.z - end.z) / 1.5 : from.x - end.x));
      const curve = mode ? new THREE.CubicBezierCurve3(from, from.clone().add(v3.set(Math.min(0.45, dx * 0.6), 0, -0.2)), new THREE.Vector3(end.x - Math.min(0.65, dx * 0.55), lay + 0.01, end.z + 0.28 * bend), end)
        : new THREE.CubicBezierCurve3(from, from.clone().add(v3.set(0, 0, -0.12)), new THREE.Vector3(end.x + 0.2 * bend, lay + 0.01, end.z + 0.14), end);
      const colour = new THREE.Color(c.ink ? "#f3ead6" : c.c || "#c9c2b0");
      const tube = new THREE.TubeGeometry(curve, 56, 0.016, 8), wire = new THREE.MeshStandardMaterial({ color: colour.clone().multiplyScalar(0.3), emissive: colour, emissiveIntensity: 0, roughness: 0.5 });
      appGroup.add(new THREE.Mesh(tube, wire));
      const ferrule = new THREE.Mesh(ferruleGeo, brass); ferrule.position.copy(end); if (mode) { ferrule.rotation.z = Q; ferrule.position.x += 0.03; } else { ferrule.rotation.x = Q; ferrule.position.z -= 0.03; } appGroup.add(ferrule);
      const body = new THREE.MeshPhysicalMaterial({ color: 0xe9e5dc, roughness: 0.35, clearcoat: 1, clearcoatRoughness: 0.2, emissive: 0xe9e5dc, emissiveIntensity: 0.22 });
      const tile = new THREE.Mesh(tileGeo, body); tile.position.set(x, FLOOR + s / 2, z); tile.castShadow = tile.receiveShadow = true; tileGroup.add(tile);
      const pool = new THREE.Mesh(contactGeo, new THREE.MeshBasicMaterial({ map: contact, transparent: true, depthWrite: false, toneMapped: false, opacity: 0 }));
      pool.rotation.x = -Q; pool.position.set(x, FLOOR + 0.002, z); pool.scale.set(s * 1.7, s * 0.9, 1); tileGroup.add(pool); owned.push(pool.material);
      const mark = new THREE.Mesh(logoGeo, logoMat(c.icon || c.id)); mark.position.z = 0.082; tile.add(mark);
      const spark = new THREE.Mesh(sparkGeo, new THREE.MeshBasicMaterial({ color: colour.clone().multiplyScalar(3), toneMapped: false })); spark.visible = false; appGroup.add(spark);
      owned.push(tube, wire, body, spark.material);
      const el = document.createElement("button"); el.type = "button"; el.className = "vc-app"; el.dataset.ch = c.id; el.innerHTML = `<span><b>${esc(c.name || c.id)}</b><small></small></span>`; appsEl.appendChild(el);
      return { id: c.id, name: c.name || c.id, colour, curve, len: curve.getLength(), tube, wire, body, tile, pool, mark, spark, el, s, x, z, n: 0, here: 0, lift: 0, glow: 0, p: -0.4 - Math.random() * 1.2 - i * 0.25 };
    });
    label(); trace(); placedApps = ""; shade = true;
  }
  /* How much each channel holds, and how much of it is in the story on show */
  function label() {
    const s = story(), byId = new Map(V.data.sources.map((x) => [x.id, x])), here = new Map();
    (s?.refs || []).forEach((id) => { const x = byId.get(id); if (x) here.set(x.ch, (here.get(x.ch) || 0) + 1); });
    apps.forEach((a) => { a.n = V.data.sources.filter((x) => x.ch === a.id).length; a.here = here.get(a.id) || 0;
      const line = !a.n ? "No sources yet" : plural(a.n, "source", "sources") + (s ? " · " + (a.here ? a.here + " in this story" : "none in this story") : "");
      a.el.classList.toggle("none", !a.n); a.el.querySelector("small").textContent = line; a.el.setAttribute("aria-label", `${a.name}: ${line.replace(" · ", ", ")}`); });
  }
  /* Tracing one channel: its tile, cable and motes stay lit and everything else steps back */
  function trace() {
    const act = hover || pinned;
    ui.classList.toggle("dim", !!act);
    apps.forEach((a) => { a.el.classList.toggle("on", a.id === act); a.el.setAttribute("aria-pressed", a.id === pinned); });
    ui.querySelectorAll(".vc-srow").forEach((b) => b.classList.toggle("on", b.dataset.ch === act));
    if (still() && last) settle();
  }

  function drawText() {
    const s = story(), fresh = (s?.id ?? null) !== lastStory, held = V.data.sources.length; let changed = fresh || held !== lastHeld; lastHeld = held;
    FACES.forEach((f, i) => { const html = faceHTML(f, s); if (html !== shown[i]) { shown[i] = html; faceEls[i].innerHTML = html; changed = true; } faceEls[i].inert = i !== face; });
    const stops = FACES.map((f, i) => { const r = s ? ready(s, f.k) : "ready";
      return `<button type="button" role="radio" class="vc-stop" style="--c:${f.css}" data-vcface="${i}"${r === "ready" ? "" : ` aria-label="${f.name}: ${WORD[r]}"`}>${f.name}${r === "ready" ? "" : `<i class="vc-dot ${r}"></i>`}</button>`; }).join("");
    if (stops !== shownTurn) { const had = turn.contains(document.activeElement); shownTurn = stops; turn.innerHTML = stops; peekStop = -1; if (had) turn.children[face]?.focus(); }
    [...turn.children].forEach((b, i) => { b.setAttribute("aria-checked", i === face); b.tabIndex = i === face ? 0 : -1; });
    if (fresh) { lastStory = s?.id ?? null; tint(s); if (last) { flare.v += 7; faceEls[face].classList.remove("fresh"); void faceEls[face].offsetWidth; faceEls[face].classList.add("fresh"); } }
    if (changed) { label(); trace(); fit(); }
  }
  /* Clamp each side's text to the lines its plate has room for */
  function fit() {
    faceEls.forEach((el) => { const body = el.querySelector(".vc-body"), p = body?.querySelector("p:not(.vc-none)"); if (!p) return;
      const used = [...body.children].reduce((n, c) => n + (c === p ? 0 : c.offsetHeight + parseFloat(getComputedStyle(c).marginBottom || 0)), parseFloat(getComputedStyle(body).paddingTop));
      p.style.webkitLineClamp = Math.max(2, Math.floor((body.clientHeight - used) / parseFloat(getComputedStyle(p).lineHeight))); });
  }
  /* One mote per source of this story, in its channel's colour; the rest is dust */
  function tint(s) {
    const byId = new Map(V.data.sources.map((x) => [x.id, x])), chan = new Map((V.data.channels || []).map((c) => [c.id, c]));
    const mine = (s?.refs || []).map((id) => byId.get(id)).filter(Boolean);
    orbit.forEach((o, i) => { const src = mine[i], ch = src && chan.get(src.ch);
      if (src) col.set(ch && !ch.ink ? ch.c : "#f3ead6").multiplyScalar(2.6); else col.set(0xffc878).multiplyScalar(0.35 + Math.random() * 0.5);
      o.s = src ? 1.9 : 0.6 + Math.random() * 0.7; o.ch = src ? src.ch : null; motes.setColorAt(i, col); });
    motes.instanceColor.needsUpdate = true;
  }

  function go(i) {
    face = ((i % 4) + 4) % 4; aim(face); flare.v += 5;
    const k = FACES[face].k;
    if (k !== "src") V.state.tier = lastTier = k;
    sync();
  }
  function sync() {
    if (!host.classList.contains("cube")) return;
    if (V.state.tier !== lastTier) { lastTier = V.state.tier; face = FACES.findIndex((f) => f.k === lastTier); aim(face); flare.v += 5; }
    if (sig !== (V.data.channels || []).map((c) => c.id).join()) build();
    drawText(); awake = performance.now();
    if (still()) settle();
  }

  /* Where a point of the scene sits on screen with the camera at rest, measured from the front pane's top-left corner
     in pane widths. The shift lens keeps these fixed whatever the stage size, so the layout can be solved from them. */
  const rest = (X, Y, Z) => { const k = D / (h + D - Z); return [(CX + (X - CX) * k + h) / A, (h - CY - (Y - CY) * k) / A]; };
  const corners = (x, y0, y1, z) => [x, -x].flatMap((a) => [y0, y1].flatMap((b) => [z, -z].map((c) => rest(a, b, c))));
  const EXT = (() => { const all = [...corners(h, -h, h, h), ...corners(PL, FLOOR, TOP, PL)];
    return { top: Math.min(...all.map((q) => q[1])), bottom: Math.max(...all.map((q) => q[1])), left: Math.min(...all.map((q) => q[0])), right: Math.max(...all.map((q) => q[0])) }; })();

  /* Wide: names, tiles, the cube, then the picker. Medium: tiles, the cube, the picker under it. Narrow: the cube, with
     the tiles in a row before it. Margins above the lid and below the plinth are equal. */
  function layout() {
    W = Math.max(1, ui.clientWidth); H = Math.max(1, ui.clientHeight);
    mode = W < 640 ? 0 : W < 900 ? 1 : 2;
    ui.classList.toggle("narrow", !mode); ui.classList.toggle("wide", mode === 2);
    const pad = turn.offsetHeight || 42, pw = turn.offsetWidth || 170, gap = 28, m = mode ? 34 : 22, tall = EXT.bottom - EXT.top;
    const left = mode === 2 ? Math.min(340, Math.max(270, W * 0.29)) : mode ? 170 : 0, reach = mode === 2 ? EXT.right : mode ? 1.1 : EXT.right - EXT.left;
    const room = mode === 2 ? W - left - gap - pw - 32 : mode ? W - left - 24 : W - 20, stack = 1.44 - EXT.top;
    F = Math.round(Math.max(220, Math.min(480, room / reach, mode === 2 ? (H - 2 * m) / tall : mode ? (H - 2 * m - pad - 14) / tall : (H - 2 * m - pad - 14) / stack)));
    const span = mode === 2 ? F * EXT.right + gap + pw : F * reach;
    fx0 = Math.round(mode ? left + (W - left - span - 24) / 2 : (W - span) / 2 - F * EXT.left);
    fy0 = Math.round(mode === 2 ? (H - F * tall) / 2 - F * EXT.top : mode ? (H - F * tall - pad - 14) / 2 - F * EXT.top : (H - F * stack - pad - 14) / 2 - F * EXT.top);
    rowY = fy0 + F + Math.round(F * 0.44);
    ui.style.setProperty("--f", F + "px");
    ui.style.setProperty("--tx", (mode === 2 ? fx0 + Math.round(F * EXT.right) + gap : fx0 + F * 0.55) + "px");
    ui.style.setProperty("--ty", (mode === 2 ? fy0 + Math.round(F * 0.026) : mode ? fy0 + Math.round(F * EXT.bottom) + 14 : rowY + 14) + "px");
    const pr = renderer.getPixelRatio();
    renderer.setSize(W, H, false); mirrorRT.setSize(Math.ceil(W * pr / 3), Math.ceil(H * pr / 3));
    if (composer) { composer.setPixelRatio(pr); composer.setSize(W, H); }
    placed = ""; fit(); build();
    if (!tuned && W > 300) { tuned = true; tune(); }
  }
  function aimCamera() {
    const ppu = F / A, xL = -h - fx0 / ppu, yT = h + fy0 / ppu, cx = CX + look.x * 0.8, cy = CY - look.y * 0.5, n = 0.5, s = n / D;
    const l = (xL - cx) * s, r = (xL + W / ppu - cx) * s, top = (yT - cy) * s, bot = (yT - H / ppu - cy) * s;
    camera.position.set(cx, cy, h + D); camera.projectionMatrix.makePerspective(l, r, top, bot, n, 60);
    camera.projectionMatrixInverse.copy(camera.projectionMatrix).invert(); camera.updateMatrixWorld();
    /* The floor's view: the same camera reflected under the floor, so its picture is this one upside down */
    mcam.position.set(cx, 2 * FLOOR - cy, h + D); mcam.projectionMatrix.makePerspective(l, r, -bot, -top, n, 60);
    mcam.projectionMatrixInverse.copy(mcam.projectionMatrix).invert(); mcam.updateMatrixWorld();
  }
  /* Lay each side's text onto its pane. A pane that faces away is hidden; the front one at rest is a plain offset. */
  function place() {
    const rise = smooth(0.7, 1.2, wake), key = sTh.x.toFixed(4) + "|" + F + "|" + fx0 + "|" + fy0 + "|" + W + "|" + H + "|" + rise.toFixed(2);
    if (key === placed) return; placed = key;
    const cp = camera.position;
    faceEls.forEach((el, i) => {
      const psi = PHI[i] + sTh.x, nx = Math.sin(psi), nz = Math.cos(psi), dx = cp.x - h * nx, dz = cp.z - h * nz;
      const op = smooth(0.3, 0.82, (dx * nx + dz * nz) / Math.hypot(dx, cp.y, dz)) * rise;
      if (op < 0.01) { el.style.visibility = "hidden"; return; }
      const rx = Math.cos(psi), rz = -Math.sin(psi);
      const q = [[-1, 1], [1, 1], [-1, -1], [1, -1]].map(([sx, sy]) => px(h * (nx + rx * sx), h * sy, h * (nz + rz * sx)));
      el.style.transform = Math.abs(nx) < 2e-4 && nz > 0 ? `translate(${fx0}px, ${fy0}px)` : onto(F, q);
      el.style.opacity = op.toFixed(3); el.style.visibility = "visible";
    });
  }
  /* Keep each channel's button over its tile */
  function placeApps() {
    const key = look.x.toFixed(3) + "|" + look.y.toFixed(3) + "|" + F + "|" + fx0 + "|" + W + "|" + H + "|" + apps.length;
    if (key === placedApps) return; placedApps = key;
    const boxes = apps.map((a) => [...px(a.x - a.s / 2, FLOOR + a.s, a.z + 0.08 * a.s), ...px(a.x + a.s / 2, FLOOR, a.z + 0.08 * a.s)]), edge = Math.min(...boxes.map((b) => b[0])) - 14;
    apps.forEach((a, i) => { const [x0, y0, x1, y1] = boxes[i];
      Object.assign(a.el.style, { left: x0 + "px", top: y0 + "px", width: x1 - x0 + "px", height: y1 - y0 + "px" }); a.el.style.setProperty("--gap", Math.round(x0 - edge) + "px");
      a.el.classList.toggle("l", (x0 + x1) / 2 < 84); a.el.classList.toggle("r", (x0 + x1) / 2 > W - 84); });
  }

  function step(dt) {
    const pull = drag?.moved, act = hover || pinned;
    for (let n = 0; n < 2; n++) { const d = dt / 2;
      if (!pull) { sTh.v += ((sTh.t - sTh.x) * sTh.k - sTh.v * sTh.c) * d; sTh.x += sTh.v * d; }
      flare.v += (-flare.x * flare.k - flare.v * flare.c) * d; flare.x += flare.v * d; }
    if (!pull && Math.abs(sTh.t - sTh.x) < 2e-4 && Math.abs(sTh.v) < 2e-3) { sTh.x = sTh.t; sTh.v = 0; }
    if (pull || sTh.v || wake < 2 || apps.some((a) => a.lift > 0.01 && a.lift < 0.99)) shade = true;
    const near = frontOf(sTh.x), glow = Math.max(0, flare.x), ease = 1 - Math.exp(-dt * 5), quick = 1 - Math.exp(-dt * 14);
    clock += dt; spin += dt * (1 + Math.min(7, Math.abs(sTh.v)) * 1.5); if (wake < 3) wake += dt;
    /* Power-up, once: the tiles land, the cables run to the plinth, then the core lights */
    const lit = 0.1 + 0.9 * smooth(0.55, 1.15, wake);
    if (wake < 2) ui.style.setProperty("--rise", smooth(0.5, 1.1, wake).toFixed(2)); else if (ui.style.getPropertyValue("--rise") !== "1") ui.style.setProperty("--rise", "1");
    look.x += (look.tx - look.x) * Math.min(1, dt * 9); look.y += (look.ty - look.y) * Math.min(1, dt * 9);
    cube.rotation.y = sTh.x;
    hue.lerp(tone[near], ease); rodMat.color.copy(hue).multiplyScalar((1.15 + glow * 1.1) * (0.25 + 0.75 * lit));
    core.rotation.y = sTh.x * 0.35; core.position.y = still() ? 0 : Math.sin(clock * 0.9) * 0.035;
    nucleus.rotation.set(spin * 0.13, spin * 0.19, 0); nucleus.scale.setScalar(1 + glow * 0.3);
    nucleus.material.emissiveIntensity = (2.4 + glow * 2.5) * lit;
    lamp.intensity = 30 * lit * (1 + Math.sin(clock * 1.7) * 0.04 + glow * 0.5);
    feedMat.color.set(0xffc878).multiplyScalar((0.45 + glow) * lit); motes.material.color.setScalar(lit);
    rings.forEach((m, i) => { const u = m.userData; u.lift += ((near === i + 1 ? 2.5 : 0.75) - u.lift) * ease; m.material.color.copy(u.base).multiplyScalar(u.lift * lit);
      m.rotation.set(u.a + spin * u.w, u.b + spin * u.w * 0.7, 0); });
    orbit.forEach((o, i) => { o.k += ((act ? (o.ch === act ? 1.8 : 0.5) : 1) - o.k) * ease;
      const a = o.ph + spin * o.w, x = o.r * Math.cos(a), z0 = o.r * Math.sin(a), y = -z0 * Math.sin(o.inc), z = z0 * Math.cos(o.inc), cn = Math.cos(o.node), sn = Math.sin(o.node), k = o.s * o.k;
      mat.makeScale(k, k, k).setPosition(x * cn + z * sn, y, -x * sn + z * cn); motes.setMatrixAt(i, mat); });
    motes.instanceMatrix.needsUpdate = true;
    /* A channel that feeds this story glows brighter and sends light more often; a traced one runs steadily */
    apps.forEach((a, i) => {
      const on = a.id === act, born = smooth(0, 0.35, wake - i * 0.07), run = smooth(0.15, 0.65, wake - i * 0.07), back = act && !on;
      a.lift += ((on ? 1 : 0) - a.lift) * quick;
      a.glow += ((!a.n ? 0.1 : act ? (on ? 2.6 : 0.25) : a.here ? 1.15 : 0.45) - a.glow) * ease; a.wire.emissiveIntensity = a.glow;
      a.tile.visible = born > 0.01; a.tile.scale.setScalar(a.s * Math.max(0.01, born) * (1 + 0.07 * a.lift)); a.tile.position.y = FLOOR + a.s / 2 + 0.05 * a.lift;
      a.pool.material.opacity = born * (0.85 - 0.35 * a.lift);
      a.body.emissiveIntensity += ((back ? 0.08 : a.n ? 0.22 : 0.1) - a.body.emissiveIntensity) * ease; a.mark.material.opacity += ((back ? 0.4 : a.n ? 1 : 0.5) - a.mark.material.opacity) * ease;
      a.tube.setDrawRange(0, wake < 2 ? Math.floor(56 * run) * 48 : Infinity);
      if (a.n && !still() && wake > 1.2 && !back) { a.p += dt * (on ? 4.4 : 2.4) / a.len;
        if (a.p >= 1) { const f = feed.find((q) => q.u < 0); if (f) { f.u = 0; f.m.material.color.copy(a.colour).multiplyScalar(3); } a.p = on ? -0.04 : -(0.5 + Math.random() * 2) * (a.here ? 0.6 : 1.8); } }
      a.spark.visible = a.p > 0 && a.p < 1 && !back && !still(); if (a.spark.visible) a.curve.getPointAt(a.p, a.spark.position);
    });
    feed.forEach((f) => { if (f.u < 0) return; f.u += dt / 0.55; if (f.u >= 1 || still()) { f.u = -1; f.m.visible = false; flare.v += 1.1; return; } f.m.visible = true; feedAt(f.u, f.m.position); });
    const want = pull && near !== face ? near : -1;
    if (want !== peekStop) { peekStop = want; [...turn.children].forEach((b, i) => b.classList.toggle("peek", i === want)); }
    if (bloom) bloom.strength = 0.42 + glow * 0.35;
    aimCamera(); place(); placeApps();
  }
  /* How sharp to draw is measured, not assumed: a few frames are timed once, GPU included, and the picture is drawn at
     the finest scale this machine can still turn smoothly. Integrated graphics land at 1x or a little under; a strong
     card gets the display's full sharpness. */
  function tune() {
    const top = Math.min(devicePixelRatio || 1, 2);
    if (still()) { scale(Math.min(top, 1.5)); return; }
    const gl = renderer.getContext(), one = new Uint8Array(4), wait = () => gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, one);
    aimCamera(); draw(); draw(); wait();
    const t0 = performance.now(); draw(); draw(); draw(); wait();
    const ms = (performance.now() - t0) / 3, fits = [2, 1.5, 1.25, 1].find((d) => d <= top + 0.01 && ms * d * d <= 10);
    scale(fits || (ms <= 10 ? Math.min(top, 1) : 0.8)); swift = ms * renderer.getPixelRatio() ** 2 <= 5;
  }
  function scale(to) {
    if (to === renderer.getPixelRatio()) return;
    renderer.setPixelRatio(to); renderer.setSize(W, H, false); mirrorRT.setSize(Math.ceil(W * to / 3), Math.ceil(H * to / 3));
    if (composer) { composer.setPixelRatio(to); composer.setSize(W, H); }
  }
  /* Something the reader is doing, or just did, is still in motion */
  const lively = () => !!drag?.moved || sTh.v !== 0 || sTh.t !== sTh.x || wake < 2 || Math.abs(flare.x) > 0.12 || Math.abs(look.tx - look.x) + Math.abs(look.ty - look.y) > 0.004
    || apps.some((a) => Math.abs(a.lift - (a.id === (hover || pinned) ? 1 : 0)) > 0.02);
  /* At rest the scene is drawn 30 times a second, and not at all once nobody has touched the page for a while. While
     it is being turned or traced it is drawn on every refresh the machine can hold: up to 120 a second on a strong
     card, 60 otherwise. */
  function frame(now) {
    if (!seen || document.hidden || !host.offsetParent) { last = now; return; }
    const busy = lively(), gap = now - drawn;
    if (busy) awake = now; else if (now - awake > 25000) { last = now; return; }
    if (gap < (busy ? (swift ? 6 : 14) : 31)) return;
    const dt = Math.min(0.05, Math.max(0.001, (now - last) / 1000 || 0.016)); last = drawn = now;
    step(dt); draw();
    /* A machine that cannot keep up gives up sharpness first, then the floor's reflections, and last the glow */
    if (busy) slow = gap > 24 && gap < 200 ? slow + 1 : Math.max(0, slow - 1);
    if (slow > 24) { slow = 0;
      if (renderer.getPixelRatio() > 0.8) scale(Math.max(0.8, renderer.getPixelRatio() - 0.25));
      else if (mirror) { mirror = false; uShine.value = 0; } else fx = false; }
  }
  function settle() { last = last || 1; for (let i = 0; i < 240; i++) step(1 / 60); draw(); }

  /* Turning. A click on the cube turns it to the next side (on its left edge, to the one before). A drag carries it:
     the cube sits exactly where the hand has it, and on release it keeps the hand's speed into the nearest side.
     A drag can start on a control that sits on a side; let go without moving, the control is simply clicked.
     The picker and its arrow keys do the same without a pointer. */
  ui.addEventListener("pointerdown", (e) => {
    const ctl = e.target.closest("button, a"); if (e.button !== 0 || (ctl && !ctl.closest(".vc-face"))) return;
    drag = { id: e.pointerId, x: e.clientX, th: sTh.x, t0: performance.now(), t: performance.now(), v: 0, moved: false, held: still(), ctl }; });
  ui.addEventListener("pointermove", (e) => {
    if (!drag) { if (!still() && e.pointerType !== "touch") { const r = ui.getBoundingClientRect(); look.tx = ((e.clientX - r.left) / r.width - 0.5) * 2; look.ty = ((e.clientY - r.top) / r.height - 0.5) * 2; } return; }
    if (e.pointerId !== drag.id || drag.held) return;
    const dx = e.clientX - drag.x;
    if (!drag.moved) { if (Math.abs(dx) < 6) return; drag.moved = true; try { ui.setPointerCapture(drag.id); } catch { /* the pointer is already gone */ } ui.classList.add("drag"); }
    const th = drag.th + dx / (F * 0.9) * Q, now = performance.now(), span = Math.max(4, now - drag.t) / 1000;
    drag.v = drag.v * 0.5 + (th - sTh.x) / span * 0.5; drag.t = now;
    sTh.x = sTh.t = th; sTh.v = 0;
  });
  const drop = (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const d = drag, now = performance.now(), r = ui.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top; drag = null; ui.classList.remove("drag");
    if (e.type !== "pointerup") { if (d.moved) go(frontOf(sTh.x)); return; }
    /* a press that barely moved and was let go quickly is a click, however shaky */
    const click = !d.moved || (Math.abs(sTh.x - d.th) < 0.12 && now - d.t0 < 350);
    if (d.moved) swallow = now + 120;
    if (!click) { sTh.v = now - d.t < 90 ? Math.max(-14, Math.min(14, d.v)) : 0; go(frontOf(sTh.x + sTh.v * 0.12)); }
    else if (d.ctl) { if (d.moved) { go(face); swallow = 0; d.ctl.click(); } } /* unmoved, the control gets its own click from the browser */
    else if (x > fx0 - 6 && x < fx0 + F * 1.12 && y > fy0 - F * 0.24 && y < fy0 + F + 6) go(face + (x < fx0 + F * 0.28 ? -1 : 1));
    else if (d.moved) go(face);
  };
  ui.addEventListener("pointerup", drop); ui.addEventListener("pointercancel", drop); ui.addEventListener("lostpointercapture", drop);

  /* Tracing: point at a channel's tile, or at a source on the Sources side, to follow it; click to keep it lit */
  const follow = (id) => { if (id === hover) return; hover = id; trace(); };
  const channelOf = (e) => e.target.closest?.("[data-ch]")?.dataset.ch ?? null;
  ui.addEventListener("pointerover", (e) => { if (e.pointerType !== "touch") follow(channelOf(e)); });
  ui.addEventListener("pointerleave", () => { look.tx = look.ty = 0; follow(null); });
  ui.addEventListener("focusin", (e) => follow(channelOf(e)));
  ui.addEventListener("focusout", () => follow(null));
  ui.addEventListener("keydown", (e) => { if (e.key === "Escape" && pinned) { pinned = null; trace(); } });
  ui.addEventListener("click", (e) => {
    if (performance.now() < swallow) { e.stopPropagation(); e.preventDefault(); return; }
    const b = e.target.closest("button"); if (!b) return;
    if (b === pauseEl) { e.stopPropagation(); paused = !paused; try { localStorage.setItem("vault-motion", paused ? "off" : "on"); } catch { /* not remembered */ } motion(); }
    else if (b.dataset.ch) { e.stopPropagation(); pinned = pinned === b.dataset.ch ? null : b.dataset.ch; trace(); }
    else if (b.dataset.vcface) { e.stopPropagation(); go(+b.dataset.vcface); turn.querySelector('[aria-checked="true"]')?.focus(); }
    else if (b.classList.contains("vc-frost")) { e.stopPropagation(); const on = b.getAttribute("aria-pressed") !== "true"; b.setAttribute("aria-pressed", on);
      b.textContent = on ? b.dataset.t : b.dataset.r; b.title = on ? "Show the safe replacement" : "Show the private term"; }
  }, true);
  turn.addEventListener("keydown", (e) => { const d = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key]; if (!d) return;
    e.preventDefault(); go(face + d); turn.querySelector('[aria-checked="true"]')?.focus(); });

  const stir = () => { awake = performance.now(); };
  ["pointermove", "pointerdown", "keydown", "wheel", "scroll", "touchstart"].forEach((type) => addEventListener(type, stir, { passive: true, capture: true }));
  V.three = { sync, settle };
  new ResizeObserver(() => { if (!host.offsetParent) return; layout(); if (still()) settle(); }).observe(ui);
  new IntersectionObserver((es) => { seen = es[es.length - 1].isIntersecting; }).observe(ui);
  /* Pausing stops the drawing loop and leaves a finished still; the controls keep working and redraw once per change */
  function motion() {
    pauseEl.hidden = V.still; pauseEl.setAttribute("aria-label", paused ? "Play motion" : "Pause motion");
    pauseEl.innerHTML = paused ? '<svg viewBox="0 0 14 14" fill="currentColor" aria-hidden="true"><path d="M3.6 2.1v9.8a.6.6 0 0 0 .9.5l8-4.9a.6.6 0 0 0 0-1l-8-4.9a.6.6 0 0 0-.9.5z"/></svg>'
      : '<svg viewBox="0 0 14 14" fill="currentColor" aria-hidden="true"><rect x="2.6" y="2" width="3.2" height="10" rx="1"/><rect x="8.2" y="2" width="3.2" height="10" rx="1"/></svg>';
    if (still()) { renderer.setAnimationLoop(null); wake = 9; drag = null; look.tx = look.ty = 0; aim(face); settle(); }
    else { step(0.001); draw(); renderer.setAnimationLoop(frame); }
  }
  drawText(); layout(); motion();
}
