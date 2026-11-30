# -*- coding: utf-8 -*-
"""Data Agent 智能问数 API。"""
from flask import Blueprint, g, request

from services import ask_service, metric_service, table_catalog_service
from utils.auth import login_required
from utils.response import fail, ok

ask_bp = Blueprint("ask", __name__, url_prefix="/api/ask")


def _user():
    return dict(getattr(g, "user", {}) or {})


@ask_bp.route("", methods=["POST"])
@login_required
def ask_query():
    body = request.get_json(silent=True) or {}
    question = body.get("question") or ""
    session_id = body.get("session_id")
    try:
        res = ask_service.ask(question, user=_user(), session_id=session_id)
        return ok(res)
    except ValueError as e:
        return fail(str(e))
    except Exception as e:
        return fail(str(e), code=500)


@ask_bp.route("/context", methods=["GET"])
@login_required
def ask_context():
    """返回当前用户的权限策略、可问指标列表与快捷示例。"""
    user = _user()
    policy = metric_service.resolve_user_policy(user)
    published = metric_service.list_metrics(published_only=True)
    if policy and not policy.get("all_metrics"):
        allowed = set(policy.get("allowed_metrics") or [])
        visible = [m for m in published if m["code"] in allowed]
    elif policy:
        visible = published
    else:
        visible = []
    examples = metric_service.list_examples(enabled_only=True)
    role = (user.get("role") or "user").lower()
    all_wl = table_catalog_service.list_tables(enabled_only=True)
    explore_tables = [
        {
            "table_name": t["table_name"],
            "display_name": t.get("display_name"),
            "domain": t.get("domain"),
            "comment": t.get("effective_comment"),
            "datasource_type": t.get("datasource_type"),
            "row_scope_col": t.get("row_scope_col"),
        }
        for t in all_wl
        if t.get("has_comment")
        and (role == "admin" or role in [r.lower() for r in (t.get("allowed_roles") or [])])
        and (not policy or policy.get("all_stores") or bool(t.get("row_scope_col")))
    ]
    return ok({
        "user": {
            "id": user.get("id"),
            "username": user.get("username"),
            "nickname": user.get("nickname"),
            "role": user.get("role"),
        },
        "policy": policy,
        "metrics": visible,
        "explore_tables": explore_tables,
        "examples": examples[:8],
    })


@ask_bp.route("/history", methods=["GET"])
@login_required
def ask_history():
    user = _user()
    limit = request.args.get("limit", 50)
    all_users = request.args.get("all") in ("1", "true", "yes")
    return ok(ask_service.list_history(user=user, limit=limit, all_users=all_users))


@ask_bp.route("/sessions", methods=["GET"])
@login_required
def ask_session_list():
    limit = request.args.get("limit", 50)
    return ok(ask_service.list_sessions(user=_user(), limit=limit))


@ask_bp.route("/sessions", methods=["POST"])
@login_required
def ask_session_create():
    body = request.get_json(silent=True) or {}
    return ok(ask_service.create_session(user=_user(), title=body.get("title")))


@ask_bp.route("/sessions/<session_id>", methods=["GET"])
@login_required
def ask_session_detail(session_id):
    try:
        return ok(ask_service.get_session_turns(session_id, user=_user()))
    except ValueError as e:
        return fail(str(e), code=404)
    except PermissionError as e:
        return fail(str(e), code=403)


@ask_bp.route("/sessions/<session_id>", methods=["PUT"])
@login_required
def ask_session_rename(session_id):
    body = request.get_json(silent=True) or {}
    try:
        return ok(ask_service.rename_session(session_id, user=_user(), title=body.get("title") or ""))
    except ValueError as e:
        return fail(str(e))
    except PermissionError as e:
        return fail(str(e), code=403)


@ask_bp.route("/sessions/<session_id>", methods=["DELETE"])
@login_required
def ask_session_delete(session_id):
    try:
        ask_service.delete_session(session_id, user=_user())
        return ok(message="已删除会话")
    except ValueError as e:
        return fail(str(e), code=404)
    except PermissionError as e:
        return fail(str(e), code=403)
