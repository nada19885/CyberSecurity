# CISD Cybersecurity Portal: Dataiku standard web app, Python tab.
# Dataiku provides `app` (Flask). All routes live in the project library.
from cisd_report.webapp_api import register_dataiku

register_dataiku(app)  # noqa: F821  (app is injected by Dataiku)
