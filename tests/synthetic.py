"""Builds small stand-ins for the official templates, with invented numbers.

They reproduce only the *structure* the extractors depend on (headings, table
shapes, merged cells), so the test-suite can run without any confidential BSF file.
"""
import io

import docx

SYNTH_RATINGS = {
    "Application Access": [("Internet Facing", 4), ("Internal Application", 1)],
    "Financial Implication": [("Financial", 3), ("Non-Financial", 1)],
    "Confidentiality": [("Public", 1), ("Internal Use", 2), ("Confidential", 3), ("Strictly Confidential", 4)],
    "Integrity": [("High Integrity", 2), ("Low Integrity", 1)],
    "Availability": [("Normal", 1), ("Critical", 2), ("Mission Critical", 4)],
    "Transactional": [("Transactional", 4), ("Non-Transactional", 1)],
    "PCI": [("PCI", 3), ("Non-PCI", 1)],
}
SYNTH_USERS = [("Internal", "1 to 50", 1), ("", "51 to 200", 2), ("", "201 to 900", 3),
               ("External/Public", "1 to 50", 1), ("", "51 to 400", 2), ("", "400+", 3)]
SYNTH_BANDS = [("Low", 1, 10), ("Medium", 11, 15), ("High", 16, 21), ("Crown Jewel", 22, 27)]
IMPACTS = ["Very High", "High", "Moderate", "Low", "Very Low"]
LIKELIHOODS = ["Almost Certain", "Likely", "Moderate", "Rare", "Very Rare"]


def severity_label(score: int) -> str:
    if score >= 20:
        return "Very High"
    if score >= 15:
        return "High"
    if score >= 10:
        return "Medium"
    if score >= 5:
        return "Low"
    return "Very Low"


def build_synthetic_isra(conditions=None, *, matrix_quirk=False) -> docx.document.Document:
    conditions = conditions if conditions is not None else [
        "Application Criticality Rating is between 22-27", "Application is Transactional",
        "Application is Internet Facing", "Critical Infrastructure"]
    d = docx.Document()
    d.add_heading("Application Valuation Parameters and Rating Criteria", 2)
    d.add_paragraph("Below table describes the metrics used for rating.")
    rows = [(p, v, r) for p, vals in SYNTH_RATINGS.items() for v, r in vals]
    t = d.add_table(rows=1 + len(rows) + len(SYNTH_USERS), cols=4)
    t.cell(0, 0).text = "Definition"
    t.cell(0, 3).text = "Ratings"
    r_i = 1
    for p, v, r in rows:
        cells = t.rows[r_i].cells
        cells[0].text, cells[1].text, cells[2].text = p, v, str(r)
        # 3-cell rows: merge the last two so the row has parameter / value / rating
        t.rows[r_i].cells[2].merge(t.rows[r_i].cells[3])
        r_i += 1
    first = True
    for group, band, rating in SYNTH_USERS:
        cells = t.rows[r_i].cells
        cells[0].text = "Number of Users" if first else ""
        cells[1].text, cells[2].text, cells[3].text = group, band, str(rating)
        first = False
        r_i += 1
    d.add_paragraph("An Application is classified as Crown jewel if one of the following requirements are met:")
    for c in conditions:
        d.add_paragraph(c)
    bt = d.add_table(rows=2, cols=2)
    bt.cell(0, 0).text = "Application Security Valuation Parameters"
    cell = bt.cell(0, 1)
    para = cell.paragraphs[0]
    para.add_run("Application Criticality Rating")
    for name, lo, hi in SYNTH_BANDS:
        para.add_run().add_break()
        para.add_run("%s = %d to %d" % (name, lo, hi))
    d.add_heading("Risk Severity Determination", 2)
    m = d.add_table(rows=7, cols=7)
    m.cell(0, 1).text = "Threat Likelihood Rating"
    m.cell(1, 0).text = "Impact Rating"
    for j, (lk, sc) in enumerate(zip(LIKELIHOODS, (5, 4, 3, 2, 1))):
        m.cell(1, 2 + j).text = "%s (%d)" % (lk, sc)
    for i, (imp, isc) in enumerate(zip(IMPACTS, (5, 4, 3, 2, 1))):
        m.cell(2 + i, 1).text = "%s (%d)" % (imp, isc)
        for j, lsc in enumerate((5, 4, 3, 2, 1)):
            score = isc * lsc
            label = severity_label(score)
            if matrix_quirk and (imp, LIKELIHOODS[j]) == ("Low", "Rare"):
                label = "Low"  # same score labelled differently elsewhere
            m.cell(2 + i, 2 + j).text = "%s (%d)" % (label, score)
    return d


