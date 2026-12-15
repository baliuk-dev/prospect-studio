// Build inputs of the template library packages (run: node build.mjs, from scripts/library).
//   dist/ps-scenes.js   build 1 of the scenes (vendor three 0.187.0, locked): Three.js 0.187.0 + projector,
//                       one minified IIFE (global PSScenes), from scenes/index.js — never edited
//   dist/ps-scenes-2.js build 2 (vendor three 0.187.1): Three.js 0.187.0 + projector + glass, from scenes/index2.js
//   dist/build.json     versions, sizes, sha256, a scan for network / eval constructs, reproducibility
//   dist/fonts.json     per font: the WOFF2 files to ship, their @font-face data (from the
//                       fontsource CSS) and the characters REALLY present (the font's own cmap)
// package.py then copies these into app/services/template_library/store/.
import { build, version as esbuildVersion } from "esbuild";
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { brotliDecompressSync, gzipSync } from "node:zlib";

const ROOT = dirname(fileURLToPath(import.meta.url));
const DIST = join(ROOT, "dist");
const NM = join(ROOT, "node_modules");
mkdirSync(DIST, { recursive: true });
const sha256 = (buf) => createHash("sha256").update(buf).digest("hex");
const pkg = (name) => JSON.parse(readFileSync(join(NM, name, "package.json"), "utf8"));

