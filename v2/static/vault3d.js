/* The Home safe as a 3D model. It loads only on a wide screen while Home is showing. If the library or WebGL is
   unavailable, the drawn version in ui.html stays. The controls are the page's own buttons, placed over the model. */
/* Home now shows the glass cube in vaultcube.js. ?vault=safe brings this older safe back, and it stays until ?vault=cube. */
const look = (() => { try { const q = new URLSearchParams(location.search).get("vault"); if (q) localStorage.setItem("vault-look", q); return localStorage.getItem("vault-look"); } catch { return null; } })();
if (look !== "safe") import("./vaultcube.js");
const V = look === "safe" ? window.VAULT : null;
const stage = document.getElementById("vault"), canvas = document.getElementById("vault-gl"), overlay = document.getElementById("v-scene");
const wanted = () => innerWidth > 960 && !!stage && stage.offsetParent !== null;
let THREE, RoundedBoxGeometry, FX = null, booting = false;

async function boot() {
  if (booting || !wanted()) return;
  booting = true;
  try {
    THREE = await import("three");
    ({ RoundedBoxGeometry } = await import("three/addons/geometries/RoundedBoxGeometry.js"));
  } catch (err) { console.info("3D scene unavailable; showing the drawn version.", err); return; }
  try {
    const mods = await Promise.all(["EffectComposer", "RenderPass", "GTAOPass", "UnrealBloomPass", "OutputPass", "ShaderPass"].map((n) => import(`three/addons/postprocessing/${n}.js`)));
    FX = Object.assign({}, ...mods);
  } catch (err) { console.info("Post-processing unavailable; rendering directly.", err); }
  start();
}
if (V && stage && canvas && overlay) {
  V.three = { sync: boot, settle() {} };
  addEventListener("resize", boot);
  boot();
}

