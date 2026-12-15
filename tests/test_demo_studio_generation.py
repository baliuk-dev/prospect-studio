"""Demo Studio (stage 9): generation of a site spec from a business and its rendering.

Service-level tests: the generator only uses data of the card (and OSM tags), every template
renders in every design system, placeholders exist only in the editor preview, and user
text can never become markup. No network is used.
"""
import json
import re
from html import unescape

import pytest
from pydantic import ValidationError

from app.services.demo_studio.designs import DESIGNS
from app.services.demo_studio.generator import (
    business_snapshot,
    generate_spec,
    new_section,
    restyle,
)
from app.services.demo_studio.recipes import TEMPLATES, suggest_for
from app.services.demo_studio.renderer import asset_text, render_site
from app.services.demo_studio.spec import DESIGN_KEYS, TEMPLATE_KEYS, SiteSpec, spec_json
from tests.demo_data import ALL_DESIGNS
from tests.verification_jobs_data import add_business

PRICE = re.compile(r"\d\s*(?:грн|₴|UAH)", re.IGNORECASE)


def body(html: str) -> str:
    """The page without <head> (its CSS mentions the placeholder classes)."""
    return html.split("<body", 1)[1]


def rendered_ids(html: str) -> list[str]:
    return re.findall(r'data-ps-section="([^"]+)"', html)


@pytest.fixture()
def snapshot(db):
    business = add_business(db, "Кава на розі", tags={
        "opening_hours": "Mo-Fr 08:00-20:00; Sa,Su 09:00-18:00",
        "internet_access": "wlan", "outdoor_seating": "yes"})
    return business_snapshot(db, business)


@pytest.fixture()
def bare(db):
    """A business with only a name: nothing else may appear on its site."""
    business = add_business(db, "Новий заклад", phone=None, city=None, address=None)
    return business_snapshot(db, business)


def spec_for(snapshot, template="cafe", design="apple_glass", **kwargs) -> SiteSpec:
    return generate_spec(snapshot, template, design, **kwargs)


def test_catalog_has_four_designs_and_ten_templates():
    assert DESIGN_KEYS == ALL_DESIGNS
    assert set(DESIGNS) == set(ALL_DESIGNS)
    assert len(TEMPLATE_KEYS) == 10 and set(TEMPLATES) == set(TEMPLATE_KEYS)


@pytest.mark.parametrize("template", TEMPLATE_KEYS)
def test_every_template_renders_in_every_design(snapshot, template):
    for design in ALL_DESIGNS:
        spec = spec_for(snapshot, template, design)
        assert spec.category == template and spec.design_system == design
        assert [s.id for s in spec.sections] == [r.id for r in TEMPLATES[template].sections]
        assert spec.sections[0].type == "hero"

        preview = render_site(spec, mode="preview").html
        assert preview.startswith("<!doctype html>")
        assert f'data-design="{design}"' in preview and f"t-{template}" in preview
        assert rendered_ids(preview) == [s.id for s in spec.sections]

        public = render_site(spec, mode="public")
        assert rendered_ids(public.html) == public.sections
        assert 'class="ps-ph' not in body(public.html) and "Додайте" not in body(public.html)
        assert "data-ps-field" not in public.html


def test_design_systems_are_really_different(snapshot):
    specs = {design: spec_for(snapshot, "cafe", design) for design in ALL_DESIGNS}
    pages = {design: render_site(spec, mode="public").html for design, spec in specs.items()}

    for design, html in pages.items():
        assert asset_text(f"designs/{design}.css") in html
        for other in ALL_DESIGNS:
            if other != design:
                assert asset_text(f"designs/{other}.css") not in html
    assert len({json.dumps(s.theme.colors.model_dump()) for s in specs.values()}) == 4
    assert len({json.dumps(s.components.model_dump()) for s in specs.values()}) == 4
    assert len({(s.theme.fonts.heading, s.theme.fonts.body) for s in specs.values()}) >= 3
    variants = {d: tuple(s.variant for s in spec.sections) for d, spec in specs.items()}
    assert len(set(variants.values())) >= 3
    # Only Modern Motion ships its own extra script.
    assert "modern_motion.js" in DESIGNS["modern_motion"].scripts[0]
    assert all(not DESIGNS[d].scripts for d in ALL_DESIGNS if d != "modern_motion")