def save_bytes(doc) -> bytes:
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Synthetic business questionnaire (same layout as the real workbook, invented data)
# ---------------------------------------------------------------------------
def build_synthetic_bq(*, filled=True, overrides=None, elements=None, custom=None) -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet("Document Control")
    ws["A1"] = "Cybersecurity Risk Assessment Business Questionnaire for Applications"
    intro = wb.create_sheet("Introduction")
    intro["A6"], intro["B6"] = "Application Name", "Demo App" if filled else "To be filled"
    for r, lab in ((9, "Filled by"), (10, "Role"), (11, "Fill Date"), (12, "E-mail"), (13, "Phone")):
        intro["A%d" % r], intro["B%d" % r] = lab, "To be filled"
    ai = wb.create_sheet("Application Information")
    ai["A2"], ai["B2"], ai["C2"] = "#", "Application Information", "Answer"
    rows = [
        (3, "Application Name", "Demo App"), (4, "Introduction to the Application", "It does demo things."),
        (5, "Business Objective of the application", "Demo objective."), (6, "Technical Application Information", "Python."),
        (7, "Business Owner ", "Owner One"), (8, "Business Owner Point of Contact", "Contact Two"),
        (9, "Technical Owner", "Tech Three"), (10, "Business Owner Group Name", "Group G"),
        (11, "Project Manager Name", "PM Four"), (12, "No. of users in the application (in Number)", "120"),
        (13, "Intended users of the application", "Employees / Internal"),
        (15, "Application Access ", "Internal Application"),
        (19, "Application used by", "Single Business Group"),
        (21, "Does this application handle information that requires a HIGH level of integrity (such as pricing)?", "No"),
    ]
    for r, label, value in rows:
        ai["A%d" % r], ai["B%d" % r] = r - 2, label
        ai["C%d" % r] = (overrides or {}).get(label.strip(), value) if filled else "To be filled"
    ai["C14"] = "To be filled if \"Other\" was selected"
    ai["C20"] = "To be filled if \"Multiple Business Group\" was selected"
    ai["B16"] = "Nature of Application"
    for r, label, ans in ((16, "Financial (Application contains financial data)", "No"),
                          (17, "Transactional (Application performs transactions)", "No"),
                          (18, "Non-Financial and Non-Transactional", "Yes")):
        ai["C%d" % r], ai["D%d" % r] = label, ans if filled else "Select"
    de = wb.create_sheet("Data Elements")
    de["A2"], de["B2"], de["C2"], de["D2"] = "#", "Data Element", "Answer", "Classification Level"
    names = ["Account Numbers", "User ID", "Password, Password Hash, PIN", "Name", "Basic Salary", "Employee Details"]
    given = elements or {}
    for i, name in enumerate(names, start=1):
        r = 2 + i
        de["A%d" % r], de["B%d" % r] = i, name
        yn, lvl = given.get(name, ("Select", "Select"))
        de["C%d" % r], de["D%d" % r] = yn, lvl
    banner = 3 + len(names)
    de["A%d" % banner] = "Other Data Elements Collected, Stored or Processed By Application"
    de["A%d" % (banner + 1)], de["B%d" % (banner + 1)], de["C%d" % (banner + 1)] = "#", "Data Element", "Classification Level"
    for j in range(1, 4):
        r = banner + 1 + j
        de["A%d" % r] = j
        de["C%d" % r] = "Select"
    for j, (name, lvl) in enumerate((custom or {}).items(), start=1):
        r = banner + 1 + j
        de["B%d" % r], de["C%d" % r] = name, lvl
    val = wb.create_sheet("Application Security Valuation")
    val["A1"] = "List / Details of System/applications/interfaces that serve the Product / Service?"
    val["A2"], val["B2"] = "#", "Application Name"
    val["A3"], val["B3"], val["C3"] = 1, "To be Filled", "Select"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
