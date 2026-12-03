"""Assessment rules, read from the official ISRA template at run time.

BSF's valuation ratings, criticality bands, Crown Jewel conditions and severity matrix
are printed in the template's appendices. Reading them from the template (rather
than copying them into code) keeps a single source of truth: when management revises
the template, the app follows. It also keeps BSF methodology out of the source
repository.

The engine is deliberately strict. When the template does not define an outcome
(for example a user count outside every band), the functions raise ``RuleGap``
instead of inventing a value, so the analyst is asked rather than silently overruled.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from typing import Optional

import docx

from . import docx_ops as ops


class RulesError(Exception):
    """The template does not have the structure the extractor expects."""


class RuleGap(Exception):
    """The template defines no outcome for these inputs; an analyst must decide."""


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class UserBand:
    group: str            # as printed in the template, e.g. "Internal" or "External/Public"
    low: int
    high: Optional[int]   # None = open ended ("1000+")
    rating: int


@dataclass(frozen=True)
class Rules:
    ratings: dict                  # parameter key -> {value label -> rating}
    value_labels: dict             # parameter key -> label as printed in the template
    user_bands: tuple
    criticality_bands: tuple       # ((name, low, high), ...) in template order
    crown_jewel_score: Optional[tuple]   # (low, high) when the score band is a Crown Jewel condition
    crown_jewel_conditions: frozenset    # subset of {"score","transactional","internet_facing","critical_infrastructure"}
    impacts: tuple                 # ((label, score), ...) most severe first
    likelihoods: tuple             # ((label, score), ...) most likely first
    matrix: dict                   # (impact, likelihood) -> (severity label, score)
    warnings: tuple = ()

    def impact_labels(self) -> list:
        return [l for l, _ in self.impacts]

    def likelihood_labels(self) -> list:
        return [l for l, _ in self.likelihoods]

    def severity_labels(self) -> list:
        seen = []
        for label, _ in sorted(self.matrix.values(), key=lambda x: -x[1]):
            if label not in seen:
                seen.append(label)
        return seen


PARAM_KEYS = {
    "application access": "access",
    "financial implication": "financial",
    "number of users": "users",
    "confidentiality": "confidentiality",
    "integrity": "integrity",
    "availability": "availability",
    "transactional": "transactional",
    "pci": "pci",
}


# ---------------------------------------------------------------------------
# Extraction from the template
# ---------------------------------------------------------------------------
def _tables_after(doc, heading_text: str) -> list:
    """Tables that follow the first heading called *heading_text*."""
    idx = ops.find_heading(doc, heading_text)
    if idx is None:
        raise RulesError("template has no heading %r" % heading_text)
    return [el for el in ops.body_children(doc)[idx + 1:] if el.tag == ops.W_TBL]


def _int(text: str) -> int:
    m = re.search(r"-?\d+", text.replace(",", ""))
    if not m:
        raise RulesError("expected a number, found %r" % text)
    return int(m.group(0))


def _parse_band(text: str) -> tuple:
    t = ops.norm(text)
    m = re.fullmatch(r"(\d[\d,]*)\s*to\s*(\d[\d,]*)", t)
    if m:
        return int(m.group(1).replace(",", "")), int(m.group(2).replace(",", ""))
    m = re.fullmatch(r"(\d[\d,]*)\s*\+", t)
    if m:
        return int(m.group(1).replace(",", "")), None
    raise RulesError("cannot read user-count band %r" % text)


def _extract_ratings(doc):
    tables = _tables_after(doc, "Application Valuation Parameters and Rating Criteria")
    if not tables:
        raise RulesError("no rating table after 'Application Valuation Parameters and Rating Criteria'")
    ratings: dict = {}
    labels: dict = {}
    bands = []
    current = None
    current_group = ""
    for tr in ops.tbl_rows(tables[0]):
        cells = [ops.cell_text(c).replace("\n", " ").strip() for c in ops.tr_cells(tr)]
        if not cells or ops.norm(cells[-1]) == "ratings" or ops.norm(cells[0]) == "definition":
            continue
        if cells[0]:
            current = PARAM_KEYS.get(ops.norm(cells[0]))
            if current is None:
                raise RulesError("unknown valuation parameter %r in the rating table" % cells[0])
            labels.setdefault(current, cells[0])
        if current is None:
            continue
        if current == "users":
            if len(cells) != 4:
                raise RulesError("user-count rows must have group, band and rating: %r" % cells)
            # the group label is a vertically merged cell: blank on continuation rows
            current_group = cells[1] or current_group
            if not current_group:
                raise RulesError("user-count row without a group: %r" % cells)
            low, high = _parse_band(cells[2])
            bands.append(UserBand(current_group, low, high, _int(cells[3])))
        else:
            if len(cells) != 3:
                raise RulesError("rating rows must have parameter, value and rating: %r" % cells)
            ratings.setdefault(current, {})[cells[1]] = _int(cells[2])
    missing = set(PARAM_KEYS.values()) - set(ratings) - {"users"}
    if missing or not bands:
        raise RulesError("rating table is missing parameters: %s" % sorted(missing | ({"users"} if not bands else set())))
    return ratings, labels, tuple(bands)


def _extract_criticality(doc):
    band_re = re.compile(r"^\s*([A-Za-z][A-Za-z ]*?)\s*=\s*(\d+)\s*to\s*(\d+)\s*$")
    bands = []
    for tbl in doc.element.body.iter(ops.W_TBL):
        rows = ops.tbl_rows(tbl)
        if not rows:
            continue
        for tc in ops.tr_cells(rows[0]):
            found = [band_re.match(line) for line in ops.cell_text(tc).splitlines()]
            found = [m for m in found if m]
            if len(found) >= 3 and any("crown" in m.group(1).lower() for m in found):
                bands = [(m.group(1).strip(), int(m.group(2)), int(m.group(3))) for m in found]
                break
        if bands:
            break
    if not bands:
        raise RulesError("could not find the criticality bands (lines like '<Name> = <low> to <high>')")

    conditions = set()
    score_band = None
    children = ops.body_children(doc)
    start = None
    for i, el in enumerate(children):
        if el.tag == ops.W_P and "classified as crown jewel" in ops.norm(ops.para_text(el)):
            start = i
            break
    if start is None:
        raise RulesError("template has no 'classified as Crown jewel' rule")
    for el in children[start + 1:]:
        if el.tag == ops.W_TBL:
            break
        if el.tag != ops.W_P:
            continue
        text = ops.norm(ops.para_text(el))
        if not text:
            continue
        m = re.search(r"between\s*(\d+)\s*-\s*(\d+)", text)
        if m:
            conditions.add("score")
            score_band = (int(m.group(1)), int(m.group(2)))
        elif "transactional" in text:
            conditions.add("transactional")
        elif "internet facing" in text:
            conditions.add("internet_facing")
        elif "critical infrastructure" in text:
            conditions.add("critical_infrastructure")
        else:
            raise RulesError("unrecognised Crown Jewel condition %r; the rules module must be updated" % text)
    return tuple(bands), frozenset(conditions), score_band


_LABEL_SCORE = re.compile(r"^\s*(.+?)\s*\((\d+)\)\s*$")


def _label_score(text: str) -> tuple:
    m = _LABEL_SCORE.match(re.sub(r"\s+", " ", text.replace("\xa0", " ")))
    if not m:
        raise RulesError("cannot read 'Label (score)' from %r" % text)
    return m.group(1).strip(), int(m.group(2))


def _extract_matrix(doc):
    for tbl in doc.element.body.iter(ops.W_TBL):
        rows = ops.tbl_rows(tbl)
        if len(rows) >= 3 and "threat likelihood" in ops.norm(" ".join(ops.row_texts(rows[0]))):
            grid = [ops.row_texts(r) for r in rows]
            likelihoods = tuple(_label_score(c) for c in grid[1][2:])
            impacts = []
            matrix = {}
            for row in grid[2:]:
                impact = _label_score(row[1])
                impacts.append(impact)
                for (lk, _), cell in zip(likelihoods, row[2:]):
                    matrix[(impact[0], lk)] = _label_score(cell)
            return tuple(impacts), likelihoods, matrix
    raise RulesError("could not find the risk severity matrix")


def _consistency_warnings(rules_matrix, bands_by_group, criticality_bands) -> list:
    warnings = []
    by_score: dict = {}
    for (impact, likelihood), (label, score) in rules_matrix.items():
        by_score.setdefault(score, {}).setdefault(label, []).append("%s x %s" % (impact, likelihood))
    for score, labels in sorted(by_score.items()):
        if len(labels) > 1:
            parts = "; ".join("%s in %s" % (lab, ", ".join(cells)) for lab, cells in labels.items())
            warnings.append("Severity matrix: score %d is labelled differently in different cells (%s). "
                            "The matrix is used exactly as printed in the template." % (score, parts))
    for group, bands in bands_by_group.items():
        ordered = sorted(bands, key=lambda b: b.low)
        for a, b in zip(ordered, ordered[1:]):
            if a.high is not None and a.high >= b.low:
                warnings.append("User-count bands for %s overlap at %d; the first matching band is used." % (group, b.low))
        top = ordered[-1]
        if top.high is not None:
            warnings.append("User-count bands for %s stop at %d; larger counts need an analyst decision." % (group, top.high))
    return warnings


def extract_rules(isra_template) -> Rules:
    """Read the rules from the ISRA template (bytes, file-like, path or Document)."""
    if isinstance(isra_template, (bytes, bytearray)):
        isra_template = io.BytesIO(isra_template)
    doc = isra_template if hasattr(isra_template, "element") else docx.Document(isra_template)
    ratings, labels, user_bands = _extract_ratings(doc)
    bands, conditions, score_band = _extract_criticality(doc)
    impacts, likelihoods, matrix = _extract_matrix(doc)
    groups: dict = {}
    for b in user_bands:
        groups.setdefault(b.group, []).append(b)
    return Rules(
        ratings=ratings,
        value_labels=labels,
        user_bands=user_bands,
        criticality_bands=bands,
        crown_jewel_score=score_band,
        crown_jewel_conditions=conditions,
        impacts=impacts,
        likelihoods=likelihoods,
        matrix=matrix,
        warnings=tuple(_consistency_warnings(matrix, groups, bands)),
    )


# ---------------------------------------------------------------------------
# Valuation
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ValuationInput:
    access: str                    # a label from the template, e.g. "Internet Facing"
    financial: str
    users_count: int
    users_group: str               # "Internal" or "External/Public" (as printed)
    confidentiality: str
    integrity: str
    availability: str
    transactional: str
    pci: str
    critical_infrastructure: bool = False


@dataclass(frozen=True)
class Valuation:
    rows: tuple                    # ((parameter label, value label, rating), ...)
    asset_value: int
    band: str                      # score band: Low / Medium / High / Crown Jewel
    criticality: str               # final rating after the Crown Jewel conditions
    crown_jewel: bool
    reasons: tuple                 # why the app is a Crown Jewel (empty otherwise)


def _lookup(rules: Rules, key: str, value: str) -> int:
    table = rules.ratings[key]
    for label, rating in table.items():
        if ops.norm(label) == ops.norm(value):
            return rating
    raise RuleGap("%r is not a recognised %s value (expected one of: %s)"
                  % (value, rules.value_labels.get(key, key), ", ".join(table)))


def users_rating(rules: Rules, group: str, count: int) -> int:
    candidates = [b for b in rules.user_bands if ops.norm(b.group) == ops.norm(group)]
    if not candidates:
        groups = sorted({b.group for b in rules.user_bands})
        raise RuleGap("unknown user group %r (the template defines: %s)" % (group, ", ".join(groups)))
    for b in sorted(candidates, key=lambda b: b.low):
        if count >= b.low and (b.high is None or count <= b.high):
            return b.rating
    raise RuleGap("the template defines no rating for %d %s users" % (count, group))


def compute_valuation(rules: Rules, v: ValuationInput) -> Valuation:
    parts = [
        (rules.value_labels["access"], v.access, _lookup(rules, "access", v.access)),
        (rules.value_labels["financial"], v.financial, _lookup(rules, "financial", v.financial)),
        (rules.value_labels["users"], "%d (%s)" % (v.users_count, v.users_group), users_rating(rules, v.users_group, v.users_count)),
        (rules.value_labels["confidentiality"], v.confidentiality, _lookup(rules, "confidentiality", v.confidentiality)),
        (rules.value_labels["integrity"], v.integrity, _lookup(rules, "integrity", v.integrity)),
        (rules.value_labels["availability"], v.availability, _lookup(rules, "availability", v.availability)),
        (rules.value_labels["transactional"], v.transactional, _lookup(rules, "transactional", v.transactional)),
        (rules.value_labels["pci"], v.pci, _lookup(rules, "pci", v.pci)),
    ]
    total = sum(r for _, _, r in parts)
    band = None
    for name, lo, hi in rules.criticality_bands:
        if lo <= total <= hi:
            band = name
            break
    if band is None:
        raise RuleGap("asset value %d falls outside every criticality band" % total)

    reasons = []
    if "score" in rules.crown_jewel_conditions and rules.crown_jewel_score and \
            rules.crown_jewel_score[0] <= total <= rules.crown_jewel_score[1]:
        reasons.append("asset value %d is within %d-%d" % (total, *rules.crown_jewel_score))
    if "transactional" in rules.crown_jewel_conditions and ops.norm(v.transactional) == ops.norm("Transactional"):
        reasons.append("application is transactional")
    if "internet_facing" in rules.crown_jewel_conditions and ops.norm(v.access) == ops.norm("Internet Facing"):
        reasons.append("application is internet facing")
    if "critical_infrastructure" in rules.crown_jewel_conditions and v.critical_infrastructure:
        reasons.append("critical infrastructure")
    crown = bool(reasons)
    crown_name = next((n for n, _, _ in rules.criticality_bands if "crown" in n.lower()), "Crown Jewel")
    return Valuation(rows=tuple(parts), asset_value=total, band=band,
                     criticality=crown_name if crown else band, crown_jewel=crown, reasons=tuple(reasons))


# ---------------------------------------------------------------------------
# Severity
# ---------------------------------------------------------------------------
def severity_for(rules: Rules, impact: str, likelihood: str) -> tuple:
    """(severity label, score) for an impact and likelihood, exactly as printed in the
    template's matrix. Unknown labels raise ``RuleGap``."""
    imp = next((l for l in rules.impact_labels() if ops.norm(l) == ops.norm(impact)), None)
    lik = next((l for l in rules.likelihood_labels() if ops.norm(l) == ops.norm(likelihood)), None)
    if imp is None:
        raise RuleGap("%r is not an impact level (expected: %s)" % (impact, ", ".join(rules.impact_labels())))
    if lik is None:
        raise RuleGap("%r is not a likelihood level (expected: %s)" % (likelihood, ", ".join(rules.likelihood_labels())))
    return rules.matrix[(imp, lik)]
