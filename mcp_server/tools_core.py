# -*- coding: utf-8 -*-
"""Duck Insight MCP 工具实现（进程内调用后端 services，供 LangGraph 与 FastMCP 共用）。

风险分级：
- L0 只读 / L1 校验 / L2 草稿 upsert / L3 生产生效
鉴权：调用方传入 username（对应平台登录用户）；外部 MCP 先 login 再带 token。
"""
from __future__ import annotations

import os
import sys
from typing import Any

# 保证可从仓库根目录直接 import backend.services
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_BACKEND = os.path.join(_ROOT, "backend")
for p in (_BACKEND, _ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)


def _user(username: str | None = None, user_id: int | None = None) -> dict:
    return {"id": user_id, "username": (username or os.environ.get("DUCK_USER") or "admin")}


def _biz_category(blueprint: dict | None = None) -> str:
    """从蓝图读取业务域；未配置时回退「未分类」（不再写死数仓工厂）。"""
    bp = blueprint or {}
    cat = (bp.get("category") or "").strip()
    if not cat:
        cat = ((bp.get("target") or {}).get("category") or "").strip()
    return cat or "未分类"


# ---------------------------------------------------------------------------
# L0 只读
# ---------------------------------------------------------------------------
def list_datasources(hide_secret: bool = True, username: str | None = None) -> list[dict]:
    """列出启用数据源。MCP/批处理无 Flask 请求上下文时按 admin 视角读取，避免被空 user 过滤成空列表。"""
    from services import source_service
    from utils.db import query as db_query

    # 无登录上下文：直接读 status=1（与 admin 一致）；有用户名则走服务层权限
    if not username:
        rows = db_query("SELECT * FROM data_source WHERE status=1 ORDER BY id DESC") or []
        out = []
        for r in rows:
            d = source_service.serialize_source(r, with_secret=not hide_secret)
            if hide_secret:
                d.pop("password", None)
                d.pop("db_password", None)
            out.append(d)
        return out

    # 有用户名时仍尽量复用服务；若无 flask g.user，回退直查
    try:
        rows = source_service.list_sources() or []
        if rows:
            return rows
    except Exception:
        pass
    return list_datasources(hide_secret=hide_secret, username=None)


def resolve_target_source(engine: str = "hive", source_id: int | None = None) -> dict | None:
    """解析目标数据源。

    优先使用显式 source_id；未指定时才按引擎类型启发式挑选（兼容旧作业）。
    """
    if source_id:
        for s in list_datasources():
            if int(s.get("id") or 0) == int(source_id):
                if s.get("status") in (0, "0", False):
                    return None
                return s
        # list 可能脱敏/裁剪，回退直查
        try:
            from services import source_service
            src = source_service.get_source(int(source_id))
            if src and src.get("status") not in (0, "0", False):
                return src
        except Exception:
            pass
        return None

    eng = (engine or "hive").lower()
    if eng == "mariadb":
        eng = "mysql"
    cands = []
    for s in list_datasources():
        se = (s.get("engine") or "").lower()
        if se == "mariadb":
            se = "mysql"
        if se != eng:
            continue
        if s.get("status") in (0, "0", False):
            continue
        cands.append(s)
    if not cands:
        return None
    # 名称精确匹配引擎名优先（如「Hive」）
    for s in cands:
        if (s.get("name") or "").strip().lower() == eng:
            return s
    for s in cands:
        name = (s.get("name") or "").lower()
        if eng in name:
            return s
    return cands[0]


def list_source_tables(source_id: int, database: str) -> dict:
    from services import offline_sync_service
    return offline_sync_service.list_source_tables(source_id, database)


def describe_source_columns(source_id: int, database: str, table: str, target_type: str = "hive") -> list[dict]:
    from services import offline_sync_service
    return offline_sync_service.get_source_columns(source_id, database, table, target_type=target_type)


def list_profile_reports(limit: int = 30) -> list[dict]:
    from services import profile_service
    return profile_service.list_reports(limit=limit)


def get_profile_report(report_id: int) -> dict | None:
    from services import profile_service
    return profile_service.get_report(int(report_id))


def list_dev_workspaces() -> list[dict]:
    from services import data_dev_service
    return data_dev_service.list_workspaces()


def list_warehouse_tables(source_id: int | None, database: str | None) -> list[dict]:
    from services import data_dev_service
    try:
        return data_dev_service.list_tables(source_id=source_id, database=database) or []
    except Exception as e:
        msg = str(e)
        if "Unknown database" in msg or "1049" in msg:
            return []
        raise


