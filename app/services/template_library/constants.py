"""Fixed values of the template library (format versions, limits, vocabularies)."""
from pathlib import Path

STORE_DIR = Path(__file__).resolve().parent / "store"
LIBRARY_FORMAT = 1                      # format of the store / lock file
TEMPLATE_FORMAT = "ps-template/1"       # template.json
SHARED_FORMAT = "ps-shared/1"           # package.json of engine / vendor / font packages
SUPPORTED_SPECS = (2,)                  # site_spec formats the library renders (v1 = old renderer)
TEMPLATE_MANIFEST = "template.json"
SHARED_MANIFEST = "package.json"
LOCK_FILE = "library.lock.json"
SHARED_KINDS = ("engine", "vendor", "font")
SHARED_DIRS = {"engine": "engine", "vendor": "vendor", "font": "fonts"}

# Category keys of the library (its own list: the library never imports the old Demo Studio).
CATEGORIES = ("cafe", "restaurant", "coffee_shop", "bar", "barbershop", "beauty_salon", "spa",
              "dentistry", "medical_center", "auto_service", "hotel", "shop",
              "tech_studio")     # stage 6: a technology brand or a digital / design studio (aurora-glass 1.1.0)

# Top-level folders allowed inside a template version, and the role their files may have.
TEMPLATE_FOLDERS = {
    "sections": "render", "components": "render", "config": "render", "styles": "render",
    "scripts": "render", "animations": "render", "scene": "render", "images": "render",
    "models": "render", "previews": "media", "licenses": "license",
}
SHARED_FOLDERS = {"files": "render", "licenses": "license", "source": "source"}

# Ukrainian letters and the hryvnia sign every font must contain (checked by tools/fontcheck.mjs,
# declared in the font manifest; Python cannot read WOFF2 without brotli).
REQUIRED_GLYPHS = "ҐґЄєІіЇї₴"

# Licences accepted for third-party resources; "generated" = made by us (procedural art).
LICENSES = ("MIT", "OFL-1.1", "CC0-1.0", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC",
            "generated", "own")

# Limits
MAX_MANIFEST_BYTES = 256 * 1024
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_JS_BYTES = 2 * 1024 * 1024          # the Three.js engine bundle is ~0.56 MB
MAX_PACKAGE_BYTES = 40 * 1024 * 1024
MAX_FILES = 400
MAX_DEPTH = 6
