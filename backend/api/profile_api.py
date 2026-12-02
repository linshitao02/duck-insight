# -*- coding: utf-8 -*-
"""数据探查（Data Profiling）API（/api/profile）。"""
from flask import Blueprint, g, request

from services import profile_service
from utils.auth import login_required
from utils.response import fail, ok

profile_bp = Blueprint("profile", __name__, url_prefix="/api/profile")


@profile_bp.route("/databases", methods=["GET"])
@login_required
def list_databases():
    sid = request.args.get("source_id", type=int)
    eng = request.args.get("engine")
    try:
        return ok(profile_service.list_databases(source_id=sid, engine=eng))
    except Exception as e:
        return fail(str(e))


@profile_bp.route("/tables", methods=["GET"])
@login_required
def list_tables():
    sid = request.args.get("source_id", type=int)
    db = (request.args.get("database_name") or "").strip()
    eng = request.args.get("engine")
    try:
        return ok(profile_service.list_tables(source_id=sid, database_name=db, engine=eng))
    except Exception as e:
        return fail(str(e))


@profile_bp.route("/run", methods=["POST"])
@login_required
def run_profile():
    body = request.get_json(silent=True) or {}
    uname = (getattr(g, "user", None) or {}).get("username") or "admin"
    try:
        res = profile_service.run_profile(body, username=uname)
        return ok(res, "数据探查完成，已生成探查报告")
    except Exception as e:
        return fail(str(e))


@profile_bp.route("/reports", methods=["GET"])
@login_required
def list_reports():
    return ok(profile_service.list_reports())


@profile_bp.route("/reports/<int:rid>", methods=["GET"])
@login_required
def get_report(rid):
    row = profile_service.get_report(rid)
    return ok(row) if row else fail("探查报告不存在", code=404)


@profile_bp.route("/reports/<int:rid>", methods=["DELETE"])
@login_required
def delete_report(rid):
    profile_service.delete_report(rid)
    return ok(None, "已删除探查报告")


@profile_bp.route("/reports/<int:rid>/ai-analyze", methods=["POST"])
@login_required
def ai_analyze_report(rid):
    body = request.get_json(silent=True) or {}
    try:
        res = profile_service.generate_ai_insight(rid, llm_config_id=body.get("llm_config_id"))
        return ok(res, "AI 深度解读与 Agent 建模蓝图已生成")
    except Exception as e:
        return fail(str(e))
