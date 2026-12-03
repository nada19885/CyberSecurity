import pytest

from bsf_portal import business_questionnaire as B
from bsf_portal import controls as C
from bsf_portal import profile as PR
from bsf_portal import rules as R
from bsf_portal import technical as T
from tests import synthetic as S


@pytest.fixture(scope="module")
def rules():
    return R.extract_rules(S.save_bytes(S.build_synthetic_isra()))


def synthetic_spec() -> T.TechnicalSpec:
    """One question per rule, phrased from the rule's own keywords (no BSF wording)."""
    controls, counters = [], {}
    titles = dict(T.CONTROL_SECTIONS)
    for rule in C.RULES:
        counters[rule.section_key] = counters.get(rule.section_key, 0) + 1
        controls.append(T.ControlQuestion(rule.section_key, titles[rule.section_key], counters[rule.section_key],
                                          "Question about " + " and ".join(rule.match) + "?"))
    app = tuple(T.AppInfoQuestion(n, "App question %d" % n, ()) for n in range(1, 24))
    return T.TechnicalSpec(app_info=app, controls=tuple(controls))


SPEC = synthetic_spec()


DEFAULT_ELEMENTS = {"Name": ("Yes", "Internal Use")}


def bq(**overrides):
    elements = overrides.get("elements", DEFAULT_ELEMENTS)
    return B.parse_business_questionnaire(S.build_synthetic_bq(overrides=overrides.get("fields"), elements=elements,
                                                               custom=overrides.get("custom")))


def cid(rule_fragment):
    return next(c.id for c in SPEC.controls if rule_fragment in c.text)


# ------------------------------------------------------------------ rule binding
def test_every_rule_binds_to_exactly_one_question():
    bound = C.bind_rules(SPEC)
    assert len(bound) == len(SPEC.controls) == len(C.RULES)


def test_binding_fails_loudly_when_the_template_and_the_rules_drift_apart():
    fewer = T.TechnicalSpec(SPEC.app_info, SPEC.controls[:-1])
    with pytest.raises(C.RuleBindingError):
        C.bind_rules(fewer)
    twice = T.TechnicalSpec(SPEC.app_info, SPEC.controls + (SPEC.controls[0],))
    with pytest.raises(C.RuleBindingError):
        C.bind_rules(twice)


# ------------------------------------------------------------------ profile
def test_business_questionnaire_alone_cannot_give_availability(rules):
    p = PR.build_profile(rules, bq(), None)
    assert p.items["availability"].status == "needs_input"
    assert p.valuation is None and "Availability" in p.valuation_problem
    assert [i.key for i in p.blocking()] == ["availability"] or "availability" in [i.key for i in p.blocking()]


def test_analyst_overrides_complete_the_valuation(rules):
    p = PR.build_profile(rules, bq(), None, overrides={"availability": "Normal", "pci": "Non-PCI"})
    assert p.valuation is not None and p.valuation.criticality in ("Low", "Medium", "High", "Crown Jewel")
    assert p.items["availability"].source == PR.AN


def test_sources_that_disagree_are_flagged_not_resolved(rules):
    ta = T.TechnicalAnswers()
    ta.set("app_info.14", "Internet facing application", "test")
    p = PR.build_profile(rules, bq(), ta)       # business questionnaire says Internal Application
    assert p.items["access"].status == "conflict" and p.items["access"].value is None
    assert len(p.items["access"].candidates) == 2
    p2 = PR.build_profile(rules, bq(), ta, overrides={"access": "Internal Application"})
    assert p2.items["access"].value == "Internal Application" and p2.items["access"].status == "ok"


def test_agreeing_sources_are_merged(rules):
    ta = T.TechnicalAnswers()
    ta.set("app_info.14", "Internal application", "test")
    p = PR.build_profile(rules, bq(), ta)
    assert p.items["access"].status == "ok" and p.items["access"].value == "Internal Application"
    assert "Business questionnaire" in p.items["access"].source and "Technical answers" in p.items["access"].source


def test_mixed_user_group_needs_the_analyst(rules):
    p = PR.build_profile(rules, bq(fields={"Intended users of the application": "Employees / Internal / External"}), None)
    assert p.items["users_group"].status == "needs_input" and "does not identify one user group" in p.items["users_group"].note


def test_confidentiality_is_the_highest_level_marked_yes(rules):
    p = PR.build_profile(rules, bq(elements={"Name": ("Yes", "Internal Use"), "Account Numbers": ("Yes", "Confidential"),
                                              "Basic Salary": ("No", "Select")}), None)
    assert p.items["confidentiality"].value == "Confidential" and p.confidential_data is True
    p = PR.build_profile(rules, bq(elements={"Name": ("Yes", "Internal Use")}), None)
    assert p.items["confidentiality"].value == "Internal Use" and p.confidential_data is False


