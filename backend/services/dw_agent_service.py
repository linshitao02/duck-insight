# -*- coding: utf-8 -*-
"""离线数仓 DataAgent 作业服务：蓝图驱动 + 确定性状态机 + 审计落库。

优先使用 LangGraph；未安装时回退到同构 Python 状态机，保证流程确定性与可审计。
"""
from __future__ import annotations

import os
import sys
import time
import traceback
from typing import Any

from services import profile_service
from services.dw_blueprint import PHASES, build_executable_blueprint, enrich_blueprint_with_schema
from services.dw_sql_compiler import compile_blueprint, static_validate_sql
from config import DB_ENGINE
from utils.db import execute, insert, query, update
from utils.jsonx import dumps, loads, row_to_dict

try:
    from langgraph.graph import END, StateGraph  # type: ignore

    _HAS_LANGGRAPH = True
except Exception:
    _HAS_LANGGRAPH = False


def ensure_tables():
    if DB_ENGINE == "sqlite":
        execute(
            """
            CREATE TABLE IF NOT EXISTS dw_agent_job (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              name TEXT NOT NULL,
              profile_report_id INTEGER,
              status TEXT NOT NULL DEFAULT 'created',
              current_phase TEXT DEFAULT '',
              target_engine TEXT DEFAULT 'hive',
              target_database TEXT DEFAULT 'dw_offline',
              auto_approve INTEGER DEFAULT 0,
              blueprint_json TEXT,
              artifacts_json TEXT,
              error_message TEXT,
              created_by TEXT DEFAULT '',
              create_time DATETIME DEFAULT CURRENT_TIMESTAMP,
              update_time DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        execute(
            """
            CREATE TABLE IF NOT EXISTS dw_agent_audit (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              job_id INTEGER NOT NULL,
              phase TEXT NOT NULL,
              event TEXT NOT NULL,
              level TEXT DEFAULT 'info',
              message TEXT DEFAULT '',
              detail_json TEXT,
              created_by TEXT DEFAULT '',
              create_time DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        return
    execute(
        """
        CREATE TABLE IF NOT EXISTS dw_agent_job (
          id BIGINT PRIMARY KEY AUTO_INCREMENT,
          name VARCHAR(128) NOT NULL,
          profile_report_id BIGINT NULL,
          status VARCHAR(32) NOT NULL DEFAULT 'created',
          current_phase VARCHAR(64) DEFAULT '',
          target_engine VARCHAR(32) DEFAULT 'hive',
          target_database VARCHAR(128) DEFAULT 'dw_offline',
          auto_approve TINYINT DEFAULT 0,
          blueprint_json LONGTEXT,
          artifacts_json LONGTEXT,
          error_message TEXT,
          created_by VARCHAR(64) DEFAULT '',
          create_time DATETIME DEFAULT CURRENT_TIMESTAMP,
          update_time DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
          KEY idx_status (status),
          KEY idx_profile (profile_report_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """
    )
    execute(
        """
        CREATE TABLE IF NOT EXISTS dw_agent_audit (
          id BIGINT PRIMARY KEY AUTO_INCREMENT,
          job_id BIGINT NOT NULL,
          phase VARCHAR(64) NOT NULL,
          event VARCHAR(64) NOT NULL,
          level VARCHAR(16) DEFAULT 'info',
          message VARCHAR(512) DEFAULT '',
          detail_json LONGTEXT,
          created_by VARCHAR(64) DEFAULT '',
          create_time DATETIME DEFAULT CURRENT_TIMESTAMP,
          KEY idx_job (job_id),
          KEY idx_phase (phase)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """
    )


def _audit(job_id: int, phase: str, event: str, message: str = "", detail: Any = None,
           level: str = "info", username: str = "system"):
    insert("dw_agent_audit", {
        "job_id": job_id,
        "phase": phase,
        "event": event,
        "level": level,
        "message": (message or "")[:500],
        "detail_json": dumps(detail) if detail is not None else None,
        "created_by": username,
    })


def list_jobs(limit: int = 50) -> list[dict]:
    ensure_tables()
    rows = query(
        "SELECT id, name, profile_report_id, status, current_phase, target_engine, target_database, "
        "auto_approve, error_message, created_by, create_time, update_time, blueprint_json "
        "FROM dw_agent_job ORDER BY id DESC LIMIT %s",
        (limit,),
    ) or []
    out = []
    for r in rows:
        d = row_to_dict(r)
        bp = loads(d.pop("blueprint_json", None), default={}) or {}
        d["category"] = (bp.get("category") or (bp.get("target") or {}).get("category") or "") or ""
        out.append(d)
    return out


def get_job(job_id: int) -> dict | None:
    ensure_tables()
    row = query("SELECT * FROM dw_agent_job WHERE id=%s", (job_id,), one=True)
    if not row:
        return None
    d = row_to_dict(row)
    d["blueprint"] = loads(d.pop("blueprint_json", None), default={}) or {}
    d["artifacts"] = loads(d.pop("artifacts_json", None), default=[]) or []
    return d


def list_audits(job_id: int | None = None, limit: int = 200) -> list[dict]:
    ensure_tables()
    if job_id:
        rows = query(
            "SELECT * FROM dw_agent_audit WHERE job_id=%s ORDER BY id DESC LIMIT %s",
            (job_id, limit),
        ) or []
    else:
        rows = query(
            "SELECT * FROM dw_agent_audit ORDER BY id DESC LIMIT %s",
            (limit,),
        ) or []
    out = []
    for r in rows:
        d = row_to_dict(r)
        d["detail"] = loads(d.pop("detail_json", None), default=None)
        out.append(d)
    return out


def create_job_from_profile(profile_report_id: int, payload: dict | None = None, username: str = "admin") -> dict:
    ensure_tables()
    payload = payload or {}
    rec = profile_service.get_report(int(profile_report_id))
    if not rec:
        raise ValueError(f"探查报告 #{profile_report_id} 不存在")
    rpt = rec.get("report") or {}
    database = payload.get("target_database") or "dw_offline"
    auto_approve = 1 if payload.get("auto_approve") else 0
    name = (payload.get("name") or "").strip() or f"{rpt.get('database_name') or 'dw'}_离线数仓Agent作业"

    # 目标必须落到具体数据源；未传 source_id 时按引擎启发式兜底（兼容脚本）
    from services import source_service
    mcp = _mcp()
    sid = payload.get("target_source_id")
    src = None
    if sid:
        src = source_service.get_source(int(sid))
        if not src:
            raise ValueError(f"目标数据源 #{sid} 不存在或已禁用")
    else:
        engine_hint = (payload.get("target_engine") or "hive").lower()
        src = mcp.resolve_target_source(engine_hint)
        if not src:
            raise ValueError(f"未找到可用的 {engine_hint} 数据源，请先在「数据接入→数据源」配置，或显式指定 target_source_id")

    engine = (src.get("engine") or payload.get("target_engine") or "hive").lower()
    if engine == "mariadb":
        engine = "mysql"

    category = (payload.get("category") or payload.get("biz_domain") or "").strip()
    if not category:
        raise ValueError("请选择业务域（与离线同步 / 开发 DAG 分类一致）")

    blueprint = build_executable_blueprint(
        rpt,
        target_engine=engine,
        target_database=database,
        target_source_id=int(src["id"]),
        target_source_name=src.get("name"),
        category=category,
    )
    job_id = insert("dw_agent_job", {
        "name": name,
        "profile_report_id": int(profile_report_id),
        "status": "created",
        "current_phase": "created",
        "target_engine": engine,
        "target_database": database,
        "auto_approve": auto_approve,
        "blueprint_json": dumps(blueprint),
        "artifacts_json": dumps([]),
        "created_by": username,
    })
    _audit(job_id, "created", "job_created",
           f"已创建作业，绑定探查报告 #{profile_report_id}，业务域「{category}」，目标源 #{src.get('id')} {src.get('name')}",
           {"blueprint_completeness": blueprint.get("completeness"),
            "category": category,
            "target_source_id": src.get("id"), "target_source_name": src.get("name")},
           username=username)
    return get_job(job_id)


def _set_job(job_id: int, **fields):
    if "blueprint" in fields:
        fields["blueprint_json"] = dumps(fields.pop("blueprint"))
    if "artifacts" in fields:
        fields["artifacts_json"] = dumps(fields.pop("artifacts"))
    update("dw_agent_job", fields, "id=%s", (job_id,))


def _run_phase_load_profile(state: dict) -> dict:
    job_id = state["job_id"]
    username = state.get("username") or "system"
    job = get_job(job_id)
    rid = job.get("profile_report_id")
    rec = profile_service.get_report(int(rid)) if rid else None
    if not rec:
        raise ValueError("探查报告不存在")
    state["report"] = rec.get("report") or {}
    _set_job(job_id, status="running", current_phase="load_profile")
    _audit(job_id, "load_profile", "ok", f"已加载探查报告 #{rid}",
           {"tables": (state["report"] or {}).get("table_count")}, username=username)
    return state


def _run_phase_extract_schema(state: dict) -> dict:
    job_id = state["job_id"]
    username = state.get("username") or "system"
    job = get_job(job_id)
    bp = enrich_blueprint_with_schema(job.get("blueprint") or {}, state.get("report") or {})
    state["blueprint"] = bp
    _set_job(job_id, current_phase="extract_schema", blueprint=bp)
    _audit(job_id, "extract_schema", "ok", "已从探查报告抽取/补齐表字段结构",
           {"ods": len(bp.get("ods_tables") or []), "dwd": len(bp.get("dwd_tables") or [])},
           username=username)
    return state


def _run_phase_build_blueprint(state: dict) -> dict:
    job_id = state["job_id"]
    username = state.get("username") or "system"
    # 已在 create / extract 中构建；此处固化版本与校验摘要
    bp = state.get("blueprint") or get_job(job_id).get("blueprint") or {}
    state["blueprint"] = bp
    _set_job(job_id, current_phase="build_blueprint", blueprint=bp)
    _audit(job_id, "build_blueprint", "ok", "可执行蓝图已就绪（JSON Spec）",
           bp.get("completeness"), username=username)
    return state


def _run_phase_validate_blueprint(state: dict) -> dict:
    job_id = state["job_id"]
    username = state.get("username") or "system"
    bp = state.get("blueprint") or {}
    comp = bp.get("completeness") or {}
    if not comp.get("ok"):
        msg = "；".join(comp.get("missing") or ["蓝图不完整"])
        _set_job(job_id, status="failed", current_phase="validate_blueprint", error_message=msg)
        _audit(job_id, "validate_blueprint", "failed", msg, comp, level="error", username=username)
        raise ValueError(msg)
    _set_job(job_id, current_phase="validate_blueprint")
    _audit(job_id, "validate_blueprint", "ok", "蓝图完整性校验通过", comp, username=username)
    return state


def _run_phase_await_approval(state: dict) -> dict:
    job_id = state["job_id"]
    username = state.get("username") or "system"
    job = get_job(job_id)
    if job.get("auto_approve"):
        _set_job(job_id, current_phase="await_approval", status="running")
        _audit(job_id, "await_approval", "auto_approved", "auto_approve=1，跳过人工门禁", username=username)
        state["approved"] = True
        return state
    # 若尚未批准，停在 pending_approval
    if job.get("status") != "approved" and not state.get("force_continue"):
        _set_job(job_id, status="pending_approval", current_phase="await_approval")
        _audit(job_id, "await_approval", "waiting", "等待人工确认蓝图后继续", username=username)
        state["paused"] = True
        return state
    state["approved"] = True
    _audit(job_id, "await_approval", "approved", "蓝图已批准，继续执行", username=username)
    return state


def _run_phase_compile_sql(state: dict) -> dict:
    job_id = state["job_id"]
    username = state.get("username") or "system"
    bp = state.get("blueprint") or get_job(job_id).get("blueprint") or {}
    arts = compile_blueprint(bp)
    state["artifacts"] = arts
    _set_job(job_id, current_phase="compile_sql", artifacts=arts, status="running")
    _audit(job_id, "compile_sql", "ok", f"已编译 {len(arts)} 个 SQL 工件（JSON→SQL）",
           [{"layer": a.get("layer"), "object": a.get("object")} for a in arts],
           username=username)
    return state


def _run_phase_static_gate(state: dict) -> dict:
    job_id = state["job_id"]
    username = state.get("username") or "system"
    arts = state.get("artifacts") or get_job(job_id).get("artifacts") or []
    errors = []
    for a in arts:
        for sql in (a.get("ddl"), a.get("etl")):
            errors.extend([f"{a.get('object')}: {e}" for e in static_validate_sql(sql or "")])
    if errors:
        msg = "；".join(errors[:5])
        _set_job(job_id, status="failed", current_phase="static_gate", error_message=msg)
        _audit(job_id, "static_gate", "failed", msg, errors, level="error", username=username)
        raise ValueError(msg)
    _set_job(job_id, current_phase="static_gate")
    _audit(job_id, "static_gate", "ok", "静态 SQL 门禁通过", {"artifacts": len(arts)}, username=username)
    return state


def _mcp():
    """延迟加载 MCP 工具核（与 FastMCP server 共用同一实现）。"""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if root not in sys.path:
        sys.path.insert(0, root)
    from mcp_server import tools_core
    return tools_core


def _runtime(bp: dict) -> dict:
    bp = bp or {}
    rt = bp.get("runtime")
    if not isinstance(rt, dict):
        rt = {}
        bp["runtime"] = rt
    return rt


def _run_phase_ensure_infra(state: dict) -> dict:
    """MCP：解析目标引擎数据源 + 幂等建库。"""
    job_id = state["job_id"]
    username = state.get("username") or "system"
    job = get_job(job_id)
    bp = state.get("blueprint") or job.get("blueprint") or {}
    tgt = dict(bp.get("target") or {})
    engine = (tgt.get("engine") or job.get("target_engine") or "hive").lower()
    # 离线 ODS 落 Hive；若误选 mysql 仍尽量落到 hive 数仓
    if engine in ("mysql", "mariadb"):
        engine = "hive"
        tgt["engine"] = "hive"
    database = tgt.get("database_name") or job.get("target_database") or "dw_offline"
    tgt["database_name"] = database
    mcp = _mcp()
    preferred_sid = tgt.get("source_id") or _runtime(bp).get("target_source_id")
    src = mcp.resolve_target_source(engine, source_id=int(preferred_sid) if preferred_sid else None)
    if not src:
        raise ValueError(
            f"未找到可用的目标数据源"
            + (f" #{preferred_sid}" if preferred_sid else f"（引擎 {engine}）")
            + "，请先在「数据接入→数据源」配置，或在创建作业时显式选择"
        )
    ensure = mcp.ensure_database(engine, database, source_id=src.get("id"))
    tgt["source_id"] = src.get("id")
    tgt["source_name"] = src.get("name")
    tgt["engine"] = (src.get("engine") or engine).lower()
    if tgt["engine"] == "mariadb":
        tgt["engine"] = "mysql"
    bp["target"] = tgt
    rt = _runtime(bp)
    rt["target_source_id"] = src.get("id")
    rt["ensure_database"] = ensure
    state["blueprint"] = bp
    _set_job(job_id, current_phase="ensure_infra", blueprint=bp, status="running",
             target_engine=tgt["engine"], target_database=database)
    _audit(job_id, "ensure_infra", "ok",
           f"MCP ensure_database {tgt['engine']}.{database} @源#{src.get('id')} {src.get('name')}",
           ensure, username=username)
    return state


def _run_phase_upsert_ods_sync(state: dict) -> dict:
    """MCP：按蓝图幂等创建 ODS 离线同步任务（数据接入）。"""
    job_id = state["job_id"]
    username = state.get("username") or "system"
    job = get_job(job_id)
    bp = state.get("blueprint") or job.get("blueprint") or {}
    mcp = _mcp()
    results = mcp.upsert_ods_sync_from_blueprint(bp, username=username)
    ok_n = sum(1 for r in results if r.get("ok"))
    rt = _runtime(bp)
    rt["sync_tasks"] = results
    state["blueprint"] = bp
    _set_job(job_id, current_phase="upsert_ods_sync", blueprint=bp)
    level = "info" if ok_n == len(results) else "warn"
    _audit(job_id, "upsert_ods_sync", "ok" if ok_n else "partial",
           f"MCP 已 upsert ODS 同步任务 {ok_n}/{len(results)}",
           results, level=level, username=username)
    if results and ok_n == 0:
        raise ValueError("ODS 离线同步任务全部创建失败")
    return state


def _ensure_agent_workspace(job: dict, username: str) -> int | None:
    """MCP：为目标引擎创建/复用开发大类（绑定 Hive 等目标源，而不是业务探查源）。"""
    mcp = _mcp()
    bp = job.get("blueprint") or {}
    tgt = bp.get("target") or {}
    category = (
        (bp.get("category") or "").strip()
        or (tgt.get("category") or "").strip()
        or "未分类"
    )
    name = f"{category}/{job.get('name') or job.get('id')}"
    engine = (tgt.get("engine") or job.get("target_engine") or "hive").lower()
    if engine in ("mysql", "mariadb"):
        engine = "hive"
    database = tgt.get("database_name") or job.get("target_database") or "dw_offline"
    source_id = tgt.get("source_id") or _runtime(bp).get("target_source_id")
    if not source_id:
        src = mcp.resolve_target_source(engine)
        source_id = (src or {}).get("id")
    else:
        # 校验显式源仍可用
        checked = mcp.resolve_target_source(engine, source_id=int(source_id))
        if checked:
            source_id = checked.get("id")
            tgt["source_name"] = checked.get("name") or tgt.get("source_name")
    try:
        ws = mcp.upsert_dev_workspace({
            "name": name,
            "engine": engine,
            "database_name": database,
            "source_id": source_id,
            "description": f"DataAgent 自动生成，探查报告 #{job.get('profile_report_id')}",
        }, username=username)
        return (ws or {}).get("id")
    except Exception as e:
        _audit(job.get("id"), "upsert_drafts", "workspace_skip", f"工作区创建跳过: {e}",
               level="warn", username=username)
        return None


def _ensure_dev_folders(ws_id: int, username: str) -> dict:
    """确保「全量 / T+1增量」及其下 DIM、DWD、DWS 子目录存在。

    返回 key→id，例如：全量、T+1增量、全量/DWD、T+1增量/DWS。
    """
    from services import data_dev_service
    all_folders = data_dev_service.list_folders(int(ws_id)) or []
    by_key = {}
    for f in all_folders:
        pid = f.get("parent_id") or None
        by_key[(pid, f.get("name"))] = f

    def _ensure(name: str, order: int, parent_id: int | None = None) -> int:
        key = (parent_id, name)
        hit = by_key.get(key)
        if hit:
            return int(hit["id"])
        saved = data_dev_service.save_folder({
            "workspace_id": int(ws_id),
            "name": name,
            "parent_id": parent_id,
            "sort_order": order,
        })
        by_key[key] = saved
        return int(saved["id"])

    out = {}
    full_id = _ensure("全量", 10)
    t1_id = _ensure("T+1增量", 20)
    out["全量"] = full_id
    out["T+1增量"] = t1_id
    # 全量下：DIM（含 DICT）、DWD、DWS
    for i, layer in enumerate(("DIM", "DWD", "DWS"), start=1):
        out[f"全量/{layer}"] = _ensure(layer, i * 10, parent_id=full_id)
    # T+1 主要是事实层
    for i, layer in enumerate(("DWD", "DWS"), start=1):
        out[f"T+1增量/{layer}"] = _ensure(layer, i * 10, parent_id=t1_id)
    return out


def _dev_layer_folder_key(layer: str, is_t1: bool) -> str:
    """任务应落入的子目录 key：全量/DIM|DWD|DWS 或 T+1增量/DWD|DWS。"""
    ly = (layer or "DWD").upper()
    if ly in ("DICT", "DIM"):
        ly = "DIM"
    elif ly not in ("DWD", "DWS", "ADS"):
        ly = "DWD"
    if ly == "ADS":
        ly = "DWS"
    root = "T+1增量" if is_t1 else "全量"
    if is_t1 and ly == "DIM":
        # 增量维表少见，归到 T+1/DWD 避免再建一层
        ly = "DWD"
    return f"{root}/{ly}"


def _run_phase_upsert_drafts(state: dict) -> dict:
    """MCP：将 JSON→SQL 编译产物写入数据开发（全量/T+1 → 层 子目录；跳过 ODS）。"""
    job_id = state["job_id"]
    username = state.get("username") or "system"
    job = get_job(job_id)
    bp = state.get("blueprint") or job.get("blueprint") or {}
    arts = state.get("artifacts") or job.get("artifacts") or []
    drafts = []
    ws_id = _ensure_agent_workspace(job, username)
    mcp = _mcp()
    engine = (job.get("target_engine") or "hive").lower()
    if engine in ("mysql", "mariadb"):
        engine = "hive"
    folders = _ensure_dev_folders(int(ws_id), username) if ws_id else {}

    for a in arts:
        obj = a.get("object")
        layer = (a.get("layer") or "DWD").upper()
        if layer == "ODS":
            drafts.append({
                "layer": layer, "object": obj, "status": "skipped_ods_via_sync",
                "task_name": f"[Agent] {layer}.{obj}", "workspace_id": ws_id,
            })
            continue
        save_layer = "DIM" if layer == "DICT" else layer
        if save_layer not in ("ODS", "DWD", "DWS", "ADS", "DIM"):
            save_layer = "DWD"
        load_mode = (a.get("load_mode") or "full").lower()
        is_t1 = load_mode == "t1" and layer in ("DWD", "DWS")
        is_full_fact = (not is_t1) and layer in ("DWD", "DWS")
        folder_key = _dev_layer_folder_key(layer, is_t1)
        folder_id = folders.get(folder_key) or folders.get("T+1增量" if is_t1 else "全量")
        if is_t1:
            task_name = f"[Agent][T+1] {layer}.{obj}"
        else:
            task_name = f"[Agent][FULL] {layer}.{obj}"
        sql_parts = []
        if a.get("ddl"):
            sql_parts.append(a["ddl"].rstrip(";"))
        if a.get("etl"):
            sql_parts.append(a["etl"].rstrip(";"))
        sql_text = ";\n\n".join(sql_parts) + (";" if sql_parts else "")
        draft = {
            "layer": layer,
            "object": obj,
            "status": "draft_ready",
            "has_ddl": bool(a.get("ddl")),
            "has_etl": bool(a.get("etl")),
            "task_name": task_name,
            "load_mode": "t1" if is_t1 else "full",
            "biz_incr_time_field": a.get("biz_incr_time_field"),
            "folder_id": folder_id,
            "folder_key": folder_key,
            "workspace_id": ws_id,
            "dev_task_id": None,
        }
        if ws_id and sql_text.strip():
            try:
                gate = mcp.check_dev_sql(sql_text)
                if not gate.get("ok"):
                    draft["status"] = "gate_failed"
                    draft["error"] = ";".join(gate.get("errors") or [])
                else:
                    desc = f"DataAgent 作业 #{job_id}；dt 分区业务时间=`{a.get('biz_incr_time_field')}`" if a.get("biz_incr_time_field") else f"DataAgent 作业 #{job_id}"
                    if is_t1:
                        desc += "；T+1 仅昨日分区"
                    elif is_full_fact:
                        desc += "；FULL 历史全量分区"
                    saved = mcp.upsert_dev_task({
                        "workspace_id": ws_id,
                        "folder_id": folder_id,
                        "name": task_name,
                        "layer": save_layer if save_layer != "DIM" else "DWD",
                        "engine": engine,
                        "edit_mode": "sql",
                        "target_table": obj,
                        "sql_text": sql_text,
                        "description": desc,
                        "canvas": {"nodes": [], "edges": []},
                    }, username=username)
                    draft["dev_task_id"] = (saved or {}).get("id")
                    draft["status"] = "upserted"
            except Exception as e:
                draft["status"] = "draft_only"
                draft["error"] = str(e)[:200]
        drafts.append(draft)

    rt = _runtime(bp)
    rt["dev_tasks"] = drafts
    rt["workspace_id"] = ws_id
    rt["folders"] = folders
    state["blueprint"] = bp
    state["drafts"] = drafts
    _set_job(job_id, current_phase="upsert_drafts", blueprint=bp)
    _audit(job_id, "upsert_drafts", "ok",
           f"MCP 已 upsert 开发草稿 {sum(1 for d in drafts if d.get('dev_task_id'))} 个"
           f"（workspace={ws_id}，目录={list(folders.keys())}）",
           drafts, username=username)
    return state


def _run_phase_upsert_dag(state: dict) -> dict:
    """MCP L2：配置全量 DAG + T+1 DAG（不执行、不推 DS）。"""
    job_id = state["job_id"]
    username = state.get("username") or "system"
    job = get_job(job_id)
    bp = state.get("blueprint") or job.get("blueprint") or {}
    mcp = _mcp()
    try:
        result = mcp.upsert_data_dag_from_blueprint(bp, username=username)
    except Exception as e:
        _set_job(job_id, current_phase="upsert_dag")
        _audit(job_id, "upsert_dag", "failed", f"DAG 编排失败: {e}",
               level="error", username=username)
        raise
    rt = _runtime(bp)
    rt["dag"] = {
        "full": result.get("full"),
        "t1": result.get("t1"),
        "dags": result.get("dags") or [],
    }
    # 兼容旧字段：主展示全量
    if result.get("full"):
        rt["dag"]["dag_id"] = result["full"].get("dag_id")
        rt["dag"]["name"] = result["full"].get("name")
    state["blueprint"] = bp
    _set_job(job_id, current_phase="upsert_dag", blueprint=bp)
    names = [d.get("name") for d in (result.get("dags") or [])]
    _audit(job_id, "upsert_dag", "ok",
           f"MCP 已 upsert 数据开发 DAG ×{len(names)}：{', '.join(str(n) for n in names)}",
           result, username=username)
    return state


def _run_phase_finish(state: dict) -> dict:
    job_id = state["job_id"]
    username = state.get("username") or "system"
    _set_job(job_id, status="succeeded", current_phase="finish", error_message="")
    bp = get_job(job_id).get("blueprint") or {}
    rt = _runtime(bp) or {}
    dag = rt.get("dag") or {}
    sync_n = len(rt.get("sync_tasks") or [])
    dev_n = sum(1 for d in (rt.get("dev_tasks") or []) if d.get("dev_task_id"))
    msg = (
        "DataAgent 配置完成（仅 L2：探查蓝图→全量/T+1 同步配置→开发任务→DAG；"
        "不自动执行、不推送 DolphinScheduler）"
    )
    if dag.get("dag_id"):
        msg += f"；DAG #{dag.get('dag_id')}；sync={sync_n} dev={dev_n}"
    _audit(job_id, "finish", "succeeded", msg, username=username)
    return state


_PHASE_FUNCS = {
    "load_profile": _run_phase_load_profile,
    "extract_schema": _run_phase_extract_schema,
    "build_blueprint": _run_phase_build_blueprint,
    "validate_blueprint": _run_phase_validate_blueprint,
    "await_approval": _run_phase_await_approval,
    "ensure_infra": _run_phase_ensure_infra,
    "upsert_ods_sync": _run_phase_upsert_ods_sync,
    "compile_sql": _run_phase_compile_sql,
    "static_gate": _run_phase_static_gate,
    "upsert_drafts": _run_phase_upsert_drafts,
    "upsert_dag": _run_phase_upsert_dag,
    "finish": _run_phase_finish,
}


def _run_deterministic(state: dict) -> dict:
    """无 LangGraph 时的确定性顺序执行（同构节点）。"""
    for phase in PHASES:
        state["current_phase"] = phase
        state = _PHASE_FUNCS[phase](state)
        if state.get("paused"):
            break
    return state


def _build_langgraph():
    """LangGraph 线性状态机（审批门禁由 await_approval 节点写库暂停；批准后 force_continue 全量跑通）。"""
    graph = StateGraph(dict)
    for p in PHASES:
        graph.add_node(p, _PHASE_FUNCS[p])
    graph.set_entry_point(PHASES[0])
    for a, b in zip(PHASES, PHASES[1:]):
        graph.add_edge(a, b)
    graph.add_edge(PHASES[-1], END)
    return graph.compile()


def run_job(job_id: int, *, username: str = "admin", resume: bool = False) -> dict:
    ensure_tables()
    job = get_job(job_id)
    if not job:
        raise ValueError(f"作业 #{job_id} 不存在")
    approved = job.get("status") == "approved" or bool(job.get("auto_approve")) or resume
    state = {
        "job_id": job_id,
        "username": username,
        "blueprint": job.get("blueprint") or {},
        "artifacts": job.get("artifacts") or [],
        "force_continue": bool(approved),
    }

    t0 = time.time()
    # 未批准：用确定性循环以便在 await_approval 精确暂停
    # 已批准/auto：优先 LangGraph 全量跑通
    use_lg = _HAS_LANGGRAPH and bool(approved)
    engine = "langgraph" if use_lg else ("deterministic+langgraph_ready" if _HAS_LANGGRAPH else "deterministic")
    _audit(job_id, "runner", "start", f"启动执行引擎={engine}", username=username)
    try:
        if use_lg:
            app = _build_langgraph()
            state = app.invoke(state)
        else:
            state = _run_deterministic(state)
        _audit(job_id, "runner", "end", f"引擎结束，耗时 {int((time.time()-t0)*1000)}ms",
               {"paused": bool(state.get("paused")), "engine": engine}, username=username)
    except Exception as e:
        _set_job(job_id, status="failed", error_message=str(e)[:500])
        _audit(job_id, state.get("current_phase") or "runner", "failed", str(e),
               {"trace": traceback.format_exc()[-2000:]}, level="error", username=username)
        raise
    return get_job(job_id)


def approve_job(job_id: int, username: str = "admin") -> dict:
    ensure_tables()
    job = get_job(job_id)
    if not job:
        raise ValueError(f"作业 #{job_id} 不存在")
    _set_job(job_id, status="approved", current_phase="await_approval")
    _audit(job_id, "await_approval", "human_approved", f"{username} 批准蓝图", username=username)
    return run_job(job_id, username=username, resume=True)


def preview_blueprint(
    profile_report_id: int,
    target_engine: str = "hive",
    target_database: str = "dw_offline",
    target_source_id: int | None = None,
    category: str | None = None,
) -> dict:
    rec = profile_service.get_report(int(profile_report_id))
    if not rec:
        raise ValueError("探查报告不存在")
    rpt = rec.get("report") or {}
    eng = (target_engine or "hive").lower()
    src_name = None
    sid = int(target_source_id) if target_source_id else None
    if sid:
        from services import source_service
        src = source_service.get_source(sid)
        if not src:
            raise ValueError(f"目标数据源 #{sid} 不存在或已禁用")
        eng = (src.get("engine") or eng).lower()
        if eng == "mariadb":
            eng = "mysql"
        src_name = src.get("name")
    bp = build_executable_blueprint(
        rpt,
        target_engine=eng,
        target_database=target_database,
        target_source_id=sid,
        target_source_name=src_name,
        category=(category or "").strip() or None,
    )
    bp = enrich_blueprint_with_schema(bp, rpt)
    arts = compile_blueprint(bp)
    return {"blueprint": bp, "artifacts": arts, "engine": "langgraph" if _HAS_LANGGRAPH else "deterministic"}
