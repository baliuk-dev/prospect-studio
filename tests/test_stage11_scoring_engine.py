"""Stage 11.1: the scoring calculation itself (pure: no database).

Every factor is explained, missing data is "Невідомо" (no points, lower completeness,
never guessed), penalties are visible, DO_NOT_CONTACT / CLIENT are excluded.
"""
import pytest
from pydantic import ValidationError

from app.models.business import ContactType
from app.models.crm import CrmStatus, InteractionKind
from app.models.scoring import ScoreTier
from app.models.verification import WebsiteStatus
from app.schemas.scoring import ScoringRules, ScoringRulesIn
from app.services.scoring.engine import FACTORS, LeadInputs, closed_signs, evaluate
from app.services.scoring.rules import defaults


def lead(**fields) -> LeadInputs:
    return LeadInputs(business_id=1, crm_status=fields.pop("crm_status", CrmStatus.NEW), **fields)


def factor(result, key):
    return next(f for f in result.factors if f["key"] == key)


def best_lead(**extra) -> LeadInputs:
    """Every factor known and at its maximum."""
    values = dict(
        website_status=WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE, category_id=3,
        category_name="Кав'ярні", contact_types={ContactType.PHONE, ContactType.INSTAGRAM},
        interaction_kinds={InteractionKind.CLIENT_REPLY},
        osm_tags={"amenity": "cafe", "opening_hours": "Mo-Su 08:00-20:00"},
    )
    values.update(extra)
    return lead(**values)


def rules_with(**changes) -> ScoringRules:
    rules = defaults()
    data = rules.model_dump()
    for key, value in changes.items():
        if isinstance(value, dict):
            data[key].update(value)
        else:
            data[key] = value
    return ScoringRules.model_validate(data)


HIGH = rules_with(niche_values={"3": "HIGH"})


def test_a_lead_without_any_data_scores_zero_and_everything_is_unknown():
    result = evaluate(lead(), defaults())
    assert result.score == 0 and result.tier == ScoreTier.COLD
    assert result.completeness == 0
    assert [f["key"] for f in result.factors] == list(FACTORS)
    assert all(f["known"] is False and f["points"] == 0 and f["fraction"] is None
               for f in result.factors)
    # what is missing is said, and the card offers the next step
    hints = {f["key"]: f["hint"] for f in result.factors}
    assert hints["website"] == "verify_website" and hints["reachability"] == "add_contact"
    assert hints["response"] == "log_interaction"
    assert factor(result, "website")["detail"] == "Сайт ще не перевірено"
    assert result.penalties == [] and result.excluded_reason is None


def test_the_best_lead_scores_100_with_full_completeness():
    result = evaluate(best_lead(), HIGH)
    assert result.score == 100 and result.tier == ScoreTier.HOT and result.completeness == 100
    assert sum(f["max_points"] for f in result.factors) == pytest.approx(100, abs=0.5)
    assert all(f["points"] == f["max_points"] for f in result.factors)


@pytest.mark.parametrize("status,url,fraction", [
    (WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE, None, 1.0),
    (WebsiteStatus.WEBSITE_NOT_FOUND, None, 0.9),
    (WebsiteStatus.WEBSITE_BROKEN, None, 0.8),
    (WebsiteStatus.UNCERTAIN, None, 0.4),
    (WebsiteStatus.UNCERTAIN, "https://kava.ua", 0.2),
    (WebsiteStatus.WEBSITE_FOUND, "https://kava.ua", 0.0),
    (None, None, None),
])
def test_website_factor(status, url, fraction):
    item = factor(evaluate(lead(website_status=status, website_url=url), defaults()), "website")
    assert item["fraction"] == fraction
    assert item["known"] is (fraction is not None)
    assert item["points"] == round(35 * (fraction or 0), 1)  # default weights sum to 100


