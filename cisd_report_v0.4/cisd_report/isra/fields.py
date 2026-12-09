"""Every question the ISRA template needs answered (LLM Call 1 asks all of them).

Each field has:
  id          stable identifier used everywhere (rules, filler, UI)
  section     where it lands in the ISRA template
  label       short name shown to the analyst
  meaning     definition given to the LLM, so it maps evidence to the right
              field (e.g. "Internet Facing" is Application Access, not Nature)
  type        text | number | yes_no | enum | multi_enum
  allowed     allowed values (enum / multi_enum / yes_no); anything else is
              "invalid_value" and goes back to the analyst
  required    True if the report is DRAFT while it stays empty
  source      where the definition / allowed values come from in the template

Allowed values are copied from the template (Appendix 2 definitions and the
2.2 option lists) so that Python can compare answers exactly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

YES_NO = ["Yes", "No"]


@dataclass(frozen=True)
class Field:
    id: str
    section: str
    label: str
    meaning: str
    type: str = "text"
    allowed: List[str] = field(default_factory=list)
    required: bool = True
    source: str = ""
    group: str = "profile"          # profile | valuation | control | control_fact | stakeholder


def _f(*args, **kwargs) -> Field:
    return Field(*args, **kwargs)


# ---------------------------------------------------------------------------
# 2.2 Application Information (questions 1-23) + facts the rules need
# ---------------------------------------------------------------------------
PROFILE_FIELDS = [
    _f("app_name", "2.2 Q1", "Application Name", "The name of the application being assessed."),
    _f("app_description", "2.2 Q2", "Application and business objective description",
       "What the application does and the business objective it serves."),
    _f("business_owner_group", "2.2 Q3", "Business Owner Group Name",
       "The BSF business group that owns the application (e.g. Retail Banking Group)."),
    _f("prod_url", "2.2 Q4", "Production URL", "URL of the production environment.", required=False),
    _f("drc_url", "2.2 Q5", "DRC URL", "URL of the disaster recovery (DRC) environment.", required=False),
    _f("uat_url", "2.2 Q6", "UAT URL", "URL of the user acceptance testing environment.", required=False),
    _f("app_version", "2.2 Q7", "Application Version", "Version of the application.", required=False),
    _f("vendor_name", "2.2 Q8", "Vendor Name (COTS/Vendor provided)",
       "Name of the vendor if the application is a vendor product / COTS.", required=False),
    _f("vendor_support", "2.2 Q9", "Vendor Support Available",
       "Whether vendor support is available for the application.", "yes_no", YES_NO, required=False),
    _f("access_interfaces", "2.2 Q10", "Application Access Interfaces",
       "The interfaces through which the application is accessed (web, mobile, API, files, database...)."),
    _f("intended_users", "2.2 Q11", "Intended users",
       "Who uses the application. Select all that apply.", "multi_enum",
       ["Public/Customer", "Employee (Internal)", "Employee (External)", "Service Provider/Third Party"],
       source="Template 2.2 Q11 options"),
    _f("card_data", "2.2 Q12", "Stores, processes or transmits card data",
       "Whether the application stores, processes or transmits debit or credit card data (PAN). "
       "Yes means the application is PCI.", "yes_no", YES_NO, group="valuation",
       source="Template 2.2 Q12; Appendix 2 PCI definition"),
    _f("building_approach", "2.2 Q13", "Application-Building Approach",
       "How the application was built, e.g. in-house development or vendor/COTS (Commercial Off the Shelf)."),
    _f("app_access", "2.2 Q14", "Application Access",
       "Where the application can be reached from. Internet Facing: accessible over the internet. "
       "Internal Application: accessible only from the BSF LAN/WAN.", "enum",
       ["Internet Facing", "Internal Application"], group="valuation",
       source="Appendix 2 definition 'Application Access'"),
    _f("access_management", "2.2 Q15", "Access Management",
       "Who manages user access to the application, e.g. CISD Access & Key Management, or the business / "
       "technical owner."),
    _f("app_nature", "2.2 Q16", "Nature of Application",
       "Financial: processes financial information or transactions. Transactional: performs transactions "
       "for customers, employees or BSF. Select all that apply. This is NOT where it is accessed from.",
       "multi_enum", ["Financial", "Transactional", "Non-Financial and Non-Transactional"],
       group="valuation", source="Template 2.2 Q16 options; Appendix 2 definitions"),
    _f("confidentiality", "2.2 Q17", "Confidentiality (data classification)",
       "Highest classification of data held by the application, per the CISD data classification policy.",
       "enum", ["Public", "Internal Use", "Confidential", "Strictly Confidential"], group="valuation",
       source="Appendix 2 definition 'Confidentiality'"),
    _f("integrity", "2.2 Q18", "Data Integrity",
       "High Integrity: huge financial / operational / reputational / legal impact if data is modified "
       "without authorisation. Low Integrity: minimal impact.", "enum", ["High Integrity", "Low Integrity"],
       group="valuation", source="Appendix 2 definition 'Integrity'"),
    _f("users_count", "2.2 Q19", "Number of users", "Number of users of the application (a number).",
       "number", group="valuation"),
    _f("web_server", "2.2 Q20", "Web server with version", "Web server software and version (IIS, Apache...).",
       required=False),
    _f("programming_language", "2.2 Q21", "Programming language with version",
       "Programming language(s) and version(s).", required=False),
    _f("middleware", "2.2 Q22", "Middleware", "All middleware used (e.g. BizTalk, ETL, MQ).", required=False),
    _f("bia_rating", "2.2 Q23", "Criticality rating as per BCM BIA",
       "Availability rating from the BCM Business Impact Analysis. Normal: no or low impact if unavailable. "
       "Critical: high impact. Mission Critical: major impact.", "enum",
       ["Normal", "Critical", "Mission Critical"], group="valuation",
       source="Appendix 2 definition 'Availability'"),
    # Facts the rules need that are not one of the 23 questions.
    _f("ad_integrated", "2.7 / rules", "Integrated with Active Directory",
       "Whether users authenticate to the application through BSF Active Directory.", "yes_no", YES_NO,
       group="control_fact", source="Needed by the 'not integrated with AD' notes in 2.9 Q3-Q5"),
    _f("critical_infrastructure", "App. 2 / rules", "Critical Infrastructure",
       "Whether the application is designated as critical infrastructure.", "yes_no", YES_NO,
       group="valuation", required=False,
       source="Appendix 2: Crown Jewel if 'Critical Infrastructure'"),
]

# ---------------------------------------------------------------------------
# 2.3 Stakeholders
# ---------------------------------------------------------------------------
STAKEHOLDER_FIELDS = [
    _f("business_owner", "2.3", "Business Owner (name)", "Name of the application's business owner.", group="stakeholder"),
    _f("business_owner_area", "2.3", "Business Owner (business area)", "Department of the business owner.",
       group="stakeholder", required=False),
    _f("technical_owner", "2.3", "Technical Owner (name)", "Name of the application's technical owner.", group="stakeholder"),
    _f("technical_owner_area", "2.3", "Technical Owner (business area)", "Department of the technical owner.",
       group="stakeholder", required=False),
    _f("server_admin", "2.3", "Server Administrator (name)", "Name of the server administrator.",
       group="stakeholder", required=False),
    _f("db_admin", "2.3", "Database Administrator (name)", "Name of the database administrator.",
       group="stakeholder", required=False),
]

# ---------------------------------------------------------------------------
# 2.9 - 2.14 Control questions (wording as in the template)
# ---------------------------------------------------------------------------
CONTROL_FIELDS = [
    _f("ac_bsf_user_id", "2.9 Q1", "BSF user ID used to access the application",
       "Is BSF user ID / sign-on ID used to access the application?", "yes_no", YES_NO, group="control"),
    _f("ac_mfa", "2.9 Q2", "MFA enforced",
       "Does the application enforce Multi Factor Authentication (e.g. SMS OTP or tokens along with the "
       "password) for electronic banking and customer facing access? A screenshot of one OTP screen alone "
       "does not prove enforcement for all users.", "yes_no", YES_NO, group="control"),
    _f("ac_password_60d", "2.9 Q3", "Password change after 60 days (30 for admins)",
       "Is the password required to be changed after 60 days for a regular user and 30 days for an "
       "application admin?", "yes_no", YES_NO, group="control"),
    _f("ac_new_user_14d", "2.9 Q4", "New account disabled after 14 days without login",
       "If a new user does not log in for 14 consecutive days or more, is the account disabled?",
       "yes_no", YES_NO, group="control"),
    _f("ac_inactive_90d", "2.9 Q5", "Inactive account disabled after 90 days",
       "Is a user account inactive for a maximum of 90 days disabled automatically by the application?",
       "yes_no", YES_NO, group="control"),
    _f("ac_profiles_documented", "2.9 Q6", "User groups/profiles defined and documented",
       "Are the group/user profiles in the application defined and documented?", "yes_no", YES_NO, group="control"),
    _f("ac_rbac", "2.9 Q7", "Role-based access for business functions",
       "Is role-based access defined for business functions in the application?", "yes_no", YES_NO, group="control"),
    _f("ac_role_count", "2.9 Q8", "Number of access roles",
       "How many access roles exist in the application? (a number)", "number", group="control", required=False),
    _f("ac_maker_checker", "2.9 Q9", "Maker/Checker functionality",
       "Is there Maker/Checker functionality for the processes?", "yes_no", YES_NO, group="control"),

    _f("cr_transit", "2.10 Q1", "Sensitive data encrypted in transit",
       "Are all Strictly Confidential / Confidential data encrypted in transit between application "
       "components? Give method / algorithm / key length or protocol if stated.", "yes_no", YES_NO, group="control"),
    _f("cr_rest", "2.10 Q2", "Sensitive data encrypted at rest",
       "Are all Strictly Confidential / Confidential data encrypted at rest (database and other components)? "
       "TLS or HTTPS is NOT encryption at rest.", "yes_no", YES_NO, group="control"),
    _f("stores_passwords", "2.10 Q3 (condition)", "Application stores passwords",
       "Does the application itself store customer or BSF user passwords? A data-element list saying passwords are "
       "collected, or AD authentication, does not answer this.", "yes_no", YES_NO, group="control_fact",
       required=False),
    _f("cr_passwords", "2.10 Q3", "Stored passwords encrypted/hashed",
       "If the application stores passwords, are they stored encrypted or hashed? If it does not store passwords, "
       "or that is unknown, this is missing (not No).", "yes_no", YES_NO, group="control"),
    _f("stores_otp", "2.10 Q4 (condition)", "Application stores OTP in database",
       "Does the application store OTPs in its database?", "yes_no", YES_NO, group="control_fact", required=False),
    _f("cr_otp", "2.10 Q4", "Stored OTP encrypted",
       "If the application stores OTPs in the database, are they stored encrypted? If it does not store OTPs, "
       "or that is unknown, this is missing (not No).", "yes_no", YES_NO, group="control"),
    _f("cr_card_data", "2.10 Q5", "Stored card data encrypted",
       "If the application stores card data, is it stored encrypted? 'No card data' is NOT an answer to this "
       "question: status missing.", "yes_no", YES_NO, group="control"),

    _f("inf_3tier", "2.11 Q1", "3-tier architecture",
       "Is the application 3-tier, with web server, application server and database server segregated? "
       "Hosting or server names alone do not prove segregation.",
       "yes_no", YES_NO, group="control"),
    _f("inf_insecure_protocols", "2.11 Q2", "Uses insecure protocols between components",
       "Does the application use insecure protocols such as Telnet, FTP or plain HTTP between application "
       "components? (Yes means insecure protocols ARE used.)", "yes_no", YES_NO, group="control"),
    _f("inf_waf", "2.11 Q3", "WAF deployed",
       "Is a Web Application Firewall (WAF) deployed in front of the application? A load balancer (e.g. F5) "
       "is not a WAF unless WAF / ASM is explicitly stated.", "yes_no", YES_NO, group="control"),
    _f("inf_share_folders", "2.11 Q4 (condition)", "Uses share folders",
       "Does the application use share folders for any kind of data storage or transfer?", "yes_no", YES_NO,
       group="control_fact", required=False),
    _f("inf_share_folder_sensitive", "2.11 Q4", "Share folder holds Strictly Confidential/Confidential data",
       "If share folders are used, is the data in them Strictly Confidential or Confidential?", "yes_no", YES_NO,
       group="control"),
    _f("inf_pci_segment", "2.11 Q5", "Hosted in the PCI segment",
       "If the application is PCI, is it hosted in the PCI network segment? 'No card data' is NOT an answer "
       "to this question: status missing.", "yes_no", YES_NO, group="control"),

    _f("scr_certified", "2.12 Q1", "Source code certified by CISD",
       "Is the application source code certified by CISD (or, for COTS, a vendor source code review "
       "report / assurance provided)?", "yes_no", YES_NO, group="control"),

    _f("log_siem", "2.13 Q1", "Integrated with SIEM (ArcSight)",
       "Is the application integrated with SIEM (ArcSight) for application monitoring?", "yes_no", YES_NO, group="control"),
    _f("log_guardium", "2.13 Q2", "Database integrated with Guardium",
       "Is the application database integrated with Guardium for database monitoring?", "yes_no", YES_NO, group="control"),

    _f("ppl_training", "2.14 Q1", "Support users completed cybersecurity training",
       "Have the users supporting this application completed the required cybersecurity training programs?",
       "yes_no", YES_NO, group="control"),
    _f("ppl_tech_accounts", "2.14 Q2", "Technical users' accounts and access rights",
       "List the accounts and access rights held by the technical users supporting this application.",
       "text", group="control", required=False),
    _f("ppl_backup_resource", "2.14 Q3", "More than one support resource",
       "Is there more than one resource capable of supporting this application (no key-person dependency)?",
       "yes_no", YES_NO, group="control"),
]

ALL_FIELDS: List[Field] = PROFILE_FIELDS + STAKEHOLDER_FIELDS + CONTROL_FIELDS
FIELDS_BY_ID = {f.id: f for f in ALL_FIELDS}
assert len(FIELDS_BY_ID) == len(ALL_FIELDS), "duplicate field id"


def get(field_id: str) -> Optional[Field]:
    return FIELDS_BY_ID.get(field_id)


def as_prompt_table() -> str:
    """The field list as given to LLM Call 1: id | meaning | allowed values."""
    lines = []
    for f in ALL_FIELDS:
        if f.type in ("enum", "yes_no"):
            allowed = ", ".join(f.allowed)
        elif f.type == "multi_enum":
            allowed = ", ".join(f.allowed) + " (several allowed)"
        elif f.type == "number":
            allowed = "a number"
        else:
            allowed = "free text"
        lines.append(f"{f.id} | {f.label}: {f.meaning} | {allowed}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Topic check (used by validation.check_answers)
# ---------------------------------------------------------------------------
# The evidence item cited for an answer must mention the question's topic.
# If it mentions none of these words, the answer is "needs_confirmation".
# This catches answers built from a related fact (e.g. WAF answered from an
# "F5 Load Balancer" row, "stores passwords" answered from a data-element row
# saying passwords are collected), which the LLM keeps doing even when told
# not to. Matching is on word starts, case-insensitive ("encrypt" matches
# "encrypted", "encryption"). CISD can extend these lists; no code change.
TOPIC_KEYWORDS = {
    "access_interfaces": ["interface", "web", "mobile", "api", "portal", "browser", "client"],
    "card_data": ["pan", "card"],
    "app_access": ["access", "internet", "internal"],
    "app_nature": ["financial", "transactional"],
    "confidentiality": ["classification", "confidential", "public", "internal"],
    "integrity": ["integrity"],
    "users_count": ["user"],
    "intended_users": ["user"],
    "bia_rating": ["bia", "bcm", "business impact", "availability"],
    "ad_integrated": ["active directory", "ldap", "ad"],
    "ac_bsf_user_id": ["bsf user", "user id", "sign on", "sign-on", "single sign", "sso", "active directory", "ad"],
    "ac_mfa": ["mfa", "multi factor", "multi-factor", "2fa", "two factor", "two-factor", "otp", "token"],
    "ac_password_60d": ["password"],
    "ac_new_user_14d": ["14", "new user", "disable"],
    "ac_inactive_90d": ["90", "inactive", "dormant"],
    "ac_profiles_documented": ["profile", "role", "group"],
    "ac_rbac": ["role"],
    "ac_role_count": ["role"],
    "ac_maker_checker": ["maker", "checker", "dual", "four eyes", "4 eyes", "segregation"],
    "cr_transit": ["tls", "ssl", "https", "encrypt", "in transit"],
    "cr_rest": ["encrypt", "aes", "tde", "at rest"],
    "stores_passwords": ["store", "storage", "saved", "database"],
    "cr_passwords": ["hash", "encrypt", "bcrypt", "salt"],
    "stores_otp": ["otp"],
    "cr_otp": ["otp"],
    "cr_card_data": ["card", "pan"],
    "inf_3tier": ["tier", "segregat"],
    "inf_insecure_protocols": ["telnet", "ftp", "http", "protocol"],
    "inf_waf": ["waf", "web application firewall", "asm"],
    "inf_share_folders": ["share", "shared folder", "file share"],
    "inf_share_folder_sensitive": ["share", "shared folder", "file share"],
    "inf_pci_segment": ["pci"],
    "scr_certified": ["source code", "code review", "sast", "certif"],
    "log_siem": ["siem", "arcsight"],
    "log_guardium": ["guardium", "database activity", "dam"],
    "ppl_training": ["training", "awareness"],
    "ppl_backup_resource": ["resource", "backup", "key person", "key-person", "support"],
}
