"""Stage 12.4 (2.2.0): the pages of the sales workflow — the stepper and the shared phones in
the lead card, Quick Review on «Перевірка сайтів», «Відкрити знайдені в Leads» in Lead Finder
and Campaigns, the job context in «Ліди» and the «Позначити надісланою» dialog.
The behaviour in a real browser is described in QA_CHECKLIST.md; these tests pin the markup,
the texts and the safety rules the scripts rely on."""
import re
from pathlib import Path

from app.core.config import Settings
from tests.demo_data import create_business
from tests.test_stage11_5_sales import ITEM, patch, proposal

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "frontend" / "static" / "js"
CSS = ROOT / "frontend" / "static" / "css"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def function_body(source: str, name: str) -> str:
    start = source.index(f"function {name}(")
    depth, index = 0, source.index(") {", start) + 2  # after the parameters
    for position in range(index, len(source)):
        if source[position] == "{":
            depth += 1
        elif source[position] == "}":
            depth -= 1
            if depth == 0:
                return source[index:position + 1]
    raise AssertionError(name)


def test_version_2_2_0(client):
    assert Settings(_env_file=None).app_version == "2.2.0"
    assert client.get("/api/health").json()["version"] == "2.2.0"
    assert "2.2.0" in client.get("/settings").text
    for doc in ("README.md", "CHANGELOG.md", "PROJECT_STATUS.md", "PLAN.md", "QA_CHECKLIST.md",
                "ARCHITECTURE.md"):
        text = read(ROOT / doc)
        assert "2.2.0" in text and "2.1.1" in text and "2.1.0" in text, doc
    assert "## [2.2.0]" in read(ROOT / "CHANGELOG.md")
    assert re.search(r"12\.4.*Зроблено \(2\.2\.0\)", read(ROOT / "PLAN.md"))


def test_lead_card_has_the_stepper_and_shared_phones(client):
    lead = create_business(client, "Кава на Ринку")
    page = client.get(f"/leads/{lead['id']}").text
    head, progress = page.index('id="lc-head"'), page.index('id="lc-progress"')
    assert head < progress < page.index('id="lc-banner"')
    assert 'id="lc-phone-matches"' in page
    assert page.index('id="lc-contacts"') < page.index('id="lc-phone-matches"')
    # the short warning sits next to the phone at the top of the card
    assert page.index('id="lc-phone"') < page.index('id="lc-phone-alert"') < progress
    assert "/static/js/lead-progress.js" in page and "/static/js/lead-phones.js" in page


def test_stepper_script_is_read_only_and_names_every_action():
    source = read(JS / "lead-progress.js")
    assert "/api/crm/leads/${leadId}/progress" in source
    assert "POST" not in source and "PATCH" not in source and "DELETE" not in source
    assert "ps:lead-loaded" in source and "ps:comms-recommended" in source
    for action in ("connect", "send_demo", "log_result", "plan", "reminders"):
        assert f'"{action}"' in source, action
    assert "Не вдалося завантажити етапи" in source and "Спробувати ще раз" in source
    assert "CRM-статус не змінюється автоматично" in source
    render = function_body(source, "render")  # the next action comes before the steps
    assert render.index("nextBox(data.next_action)") < render.index('"wf-steps"')
    comms = read(JS / "lead-comms.js")
    assert "detail.intent" in comms and "detail.demoId" in comms


def test_shared_phones_merge_only_after_the_dialog():
    source = read(JS / "lead-phones.js")
    assert source.count("/merge`") == 1 and source.count("/different`") == 1
    merge = function_body(source, "merge")
    assert merge.index("await mergeDialog(match)") < merge.index("/merge`")
    assert "if (!keep) return;" in merge
    dialog = function_body(source, "mergeDialog")
    assert "showModal" in dialog and 'name: "keep"' in dialog
    assert "Цей телефон також є в інших лідах" in source
    assert "Нічого не об'єднується автоматично" in source
    load = function_body(source, "load")
    assert "/merge" not in load and "/different" not in load
    alert = function_body(source, "showAlert")
    assert "alert.hidden = pending === 0;" in alert  # pairs marked «різні» do not raise it
    assert "переглянути" in alert and "/merge" not in alert


