"""Standard finding wording, copied from the five sample findings in the ISRA
template (section 3.3). LLM Call 2 starts from these texts for the matching
rule-based findings and adapts them to the application; for findings without
a standard text it writes its own, flagged "no CISD standard wording".

CISD can add entries here; no code change is needed elsewhere.
"""

CATALOG = {
    "source_code_not_certified": {
        "title": "Source code is not certified.",
        "risk_area": "Application Security",
        "risk_description": "Source Code / Source code review Certificate has not been Provided. Source code review "
                            "identify bugs and errors in the code which can lead to compromising security of the application.",
        "impact_statement": "The source code of the application may have some vulnerabilities that can be exploited by an "
                            "adversary to gain unauthorized access to sensitive application data. By conducting Source Code "
                            "Review, Application weaknesses and validation issues can be discovered, which may be exploited "
                            "to gain unauthorized access to sensitive application data.",
        "recommendation": "Technical owner should get the application source code certified from CISD Application & "
                          "Infrastructure Security Team and submit the certification email to ISRA Team.\n"
                          "For COTS applications, Technical owner must obtain following:\n"
                          "Source code review report / Certificate from the vendor\nOR\n"
                          "Obtain assurance from vendor that they perform periodic source code review\n"
                          "The date when they did the last review.\n"
                          "Submit the assurance email or report to CISD Information Security Risk Assessment Team.",
    },
    "not_cisd_access_management": {
        "title": "Application is not managed by CISD Access & Key Management Team.",
        "risk_area": "Access Control",
        "risk_description": "CISD Access management team does not manage the User access management of this application. "
                            "Access Management is currently handled by the Business / Technical Owner of the application.",
        "impact_statement": "Users having admin access can create/ modify/ delete without following a formal user "
                            "registration/ modification/ deregistration process to carry out malicious activities.",
        "recommendation": "User Access Management for the application should be managed centrally by the CISD Access "
                          "Management team.",
    },
    "mfa_not_implemented": {
        "title": "MFA is not implemented for customer facing access.",
        "risk_area": "Access Control",
        "risk_description": "Multi-factor authentication is not implemented for customer access.",
        "impact_statement": "MFA provided added layer of security for internet facing applications. Not having MFA greatly "
                            "increases the risk of financial frauds and unauthorized changes to customer's account.",
        "recommendation": "Implement Multi-factor authentication for customer's accessing the application over internet.\n"
                          "SMS OTP to the registered mobile number of the customer can be used as preferred form of MFA.",
    },
    "profiles_not_documented": {
        "title": "Application user groups/profiles are not documented by Business owner/Technical owner.",
        "risk_area": "Access Control",
        "risk_description": "Lack of properly documenting roles and profiles can make it difficult to track and control the "
                            "creation and usage of roles and profiles.",
        "impact_statement": "The absence of documented Roles and profiles leads a security environment that is difficult to "
                            "track or measure and can lead to non-compliance with both regulatory and banks cybersecurity "
                            "policies, procedures, guidelines, and standards.\nIt may lead to privilege elevation because of "
                            "no control over the administration of such roles and profiles.\nThis can lead to too many roles "
                            "and profiles with no ownership or having privileged access with no monitoring due to big number.",
        "recommendation": "All roles and profiles should be clearly documented and defined.\n"
                          "Creation of new roles and profiles must follow proper approval process.",
    },
    "password_not_changed_60d": {
        "title": "Password is not changed after 60 days.",
        "risk_area": "Access Control",
        "risk_description": "User passwords do not expire after 60 days.",
        "impact_statement": "Not forcing the password change will result in users using the same password throughout. Using "
                            "the same password for longer duration makes it more susceptible to compromise.\nNot forcing "
                            "password change every 60 days for a regular user and 30 days for an application admin also "
                            "violates the requirement set by BSF Application and Infrastructure Cybersecurity standard.",
        "recommendation": "Application must enforce password change every 60 days for a regular user and 30 days for an "
                          "application admin.",
    },
}
