"""Control evaluation and rule-driven risk findings.

Findings are *derived*, not written by a language model:

1. every control question is checked for **applicability** to this application (the
   template states it in the question itself, e.g. "Applicable for Crown Jewels and
   Internet Facing applications");
2. an applicable control whose recorded answer is not the expected one is
   **Non-Compliant** and becomes a finding;
3. the finding's **impact follows the application's criticality** and its severity is
   read from the template's own severity matrix.

The approved wording of the template's own sample findings is reused where it exists
(see :func:`extract_library`); every other finding gets neutral wording that is marked
for the analyst to complete.

ASSUMPTION (not in the documents): the criticality -> impact mapping and the default
likelihood in :class:`Policy` are a proposal. They are shown to the analyst with every
finding and can be overridden; they should be confirmed by CISD management.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import docx_ops as ops
from . import rules as R
from .docx_ops import norm
from .profile import ProfileResult
from .technical import ControlQuestion, TechnicalAnswers, TechnicalSpec

PLACEHOLDER_TEXT = "[To be completed by the analyst]"
Applies = tuple  # (True | False | None, reason)


# ---------------------------------------------------------------------------
# Applicability helpers
# ---------------------------------------------------------------------------
def always(_p: ProfileResult) -> Applies:
    return True, "applies to every application"


def internal_only(p: ProfileResult) -> Applies:
    if p.internal is None:
        return None, "the application's access (internal / internet facing) is not known"
    return p.internal, "template: 'Applicable to internal applications'"


def crown_or_internet(p: ProfileResult) -> Applies:
    if p.internet_facing:
        return True, "template: 'Applicable for Crown Jewels and Internet Facing applications' (internet facing)"
    if p.crown_jewel is None:
        return None, "criticality is not known yet"
    return p.crown_jewel, "template: 'Applicable for Crown Jewels and Internet Facing applications'"


def crown_only(p: ProfileResult) -> Applies:
    if p.crown_jewel is None:
        return None, "criticality is not known yet"
    return p.crown_jewel, "template: 'Applicable for Crown Jewels applications'"


def not_ad(p: ProfileResult) -> Applies:
    if p.ad_integrated is None:
        return None, "it is not stated whether the application is integrated with Active Directory"
    return (not p.ad_integrated), "template: 'Applicable to applications not integrated with AD'"


def customer_facing(p: ProfileResult) -> Applies:
    if p.customer_facing is None:
        return None, "it is not known whether the application is customer facing"
    return p.customer_facing, "applies to customer facing systems"


def confidential_data(p: ProfileResult) -> Applies:
    if p.confidential_data is None:
        return None, "the data classification of the application is not known"
    return p.confidential_data, "question concerns Strictly Confidential / Confidential data"


def stores_passwords(p: ProfileResult) -> Applies:
    if p.stores_passwords is None:
        return True, "not known whether passwords are stored; the recorded answer decides"
    return p.stores_passwords, "question applies if the application stores user passwords"


def pci_only(p: ProfileResult) -> Applies:
    if p.pci is None:
        return None, "PCI scope is not known"
    return p.pci, "question applies to PCI applications"


@dataclass(frozen=True)
class ControlRule:
    section_key: str
    match: tuple                    # substrings that must all occur in the normalised question text
    applies: Callable
    expect: Optional[str]           # "yes" | "no" | None (informational)
    finding: Optional[str]          # statement of the gap; None = never raises a finding by itself
    risk_area: str
    library: tuple = ()             # keywords identifying the template's own sample finding
    review_on_yes: bool = False     # answer "yes" needs an analyst judgement
    basis: str = ""

    @property
    def key(self) -> str:
        return "%s:%s" % (self.section_key, "|".join(self.match))


AC, CR, IN, SC, LM, PD = ("Access Control", "Cryptography", "Infrastructure Security", "Application Security",
                          "Logging & Monitoring", "Application Security")

RULES = (
    ControlRule("access_control", ("bsf user id",), internal_only, "yes",
                "BSF user ID / sign-on ID is not used to access the application.", AC),
    ControlRule("access_control", ("multi factor authentication",), customer_facing, "yes",
                "MFA is not implemented for customer facing access.", AC, library=("mfa is not implemented",),
                basis="question names electronic banking and customer facing systems"),
    ControlRule("access_control", ("changed after 60 days",), not_ad, "yes",
                "Password is not changed after 60 days.", AC, library=("not changed after 60 days",)),
    ControlRule("access_control", ("14 consecutive days",), not_ad, "yes",
                "New user accounts that do not log in for 14 days are not disabled.", AC),
    ControlRule("access_control", ("maximum period of 90 days",), not_ad, "yes",
                "Accounts inactive for 90 days are not disabled automatically.", AC),
    ControlRule("access_control", ("defined and documented",), always, "yes",
                "Application user groups/profiles are not documented by Business owner/Technical owner.", AC,
                library=("groups/profiles are not documented",)),
    ControlRule("access_control", ("role-based access",), always, "yes",
                "Role-based access is not defined for business functions.", AC),
    ControlRule("access_control", ("how many roles",), always, None, None, AC),
    ControlRule("access_control", ("maker/checker",), always, "yes",
                "Maker/Checker functionality is not implemented for the application's processes.", AC,
                basis="the template states no applicability for this question; treated as applicable to all"),
    ControlRule("cryptography", ("(in transit)",), confidential_data, "yes",
                "Strictly Confidential / Confidential data is not encrypted in transit between application components.", CR),
    ControlRule("cryptography", ("(at rest)",), confidential_data, "yes",
                "Strictly Confidential / Confidential data is not encrypted at rest.", CR),
    ControlRule("cryptography", ("stores customer & bsf users",), stores_passwords, "yes",
                "User passwords are not stored encrypted.", CR),
    ControlRule("cryptography", ("stores otp",), always, "yes",
                "OTPs stored by the application are not encrypted.", CR,
                basis="applies only if the application stores OTPs; an 'NA' answer is respected"),
    ControlRule("cryptography", ("stores card data",), pci_only, "yes",
                "Card data is not stored encrypted.", CR),
    ControlRule("infrastructure", ("3-tier",), crown_or_internet, "yes",
                "The application is not a segregated 3-tier architecture (web, application and database servers).", IN),
    ControlRule("infrastructure", ("insecure protocols",), always, "no",
                "The application uses insecure protocols (e.g. Telnet, FTP) between application components.", IN,
                basis="'No' is the compliant answer"),
    ControlRule("infrastructure", ("web application firewall",), customer_facing, "yes",
                "A Web Application Firewall (WAF) is not deployed for the customer facing application.", IN),
    ControlRule("infrastructure", ("share folders",), always, "no", None, IN, review_on_yes=True,
                basis="'Yes' needs a judgement on the classification of the data in the share"),
    ControlRule("infrastructure", ("pci segment",), pci_only, "yes",
                "The PCI application is not hosted in the PCI segment.", IN),
    ControlRule("source_code", ("certified by cisd",), always, "yes",
                "Source code is not certified.", SC, library=("source code is not certified",)),
    ControlRule("logging", ("siem (arcsight)",), crown_or_internet, "yes",
                "The application is not integrated with SIEM (ArcSight) for application monitoring.", LM),
    ControlRule("logging", ("guardium",), crown_only, "yes",
                "The application database is not integrated with Guardium for database monitoring.", LM),
    ControlRule("people", ("cybersecurity training",), always, "yes",
                "Users supporting the application have not completed the required cybersecurity training.", PD,
                basis="the template's risk-area list has no 'People' entry; Application Security is proposed"),
    ControlRule("people", ("what accounts and access rights",), always, None, None, PD),
    ControlRule("people", ("more than one resource",), always, "yes",
                "Only one resource is able to support the application (key-person dependency).", PD,
                basis="the template's risk-area list has no 'People' entry; Application Security is proposed"),
)

# Application Information question 15 ("Access Management") has its own sample finding in the template.
ACCESS_MANAGEMENT_EXPECTED = "cisd access"
ACCESS_MANAGEMENT = ControlRule("app_info", ("access management",), always, "yes",
                                "Application is not managed by CISD Access & Key Management Team.", AC,
                                library=("not managed by cisd access",))


class RuleBindingError(Exception):
    """A rule matches no question, or several, in this template."""


def bind_rules(spec: TechnicalSpec) -> dict:
    """question id -> rule. Fails loudly if the template and the rules have drifted apart."""
    bound, problems = {}, []
    for rule in RULES:
        hits = [c for c in spec.controls if c.section_key == rule.section_key and all(m in norm(c.text) for m in rule.match)]
        if len(hits) != 1:
            problems.append("rule %s matches %d questions" % (rule.key, len(hits)))
            continue
        if hits[0].id in bound:
            problems.append("question %s is claimed by two rules" % hits[0].id)
            continue
        bound[hits[0].id] = rule
    unruled = [c.id for c in spec.controls if c.id not in bound]
    if problems or unruled:
        raise RuleBindingError("; ".join(problems + ["no rule for %s" % u for u in unruled]))
    return bound


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------
_NA = re.compile(r"^(n/?a|not applicable)\b|\b(not stored|does not store|do not store|no .{0,30} (is|are) stored)\b", re.I)


def parse_yes_no(answer: Optional[str]) -> Optional[bool]:
    if answer is None:
        return None
    n = norm(answer)
    if re.match(r"^(yes|y|true|compliant)\b", n):
        return True
    if re.match(r"^(no|n|false|non-compliant)\b", n):
        return False
    return None


@dataclass
class ControlResult:
    question: ControlQuestion
    rule: ControlRule
    answer: Optional[str]
    validation: str                 # Compliant | Non-Compliant | NA | Review
    reason: str                     # why (applicability / what needs a decision)


def evaluate_control(q: ControlQuestion, rule: ControlRule, answer: Optional[str], p: ProfileResult) -> ControlResult:
    applies, why = rule.applies(p)
    if applies is False:
        return ControlResult(q, rule, answer, "NA", "not applicable: " + why)
    if applies is None:
        return ControlResult(q, rule, answer, "Review", "cannot tell whether this applies: " + why)
    if answer is None or not answer.strip():
        return ControlResult(q, rule, answer, "Review", "no answer recorded")
    if _NA.search(answer.strip()):
        return ControlResult(q, rule, answer, "NA", "the recorded answer says not applicable")
    if rule.expect is None:
        return ControlResult(q, rule, answer, "NA", "informational question")
    yn = parse_yes_no(answer)
    if yn is None:
        return ControlResult(q, rule, answer, "Review", "the answer is not a clear Yes / No")
    if rule.review_on_yes and yn:
        return ControlResult(q, rule, answer, "Review", rule.basis)
    ok = yn == (rule.expect == "yes")
    return ControlResult(q, rule, answer, "Compliant" if ok else "Non-Compliant", why)


# ---------------------------------------------------------------------------
# Policy and findings
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Policy:
    impact_by_criticality: dict
    default_likelihood: str
    name: str = "proposed-default"


DEFAULT_POLICY = Policy(
    impact_by_criticality={"Crown Jewel": "Very High", "High": "High", "Medium": "Moderate", "Low": "Low"},
    default_likelihood="Likely")


@dataclass
class LibraryText:
    title: str
    risk_area: str
    description: list
    impact_statement: list
    recommendation: list


@dataclass
class Finding:
    control_id: str
    title: str
    risk_area: str
    description: list
    impact_statement: list
    recommendation: list
    impact: str
    likelihood: str
    severity: str
    score: int
    basis: str
    from_library: bool
    answer: Optional[str] = None
    new_existing: str = ""          # "", "New" or "Existing"
    risk_id: str = ""               # e.g. "R12-034" when Existing
    ai_drafted: bool = False        # wording drafted by a language model: highlighted for review
    origin: str = "rule"            # "rule" (derived from a control) or "analyst" (added by hand)

    @property
    def needs_wording(self) -> bool:
        return any(PLACEHOLDER_TEXT in l for l in self.impact_statement + self.recommendation)


def extract_library(doc) -> list:
    """The template's own sample findings (heading + two-column table), as approved wording."""
    out = []
    children = ops.body_children(doc)
    for i, el in enumerate(children):
        if el.tag != ops.W_P or ops.heading_level(el) != 3:
            continue
        tbl = next((c for c in children[i + 1:i + 4] if c.tag == ops.W_TBL), None)
        if tbl is None or ops.find_row(tbl, "Risk Description") is None or ops.find_row(tbl, "Recommendation") is None:
            continue

        def lines(label):
            tr = ops.find_row(tbl, label)
            cells = ops.tr_cells(tr)
            return [ops.para_text(p).strip() for p in cells[1].iter(ops.W_P) if ops.para_text(p).strip()] if len(cells) > 1 else []

        area_cells = ops.tr_cells(ops.find_row(tbl, "Risk Area")) if ops.find_row(tbl, "Risk Area") is not None else []
        out.append(LibraryText(
            title=ops.para_text(el).strip(), risk_area=ops.cell_text(area_cells[1]).strip() if len(area_cells) > 1 else "",
            description=lines("Risk Description"), impact_statement=lines("Impact Statement"),
            recommendation=lines("Recommendation")))
    return out


