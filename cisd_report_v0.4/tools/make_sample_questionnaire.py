"""Fill a copy of the blank CISD Business questionnaire for a FICTIONAL
application ("Customer Portal"), for testing only. Usage:
    python tools/make_sample_questionnaire.py <blank.xlsx> <out.xlsx>
"""

import sys
import warnings

from openpyxl import load_workbook

warnings.filterwarnings("ignore")

INTRO = {"B6": "Customer Portal", "B9": "Sara Al-Qahtani", "B10": "Business Owner", "B11": "2026-11-20",
         "B12": "sara.q@example.test", "B13": "0110000000"}
APP = {
    "C3": "Customer Portal",
    "C4": "Customer Portal is the internet banking web application used by retail customers to view accounts and make transfers.",
    "C5": "Provide retail customers with self-service account access and fund transfers.",
    "C6": "Java 17 / Spring Boot, Apache Tomcat 9, Oracle 19c; integrated with Active Directory for staff admin users.",
    "C7": "Sara Al-Qahtani",
    "C8": "Sara Al-Qahtani",
    "C9": "Omar Al-Harbi",
    "C10": "Retail Banking Group",
    "C11": "Khalid Al-Dosari",
    "C12": 1500,
    "C13": "Public / Customers",
    "C14": None,
    "C15": "Internet Facing Application",
    "D16": "Yes", "D17": "Yes", "D18": "No",
    "C19": "Single Business Group",
    "C20": None,
    "C21": "Yes",
}
DATA_ELEMENTS = {   # row -> (answer, classification)
    3: ("Yes", "Strictly Confidential"),   # Account Numbers
    4: ("Yes", "Confidential"),            # User ID
    5: ("Yes", "Strictly Confidential"),   # Password, Password Hash, PIN
    6: ("Yes", "Strictly Confidential"),   # Balance
    9: ("Yes", "Strictly Confidential"),   # Name
    18: ("Yes", "Confidential"),           # Email
    24: ("No", None),                      # PAN Data
    35: ("Yes", "Confidential"),           # Mobile Number
}


def main(src, dst):
    wb = load_workbook(src)
    for k, v in INTRO.items():
        wb["Introduction"][k] = v
    for k, v in APP.items():
        wb["Application Information"][k] = v
    ws = wb["Data Elements"]
    for row in range(3, 41):
        ans, cls = DATA_ELEMENTS.get(row, ("No", None))
        ws[f"C{row}"] = ans
        ws[f"D{row}"] = cls if cls else "Select"
    wb.save(dst)
    print("written", dst)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
