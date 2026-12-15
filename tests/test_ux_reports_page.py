"""UX sandbox: the compact Reports page keeps every report, metric, filter and export.

Static checks of the template and reports.js (the behaviour is covered in a real browser by
_tools/ui_check_reports.mjs).
"""
from pathlib import Path

from tests.test_stage12_4_pages import function_body, read

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "frontend" / "static" / "js" / "reports.js"
TEMPLATE = ROOT / "frontend" / "templates" / "reports.html"

SECTIONS = ("funnel", "timeline", "activity", "geography", "categories", "websites", "contacts")
FILTER_IDS = ("rp-region", "rp-city", "rp-category", "rp-status", "rp-priority", "rp-website", "rp-contact")


def test_every_section_filter_and_export_entry_is_in_the_page(client):
    page = client.get("/reports").text
    for key in SECTIONS:
        assert f'data-section="{key}"' in page and f'data-export-section="{key}"' in page, key
    for element in FILTER_IDS + ("rp-period-chips", "rp-date-from", "rp-date-to", "rp-reset", "rp-applied",
                                 "rp-export-report", "rp-export-leads", "rp-export-chosen", "rp-x-sections",
                                 "rp-kpis", "rp-kpis-more", "rp-notes", "rp-generated"):
        assert f'id="{element}"' in page, element
    # five collapsible groups, the most important open by default
    for group, expanded in (("sales", "true"), ("activity", "true"), ("market", "false"), ("reach", "false"), ("notes", "false")):
        assert f'data-group="{group}"' in page, group
        assert f'aria-controls="rp-g-{group}"' in page
    assert page.count('class="rp-group__toggle" aria-expanded="true"') == 2


def test_all_twelve_overview_metrics_are_rendered():
    kpis = function_body(read(JS), "renderKpis")
    for field in ("o.total", "o.new", "o.in_work", "o.interested", "o.clients", "o.rejected", "o.do_not_contact",
                  "o.with_contacts", "o.without_contacts", "o.website_found", "o.confirmed_no_website", "o.uncertain"):
        assert field in kpis, field


def test_calculations_and_exports_still_come_from_the_server():
    source = read(JS)
    assert 'PS.api(`/api/reports?${query()}`)' in source  # the numbers: the server, unchanged
    for render in ("renderFunnel", "renderTimeline", "renderGeography", "renderCategories", "renderWebsites",
                   "renderContacts", "renderActivity", "renderNotes"):
        assert f"{render}(report)" in source, render
    export = function_body(source, "exportReport")
    assert "/api/reports/export?${query()}${sections}" in export and "&sections=" in export
    assert "PS.exportLeads.open" in function_body(source, "exportLeads")  # modes, presets, sheets, columns
    assert '"/api/reports/export/options"' in source
    # the export menu is not closed by the synthetic click that starts a download
    assert "event.isTrusted" in source
