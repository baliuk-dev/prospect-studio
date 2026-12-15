/* aurora-glass: soft glass forms floating in an aurora.
   Three large blobs and a few droplets on slow orbits. Each one is a sphere deformed in the
   vertex shader by 3D noise ("breathing" liquid glass, normals from the deformed surface).
   The fragment shader is the glass: it refracts and reflects an analytic aurora built from the
   page palette (with a little dispersion: R, G and B bend differently), adds a thin-film shimmer
   at grazing angles, a key light and a light that follows the cursor. No transmission render
   pass, no textures, no environment map: one small shader, so the first frame comes fast and
   the cost does not grow with the screen behind the glass. The composition sits to the right
   of the hero text on wide screens and above it on narrow ones; scrolling the first screen
   lifts the forms and lets them drift apart; with --ps-scene-around: 1 on the canvas (a photo in the
   middle) the forms move around a free centre. Everything is procedural. */
import { Color, Group, Mesh, ShaderMaterial, SphereGeometry, Vector3 } from "three";

const clamp = (v, lo, hi, d) => (typeof v === "number" && Number.isFinite(v) ? Math.min(hi, Math.max(lo, v)) : d);

export function glassParams(raw) {
  return {
    refraction: clamp(raw.refraction, 0, 1, 0.6), shimmer: clamp(raw.shimmer, 0, 1, 0.55),
    speed: clamp(raw.speed, 0, 1, 0.35), cursor: raw.cursor_light !== false,
  };
}

// Ashima / Stefan Gustavson simplex noise (MIT), as used across WebGL demos.
const NOISE = `
vec3 m289(vec3 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
vec4 m289(vec4 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
vec4 permute(vec4 x) { return m289(((x * 34.0) + 10.0) * x); }
vec4 taylorInvSqrt(vec4 r) { return 1.79284291400159 - 0.85373472095314 * r; }
float snoise(vec3 v) {
  const vec2 C = vec2(1.0 / 6.0, 1.0 / 3.0);
  const vec4 D = vec4(0.0, 0.5, 1.0, 2.0);
  vec3 i = floor(v + dot(v, C.yyy));
  vec3 x0 = v - i + dot(i, C.xxx);
  vec3 g = step(x0.yzx, x0.xyz);
  vec3 l = 1.0 - g;
  vec3 i1 = min(g.xyz, l.zxy);
  vec3 i2 = max(g.xyz, l.zxy);
  vec3 x1 = x0 - i1 + C.xxx;
  vec3 x2 = x0 - i2 + C.yyy;
  vec3 x3 = x0 - D.yyy;
  i = m289(i);
  vec4 p = permute(permute(permute(i.z + vec4(0.0, i1.z, i2.z, 1.0)) + i.y + vec4(0.0, i1.y, i2.y, 1.0)) + i.x + vec4(0.0, i1.x, i2.x, 1.0));
  float n_ = 0.142857142857;
  vec3 ns = n_ * D.wyz - D.xzx;
  vec4 j = p - 49.0 * floor(p * ns.z * ns.z);
  vec4 x_ = floor(j * ns.z);
  vec4 y_ = floor(j - 7.0 * x_);
  vec4 x = x_ * ns.x + ns.yyyy;
  vec4 y = y_ * ns.x + ns.yyyy;
  vec4 h = 1.0 - abs(x) - abs(y);
  vec4 b0 = vec4(x.xy, y.xy);
  vec4 b1 = vec4(x.zw, y.zw);
  vec4 s0 = floor(b0) * 2.0 + 1.0;
  vec4 s1 = floor(b1) * 2.0 + 1.0;
  vec4 sh = -step(h, vec4(0.0));
  vec4 a0 = b0.xzyw + s0.xzyw * sh.xxyy;
  vec4 a1 = b1.xzyw + s1.xzyw * sh.zzww;
  vec3 p0 = vec3(a0.xy, h.x);
  vec3 p1 = vec3(a0.zw, h.y);
  vec3 p2 = vec3(a1.xy, h.z);
  vec3 p3 = vec3(a1.zw, h.w);
  vec4 norm = taylorInvSqrt(vec4(dot(p0, p0), dot(p1, p1), dot(p2, p2), dot(p3, p3)));
  p0 *= norm.x; p1 *= norm.y; p2 *= norm.z; p3 *= norm.w;
  vec4 m = max(0.5 - vec4(dot(x0, x0), dot(x1, x1), dot(x2, x2), dot(x3, x3)), 0.0);
  m = m * m;
  return 105.0 * dot(m * m, vec4(dot(p0, x0), dot(p1, x1), dot(p2, x2), dot(p3, x3)));
}`;

