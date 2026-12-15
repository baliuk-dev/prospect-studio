"""UX sandbox: the plain «Ручне рішення» form asks before replacing a person's decision.

Static checks of frontend/static/js/verification.js (the behaviour itself is covered by
_tools/ui_check_manual_confirm.mjs in a real browser).
"""
from pathlib import Path

from tests.test_stage12_4_pages import function_body, read

JS = Path(__file__).resolve().parents[1] / "frontend" / "static" / "js"


def test_manual_form_confirms_before_replacing_a_person_decision():
    source = read(JS / "verification.js")
    save = function_body(source, "saveManual")
    # the confirmation only for a decision of a person, and before any request
    assert "state.detail.status_is_manual" in save
    assert "PS.confirm" in save and save.index("PS.confirm") < save.index("/manual`")
    # what the dialog shows: both decisions and the two buttons
    assert "Поточне рішення" in save and "Нове рішення" in save
    assert 'confirmLabel: "Замінити рішення"' in save
    # cancel returns before the request; the ordinary mechanism is unchanged
    assert "if (!ok" in save and save.index("if (!ok") < save.index("/manual`")
    assert "expected_status" in save and "stale_status" in save


def test_quick_review_decide_is_untouched():
    source = read(JS / "verification.js")
    decide = function_body(source, "decide")
    assert decide.index("PS.confirm") < decide.index("/manual`")
    assert "Замінити ручне рішення?" in decide