def test_generator_takes_only_real_business_data(snapshot):
    spec = spec_for(snapshot, "cafe")
    business = spec.business
    assert business.name == "Кава на розі"
    assert business.phones == ["+380671234567"]
    assert business.city == "Вінниця" and business.address == "вулиця Соборна, 15"
    assert business.hours and business.hours_source == "OpenStreetMap"
    assert {f.source for f in business.facts} == {"OpenStreetMap"}
    public = render_site(spec, mode="public").html
    assert 'href="tel:+380671234567"' in public
    assert "Пн–Пт" in public and "08:00" in public


def test_nothing_is_invented_for_an_empty_card(bare):
    for template in TEMPLATE_KEYS:
        spec = spec_for(bare, template)
        data = spec_json(spec)
        assert data["business"]["phones"] == [] and data["business"]["emails"] == []
        assert data["business"]["hours"] == [] and data["business"]["address"] == ""
        for section in data["sections"]:
            content = section["content"]
            for key in ("items", "members", "images", "questions", "quotes"):
                assert content.get(key, []) == [], (template, section["id"], key)
            assert not content.get("lede") and not content.get("body")
            assert section["type"] != "testimonials"
        public = render_site(spec, mode="public")
        text = body(public.html)
        assert not PRICE.search(text) and "★" not in text
        assert "tel:" not in text and "mailto:" not in text
        # Empty sections are not published at all; the editor shows what to add.
        assert public.skipped
        preview = body(render_site(spec, mode="preview").html)
        assert 'class="ps-ph' in preview and "Додайте" in preview


def test_template_is_suggested_by_category_or_name():
    assert suggest_for("cafe", "Кафе", "Будь-що") == "cafe"
    assert suggest_for(None, None, "Барбершоп Чуб") == "barbershop"
    assert suggest_for(None, None, "Стоматологія «Усмішка»") == "dentistry"
    assert suggest_for(None, None, "ТОВ Ромашка") is None


def test_section_order_and_visibility_follow_the_spec(snapshot):
    data = spec_json(spec_for(snapshot, "cafe"))
    by_id = {s["id"]: s for s in data["sections"]}
    wanted = ["hero", "gallery"] + [s["id"] for s in data["sections"]
                                    if s["id"] not in ("hero", "gallery")]
    for number, section_id in enumerate(wanted, start=1):  # the list itself stays as it was
        by_id[section_id]["order"] = number
    by_id["about"]["visible"] = False
    spec = SiteSpec.model_validate(data)
    ids = [s.id for s in spec.sections]
    assert ids[:3] == ["hero", "gallery", "about"]
    assert [s.order for s in spec.sections] == list(range(1, len(ids) + 1))
    html = render_site(spec, mode="preview").html
    assert rendered_ids(html) == [i for i in ids if i != "about"]
    assert 'id="about"' not in html


def test_sections_can_be_added_and_removed(snapshot):
    spec = spec_for(snapshot, "cafe")
    spec, first = new_section(spec, "faq")
    assert first == "faq"
    ids = [s.id for s in spec.sections]
    assert ids.index("faq") == ids.index("contact") - 1  # before Contacts by default
    spec, second = new_section(spec, "faq", after="hero", title="Питання")
    assert second == "faq-2"
    assert [s.id for s in spec.sections][1] == "faq-2"
    assert spec.section("faq-2").title == "Питання"
    with pytest.raises(ValueError):
        new_section(spec, "unknown")

    data = spec_json(spec)
    data["sections"] = [s for s in data["sections"] if s["id"] != "menu"]
    trimmed = SiteSpec.model_validate(data)
    assert "menu" not in [s.id for s in trimmed.sections]
    assert 'id="menu"' not in render_site(trimmed, mode="preview").html


def test_restyle_keeps_content_and_changes_the_look(snapshot):
    spec = spec_for(snapshot, "cafe", "apple_glass")
    spec.sections[0].content.title = "Своя назва"
    styled = restyle(spec, "premium_dark")
    assert styled.design_system == "premium_dark"
    assert [s.id for s in styled.sections] == [s.id for s in spec.sections]
    assert styled.sections[0].content.title == "Своя назва"
    assert styled.business == spec.business
    assert styled.theme.palette in set(DESIGNS["premium_dark"].palettes)
    assert styled.theme.colors != spec.theme.colors


