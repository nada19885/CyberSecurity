import pytest

from bsf_portal import rules as R
from tests import synthetic as S


@pytest.fixture(scope="module")
def rules():
    return R.extract_rules(S.save_bytes(S.build_synthetic_isra()))


def test_ratings_users_bands_and_group_carry_forward(rules):
    assert rules.ratings["access"]["Internet Facing"] == 4
    assert rules.ratings["availability"]["Mission Critical"] == 4
    groups = [(b.group, b.low, b.high, b.rating) for b in rules.user_bands]
    assert groups[:3] == [("Internal", 1, 50, 1), ("Internal", 51, 200, 2), ("Internal", 201, 900, 3)]
    assert groups[3:] == [("External/Public", 1, 50, 1), ("External/Public", 51, 400, 2), ("External/Public", 400, None, 3)]


def test_bands_conditions_and_matrix_are_read_from_the_document(rules):
    assert rules.criticality_bands == tuple(S.SYNTH_BANDS)
    assert rules.crown_jewel_conditions == {"score", "transactional", "internet_facing", "critical_infrastructure"}
    assert rules.crown_jewel_score == (22, 27)
    assert rules.impact_labels() == S.IMPACTS and rules.likelihood_labels() == S.LIKELIHOODS
    assert R.severity_for(rules, "High", "Likely") == ("High", 16)
    assert R.severity_for(rules, "very low", "very rare") == ("Very Low", 1)


def test_warnings_flag_gaps_and_overlaps(rules):
    text = " ".join(rules.warnings)
    assert "Internal stop at 900" in text
    assert "External/Public overlap at 400" in text


def test_matrix_inconsistency_is_reported_but_cells_are_used_as_printed():
    r = R.extract_rules(S.save_bytes(S.build_synthetic_isra(matrix_quirk=True)))
    assert any("score 4" in w for w in r.warnings)
    assert R.severity_for(r, "Low", "Rare") == ("Low", 4)         # the odd cell, as printed
    assert R.severity_for(r, "High", "Very Rare") == ("Very Low", 4)


def _inp(**kw):
    base = dict(access="Internal Application", financial="Non-Financial", users_count=10, users_group="Internal",
                confidentiality="Public", integrity="Low Integrity", availability="Normal",
                transactional="Non-Transactional", pci="Non-PCI")
    base.update(kw)
    return R.ValuationInput(**base)


def test_minimum_valuation_is_low(rules):
    v = R.compute_valuation(rules, _inp())
    assert v.asset_value == 8 and v.band == "Low" and v.criticality == "Low" and not v.crown_jewel


def test_valuation_sums_ratings_and_picks_band(rules):
    v = R.compute_valuation(rules, _inp(financial="Financial", confidentiality="Strictly Confidential",
                                        integrity="High Integrity", availability="Mission Critical"))
    # 1 + 3 + 1 + 4 + 2 + 4 + 1 + 1
    assert v.asset_value == 17 and v.band == "High" and not v.crown_jewel


@pytest.mark.parametrize("override,reason", [
    (dict(transactional="Transactional"), "transactional"),
    (dict(access="Internet Facing"), "internet facing"),
    (dict(critical_infrastructure=True), "critical infrastructure"),
])
def test_any_single_crown_jewel_condition_is_enough_even_with_a_low_score(rules, override, reason):
    v = R.compute_valuation(rules, _inp(**override))
    assert v.crown_jewel and v.criticality == "Crown Jewel"
    assert any(reason in r for r in v.reasons)


def test_crown_jewel_by_score_alone(rules):
    v = R.compute_valuation(rules, _inp(financial="Financial", confidentiality="Strictly Confidential",
                                        integrity="High Integrity", availability="Mission Critical", pci="PCI"))
    assert v.asset_value == 19 and v.band == "High"  # below the (invented) crown band, no other condition
    assert not v.crown_jewel


def test_unrecognised_value_raises_gap_instead_of_guessing(rules):
    with pytest.raises(R.RuleGap):
        R.compute_valuation(rules, _inp(confidentiality="Top Secret"))


def test_user_count_outside_every_band_raises_gap(rules):
    with pytest.raises(R.RuleGap):
        R.users_rating(rules, "Internal", 901)
    with pytest.raises(R.RuleGap):
        R.users_rating(rules, "Internal", 0)
    with pytest.raises(R.RuleGap):
        R.users_rating(rules, "Martian", 5)


def test_overlap_uses_first_matching_band(rules):
    assert R.users_rating(rules, "External/Public", 400) == 2
    assert R.users_rating(rules, "External/Public", 401) == 3


def test_unknown_severity_labels_raise(rules):
    with pytest.raises(R.RuleGap):
        R.severity_for(rules, "Huge", "Likely")
    with pytest.raises(R.RuleGap):
        R.severity_for(rules, "High", "Sometimes")


def test_unrecognised_crown_jewel_condition_is_a_hard_error():
    doc = S.build_synthetic_isra(conditions=["Application is hosted on the moon"])
    with pytest.raises(R.RulesError):
        R.extract_rules(S.save_bytes(doc))


def test_missing_section_is_a_hard_error():
    import docx
    with pytest.raises(R.RulesError):
        R.extract_rules(S.save_bytes(docx.Document()))