def test_internet_facing_is_a_crown_jewel_even_before_the_valuation_is_complete(rules):
    p = PR.build_profile(rules, bq(fields={"Application Access": "Internet Facing Application"}), None)
    assert p.internet_facing is True and p.crown_jewel is True and p.valuation is None


def test_critical_infrastructure_is_assumed_false_until_the_analyst_says_otherwise(rules):
    base = dict(availability="Normal", pci="Non-PCI")
    p = PR.build_profile(rules, bq(), None, overrides=base)
    assert p.items["critical_infrastructure"].status == "assumed" and not p.valuation.crown_jewel
    p = PR.build_profile(rules, bq(), None, overrides=dict(base, critical_infrastructure=True))
    assert p.valuation.crown_jewel and "critical infrastructure" in p.valuation.reasons


def test_nature_flags_drive_financial_and_transactional(rules):
    p = PR.build_profile(rules, bq(), None, overrides={"availability": "Normal", "pci": "Non-PCI"})
    assert p.items["financial"].value == "Non-Financial" and p.items["transactional"].value == "Non-Transactional"


# ------------------------------------------------------------------ evaluation
def profile(rules, access="Internal Application", ad=True, **kw):
    fields = {"Application Access": access, "Intended users of the application": "Employees / Internal"}
    ov = {"availability": "Normal", "pci": "Non-PCI", "ad_integrated": ad}
    ov.update(kw)
    return PR.build_profile(rules, bq(fields=fields), None, overrides=ov)


def test_internal_only_control_is_not_applicable_to_an_internet_facing_app(rules):
    p = profile(rules, access="Internet Facing Application")
    rule = C.bind_rules(SPEC)[cid("bsf user id")]
    res = C.evaluate_control(SPEC.control(cid("bsf user id")), rule, "No", p)
    assert res.validation == "NA" and "internal applications" in res.reason


def test_ad_dependent_controls_need_the_analyst_to_say_whether_ad_is_used(rules):
    rule = C.bind_rules(SPEC)[cid("changed after 60 days")]
    q = SPEC.control(cid("changed after 60 days"))
    unknown = PR.build_profile(rules, bq(), None, overrides={"availability": "Normal", "pci": "Non-PCI"})
    assert C.evaluate_control(q, rule, "No", unknown).validation == "Review"
    assert C.evaluate_control(q, rule, "No", profile(rules, ad=True)).validation == "NA"
    assert C.evaluate_control(q, rule, "No", profile(rules, ad=False)).validation == "Non-Compliant"
    assert C.evaluate_control(q, rule, "Yes", profile(rules, ad=False)).validation == "Compliant"


def test_expected_answer_can_be_no(rules):
    rule = C.bind_rules(SPEC)[cid("insecure protocols")]
    q = SPEC.control(cid("insecure protocols"))
    p = profile(rules)
    assert C.evaluate_control(q, rule, "No", p).validation == "Compliant"
    assert C.evaluate_control(q, rule, "Yes - FTP", p).validation == "Non-Compliant"


@pytest.mark.parametrize("answer,expected", [
    (None, "Review"), ("", "Review"), ("Maybe", "Review"), ("N/A", "NA"), ("Not applicable", "NA"),
    ("Yes - details", "Compliant"), ("No", "Non-Compliant"),
])
def test_answer_parsing(rules, answer, expected):
    rule = C.bind_rules(SPEC)[cid("defined and documented")]
    res = C.evaluate_control(SPEC.control(cid("defined and documented")), rule, answer, profile(rules))
    assert res.validation == expected


def test_a_yes_on_a_judgement_control_goes_to_review_and_a_no_is_compliant(rules):
    rule = C.bind_rules(SPEC)[cid("share folders")]
    q = SPEC.control(cid("share folders"))
    assert C.evaluate_control(q, rule, "No", profile(rules)).validation == "Compliant"
    assert C.evaluate_control(q, rule, "Yes", profile(rules)).validation == "Review"


def test_informational_questions_never_raise_findings(rules):
    rule = C.bind_rules(SPEC)[cid("how many roles")]
    assert C.evaluate_control(SPEC.control(cid("how many roles")), rule, "4", profile(rules)).validation == "NA"