def test_animation_settings_become_data_attributes(snapshot):
    data = spec_json(spec_for(snapshot, "cafe", "modern_motion"))
    data["sections"][1]["animation"].update(effect="slide-in", duration="slow", delay=200,
                                            stagger=True, hover="glow")
    spec = SiteSpec.model_validate(data)
    html = render_site(spec, mode="preview").html
    assert ('data-anim="slide-in" data-dur="slow" data-stagger="1" data-delay="200" '
            'data-hover="glow"') in html

    data["animation"].update(enabled=False, hover=False)
    html = render_site(SiteSpec.model_validate(data), mode="preview").html
    assert set(re.findall(r'<section[^>]*data-anim="([^"]+)"', html)) == {"none"}
    assert 'data-hover="none"' in html
    assert re.search(r'<html[^>]*class="[^"]*\banim-off\b', html)
    assert re.search(r'<html[^>]*class="[^"]*\bno-hover\b', html)


def test_responsive_markup(snapshot):
    data = spec_json(spec_for(snapshot, "barbershop", "premium_dark"))
    data["responsive"].update(mobile_menu="drawer", call_bar=True, mobile_columns=2)
    html = render_site(SiteSpec.model_validate(data), mode="public").html
    assert '<meta name="viewport" content="width=device-width, initial-scale=1' in html
    head = re.search(r"<html[^>]*>", html).group(0)
    for cls in ("m-drawer", "mcol-2", "has-callbar"):
        assert cls in head
    assert "@media (max-width" in html
    # Without a phone there is no call bar, even if it is switched on.
    data["business"]["phones"] = []
    head = re.search(r"<html[^>]*>", render_site(SiteSpec.model_validate(data)).html).group(0)
    assert "has-callbar" not in head


def test_page_runs_only_its_own_hashed_scripts(snapshot):
    for design in ALL_DESIGNS:
        html = render_site(spec_for(snapshot, "hotel", design), mode="public").html
        csp = unescape(re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"',
                                 html).group(1))
        assert "default-src 'none'" in csp and "script-src 'sha256-" in csp
        assert "unsafe-inline" not in csp and "form-action 'none'" in csp
        scripts = re.findall(r"<script[^>]*>", html)
        assert len(scripts) == 2 + len(DESIGNS[design].scripts)  # JSON-LD + runtime (+ design)
        assert not re.search(r"\son[a-z]+\s*=", body(html), re.IGNORECASE)
        assert "<iframe" not in html and "src=\"http" not in html


def test_user_text_is_always_escaped(db):
    business = add_business(db, "<script>alert('x')</script> Кава", phone=None)
    data = spec_json(spec_for(business_snapshot(db, business), "cafe"))
    data["sections"][0]["content"]["title"] = '"><img src=x onerror=alert(1)>'
    data["sections"][0]["content"]["subtitle"] = "</script><script>alert(2)</script>"
    data["meta"]["description"] = '"><b>опис</b>'
    html = render_site(SiteSpec.model_validate(data), mode="public").html
    assert "<script>alert" not in html and "<img src=x" not in html and "<b>опис" not in html
    assert "&lt;script&gt;alert(&#39;x&#39;)&lt;/script&gt;" in html
    assert "&lt;img src=x onerror=alert(1)&gt;" in html
    ld = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1)
    assert "<" not in ld and json.loads(ld)["name"].startswith("<script>")


@pytest.mark.parametrize("change", [
    lambda d: d["sections"][0]["content"]["primary"].update(kind="link",
                                                            target="javascript:alert(1)"),
    lambda d: d["sections"][0]["content"]["primary"].update(kind="link",
                                                            target="data:text/html,x"),
    lambda d: d["business"]["socials"].append({"platform": "instagram",
                                               "url": "javascript:alert(1)", "label": ""}),
    lambda d: d["business"].update(website="vbscript:msgbox"),
    lambda d: d["theme"]["colors"].update(accent="red;}body{display:none"),
    lambda d: d["sections"][0].update(id="Bad Id"),
    lambda d: d["sections"].append(dict(d["sections"][0], id="hero-2")),
    lambda d: d["sections"].append(dict(d["sections"][1])),
    lambda d: d["sections"][0].update(type="script"),
    lambda d: d.update(extra="field"),
    lambda d: d["sections"][1]["animation"].update(effect="explode"),
    lambda d: d["business"]["emails"].append("not-an-email"),
])
def test_spec_rejects_unsafe_or_unknown_values(snapshot, change):
    data = spec_json(spec_for(snapshot, "cafe"))
    change(data)
    with pytest.raises(ValidationError):
        SiteSpec.model_validate(data)


def test_spec_text_is_cleaned(snapshot):
    data = spec_json(spec_for(snapshot, "cafe"))
    data["sections"][0]["content"]["title"] = "  Кава\u200b\x00 на\u202e розі  "
    spec = SiteSpec.model_validate(data)
    assert spec.sections[0].content.title == "Кава на розі"