@pytest.mark.parametrize("types,fraction", [
    ({ContactType.PHONE}, 1.0),
    ({ContactType.EMAIL}, 0.6),
    ({ContactType.TELEGRAM}, 0.6),
    ({ContactType.FACEBOOK}, 0.4),
    (set(), None),
])
def test_reachability_factor(types, fraction):
    item = factor(evaluate(lead(contact_types=types), defaults()), "reachability")
    assert item["fraction"] == fraction
    assert (item["hint"] is None) is (fraction == 1.0)


def test_online_factor_needs_social_networks_and_no_website():
    social = {ContactType.INSTAGRAM}
    assert factor(evaluate(lead(contact_types=social), defaults()), "online")["fraction"] == 1.0
    with_site = lead(contact_types=social, website_status=WebsiteStatus.WEBSITE_FOUND)
    assert factor(evaluate(with_site, defaults()), "online")["fraction"] == 0.0
    unknown = factor(evaluate(lead(contact_types={ContactType.PHONE}), defaults()), "online")
    assert unknown["known"] is False and unknown["detail"] == "Соцмереж не знайдено"


def test_active_factor_uses_opening_hours_or_a_verified_contact():
    hours = lead(osm_tags={"opening_hours": "Mo-Fr 09:00-18:00"})
    assert factor(evaluate(hours, defaults()), "active")["fraction"] == 1.0
    assert factor(evaluate(lead(verified_contact=True), defaults()), "active")["fraction"] == 1.0
    assert factor(evaluate(lead(), defaults()), "active")["known"] is False


def test_niche_factor_follows_the_users_niche_values():
    plain = lead(category_id=3, category_name="Кав'ярні")
    item = factor(evaluate(plain, defaults()), "niche")
    assert item["known"] is False and item["hint"] == "set_niche"
    assert "Кав'ярні" in item["detail"]
    for value, fraction in (("HIGH", 1.0), ("MEDIUM", 0.6), ("LOW", 0.25)):
        rules = rules_with(niche_values={"3": value})
        assert factor(evaluate(plain, rules), "niche")["fraction"] == fraction
    no_category = factor(evaluate(lead(), HIGH), "niche")
    assert no_category["known"] is False and no_category["hint"] is None


@pytest.mark.parametrize("kinds,status,fraction", [
    ({InteractionKind.CLIENT_REPLY}, CrmStatus.CONTACTED, 1.0),
    ({InteractionKind.MEETING}, CrmStatus.NEW, 1.0),
    (set(), CrmStatus.INTERESTED, 1.0),
    (set(), CrmStatus.NEGOTIATION, 1.0),
    ({InteractionKind.CALL}, CrmStatus.CONTACTED, 0.0),
    (set(), CrmStatus.CONTACTED, 0.0),
    ({InteractionKind.NOTE}, CrmStatus.NEW, None),
    (set(), CrmStatus.TO_CONTACT, None),
])
def test_response_factor(kinds, status, fraction):
    item = factor(evaluate(lead(interaction_kinds=kinds, crm_status=status), defaults()),
                  "response")
    assert item["fraction"] == fraction


def test_unknown_factors_do_not_give_points_and_lower_completeness():
    # Only the website is known: 31.5 points of 35, completeness 35 %.
    result = evaluate(lead(website_status=WebsiteStatus.WEBSITE_NOT_FOUND), defaults())
    assert result.score == 32 and result.completeness == 35
    assert [f["key"] for f in result.factors if f["known"]] == ["website"]


def test_closed_signs_and_the_penalty():
    assert closed_signs({"disused:shop": "bakery"}) == ["disused:shop=bakery"]
    assert closed_signs({"was:amenity": "cafe", "opening_hours": "closed"}) == [
        "was:amenity=cafe", "opening_hours=closed"]
    assert closed_signs({"shop": "vacant"}) == ["shop=vacant"]
    assert closed_signs({"disused": "yes"}) == ["disused=yes"]
    assert closed_signs({"disused:name": "x", "opening_hours": "Mo-Fr 09:00-18:00"}) == []

    closed = best_lead(osm_tags={"disused:amenity": "cafe"})
    result = evaluate(closed, HIGH)
    assert factor(result, "active")["fraction"] == 0.0
    [penalty] = result.penalties
    assert penalty["key"] == "closed" and penalty["points"] == -50.0
    assert "disused:amenity=cafe" in penalty["detail"]
    assert result.score == 100 - 10 - 50  # the active factor gives 0, then the penalty


