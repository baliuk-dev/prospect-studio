"""The four design systems. Each one has its own tokens (palettes, fonts, spacing,
radius), component defaults, layout variants, animation character, its own CSS file
(site/assets/designs/<key>.css) and its own section templates
(site/templates/designs/<key>/). They are different sites, not one page in other colours.
"""
from dataclasses import dataclass, field

from app.services.demo_studio.spec import DESIGN_KEYS


@dataclass(frozen=True)
class Palette:
    label: str
    background: str
    surface: str
    text: str
    muted: str
    accent: str
    accent_2: str
    line: str

    def colors(self) -> dict:
        return {"background": self.background, "surface": self.surface, "text": self.text,
                "muted": self.muted, "accent": self.accent, "accent_2": self.accent_2,
                "line": self.line}


@dataclass(frozen=True)
class Design:
    key: str
    label: str
    tagline: str
    description: str
    traits: tuple[str, ...]
    palettes: dict
    fonts: tuple[str, str]
    spacing: str
    radius: str
    container: str
    components: dict
    animation: dict
    effect: str            # default section effect
    duration: str
    hover: str
    effects: dict = field(default_factory=dict)    # section type -> effect
    variants: dict = field(default_factory=dict)   # section type -> preferred variant
    scripts: tuple[str, ...] = ()                   # extra JS assets of the design
    align: str = "start"                            # headings of list-like sections

    @property
    def default_palette(self) -> str:
        return next(iter(self.palettes))

    def describe(self) -> dict:
        return {
            "key": self.key, "label": self.label, "tagline": self.tagline,
            "description": self.description, "traits": list(self.traits),
            "palettes": [{"key": k, "label": p.label, "colors": p.colors()}
                         for k, p in self.palettes.items()],
            "fonts": {"heading": self.fonts[0], "body": self.fonts[1]},
            "defaults": {"spacing": self.spacing, "radius": self.radius,
                         "container": self.container, "components": dict(self.components),
                         "animation": dict(self.animation)},
        }