# ------------------------------------------------------------------ findings follow the application's criticality
def answers(**kw):
    ta = T.TechnicalAnswers()
    for c in SPEC.controls:
        ta.set(c.id, "No" if "insecure" not in c.text else "Yes", "test")      # every control fails
    for k, v in kw.items():
        ta.set(k, v, "test")
    return ta


def severities(rules, p, ta=None, **kw):
    return C.generate_findings(SPEC, ta or answers(), p, rules, **kw)


def test_findings_are_not_raised_while_the_valuation_is_incomplete(rules):
    p = PR.build_profile(rules, bq(), None)
    results, findings, notes = severities(rules, p)
    assert findings == [] and any("valuation is incomplete" in n for n in notes)
    assert all(r.validation in ("Review", "NA", "Non-Compliant", "Compliant") for r in results)


def test_same_answers_give_different_findings_and_severities_for_different_criticality(rules):
    internal_low = profile(rules)                                                     # internal, small, low criticality
    crown = profile(rules, access="Internet Facing Application", ad=False)
    _, low_findings, _ = severities(rules, internal_low)
    _, crown_findings, _ = severities(rules, crown)
    low_titles = {f.title for f in low_findings}
    crown_titles = {f.title for f in crown_findings}
    # controls that the template limits to Crown Jewel / internet-facing applications appear only for the latter
    assert not any("3-tier" in t or "SIEM" in t or "Guardium" in t for t in low_titles)
    assert any("3-tier" in t for t in crown_titles) and any("SIEM" in t for t in crown_titles) and any("Guardium" in t for t in crown_titles)
    assert len(crown_findings) > len(low_findings)
    # severity follows criticality through the template's own matrix
    low_sev = {f.severity for f in low_findings}
    crown_sev = {f.severity for f in crown_findings}
    order = rules.severity_labels()
    assert order.index(min(crown_sev, key=order.index)) < order.index(max(low_sev, key=order.index))


def test_impact_comes_from_policy_and_severity_from_the_matrix(rules):
    crown = profile(rules, access="Internet Facing Application", ad=False)
    _, findings, _ = severities(rules, crown)
    f = findings[0]
    assert f.impact == C.DEFAULT_POLICY.impact_by_criticality["Crown Jewel"] and f.likelihood == C.DEFAULT_POLICY.default_likelihood
    assert (f.severity, f.score) == R.severity_for(rules, f.impact, f.likelihood)
    custom = C.Policy({"Crown Jewel": "Moderate", "High": "Moderate", "Medium": "Low", "Low": "Very Low"}, "Rare", name="custom")
    _, findings2, _ = severities(rules, crown, policy=custom)
    assert findings2[0].impact == "Moderate" and "custom" in findings2[0].basis
    assert (findings2[0].severity, findings2[0].score) == R.severity_for(rules, "Moderate", "Rare")


def test_unanswered_and_compliant_controls_raise_nothing(rules):
    p = profile(rules, access="Internet Facing Application", ad=False)
    ta = T.TechnicalAnswers()
    _, findings, _ = C.generate_findings(SPEC, ta, p, rules)
    assert findings == []                      # nothing answered -> everything is "Review", no invented findings
    ta2 = T.TechnicalAnswers()
    for c in SPEC.controls:
        ta2.set(c.id, "No" if "insecure" in c.text or "share folders" in c.text else "Yes", "test")
    _, findings, _ = C.generate_findings(SPEC, ta2, p, rules)
    assert findings == []


def test_library_wording_is_reused_and_other_findings_are_marked_for_wording(rules):
    lib = [C.LibraryText("Source code is not certified.", "Application Security", ["approved description"], ["approved impact"], ["approved fix"])]
    p = profile(rules)
    _, findings, _ = severities(rules, p, library=lib)
    cert = next(f for f in findings if f.title == "Source code is not certified.")
    assert cert.from_library and cert.description == ["approved description"] and not cert.needs_wording
    other = next(f for f in findings if not f.from_library)
    assert other.needs_wording and C.PLACEHOLDER_TEXT in other.recommendation[0]


def test_access_management_answer_other_than_cisd_raises_the_library_finding(rules):
    lib = [C.LibraryText("Application is not managed by CISD Access & Key Management Team.", "Access Control", ["d"], ["i"], ["r"])]
    p = profile(rules)
    ta = answers(**{})
    ta.set("app_info.15", "Business owner managed", "test")
    _, findings, _ = severities(rules, p, ta=ta, library=lib)
    assert any(f.control_id == "app_info.15" for f in findings)
    ta.set("app_info.15", "CISD Access & Key Management", "test")
    _, findings, _ = severities(rules, p, ta=ta, library=lib)
    assert not any(f.control_id == "app_info.15" for f in findings)
