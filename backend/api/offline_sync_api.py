# -*- coding: utf-8 -*-
"""离线数据同步 API（DataX: MySQL -> Hadoop HDFS / Doris）。"""
from flask import Blueprint, g, request

from services import offline_sync_service
from utils.auth import login_required
from utils.response import fail, ok

offline_sync_bp = Blueprint("offline_sync", __name__, url_prefix="/api/offline/sync")


def _user():
    return dict(getattr(g, "user", {}) or {})


@offline_sync_bp.route("/status", methods=["GET"])
@login_required
def sync_status():
    return ok(offline_sync_service.cluster_status())


@offline_sync_bp.route("/source/tables", methods=["GET"])
@login_required
def source_tables():
    sid = request.args.get("source_id", type=int)
    db = request.args.get("database")
    try:
        return ok(offline_sync_service.list_source_tables(source_id=sid, database=db))
    except Exception as e:
        return fail(f"读取源库表失败: {e}")


@offline_sync_bp.route("/source/columns", methods=["GET"])
@login_required
def source_columns():
    sid = request.args.get("source_id", type=int)
    db = request.args.get("database") or ""
    table = request.args.get("table") or ""
    target_type = (request.args.get("target_type") or "hdfs").lower()
    if not table:
        return fail("缺少 table 参数")
    try:
        return ok(offline_sync_service.get_source_columns(sid, db, table, target_type))
    except Exception as e:
        return fail(f"读取字段失败: {e}")


@offline_sync_bp.route("/target/columns", methods=["GET"])
@login_required
def target_columns():
    target_type = (request.args.get("target_type") or "hive").lower()
    db = request.args.get("database") or ""
    table = request.args.get("table") or ""
    if not table:
        return ok({"exists": False, "columns": []})
    try:
        return ok(offline_sync_service.get_target_columns(target_type, db, table))
    except Exception as e:
        return fail(f"读取目标表结构失败: {e}")


@offline_sync_bp.route("/type-options", methods=["GET"])
@login_required
def type_options():
    """按目标类型返回可选的目标逻辑类型（与 DataX 插件/目标引擎的类型表保持一致）。"""
    from services import datax_plugins as dxp
    target = (request.args.get("target_type") or "hdfs").lower()
    return ok({"target_type": target, "options": dxp.target_options(target)})


@offline_sync_bp.route("/preview-json", methods=["POST"])
@login_required
def preview_json():
    body = request.get_json(silent=True) or {}
    try:
        return ok(offline_sync_service.build_datax_json(body, mask_secret=True))
    except Exception as e:
        return fail(str(e))


@offline_sync_bp.route("/tasks", methods=["GET"])
@login_required
def task_list():
    return ok(offline_sync_service.list_tasks())


@offline_sync_bp.route("/tasks", methods=["POST"])
@login_required
def task_create():
    body = request.get_json(silent=True) or {}
    try:
        return ok(offline_sync_service.save_task(body, user=_user()), "已创建离线同步任务")
    except Exception as e:
        return fail(str(e))


@offline_sync_bp.route("/tasks/<int:tid>", methods=["PUT"])
@login_required
def task_update(tid):
    body = request.get_json(silent=True) or {}
    try:
        return ok(offline_sync_service.save_task(body, user=_user(), task_id=tid), "已更新离线同步任务")
    except Exception as e:
        return fail(str(e))


@offline_sync_bp.route("/tasks/<int:tid>", methods=["DELETE"])
@login_required
def task_delete(tid):
    offline_sync_service.delete_task(tid)
    return ok(message="已删除任务")


@offline_sync_bp.route("/tasks/<int:tid>/run", methods=["POST"])
@login_required
def task_run(tid):
    try:
        res = offline_sync_service.run_sync_task(tid, trigger_by=_user().get("username") or "manual")
        return ok(res, "同步执行完成" if res.get("status") == "SUCCESS" else "同步执行失败")
    except Exception as e:
        return fail(str(e))


@offline_sync_bp.route("/runs", methods=["GET"])
@login_required
def run_list():
    tid = request.args.get("task_id", type=int)
    limit = request.args.get("limit", 30, type=int)
    return ok(offline_sync_service.list_runs(task_id=tid, limit=limit))


@offline_sync_bp.route("/hdfs/ls", methods=["GET"])
@login_required
def hdfs_ls():
    path = request.args.get("path") or "/warehouse"
    return ok(offline_sync_service.list_hdfs_dir(path))


@offline_sync_bp.route("/hdfs/preview", methods=["GET"])
@login_required
def hdfs_preview():
    path = request.args.get("path") or ""
    if not path:
        return fail("缺少 path 参数")
    return ok(offline_sync_service.preview_hdfs_file(path))