# ---------------------------------------------------------------------------
# L1 / 基建
# ---------------------------------------------------------------------------
def ensure_database(engine: str, database: str, source_id: int | None = None) -> dict:
    """在目标引擎创建库（幂等）。Hive / MySQL / Doris。"""
    from services import data_dev_service, source_service
    db = (database or "").strip()
    if not db:
        raise ValueError("database 不能为空")
    eng = (engine or "hive").lower()
    sid = source_id
    if not sid:
        src = resolve_target_source(eng)
        if not src:
            raise ValueError(f"未找到可用的 {eng} 数据源")
        sid = src["id"]
    info = data_dev_service._resolve_engine_conn(int(sid), db)
    eng = info["engine"]
    if eng == "mysql":
        src = info["src"]
        import pymysql
        conn = pymysql.connect(
            host=src["host"], port=int(src.get("port") or 3306),
            user=src.get("username") or "root", password=src.get("password") or "",
            charset="utf8mb4", connect_timeout=10,
        )
        try:
            with conn.cursor() as cur:
                cur.execute(
                    f"CREATE DATABASE IF NOT EXISTS `{db}` DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci"
                )
            conn.commit()
        finally:
            conn.close()
        return {"ok": True, "engine": eng, "database": db, "source_id": sid, "action": "create_if_not_exists"}
    if eng == "hive":
        from pyhive import hive as pyhive_mod
        src = info["src"]
        conn = pyhive_mod.connect(
            host=src["host"], port=int(src.get("port") or 10000),
            username=src.get("username") or "hive", auth="NONE",
        )
        try:
            cur = conn.cursor()
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{db}`")
        finally:
            conn.close()
        return {"ok": True, "engine": eng, "database": db, "source_id": sid, "action": "create_if_not_exists"}
    if eng == "doris":
        from services import doris_service
        conn = doris_service._conn(timeout=10)
        try:
            with conn.cursor() as cur:
                cur.execute(f"CREATE DATABASE IF NOT EXISTS `{db}`")
        finally:
            conn.close()
        return {"ok": True, "engine": eng, "database": db, "source_id": sid, "action": "create_if_not_exists"}
    raise ValueError(f"不支持的引擎: {eng}")


def check_dev_sql(sql_text: str) -> dict:
    """静态门禁（禁 TRUNCATE / DROP DATABASE）。"""
    from services.dw_sql_compiler import static_validate_sql
    errs = static_validate_sql(sql_text or "")
    return {"ok": not errs, "errors": errs}


# ---------------------------------------------------------------------------
# L2 草稿 Upsert
# ---------------------------------------------------------------------------
def upsert_offline_sync_task(payload: dict, username: str = "admin") -> dict:
    """按任务名幂等创建/更新离线同步任务。"""
    from services import offline_sync_service
    name = (payload.get("name") or "").strip()
    if not name:
        raise ValueError("任务名称不能为空")
    existing = None
    for t in offline_sync_service.list_tasks() or []:
        if t.get("name") == name:
            existing = t
            break
    if existing:
        return offline_sync_service.save_task(payload, user=_user(username), task_id=existing["id"])
    return offline_sync_service.save_task(payload, user=_user(username))


def upsert_dev_workspace(payload: dict, username: str = "admin") -> dict:
    from services import data_dev_service
    name = (payload.get("name") or "").strip()
    for w in data_dev_service.list_workspaces() or []:
        if w.get("name") == name:
            return data_dev_service.save_workspace(payload, user=_user(username), ws_id=w["id"])
    return data_dev_service.save_workspace(payload, user=_user(username))


def upsert_dev_task(payload: dict, username: str = "admin") -> dict:
    """按 workspace + 任务名幂等。"""
    from services import data_dev_service
    name = (payload.get("name") or "").strip()
    ws_id = payload.get("workspace_id")
    existing = None
    if ws_id:
        for t in data_dev_service.list_tasks(workspace_id=int(ws_id)) or []:
            if t.get("name") == name:
                existing = t
                break
    if existing:
        return data_dev_service.save_task(payload, user=_user(username), task_id=existing["id"])
    return data_dev_service.save_task(payload, user=_user(username))


def upsert_ods_sync_from_blueprint(blueprint: dict, username: str = "admin") -> list[dict]:
    """根据蓝图 ODS 节点创建：首次全量同步 +（有业务时间时）T+1 增量抽取。仅配置，不执行。"""
    bp = blueprint or {}
    src = bp.get("source") or {}
    tgt = bp.get("target") or {}
    source_id = src.get("source_id")
    source_db = src.get("database_name") or ""
    target_engine = (tgt.get("engine") or "hive").lower()
    target_db = tgt.get("database_name") or "dw_offline"
    if target_engine in ("hive", "hdfs"):
        target_type = "hive" if target_engine == "hive" else "hdfs"
    else:
        target_type = "hive"
        target_engine = "hive"

    category = _biz_category(bp)
    results = []
    for ods in bp.get("ods_tables") or []:
        src_table = ods.get("source_table")
        ods_table = ods.get("ods_table") or f"ods_{src_table}"
        if not src_table:
            continue
        cols = describe_source_columns(int(source_id), source_db, src_table, target_type=target_type)
        if not cols:
            cols = [
                {
                    "src": f.get("name"),
                    "dst": f.get("name"),
                    "src_type": f.get("type") or "string",
                    "dst_type": "string",
                    "enabled": True,
                }
                for f in (ods.get("fields") or []) if f.get("name")
            ]
        for c in cols:
            c["enabled"] = True if c.get("enabled") is None else c.get("enabled")

        incr_col = (ods.get("biz_incr_time_field") or ods.get("incremental_col") or "").strip() or None

        def _save(payload: dict, kind: str):
            try:
                saved = upsert_offline_sync_task(payload, username=username)
                results.append({
                    "ok": True,
                    "kind": kind,
                    "name": payload["name"],
                    "sync_task_id": saved.get("id"),
                    "source_table": src_table,
                    "target_path": payload["target_path"],
                    "incremental_col": payload.get("incremental_col"),
                    "sync_mode": payload.get("sync_mode"),
                })
            except Exception as e:
                results.append({"ok": False, "kind": kind, "name": payload["name"], "error": str(e)[:300]})

        # 1) 首次全量（只配一次）
        _save({
            "name": f"[Agent] ODS.{ods_table}",
            "category": category,
            "description": f"DataAgent 首次全量：{source_db}.{src_table} → {target_db}.{ods_table}",
            "source_id": int(source_id),
            "source_db": source_db,
            "source_table": src_table,
            "target_type": target_type,
            "target_path": f"{target_db}.{ods_table}",
            "file_type": "orc",
            "write_mode": "truncate",
            "sync_mode": "full",
            "incremental_col": None,
            "where_clause": None,
            "columns": cols,
            "channel_num": 1,
            "edit_mode": "wizard",
        }, "full")

        # 2) T+1 增量抽取（有业务时间才配）
        if incr_col:
            where = (
                f"(DATE(`{incr_col}`) = DATE_SUB(CURDATE(), INTERVAL 1 DAY))"
            )
            _save({
                "name": f"[Agent][T+1] ODS.{ods_table}",
                "category": category,
                "description": (
                    f"DataAgent T+1 增量：按业务日 `{incr_col}`=昨天 "
                    f"{source_db}.{src_table} → {target_db}.{ods_table}"
                ),
                "source_id": int(source_id),
                "source_db": source_db,
                "source_table": src_table,
                "target_type": target_type,
                "target_path": f"{target_db}.{ods_table}",
                "file_type": "orc",
                "write_mode": "append",
                "sync_mode": "incremental",
                "incremental_col": incr_col,
                "where_clause": where,
                "columns": cols,
                "channel_num": 1,
                "edit_mode": "wizard",
            }, "t1")
    return results


def upsert_data_dag(payload: dict, username: str = "admin") -> dict:
    """按名称幂等创建/更新数据开发 DAG。"""
    from services import data_dag_service
    name = (payload.get("name") or "").strip()
    if not name:
        raise ValueError("DAG 名称不能为空")
    existing = None
    for d in data_dag_service.list_dags() or []:
        if d.get("name") == name:
            existing = d
            break
    if existing:
        return data_dag_service.save_dag(payload, user=_user(username), dag_id=existing["id"])
    return data_dag_service.save_dag(payload, user=_user(username))


def _build_one_data_dag(
    blueprint: dict,
    *,
    sync_tasks: list[dict],
    dev_tasks: list[dict],
    dag_name: str,
    description: str,
    schedule_cron: str,
    username: str,
) -> dict:
    """内部：根据给定同步/开发任务构建一张 DAG（自动美化，不执行）。"""
    bp = blueprint or {}
    if not sync_tasks and not dev_tasks:
        raise ValueError(f"无法编排 DAG `{dag_name}`：无可用节点")

    nodes = []
    obj_to_node = {}

    def _add(node_id: str, ntype: str, ref_id: int, label: str, obj_key: str | None = None):
        nodes.append({
            "id": node_id, "type": ntype, "ref_id": int(ref_id),
            "label": label, "x": 0, "y": 0,
        })
        if obj_key:
            obj_to_node[obj_key] = node_id

    for i, s in enumerate(sync_tasks):
        ods_name = (s.get("target_path") or "").split(".")[-1] or (
            f"ods_{s['source_table']}" if s.get("source_table") else f"ods_{i}"
        )
        nid = f"sync_{s['sync_task_id']}"
        _add(nid, "sync", s["sync_task_id"], s.get("name") or f"ODS.{ods_name}", obj_key=ods_name)
        if s.get("source_table"):
            obj_to_node[f"ods_{s['source_table']}"] = nid
            obj_to_node.setdefault(s["source_table"], nid)

    for d in dev_tasks:
        layer = (d.get("layer") or "DWD").upper()
        obj = (d.get("object") or "").split(".")[-1]
        # 同表 FULL/T+1 不同任务：用 object+mode 区分索引，边解析仍靠 object（同层会都挂上，可接受）
        mode = (d.get("load_mode") or "full").lower()
        nid = f"dev_{d['dev_task_id']}"
        key = f"{obj}__{mode}" if obj else None
        _add(nid, "dev", d["dev_task_id"], d.get("task_name") or f"{layer}.{obj}", obj_key=key)
        if obj:
            # 边解析优先当前 mode；同时保留裸表名指向「本 DAG 内」节点
            obj_to_node[obj] = nid

    edges = []
    seen = set()

    def _link(src_nid: str | None, tgt_nid: str | None):
        if not src_nid or not tgt_nid or src_nid == tgt_nid:
            return
        key = (src_nid, tgt_nid)
        if key in seen:
            return
        seen.add(key)
        edges.append({"source": src_nid, "target": tgt_nid})

    def _resolve(name: str | None) -> str | None:
        if not name:
            return None
        short = str(name).split(".")[-1]
        return obj_to_node.get(short) or obj_to_node.get(str(name))

    for e in bp.get("dag_edges") or []:
        _link(_resolve(e.get("from")), _resolve(e.get("to")))

    dict_owners: dict[str, list[str]] = {}
    for dim in bp.get("dim_tables") or []:
        for ct in dim.get("code_tables") or []:
            dt = (ct.get("dict_table") or "").split(".")[-1]
            if dt:
                dict_owners.setdefault(dt, []).append((dim.get("dim_table") or "").split(".")[-1])
    for dwd in bp.get("dwd_tables") or []:
        for ct in dwd.get("code_tables") or []:
            dt = (ct.get("dict_table") or "").split(".")[-1]
            if dt:
                dict_owners.setdefault(dt, []).append((dwd.get("dwd_table") or "").split(".")[-1])
    for dt, owners in dict_owners.items():
        src = _resolve(dt)
        for ow in owners:
            _link(src, _resolve(ow))

    sync_nids = [n["id"] for n in nodes if n["type"] == "sync"]
    by_layer: dict[str, list[str]] = {}
    for d in dev_tasks:
        by_layer.setdefault((d.get("layer") or "DWD").upper(), []).append(f"dev_{d['dev_task_id']}")
    for layer in ("DIM", "DWD"):
        for nid in by_layer.get(layer, []):
            if any(e["target"] == nid for e in edges):
                continue
            for s in sync_nids:
                _link(s, nid)
    for dws_nid in by_layer.get("DWS", []):
        if any(e["target"] == dws_nid for e in edges):
            continue
        for dwd_nid in by_layer.get("DWD", []):
            _link(dwd_nid, dws_nid)

    from services import data_dag_service
    nodes = data_dag_service.auto_layout_nodes(nodes, edges)
    saved = upsert_data_dag({
        "name": dag_name,
        "description": description,
        "category": _biz_category(bp),
        "nodes": nodes,
        "edges": edges,
        "schedule_cron": schedule_cron or "",
        "schedule_enabled": 0,
        "scheduler_engine": "local",
    }, username=username)
    return {
        "ok": True,
        "dag_id": saved.get("id"),
        "name": saved.get("name"),
        "node_count": len(nodes),
        "edge_count": len(edges),
        "dag": saved,
    }


def upsert_data_dag_from_blueprint(blueprint: dict, username: str = "admin") -> dict:
    """配置两套 DAG：全量（历史一次）+ T+1 增量（人工推 DS 日更）。仅 L2，不执行不推送。"""
    bp = blueprint or {}
    rt = bp.get("runtime") if isinstance(bp.get("runtime"), dict) else {}
    all_sync = [x for x in (rt.get("sync_tasks") or []) if x.get("ok") and x.get("sync_task_id")]
    all_dev = [x for x in (rt.get("dev_tasks") or []) if x.get("dev_task_id")]

    full_sync = [x for x in all_sync if x.get("kind") == "full" or (
        x.get("kind") != "t1" and "[T+1]" not in str(x.get("name") or "")
    )]
    t1_sync = [x for x in all_sync if x.get("kind") == "t1" or "[T+1]" in str(x.get("name") or "")]

    shared_dev = [d for d in all_dev if (d.get("layer") or "").upper() in ("DICT", "DIM")]
    full_fact = [d for d in all_dev if (d.get("load_mode") or "full").lower() != "t1"
                 and (d.get("layer") or "").upper() in ("DWD", "DWS")]
    t1_fact = [d for d in all_dev if (d.get("load_mode") or "").lower() == "t1"
               and (d.get("layer") or "").upper() in ("DWD", "DWS")]

    batch = bp.get("batch_name") or "offline_dw"
    out = {"ok": True, "dags": []}

    full_res = _build_one_data_dag(
        bp,
        sync_tasks=full_sync or all_sync,
        dev_tasks=shared_dev + full_fact,
        dag_name=f"[Agent][FULL] {batch}_ODS_DWD_DWS",
        description=f"DataAgent 全量DAG（历史一次）：全量ODS→DICT/DIM→全量分区DWD/DWS；不自动执行/不推DS",
        schedule_cron="",
        username=username,
    )
    out["dags"].append({"kind": "full", **full_res})
    out["dag_id"] = full_res.get("dag_id")
    out["name"] = full_res.get("name")
    out["full"] = full_res

    if t1_sync or t1_fact:
        t1_res = _build_one_data_dag(
            bp,
            sync_tasks=t1_sync,
            # 增量日更仍带上维表/码表刷新（通常较小）
            dev_tasks=shared_dev + t1_fact,
            dag_name=f"[Agent][T+1] {batch}_ODS_DWD_DWS",
            description=f"DataAgent T+1增量DAG：增量ODS→DICT/DIM→昨日分区DWD/DWS；建议人工推DS后凌晨调度",
            schedule_cron="0 0 2 * * ?",
            username=username,
        )
        out["dags"].append({"kind": "t1", **t1_res})
        out["t1"] = t1_res

    out["node_count"] = sum(d.get("node_count") or 0 for d in out["dags"])
    out["edge_count"] = sum(d.get("edge_count") or 0 for d in out["dags"])
    return out


# ---------------------------------------------------------------------------
# L3 生产生效
# ---------------------------------------------------------------------------
def run_offline_sync_task(task_id: int, trigger_by: str = "agent") -> dict:
    from services import offline_sync_service
    return offline_sync_service.run_sync_task(int(task_id), trigger_by=trigger_by)


def run_dev_task(task_id: int, trigger_by: str = "agent", dry_run: bool = False) -> dict:
    from services import data_dev_service
    return data_dev_service.run_task(int(task_id), trigger_by=trigger_by, dry_run=dry_run)


def run_ods_sync_batch(sync_task_ids: list[int], trigger_by: str = "agent", stop_on_error: bool = False) -> list[dict]:
    out = []
    for tid in sync_task_ids or []:
        try:
            r = run_offline_sync_task(int(tid), trigger_by=trigger_by)
            out.append({"ok": True, "task_id": tid, "run": r})
        except Exception as e:
            out.append({"ok": False, "task_id": tid, "error": str(e)[:500]})
            if stop_on_error:
                break
    return out


def run_dev_task_batch(task_ids: list[int], trigger_by: str = "agent", dry_run: bool = False,
                       stop_on_error: bool = False) -> list[dict]:
    out = []
    for tid in task_ids or []:
        try:
            r = run_dev_task(int(tid), trigger_by=trigger_by, dry_run=dry_run)
            out.append({"ok": True, "task_id": tid, "run": {"id": r.get("id"), "status": r.get("status"), "error": r.get("error_message")}})
        except Exception as e:
            out.append({"ok": False, "task_id": tid, "error": str(e)[:500]})
            if stop_on_error:
                break
    return out