def _library_for(rule: ControlRule, library: list) -> Optional[LibraryText]:
    if not rule.library:
        return None
    for item in library:
        if all(k in norm(item.title) for k in rule.library):
            return item
    return None


VALIDATIONS = ("Compliant", "Non-Compliant", "NA")


def apply_validation_overrides(results: list, overrides: Optional[dict]) -> list:
    """Replace the engine's verdict with the analyst's decision where one was made."""
    out = []
    for res in results:
        choice = (overrides or {}).get(res.question.id)
        if choice in VALIDATIONS and choice != res.validation:
            res = ControlResult(res.question, res.rule, res.answer, choice, "analyst decision (engine said %s: %s)" % (res.validation, res.reason))
        out.append(res)
    return out


def generate_findings(spec: TechnicalSpec, answers: TechnicalAnswers, profile: ProfileResult, rules: R.Rules,
                      *, library: Optional[list] = None, policy: Policy = DEFAULT_POLICY,
                      validation_overrides: Optional[dict] = None):
    """Evaluate every control and raise findings for applicable, non-compliant ones.

    Returns ``(results, findings, notes)``. ``notes`` explains anything that stopped a
    finding from being raised (for example an incomplete valuation)."""
    library = library or []
    bound = bind_rules(spec)
    results = [evaluate_control(c, bound[c.id], answers.controls.get(c.id), profile) for c in spec.controls]
    results = apply_validation_overrides(results, validation_overrides)
    notes = []

    # Application Information Q15 (Access Management) is evaluated from its own answer
    am_answer = answers.app_info.get(15)
    am_result = None
    if isinstance(am_answer, str) and am_answer.strip():
        compliant = ACCESS_MANAGEMENT_EXPECTED in norm(am_answer)
        am_result = ("Compliant" if compliant else "Non-Compliant", am_answer.strip())

    if profile.valuation is None:
        notes.append("Findings were not raised because the application valuation is incomplete: %s"
                     % (profile.valuation_problem or "unknown reason"))
        return results, [], notes
    criticality = profile.valuation.criticality
    impact = policy.impact_by_criticality.get(criticality)
    if impact is None:
        notes.append("The policy has no impact level for criticality %r." % criticality)
        return results, [], notes
    likelihood = policy.default_likelihood
    severity, score = R.severity_for(rules, impact, likelihood)

    findings = []

    def make(rule: ControlRule, cid: str, answer: Optional[str]):
        lib = _library_for(rule, library)
        title = rule.finding
        if lib:
            title = lib.title
            desc, imp_stmt, rec = lib.description, lib.impact_statement, lib.recommendation
        else:
            desc = [rule.finding]
            if answer:
                desc.append("Recorded answer in the technical questionnaire: %s" % answer.strip())
            imp_stmt, rec = [PLACEHOLDER_TEXT], [PLACEHOLDER_TEXT]
        basis = ("Impact %s from application criticality %s (policy %s); likelihood %s; severity from the template's matrix."
                 % (impact, criticality, policy.name, likelihood))
        findings.append(Finding(cid, title, rule.risk_area, list(desc), list(imp_stmt), list(rec), impact, likelihood,
                                severity, score, basis, lib is not None, answer))

    for res in results:
        if res.validation == "Non-Compliant" and res.rule.finding:
            make(res.rule, res.question.id, res.answer)
    if am_result and am_result[0] == "Non-Compliant":
        make(ACCESS_MANAGEMENT, "app_info.15", am_result[1])
    # most severe first, then template order
    findings.sort(key=lambda f: -f.score)
    return results, findings, notes