// ---------- scenes ----------
async function bundle(entry) {
  const result = await build({
    entryPoints: [join(ROOT, "scenes", entry)], bundle: true, minify: true, format: "iife",
    target: ["es2020"], legalComments: "eof", charset: "utf8", write: false, logLevel: "warning",
  });
  return Buffer.from(result.outputFiles[0].contents);
}
async function scenes(entry, out) {
  const code = await bundle(entry);
  const again = await bundle(entry);
  const text = code.toString("utf8");
  const scan = Object.fromEntries([["eval(", /\beval\(/g], ["new Function", /new Function\b/g],
    ["importScripts", /importScripts/g], ["fetch(", /\bfetch\(/g], ["XMLHttpRequest", /XMLHttpRequest/g],
    ["WebSocket", /WebSocket/g], ["Worker(", /\bWorker\(/g], ["sendBeacon", /sendBeacon/g]]
    .map(([k, re]) => [k, (text.match(re) || []).length]));
  const urls = [...new Set(text.match(/https?:\/\/[^\s"'`)\\]+/g) || [])];
  writeFileSync(join(DIST, out), code);
  return { file: `dist/${out}`, entry: `scenes/${entry}`, raw: code.length, gzip: gzipSync(code, { level: 9 }).length,
           sha256: sha256(code), reproducible: sha256(again) === sha256(code), scan, urls };
}
const bundle1 = await scenes("index.js", "ps-scenes.js");      // build 1: vendor three 0.187.0 (locked)
const bundle2 = await scenes("index2.js", "ps-scenes-2.js");   // build 2: vendor three 0.187.1

// ---------- fonts ----------
const TAGS = ("cmap head hhea hmtx maxp name OS/2 post cvt fpgm glyf loca prep CFF VORG EBDT EBLC gasp hdmx kern "
  + "LTSH PCLT VDMX vhea vmtx BASE GDEF GPOS GSUB EBSC JSTF MATH CBDT CBLC COLR CPAL SVG sbix acnt avar bdat bloc "
  + "bsln cvar fdsc feat fmtx fvar gvar hsty just lcar mort morx opbd prop trak Zapf Silf Glat Gloc Feat Sill").split(" ");
const NEED = "AaZzАаЯяҐґЄєІіЇї₴ʼ’«»—№";

function base128(buf, at) {
  let value = 0;
  for (let i = 0; i < 5; i += 1) {
    const b = buf[at.i++];
    value = value * 128 + (b & 0x7f);
    if (!(b & 0x80)) return value;
  }
  throw new Error("bad UIntBase128");
}

// Code points of a WOFF2 file: cmap is never transformed, so it is read from the decompressed stream.
function cmapOf(buf) {
  if (buf.toString("latin1", 0, 4) !== "wOF2") throw new Error("not WOFF2");
  const numTables = buf.readUInt16BE(12);
  const compressed = buf.readUInt32BE(20);
  const at = { i: 48 };
  const tables = [];
  for (let n = 0; n < numTables; n += 1) {
    const flags = buf[at.i++];
    let tag = TAGS[flags & 0x3f];
    if ((flags & 0x3f) === 63) { tag = buf.toString("latin1", at.i, at.i + 4); at.i += 4; }
    const v = flags >> 6;
    const orig = base128(buf, at);
    const transformed = (tag === "glyf" || tag === "loca") ? v !== 3 : v !== 0;
    tables.push({ tag, length: transformed ? base128(buf, at) : orig });
  }
  const data = brotliDecompressSync(buf.subarray(at.i, at.i + compressed));
  let offset = 0;
  for (const t of tables) { t.offset = offset; offset += t.length; }
  const cmap = tables.find((t) => t.tag === "cmap");
  const c = data.subarray(cmap.offset, cmap.offset + cmap.length);
  const codes = new Set();
  for (let i = 0; i < c.readUInt16BE(2); i += 1) {
    const platform = c.readUInt16BE(4 + i * 8);
    const encoding = c.readUInt16BE(6 + i * 8);
    const sub = c.readUInt32BE(8 + i * 8);
    const format = c.readUInt16BE(sub);
    if (format === 12 && (platform === 3 || platform === 0)) {
      for (let g = 0; g < c.readUInt32BE(sub + 12); g += 1) {
        const start = c.readUInt32BE(sub + 16 + g * 12);
        const end = c.readUInt32BE(sub + 20 + g * 12);
        const glyph = c.readUInt32BE(sub + 24 + g * 12);
        for (let cp = start; cp <= end && cp - start < 70000; cp += 1) if (glyph + cp - start) codes.add(cp);
      }
    } else if (format === 4 && ((platform === 3 && encoding === 1) || platform === 0)) {
      const segX2 = c.readUInt16BE(sub + 6);
      const ends = sub + 14; const starts = ends + segX2 + 2; const deltas = starts + segX2; const ranges = deltas + segX2;
      for (let s = 0; s < segX2 / 2; s += 1) {
        const end = c.readUInt16BE(ends + s * 2); const start = c.readUInt16BE(starts + s * 2);
        const delta = c.readInt16BE(deltas + s * 2); const rangeOffset = c.readUInt16BE(ranges + s * 2);
        for (let cp = start; cp <= end && cp !== 0xffff; cp += 1) {
          let glyph;
          if (rangeOffset === 0) glyph = (cp + delta) & 0xffff;
          else { glyph = c.readUInt16BE(ranges + s * 2 + rangeOffset + (cp - start) * 2); if (glyph) glyph = (glyph + delta) & 0xffff; }
          if (glyph) codes.add(cp);
        }
      }
    }
  }
  return codes;
}

// @font-face blocks of the fontsource CSS: file -> {weight, style, unicode_range}
function faces(cssFile) {
  const out = {};
  for (const block of readFileSync(cssFile, "utf8").split("@font-face").slice(1)) {
    const file = /url\(\.\/files\/([^)]+)\)/.exec(block)[1];
    out[file] = { weight: /font-weight:\s*([^;]+);/.exec(block)[1].trim(), style: /font-style:\s*([^;]+);/.exec(block)[1].trim(),
                  unicode_range: /unicode-range:\s*([^;]+);/.exec(block)[1].trim() };
  }
  return out;
}

const FONTS = {
  cormorant: { css: ["wght.css", "wght-italic.css"], styles: ["normal", "italic"] },
  commissioner: { css: ["wght.css"], styles: ["normal"] },
  onest: { css: ["wght.css"], styles: ["normal"] },
  "golos-text": { css: ["wght.css"], styles: ["normal"] },
  unbounded: { css: ["wght.css"], styles: ["normal"] },
  // Manrope has no U+02BC (the letter apostrophe; ’ and ' are there): known since stage 0, recorded in its
  // coverage, the browser takes that one glyph from the fallback font. Any OTHER missing glyph still fails.
  manrope: { css: ["wght.css"], styles: ["normal"], missing: "ʼ" },
  // stage 8, beauty-spa: a high-contrast display serif with its italic + a geometric sans for the text
  "noto-serif-display": { css: ["wght.css", "wght-italic.css"], styles: ["normal", "italic"] },
  montserrat: { css: ["wght.css"], styles: ["normal"] },
};
const SUBSETS = ["latin", "cyrillic", "cyrillic-ext"];
// The date of the cmap check is part of a font package's manifest: a font whose files did not
// change keeps the date of its first check, so a locked package rebuilds byte-identical.
const readJson = (f) => { try { return JSON.parse(readFileSync(join(DIST, f), "utf8")); } catch { return {}; } };
const previous = readJson("fonts.json");
const previousDate = (readJson("build.json").built_at || "").slice(0, 10);
const today = new Date().toISOString().slice(0, 10);
const fonts = {};
for (const [id, def] of Object.entries(FONTS)) {
  const name = `@fontsource-variable/${id}`;
  const info = pkg(name);
  const declared = Object.assign({}, ...def.css.map((f) => faces(join(NM, name, f))));
  const files = [];
  for (const style of def.styles) {
    const union = new Set();
    for (const subset of SUBSETS) {
      const file = `${id}-${subset}-wght-${style}.woff2`;
      const buf = readFileSync(join(NM, name, "files", file));
      cmapOf(buf).forEach((cp) => union.add(cp));
      files.push({ file, subset, sha256: sha256(buf), size: buf.length, ...declared[file] });
    }
    const missing = [...NEED].filter((ch) => !union.has(ch.codePointAt(0)));
    if (missing.join("") !== (def.missing || "")) throw new Error(`${id} ${style}: no glyphs ${missing.join(" ")} (allowed: ${def.missing || "none"})`);
  }
  const old = previous[id];
  const same = old && old.version === info.version && JSON.stringify(old.files.map((f) => f.sha256)) === JSON.stringify(files.map((f) => f.sha256));
  fonts[id] = { package: name, version: info.version, license: info.license, family: `${info.name.split("/")[1]}`,
                css_family: /font-family:\s*'([^']+)'/.exec(readFileSync(join(NM, name, def.css[0]), "utf8"))[1],
                subsets: SUBSETS, styles: def.styles, coverage: [...NEED].filter((ch) => !(def.missing || "").includes(ch)).join(""), files,
                verified_at: same ? (old.verified_at || previousDate || today) : today };
}
writeFileSync(join(DIST, "fonts.json"), JSON.stringify(fonts, null, 1));

const report = {
  built_at: new Date().toISOString(), node: process.version, esbuild: esbuildVersion, three: pkg("three").version,
  bundle: bundle1, bundle2,
  fonts: Object.fromEntries(Object.entries(fonts).map(([k, f]) => [k, { version: f.version, files: f.files.length,
    bytes: f.files.reduce((a, b) => a + b.size, 0), coverage: f.coverage }])),
};
writeFileSync(join(DIST, "build.json"), JSON.stringify(report, null, 1));
console.log(JSON.stringify(report, null, 1));
