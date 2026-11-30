# -*- coding: utf-8 -*-
"""数据开发运维中心 API（对齐 Taier 运维中心）。"""
from flask import Blueprint, g, request

from services import dev_ops_service
from utils.auth import login_required
from utils.response import fail, ok

dev_ops_bp = Blueprint("dev_ops", __name__, url_prefix="/api/dev/ops")


def _operator():
    u = getattr(g, "user", {}) or {}
    return f"{u.get('username') or 'admin'}:ops"


@dev_ops_bp.route("/overview", methods=["GET"])
@login_required
def overview():
    return ok(dev_ops_service.get_overview())


@dev_ops_bp.route("/instances", methods=["GET"])
@login_required
def instances():
    return ok(dev_ops_service.list_instances(
        instance_type=request.args.get("instance_type") or "",
        status=request.args.get("status") or "",
        workspace_id=request.args.get("workspace_id", type=int),
        keyword=request.args.get("keyword") or "",
        limit=request.args.get("limit", 80, type=int),
    ))


@dev_ops_bp.route("/tasks", methods=["GET"])
@login_required
def managed_tasks():
    return ok(dev_ops_service.list_managed_tasks(
        task_type=request.args.get("task_type") or "",
        workspace_id=request.args.get("workspace_id", type=int),
        keyword=request.args.get("keyword") or "",
    ))


@dev_ops_bp.route("/rerun", methods=["POST"])
@login_required
def rerun():
    body = request.get_json(silent=True) or {}
    tt = body.get("task_type") or body.get("instance_type") or ""
    tid = body.get("task_id")
    if not tt or not tid:
        return fail("缺少 task_type 或 task_id")
    try:
        res = dev_ops_service.rerun_task(tt, int(tid), operator=_operator())
        return ok(res, "重跑成功" if res.get("status") == "SUCCESS" else "重跑失败")
    except Exception as e:
        return fail(str(e))