DESIGNS: dict[str, Design] = {
    "apple_glass": Design(
        key="apple_glass", label="Apple Glass", tagline="Світло, скло, повітря",
        description="Світлий нейтральний фон, напівпрозорі скляні панелі з розмиттям, великі "
                    "радіуси, легкі тіні й чиста типографіка. Дорого, чисто, технологічно.",
        traits=("Плаваюча скляна навігація", "Bento-сітка карток",
                "Стрічка фото зі snap-прокруткою",
                "М'яка поява з розмиттям"),
        palettes={
            "silver": Palette("Сріблястий", "#f5f5f7", "#ffffff", "#1d1d1f", "#6e6e73",
                              "#0071e3", "#a78bfa", "#d2d2d7"),
            "sky": Palette("Небо", "#eef4fb", "#ffffff", "#0b1b2b", "#556677", "#0a6cdc",
                           "#64d2ff", "#cfdbe8"),
            "mint": Palette("М'ята", "#eef7f3", "#ffffff", "#102a22", "#52695f", "#0b7d5e",
                            "#8fe3c9", "#cde3da"),
            "blush": Palette("Пудра", "#fbf2f3", "#ffffff", "#2b1517", "#77595d", "#c2255c",
                             "#ffb3c7", "#ecd5d9"),
            "graphite": Palette("Графіт", "#101114", "#1c1d21", "#f5f5f7", "#a1a1a6",
                                "#2997ff", "#bf5af2", "#2c2d31"),
        },
        fonts=("display", "system"), spacing="airy", radius="round", container="regular",
        components={"button": "pill", "card": "glass", "header": "sticky", "footer": "simple"},
        animation={"enabled": True, "intensity": "normal", "smooth_scroll": True, "hover": True},
        effect="fade-up", duration="slow", hover="lift",
        effects={"hero": "scale-in", "gallery": "fade-in", "cta": "scale-in"},
        variants={"hero": "centered", "about": "split", "gallery": "carousel",
                  "services": "grid", "contact": "cards", "menu": "list", "team": "grid"},
        align="center",
    ),
    "premium_dark": Design(
        key="premium_dark", label="Premium Dark", tagline="Темрява, золото, антиква",
        description="Глибокий темний фон, контрастна антиква, золоті чи бронзові акценти, "
                    "великі фото, орнаментальні розділювачі й виразні CTA. Як сайт "
                    "преміального ресторану чи салону.",
        traits=("Повноекранний hero з віньєткою", "Меню з крапковими лідерами",
                "Тонкі золоті лінії й нумерація розділів", "Повільна поява та відкриття фото"),
        palettes={
            "gold": Palette("Золото", "#0d0c0a", "#16140f", "#f3ede2", "#a89f8f", "#c9a96e",
                            "#8a6d3b", "#2a261e"),
            "bronze": Palette("Бронза", "#0f0d0c", "#1a1614", "#f1e9e2", "#a5968b", "#c98a4b",
                              "#e0b48a", "#2e2722"),
            "burgundy": Palette("Бордо", "#110a0c", "#1c1114", "#f4e9eb", "#b09aa0", "#c8a16a",
                                "#7a1f33", "#33202a"),
            "emerald": Palette("Смарагд", "#07110e", "#0e1b17", "#eef3ef", "#93a89f",
                               "#d4b46a", "#1f5c4a", "#1d2f29"),
        },
        fonts=("classic_serif", "system"), spacing="airy", radius="sharp", container="wide",
        components={"button": "square", "card": "outline", "header": "sticky",
                    "footer": "detailed"},
        animation={"enabled": True, "intensity": "subtle", "smooth_scroll": True, "hover": True},
        effect="fade-in", duration="slow", hover="glow",
        effects={"about": "reveal", "gallery": "reveal", "hero": "fade-in"},
        variants={"hero": "full", "menu": "columns", "gallery": "masonry", "about": "split",
                  "booking": "panel", "contact": "split", "services": "list", "team": "grid"},
        align="center",
    ),
    "editorial_minimal": Design(
        key="editorial_minimal", label="Editorial Minimal", tagline="Текст, сітка, тонкі лінії",
        description="Редакційна композиція: великі заголовки, асиметрична сітка, нумеровані "
                    "розділи, тонкі лінії й мінімум декору. Як сучасне онлайн-видання чи "
                    "авторський бренд.",
        traits=("Шапка-мастхед і обкладинка", "Асиметрична сітка 4/8", "Індекс-списки з лініями",
                "Відкриття рядків тексту"),
        palettes={
            "paper": Palette("Папір і чорнило", "#f4f1ea", "#fbfaf6", "#141414", "#5f5b53",
                             "#c2381b", "#1f3a5f", "#cfc8ba"),
            "white": Palette("Білий", "#ffffff", "#f6f6f4", "#111111", "#626262", "#0040e6",
                             "#ff5a36", "#d9d9d9"),
            "olive": Palette("Оливка", "#eeeee4", "#f7f7f0", "#1d1f16", "#5a5e4e", "#56652b",
                             "#b8652f", "#c8c9b8"),
            "ink": Palette("Нічний випуск", "#121212", "#1b1b1b", "#f1efe9", "#a3a09a",
                           "#ff6b3d", "#e8e2d0", "#333333"),
        },
        fonts=("grotesk", "book_serif"), spacing="regular", radius="sharp", container="wide",
        components={"button": "square", "card": "flat", "header": "static", "footer": "detailed"},
        animation={"enabled": True, "intensity": "subtle", "smooth_scroll": True, "hover": False},
        effect="fade-up", duration="normal", hover="none",
        effects={"hero": "reveal", "gallery": "fade-in", "about": "reveal"},
        variants={"hero": "split", "menu": "list", "gallery": "masonry", "services": "list",
                  "about": "split", "faq": "columns", "contact": "split", "team": "row"},
    ),
    "modern_motion": Design(
        key="modern_motion", label="Modern Motion", tagline="Рух, контраст, великі літери",
        description="Сучасна динамічна композиція: величезні типографічні блоки, яскраві "
                    "акценти, біжучий рядок, інтерактивні картки, прогрес прокрутки й "
                    "мікроанімації.",
        traits=("Гігантська типографіка й біжучий рядок", "Рядки послуг, що розкриваються",
                "«Магнітні» кнопки та нахил карток", "Виїзд і збільшення з пружиною"),
        palettes={
            "lime": Palette("Лайм", "#0b0b10", "#16161f", "#f5f5f0", "#9a9aa8", "#c6ff3d",
                            "#7b5cff", "#26262f"),
            "ultraviolet": Palette("Ультрафіолет", "#0e0a1f", "#1a1433", "#f6f3ff", "#a79fc7",
                                   "#a98bff", "#ff4fd8", "#2b2350"),
            "coral": Palette("Корал", "#fff6ef", "#ffffff", "#1b1320", "#685c6c", "#e8432a",
                             "#3b2cff", "#f0dccf"),
            "electric": Palette("Електрик", "#f2f4ff", "#ffffff", "#0a0f2c", "#555d7e",
                                "#2448e8", "#ffd23f", "#d8ddf5"),
        },
        fonts=("condensed", "system"), spacing="regular", radius="round", container="wide",
        components={"button": "pill", "card": "raised", "header": "sticky", "footer": "detailed"},
        animation={"enabled": True, "intensity": "expressive", "smooth_scroll": True,
                   "hover": True},
        effect="slide-in", duration="fast", hover="lift",
        effects={"hero": "scale-in", "advantages": "scale-in", "cta": "scale-in",
                 "gallery": "slide-in", "team": "scale-in"},
        variants={"hero": "centered", "services": "list", "gallery": "carousel",
                  "advantages": "grid", "menu": "cards", "pricing": "cards", "contact": "split",
                  "team": "grid"},
        scripts=("designs/modern_motion.js",),
    ),
}
assert tuple(DESIGNS) == DESIGN_KEYS


def get_design(key: str) -> Design:
    return DESIGNS[key]
