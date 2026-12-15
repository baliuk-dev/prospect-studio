"""UX sandbox: Settings in five sections; every old URL still works; nothing is lost."""
import re
from pathlib import Path

import pytest

TEMPLATES = Path(__file__).resolve().parents[1] / "frontend" / "templates"
SECTIONS = ["Загальні", "Контакт із клієнтом", "Оцінка лідів", "Довідники", "Резервні копії"]
PAGES = {  # url -> (active section, active inner tab or None)
    "/settings": ("Загальні", None),
    "/settings/profile": ("Контакт із клієнтом", "Мої дані"),
    "/settings/templates": ("Контакт із клієнтом", "Шаблони"),
    "/settings/arguments": ("Контакт із клієнтом", "Аргументи"),
    "/settings/scoring": ("Оцінка лідів", None),
    "/settings/categories": ("Довідники", "Категорії"),
    "/settings/geography": ("Довідники", "Географія"),
    "/settings/backups": ("Резервні копії", None),
}


def nav(text: str) -> str:
    return text[text.index('<div class="st-nav">'):text.index("</div>", text.index('<div class="st-nav">'))]


@pytest.mark.parametrize("url", list(PAGES))
def test_every_settings_page_has_the_five_sections(client, url):
    page = client.get(url)
    assert page.status_code == 200
    block = nav(page.text)
    labels = re.findall(r'class="tabs__link[^"]*"[^>]*>([^<]+)</a>', block)
    assert labels == SECTIONS
    section, inner = PAGES[url]
    assert page.text.count('aria-current="true"') == 1  # only the innermost active link
    if inner:
        assert re.search(rf'class="tabs__link is-section"[^>]*>{section}</a>', block)
        assert re.search(rf'class="st-sub__link"[^>]*aria-current="true">{inner}</a>', block)
    else:
        assert re.search(rf'class="tabs__link"[^>]*aria-current="true">{section}</a>', block)
        assert 'class="st-sub"' not in block


def test_general_page_links_and_folded_diagnostics(client):
    page = client.get("/settings").text
    for href in ("/settings/profile", "/settings/templates", "/settings/arguments", "/settings/scoring",
                 "/settings/categories", "/settings/geography", "/settings/backups",
                 "/proposals/services#sv-settings-card", "/demo-studio/public", "/reports/analytics#an-goals-title"):
        assert f'href="{href}"' in page, href
    assert '<details class="card st-diag" id="st-diag">' in page  # folded when migrations are applied
    assert "Версія" in page and "Застосовані" in page and 'id="ui-animations"' in page


def test_stage113_gates_and_forms_are_kept(client):
    for url, marker in (("/settings/profile", 'id="cm-profile"'), ("/settings/templates", 'id="cm-templates"'),
                        ("/settings/arguments", 'id="ar-root"'), ("/settings/scoring", 'id="sc-root"'),
                        ("/settings/categories", 'id="cat-list"'), ("/settings/geography", 'id="geo-import-form"'),
                        ("/settings/backups", 'id="bk-create"')):
        assert marker in client.get(url).text, url
    for url in ("/settings/templates", "/settings/arguments"):
        assert "stage113" not in client.get(url).text  # rendered, not leaked; the gate stays in the template
    assert "{% if not stage113 %}" in (TEMPLATES / "settings_templates.html").read_text(encoding="utf-8")
    assert "{% if not stage113 %}" in (TEMPLATES / "settings_arguments.html").read_text(encoding="utf-8")


def test_geography_has_no_picker_demo_but_lead_finder_keeps_the_picker(client):
    assert "Вибір місця пошуку" not in client.get("/settings/geography").text
    assert 'id="lf-picker"' in client.get("/lead-finder").text
