"""The web app's backend routes (Flask), kept in the library so they are tested.

The Dataiku web app's Python backend only does:

    from cisd_report.webapp_api import register_dataiku
    register_dataiku(app)

All routes answer JSON (except file downloads). Errors come back as
{"error": "..."} with status 400 (bad input), 404 (unknown) or 500, so the
page can show them to the analyst.
"""

from __future__ import annotations

import io
import traceback
from typing import Callable, Optional

from flask import jsonify, request, send_file

from . import config, usage
from .isra.workflow import Assessments
from .tool2 import cr_brd


def _files(field: str):
    return [(f.filename, f.read()) for f in request.files.getlist(field) if f and f.filename]


def register(app, assessments: Assessments, get_user: Callable[[], str],
             complete: Optional[Callable[[str, str], str]] = None,
             logo: Optional[Callable[[], Optional[bytes]]] = None,
             track: Callable[..., None] = usage.track) -> None:

    def fail(e: Exception, workspace: str):
        track(workspace, get_user(), "error_count")
        if isinstance(e, KeyError):
            return jsonify(error=str(e).strip("'\"")), 404
        if isinstance(e, ValueError):
            return jsonify(error=str(e)), 400
        traceback.print_exc()
        return jsonify(error=f"{type(e).__name__}: {e}"), 500

    def isra(fn):
        """Wrap an ISRA route: JSON errors and usage counting."""
        def wrapped(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except Exception as e:  # noqa: BLE001
                return fail(e, "reports")
        wrapped.__name__ = fn.__name__
        return wrapped

    @app.route("/api/whoami")
    def whoami():
        return jsonify(user=get_user(), classification="Confidential")

    @app.route("/api/logo")
    def get_logo():
        data = logo() if logo else None
        if not data:
            return "", 404
        return send_file(io.BytesIO(data), mimetype="image/png")

    # ------------------------------------------------------------------ ISRA
    @app.route("/api/assessments", methods=["GET"])
    @isra
    def list_assessments():
        return jsonify(assessments.list())

    @app.route("/api/assessments", methods=["POST"])
    @isra
    def create_assessment():
        body = request.get_json(silent=True) or {}
        return jsonify(assessments.view(assessments.create(body.get("title", ""), get_user())["id"]))

    @app.route("/api/assessments/<aid>", methods=["GET"])
    @isra
    def get_assessment(aid):
        return jsonify(assessments.view(aid))

    @app.route("/api/assessments/<aid>/files", methods=["POST"])
    @isra
    def upload(aid):
        files = _files("files")
        if not files:
            raise ValueError("No file received")
        for name, data in files:
            assessments.add_file(aid, name, data, get_user())
        track("reports", get_user(), "attachment_count", len(files))
        return jsonify(assessments.view(aid))

    @app.route("/api/assessments/<aid>/files/<path:name>", methods=["DELETE"])
    @isra
    def delete_file(aid, name):
        assessments.remove_file(aid, name, get_user())
        return jsonify(assessments.view(aid))

    @app.route("/api/assessments/<aid>/extract", methods=["POST"])
    @isra
    def extract(aid):
        track("reports", get_user(), "message_count")
        track("reports", get_user(), "llm_request_count")
        assessments.start(aid, get_user(), "extract")
        return jsonify(assessments.view(aid))

    @app.route("/api/assessments/<aid>/answers", methods=["POST"])
    @isra
    def answers(aid):
        body = request.get_json(silent=True) or {}
        assessments.set_answers(aid, body.get("answers") or {}, get_user())
        return jsonify(assessments.view(aid))

    @app.route("/api/assessments/<aid>/rating", methods=["POST"])
    @isra
    def rating(aid):
        b = request.get_json(silent=True) or {}
        assessments.set_rating(aid, b.get("field_id"), get_user(), b.get("impact"), b.get("likelihood"),
                               b.get("new_existing"))
        return jsonify(assessments.view(aid))

    @app.route("/api/assessments/<aid>/draft", methods=["POST"])
    @isra
    def draft(aid):
        track("reports", get_user(), "message_count")
        track("reports", get_user(), "llm_request_count")
        assessments.start(aid, get_user(), "draft")
        return jsonify(assessments.view(aid))

    @app.route("/api/assessments/<aid>/wording/<fid>", methods=["POST"])
    @isra
    def approve(aid, fid):
        b = request.get_json(silent=True) or {}
        assessments.approve_wording(aid, fid, b.get("texts") or {}, get_user())
        return jsonify(assessments.view(aid))

    @app.route("/api/assessments/<aid>/wording/<fid>", methods=["DELETE"])
    @isra
    def reset(aid, fid):
        assessments.reset_wording(aid, fid, get_user())
        return jsonify(assessments.view(aid))

    @app.route("/api/assessments/<aid>/report", methods=["POST"])
    @isra
    def make_report(aid):
        b = request.get_json(silent=True) or {}
        assessments.build_report(aid, b.get("meta") or {}, get_user())
        return jsonify(assessments.view(aid))

    @app.route("/api/assessments/<aid>/report", methods=["GET"])
    @isra
    def download_report(aid):
        found = assessments.report_file(aid)
        if not found or not found[1]:
            raise KeyError("No report generated yet")
        name, data = found
        return send_file(io.BytesIO(data), as_attachment=True, download_name=name,
                         mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document")

    @app.route("/api/assessments/<aid>/audit", methods=["GET"])
    @isra
    def audit(aid):
        return jsonify(assessments.audit(aid))

    # ------------------------------------------------------------------ CR & BRD
    @app.route("/api/cr/summary", methods=["POST"])
    def cr_summary():
        try:
            files = _files("files")
            if not files:
                raise ValueError("Upload the Change Request document")
            track("analyzer", get_user(), "message_count")
            track("analyzer", get_user(), "attachment_count", len(files))
            track("analyzer", get_user(), "llm_request_count")
            return jsonify(cr_brd.summarise_cr(files, complete))
        except Exception as e:  # noqa: BLE001
            return fail(e, "analyzer")

    @app.route("/api/brd/gaps", methods=["POST"])
    def brd_gaps():
        try:
            brd, quest = _files("brd"), _files("questionnaire")
            if not brd or not quest:
                raise ValueError("Upload both the BRD and the completed questionnaire")
            track("analyzer", get_user(), "message_count")
            track("analyzer", get_user(), "attachment_count", len(brd) + len(quest))
            track("analyzer", get_user(), "llm_request_count")
            return jsonify(cr_brd.detect_gaps(brd, quest, complete))
        except Exception as e:  # noqa: BLE001
            return fail(e, "analyzer")


def register_dataiku(app) -> None:
    """Wire the routes with Dataiku: Managed Folders, the LLM Mesh and the
    logged-in user. Called from the web app's Python backend."""
    import dataiku
    from .storage import FolderStorage

    def get_user() -> str:
        try:
            info = dataiku.api_client().get_auth_info_from_browser_headers(dict(request.headers))
            return info.get("authIdentifier") or "unknown"
        except Exception:  # noqa: BLE001
            return "unknown"

    data = FolderStorage(config.ASSESSMENT_FOLDER_ID)
    templates = FolderStorage(config.TEMPLATE_FOLDER_ID)

    def template() -> bytes:
        found = templates.read("/" + config.ISRA_TEMPLATE_FILENAME)
        if found is None:
            raise RuntimeError(f"Template '{config.ISRA_TEMPLATE_FILENAME}' not found in folder "
                               f"'{config.TEMPLATE_FOLDER_ID}'")
        return found

    register(app, Assessments(data, None, template), get_user,
             logo=lambda: templates.read("/" + config.LOGO_FILENAME))
