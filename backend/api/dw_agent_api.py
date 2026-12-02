# -*- coding: utf-8 -*-
"""数仓工厂 DataAgent API（/api/dw-agent）。"""
from flask import Blueprint, g, request

from services import dw_agent_service
from services.dw_blueprint import PHASES
from utils.auth import login_required
from utils.response import fail, ok

dw_agent_bp = Blueprint("dw_agent", __name__, url_prefix="/api/dw-agent")


def _uname():
    return (getattr(g, "user", None) or {}).get("username") or "admin"


@dw_agent_bp.route("/jobs", methods=["GET"])
@login_required
def list_jobs():
    return ok(dw_agent_service.list_jobs(limit=request.args.get("limit", 50, type=int) or 50))


@dw_agent_bp.route("/jobs/<int:job_id>", methods=["GET"])
@login_required
def get_job(job_id):
    row = dw_agent_service.get_job(job_id)
    return ok(row) if row else fail("作业不存在", code=404)


@dw_agent_bp.route("/jobs", methods=["POST"])
@login_required
def create_job():
    body = request.get_json(silent=True) or {}
    rid = body.get("profile_report_id")
    if not rid:
        return fail("请指定 profile_report_id")
    try:
        return ok(dw_agent_service.create_job_from_profile(int(rid), body, username=_uname()), "作业已创建")
    except Exception as e:
        return fail(str(e))


@dw_agent_bp.route("/jobs/<int:job_id>/run", methods=["POST"])
@login_required
def run_job(job_id):
    body = request.get_json(silent=True) or {}
    try:
        return ok(dw_agent_service.run_job(job_id, username=_uname(), resume=bool(body.get("resume"))), "已执行")
    except Exception as e:
        return fail(str(e))


@dw_agent_bp.route("/jobs/<int:job_id>/approve", methods=["POST"])
@login_required
def approve_job(job_id):
    try:
        return ok(dw_agent_service.approve_job(job_id, username=_uname()), "已批准并继续执行")
    except Exception as e:
        return fail(str(e))


@dw_agent_bp.route("/audits", methods=["GET"])
@login_required
def list_audits():
    job_id = request.args.get("job_id", type=int)
    limit = request.args.get("limit", 200, type=int) or 200
    return ok(dw_agent_service.list_audits(job_id=job_id, limit=limit))


@dw_agent_bp.route("/preview", methods=["POST"])
@login_required
def preview():
    body = request.get_json(silent=True) or {}
    rid = body.get("profile_report_id")
    if not rid:
        return fail("请指定 profile_report_id")
    try:
        return ok(dw_agent_service.preview_blueprint(
            int(rid),
            target_engine=body.get("target_engine") or "hive",
            target_database=body.get("target_database") or "dw_offline",
            target_source_id=body.get("target_source_id"),
            category=body.get("category") or body.get("biz_domain"),
        ))
    except Exception as e:
        return fail(str(e))


@dw_agent_bp.route("/engine", methods=["GET"])
@login_required
def engine_info():
    return ok({
        "has_langgraph": dw_agent_service._HAS_LANGGRAPH,
        "phases": PHASES,
    })
