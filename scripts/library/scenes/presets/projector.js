/* noir-cinema: the beam of a film projector cutting through a dark room.
   A volumetric cone of light (additive shader: brighter near the lens and along the axis,
   gentle flicker, faint film-gate stripes), dust drifting inside the beam that only glows
   where the light is, slow embers in the dark, a soft lens glow and an optional slow sweep.
   Everything is procedural; colours come from the page palette. */
import {
  AdditiveBlending, BufferGeometry, Color, ConeGeometry, DoubleSide, Float32BufferAttribute, Group, Mesh,
  PlaneGeometry, Points, Quaternion, ShaderMaterial, Vector3,
} from "three";

const MAX = { dust: 3600, embers: 700 };
const COUNT = { high: { dust: 3600, embers: 700 }, low: { dust: 1200, embers: 220 } };

export function projector({ scene, params }) {
  const accent = new Color(params.colors[0]);
  const ember = new Color(params.colors[1] || params.colors[0]);
  const warm = new Color(params.colors[2] || "#f3ece4").lerp(accent, 0.35);
  const H = 12;
  const R = 3.6;
  const source = new Vector3(-5.2, 3.9, -2.5);
  const target = new Vector3(2.2, -1.6, 0.4);
  const rig = new Group();
  rig.position.copy(source);
  const baseDir = target.clone().sub(source).normalize();
  rig.quaternion.copy(new Quaternion().setFromUnitVectors(new Vector3(0, -1, 0), baseDir));
  scene.add(rig);

  const coneGeo = new ConeGeometry(R, H, 72, 1, true);
  coneGeo.translate(0, -H / 2, 0);                                  // apex (the lens) at the origin
  const beamMat = new ShaderMaterial({
    transparent: true, depthWrite: false, blending: AdditiveBlending, side: DoubleSide,
    uniforms: { uColor: { value: warm }, uIntensity: { value: params.beam }, uTime: { value: 0 } },
    vertexShader: `varying vec2 vUv; varying vec3 vN; varying vec3 vV;
      void main() { vUv = uv; vec4 mv = modelViewMatrix * vec4(position, 1.0);
        vN = normalize(normalMatrix * normal); vV = normalize(-mv.xyz); gl_Position = projectionMatrix * mv; }`,
    fragmentShader: `uniform vec3 uColor; uniform float uIntensity; uniform float uTime;
      varying vec2 vUv; varying vec3 vN; varying vec3 vV;
      void main() {
        float along = vUv.y;                                         // 1 at the lens, 0 at the far end
        float fall = pow(along, 1.5) * 0.85 + 0.15 * along;
        float facing = abs(dot(normalize(vN), normalize(vV)));
        float flick = 0.92 + 0.05 * sin(uTime * 21.0) + 0.03 * sin(uTime * 57.0);
        float gate = 0.88 + 0.12 * sin(vUv.x * 46.0 + uTime * 0.4);
        float a = uIntensity * fall * pow(facing, 2.4) * flick * gate * 0.42;
        gl_FragColor = vec4(uColor * a, a);
      }`,
  });
  const beam = new Mesh(coneGeo, beamMat);
  rig.add(beam);

  // Dust inside the cone (cone-local coordinates: y from 0 to -H, radius grows with depth).
  const dustPos = new Float32Array(MAX.dust * 3);
  const dustSeed = new Float32Array(MAX.dust);
  for (let i = 0; i < MAX.dust; i += 1) {
    const s = Math.pow(Math.random(), 0.75);
    const r = R * s * Math.sqrt(Math.random()) * 0.95;
    const a = Math.random() * Math.PI * 2;
    dustPos[i * 3] = Math.cos(a) * r; dustPos[i * 3 + 1] = -H * s; dustPos[i * 3 + 2] = Math.sin(a) * r;
    dustSeed[i] = Math.random();
  }
  const dustGeo = new BufferGeometry();
  dustGeo.setAttribute("position", new Float32BufferAttribute(dustPos, 3));
  dustGeo.setAttribute("aSeed", new Float32BufferAttribute(dustSeed, 1));
  const dustMat = new ShaderMaterial({
    transparent: true, depthWrite: false, blending: AdditiveBlending,
    uniforms: { uTime: { value: 0 }, uColor: { value: warm }, uDensity: { value: params.dust }, uPR: { value: 1 },
                uH: { value: H }, uR: { value: R } },
    vertexShader: `uniform float uTime; uniform float uPR; uniform float uH; uniform float uR; attribute float aSeed;
      varying float vA;
      void main() { vec3 p = position; float t = uTime * (0.25 + aSeed * 0.5) + aSeed * 60.0;
        p.x += sin(t * 0.7) * 0.18; p.z += cos(t * 0.53) * 0.18; p.y += sin(t * 0.31) * 0.25;
        float depth = clamp(-p.y / uH, 0.0, 1.0);
        float radial = length(p.xz) / max(0.001, uR * depth);
        vA = (1.0 - smoothstep(0.55, 1.0, radial)) * (0.25 + 0.75 * (1.0 - depth)) * (0.35 + 0.65 * aSeed);
        vec4 mv = modelViewMatrix * vec4(p, 1.0); gl_Position = projectionMatrix * mv;
        gl_PointSize = (5.0 + 9.0 * aSeed) * uPR / -mv.z; }`,
    fragmentShader: `uniform vec3 uColor; uniform float uDensity; varying float vA;
      void main() { float d = length(gl_PointCoord - 0.5); float a = smoothstep(0.5, 0.0, d) * vA * (0.25 + 0.75 * uDensity);
        gl_FragColor = vec4(uColor * a, a); }`,
  });
  const dust = new Points(dustGeo, dustMat);
  rig.add(dust);

  // Embers drifting up in the dark room (world coordinates).
  const emberPos = new Float32Array(MAX.embers * 3);
  const emberSeed = new Float32Array(MAX.embers);
  for (let i = 0; i < MAX.embers; i += 1) {
    emberPos[i * 3] = (Math.random() - 0.5) * 16; emberPos[i * 3 + 1] = (Math.random() - 0.5) * 9;
    emberPos[i * 3 + 2] = (Math.random() - 0.5) * 6 - 1; emberSeed[i] = Math.random();
  }
  const emberGeo = new BufferGeometry();
  emberGeo.setAttribute("position", new Float32BufferAttribute(emberPos, 3));
  emberGeo.setAttribute("aSeed", new Float32BufferAttribute(emberSeed, 1));
  const emberMat = new ShaderMaterial({
    transparent: true, depthWrite: false, blending: AdditiveBlending,
    uniforms: { uTime: { value: 0 }, uColor: { value: ember.clone().lerp(accent, 0.5) }, uDensity: { value: params.dust }, uPR: { value: 1 } },
    vertexShader: `uniform float uTime; uniform float uPR; attribute float aSeed; varying float vA;
      void main() { vec3 p = position; float t = uTime * (0.15 + aSeed * 0.35);
        p.y = mod(p.y + 4.5 + t * (0.4 + aSeed), 9.0) - 4.5; p.x += sin(t + aSeed * 30.0) * 0.4;
        vA = smoothstep(4.5, 2.5, abs(p.y)) * (0.2 + 0.8 * aSeed);
        vec4 mv = modelViewMatrix * vec4(p, 1.0); gl_Position = projectionMatrix * mv;
        gl_PointSize = (4.0 + 8.0 * aSeed) * uPR / -mv.z; }`,
    fragmentShader: `uniform vec3 uColor; uniform float uDensity; varying float vA;
      void main() { float d = length(gl_PointCoord - 0.5); float a = smoothstep(0.5, 0.05, d) * vA * 0.55 * uDensity;
        gl_FragColor = vec4(uColor * a, a); }`,
  });
  const embers = new Points(emberGeo, emberMat);
  scene.add(embers);

  // Soft glow of the lens.
  const glowMat = new ShaderMaterial({
    transparent: true, depthWrite: false, blending: AdditiveBlending,
    uniforms: { uColor: { value: warm }, uIntensity: { value: params.beam } },
    vertexShader: "varying vec2 vUv; void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }",
    fragmentShader: `uniform vec3 uColor; uniform float uIntensity; varying vec2 vUv;
      void main() { float d = length(vUv - 0.5) * 2.0; float a = pow(max(0.0, 1.0 - d), 3.0) * uIntensity;
        gl_FragColor = vec4(uColor * a, a); }`,
  });
  const glow = new Mesh(new PlaneGeometry(3.2, 3.2), glowMat);
  glow.position.copy(source);
  scene.add(glow);

  const axis = new Vector3(0, 0, 1);
  const sway = new Quaternion();
  const baseQ = rig.quaternion.clone();
  return {
    update(t, camera) {
      beamMat.uniforms.uTime.value = t;
      dustMat.uniforms.uTime.value = t;
      emberMat.uniforms.uTime.value = t;
      const pr = Math.min(window.devicePixelRatio || 1, 2);
      dustMat.uniforms.uPR.value = pr; emberMat.uniforms.uPR.value = pr;
      if (params.sweep) {
        sway.setFromAxisAngle(axis, Math.sin(t * 0.18) * 0.09);
        rig.quaternion.copy(baseQ).premultiply(sway);
      }
      glow.lookAt(camera.position);
    },
    setQuality(q) {
      dustGeo.setDrawRange(0, COUNT[q].dust);
      emberGeo.setDrawRange(0, COUNT[q].embers);
    },
    dispose() {},
  };
}
