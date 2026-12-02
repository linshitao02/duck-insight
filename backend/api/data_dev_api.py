# -*- coding: utf-8 -*-
"""数据开发 API（开发大类 + 二级目录树 + 画布/SQL 双模式 + 多引擎执行）。"""
from flask import Blueprint, g, request

from services import data_dev_service
from utils.auth import login_required
from utils.response import fail, ok

data_dev_bp = Blueprint("data_dev", __name__, url_prefix="/api/dev")


def _user():
    return dict(getattr(g, "user", {}) or {})


# ---- 开发大类（Workspace）----
@data_dev_bp.route("/workspaces", methods=["GET"])
@login_required
def workspace_list():
    return ok(data_dev_service.list_workspaces())


@data_dev_bp.route("/workspaces", methods=["POST"])
@login_required
def workspace_create():
    body = request.get_json(silent=True) or {}
    try:
        return ok(data_dev_service.save_workspace(body, user=_user()), "已创建开发大类")
    except Exception as e:
        return fail(str(e))


@data_dev_bp.route("/workspaces/<int:wid>", methods=["PUT"])
@login_required
def workspace_update(wid):
    body = request.get_json(silent=True) or {}
    try:
        return ok(data_dev_service.save_workspace(body, user=_user(), ws_id=wid), "已更新开发大类")
    except Exception as e:
        return fail(str(e))


@data_dev_bp.route("/workspaces/<int:wid>", methods=["DELETE"])
@login_required
def workspace_delete(wid):
    data_dev_service.delete_workspace(wid)
    return ok(message="已删除开发大类")


# ---- 目录树（Folder）----
@data_dev_bp.route("/folders", methods=["GET"])
@login_required
def folder_list():
    wid = request.args.get("workspace_id", type=int)
    if not wid:
        return ok([])
    return ok(data_dev_service.list_folders(wid))


@data_dev_bp.route("/folders", methods=["POST"])
@login_required
def folder_create():
    body = request.get_json(silent=True) or {}
    try:
        return ok(data_dev_service.save_folder(body), "已创建目录")
    except Exception as e:
        return fail(str(e))


@data_dev_bp.route("/folders/<int:fid>", methods=["PUT"])
@login_required
def folder_update(fid):
    body = request.get_json(silent=True) or {}
    try:
        return ok(data_dev_service.save_folder(body, folder_id=fid), "已更新目录")
    except Exception as e:
        return fail(str(e))


@data_dev_bp.route("/folders/<int:fid>", methods=["DELETE"])
@login_required
def folder_delete(fid):
    data_dev_service.delete_folder(fid)
    return ok(message="已删除目录（目录下任务已移至上级）")


def _resolve_ws_ctx(wid: int | None):
    if not wid:
        return None, None, "doris"
    ws = data_dev_service.get_workspace(wid)
    if not ws:
        return None, None, "doris"
    return ws.get("source_id"), ws.get("database_name") or None, ws.get("engine") or "doris"


# ---- 元数据（兼容 Doris / MySQL / Hive）----
@data_dev_bp.route("/sql/check", methods=["POST"])
@login_required
def dev_sql_check():
    """SQL 语法检查：在绑定引擎上通过 EXPLAIN 预检，返回带行号的错误列表（不执行、不改数据）。"""
    body = request.get_json(silent=True) or {}
    try:
        return ok(data_dev_service.check_sql(
            body.get("source_id") or None,
            body.get("database") or "",
            body.get("sql") or "",
        ))
    except Exception as e:
        return fail(str(e))


@data_dev_bp.route("/databases", methods=["GET"])
@login_required
def dev_databases():
    sid = request.args.get("source_id", type=int)
    if sid is None and request.args.get("workspace_id", type=int):
        sid, _, _ = _resolve_ws_ctx(request.args.get("workspace_id", type=int))
    try:
        return ok(data_dev_service.list_databases(source_id=sid))
    except Exception as e:
        return fail(f"读取库列表失败: {e}")


