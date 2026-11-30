# -*- coding: utf-8 -*-
"""数据开发运维中心服务（对齐 Taier 运维中心：任务实例监控 + 离线任务管理 + 一键重跑/补数据）。

统一纳管三类离线执行实例：
- dev:  数据开发任务实例（dev_task_run，覆盖 MySQL / Hive / Doris）
- sync: 离线数据同步实例（offline_sync_run，DataX）
- dag:  数据开发 DAG 编排实例（data_dag_run）
"""
from __future__ import annotations

from datetime import datetime

from services import data_dag_service, data_dev_service, offline_sync_service
from utils.db import query
from utils.jsonx import loads, row_to_dict


def _to_str_time(v) -> str:
    if not v:
        return ""
    return str(v)


def _collect_all_instances(limit_each: int = 100) -> list[dict]:
    ws_map = {w["id"]: w for w in data_dev_service.list_workspaces()}
    dev_task_map = {t["id"]: t for t in data_dev_service.list_tasks()}
    sync_task_map = {t["id"]: t for t in offline_sync_service.list_tasks()}
    dag_map = {d["id"]: d for d in data_dag_service.list_dags()}

    items: list[dict] = []

    # 1. 数据开发实例
    for r in query("SELECT * FROM dev_task_run ORDER BY id DESC LIMIT %s", (limit_each,)):
        d = row_to_dict(r)
        t = dev_task_map.get(d.get("task_id")) or {}
        ws_id = d.get("workspace_id") or t.get("workspace_id")
        ws = ws_map.get(ws_id) or {}
        items.append({
            "uid": f"dev-{d['id']}",
            "instance_type": "dev",
            "type_label": "数据开发",
            "run_id": d["id"],
            "task_id": d.get("task_id"),
            "task_name": d.get("task_name") or t.get("name") or f"开发任务#{d.get('task_id')}",
            "workspace_id": ws_id,
            "workspace_name": ws.get("name") or t.get("workspace_name") or "默认空间",
            "engine": (d.get("engine") or t.get("engine") or "doris").upper(),
            "status": (d.get("status") or "UNKNOWN").upper(),
            "trigger_by": d.get("trigger_by") or "manual",
            "affected_rows": int(d.get("affected_rows") or 0),
            "elapsed_ms": int(d.get("elapsed_ms") or 0),
            "start_time": _to_str_time(d.get("start_time") or d.get("create_time")),
            "end_time": _to_str_time(d.get("end_time")),
            "error_msg": d.get("error_msg") or "",
            "code_content": d.get("sql_executed") or "",
            "log_text": "",
            "preview": loads(d.get("preview_json"), []),
            "node_states": [],
        })

    # 2. 离线同步实例
    for r in query("SELECT * FROM offline_sync_run ORDER BY id DESC LIMIT %s", (limit_each,)):
        d = row_to_dict(r)
        t = sync_task_map.get(d.get("task_id")) or {}
        dj = d.get("datax_json")
        items.append({
            "uid": f"sync-{d['id']}",
            "instance_type": "sync",
            "type_label": "离线同步",
            "run_id": d["id"],
            "task_id": d.get("task_id"),
            "task_name": t.get("name") or f"同步任务#{d.get('task_id')}",
            "workspace_id": None,
            "workspace_name": "离线同步(DataX)",
            "engine": f"DATAX→{(t.get('target_type') or 'hdfs').upper()}",
            "status": (d.get("status") or "UNKNOWN").upper(),
            "trigger_by": d.get("trigger_by") or "manual",
            "affected_rows": int(d.get("write_rows") or 0),
            "elapsed_ms": int(d.get("elapsed_ms") or 0),
            "start_time": _to_str_time(d.get("start_time") or d.get("create_time")),
            "end_time": _to_str_time(d.get("end_time")),
            "error_msg": d.get("error_msg") or "",
            "code_content": dj if isinstance(dj, str) else ("" if dj is None else str(dj)),
            "log_text": d.get("log_text") or "",
            "preview": [],
            "node_states": [],
        })

    # 3. 数据开发 DAG 实例
    for r in query("SELECT * FROM data_dag_run ORDER BY id DESC LIMIT %s", (limit_each,)):
        d = row_to_dict(r)
        dg = dag_map.get(d.get("dag_id")) or {}
        nstates = loads(d.get("node_states_json"), [])
        items.append({
            "uid": f"dag-{d['id']}",
            "instance_type": "dag",
            "type_label": "DAG 编排",
            "run_id": d["id"],
            "task_id": d.get("dag_id"),
            "task_name": dg.get("name") or f"DAG#{d.get('dag_id')}",
            "workspace_id": None,
            "workspace_name": "DAG 编排调度",
            "engine": (d.get("engine") or "local").upper(),
            "status": (d.get("status") or "UNKNOWN").upper(),
            "trigger_by": d.get("trigger_by") or "manual",
            "affected_rows": len(nstates),
            "elapsed_ms": int(d.get("elapsed_ms") or 0),
            "start_time": _to_str_time(d.get("start_time") or d.get("create_time")),
            "end_time": _to_str_time(d.get("end_time")),
            "error_msg": d.get("error_msg") or "",
            "code_content": "",
            "log_text": "",
            "preview": [],
            "node_states": nstates,
        })

    items.sort(key=lambda x: x["start_time"], reverse=True)
    return items


