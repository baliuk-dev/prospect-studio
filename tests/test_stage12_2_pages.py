"""Stage 12.2 (2.1.0): pages of the daily work — the version, the navigation and the
Dashboard (part F), the compact «Ліди» list (A), the lead card (D), «Надіслати клієнту» in
Demo Studio (C), the recommended template in «Зв'язатися» (E) and the focus mode of the
Demo Studio editor (G). The behaviour in a real browser is described in QA_CHECKLIST.md;
these tests pin the markup, the texts and the safety rules the scripts rely on."""
import re
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.navigation import NAV_ITEMS
from tests.crm_data import set_status
from tests.demo_data import create_business, create_demo
from tests.test_demo_frontend_js import JS_DIR, NODE, node_test
from tests.test_stage12_1_client_link import TUNNEL, publish, set_tunnel

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "frontend" / "static" / "js"
CSS = ROOT / "frontend" / "static" / "css"
TEMPLATES = ROOT / "frontend" / "templates"
NAV = ["Мій день", "Dashboard", "Lead Finder", "Перевірка сайтів", "Ліди", "Demo Studio",
       "Продажі", "Звіти", "Налаштування"]
CHANGED_JS = ("leads.js", "lead-card.js", "lead-comms.js", "lead-queue.js", "today.js",
              "dashboard.js", "demo-publish.js", "demo-editor.js", "crm-common.js")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ---------- version ----------

def test_version_2_1_0(client):
    # 2.1.1 (stage 12.3) keeps 2.1.0 in the docs; the exact current version is checked in
    # tests/test_stage12_3_lists.py.
    version = Settings(_env_file=None).app_version
    assert tuple(int(part) for part in version.split(".")) >= (2, 1, 0)
    assert client.get("/api/health").json()["version"] == version
    assert version in client.get("/settings").text
    for name in ("README.md", "CHANGELOG.md", "PROJECT_STATUS.md", "PLAN.md", "QA_CHECKLIST.md",
                 "ARCHITECTURE.md"):
        text = read(ROOT / name)
        assert "2.1.0" in text and "2.0.1" in text, name


# ---------- F: navigation and Dashboard ----------

def test_navigation_follows_the_daily_work(client):
    assert [item.label for item in NAV_ITEMS] == NAV
    page = client.get("/").text
    sidebar = page[page.index('class="sidebar'):]
    positions = [sidebar.index(f">{label}<") for label in NAV]
    assert positions == sorted(positions)
    for old in ("Leads Database", "Website Verification", "Excel &amp; Reports", ">Settings<"):
        assert old not in sidebar, old


def test_every_navigation_link_opens(client):
    for item in NAV_ITEMS:
        response = client.get(item.path)
        assert response.status_code == 200, item.path
        assert f"<title>{item.label}" in response.text or item.label in response.text, item.path


def test_dashboard_kpis_open_the_filtered_lists(client):
    page = client.get("/").text
    pattern = r'<a class="card kpi kpi--link[^"]*" href="([^"]+)"[^>]*data-kpi="([a-z_]+)"'
    links = dict(re.findall(pattern, page))
    assert links, "KPI cards are links"
    by_key = {key: href for href, key in links.items()}
    assert by_key["leads_total"] == "/leads"
    assert by_key["confirmed_no_website"] == "/leads?website_status=MANUAL_CONFIRMED_NO_WEBSITE"
    assert by_key["website_not_found"] == "/leads?website_status=WEBSITE_NOT_FOUND"
    assert by_key["needs_verification"] == "/verification?status=UNCERTAIN"
    for href in links:
        assert client.get(href.split("#")[0]).status_code == 200, href
    for status in ('NEW', 'INTERESTED', 'CLIENT'):
        href = f'/leads?crm_status={status}'
        assert f'href="{href}"' in page, href


def test_website_filters_of_the_kpis_are_real(client):
    lead = create_business(client, "Без сайту")
    create_business(client, "Інший")
    marked = client.post(f"/api/verification/businesses/{lead['id']}/manual",
                         json={"decision": "NO_WEBSITE"})
    assert marked.status_code == 200
    status = "MANUAL_CONFIRMED_NO_WEBSITE"
    found = client.get("/api/crm/leads", params={"website_status": status})
    assert [item["id"] for item in found.json()["items"]] == [lead["id"]]
    # opening the filtered list does not touch the manual decision
    card = client.get(f"/api/crm/leads/{lead['id']}").json()
    assert status in str(card)


def test_verification_page_takes_the_status_from_the_url():
    source = read(JS / "verification.js")
    assert "URLSearchParams" in source and "status" in source


def test_dashboard_has_no_system_or_module_blocks(client):
    page = client.get("/").text
    assert "Модулі платформи" not in page and "Стан системи" not in page
    assert 'data-sys="database"' not in page
    settings = client.get("/settings").text  # the diagnostics stay in Settings
    assert "Версія" in settings and "Застосовані" in settings


