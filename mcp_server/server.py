# -*- coding: utf-8 -*-
"""Duck Insight MCP Server（FastMCP）。

启动：
  set DUCK_USER=admin
  set DUCK_PASSWORD=admin123
  python -m mcp_server.server

Cursor / 其他 Agent 通过 stdio 挂载本进程；工具内部走平台登录用户上下文。
"""
from __future__ import annotations

import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from mcp.server.fastmcp import FastMCP

from mcp_server import tools_core as T

mcp = FastMCP("duck-insight")


def _actor() -> str:
    return os.environ.get("DUCK_USER") or "admin"


@mcp.tool()
def list_datasources() -> list:
    """L0：列出数据源（隐藏密码）。"""
    return T.list_datasources(hide_secret=True)


@mcp.tool()
def resolve_target_source(engine: str = "hive", source_id: int | None = None) -> dict:
    """L0：解析目标数据源（优先 source_id，否则按引擎启发式）。"""
    return T.resolve_target_source(engine, source_id=source_id) or {}


@mcp.tool()
def list_source_tables(source_id: int, database: str) -> dict:
    """L0：列出源库表。"""
    return T.list_source_tables(source_id, database)


@mcp.tool()
def describe_source_columns(source_id: int, database: str, table: str, target_type: str = "hive") -> list:
    """L0：源表字段与目标类型映射。"""
    return T.describe_source_columns(source_id, database, table, target_type=target_type)


@mcp.tool()
def list_profile_reports(limit: int = 30) -> list:
    """L0：探查报告列表。"""
    return T.list_profile_reports(limit=limit)


@mcp.tool()
def get_profile_report(report_id: int) -> dict:
    """L0：探查报告详情。"""
    return T.get_profile_report(report_id) or {}


@mcp.tool()
def list_dev_workspaces() -> list:
    """L0：数据开发大类列表。"""
    return T.list_dev_workspaces()


@mcp.tool()
def list_warehouse_tables(source_id: int, database: str) -> list:
    """L0：数仓库表列表（库不存在时返回空数组）。"""
    return T.list_warehouse_tables(source_id, database)


@mcp.tool()
def ensure_database(engine: str, database: str, source_id: int | None = None) -> dict:
    """L2：幂等创建目标库。"""
    return T.ensure_database(engine, database, source_id=source_id)


@mcp.tool()
def check_dev_sql(sql_text: str) -> dict:
    """L1：SQL 静态门禁。"""
    return T.check_dev_sql(sql_text)


@mcp.tool()
def upsert_offline_sync_task(payload: dict) -> dict:
    """L2：幂等创建/更新离线同步任务。"""
    return T.upsert_offline_sync_task(payload, username=_actor())


@mcp.tool()
def upsert_ods_sync_from_blueprint(blueprint: dict) -> list:
    """L2：按蓝图批量创建 ODS 离线同步任务。"""
    return T.upsert_ods_sync_from_blueprint(blueprint, username=_actor())


@mcp.tool()
def upsert_dev_workspace(payload: dict) -> dict:
    """L2：幂等创建/更新开发大类。"""
    return T.upsert_dev_workspace(payload, username=_actor())


@mcp.tool()
def upsert_dev_task(payload: dict) -> dict:
    """L2：幂等创建/更新数据开发任务。"""
    return T.upsert_dev_task(payload, username=_actor())


@mcp.tool()
def upsert_data_dag(payload: dict) -> dict:
    """L2：幂等创建/更新数据开发 DAG。"""
    return T.upsert_data_dag(payload, username=_actor())


@mcp.tool()
def auto_layout_data_dag(nodes: list, edges: list) -> dict:
    """L1：数据开发 DAG 自动美化排列（与画布按钮同一算法）。"""
    from services import data_dag_service
    laid = data_dag_service.auto_layout_nodes(nodes or [], edges or [])
    return {"ok": True, "nodes": laid, "edges": edges or []}


@mcp.tool()
def upsert_data_dag_from_blueprint(blueprint: dict) -> dict:
    """L2：按蓝图 runtime 自动编排 ODS→DWD/DWS 数据开发 DAG（落库前自动美化）。"""
    return T.upsert_data_dag_from_blueprint(blueprint, username=_actor())


@mcp.tool()
def run_offline_sync_task(task_id: int) -> dict:
    """L3：执行离线同步任务。"""
    return T.run_offline_sync_task(task_id, trigger_by=_actor())


@mcp.tool()
def run_dev_task(task_id: int, dry_run: bool = False) -> dict:
    """L3：执行数据开发任务（dry_run=试跑）。"""
    return T.run_dev_task(task_id, trigger_by=_actor(), dry_run=dry_run)


if __name__ == "__main__":
    mcp.run()
