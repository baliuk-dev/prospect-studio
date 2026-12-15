"""Procedural art of the templates (licence "generated": made here, no photos, no third-party art).

noir-cinema   images/projector-poster.webp: the still frame shown instead of the 3D scene (no WebGL,
              "Зменшити рух", slow device, before the scene starts). A neutral silver beam of a
              projector in a dark room with dust in the light; the page tints it with the palette.
aurora-glass  images/glass-poster.webp: the still frame of the glass scene. Transparent (RGBA): only
              the glass itself — light rims, highlights, soft inner shade — lying over the aura the
              page paints in its palette, so one image fits every palette, light or dark.
beauty-spa    images/stones.webp: a still life for the first screen when the salon has no photo yet —
              balanced spa stones with a eucalyptus sprig, soft daylight and contact shadows. Transparent
              (RGBA) warm neutrals, so it sits on the cream / sage / rose / cacao plates of the palettes.
Pillow only, fixed seeds: the same Pillow / libwebp give the same bytes.
Run: python -I scripts/library/make_art.py <out_dir> [noir|aurora|beauty]   (default noir)
"""
import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

W, H = 1600, 900
SEED = 1895                                       # the year of the first public film screening


def cone(src, tgt, near, far, steps=1) -> Image.Image:
    """A filled cone (trapezoid) from src to tgt, half-widths near / far, as an L mask."""
    ax, ay = tgt[0] - src[0], tgt[1] - src[1]
    n = math.hypot(ax, ay)
    px, py = -ay / n, ax / n
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).polygon([(src[0] + px * near, src[1] + py * near), (tgt[0] + px * far, tgt[1] + py * far),
                                  (tgt[0] - px * far, tgt[1] - py * far), (src[0] - px * near, src[1] - py * near)], fill=255)
    return mask