const VERTEX = `${NOISE}
uniform float uTime; uniform float uWobble; uniform float uSeed;
varying vec3 vN; varying vec3 vWorld;
vec3 shape(vec3 p) {
  float n = snoise(p * 0.8 + vec3(uSeed, uTime * 0.16, uSeed * 0.7)) * 0.75
          + snoise(p * 1.7 + vec3(uTime * 0.21, uSeed, -uTime * 0.12)) * 0.1;
  return p * (1.0 + uWobble * n);
}
void main() {
  vec3 n = normalize(position);
  vec3 t = normalize(cross(n, abs(n.y) < 0.98 ? vec3(0.0, 1.0, 0.0) : vec3(1.0, 0.0, 0.0)));
  vec3 b = cross(n, t);
  vec3 p0 = shape(n);
  vec3 p1 = shape(normalize(n + t * 0.012));
  vec3 p2 = shape(normalize(n + b * 0.012));
  vec4 world = modelMatrix * vec4(p0, 1.0);
  vWorld = world.xyz;
  vN = normalize(mat3(modelMatrix) * cross(p1 - p0, p2 - p0));
  gl_Position = projectionMatrix * viewMatrix * world;
}`;

const FRAGMENT = `
uniform vec3 uA; uniform vec3 uB; uniform vec3 uC; uniform vec3 uLight;
uniform float uTime; uniform float uRefract; uniform float uShimmer; uniform float uDark;
uniform float uLightOn; uniform float uOpacity;
varying vec3 vN; varying vec3 vWorld;
vec3 aurora(vec3 d) {
  float y = d.y * 0.5 + 0.5;
  float x = atan(d.x, -d.z);
  float b1 = sin(x * 1.7 + y * 3.4 + uTime * 0.13) * 0.5 + 0.5;
  float b2 = sin(x * 2.9 - y * 4.6 - uTime * 0.09 + 1.7) * 0.5 + 0.5;
  vec3 c = mix(uA, uB, smoothstep(0.15, 0.85, b1));
  c = mix(c, uC, b2 * 0.45);
  vec3 sky = mix(vec3(1.0), uC, 0.25);
  return mix(c, sky, smoothstep(0.62, 1.0, y) * (0.55 - 0.45 * uDark));
}
vec3 film(float c) {                                       // thin-film interference, ~380 nm layer
  float d = 2.0 * 1.33 * 380.0 * c;
  return 0.5 + 0.5 * cos(6.28318 * (d / vec3(650.0, 532.0, 450.0)));
}
void main() {
  vec3 N = normalize(vN);
  vec3 V = normalize(cameraPosition - vWorld);
  float c = clamp(dot(N, V), 0.0, 1.0);
  float F = 0.04 + 0.96 * pow(1.0 - c, 5.0);
  float k = 0.18 + 0.32 * uRefract;
  vec3 refr = vec3(aurora(refract(-V, N, 1.0 / (1.0 + k))).r, aurora(refract(-V, N, 1.0 / (1.0 + k * 1.08))).g,
                   aurora(refract(-V, N, 1.0 / (1.0 + k * 1.16))).b);
  vec3 col = mix(refr, aurora(reflect(-V, N)), F);
  float edge = pow(1.0 - c, 1.6);
  col = mix(col, col * film(c) * 1.7, uShimmer * (0.2 + 0.8 * edge));
  vec3 H1 = normalize(normalize(vec3(-0.45, 0.85, 0.55)) + V);
  float s1 = pow(max(dot(N, H1), 0.0), 80.0);
  vec3 H2 = normalize(normalize(uLight - vWorld) + V);
  float s2 = pow(max(dot(N, H2), 0.0), 160.0) * uLightOn;
  float glow = pow(max(dot(N, normalize(uLight - vWorld)), 0.0), 3.0) * uLightOn * 0.12;
  col += s1 * 0.85 + s2 * 1.3 + glow;
  float a = clamp(0.34 + 0.5 * pow(1.0 - c, 2.2) + s1 + s2 + 0.12 * uDark, 0.0, 1.0) * uOpacity;
  vec4 o = linearToOutputTexel(vec4(min(col, vec3(1.0)), 1.0));
  gl_FragColor = vec4(o.rgb * a, a);
}`;