def test_rejected_penalty_and_a_zero_penalty_is_not_shown():
    rejected = best_lead(crm_status=CrmStatus.REJECTED, interaction_kinds=set())
    result = evaluate(rejected, HIGH)
    assert [p["key"] for p in result.penalties] == ["rejected"]
    assert result.score == 90 - 30
    off = rules_with(niche_values={"3": "HIGH"}, penalties={"rejected": 0})
    assert evaluate(rejected, off).penalties == [] and evaluate(rejected, off).score == 90


def test_the_score_never_goes_below_zero():
    result = evaluate(lead(crm_status=CrmStatus.REJECTED, osm_tags={"shop": "vacant"}), defaults())
    assert result.score == 0 and len(result.penalties) == 2


@pytest.mark.parametrize("status,reason", [
    (CrmStatus.DO_NOT_CONTACT, "Не контактувати"),
    (CrmStatus.CLIENT, "клієнт"),
])
def test_do_not_contact_and_clients_are_excluded_but_still_explained(status, reason):
    result = evaluate(best_lead(crm_status=status), HIGH)
    assert result.tier == ScoreTier.EXCLUDED and result.score == 0
    assert reason in result.excluded_reason
    assert result.completeness == 100 and all(f["known"] for f in result.factors)


def test_tiers_follow_the_thresholds():
    item = lead(website_status=WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE,
                contact_types={ContactType.PHONE})  # 35 + 20 = 55
    assert evaluate(item, defaults()).score == 55
    assert evaluate(item, defaults()).tier == ScoreTier.WARM
    assert evaluate(item, rules_with(thresholds={"hot": 55, "warm": 30})).tier == ScoreTier.HOT
    assert evaluate(item, rules_with(thresholds={"hot": 90, "warm": 56})).tier == ScoreTier.COLD


def test_weights_are_relative_and_a_zero_weight_turns_a_factor_off():
    item = lead(website_status=WebsiteStatus.MANUAL_CONFIRMED_NO_WEBSITE)
    only_site = rules_with(weights={"website": 50, "reachability": 0, "online": 0, "active": 0,
                                    "niche": 0, "response": 0})
    result = evaluate(item, only_site)
    assert result.score == 100 and result.completeness == 100
    assert factor(result, "reachability")["max_points"] == 0
    doubled = rules_with(weights={k: v * 2 for k, v in defaults().weights.model_dump().items()})
    assert evaluate(item, doubled).score == evaluate(item, defaults()).score


def test_rules_validation():
    with pytest.raises(ValidationError):
        ScoringRulesIn(thresholds={"hot": 40, "warm": 40})
    with pytest.raises(ValidationError):
        ScoringRulesIn(weights={k: 0 for k in FACTORS})
    with pytest.raises(ValidationError):
        ScoringRulesIn(weights={"website": 101})
    with pytest.raises(ValidationError):
        ScoringRulesIn(penalties={"closed": -1})
    for bad in ({"abc": "HIGH"}, {"0": "HIGH"}, {"3": "SUPER"}):
        with pytest.raises(ValidationError):
            ScoringRulesIn(niche_values=bad)
    assert ScoringRulesIn(niche_values={"3": "LOW"}).niche_values == {"3": "LOW"}


def test_the_explanation_is_complete_and_serialisable():
    result = evaluate(best_lead(crm_status=CrmStatus.REJECTED), HIGH)
    data = result.breakdown()
    assert set(data) == {"factors", "penalties", "excluded_reason"}
    for item in data["factors"] + data["penalties"]:
        assert {"key", "label", "kind", "weight", "max_points", "known", "fraction", "points",
                "detail", "hint"} <= set(item)
        assert item["label"] and item["detail"]