def poster() -> Image.Image:
    rnd = random.Random(SEED)
    src, tgt = (W * 0.08, H * 0.06), (W * 0.86, H * 1.12)
    light = Image.new("L", (W, H), 0)
    # volumetric beam: nested cones, blurred, brighter towards the axis
    for near, far, level, blur in ((26, 620, 34, 60), (16, 430, 40, 36), (8, 250, 46, 20), (3, 110, 40, 10)):
        layer = cone(src, tgt, near, far).point(lambda v, lv=level: v * lv // 255)
        light = ImageChops.add(light, layer.filter(ImageFilter.GaussianBlur(blur)))
    # falloff along the beam: brighter near the lens
    fall = Image.linear_gradient("L").rotate(-math.degrees(math.atan2(tgt[1] - src[1], tgt[0] - src[0])) + 90, expand=True)
    fall = fall.resize((W * 2, H * 2)).crop((W // 2, H // 2, W // 2 + W, H // 2 + H)).point(lambda v: 90 + v * 165 // 255)
    light = ImageChops.multiply(light.point(lambda v: min(255, v * 2)), fall)
    # film-gate stripes: thin rays from the lens
    rays = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(rays)
    base = math.atan2(tgt[1] - src[1], tgt[0] - src[0])
    for i in range(46):
        a = base + (i - 23) * 0.0105 + rnd.uniform(-.002, .002)
        d.line([src, (src[0] + math.cos(a) * 2400, src[1] + math.sin(a) * 2400)], fill=rnd.randint(6, 16), width=rnd.randint(2, 5))
    light = ImageChops.add(light, ImageChops.multiply(rays.filter(ImageFilter.GaussianBlur(3)), cone(src, tgt, 30, 700).filter(ImageFilter.GaussianBlur(40))))
    # the lens glow
    glow = Image.radial_gradient("L").resize((420, 420)).point(lambda v: (max(0, 128 - v) * 2) ** 2 // 255)
    lens = Image.new("L", (W, H), 0)
    lens.paste(glow, (int(src[0] - 210), int(src[1] - 210)))
    light = ImageChops.add(light, lens)
    # dust: glows only inside the light
    dust = Image.new("L", (W, H), 0)
    dd = ImageDraw.Draw(dust)
    for _ in range(2200):
        x, y, r = rnd.uniform(0, W), rnd.uniform(0, H), rnd.uniform(.6, 2.1)
        dd.ellipse((x - r, y - r, x + r, y + r), fill=rnd.randint(70, 255))
    dust = ImageChops.multiply(dust.filter(ImageFilter.GaussianBlur(.8)), light.point(lambda v: min(255, 10 + v * 2)))
    light = ImageChops.add(light, dust)
    # vignette and a faint floor glow
    vig = Image.radial_gradient("L").resize((int(W * 1.5), int(H * 1.6))).crop((int(W * .25), int(H * .25), int(W * 1.25), int(H * 1.25)))
    light = ImageChops.multiply(light, vig.point(lambda v: max(0, 255 - v * 120 // 100)).resize((W, H)))
    # grain (also hides banding of the gradients)
    noise = Image.effect_noise((W, H), 18).point(lambda v: v - 128 if v > 128 else 0)
    light = ImageChops.add(light, noise.point(lambda v: v // 4))
    r, g, b = light, light.point(lambda v: v * 97 // 100), light.point(lambda v: v * 91 // 100)   # silver, slightly warm
    return Image.merge("RGB", (r, g, b))


# aurora-glass: x, y, radius (px of a 1600x1000 frame) — the same composition as the 3D scene
GLASS_W, GLASS_H = 1600, 1000
GLASS_FORMS = [(1080, 470, 250), (1335, 735, 152), (870, 790, 100)]
GLASS_DROPS = [(1360, 210, 34), (905, 235, 25), (1500, 505, 22), (1185, 905, 28), (705, 400, 19)]
GLASS_SEED = 2026


def _disc(cx, cy, r, blur=0.0, squash=1.0) -> Image.Image:
    m = Image.new("L", (GLASS_W, GLASS_H), 0)
    ImageDraw.Draw(m).ellipse((cx - r, cy - r * squash, cx + r, cy + r * squash), fill=255)
    return m.filter(ImageFilter.GaussianBlur(blur)) if blur else m


def _scale(mask: Image.Image, level: int) -> Image.Image:
    return mask.point(lambda v, lv=level: v * lv // 255)


def glass_poster() -> Image.Image:
    rnd = random.Random(GLASS_SEED)
    white = Image.new("RGBA", (GLASS_W, GLASS_H), (255, 255, 255, 0))
    ink = Image.new("RGBA", (GLASS_W, GLASS_H), (40, 28, 70, 0))
    out = Image.new("RGBA", (GLASS_W, GLASS_H), (0, 0, 0, 0))

    def paint(color: Image.Image, alpha: Image.Image) -> None:
        nonlocal out
        layer = color.copy()
        layer.putalpha(alpha)
        out = Image.alpha_composite(out, layer)

    for cx, cy, r in GLASS_FORMS + GLASS_DROPS:
        small = r < 60
        body = _disc(cx, cy, r, blur=1.2)
        # a faint milky body, denser towards the rim (fresnel)
        inner = _disc(cx, cy, r * 0.8, blur=r * 0.22)
        rim = ImageChops.subtract(body, inner)
        paint(white, ImageChops.add(_scale(body, 22), _scale(rim, 120 if small else 95)))
        # soft shade inside the lower right: the glass bends the light away
        shade = ImageChops.multiply(_disc(cx + r * 0.32, cy + r * 0.38, r * 0.72, blur=r * 0.3), body)
        paint(ink, _scale(shade, 34))
        # a thin crisp outline, a little darker on the lower edge
        edge = ImageChops.subtract(_disc(cx, cy, r, blur=0.8), _disc(cx, cy - r * 0.012, r - 2.2, blur=0.8))
        paint(ink, _scale(ImageChops.multiply(edge, _disc(cx, cy + r * 0.6, r * 1.1, blur=r * 0.4)), 70))
        # caustic: light focused through the glass on the far side
        paint(white, _scale(ImageChops.multiply(_disc(cx + r * 0.22, cy + r * 0.5, r * 0.42, blur=r * 0.25, squash=0.55), body), 120))
        # key highlight (upper left) and its small hard core, then a crescent reflection
        paint(white, _scale(_disc(cx - r * 0.38, cy - r * 0.42, r * 0.3, blur=r * 0.12, squash=0.62), 210))
        paint(white, _scale(_disc(cx - r * 0.42, cy - r * 0.46, r * 0.09, blur=r * 0.03), 250))
        crescent = ImageChops.subtract(_disc(cx, cy, r * 0.93, blur=2), _disc(cx - r * 0.1, cy - r * 0.12, r * 0.93, blur=2))
        paint(white, _scale(ImageChops.multiply(crescent, _disc(cx + r * 0.5, cy + r * 0.5, r * 0.8, blur=r * 0.35)), 150))
    # glints in the air around the forms
    glint = Image.new("L", (GLASS_W, GLASS_H), 0)
    d = ImageDraw.Draw(glint)
    for _ in range(140):
        x, y = rnd.gauss(1120, 300), rnd.gauss(560, 230)
        s = rnd.uniform(0.6, 2.2)
        d.ellipse((x - s, y - s, x + s, y + s), fill=rnd.randint(60, 200))
    paint(white, glint.filter(ImageFilter.GaussianBlur(0.9)))
    return out

STONE_W, STONE_H = 1000, 1250
STONE_SEED = 1928                                  # any fixed number: the same bytes every build
# (centre x, centre y, half-width, half-height, base colour) from the bottom up
STONES = ((500, 1010, 330, 120, (164, 150, 136)), (488, 835, 262, 98, (190, 176, 160)),
          (512, 682, 200, 80, (140, 128, 118)), (494, 552, 148, 64, (208, 196, 182)),
          (506, 448, 98, 48, (176, 162, 148)))


def _ell(cx, cy, rx, ry, blur=0.0, w=STONE_W, h=STONE_H) -> Image.Image:
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=255)
    return m.filter(ImageFilter.GaussianBlur(blur)) if blur else m


def stones_art() -> Image.Image:
    rnd = random.Random(STONE_SEED)
    out = Image.new("RGBA", (STONE_W, STONE_H), (0, 0, 0, 0))

    def paint(rgb, alpha) -> None:
        nonlocal out
        layer = Image.new("RGBA", (STONE_W, STONE_H), rgb + (0,))
        layer.putalpha(alpha)
        out = Image.alpha_composite(out, layer)

    # eucalyptus sprig behind the stack: a curved stem with round leaves
    stem = [(600 + 150 * math.sin(t / 30 * 2.4) + t * 3.0, 960 - t * 24.0) for t in range(31)]
    sprig = Image.new("L", (STONE_W, STONE_H), 0)
    d = ImageDraw.Draw(sprig)
    d.line(stem, fill=200, width=5, joint="curve")
    leaves = Image.new("L", (STONE_W, STONE_H), 0)
    dl = ImageDraw.Draw(leaves)
    for n, (x, y) in enumerate(stem[6::2]):
        side = 1 if n % 2 else -1
        r = 46 - n * 1.6
        cx, cy = x + side * (r * 0.95), y - r * 0.2
        dl.ellipse((cx - r, cy - r * 0.86, cx + r, cy + r * 0.86), fill=255)
    paint((122, 140, 120), _scale(leaves.filter(ImageFilter.GaussianBlur(1.1)), 225))
    lit = Image.new("L", (STONE_W, STONE_H), 0)
    for n, (x, y) in enumerate(stem[6::2]):
        side = 1 if n % 2 else -1
        r = 46 - n * 1.6
        cx, cy = x + side * (r * 0.95), y - r * 0.2
        ImageDraw.Draw(lit).ellipse((cx - r * 0.8, cy - r * 0.75, cx + r * 0.3, cy + r * 0.2), fill=255)
    paint((196, 210, 190), _scale(ImageChops.multiply(lit.filter(ImageFilter.GaussianBlur(14)), leaves), 120))
    paint((104, 112, 96), sprig.filter(ImageFilter.GaussianBlur(0.8)))

    # a soft ground shadow
    paint((60, 44, 34), _scale(_ell(500, 1112, 380, 44, blur=34), 120))
    for cx, cy, rx, ry, base in STONES:
        body = _ell(cx, cy, rx, ry, blur=1.4)
        # contact shadow on the stone below
        paint((58, 44, 36), _scale(_ell(cx + 8, cy + ry * 0.92, rx * 0.86, ry * 0.36, blur=ry * 0.32), 120))
        paint(base, body)
        # daylight from the upper left, shade on the lower right
        light = ImageChops.multiply(_ell(cx - rx * 0.32, cy - ry * 0.42, rx * 0.86, ry * 0.7, blur=ry * 0.7), body)
        paint(tuple(min(255, c + 52) for c in base), _scale(light, 200))
        shade = ImageChops.multiply(_ell(cx + rx * 0.42, cy + ry * 0.62, rx * 0.95, ry * 0.75, blur=ry * 0.6), body)
        paint(tuple(int(c * 0.62) for c in base), _scale(shade, 190))
        # a fine mineral speckle
        grain = Image.new("L", (STONE_W, STONE_H), 0)
        dg = ImageDraw.Draw(grain)
        for _ in range(int(rx * ry / 90)):
            x, y = rnd.uniform(cx - rx, cx + rx), rnd.uniform(cy - ry, cy + ry)
            s = rnd.uniform(0.5, 1.3)
            dg.ellipse((x - s, y - s, x + s, y + s), fill=rnd.randint(30, 90))
        paint(tuple(int(c * 0.62) for c in base), ImageChops.multiply(grain.filter(ImageFilter.GaussianBlur(0.5)), body))
        # the sheen of a wet stone and a thin bright rim on top
        paint((255, 250, 242), _scale(ImageChops.multiply(_ell(cx - rx * 0.36, cy - ry * 0.5, rx * 0.3, ry * 0.16, blur=ry * 0.14), body), 150))
        rim = ImageChops.subtract(body, _ell(cx, cy + 3.5, rx, ry, blur=1.4))
        paint((255, 248, 236), _scale(rim, 120))
    return out


def main(out: Path, which: str = "noir") -> None:
    (out / "images").mkdir(parents=True, exist_ok=True)
    if which == "beauty":
        stones_art().save(out / "images" / "stones.webp", "WEBP", quality=84, method=6)
    elif which == "aurora":
        glass_poster().save(out / "images" / "glass-poster.webp", "WEBP", quality=82, method=6)
    else:
        poster().save(out / "images" / "projector-poster.webp", "WEBP", quality=80, method=6)


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "noir")