def test_top_leads_have_a_contact_button():
    source = read(JS / "dashboard.js")
    assert "#cm-connect" in source and "Зв'язатися" in source


# ---------- A: compact «Ліди» ----------

def test_leads_list_has_the_compact_filter_bar(client):
    page = client.get("/leads").text
    main = page[page.index('class="ld-filters__main'):page.index('id="ld-more"')]
    for marker in ('name="q"', 'name="crm_status"', 'name="city"', 'name="sort"',
                   'id="ld-more-btn"', 'id="ld-more-label"', 'aria-controls="ld-more"'):
        assert marker in main, marker
    more = page[page.index('id="ld-more"'):page.index('id="ld-chips"')]
    for name in ("priority", "website_status", "category_id", "action", "interaction", "contact",
                 "score_tier", "score_min", "tag"):
        assert f'name="{name}"' in more, name
    assert 'id="ld-chips"' in page and 'id="ld-compact"' in page and 'aria-pressed="false"' in page


def test_bulk_bar_is_hidden_until_a_lead_is_selected(client):
    page = client.get("/leads").text
    bar = re.search(r'<div class="ld-bulk" id="ld-bulk"[^>]*>', page).group(0)
    assert " hidden" in bar
    card_end = page.index("</article>", page.index('id="ld-card"'))
    assert page.index('id="ld-bulk"') > card_end  # fixed bar outside the card
    for marker in ("Скасувати вибір", 'id="ld-clear"', 'id="ld-selected"', 'id="ld-bulk-status-go"',
                   'id="ld-bulk-priority-go"', 'id="ld-bulk-reminder"', 'id="ld-bulk-verify"',
                   'id="ld-bulk-export"', 'id="ld-bulk-tag-add"', 'id="ld-bulk-tag-remove"',
                   'id="ld-bulk-toggle"'):
        assert marker in page, marker


def test_leads_script_chips_compact_and_selection():
    source = read(JS / "leads.js")
    for text in ('"ps.leads.compact"', "Фільтри (", "Очистити всі", "ld-chip__x",
                 "Прибрати фільтр", "has-ld-selection", "els.bulk.hidden = count === 0",
                 "Зв'язатися", "Записати взаємодію", "Запланувати дію", "не заплановано"):
        assert text in source, text
    styles = read(CSS / "crm.css")
    assert ".ld-bulk {" in styles and "position: fixed" in styles
    assert ".ld-card.is-compact" in styles


def test_leads_page_keeps_old_ids(client):
    page = client.get("/leads").text
    for marker in ('id="ld-table"', 'id="ld-rows"', 'id="ld-count"', 'id="ld-select-all"',
                   'id="ld-page-all"', 'id="ld-prev"', 'id="ld-next"', 'id="ld-filters"',
                   'id="ld-reset"', 'id="ld-view-save"', 'id="ld-export-open"'):
        assert marker in page, marker


# ---------- D: the lead card ----------

def test_card_header_and_quick_actions(client):
    lead = create_business(client, "Картка")
    page = client.get(f"/leads/{lead['id']}").text
    head = page[page.index('id="lc-head"'):page.index("</section>", page.index('id="lc-head"'))]
    for marker in ('id="lc-name"', 'id="lc-sub"', 'id="lc-phone"', 'id="lc-badges"',
                   'id="lc-status"', 'id="lc-priority"', 'id="lc-quick"'):
        assert marker in head, marker
    source = read(JS / "lead-card.js")
    for marker in ("lc-q-call", "lc-q-copy", "Подзвонити", "Копіювати телефон", "lc-q-telegram",
                   "lc-q-viber", "lc-q-whatsapp", "lc-q-connect", "Зв'язатися за шаблоном",
                   "lc-q-demo", "Створити демо", "Відкрити демо", "lc-q-proposal",
                   "Підготувати КП", "lc-q-result", "Записати результат", "lc-q-plan",
                   "Запланувати дію", "is-off", '"ps.card.sections"'):
        assert marker in source, marker


