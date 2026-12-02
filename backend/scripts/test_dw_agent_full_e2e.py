# -*- coding: utf-8 -*-
"""全流程：探查报告 → DataAgent(MCP+LangGraph) 仅配置（不自动跑 L3）。"""
from __future__ import annotations

import os
import sys
import traceback

ROOT = r"c:\Users\shita\AI\agent\duck-insight"
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "backend"))


def main():
    from services import dw_agent_service, profile_service, offline_sync_service, data_dev_service
    from services.dw_blueprint import PHASES
    from mcp_server import tools_core as T

    assert "run_ods_sync" not in PHASES and "run_dev_tasks" not in PHASES, "PHASES 不应含自动执行节点"

    dw_agent_service.ensure_tables()
    reports = profile_service.list_reports(10)
    assert reports, "无探查报告，请先跑数据探查"
    rid = next((r["id"] for r in reports if "DeepSeek" in (r.get("name") or "")), None)
    if not rid:
        rid = next((r["id"] for r in reports if "retail_erp" in (r.get("name") or "")), reports[0]["id"])
    rec = profile_service.get_report(rid)
    rpt = rec.get("report") or {}
    assert rpt.get("modeling_advice"), "缺少 modeling_advice，请重跑探查 AI"
    ma = rpt.get("modeling_advice") or {}
    dwd_items = next((L.get("items") for L in (ma.get("layers") or []) if L.get("code") == "DWD"), []) or []
    incr_n = sum(1 for it in dwd_items if it.get("biz_incr_time_field") or it.get("incremental_col"))
    print("profile", rid, "dwd", len(dwd_items), "with_biz_time", incr_n, "llm", ma.get("llm_name"))
    assert incr_n > 0 or not dwd_items, "事实表应识别 biz_incr_time_field"

    # 显式绑定 Hive 源 + 业务域，避免多源/写死「数仓工厂」
    hive = next((s for s in T.list_datasources() if str(s.get("engine") or "").lower() == "hive"), None)
    assert hive, "未配置可用 Hive 数据源"
    job = dw_agent_service.create_job_from_profile(
        rid,
        {
            "name": f"cfg_dual_dag_retail_erp_{rid}",
            "target_source_id": int(hive["id"]),
            "target_engine": "hive",
            "target_database": "dw_offline",
            "category": "订单域",
            "auto_approve": 1,
        },
        username="admin",
    )
    jid = job["id"]
    print("job", jid, "created")
    job = dw_agent_service.run_job(jid, username="admin")
    print("status", job["status"], "phase", job["current_phase"], "err", job.get("error_message"))
    assert job["status"] == "succeeded", job.get("error_message")
    bp = job.get("blueprint") or {}
    rt = bp.get("runtime") or {}

    sync_tasks = rt.get("sync_tasks") or []
    full_n = sum(1 for x in sync_tasks if x.get("kind") == "full")
    t1_n = sum(1 for x in sync_tasks if x.get("kind") == "t1")
    print("sync full", full_n, "t1", t1_n, "total", len(sync_tasks))
    assert full_n > 0 and t1_n > 0, "应同时有全量与 T+1 ODS 抽取"

    dev_tasks = rt.get("dev_tasks") or []
    full_dev = sum(1 for d in dev_tasks if d.get("dev_task_id") and "[FULL]" in str(d.get("task_name") or ""))
    t1_dev = sum(1 for d in dev_tasks if d.get("dev_task_id") and "[T+1]" in str(d.get("task_name") or ""))
    print("dev full", full_dev, "t1", t1_dev, "folders", rt.get("folders"))
    assert full_dev > 0 and t1_dev > 0, "应同时有 FULL 与 T+1 开发任务"
    folders = rt.get("folders") or {}
    assert folders.get("全量") and folders.get("T+1增量")
    for k in ("全量/DIM", "全量/DWD", "全量/DWS", "T+1增量/DWD", "T+1增量/DWS"):
        assert folders.get(k), f"缺少分层目录 {k}"
    # 开发任务应落入层子目录，而不是直接挂在「全量/T+1」根下
    layered = [d for d in dev_tasks if d.get("dev_task_id") and d.get("folder_key")]
    assert layered and all("/" in str(d.get("folder_key") or "") for d in layered)

    dag_meta = rt.get("dag") or {}
    assert dag_meta.get("full") and dag_meta.get("t1"), "应配置全量+增量两套 DAG"
    from services import data_dag_service
    for kind in ("full", "t1"):
        meta = dag_meta[kind]
        dag = data_dag_service.get_dag(int(meta["dag_id"]))
        assert dag and (dag.get("nodes") or []), f"{kind} DAG 节点为空"
        print("dag", kind, dag.get("id"), dag.get("name"), "nodes", len(dag.get("nodes") or []))

    audits = dw_agent_service.list_audits(job_id=jid, limit=80)
    phases = {a["phase"] for a in audits}
    for p in ("ensure_infra", "upsert_ods_sync", "upsert_drafts", "upsert_dag", "finish"):
        assert p in phases, f"缺少阶段 {p}"
    assert "run_ods_sync" not in phases and "run_dev_tasks" not in phases

    sync_rows = offline_sync_service.list_tasks() or []
    agent_sync = [t for t in sync_rows if str(t.get("name") or "").startswith("[Agent]")]
    assert agent_sync, "应生成 Agent 同步任务"
    assert all((t.get("category") or "") == "订单域" for t in agent_sync), "同步任务业务域应为订单域"
    assert any(str(t.get("name") or "").startswith("[Agent] ODS.") for t in agent_sync)
    assert any(str(t.get("name") or "").startswith("[Agent][T+1] ODS.") for t in agent_sync)

    assert (bp.get("category") or "") == "订单域"
    assert (bp.get("target") or {}).get("source_id") == int(hive["id"])

    for kind in ("full", "t1"):
        meta = dag_meta[kind]
        dag = data_dag_service.get_dag(int(meta["dag_id"]))
        assert (dag.get("category") or "") == "订单域", f"{kind} DAG 业务域应为订单域"

    print(
        "ALL CONFIG E2E CHECKS DONE",
        "job=", jid,
        "status=", job["status"],
        "category=", bp.get("category"),
        "target_source=", (bp.get("target") or {}).get("source_id"),
        "hive=", hive.get("name"),
    )


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
