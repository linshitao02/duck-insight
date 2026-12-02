# -*- coding: utf-8 -*-
"""数据开发 DAG 编排 API（独立于模型训练 DAG，支持同步节点 + 开发节点 + DolphinScheduler）。"""
from flask import Blueprint, g, request

import os

from services import data_dag_service, data_dev_service, dolphinscheduler_service, offline_sync_service
from utils.auth import login_required
from utils.response import fail, ok

data_dag_bp = Blueprint("data_dag", __name__, url_prefix="/api/dev/dags")
DS_CALLBACK_TOKEN = os.environ.get("DS_CALLBACK_TOKEN") or "duck-ds-callback-2026"


def _user():
    return dict(getattr(g, "user", {}) or {})


@data_dag_bp.route("/status", methods=["GET"])
@login_required
def ds_status():
    return ok({
        "dolphinscheduler": dolphinscheduler_service.status(),
        **offline_sync_service.cluster_status(),
    })


@data_dag_bp.route("/catalog", methods=["GET"])
@login_required
def node_catalog():
    """返回可拖入数据开发 DAG 画布的任务库（离线同步任务 + 数据开发任务，带大类/目录/分类信息）。"""
    from utils.db import query as db_query

    folder_rows = db_query("SELECT id, name, workspace_id FROM dev_folder") or []
    folder_map = {r["id"]: r["name"] for r in folder_rows}
    workspaces = [
        {"id": w["id"], "name": w["name"], "engine": (w.get("engine") or "doris").upper()}
        for w in data_dev_service.list_workspaces()
    ]

    sync_tasks = [
        {
            "ref_id": t["id"],
            "type": "sync",
            "label": t["name"],
            "category": (t.get("category") or "").strip(),
            "source_table": t.get("source_table") or "",
            "target_type": (t.get("target_type") or "hdfs").upper(),
            "sub": f"DataX · {t['source_table']} -> {t['target_type'].upper()}",
        }
        for t in offline_sync_service.list_tasks()
    ]
    dev_tasks = [
        {
            "ref_id": t["id"],
            "type": "dev",
            "label": t["name"],
            "workspace_id": t.get("workspace_id"),
            "workspace_name": t.get("workspace_name") or "默认空间",
            "folder_id": t.get("folder_id"),
            "folder_name": folder_map.get(t.get("folder_id")) or "",
            "engine": (t.get("engine") or "doris").upper(),
            "edit_mode": t.get("edit_mode") or "sql",
            "target_table": t.get("target_table") or "",
            "sub": f"{t.get('workspace_name') or '默认'} · {(t.get('engine') or 'doris').upper()} · {t.get('target_table') or t['edit_mode']}",
        }
        for t in data_dev_service.list_tasks()
    ]
    return ok({"sync_tasks": sync_tasks, "dev_tasks": dev_tasks, "workspaces": workspaces})


@data_dag_bp.route("/layout", methods=["POST"])
@login_required
def dag_layout():
    """自动美化：按依赖分层重算节点坐标（不落库，由前端决定是否保存）。"""
    body = request.get_json(silent=True) or {}
    try:
        nodes = data_dag_service.auto_layout_nodes(body.get("nodes") or [], body.get("edges") or [])
        return ok({"nodes": nodes, "edges": body.get("edges") or []}, "已自动美化排列")
    except Exception as e:
        return fail(str(e))


@data_dag_bp.route("", methods=["GET"])
@login_required
def dag_list():
    return ok(data_dag_service.list_dags())


@data_dag_bp.route("", methods=["POST"])
@login_required
def dag_create():
    body = request.get_json(silent=True) or {}
    try:
        return ok(data_dag_service.save_dag(body, user=_user()), "已创建数据开发 DAG")
    except Exception as e:
        return fail(str(e))


@data_dag_bp.route("/<int:did>", methods=["PUT"])
@login_required
def dag_update(did):
    body = request.get_json(silent=True) or {}
    try:
        return ok(data_dag_service.save_dag(body, user=_user(), dag_id=did), "已更新数据开发 DAG")
    except Exception as e:
        return fail(str(e))


@data_dag_bp.route("/<int:did>", methods=["DELETE"])
@login_required
def dag_delete(did):
    data_dag_service.delete_dag(did)
    return ok(message="已删除数据开发 DAG")


@data_dag_bp.route("/<int:did>/run", methods=["POST"])
@login_required
def dag_run(did):
    try:
        res = data_dag_service.run_dag(did, trigger_by=_user().get("username") or "manual")
        return ok(res, "DAG 执行完成" if res.get("status") == "SUCCESS" else "DAG 执行失败")
    except Exception as e:
        return fail(str(e))


@data_dag_bp.route("/<int:did>/push-ds", methods=["POST"])
@login_required
def dag_push_ds(did):
    try:
        res = data_dag_service.push_to_dolphinscheduler(did)
        return ok(res, "已推送并上线至 DolphinScheduler")
    except Exception as e:
        return fail(str(e))


@data_dag_bp.route("/<int:did>/ds-state", methods=["GET"])
@login_required
def dag_ds_state(did):
    try:
        return ok(data_dag_service.get_ds_state(did))
    except Exception as e:
        return fail(str(e))


@data_dag_bp.route("/<int:did>/ds-offline", methods=["POST"])
@login_required
def dag_ds_offline(did):
    body = request.get_json(silent=True) or {}
    withdraw = bool(body.get("withdraw"))
    try:
        res = data_dag_service.offline_from_dolphinscheduler(did, withdraw=withdraw)
        msg = "已停止并从 DolphinScheduler 彻底撤回" if withdraw else "已停止运行实例并下线 DolphinScheduler 定时与工作流"
        return ok(res, msg)
    except Exception as e:
        return fail(str(e))


@data_dag_bp.route("/runs", methods=["GET"])
@login_required
def run_list():
    did = request.args.get("dag_id", type=int)
    limit = request.args.get("limit", 30, type=int)
    return ok(data_dag_service.list_runs(dag_id=did, limit=limit))


@data_dag_bp.route("/ds-callback/<node_type>/<int:ref_id>", methods=["POST"])
def ds_callback_execute(node_type, ref_id):
    """供 DolphinScheduler Worker Shell 节点回调执行真实的离线同步或数据开发任务。"""
    tok = request.headers.get("X-DS-Callback-Token") or request.args.get("token") or ""
    if tok != DS_CALLBACK_TOKEN:
        return fail("非法回调令牌", code=403, http_status=403)
    try:
        if node_type == "sync":
            res = offline_sync_service.run_sync_task(ref_id, trigger_by="dolphinscheduler")
            if res.get("status") != "SUCCESS":
                return fail(res.get("error_msg") or "离线同步失败", code=500, http_status=500)
            return ok({"run_id": res.get("id"), "status": res.get("status"), "write_rows": res.get("write_rows")})
        if node_type == "dev":
            res = data_dev_service.run_task(ref_id, trigger_by="dolphinscheduler")
            if res.get("status") != "SUCCESS":
                return fail(res.get("error_msg") or "数据开发执行失败", code=500, http_status=500)
            return ok({"run_id": res.get("id"), "status": res.get("status"), "affected_rows": res.get("affected_rows")})
        return fail(f"不支持的节点类型: {node_type}", code=400, http_status=400)
    except Exception as e:
        return fail(str(e), code=500, http_status=500)