// x, y, z, radius, wobble, orbit radius, orbit speed, phase — composition of a wide screen
const FORMS = [
  [2.15, 0.35, 0, 1.55, 0.2, 0.18, 0.21, 0.0],
  [3.55, -1.35, -1.2, 0.95, 0.26, 0.24, 0.27, 2.1],
  [0.95, -1.75, 0.9, 0.62, 0.3, 0.2, 0.33, 4.0],
];
// the same forms around a free middle (a photo capsule at about x 1.2..3.8, y -1.8..1.8)
const FORMS_AROUND = [
  [4.35, 1.55, -1.6, 1.3],
  [0.85, -1.45, 0.8, 0.78],
  [1.05, 1.75, -0.4, 0.5],
];
const DROPS = [
  [3.7, 1.75, 0.6, 0.2], [1.25, 1.55, -0.6, 0.15], [4.45, -0.1, 0.4, 0.13], [2.6, -2.4, 0.6, 0.17], [0.2, 0.6, -1.4, 0.12],
];
const SEGMENTS = { high: [160, 120, 48, 32], low: [72, 54, 28, 20] };

export function glass({ scene, params, quality, canvas }) {
  const A = new Color(params.colors[0]);
  const B = new Color(params.colors[1] || params.colors[0]);
  const ink = new Color(params.colors[2] || "#ffffff");
  const dark = ink.r + ink.g + ink.b > 1.5 ? 1 : 0;                    // light text = a dark palette
  const C = A.clone().lerp(B, 0.5).lerp(new Color(dark ? "#3a2a8c" : "#ffd9c7"), 0.45);
  const light = new Vector3(3, 2, 4);
  const materials = [];
  const material = (seed, wobble, opacity) => {
    const m = new ShaderMaterial({
      transparent: true, premultipliedAlpha: true, depthWrite: true,
      uniforms: { uTime: { value: 0 }, uWobble: { value: wobble }, uSeed: { value: seed }, uA: { value: A }, uB: { value: B },
                  uC: { value: C }, uLight: { value: light }, uRefract: { value: params.refraction }, uShimmer: { value: params.shimmer },
                  uDark: { value: dark }, uLightOn: { value: 1 }, uOpacity: { value: opacity } },
      vertexShader: VERTEX, fragmentShader: FRAGMENT,
    });
    materials.push(m);
    return m;
  };
  const geos = {};
  const build = (q) => {
    const [w, h, dw, dh] = SEGMENTS[q];
    return { big: new SphereGeometry(1, w, h), drop: new SphereGeometry(1, dw, dh) };
  };
  geos.current = build(quality);
  geos.quality = quality;

  const rig = new Group();
  const forms = FORMS.map(([x, y, z, r, wobble, orbit, speed, phase], i) => {
    const mesh = new Mesh(geos.current.big, material(i * 7.3 + 1.1, wobble, 1));
    mesh.scale.setScalar(r);
    mesh.userData = { home: new Vector3(x, y, z), orbit, speed, phase, r };
    rig.add(mesh);
    return mesh;
  });
  const drops = DROPS.map(([x, y, z, r], i) => {
    const mesh = new Mesh(geos.current.drop, material(i * 3.1 + 20, 0.12, 0.9));
    mesh.scale.setScalar(r);
    mesh.userData = { home: new Vector3(x, y, z), orbit: 0.35 + i * 0.07, speed: 0.4 + i * 0.05, phase: i * 1.3, r };
    rig.add(mesh);
    return mesh;
  });
  scene.add(rig);

  // The page may ask the forms to leave the middle of their area free (a photo lies there):
  // --ps-scene-around: 1 on the canvas. Read when the shape of the canvas changes, not per frame.
  let shape = "";
  let lastAspect = 0;
  const layout = (aspect) => {
    if (aspect === lastAspect) return;
    lastAspect = aspect;
    const n = aspect < 1.05;
    const around = !!canvas && window.getComputedStyle(canvas).getPropertyValue("--ps-scene-around").trim() === "1";
    const key = `${n}|${around}`;
    if (key === shape) return;
    shape = key;
    const homes = around ? FORMS_AROUND : FORMS;
    forms.forEach((m, i) => { const [x, y, z, r] = homes[i]; m.userData.home.set(x, y, z); m.userData.r = r; });
    rig.position.set(n ? -2.15 : 0, n ? 1.55 : 0, n ? -1.5 : 0);         // above the text on a phone, to the right on a desktop
    rig.scale.setScalar(n ? 0.72 : 1);
  };
  const tmp = new Vector3();
  return {
    lookAt: new Vector3(0, 0, 0),
    update(t, camera, pointer) {
      layout(camera.aspect);
      const scroll = Math.min(1, Math.max(0, (window.scrollY || 0) / Math.max(1, window.innerHeight)));
      const breath = 1 + Math.sin(t * 0.6) * 0.035;
      forms.forEach((m, i) => {
        const d = m.userData;
        const a = t * d.speed + d.phase;
        tmp.set(Math.cos(a) * d.orbit, Math.sin(a * 1.3) * d.orbit * 0.8, Math.sin(a) * d.orbit * 0.5);
        m.position.copy(d.home).add(tmp);
        m.position.x += (i - 1) * scroll * 0.9;                            // drift apart while the hero scrolls away
        m.position.y += scroll * (1.4 + i * 0.5);
        m.rotation.set(t * 0.07 * (i + 1), t * 0.05 * (i + 2), 0);
        m.scale.setScalar(d.r * (i === 0 ? breath : 2 - breath));
        m.material.uniforms.uTime.value = t + i * 10;
      });
      drops.forEach((m, i) => {
        const d = m.userData;
        const a = t * d.speed * 0.6 + d.phase;
        m.position.set(d.home.x + Math.cos(a) * d.orbit, d.home.y + Math.sin(a) * d.orbit * 0.6 + scroll * 2, d.home.z + Math.sin(a * 0.7) * 0.4);
        m.material.uniforms.uTime.value = t;
      });
      if (params.cursor && pointer.active) {
        light.set(pointer.x * 10, -pointer.y * 6, 4);                          // world space, like vWorld
      } else {
        light.set(Math.cos(t * 0.25) * 4 + 2, Math.sin(t * 0.18) * 2.5 + 1, 4);   // a slow sweep when nobody points
      }
    },
    setQuality(q) {
      if (q === geos.quality) return;
      geos.quality = q;
      const next = build(q);
      forms.forEach((m) => { m.geometry = next.big; });
      drops.forEach((m) => { m.geometry = next.drop; });
      geos.current.big.dispose(); geos.current.drop.dispose();
      geos.current = next;
    },
    dispose() { geos.current.big.dispose(); geos.current.drop.dispose(); materials.forEach((m) => m.dispose()); },
  };
}