def test_card_sections_order_and_folds(client):
    lead = create_business(client, "Порядок")
    page = client.get(f"/leads/{lead['id']}").text
    order = ['id="lc-head"', 'id="cm-connect"', 'id="lc-contacts-card"', 'id="lc-site-card"',
             'id="lc-demos-card"', 'id="sl-card"', 'id="lc-timeline-card"',
             'id="lc-reminders-card"', 'id="lc-history-card"', 'id="lc-tech-card"']
    positions = [page.index(marker) for marker in order]
    assert positions == sorted(positions)
    assert page.count('class="lc-col"') == 2
    for fold in ("score", "facts", "history", "tech"):
        tag = re.search(rf'<details[^>]*data-fold="{fold}"[^>]*>', page).group(0)
        assert " open" not in tag, fold  # folded by default, the choice is remembered
    # nothing removed: the old controls are still there
    for marker in ('id="lc-int-form"', 'id="lc-edit-form"', 'id="lc-contact-form"',
                   'id="lc-rem-form"', 'id="lc-status-history"', 'id="lc-meta"',
                   'id="lc-sources"', 'id="lc-demo-create"', 'id="lc-demos"'):
        assert marker in page, marker
    styles = read(CSS / "crm.css")
    two_columns = r"\.lc-grid\s*\{[^}]*grid-template-columns:\s*minmax\(0, 1fr\) minmax\(0, 1fr\)"
    assert re.search(two_columns, styles)
    one_column = (r"@media \(max-width: 1100px\) \{ \.lc-grid \{ "
                  r"grid-template-columns: minmax\(0, 1fr\)")
    assert re.search(one_column, styles)


def test_card_of_a_do_not_contact_lead_still_opens(client):
    lead = create_business(client, "Не турбувати")
    set_status(client, lead["id"], "DO_NOT_CONTACT")
    assert client.get(f"/leads/{lead['id']}").status_code == 200
    rec = client.get(f"/api/crm/leads/{lead['id']}/recommendation").json()
    assert rec["contact_allowed"] is False


# ---------- C: «Надіслати клієнту» ----------

def test_publication_tells_the_lead_and_the_client_link(client):
    lead = create_business(client, "Публікація")
    demo = create_demo(client, lead["id"])
    set_tunnel(client)
    page = publish(client, demo["id"])
    out = client.get(f"/api/demo-studio/demos/{demo['id']}/publication").json()
    assert out["business_id"] == lead["id"] and out["demo_site_id"] == demo["id"]
    link = out["client_link"]
    assert link["state"] == "ready" and link["url"] == page["url"]
    assert link["url"].startswith(TUNNEL)
    assert link["outdated"] is False


def test_publication_without_public_address_is_not_sendable(client):
    lead = create_business(client, "Локально")
    demo = create_demo(client, lead["id"])
    publish(client, demo["id"])
    link = client.get(f"/api/demo-studio/demos/{demo['id']}/publication").json()["client_link"]
    assert link["state"] != "ready" and link["url"] is None


def test_send_to_client_button_rules():
    source = read(JS / "demo-publish.js")
    assert "Надіслати клієнту" in source
    assert "?intent=demo_ready&demo=${demoId}#cm-connect" in source
    assert 'link.state === "ready"' in source and "link.url" in source
    assert "Спершу опублікуй демо" in source  # no public link: disabled with the reason
    assert "Публікація застаріла" in source and "Оновити публікацію" in source
    assert re.search(r'id: "pb-send", disabled: true', source)
    comms = read(JS / "lead-comms.js")
    for text in ('"intent"', '"demo"', "demo_id", "/recommendation", "Повернути рекомендований"):
        assert text in comms, text


# ---------- E: the recommended template in «Зв'язатися» ----------

def test_connect_block_shows_the_reason_and_blocks_unfinished_text():
    source = read(JS / "lead-comms.js")
    for text in ("Рекомендовано", "Чому: ", "cm-rec", "C.unresolvedVars", "cm-unresolved",
                 "ps:outcome-logged"):
        assert text in source, text
    assert "location.assign" not in source.split("function submitLog", 1)[-1][:200]


def test_nothing_is_sent_automatically():
    """Links open a messenger only on the person's click; no fetch posts a message."""
    source = read(JS / "lead-comms.js")
    assert "window.open(" not in source or "click" in source
    assert "/send" not in source


@pytest.mark.skipif(NODE is None, reason="Node.js не встановлено: JS-тести пропущено")
def test_unresolved_variables_in_node():
    node_test(JS_DIR / "crm-vars.test.js")


# ---------- G: focus mode ----------

def test_focus_mode_button_and_styles(client):
    lead = create_business(client, "Фокус")
    demo = create_demo(client, lead["id"])
    page = client.get(f"/demo-studio/{demo['id']}").text
    assert 'id="de-focus"' in page and "Режим фокусу" in page and 'aria-pressed="false"' in page
    source = read(JS / "demo-editor.js")
    for text in ('"ps.demo.focus"', "Вийти з режиму фокусу", "Режим фокусу", "dataset.focus",
                 "layoutStage"):
        assert text in source, text
    styles = read(CSS / "demo-studio.css")
    assert '[data-focus="on"] .sidebar' in styles and '[data-focus="on"] .app' in styles


# ---------- safety of the changed scripts ----------

@pytest.mark.parametrize("name", CHANGED_JS)
def test_changed_scripts_build_dom_safely(name):
    source = read(JS / name)
    for unsafe in (".innerHTML =", ".innerHTML=", "insertAdjacentHTML", "outerHTML =",
                   "document.write(", "eval("):
        assert unsafe not in source, (name, unsafe)