@data_dev_bp.route("/tables", methods=["GET"])
@login_required
def dev_tables():
    sid = request.args.get("source_id", type=int)
    db = request.args.get("database") or None
    if sid is None and request.args.get("workspace_id", type=int):
        ws_sid, ws_db, _ = _resolve_ws_ctx(request.args.get("workspace_id", type=int))
        sid = ws_sid
        db = db or ws_db
    try:
        return ok(data_dev_service.list_tables(source_id=sid, database=db))
    except Exception as e:
        msg = str(e)
        # 目标库尚未被 DataAgent/运维创建时，返回空列表而不是阻断整个开发页
        if "Unknown database" in msg or "1049" in msg or "does not exist" in msg.lower():
            return ok([])
        return fail(f"读取表列表失败: {e}")


@data_dev_bp.route("/tables/<table_name>/columns", methods=["GET"])
@login_required
def dev_columns(table_name):
    sid = request.args.get("source_id", type=int)
    db = request.args.get("database") or None
    if sid is None and request.args.get("workspace_id", type=int):
        ws_sid, ws_db, _ = _resolve_ws_ctx(request.args.get("workspace_id", type=int))
        sid = ws_sid
        db = db or ws_db
    try:
        return ok(data_dev_service.get_columns(table_name, source_id=sid, database=db))
    except Exception as e:
        return fail(f"读取字段失败: {e}")


# ---- 画布编译 & 开发任务 CRUD ----
@data_dev_bp.route("/compile", methods=["POST"])
@login_required
def compile_canvas():
    body = request.get_json(silent=True) or {}
    wid = body.get("workspace_id")
    ws_sid, ws_db, ws_eng = _resolve_ws_ctx(int(wid)) if wid else (None, None, "doris")
    try:
        sql = data_dev_service.compile_canvas_to_sql(
            body.get("canvas") or body.get("canvas_json") or {},
            target_table=body.get("target_table") or "",
            layer=body.get("layer") or "DWD",
            engine=body.get("engine") or ws_eng or "doris",
            database=body.get("database_name") or ws_db or "",
        )
        return ok({"sql": sql})
    except Exception as e:
        return fail(str(e))


@data_dev_bp.route("/tasks", methods=["GET"])
@login_required
def task_list():
    layer = request.args.get("layer")
    wid = request.args.get("workspace_id", type=int)
    fid = request.args.get("folder_id", type=int)
    return ok(data_dev_service.list_tasks(layer=layer, workspace_id=wid, folder_id=fid))


@data_dev_bp.route("/tasks", methods=["POST"])
@login_required
def task_create():
    body = request.get_json(silent=True) or {}
    try:
        return ok(data_dev_service.save_task(body, user=_user()), "已创建数据开发任务")
    except Exception as e:
        return fail(str(e))


@data_dev_bp.route("/tasks/<int:tid>", methods=["PUT"])
@login_required
def task_update(tid):
    body = request.get_json(silent=True) or {}
    try:
        return ok(data_dev_service.save_task(body, user=_user(), task_id=tid), "已更新数据开发任务")
    except Exception as e:
        return fail(str(e))


@data_dev_bp.route("/tasks/<int:tid>/move", methods=["PUT"])
@login_required
def task_move(tid):
    body = request.get_json(silent=True) or {}
    try:
        return ok(data_dev_service.move_task(tid, body.get("folder_id")), "已移动任务")
    except Exception as e:
        return fail(str(e))


@data_dev_bp.route("/tasks/<int:tid>", methods=["DELETE"])
@login_required
def task_delete(tid):
    data_dev_service.delete_task(tid)
    return ok(message="已删除数据开发任务")


@data_dev_bp.route("/tasks/<int:tid>/run", methods=["POST"])
@login_required
def task_run(tid):
    body = request.get_json(silent=True) or {}
    dry_run = bool(body.get("dry_run"))
    try:
        res = data_dev_service.run_task(tid, trigger_by=_user().get("username") or "manual", dry_run=dry_run)
        return ok(res, "执行成功" if res.get("status") == "SUCCESS" else "执行失败")
    except Exception as e:
        return fail(str(e))


@data_dev_bp.route("/runs", methods=["GET"])
@login_required
def run_list():
    tid = request.args.get("task_id", type=int)
    limit = request.args.get("limit", 30, type=int)
    return ok(data_dev_service.list_runs(task_id=tid, limit=limit))