def get_overview() -> dict:
    all_items = _collect_all_instances(limit_each=150)
    today = datetime.now().strftime("%Y-%m-%d")
    total = len(all_items)
    succ = sum(1 for x in all_items if x["status"] == "SUCCESS")
    fail_cnt = sum(1 for x in all_items if x["status"] == "FAILED")
    running = sum(1 for x in all_items if x["status"] == "RUNNING")
    today_cnt = sum(1 for x in all_items if x["start_time"].startswith(today))
    rate = round(succ / total * 100, 1) if total else 100.0
    by_type = {
        "dev": sum(1 for x in all_items if x["instance_type"] == "dev"),
        "sync": sum(1 for x in all_items if x["instance_type"] == "sync"),
        "dag": sum(1 for x in all_items if x["instance_type"] == "dag"),
    }
    return {
        "total": total,
        "success": succ,
        "failed": fail_cnt,
        "running": running,
        "today": today_cnt,
        "success_rate": rate,
        "by_type": by_type,
        "workspaces": data_dev_service.list_workspaces(),
    }


def list_instances(
    instance_type: str = "",
    status: str = "",
    workspace_id: int | None = None,
    keyword: str = "",
    limit: int = 80,
) -> list[dict]:
    items = _collect_all_instances(limit_each=120)
    if instance_type:
        items = [x for x in items if x["instance_type"] == instance_type.lower()]
    if status:
        items = [x for x in items if x["status"] == status.upper()]
    if workspace_id:
        items = [x for x in items if x.get("workspace_id") == int(workspace_id)]
    if keyword:
        kw = keyword.strip().lower()
        items = [
            x for x in items
            if kw in (x["task_name"] or "").lower()
            or kw in (x["workspace_name"] or "").lower()
            or kw in (x["engine"] or "").lower()
            or kw in (x["error_msg"] or "").lower()
            or kw in (x["trigger_by"] or "").lower()
        ]
    return items[: max(1, min(int(limit or 80), 200))]


def list_managed_tasks(task_type: str = "", workspace_id: int | None = None, keyword: str = "") -> list[dict]:
    """对齐 Taier 运维中心「任务管理」：统一列出全部数据开发、离线同步、DAG 编排任务。"""
    out: list[dict] = []
    if not task_type or task_type == "dev":
        for t in data_dev_service.list_tasks(workspace_id=workspace_id):
            out.append({
                "uid": f"dev-{t['id']}",
                "task_type": "dev",
                "type_label": "数据开发",
                "task_id": t["id"],
                "name": t["name"],
                "workspace_id": t.get("workspace_id"),
                "workspace_name": t.get("workspace_name") or "默认空间",
                "engine": (t.get("engine") or "doris").upper(),
                "target": t.get("target_table") or (t.get("edit_mode") or "sql"),
                "schedule": "手动 / DAG 调度",
                "last_status": t.get("last_status") or "IDLE",
                "last_rows": int(t.get("last_rows") or 0),
                "last_run_time": _to_str_time(t.get("last_run_time")),
                "owner": t.get("username") or "admin",
            })
    if (not task_type or task_type == "sync") and not workspace_id:
        for t in offline_sync_service.list_tasks():
            out.append({
                "uid": f"sync-{t['id']}",
                "task_type": "sync",
                "type_label": "离线同步",
                "task_id": t["id"],
                "name": t["name"],
                "workspace_id": None,
                "workspace_name": "离线同步(DataX)",
                "engine": f"DATAX→{(t.get('target_type') or 'hdfs').upper()}",
                "target": t.get("target_path") or "",
                "schedule": t.get("sync_mode") or "full",
                "last_status": t.get("last_status") or "IDLE",
                "last_rows": int(t.get("last_rows") or 0),
                "last_run_time": _to_str_time(t.get("last_run_time")),
                "owner": t.get("username") or "admin",
            })
    if (not task_type or task_type == "dag") and not workspace_id:
        for d in data_dag_service.list_dags():
            out.append({
                "uid": f"dag-{d['id']}",
                "task_type": "dag",
                "type_label": "DAG 编排",
                "task_id": d["id"],
                "name": d["name"],
                "workspace_id": None,
                "workspace_name": "DAG 编排调度",
                "engine": (d.get("scheduler_engine") or "local").upper(),
                "target": f"{len(d.get('nodes') or [])} 个节点",
                "schedule": d.get("schedule_cron") if d.get("schedule_enabled") else "手动触发",
                "last_status": d.get("last_status") or "IDLE",
                "last_rows": len(d.get("nodes") or []),
                "last_run_time": _to_str_time(d.get("last_run_time")),
                "owner": d.get("username") or "admin",
            })
    if keyword:
        kw = keyword.strip().lower()
        out = [x for x in out if kw in (x["name"] or "").lower() or kw in (x["workspace_name"] or "").lower() or kw in (x["target"] or "").lower()]
    return out


def rerun_task(task_type: str, task_id: int, operator: str = "ops_rerun") -> dict:
    tt = (task_type or "").lower()
    if tt == "dev":
        return data_dev_service.run_task(int(task_id), trigger_by=operator, dry_run=False)
    if tt == "sync":
        return offline_sync_service.run_sync_task(int(task_id), trigger_by=operator)
    if tt == "dag":
        return data_dag_service.run_dag(int(task_id), trigger_by=operator)
    raise ValueError(f"不支持的重跑类型: {task_type}")
