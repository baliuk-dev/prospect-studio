/* Demo Studio 2.0 — scene runtime, build 2 (vendor three 0.187.1 of the library: Three.js 0.187.0
   + the presets projector and glass). scenes/index.js stays the entry of the locked build 1
   (vendor three 0.187.0, projector only) and is never edited: noir-cinema 1.0.0 keeps it.
   window.PSScenes.mount(canvas, preset, params, hooks) -> handle { start, stop, dispose, info }

   Same contract as build 1, plus: every preset normalises its own parameters, the shaders are
   compiled before the first frame (renderer.compile, so the first frame is not a stall), the
   preset gets the canvas (it may read a layout hint of the page from its CSS) and the pointer
   ({x, y} in -0.5..0.5, active once it moved over the page; fine pointers only) and may name the
   point the camera looks at; the first 1.5 s after a (re)start are not measured.

   Quality: "auto" picks "high" for a fine pointer, a wide screen and DPR <= 2, otherwise "low";
   it is then measured: below 40 fps "high" drops to "low"; "low" below 22 fps twice in a row
   gives up (hooks.onFallback("slow")) and the page keeps its poster. Nothing here loads from
   the network: presets are procedural (geometry + shaders), colours come from the page. */
import { PerspectiveCamera, REVISION, Scene, Vector3, WebGLRenderer } from "three";
import { glass, glassParams } from "./presets/glass.js";
import { projector } from "./presets/projector.js";

const clamp = (v, lo, hi, d) => (typeof v === "number" && Number.isFinite(v) ? Math.min(hi, Math.max(lo, v)) : d);
const PRESETS = {
  projector: { build: projector, camera: [0, 0, 8], fov: 40, lookAt: new Vector3(0, -0.3, 0), drift: [0.5, 0.3],
               params: (raw) => ({ beam: clamp(raw.beam, 0, 1, 0.7), dust: clamp(raw.dust, 0, 1, 0.6),
                                   speed: clamp(raw.speed, 0, 1, 0.4), sweep: raw.sweep !== false }) },
  glass: { build: glass, camera: [0, 0, 8], fov: 40, lookAt: new Vector3(0, 0, 0), drift: [0.35, 0.22], params: glassParams },
};
const SPEED = { subtle: 0.6, normal: 1, expressive: 1.4 };
const WARMUP = 1500;   // ms after (re)start not measured: fonts, photos and the intro of the page still load

function pickQuality(requested) {
  if (requested === "high" || requested === "low") return requested;
  const fine = window.matchMedia && window.matchMedia("(pointer: fine)").matches;
  return fine && window.innerWidth >= 900 && (window.devicePixelRatio || 1) <= 2 ? "high" : "low";
}

function mount(canvas, presetName, raw = {}, hooks = {}) {
  const def = PRESETS[presetName];
  if (!def) throw new Error(`unknown scene preset ${presetName}`);
  const colors = (Array.isArray(raw.colors) ? raw.colors : []).filter((c) => /^#[0-9a-f]{6}$/i.test(c));
  const params = def.params(raw);
  params.speed *= SPEED[raw.intensity] || 1;
  params.colors = colors.length ? colors : ["#e0a458", "#7a2e1f", "#f3ece4"];
  let quality = pickQuality(raw.quality);
  const renderer = new WebGLRenderer({ canvas, antialias: quality === "high", alpha: true, powerPreference: "high-performance" });
  renderer.setClearColor(0x000000, 0);
  const gl = renderer.getContext();
  const debug = gl.getExtension("WEBGL_debug_renderer_info");
  const gpu = String(gl.getParameter(debug ? debug.UNMASKED_RENDERER_WEBGL : gl.RENDERER));
  const scene = new Scene();
  const camera = new PerspectiveCamera(def.fov, 1, 0.1, 60);
  camera.position.set(...def.camera);
  const preset = def.build({ scene, camera, params, quality, canvas });
  const target = preset.lookAt || def.lookAt;

  const applyQuality = () => {
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, quality === "high" ? 2 : 1));
    preset.setQuality(quality);
    resize();
  };
  function resize() {
    const w = canvas.clientWidth || 1;
    const h = canvas.clientHeight || 1;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  const ro = new ResizeObserver(resize);
  ro.observe(canvas);

  const pointer = { x: 0, y: 0, active: false };
  const onPointer = (e) => {
    pointer.x = e.clientX / window.innerWidth - 0.5; pointer.y = e.clientY / window.innerHeight - 0.5; pointer.active = true;
  };
  if (window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches) {
    window.addEventListener("pointermove", onPointer, { passive: true });
  }

  let raf = 0; let running = false; let lost = false; let disposed = false; let last = 0; let t = 0; let frames = 0;
  let windowStart = 0; let windowFrames = 0; let slowWindows = 0; let lastFps = 0; let degraded = false; let compileMs = 0;
  function frame(now) {
    if (!running) return;
    raf = window.requestAnimationFrame(frame);
    const dt = last ? Math.min(0.05, (now - last) / 1000) : 0;
    last = now; t += dt * (0.35 + params.speed);
    camera.position.x += (def.camera[0] + pointer.x * def.drift[0] - camera.position.x) * 0.03;
    camera.position.y += (def.camera[1] - pointer.y * def.drift[1] - camera.position.y) * 0.03;
    camera.lookAt(target);
    preset.update(t, camera, pointer);
    renderer.render(scene, camera);
    frames += 1; windowFrames += 1;
    if (frames === 1 && hooks.onFirstFrame) hooks.onFirstFrame();
    if (!windowStart) windowStart = now + WARMUP;
    if (now < windowStart) windowFrames = 0;                           // the page is still opening: not a measure
    else if (now - windowStart >= 2000) {
      lastFps = (windowFrames * 1000) / (now - windowStart);
      windowStart = now; windowFrames = 0;
      if (quality === "high" && lastFps < 40) { quality = "low"; degraded = true; applyQuality(); }
      else if (quality === "low" && lastFps < 22) {
        slowWindows += 1;
        if (slowWindows >= 2 && hooks.onFallback) { handle.stop(); hooks.onFallback("slow"); }
      } else slowWindows = 0;
    }
  }
  canvas.addEventListener("webglcontextlost", (e) => {
    e.preventDefault(); lost = true; running = false; window.cancelAnimationFrame(raf);
    if (!disposed && hooks.onFallback) hooks.onFallback("context-lost");   // our own dispose() also loses it
  });
  const handle = {
    start() { if (!running && !lost) { running = true; last = 0; windowStart = 0; windowFrames = 0; raf = window.requestAnimationFrame(frame); } },
    stop() { running = false; window.cancelAnimationFrame(raf); },
    dispose() {
      if (disposed) return;
      disposed = true;
      handle.stop(); ro.disconnect(); window.removeEventListener("pointermove", onPointer);
      preset.dispose();
      scene.traverse((o) => { if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); });
      renderer.dispose(); renderer.forceContextLoss();
    },
    info() {
      return { preset: presetName, quality, degraded, frames, fps: Math.round(lastFps * 10) / 10, gpu, three: REVISION,
               dpr: renderer.getPixelRatio(), calls: renderer.info.render.calls, points: renderer.info.render.points,
               triangles: renderer.info.render.triangles, compile_ms: compileMs, build: 2 };
    },
  };
  applyQuality();
  const c0 = performance.now();
  renderer.compile(scene, camera);                                     // shaders ready before the first frame
  compileMs = Math.round(performance.now() - c0);
  handle.start();
  return handle;
}

window.PSScenes = { version: "2", three: REVISION, presets: Object.keys(PRESETS), mount };
