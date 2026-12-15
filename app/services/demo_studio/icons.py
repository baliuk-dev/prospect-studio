"""Inline SVG icons of the demo sites (24x24, stroke = currentColor).

The section library's icons (sections.ICONS) plus interface and social icons. Drawn
with simple paths, no external files, so they work offline and under a strict CSP."""
from markupsafe import Markup

PATHS = {
    # section icons
    "spark": '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>'
             '<path d="M18.5 16.5l.6 1.6 1.6.6-1.6.6-.6 1.6-.6-1.6-1.6-.6 1.6-.6z"/>',
    "coffee": '<path d="M4 9h12v5a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5z"/>'
              '<path d="M16 10h1.5a2.5 2.5 0 0 1 0 5H16"/>'
              '<path d="M8 3c0 1.5 1 1.5 1 3M12 3c0 1.5 1 1.5 1 3"/>',
    "cup": '<path d="M6 4h12l-1.5 14a2 2 0 0 1-2 2h-5a2 2 0 0 1-2-2z"/><path d="M6.5 9h11"/>',
    "utensils": '<path d="M7 3v8M5 3v5a2 2 0 0 0 4 0V3M7 11v10"/>'
                '<path d="M17 3c-2 2-2.5 5-2 8h2v10"/>',
    "wine": '<path d="M8 3h8l-.5 5a3.5 3.5 0 0 1-7 0z"/><path d="M12 12v8M8.5 21h7"/>',
    "leaf": '<path d="M5 19C5 11 10 5 20 5c0 10-6 15-14 15"/><path d="M5 19c3-4 6-6 9-8"/>',
    "wifi": '<path d="M3 9.5a13 13 0 0 1 18 0M6 13a8.5 8.5 0 0 1 12 0M9 16.5a4 4 0 0 1 6 0"/>'
            '<circle cx="12" cy="19.5" r=".8"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2'
           'M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
    "truck": '<path d="M3 6h11v10H3zM14 9h4l3 3v4h-7"/><circle cx="7" cy="17.5" r="1.8"/>'
             '<circle cx="17" cy="17.5" r="1.8"/>',
    "bag": '<path d="M5 8h14l-1 12H6z"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/>',
    "card": '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M3 10h18M7 15h3"/>',
    "heart": '<path d="M12 20s-7-4.5-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.5-7 10-7 10z"/>',
    "scissors": '<circle cx="6" cy="7" r="2.5"/><circle cx="6" cy="17" r="2.5"/>'
                '<path d="M8.2 8.3L20 18M8.2 15.7L20 6"/>',
    "comb": '<path d="M4 8h16v3H4z"/><path d="M6 11v6M9 11v6M12 11v6M15 11v6M18 11v6"/>',
    "tooth": '<path d="M7.5 3.5C5 3.5 3.6 5.6 4.2 8.4c.5 2.3 1.4 3.8 1.8 6.6.4 2.9 1 5.5 2.3 5.5'
             ' 1.6 0 1.6-4.3 3.7-4.3s2.1 4.3 3.7 4.3c1.3 0 1.9-2.6 2.3-5.5.4-2.8 1.3-4.3 1.8-6.6'
             '.6-2.8-.8-4.9-3.3-4.9-1.9 0-2.8 1-4.5 1s-2.6-1-4.5-1z"/>',
    "stethoscope": '<path d="M5 3v6a5 5 0 0 0 10 0V3"/><path d="M10 14v2a5 5 0 0 0 10 0v-2"/>'
                   '<circle cx="20" cy="12" r="2"/>',
    "pulse": '<path d="M3 12h4l2-5 4 10 2-5h6"/>',
    "shield": '<path d="M12 3l8 3v6c0 4.5-3.5 8-8 9-4.5-1-8-4.5-8-9V6z"/>'
              '<path d="M8.5 12l2.5 2.5 4.5-5"/>',
    "wrench": '<path d="M15 4a5 5 0 0 0-4.6 6.9l-6.9 6.9a1.8 1.8 0 0 0 2.6 2.6'
              'l6.9-6.9A5 5 0 0 0 20 9l-3 1-2-2 1-3z"/>',
    "car": '<path d="M5 12l2-5h10l2 5"/><path d="M3 12h18v4.5H3z"/>'
           '<circle cx="7.5" cy="17.5" r="1.5"/>'
           '<circle cx="16.5" cy="17.5" r="1.5"/>',
    "gauge": '<path d="M4 17a8 8 0 1 1 16 0"/><path d="M12 17l4-5"/>'
             '<circle cx="12" cy="17" r="1"/>',
    "bed": '<path d="M3 18V7M3 14h18v4M21 14v-2a3 3 0 0 0-3-3h-7v5"/>'
           '<circle cx="7" cy="11" r="2"/>',
    "key": '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M17 6l2 2M15 8l2 2"/>',
    "bath": '<path d="M3 12h18v2a5 5 0 0 1-5 5H8a5 5 0 0 1-5-5z"/>'
            '<path d="M6 12V6a2 2 0 0 1 4 0M7 19l-1 2M17 19l1 2"/>',
    "parking": '<rect x="4" y="3" width="16" height="18" rx="3"/>'
               '<path d="M10 17V7h3a3 3 0 0 1 0 6h-3"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "map": '<path d="M12 21s-6-5.5-6-11a6 6 0 0 1 12 0c0 5.5-6 11-6 11z"/>'
           '<circle cx="12" cy="10" r="2.2"/>',
    "phone": '<path d="M5 4h3l2 5-2.5 1.5a11 11 0 0 0 6 6L15 14l5 2v3a2 2 0 0 1-2 2A16 16 0 0 1 3 6'
             'a2 2 0 0 1 2-2z"/>',
    "chat": '<path d="M4 5h16v11H9l-5 4z"/><path d="M8 9.5h8M8 12.5h5"/>',
    "gift": '<rect x="3" y="8" width="18" height="4"/><path d="M5 12v8h14v-8M12 8v12'
            'M12 8c-2-4-6-3-5 0M12 8c2-4 6-3 5 0"/>',
    "tag": '<path d="M3 12V4h8l10 10-8 8z"/><circle cx="7.5" cy="8.5" r="1.3"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "home": '<path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10M10 20v-6h4v6"/>',
    "users": '<circle cx="9" cy="8" r="3.2"/><path d="M3 20a6 6 0 0 1 12 0"/>'
             '<circle cx="17" cy="9" r="2.5"/><path d="M16 14.5a5 5 0 0 1 5.5 5"/>',
    "calendar": '<rect x="3.5" y="5" width="17" height="15" rx="2"/>'
                '<path d="M3.5 10h17M8 3v4M16 3v4"/>',
    "accessible": '<circle cx="12" cy="4.5" r="1.6"/><path d="M8 8h8M12 8v6h4l2 5"/>'
                  '<path d="M9 11.5a5 5 0 1 0 6 6.5"/>',
    "snow": '<path d="M12 3v18M4.2 7.5l15.6 9M4.2 16.5l15.6-9"/>'
            '<path d="M9.5 4.5L12 6l2.5-1.5M9.5 19.5L12 18l2.5 1.5"/>',
    "smoke-free": '<circle cx="12" cy="12" r="9"/><path d="M5.6 5.6l12.8 12.8M7 13h7M16 13h1"/>',
    # interface
    "arrow": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "arrow-left": '<path d="M19 12H5M11 6l-6 6 6 6"/>',
    "arrow-up-right": '<path d="M7 17L17 7M8 7h9v9"/>',
    "chevron": '<path d="M6 9l6 6 6-6"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "close": '<path d="M6 6l12 12M18 6L6 18"/>',
    "mail": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3.5 6.5l8.5 6.5 8.5-6.5"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "image": '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/>'
             '<path d="M21 16l-5-5-9 9"/>',
    "quote": '<path d="M9 7H5v5h4v-1c0 2-1 3.5-3 4M19 7h-4v5h4v-1c0 2-1 3.5-3 4"/>',
    "route": '<circle cx="6" cy="18" r="2"/><circle cx="18" cy="6" r="2"/>'
             '<path d="M8 18h7a3 3 0 0 0 0-6H9a3 3 0 0 1 0-6h7"/>',
    # social
    "instagram": '<rect x="3.5" y="3.5" width="17" height="17" rx="5"/>'
                 '<circle cx="12" cy="12" r="4"/>'
                 '<circle cx="17.2" cy="6.8" r=".9"/>',
    "facebook": '<path d="M14 21v-8h3l.5-3.5H14V7.5c0-1 .4-1.8 1.9-1.8H18V2.6a22 22 0 0 0-2.7-.2'
                'c-2.7 0-4.4 1.6-4.4 4.6v2.5H8V13h2.9v8"/>',
    "telegram": '<path d="M21 4L3 11l6 2.2L18 7l-7 7.5V20l3.2-3.6L18 19z"/>',
    "tiktok": '<path d="M14 3v11.5a3.5 3.5 0 1 1-3.5-3.5"/><path d="M14 3c.5 3 2.5 4.8 5.5 5"/>',
    "viber": '<path d="M4.5 19.5l1.2-3.8A8 8 0 1 1 8.5 18.4z"/><path d="M9 9.5c.3 2.3 2.2 4.4 4.6 5'
             'l1.4-1.4 2 1"/>',
    "whatsapp": '<path d="M4.5 19.5l1.2-3.8A8 8 0 1 1 8.5 18.4z"/>'
                '<path d="M9 9.5c.3 2.3 2.2 4.4 4.6 5'
                'l1.4-1.4 2 1"/>',
    "youtube": '<rect x="2.5" y="6" width="19" height="12" rx="4"/><path d="M10.5 9.5v5l4-2.5z"/>',
    "linkedin": '<rect x="3.5" y="3.5" width="17" height="17" rx="2"/>'
                '<path d="M8 10.5V16M8 7.8v.1M11.5 16v-5.5M11.5 13a2.5 2.5 0 0 1 5 0v3"/>',
    "x": '<path d="M4 4l16 16M20 4L4 20"/>',
    "threads": '<path d="M16.5 11.5c-.5-3-2.5-4.5-5-4.5-3 0-5 2.5-5 5.5s2 5.5 5.5 5.5c3 0 5-2 5-4.5'
               ' 0-2-1.5-3-3.5-3s-3 1-3 2.3 1 2.2 2.5 2"/>',
    "link": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7L11.5 6.8"/>'
            '<path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1.5-1.5"/>',
}
PATHS["other"] = PATHS["link"]


def icon(name: str, cls: str = "") -> Markup:
    paths = PATHS.get(name) or PATHS["spark"]
    extra = f" {Markup.escape(cls)}" if cls else ""
    return Markup(f'<svg class="ic{extra}" viewBox="0 0 24 24" aria-hidden="true" '
                  f'focusable="false">{paths}</svg>')
