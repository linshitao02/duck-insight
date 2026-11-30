# -*- coding: utf-8 -*-
"""业务域管理 API（/api/domains）。"""
from flask import Blueprint, g, request

from services import domain_service
from utils.auth import login_required
from utils.response import fail, ok

domain_bp = Blueprint("domain", __name__, url_prefix="/api/domains")


def _require_admin():
    u = getattr(g, "user", None) or {}
    if u.get("role") != "admin":
        return fail("仅管理员可维护业务域", 403)
    return None


@domain_bp.route("", methods=["GET"])
@login_required
def list_domains():
    enabled_only = str(request.args.get("enabled_only") or "").lower() in ("1", "true", "yes")
    with_usage = str(request.args.get("with_usage") or "").lower() in ("1", "true", "yes")
    return ok(domain_service.list_domains(enabled_only=enabled_only, with_usage=with_usage))


@domain_bp.route("", methods=["POST"])
@login_required
def create_domain():
    err = _require_admin()
    if err:
        return err
    try:
        return ok(domain_service.save_domain(request.get_json() or {}), "业务域已创建")
    except Exception as e:
        return fail(str(e))


@domain_bp.route("/<int:did>", methods=["PUT"])
@login_required
def update_domain(did):
    err = _require_admin()
    if err:
        return err
    try:
        res = domain_service.save_domain(request.get_json() or {}, did=did)
        msg = "业务域已更新"
        if res.get("synced_count"):
            msg += f"（已同步更新 {res['synced_count']} 项关联资产）"
        return ok(res, msg)
    except Exception as e:
        return fail(str(e))


@domain_bp.route("/<int:did>/status", methods=["PUT"])
@login_required
def toggle_status(did):
    err = _require_admin()
    if err:
        return err
    try:
        body = request.get_json() or {}
        st = 1 if int(body.get("status") if body.get("status") is not None else 1) else 0
        return ok(domain_service.toggle_domain_status(did, st), "已启用" if st else "已停用")
    except Exception as e:
        return fail(str(e))


@domain_bp.route("/<int:did>", methods=["DELETE"])
@login_required
def delete_domain(did):
    err = _require_admin()
    if err:
        return err
    try:
        domain_service.delete_domain(did)
        return ok(None, "业务域已删除")
    except Exception as e:
        return fail(str(e))