function start() {
  const { state } = V;
  let renderer;
  try { renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true }); } catch { return; }
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 0.9;
  renderer.outputColorSpace = THREE.SRGBColorSpace;

  const scene = new THREE.Scene();
  /* A photo studio to reflect: a dim room with softboxes, so metal and lacquer pick up strip highlights */
  const studio = new THREE.Scene();
  studio.add(new THREE.Mesh(new THREE.BoxGeometry(44, 26, 44), new THREE.MeshBasicMaterial({ color: 0x3a3733, side: THREE.BackSide })));
  const softbox = (w, h, x, y, z, i) => { const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color: new THREE.Color(i, i * 0.97, i * 0.91), side: THREE.DoubleSide })); m.position.set(x, y, z); m.lookAt(0, 0, 0); studio.add(m); };
  softbox(16, 7, 0, 12, 3, 16); softbox(3, 14, -15, 2, 7, 13); softbox(2.5, 14, 15, 1, 5, 6); softbox(9, 5, -7, 6, 17, 9); softbox(18, 2.5, 0, -4, 17, 2); softbox(3, 9, 9, 3, 18, 4);
  scene.environment = new THREE.PMREMGenerator(renderer).fromScene(studio, 0.03).texture;
  const camera = new THREE.PerspectiveCamera(26, 2, 0.5, 80);

  /* Dimensions, in metres-ish */
  const B = { xL: -2.1, xR: 4.9, yB: -2.2, yT: 2.2, zF: 1.1, depth: 2.2 };
  const D = { x: -0.86, y: 0.12, hole: 0.98, r: 1.2, f: 0.86 }; /* r is the door's own radius; f scales it to the doorway */
  const WIN = { x0: 0.62, x1: 4.62, yT: 2.0, yB: -0.5 }, DIAL = { y: -1.56, s: 1.32 };
  const FLOOR = B.yB - 0.2, WALL = -1.3;
  const TILE = { x: -4.7, dy: 0.68, s: 0.6, z: WALL + 0.07 };
  const PORT = new THREE.Vector3(B.xL, D.y, 0.2);
  const TARGET = new THREE.Vector3(-0.85, -0.1, 0);
  const ENAMEL = { forest: 0x0f5a40, sage: 0x3f6f5c, emerald: 0x0a6a4a, moss: 0x4b6626 };

  /* Materials */
  const noise = (w, h, draw) => { const c = document.createElement("canvas"); c.width = w; c.height = h; draw(c.getContext("2d"), w, h); const t = new THREE.CanvasTexture(c); t.wrapS = t.wrapT = THREE.RepeatWrapping; return t; };
  const lathed = noise(8, 512, (g, w, h) => { for (let y = 0; y < h; y++) { const v = 118 + Math.random() * 60; g.fillStyle = `rgb(${v},${v},${v})`; g.fillRect(0, y, w, 1); } });
  const grainTex = (rx, ry, lo, hi) => { const t = noise(256, 256, (g, w, h) => { const im = g.createImageData(w, h); for (let i = 0; i < im.data.length; i += 4) { const v = lo + Math.random() * (hi - lo); im.data[i] = im.data[i + 1] = im.data[i + 2] = v; im.data[i + 3] = 255; } g.putImageData(im, 0, 0); }); t.repeat.set(rx, ry); return t; };
  const peel = grainTex(6, 4, 120, 150), wear = grainTex(3, 3, 170, 255), plaster = grainTex(40, 20, 96, 160), fibre = grainTex(8, 8, 110, 150);
  const M = {
    enamel: new THREE.MeshPhysicalMaterial({ color: ENAMEL.forest, roughness: 0.3, clearcoat: 1, clearcoatRoughness: 0.03, bumpMap: peel, bumpScale: 0.06 }),
    brass: new THREE.MeshPhysicalMaterial({ color: 0xe6b450, metalness: 1, roughness: 0.2, roughnessMap: wear }),
    steel: new THREE.MeshPhysicalMaterial({ color: 0xc2c8c6, metalness: 1, roughness: 0.26, bumpMap: lathed, bumpScale: 0.8, anisotropy: 0.7 }),
    bolt: new THREE.MeshPhysicalMaterial({ color: 0xc4cac8, metalness: 1, roughness: 0.2, roughnessMap: wear }),
    rubber: new THREE.MeshStandardMaterial({ color: 0x141917, roughness: 0.85 }),
    clear: new THREE.MeshPhysicalMaterial({ color: 0xffffff, transmission: 1, roughness: 0.03, thickness: 0.06, ior: 1.52, specularIntensity: 1, dispersion: 0.25, attenuationColor: new THREE.Color(0xbfe8d6), attenuationDistance: 1.4 }),
    paper: new THREE.MeshStandardMaterial({ color: 0xfffcf4, roughness: 0.95, bumpMap: fibre, bumpScale: 0.25 }),
    tile: new THREE.MeshPhysicalMaterial({ color: 0xdedbd3, roughness: 0.3, clearcoat: 1, clearcoatRoughness: 0.1 }),
    felt: new THREE.MeshStandardMaterial({ color: 0x3a2412, roughness: 0.95 }),
    dark: new THREE.MeshStandardMaterial({ color: 0x22150b, roughness: 0.9 }),
    shelf: new THREE.MeshPhysicalMaterial({ color: 0xffffff, transmission: 0.9, roughness: 0.08, thickness: 0.05 }),
    doc: new THREE.MeshStandardMaterial({ color: 0xd9d5cb, roughness: 0.85 }),
    docLoose: new THREE.MeshStandardMaterial({ color: 0xf6e2ad, roughness: 0.85 }),
    pulse: new THREE.MeshBasicMaterial({ color: 0xffffff, toneMapped: false }),
  };
  const add = (geo, mat, x = 0, y = 0, z = 0, parent = scene, shadow = true) => { const m = new THREE.Mesh(geo, mat); m.position.set(x, y, z); m.castShadow = shadow; m.receiveShadow = true; parent.add(m); return m; };
  const rr = (p, x, y, w, h, r) => { p.moveTo(x + r, y); p.lineTo(x + w - r, y); p.absarc(x + w - r, y + r, r, -Math.PI / 2, 0, false); p.lineTo(x + w, y + h - r); p.absarc(x + w - r, y + h - r, r, 0, Math.PI / 2, false);
    p.lineTo(x + r, y + h); p.absarc(x + r, y + h - r, r, Math.PI / 2, Math.PI, false); p.lineTo(x, y + r); p.absarc(x + r, y + r, r, Math.PI, Math.PI * 1.5, false); return p; };
  const ww = WIN.x1 - WIN.x0, wh = WIN.yT - WIN.yB, wcx = (WIN.x0 + WIN.x1) / 2, wcy = (WIN.yT + WIN.yB) / 2;

  /* Body: one enamel block with the doorway and the window opening cut through it */
  const outline = rr(new THREE.Shape(), B.xL, B.yB, B.xR - B.xL, B.yT - B.yB, 0.24);
  const doorHole = new THREE.Path(); doorHole.absarc(D.x, D.y, D.hole, 0, Math.PI * 2, true); outline.holes.push(doorHole);
  outline.holes.push(rr(new THREE.Path(), WIN.x0, WIN.yB, ww, wh, 0.14));
  const bev = 0.05;
  add(new THREE.ExtrudeGeometry(outline, { depth: B.depth - bev * 2, bevelEnabled: true, bevelThickness: bev, bevelSize: bev, bevelSegments: 5, curveSegments: 64 }), M.enamel, 0, 0, B.zF - B.depth + bev);
  add(new THREE.BoxGeometry(0.8, 0.2, 1.7), M.rubber, B.xL + 1.0, B.yB - 0.1, 0);
  add(new THREE.BoxGeometry(0.8, 0.2, 1.7), M.rubber, B.xR - 1.0, B.yB - 0.1, 0);

  /* Brass: door collar, window frame, cable port */
  const ring = (ro, ri) => { const s = new THREE.Shape(); s.absarc(0, 0, ro, 0, Math.PI * 2, false); const h = new THREE.Path(); h.absarc(0, 0, ri, 0, Math.PI * 2, true); s.holes.push(h); return s; };
  const trim = { depth: 0.07, bevelEnabled: true, bevelThickness: 0.025, bevelSize: 0.025, bevelSegments: 4, curveSegments: 64 };
  add(new THREE.ExtrudeGeometry(ring(D.hole + 0.2, D.hole - 0.01), trim), M.brass, D.x, D.y, B.zF + 0.02);
  const fs = rr(new THREE.Shape(), -ww / 2 - 0.13, -wh / 2 - 0.13, ww + 0.26, wh + 0.26, 0.26);
  fs.holes.push(rr(new THREE.Path(), -ww / 2 + 0.01, -wh / 2 + 0.01, ww - 0.02, wh - 0.02, 0.13));
  const winFrame = add(new THREE.ExtrudeGeometry(fs, trim), M.brass.clone(), wcx, wcy, B.zF + 0.02);
  winFrame.material.emissive = new THREE.Color(0xffa52e); winFrame.material.emissiveIntensity = 0;
  const port = add(new THREE.TorusGeometry(0.11, 0.035, 14, 32), M.brass, PORT.x - 0.01, PORT.y, PORT.z); port.rotation.y = Math.PI / 2;

  /* One window. The dial changes its glass: clear, then frosted, then a paper card drawn down in front of it */
  add(new THREE.CircleGeometry(D.hole + 0.2, 48), M.felt, D.x, D.y, -0.35, scene, false);
  const cDark = new THREE.Color(0x22150b), cPale = new THREE.Color(0xf4f6f1), cClear = new THREE.Color(0xffffff), cFrost = new THREE.Color(0xf2faf6);
  add(new THREE.PlaneGeometry(ww + 0.2, wh + 0.2), M.dark, wcx, wcy, -0.15, scene, false);
  add(new THREE.BoxGeometry(ww + 0.1, wh + 0.1, 0.04), M.clear, wcx, wcy, B.zF - 0.14, scene, false);
  const cardGeo = new THREE.BoxGeometry(ww + 0.1, wh + 0.1, 0.02); cardGeo.translate(0, -(wh + 0.1) / 2, 0);
  const card = add(cardGeo, M.paper, wcx, WIN.yT + 0.05, B.zF - 0.09, scene, false);
  const sheenTex = noise(128, 4, (g, w, h) => { const gr = g.createLinearGradient(0, 0, w, 0); gr.addColorStop(0, "rgba(255,255,255,0)"); gr.addColorStop(0.5, "rgba(255,255,255,1)"); gr.addColorStop(1, "rgba(255,255,255,0)"); g.fillStyle = gr; g.fillRect(0, 0, w, h); });
  const sheen = add(new THREE.PlaneGeometry(0.9, wh * 1.5), new THREE.MeshBasicMaterial({ map: sheenTex, transparent: true, opacity: 0, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false }), wcx, wcy, B.zF - 0.07, scene, false);
  sheen.rotation.z = -0.3; sheen.visible = false;
  const lampWarm = new THREE.PointLight(0xffa24a, 6, 5, 2); lampWarm.position.set(wcx - 1.0, wcy + 0.9, 0.45); scene.add(lampWarm);
  const lampPale = new THREE.PointLight(0xffe9cc, 0, 5, 2); lampPale.position.set(wcx, wcy + 0.4, 0.4); scene.add(lampPale);
  const screw = (x, y, z) => { const g = new THREE.Group(); g.position.set(x, y, z); g.rotation.z = Math.random() * Math.PI; scene.add(g);
    const head = add(new THREE.CylinderGeometry(0.036, 0.04, 0.022, 20), M.brass, 0, 0, 0, g); head.rotation.x = Math.PI / 2; add(new THREE.BoxGeometry(0.056, 0.011, 0.008), M.felt, 0, 0, 0.011, g, false); };
  [[-1, 1], [1, 1], [-1, -1], [1, -1]].forEach(([sx, sy]) => screw(wcx + sx * (ww / 2 + 0.035), wcy + sy * (wh / 2 + 0.035), B.zF + 0.125));
  const dial = new THREE.Group(); dial.position.set(wcx, DIAL.y, B.zF + 0.02); dial.scale.setScalar(DIAL.s); scene.add(dial);
  [[-0.5, 0], [0, 0.5], [0.5, 0]].forEach(([dx, dy]) => { const pin = add(new THREE.SphereGeometry(0.03, 16, 12), M.brass, dx, dy, -0.008, dial); pin.scale.z = 0.5; });
  const dialBase = add(new THREE.CylinderGeometry(0.4, 0.43, 0.05, 64), M.bolt, 0, 0, 0.025, dial); dialBase.rotation.x = Math.PI / 2;
  const knob = new THREE.Group(); knob.position.z = 0.05; dial.add(knob);
  const knobBody = add(new THREE.CylinderGeometry(0.28, 0.31, 0.18, 64), M.brass, 0, 0, 0.09, knob); knobBody.rotation.x = Math.PI / 2;
  for (let i = 0; i < 30; i++) { const a = (i / 30) * Math.PI * 2, rib = add(new THREE.BoxGeometry(0.03, 0.026, 0.15), M.brass, Math.cos(a) * 0.3, Math.sin(a) * 0.3, 0.085, knob); rib.rotation.z = a; }
  add(new THREE.BoxGeometry(0.055, 0.2, 0.02), new THREE.MeshStandardMaterial({ color: 0x1a1208, roughness: 0.5 }), 0, 0.15, 0.19, knob);
  const lampVault = new THREE.PointLight(0xffb866, 0, 5, 2); lampVault.position.set(D.x, D.y + 0.8, 0.55); scene.add(lampVault);
  const shelfY = [D.y - 0.04, D.y - 0.58];
  shelfY.forEach((y) => add(new THREE.BoxGeometry(2.0, 0.03, 0.7), M.shelf, D.x, y, 0.5, scene, false));

  /* Door: turned steel on a hinge, with a brass wheel */
  const pivot = new THREE.Group(); pivot.position.set(D.x - (D.r + 0.04) * D.f, D.y, B.zF + 0.13); pivot.scale.setScalar(D.f); scene.add(pivot);
  const door = new THREE.Group(); door.position.x = D.r + 0.04; pivot.add(door);
  const prof = [[0, 0], [D.r, 0], [D.r, 0.15], [1.06, 0.22], [0.86, 0.22], [0.8, 0.15], [0.4, 0.15], [0.4, 0.25], [0.34, 0.3], [0, 0.3]].map(([r, h]) => new THREE.Vector2(r, h));
  const disc = add(new THREE.LatheGeometry(prof, 128), M.steel, 0, 0, 0, door); disc.rotation.x = Math.PI / 2;
  for (let i = 0; i < 12; i++) { const a = (i / 12) * Math.PI * 2, b = add(new THREE.SphereGeometry(0.06, 20, 14), M.bolt, Math.cos(a) * 0.96, Math.sin(a) * 0.96, 0.225, door); b.scale.z = 0.55; }
  const wheel = new THREE.Group(); wheel.position.z = 0.3; door.add(wheel);
  const shaft = add(new THREE.CylinderGeometry(0.1, 0.12, 0.2, 32), M.brass, 0, 0, 0.1, wheel); shaft.rotation.x = Math.PI / 2;
  add(new THREE.TorusGeometry(0.54, 0.052, 20, 96), M.brass, 0, 0, 0.2, wheel);
  const hub = add(new THREE.SphereGeometry(0.17, 32, 20), M.brass, 0, 0, 0.21, wheel); hub.scale.z = 0.6;
  for (let i = 0; i < 5; i++) { const a = (i / 5) * Math.PI * 2 + Math.PI / 2, sp = add(new THREE.CylinderGeometry(0.036, 0.036, 0.68, 16), M.brass, Math.cos(a) * 0.34, Math.sin(a) * 0.34, 0.2, wheel);
    sp.rotation.z = a - Math.PI / 2; add(new THREE.SphereGeometry(0.085, 24, 16), M.brass, Math.cos(a) * 0.7, Math.sin(a) * 0.7, 0.2, wheel); }
  [0.62, -0.62].forEach((dy) => { add(new THREE.CylinderGeometry(0.07, 0.07, 0.4, 24), M.brass, -0.02, dy, 0.06, pivot); add(new RoundedBoxGeometry(0.26, 0.22, 0.04, 3, 0.018), M.brass, 0.1, dy, 0.17, pivot); });

  /* Light: a soft spot as the key, so it pools on a real wall and floor; the studio fills the rest */
  const key = new THREE.SpotLight(0xfff0dc, 560, 70, 0.6, 1, 2); key.position.set(-9.5, 7.5, 9); key.target.position.set(0.6, -0.5, 0); key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048); key.shadow.bias = -0.0003; key.shadow.normalBias = 0.03; key.shadow.radius = 9; key.shadow.camera.near = 5; key.shadow.camera.far = 45;
  scene.add(key, key.target);
  const wallMat = new THREE.MeshStandardMaterial({ color: 0xf1e3c8, roughness: 0.97, bumpMap: plaster, bumpScale: 0.5 });
  const floorMat = new THREE.MeshStandardMaterial({ color: 0xcbbd9e, roughness: 0.4 });
  const skirtMat = new THREE.MeshStandardMaterial({ color: 0xf7f1e4, roughness: 0.55 });
  const floor = add(new THREE.PlaneGeometry(90, 44), floorMat, 0, FLOOR, 0, scene, false); floor.rotation.x = -Math.PI / 2;
  add(new THREE.PlaneGeometry(90, 44), wallMat, 0, 0, WALL, scene, false);
  add(new THREE.BoxGeometry(90, 0.4, 0.07), skirtMat, 0, FLOOR + 0.2, WALL + 0.035);

  /* Finish: ambient occlusion in the creases, a little glow on highlights, and a faint vignette and grain */
  const LENS = { uniforms: { tDiffuse: { value: null } },
    vertexShader: "varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }",
    fragmentShader: "uniform sampler2D tDiffuse; varying vec2 vUv; float rnd(vec2 p){ return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); } void main(){ vec4 c = texture2D(tDiffuse, vUv); vec2 d = vUv - 0.5; float v = smoothstep(0.62, 0.12, dot(d, d)); c.rgb *= mix(0.84, 1.0, v); c.rgb += (rnd(vUv * vec2(1731.0, 977.0)) - 0.5) * 0.016; gl_FragColor = c; }" };
  let composer = null, fx = false, slow = 0;
  if (FX) try {
    composer = new FX.EffectComposer(renderer, new THREE.WebGLRenderTarget(2, 2, { type: THREE.HalfFloatType, samples: 4 }));
    composer.addPass(new FX.RenderPass(scene, camera));
    const ao = new FX.GTAOPass(scene, camera, 2, 2);
    ao.updateGtaoMaterial({ radius: 0.6, distanceExponent: 1.5, thickness: 1.3, scale: 1.15, samples: 16 }); ao.updatePdMaterial({ lumaPhi: 10, depthPhi: 2, normalPhi: 3, radius: 6, rings: 2, samples: 16 });
    composer.addPass(ao);
    composer.addPass(new FX.UnrealBloomPass(new THREE.Vector2(2, 2), 0.12, 0.5, 2.4));
    composer.addPass(new FX.OutputPass());
    composer.addPass(new FX.ShaderPass(LENS));
    fx = true;
  } catch (err) { composer = null; console.info("Post-processing failed to start; rendering directly.", err); }
  const draw = () => { if (fx) composer.render(); else renderer.render(scene, camera); };

  /* Motion: small springs, so things overshoot a touch and settle */
  function spring(k = 70, c = 12) { return { x: 0, v: 0, t: 0, k, c }; }
  const stepSpring = (s, dt) => { s.v += ((s.t - s.x) * s.k - s.v * s.c) * dt; s.x += s.v * dt; };
  const sDoor = spring(38, 8.5), sWheel = spring(26, 6.5), sLamp = spring(30, 11), glow = spring(), sTier = spring(46, 11), sDial = spring(60, 9), kick = spring(80, 9);
  const fixed = [sDoor, sWheel, sLamp, glow, sTier, sDial, kick];
  const ORDER = { l1: 0, l2: 1, l3: 2 };
  let lastTier = null, sweep = 1, sweepDir = 1;
  let hoverDoor = false, dirty = true, W = 1, H = 1, last = 0, dark = null, palette = null, clock = 0;
  const look = { x: 0, y: 0, tx: 0, ty: 0 };

  /* The vault's own contents: an app tile and cable per channel, and the source documents on the shelves.
     Rebuilt whenever the vault's data changes. */
  const dyn = new THREE.Group(); scene.add(dyn);
  const G = {
    tile: new RoundedBoxGeometry(TILE.s, TILE.s, 0.12, 6, 0.13), tileLogo: new THREE.PlaneGeometry(TILE.s * 0.62, TILE.s * 0.62),
    pulse: new THREE.SphereGeometry(0.05, 16, 12),
    doc: new THREE.BoxGeometry(0.3, 0.38, 0.02), docLogo: new THREE.PlaneGeometry(0.19, 0.19),
  };
  const logos = new Map();
  const logo = (svg) => { const c = document.createElement("canvas"); c.width = c.height = 128; const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; const im = new Image();
    im.onload = () => { c.getContext("2d").drawImage(im, 0, 0, 128, 128); t.needsUpdate = true; dirty = true; };
    im.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" ').replace(/currentColor/g, "#181a1b")); return t; };
  const logoMat = (icon) => { if (!logos.has(icon)) logos.set(icon, new THREE.MeshStandardMaterial({ map: logo(V.icons[icon] || V.icons.gdoc), color: 0x8f8f8f, transparent: true, roughness: 0.9, envMapIntensity: 0.2 })); return logos.get(icon); };
  const own = [];
  let apps = [], docs = [], springs = fixed, sig = null, tileY0 = 0;
  function rebuild() {
    const data = V.data; sig = data.sig; dark = null;
    own.forEach((o) => o.dispose()); own.length = 0; dyn.clear();
    const n = data.channels.length; tileY0 = ((n - 1) / 2) * TILE.dy;
    apps = data.channels.map((c, i) => {
      const y = tileY0 - i * TILE.dy, g = new THREE.Group(); g.position.set(TILE.x, y, TILE.z); dyn.add(g);
      add(G.tile, M.tile, 0, 0, 0, g);
      add(G.tileLogo, logoMat(c.icon), 0, 0, 0.062, g, false);
      const end = PORT.clone().add(new THREE.Vector3(0, (i - (n - 1) / 2) * 0.012, 0));
      const curve = new THREE.CubicBezierCurve3(new THREE.Vector3(TILE.x + TILE.s / 2 - 0.03, y, TILE.z), new THREE.Vector3(TILE.x + 0.9, y - 0.3, TILE.z + 0.5), new THREE.Vector3(PORT.x - 0.85, PORT.y - 0.4, PORT.z + 0.25), end);
      const mat = new THREE.MeshStandardMaterial({ color: 0x888888, roughness: 0.5, transparent: true });
      const tube = new THREE.TubeGeometry(curve, 64, 0.024, 10); own.push(mat, tube);
      add(tube, mat, 0, 0, 0, dyn);
      const pulse = add(G.pulse, M.pulse, 0, 0, 0, dyn, false); pulse.visible = false;
      return { c, g, i, z: TILE.z, curve, mat, pulse, lift: spring() };
    });
    docs = data.docs.map((s, i) => {
      const row = data.docs.filter((x) => x.shelf === s.shelf), k = row.indexOf(s), gap = Math.min(0.36, 1.7 / Math.max(1, row.length));
      const g = new THREE.Group(); g.position.set(D.x + (k - (row.length - 1) / 2) * gap, shelfY[s.shelf] + 0.21, 0.55); g.rotation.x = -0.1; dyn.add(g);
      add(G.doc, s.shelf ? M.docLoose : M.doc, 0, 0, 0, g);
      add(G.docLogo, logoMat(s.icon), 0, 0, 0.011, g, false);
      return { g, y: g.position.y, i, lift: spring() };
    });
    springs = [...fixed, ...apps.map((a) => a.lift), ...docs.map((d) => d.lift)];
    dirty = true;
  }

  function readState() {
    if (V.data.sig !== sig) rebuild();
    const t = V.traced();
    sDoor.t = state.open ? 1 : 0;
    sLamp.t = state.open ? 1 : 0;
    sWheel.t = (hoverDoor ? 0.9 : 0) + (state.active ? 1.7 : 0) + (state.open ? 3.9 : 0);
    glow.t = t.glow ? 1 : 0;
    if (state.dial != null) { sDial.t = -state.dial * Math.PI / 180; sTier.t = (state.dial + 90) / 90; }
    else { sTier.t = { l1: 0, l2: 1, l3: 2 }[state.tier]; sDial.t = { l1: Math.PI / 2, l2: 0, l3: -Math.PI / 2 }[state.tier]; }
    if (lastTier !== state.tier) { /* the level changed: sweep a light across the glass, towards Public or back */
      if (lastTier && !V.still) { sweepDir = ORDER[state.tier] > ORDER[lastTier] ? 1 : -1; sweep = 0; kick.v += 7; }
      lastTier = state.tier;
    }
    const flow = state.open && !state.active; /* an open door shows every channel feeding the vault */
    apps.forEach((a) => { const on = t.chs.has(a.c.id); a.lift.t = on ? 1 : 0; a.on = on; a.flow = on || flow; a.dim = !!state.active && !on; });
    docs.forEach((d) => { d.lift.t = t.docs.has(d.i) ? 1 : 0; });
    const isDark = document.body.classList.contains("dark"), pal = document.body.dataset.palette || "forest";
    if (isDark !== dark || pal !== palette) {
      dark = isDark; palette = pal; dirty = true;
      key.intensity = dark ? 340 : 640; scene.environmentIntensity = dark ? 0.26 : 0.55;
      wallMat.color.set(dark ? 0x23282a : 0xcdc0a6); floorMat.color.set(dark ? 0x141716 : 0xa39474); skirtMat.color.set(dark ? 0x2f3532 : 0xddd2ba);
      M.enamel.color.set(ENAMEL[pal] ?? ENAMEL.forest);
      apps.forEach((a) => a.mat.color.set(a.c.ink ? (dark ? 0xf2ede2 : 0x1b1b1b) : a.c.c));
    }
  }
  function step(dt) {
    clock += dt;
    springs.forEach((s) => stepSpring(s, dt));
    pivot.rotation.y = -1.92 * sDoor.x;
    wheel.rotation.z = -sWheel.x;
    lampVault.intensity = 9 * Math.max(0, sLamp.x);
    winFrame.material.emissiveIntensity = 0.4 * Math.max(0, glow.x) + 0.35 * Math.max(0, kick.x);
    if (sweep < 1) {
      sweep = Math.min(1, sweep + dt / 0.6); const e = sweep * sweep * (3 - 2 * sweep);
      sheen.position.x = WIN.x0 - 0.6 + (ww + 1.2) * (sweepDir > 0 ? e : 1 - e); sheen.material.opacity = Math.sin(Math.PI * sweep) * 0.5;
    }
    sheen.visible = sweep < 1;
    const g1 = Math.min(1, Math.max(0, sTier.x)), g2 = Math.min(1, Math.max(0, sTier.x - 1));
    M.clear.roughness = 0.03 + 0.6 * g1; M.clear.thickness = 0.06 + 0.45 * g1; M.clear.color.lerpColors(cClear, cFrost, g1);
    M.dark.color.lerpColors(cDark, cPale, g1); lampWarm.intensity = 3.2 * (1 - g1); lampPale.intensity = 9 * g1;
    card.visible = g2 > 0.01; card.scale.y = Math.max(0.01, g2);
    knob.rotation.z = sDial.x;
    apps.forEach((a) => { a.g.position.z = a.z + 0.14 * a.lift.x; a.g.scale.setScalar(1 + 0.08 * a.lift.x); a.mat.opacity = a.dim ? 0.2 : 1; a.mat.emissive.set(a.on ? a.mat.color : 0x000000); a.mat.emissiveIntensity = a.on ? 0.55 : 0;
      a.pulse.visible = a.flow && !V.still; if (a.pulse.visible) a.pulse.position.copy(a.curve.getPointAt((clock * 0.6 + a.i * 0.17) % 1)); });
    docs.forEach((d) => { d.g.position.y = d.y + 0.07 * d.lift.x; d.g.rotation.z = -0.08 * d.lift.x; });
    const lx = look.x, ly = look.y; look.x += (look.tx - look.x) * Math.min(1, dt * 4); look.y += (look.ty - look.y) * Math.min(1, dt * 4);
    const moved = Math.abs(look.x - lx) + Math.abs(look.y - ly) > 1e-4;
    if (moved || Math.abs(sDoor.v) > 1e-3) dirty = true;
    camera.position.set(TARGET.x - 3.3 + look.x * 1.1, 2.5 + look.y * 0.6, camera.userData.d * (1 - 0.012 * kick.x)); camera.lookAt(TARGET);
    return moved || sweep < 1 || apps.some((a) => a.pulse.visible) || springs.some((sp) => Math.abs(sp.v) > 0.002 || Math.abs(sp.t - sp.x) > 0.002);
  }

  /* Put the page's own controls where the model is */
  const v = new THREE.Vector3();
  const px = (x, y, z) => { v.set(x, y, z).project(camera); return [(v.x + 1) / 2 * W, (1 - v.y) / 2 * H]; };
  const box = (el, x0, y0, x1, y1) => { if (el) Object.assign(el.style, { left: x0 + "px", top: y0 + "px", width: x1 - x0 + "px", height: y1 - y0 + "px" }); };
  const at = (el, x, y) => { if (el) Object.assign(el.style, { left: x + "px", top: y + "px" }); };
  function place() {
    dirty = false; scene.updateMatrixWorld();
    const [ax] = px(WIN.x0, WIN.yT, B.zF), [bx] = px(WIN.x1, WIN.yT, B.zF);
    overlay.style.setProperty("--k", Math.max(0.7, Math.min(1.25, (bx - ax) / 300)).toFixed(3));
    const [wx0, wy0] = px(WIN.x0, WIN.yT, B.zF), [wx1, wy1] = px(WIN.x1, WIN.yB, B.zF); box(overlay.querySelector(".win"), wx0, wy0, wx1, wy1);
    const kr = 0.44 * DIAL.s, lr = 0.68 * DIAL.s;
    const [kx0, ky0] = px(wcx - kr, DIAL.y + kr, B.zF), [kx1, ky1] = px(wcx + kr, DIAL.y - kr, B.zF); box(overlay.querySelector(".knob"), kx0, ky0, kx1, ky1);
    [[wcx - lr, DIAL.y, "translate(-100%, -50%)"], [wcx, DIAL.y + lr * 0.9, "translate(-50%, -50%)"], [wcx + lr, DIAL.y, "translate(0, -50%)"]].forEach(([x, y, tf], i) => {
      const el = overlay.querySelectorAll(".stop")[i]; if (!el) return; const [sx, sy] = px(x, y, B.zF); Object.assign(el.style, { left: sx + "px", top: sy + "px", transform: tf }); });
    at(overlay.querySelector(".tag"), ...px(D.x, D.y - D.hole - 0.4, B.zF));
    let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    for (let i = 0; i < 16; i++) { const a = (i / 16) * Math.PI * 2; v.set(Math.cos(a) * D.r, Math.sin(a) * D.r, 0.15).applyMatrix4(door.matrixWorld).project(camera);
      const X = (v.x + 1) / 2 * W, Y = (1 - v.y) / 2 * H; x0 = Math.min(x0, X); y0 = Math.min(y0, Y); x1 = Math.max(x1, X); y1 = Math.max(y1, Y); }
    box(overlay.querySelector(".door"), x0, y0, x1, y1);
    docs.forEach((d) => { const p = d.g.position, [dx0, dy0] = px(p.x - 0.17, d.y + 0.21, p.z), [dx1, dy1] = px(p.x + 0.17, d.y - 0.21, p.z); box(overlay.querySelector(`.docb[data-vdoc="${d.i}"]`), dx0, dy0, dx1, dy1); });
    overlay.querySelectorAll(".shelf small").forEach((el, i) => at(el, ...px(D.x, shelfY[i] + 0.47, 0.55)));
    const [rx, r0] = px(TILE.x + TILE.s / 2, tileY0, TILE.z), [lx2, r1] = px(TILE.x - TILE.s / 2, tileY0 - TILE.dy, TILE.z), col = overlay.querySelector(".apps");
    col.style.setProperty("--row", (r1 - r0).toFixed(1) + "px"); col.style.setProperty("--tile", (rx - lx2).toFixed(1) + "px");
    Object.assign(col.style, { left: rx - 300 + "px", top: r0 - (r1 - r0) / 2 + "px" });
  }

  function resize() {
    const r = stage.getBoundingClientRect(); W = Math.max(1, r.width); H = Math.max(1, r.height);
    renderer.setSize(W, H, false); if (composer) { composer.setPixelRatio(renderer.getPixelRatio()); composer.setSize(W, H); } camera.aspect = W / H;
    camera.userData.d = Math.max(12.3 / (camera.aspect * 0.4617), 6.6 / 0.4617); camera.updateProjectionMatrix(); dirty = true;
  }
  function frame(now) {
    const dt = Math.min(0.05, Math.max(0.001, (now - last) / 1000 || 0.016)); last = now;
    readState(); const busy = step(dt);
    /* Nothing moving: nothing redrawn. A slow machine drops the finishing passes. */
    if (busy || dirty) { draw(); slow = dt > 0.045 ? slow + 1 : 0; if (fx && slow > 25) { fx = false; renderer.setPixelRatio(1); resize(); } }
    if (dirty) place();
  }
  function settle() { readState(); for (let i = 0; i < 300; i++) step(1 / 60); dirty = true; draw(); place(); }
  function refresh() { if (V.still) settle(); else { readState(); draw(); place(); } }
  function mode() {
    const on = wanted();
    if (on === stage.classList.contains("three")) { if (on) refresh(); return; }
    stage.classList.toggle("three", on);
    if (on) { resize(); settle(); renderer.setAnimationLoop(frame); }
    else { renderer.setAnimationLoop(null); overlay.querySelectorAll("[style]").forEach((el) => el.removeAttribute("style")); overlay.removeAttribute("style"); V.render(); }
  }
  V.three = { sync: mode, settle };
  addEventListener("resize", mode);
  new ResizeObserver(() => { if (stage.classList.contains("three")) { resize(); refresh(); } }).observe(stage);
  stage.addEventListener("pointermove", (e) => { if (V.still) return; const r = stage.getBoundingClientRect(); look.tx = ((e.clientX - r.left) / r.width - 0.5) * 2; look.ty = -((e.clientY - r.top) / r.height - 0.5) * 2; });
  stage.addEventListener("pointerleave", () => { look.tx = look.ty = 0; });
  const doorBtn = document.getElementById("v-door");
  ["pointerenter", "focus"].forEach((ev) => doorBtn.addEventListener(ev, () => { hoverDoor = true; }));
  ["pointerleave", "blur"].forEach((ev) => doorBtn.addEventListener(ev, () => { hoverDoor = false; }));
  mode();
}