def test_quick_review_markup(client):
    page = client.get("/verification").text
    for element in ("vf-review", "vf-city", "vf-category", "vf-q-google", "vf-q-maps", "vf-q-no",
                    "vf-q-yes", "vf-q-next", "vf-q-url", "vf-q-auto", "vf-q-left"):
        assert f'id="{element}"' in page, element
    assert '<option value="UNDETERMINED">' in page
    assert "Наступний невизначений" in page and "Власного сайту немає" in page
    assert 'aria-keyshortcuts="1"' in page and 'aria-keyshortcuts="ArrowRight"' in page
    assert "/static/js/crm-common.js" in page


def test_quick_review_keys_and_safety():
    source = read(JS / "verification.js")
    on_key = function_body(source, "onKey")
    assert "if (!state.review || !state.openId" in on_key  # keys only in the review mode
    assert "typing(event.target)" in on_key and "dialog[open]" in on_key
    assert 'event.key === "1"' in on_key and 'event.key === "2"' in on_key
    assert 'event.key === "ArrowRight"' in on_key
    assert "event.ctrlKey || event.metaKey || event.altKey" in on_key
    decide = function_body(source, "decide")
    assert "expected_status" in decide and "status_is_manual" in decide
    assert decide.index("PS.confirm") < decide.index("/manual`")
    assert "stale_status" in decide
    assert "https://www.google.com/search?q=" in source
    assert "https://www.google.com/maps/search/?api=1&query=" in source
    assert "/api/verification/businesses/next?" in source
    assert "ps.verification.review" in source and 'params.get("review") === "1"' in source
    # links are opened only by the person (no window.open, no fetch of Google)
    assert "window.open" not in source and "fetch(" not in source
    open_business = function_body(source, "openBusiness")
    assert "if (state.review) revealPanel();" in open_business
    css = read(CSS / "verification.css")
    assert ".vf-work.is-review" in css and "position: sticky" in css
    fit = function_body(source, "fitList")  # the list ends at the window bottom (no page scroll)
    assert "window.innerHeight" in fit and "stacked.matches" in fit


def test_found_leads_links_and_the_job_context():
    finder = read(JS / "lead-finder.js")
    assert "/leads?job_id=${job.id}" in finder and "Відкрити знайдені в Leads" in finder
    assert "/leads?job_id=${selectedJobId}" in finder
    campaigns = read(JS / "campaigns.js")
    assert "/leads?job_id=${run.discovery_job.id}" in campaigns
    leads = read(JS / "leads.js")
    assert re.search(r'"contact",\s*"job_id"', leads)
    assert "/api/discovery/jobs/${id}" in leads and "Знайдені пошуком #" in leads
    assert 'id="ld-job-context"' in read(ROOT / "frontend" / "templates" / "leads.html")


def test_leads_page_with_a_job_filter_opens(client):
    assert client.get("/leads?job_id=5").status_code == 200
    assert client.get("/lead-finder").status_code == 200


def test_mark_sent_dialog(client):
    lead = create_business(client, "Студія Тест")
    item = patch(client, proposal(client, lead["id"]), items=[ITEM])
    assert client.get(f"/proposals/{item['id']}").status_code == 200
    source = read(JS / "proposal-editor.js")
    mark = function_body(source, "markSent")
    assert mark.index("/send-preview") < mark.index("await sendDialog(preview)")
    assert mark.index("if (!options) return;") < mark.index("/status`")
    dialog = function_body(source, "sendDialog")
    assert "Програма нічого не надсилає сама" in dialog
    assert "Не нагадувати" in dialog and "Нове нагадування не створюється" in dialog
    assert "record_interaction" in dialog and "follow_up_days" in dialog
    transition = function_body(source, "transition")
    assert 'choice.key === "SENT"' in transition
